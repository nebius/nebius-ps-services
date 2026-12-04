"""VM-HA rolling release transition executor.

The rolling state machine and validators live in rolling_upgrade; this module
owns the live execution legs. CLI-owned collaborators (status fetches and
waits, the planned transfer, package preparation and their typed outcomes)
are injected through the context's host namespace, so the executor stays
unit-testable with scripted fakes and imports nothing back from the CLI.
"""

from __future__ import annotations

import functools
import subprocess
import time
import typing as t
from dataclasses import dataclass, replace
from pathlib import Path

from rich import print

from ..agent.vm_ha.auto_healing import StandbyAutoHealing
from .apply_diagnostics import DiagnosticFailure, Failure
from .ssh_policy import SSHTrustPolicy


class _VMHARollingTransferIncomplete(DiagnosticFailure, RuntimeError):
    """The rolling upgrade's planned failover did not reach a verified cutover."""

    first = Failure("rolling-transfer", "rolling-transfer-incomplete")


class _VMHARollingRestorationIncomplete(DiagnosticFailure, RuntimeError):
    """The cutover committed but the former owner is not yet restored as standby."""

    first = Failure("rolling-restore", "rolling-restoration-incomplete")


class _RollingRolesContradiction(RuntimeError):
    """The planned standby already serves as owner before any fencing effect.

    Internal control flow only: the transition catches it, refreshes the
    marker's planned roles under lifecycle validation and restarts the legs.
    """

    def __init__(self, observed_owner: str) -> None:
        super().__init__(observed_owner)
        self.observed_owner = observed_owner


@dataclass(frozen=True)
class _VMHARollingContext:
    """Collaborators one rolling release transition needs from the activation owner."""

    ssh: t.Any
    staged: list[tuple[t.Any, str, t.Any]]
    lifecycle_journal: t.Any
    operation_id: str
    artifact: t.Any
    local_cfg: dict[str, t.Any]
    local_config_file: Path
    runtime_binding: t.Any
    username: str
    management_key_path: t.Any
    ssh_client_auth: t.Any
    ssh_policy: t.Any
    progress_sink: t.Any
    finish_attachments: t.Any
    result_report: t.Any
    host: t.Any

    def entry(self, node_id: str) -> tuple[t.Any, str, t.Any]:
        return next(item for item in self.staged if item[0].vm_ha_node.node_id == node_id)

    def wait_member(
        self,
        node_id: str,
        predicate: t.Callable[[dict[str, t.Any]], bool],
        *,
        locked: bool,
        phase: str,
        timeout_seconds: float | None = None,
        failed_predicate: t.Callable[[dict[str, t.Any]], str] | None = None,
    ) -> dict[str, t.Any]:
        inst_cfg, target, _receipt = self.entry(node_id)
        kwargs: dict[str, t.Any] = {}
        if timeout_seconds is not None:
            kwargs["timeout_seconds"] = timeout_seconds
        if failed_predicate is not None:
            kwargs["failed_predicate"] = failed_predicate
        return self.host._wait_for_vm_ha_agent_status(
            predicate=predicate,
            phase=phase,
            target=target,
            hostname=inst_cfg.hostname,
            username=self.username,
            key_path=self.management_key_path,
            client_auth=self.ssh_client_auth,
            ssh_policy=t.cast(SSHTrustPolicy, self.ssh_policy),
            inst_cfg=inst_cfg,
            runtime_binding=self.runtime_binding,
            expected_apply_locked=locked,
            expected_operation_id=self.operation_id,
            **kwargs,
        )


def _vm_ha_rolling_wait_restored(
    ctx: _VMHARollingContext,
    journal: t.Any,
    *,
    owner: str,
    standby: str,
    restore: str,
) -> _VMHARollingContext:
    """Complete the pending restore wait, surfacing its documented typed cause."""

    from .apply_diagnostics import VerificationFailure

    journal.begin(restore)
    print(
        f"[bold]Rolling upgrade: waiting for automatic restoration of {owner} as standby...[/bold]"
    )
    deadline = time.monotonic() + 600.0
    try:
        ssh, policy = ctx.host._refresh_vm_ha_rolling_ssh(
            owner=owner, standby=standby, deadline=deadline
        )
        ctx = replace(ctx, ssh=ssh, ssh_policy=policy)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            failure = Failure("rolling-restore-former-owner", "restoration-deadline-exceeded")
            raise VerificationFailure(failure, failure)
        ctx.wait_member(
            owner,
            lambda payload: bool(
                payload.get("data_plane_mode") == "passive"
                and payload.get("observed_owner_node_id") == standby
                and payload.get("pending_operation_id") is None
            ),
            locked=False,
            phase="rolling-restore-former-owner",
            timeout_seconds=remaining,
        )
    except (VerificationFailure, TimeoutError) as error:
        # The cutover already committed; only the automatic background
        # restoration is still pending, so the resume wait surfaces the same
        # typed cause as the transfer path instead of a generic verification
        # failure.
        raise _VMHARollingRestorationIncomplete(
            "Rolling restoration evidence did not settle within its observation budget"
        ) from error
    journal.complete(restore)
    print(f"[green]✓ {owner} restored as standby (still on its prior release)[/green]")
    return ctx


def wait_for_restored_cloud(
    *,
    read: t.Callable[[], t.Any],
    former_owner: t.Any,
    candidate_owner: t.Any,
    allocation_id: str,
    deadline: float,
    clock: t.Callable[[], float] = time.monotonic,
    sleeper: t.Callable[[float], None] = time.sleep,
) -> None:
    """Observe settled rolling restoration before capturing fresh SSH authority."""

    from .apply_diagnostics import VerificationFailure
    from .vm_ha_cloud import InstanceCloudState

    def fail(predicate: str) -> t.NoReturn:
        failure = Failure("rolling-restore-former-owner", predicate)
        raise VerificationFailure(failure, failure)

    while clock() < deadline:
        observed = read()
        if clock() >= deadline:
            break
        if (
            observed.allocation.allocation_id != allocation_id
            or observed.former.instance_id != former_owner.instance_id
            or observed.candidate.instance_id != candidate_owner.instance_id
        ):
            fail("restoration-cloud-identity-changed")
        if (
            observed.allocation.owner != candidate_owner
            or not observed.candidate.has_alias_allocation(
                candidate_owner.network_interface_name, allocation_id
            )
            or observed.former.has_alias_allocation(
                former_owner.network_interface_name, allocation_id
            )
            or observed.candidate.state is not InstanceCloudState.RUNNING
        ):
            fail("restoration-cloud-ownership-changed")
        if observed.former.state is InstanceCloudState.RUNNING:
            return
        sleeper(min(1.0, max(0.0, deadline - clock())))
    fail("restoration-cloud-deadline-exceeded")


def _vm_ha_rolling_execution_admission(
    ctx: _VMHARollingContext,
    *,
    current_owner_node_id: str,
    ordered_instances: list[t.Any],
) -> dict[str, str] | None:
    """Prove every rolling precondition on the live members, or return None.

    A None return keeps today's coordinated stopped-pair upgrade; the reason is
    printed so the operator knows why the plan's rolling intent did not hold.
    """

    from packaging.version import InvalidVersion, Version

    def unavailable(reason: str) -> None:
        print(
            f"[yellow]Rolling upgrade unavailable: {reason}; "
            "using the coordinated stopped-pair upgrade.[/yellow]"
        )

    standby_candidates = [
        item[0].vm_ha_node.node_id
        for item in ctx.staged
        if item[0].vm_ha_node.node_id != current_owner_node_id
    ]
    if len(ctx.staged) != 2 or len(standby_candidates) != 1:
        return None
    standby_node = standby_candidates[0]
    plans = dict(ctx.artifact.dependency_plans)
    for inst_cfg, _target, _receipt in ctx.staged:
        package = plans.get(inst_cfg.hostname)
        observed = getattr(package, "observation", None) or {}
        manifest = getattr(package, "manifest", None) or {}
        try:
            if Version(str(observed.get("package_version"))) >= Version(
                str(manifest.get("version"))
            ):
                unavailable(
                    f"member {inst_cfg.vm_ha_node.node_id} is not on an older installed release"
                )
                return None
        except (InvalidVersion, TypeError):
            unavailable(
                f"member {inst_cfg.vm_ha_node.node_id} has no proven installed release version"
            )
            return None
    try:
        for inst_cfg, target, _receipt in ctx.staged:
            ctx.ssh.require_vm_ha_heartbeat_v6(target, inst_cfg, ctx.local_cfg)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        unavailable(str(error) or "installed heartbeat wire capability is unproven")
        return None
    try:
        _entries, statuses, exact = ctx.host._vm_ha_mtls_pair_statuses(
            ssh=ctx.ssh,
            ordered_instances=ordered_instances,
            targets={item[0].hostname: item[1] for item in ctx.staged},
            local_cfg=ctx.local_cfg,
            runtime_binding=ctx.runtime_binding,
        )
        if not ctx.host._vm_ha_mtls_fast_path_cross_pinned(statuses, exact):
            unavailable("managed mTLS is not on its healthy cross-pinned fast path")
            return None
        mtls_identity = ctx.host._canonical_digest(
            sorted(str(status.get("certificate_fingerprint")) for status in statuses.values())
        )
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        unavailable(f"managed mTLS evidence is unavailable ({error})")
        return None
    try:
        healing = ctx.host._run_vm_ha_auto_healing_action(
            local_config_file=ctx.local_config_file, action="status"
        )
        if not ctx.host._vm_ha_auto_healing_is_terminal(healing, StandbyAutoHealing.ENABLED):
            unavailable("two-member standby auto-healing is not enabled and committed")
            return None
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        unavailable(f"standby auto-healing evidence is unavailable ({error})")
        return None
    for inst_cfg, target, receipt in ctx.staged:
        # Fail fast on a configuration-generation change: the baseline waits
        # below validate against the planned generation, so a member still on
        # a different configuration would stall them to their full timeouts
        # although rolling is release-only by contract.
        try:
            reported = ctx.host._fetch_vm_ha_agent_status(
                target=target,
                hostname=inst_cfg.hostname,
                username=ctx.username,
                key_path=ctx.management_key_path,
                client_auth=ctx.ssh_client_auth,
                ssh_policy=t.cast(SSHTrustPolicy, ctx.ssh_policy),
                inst_cfg=inst_cfg,
                runtime_binding=ctx.runtime_binding,
                expected_apply_locked=False,
                expected_operation_id=ctx.operation_id,
                require_local_generation=False,
            ).get("generation_id")
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            if getattr(error, "predicate", None) == "policy-digests-stale":
                # The member provably renders different policy digests for
                # this configuration: a generation change, fail fast.
                unavailable(
                    f"member {inst_cfg.vm_ha_node.node_id} reports stale policy "
                    "digests for the planned generation"
                )
                return None
            # Inconclusive: the baseline waits below remain the authority.
            continue
        if reported != receipt.generation_id:
            unavailable(
                f"member {inst_cfg.vm_ha_node.node_id} runs configuration generation "
                f"{str(reported)[:12]}, not the planned {str(receipt.generation_id)[:12]}"
            )
            return None
    try:
        ctx.wait_member(
            current_owner_node_id,
            lambda payload: bool(
                payload.get("data_plane_mode") == "active"
                and payload.get("promotion_ready") is True
                and payload.get("observed_owner_node_id") == current_owner_node_id
                and payload.get("pending_operation_id") is None
                and payload.get("transfer_inhibition_operation_id") is None
            ),
            locked=False,
            phase="rolling-admission-owner",
            timeout_seconds=90.0,
        )
        ctx.wait_member(
            standby_node,
            lambda payload: bool(
                payload.get("data_plane_mode") == "passive"
                and payload.get("observed_owner_node_id") == current_owner_node_id
                and payload.get("pending_operation_id") is None
                and payload.get("transfer_inhibition_operation_id") is None
            ),
            locked=False,
            phase="rolling-admission-standby",
            timeout_seconds=90.0,
        )
    except (OSError, RuntimeError, ValueError) as error:
        unavailable(f"the pair is not on a healthy owner/standby baseline ({error})")
        return None
    return {
        "owner": current_owner_node_id,
        "standby": standby_node,
        "mtls_identity": mtls_identity,
    }


def _run_vm_ha_rolling_leg(
    ctx: _VMHARollingContext,
    *,
    role: str,
    node_id: str,
    expected_owner: str,
) -> str | None:
    """Fence, upgrade, verify and release one member while its peer serves.

    Returns a coordinated-tail reason when the freshly upgraded standby renders
    divergent generation digests; None on success.
    """

    from . import rolling_upgrade
    from .checkpoint_conversion import context as checkpoint_context
    from .checkpoint_conversion import first_start_authorized
    from .ordinary_apply import remote as runtime_remote

    journal = ctx.lifecycle_journal
    inst_cfg, target, receipt = ctx.entry(node_id)
    verify_effect = rolling_upgrade.leg_effect(role, "verify", node_id)
    if verify_effect in set(journal.state.transaction.completed_effects):
        return None
    print(
        f"[bold]Rolling upgrade: fencing and upgrading {role} {node_id} while "
        f"{expected_owner} keeps forwarding...[/bold]"
    )
    lock_effect = rolling_upgrade.leg_effect(role, "lock", node_id)
    fresh_fence = lock_effect not in set(journal.state.transaction.completed_effects)

    def observed_target_status(expected_locked: bool) -> dict[str, t.Any] | None:
        try:
            return ctx.host._fetch_vm_ha_agent_status(
                target=target,
                hostname=inst_cfg.hostname,
                username=ctx.username,
                key_path=ctx.management_key_path,
                client_auth=ctx.ssh_client_auth,
                ssh_policy=t.cast(SSHTrustPolicy, ctx.ssh_policy),
                inst_cfg=inst_cfg,
                runtime_binding=ctx.runtime_binding,
                expected_apply_locked=expected_locked,
                expected_operation_id=ctx.operation_id,
            )
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            # Inconclusive (including an SSH transport timeout): the fenced
            # verification downstream remains the fail-closed authority.
            return None

    def passive_under_expected_owner(status: dict[str, t.Any]) -> bool:
        return bool(
            status.get("data_plane_mode") == "passive"
            and status.get("observed_owner_node_id") == expected_owner
            and status.get("pending_operation_id") is None
        )

    if fresh_fence:
        # The guest owner stops forwarding the moment it sees its own apply
        # lock, so a promoted target must be refused before the lock lands;
        # the post-lock verify below closes the probe-to-lock window by
        # releasing a lock that landed on a freshly promoted owner.
        status = observed_target_status(False)
        if status is not None and not passive_under_expected_owner(status):
            if (
                role == "standby"
                and str(status.get("observed_owner_node_id") or "") == node_id
                and rolling_upgrade.refresh_admissible(journal.state)
            ):
                raise _RollingRolesContradiction(node_id)
            raise rolling_upgrade.RollingTargetPromoted(
                f"rolling leg target {node_id} is not passive under "
                f"{expected_owner}; rerun the same apply once the pair settles"
            )
    journal.begin(lock_effect)
    lock_receipt = ctx.ssh.install_vm_ha_apply_lock(
        target,
        inst_cfg,
        ctx.local_cfg,
        runtime_binding=ctx.runtime_binding,
        operation_id=ctx.operation_id,
    )
    if fresh_fence:
        verified = observed_target_status(True)
        if verified is not None and not passive_under_expected_owner(verified):
            ctx.ssh.clear_vm_ha_apply_lock(target, inst_cfg, ctx.local_cfg, receipt=lock_receipt)
            if (
                role == "standby"
                and str(verified.get("observed_owner_node_id") or "") == node_id
                and rolling_upgrade.refresh_admissible(journal.state)
            ):
                # The lock is released and the pending lock intent is rewound
                # by the validated role refresh, so the swapped legs restart.
                raise _RollingRolesContradiction(node_id)
            raise rolling_upgrade.RollingTargetPromoted(
                f"rolling leg target {node_id} was promoted before fencing "
                "completed; its apply lock was released so forwarding resumes, "
                "rerun the same apply"
            )
    journal.complete(lock_effect)
    stop_effect = rolling_upgrade.leg_effect(role, "stop-writers", node_id)
    journal.begin(stop_effect)
    ctx.ssh.verify_vm_ha_apply_inhibition_quiescent(
        target,
        inst_cfg.hostname,
        ctx.local_cfg,
        node_id=node_id,
        operation_id=ctx.operation_id,
    )
    ctx.ssh.stop_vm_ha_mutation_services(target, inst_cfg.hostname, ctx.local_cfg)
    journal.complete(stop_effect)
    install_effect = rolling_upgrade.leg_effect(role, "install", node_id)
    journal.begin(install_effect)
    package_checkpoint = checkpoint_context(
        inst_cfg, ctx.operation_id, cluster_id=ctx.runtime_binding.cluster_id
    )
    if role == "owner":
        from .vm_ha_package import refresh_unsubmitted_rolling_boot

        completed = set(journal.state.transaction.completed_effects)
        if not {
            rolling_upgrade.transfer_effect(expected_owner),
            rolling_upgrade.restore_effect(node_id),
        }.issubset(completed):
            raise RuntimeError("Rolling package reboot requires verified transfer and restoration")
        package_plan = dict(ctx.artifact.dependency_plans)[inst_cfg.hostname]
        refresh_unsubmitted_rolling_boot(
            ctx.ssh, package_plan, ctx.local_cfg, checkpoint_conversion=package_checkpoint
        )
    ctx.host._prepare_vm_ha_agent_package(
        ctx.ssh,
        target,
        inst_cfg,
        ctx.local_cfg,
        artifact=ctx.artifact,
        checkpoint_conversion=package_checkpoint,
    )
    journal.complete(install_effect)
    journal.begin(verify_effect)
    # Leg re-entry is an idempotent re-fence: the lock was re-installed
    # above, so the fenced sequence always runs against a locked member.
    ctx.ssh.push_config_and_reload(
        target,
        inst_cfg,
        ctx.local_cfg,
        agent_artifact=ctx.artifact,
        staged_receipt=receipt,
        runtime_binding=ctx.runtime_binding,
        apply_operation_id=ctx.operation_id,
        initialize_checkpoint=first_start_authorized(
            journal.state, inst_cfg, ctx.runtime_binding, ctx.artifact.sha256
        ),
    )
    peer_result = ctx.host._wait_for_vm_ha_peer_channel(
        phase=f"verify-peer-channel-node-{inst_cfg.instance_index}",
        target=target,
        hostname=inst_cfg.hostname,
        username=ctx.username,
        key_path=ctx.management_key_path,
        client_auth=ctx.ssh_client_auth,
        ssh_policy=t.cast(SSHTrustPolicy, ctx.ssh_policy),
        inst_cfg=inst_cfg,
        runtime_binding=ctx.runtime_binding,
        expected_apply_locked=True,
        expected_operation_id=ctx.operation_id,
    )
    if peer_result.outcome is ctx.host._VMHAPeerChannelOutcome.FAILED:
        assert peer_result.failure is not None
        raise peer_result.failure
    fast_path_mtls = ctx.host._VMHAMTLSApplyTransaction(None, None, ())
    fenced_check = functools.partial(
        ctx.host._vm_ha_activation_failure,
        transaction=fast_path_mtls,
        owner=False,
        current_owner_node_id=expected_owner,
        operation_id=ctx.operation_id,
    )
    ctx.wait_member(
        node_id,
        lambda payload: fenced_check(payload) is None,
        locked=True,
        phase=f"verify-fenced-node-{inst_cfg.instance_index}",
        timeout_seconds=ctx.host._VM_HA_FENCED_VERIFICATION_TIMEOUT_SECONDS,
        failed_predicate=lambda payload: fenced_check(payload) or "required-state-not-observed",
    )
    runtime_remote(
        ctx.ssh,
        target,
        inst_cfg,
        ctx.local_cfg,
        {"action": "release-runtime", "artifact": ctx.artifact.sha256},
    )
    ctx.ssh.clear_vm_ha_apply_lock(target, inst_cfg, ctx.local_cfg, receipt=lock_receipt)
    status = ctx.wait_member(
        node_id,
        lambda payload: bool(
            payload.get("data_plane_mode") == "passive"
            and payload.get("observed_owner_node_id") == expected_owner
            and payload.get("pending_operation_id") is None
        ),
        locked=False,
        phase=f"verify-rolling-standby-ready-{inst_cfg.instance_index}",
    )
    if role == "standby":
        peer_cfg, peer_target, _peer_receipt = ctx.entry(expected_owner)
        peer_status = ctx.host._fetch_vm_ha_agent_status(
            target=peer_target,
            hostname=peer_cfg.hostname,
            username=ctx.username,
            key_path=ctx.management_key_path,
            client_auth=ctx.ssh_client_auth,
            ssh_policy=t.cast(SSHTrustPolicy, ctx.ssh_policy),
            inst_cfg=peer_cfg,
            runtime_binding=ctx.runtime_binding,
            expected_apply_locked=False,
            expected_operation_id=ctx.operation_id,
        )
        if status.get("generation_id") != peer_status.get("generation_id") or status.get(
            "digests"
        ) != peer_status.get("digests"):
            # The new release renders divergent digests from the same YAML; the
            # planned transfer would be parity-blocked. Complete through the
            # disclosed coordinated tail instead.
            journal.complete(
                verify_effect,
                resource_updates={
                    rolling_upgrade.TAIL: "parity-divergence",
                    **ctx.host._vm_ha_release_record_update(
                        ctx.artifact, inst_cfg.hostname, node_id, ctx.operation_id
                    ),
                },
            )
            print(
                "[yellow]Rolling upgrade: the upgraded standby renders divergent "
                "generation digests; completing through the coordinated stopped-pair "
                "tail (full interruption).[/yellow]"
            )
            return "parity-divergence"
    journal.complete(
        verify_effect,
        resource_updates=ctx.host._vm_ha_release_record_update(
            ctx.artifact, inst_cfg.hostname, node_id, ctx.operation_id
        ),
    )
    print(f"[green]✓ Upgraded and verified {role} {node_id}[/green]")
    return None


def _run_vm_ha_rolling_transfer(ctx: _VMHARollingContext, view: t.Any) -> _VMHARollingContext:
    """Perform the planned coordinated failover and wait for restoration."""

    from ..agent.vm_ha.progress import planned_request_fingerprint
    from . import rolling_upgrade
    from .vm_ha_lifecycle import vm_ha_rolling_owner_binding_key

    journal = ctx.lifecycle_journal
    standby, owner = view.standby_node, view.owner_node
    transfer = rolling_upgrade.transfer_effect(standby)
    restore = rolling_upgrade.restore_effect(owner)
    member = next(m for m in journal.state.members if m.node_id == standby)
    overlay = {
        vm_ha_rolling_owner_binding_key("instance", 1): member.instance_name,
        vm_ha_rolling_owner_binding_key("compute", 1): member.compute_id,
        vm_ha_rolling_owner_binding_key("nic", 1): member.network_interface_name,
    }
    standby_cfg, _standby_target, _receipt = ctx.entry(standby)
    target_role = standby_cfg.vm_ha_node.role.value
    started_at = time.monotonic()
    if transfer not in set(journal.state.transaction.completed_effects):
        print(
            "[bold]Rolling upgrade: transferring ownership to the upgraded standby "
            f"{standby} (the only traffic interruption)...[/bold]"
        )
        journal.begin(transfer)
        preparation = ctx.host._prepare_vm_ha_planned_target(
            local_config_file=ctx.local_config_file,
            target_role=target_role,
            rolling_operation=journal.state.transaction.operation_id,
            show_auth_progress=False,
            progress_sink=ctx.progress_sink,
        )
        if preparation.outcome == "already-owner":
            # A resume after the committed cutover, or a legitimate automatic
            # failover in the unlock window: ownership is already on the
            # upgraded member with confirmed continuity.
            journal.complete(transfer, resource_updates=overlay)
        else:
            context = preparation.terminal_context
            if context is None or context.target_role != target_role:
                raise RuntimeError("rolling transfer preparation lost terminal authority")
            agent_flag = (
                "--vm-ha-manual-failover" if target_role == "passive" else "--vm-ha-manual-failback"
            )
            records = ctx.host._run_vm_ha_operator_command(
                local_config_file=ctx.local_config_file,
                agent_flag=agent_flag,
                configured_role=target_role,
                timeout_seconds=context.request_timeout_seconds,
            )
            if len(records) != 1:
                raise RuntimeError("rolling transfer did not target exactly one configured member")
            fingerprint = planned_request_fingerprint(records[0])
            try:
                ctx.host._wait_for_vm_ha_planned_transfer(
                    context=context,
                    operation_name="Rolling failover",
                    started_at=started_at,
                    request_fingerprint=fingerprint,
                )
            except (
                ctx.host._VMHAPlannedRestorationVerificationUnavailable,
                ctx.host._VMHAPlannedRedundancyRestorationError,
            ) as error:
                # The cutover committed: persist the new owner before surfacing
                # the restoration condition. Resuming apply completes the
                # pending restore wait.
                journal.complete(transfer, resource_updates=overlay)
                raise _VMHARollingRestorationIncomplete(str(error)) from error
            except (
                ctx.host._VMHAPlannedCutoverVerificationUnavailable,
                ctx.host._VMHAPlannedCutoverVerificationIncomplete,
                ctx.host._VMHAPlannedCutoverError,
            ) as error:
                raise _VMHARollingTransferIncomplete(str(error)) from error
            journal.complete(transfer, resource_updates=overlay)
        print(f"[green]✓ Ownership transferred to {standby}[/green]")
    if restore not in set(journal.state.transaction.completed_effects):
        ctx = _vm_ha_rolling_wait_restored(
            ctx, journal, owner=owner, standby=standby, restore=restore
        )
    return ctx


def _run_vm_ha_rolling_transition(
    ctx: _VMHARollingContext,
    *,
    fresh: dict[str, str] | None = None,
) -> bool:
    """Execute or resume one rolling release transition end to end.

    Returns True when the transaction reached ACTIVE; False when the
    coordinated tail must complete it (parity divergence).
    """

    from . import rolling_upgrade
    from .vm_ha_lifecycle import VMHALifecycleStatus

    journal = ctx.lifecycle_journal
    if fresh is not None and rolling_upgrade.authority(journal.state) is None:
        journal.begin(rolling_upgrade.PREPARE)
        journal.complete(
            rolling_upgrade.PREPARE,
            resource_updates={
                "heartbeat-upgrade-artifact": ctx.artifact.sha256,
                rolling_upgrade.AUTHORITY: rolling_upgrade.authority_value(
                    artifact=ctx.artifact.sha256,
                    owner_node=fresh["owner"],
                    standby_node=fresh["standby"],
                    wire_capability="independent-heartbeat-v6",
                    mtls_identity=fresh["mtls_identity"],
                ),
            },
        )
    view = rolling_upgrade.progress(journal.state)
    if view.tail is not None:
        return False
    print(
        f"[bold]Rolling release upgrade: standby {view.standby_node} first, one "
        f"coordinated failover, then {view.owner_node}; ownership remains on "
        f"{view.standby_node}.[/bold]"
    )
    if not view.standby_leg_done:
        try:
            tail_reason = _run_vm_ha_rolling_leg(
                ctx,
                role="standby",
                node_id=view.standby_node,
                expected_owner=view.owner_node,
            )
        except _RollingRolesContradiction:
            # The cloud already promoted the planned standby before any leg
            # effect: swap the planned roles under the validated marker
            # refresh and restart the legs instead of wedging every rerun.
            journal.transition(
                rolling_upgrade.refresh_roles(
                    journal.state, observation={"owner": view.standby_node}
                )
            )
            print(
                "[yellow]Rolling upgrade: the planned standby already serves as "
                "owner; the planned leg roles were refreshed and the legs "
                "restart.[/yellow]"
            )
            view = rolling_upgrade.progress(journal.state)
            try:
                tail_reason = _run_vm_ha_rolling_leg(
                    ctx,
                    role="standby",
                    node_id=view.standby_node,
                    expected_owner=view.owner_node,
                )
            except _RollingRolesContradiction as second:
                raise rolling_upgrade.RollingTargetPromoted(
                    f"rolling leg target {view.standby_node} was promoted again "
                    "after a role refresh; rerun the same apply once the pair "
                    "settles"
                ) from second
        if tail_reason is not None:
            return False
        view = rolling_upgrade.progress(journal.state)
    if not view.transfer_done or not view.restore_done:
        ctx = _run_vm_ha_rolling_transfer(ctx, view)
        view = rolling_upgrade.progress(journal.state)
    if not view.owner_leg_done:
        tail_reason = _run_vm_ha_rolling_leg(
            ctx,
            role="owner",
            node_id=view.owner_node,
            expected_owner=view.standby_node,
        )
        if tail_reason is not None:
            raise RuntimeError(
                "rolling upgrade former-owner leg diverged after the transfer; "
                "resume apply to complete its verification"
            )
        view = rolling_upgrade.progress(journal.state)
    if not view.final_done:
        journal.begin(rolling_upgrade.FINAL)
        new_owner, former = view.standby_node, view.owner_node
        ctx.wait_member(
            new_owner,
            lambda payload: bool(
                payload.get("data_plane_mode") == "active"
                and payload.get("promotion_ready") is True
                and payload.get("observed_owner_node_id") == new_owner
                and payload.get("pending_operation_id") is None
                and payload.get("transfer_inhibition_operation_id") is None
                and ctx.host._vm_ha_active_route_receipt_matches(
                    payload,
                    active_node_id=new_owner,
                    runtime_binding=ctx.runtime_binding,
                )
            ),
            locked=False,
            phase="verify-rolling-owner-terminal",
        )
        ctx.wait_member(
            former,
            lambda payload: bool(
                payload.get("data_plane_mode") == "passive"
                and payload.get("observed_owner_node_id") == new_owner
                and payload.get("pending_operation_id") is None
                and payload.get("transfer_inhibition_operation_id") is None
            ),
            locked=False,
            phase="verify-rolling-standby-terminal",
        )
        journal.complete(rolling_upgrade.FINAL)
    active_successor = journal.state.with_status(
        VMHALifecycleStatus.ACTIVE,
        checkpoint="activation-complete",
    )
    journal.transition(active_successor)
    ctx.finish_attachments()
    ctx.result_report.verified(changed=True)
    print(
        f"[green]Rolling release upgrade completed: ownership remains on "
        f"{view.standby_node}; both members verified on the selected release.[/green]"
    )
    print("[green]Apply completed successfully.[/green]")
    return True
