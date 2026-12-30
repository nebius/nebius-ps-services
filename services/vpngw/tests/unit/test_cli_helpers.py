from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import shlex
import subprocess
import typing as t
from contextlib import nullcontext, redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import paramiko
import pytest
import typer
import yaml
from click import unstyle
from click.core import Command, Context
from grpc import StatusCode
from nebius.aio.service_error import RequestError
from rich import print as rich_print
from rich.console import Console
from tests import observed
from tests.sdk_boundary import cloud_client
from typer.core import TyperGroup
from typer.main import get_command
from typer.testing import CliRunner

from nebius_vpngw import vpngw_sa
from nebius_vpngw.agent.vm_ha.progress import planned_request_fingerprint
from nebius_vpngw.cli import (
    _COMMAND_EXAMPLES,
    _NEBIUS_REGION_HELP,
    _ROOT_HELP_EXAMPLES,
    _active_vm_ha_lifecycle_state,
    _add_configured_no_active_tunnel_rows,
    _apply_impl,
    _apply_operator_auth_token,
    _build_status_ssh_context,
    _canonical_digest,
    _configured_gateway_vms_exist,
    _detect_cross_connection_ecmp_warnings,
    _ensure_gateway_vms_exist,
    _existing_gateway_ssh_policy,
    _external_ips_assigned,
    _fetch_vm_ha_agent_status,
    _format_ecmp_warning_lines,
    _gateway_tunnel_uptime,
    _GatewayVMDiscoveryError,
    _ipsec_status_reports_no_active_tunnels,
    _list_status_routes,
    _mark_service_probe_recovered,
    _missing_standby_apply_approval_lines,
    _own_vm_manager,
    _parse_bgp_uptime,
    _plan_vm_ha_apply_convergence,
    _prepare_vm_ha_configured_passive_standby,
    _prepare_vm_ha_manual_failback_target,
    _prepare_vm_ha_planned_target,
    _read_vm_ha_planned_terminal_agent,
    _read_vm_ha_planned_terminal_cloud,
    _refresh_vm_ha_ssh_policy_after_compute,
    _registered_command_name,
    _render_vm_ha_status,
    _requested_apply_service_account_token,
    _require_vm_ha_manual_failover_target,
    _run_vm_ha_operator_command,
    _run_vm_ha_planned_transfer,
    _safe_vm_ha_reason,
    _select_existing_public_allocations,
    _serialize_explicit_vm_ha_apply,
    _should_prompt_add_routes_after_apply,
    _status_ssh_target_command,
    _tunnel_probe_retry_has_established_sa,
    _update_external_ips_in_yaml,
    _validate_vm_ha_agent_status,
    _validate_vm_ha_display_status,
    _validate_vm_ha_lifecycle_credential_transition,
    _validate_vm_ha_peer_rotation_preparation,
    _validate_vm_ha_planned_status,
    _vm_ha_activation_blockers,
    _vm_ha_activation_recovery_approval_state,
    _vm_ha_apply_order,
    _vm_ha_apply_order_for_owner,
    _vm_ha_bound_owner_node_id,
    _vm_ha_cloud_authority,
    _vm_ha_desired_approval_state,
    _vm_ha_failed_passive_replacement_plan,
    _vm_ha_initial_resource_bindings,
    _vm_ha_local_config_command,
    _vm_ha_member_failure_condition,
    _vm_ha_migration_plan_digest,
    _vm_ha_missing_standby_owner_refresh_required,
    _vm_ha_missing_standby_replacement_plan,
    _vm_ha_mtls_apply_operation_id,
    _vm_ha_observation_matches_bindings,
    _vm_ha_ordinary_migration_ssh_hosts,
    _vm_ha_ordinary_migration_ssh_import_hosts,
    _vm_ha_peer_channel_failure,
    _vm_ha_peer_channel_up,
    _vm_ha_planned_progress_observation,
    _vm_ha_planned_reproof_converging,
    _vm_ha_planned_terminal_runtime_binding,
    _vm_ha_ssh_trust_scope,
    _vm_ha_status_runtime_binding,
    _vm_ha_status_view,
    _VMHAAgentStatusPermanent,
    _VMHAAgentStatusStale,
    _VMHAApplyPlanningFailed,
    _VMHACloudAuthority,
    _VMHAMemberEvidence,
    _VMHAMissingStandbyReplacementPlan,
    _VMHAPlannedCutoverVerificationIncomplete,
    _VMHAPlannedCutoverVerificationUnavailable,
    _VMHAPlannedRedundancyRestorationError,
    _VMHAPlannedRestorationVerificationUnavailable,
    _VMHAPlannedTerminalContext,
    _VMHAPlannedTerminalObservationUnavailable,
    _VMHARemoteAgentUnavailable,
    _VMHAStatusSSHUnavailable,
    _vpn_gateway_status_table,
    _wait_for_vm_ha_agent_status,
    _wait_for_vm_ha_planned_transfer,
    _with_vm_manager_lifetimes,
    app,
    status,
)
from nebius_vpngw.config_loader import (
    GatewayGroupSpec,
    InstanceResolvedConfig,
    ResolvedDeploymentPlan,
    load_local_config,
)
from nebius_vpngw.deploy.route_manager import NebiusSDKRouteBackend
from nebius_vpngw.deploy.ssh_policy import (
    LegacyOrdinarySSHEnrollmentRequired,
    VMHAReplacementSSHIdentityProblem,
    VMHAReplacementSSHIdentityUnavailable,
    VMHASSHIdentityRotationIntent,
    VMHASSHTrustScope,
)
from nebius_vpngw.deploy.vm_diff import ChangeType, VMDiff
from nebius_vpngw.deploy.vm_ha_cloud import (
    AllocationOwner,
    AmbiguousHACloudError,
    InstanceCloudState,
    PermanentHACloudError,
    RetryableHACloudError,
)
from nebius_vpngw.deploy.vm_ha_identity import FormerVMHAProvenance
from nebius_vpngw.deploy.vm_ha_lifecycle import (
    VMHALifecycleMember,
    VMHALifecycleState,
    VMHALifecycleStatus,
    VMHALifecycleStore,
    VMHAMigrationTransaction,
    vm_ha_missing_standby_disk_name,
    vm_ha_missing_standby_replacement_effect,
    vm_ha_passive_replacement_binding_key,
)
from nebius_vpngw.deploy.vm_ha_package import VMHAAgentPackageError
from nebius_vpngw.deploy.vm_manager import PublicAllocationCandidate
from nebius_vpngw.nebius import auth as nebius_auth
from nebius_vpngw.nebius.auth import NebiusCLIAuthenticationError, VMHACredentialIdentityError
from nebius_vpngw.nebius.errors import FailureKind, NebiusReadUnavailable, has_failure
from nebius_vpngw.schema import HARole, RoutingMode, VMHARouteTarget, VMHARuntimeBinding


class _ContextManagedFake:
    _ordinary_ssh_preflight_snapshot = None
    _vm_ha_ssh_preflight_snapshot = None

    def inspect_ordinary_targets(self, names):
        return {
            name: ("compute-" + name, "203.0.113." + str(10 + int(name.rsplit("-", 1)[-1])))
            for name in names
        }

    def wait_for_vm_network(self, *args, **kwargs):
        return True

    def check_vm_health(self, *args, **kwargs):
        return {
            "reachable": True,
            "cloud_init_complete": True,
            "esp4_ready": True,
            "strongswan_installed": True,
            "frr_installed": True,
            "message": "ready",
        }

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc_value, _traceback) -> None:
        return None

    def prepare_ordinary_ssh_policy(self, *args, **kwargs):
        """Ordinary apply fakes opt out unless a test exercises the trust contract."""

        return None

    def vm_ha_ssh_trust_bindings(self, _spec, *, retained_hosts, **_kwargs):
        """Model the post-Compute exact-member trust interface by default."""

        return {hostname: (lambda: None) for hostname in retained_hosts}

    def ordinary_migration_ssh_imports(self, _spec, *, hostnames, **_kwargs):
        return {hostname: object() for hostname in hostnames}

    def set_ssh_policy(self, policy) -> None:
        self.ssh_policy = policy


class _ContextManagedNamespace(_ContextManagedFake, SimpleNamespace):
    pass


def test_nested_vm_manager_lifetime_remains_open_for_outer_command() -> None:
    events: list[str] = []

    class Manager:
        open = False

        def __enter__(self):
            self.open = True
            events.append("enter")
            return self

        def __exit__(self, _exc_type, _exc_value, _traceback) -> None:
            self.open = False
            events.append("exit")

    @_with_vm_manager_lifetimes
    def prepare() -> t.Callable[[], bool]:
        manager = _own_vm_manager(Manager())
        return lambda: manager.open

    @_with_vm_manager_lifetimes
    def run() -> bool:
        reader = prepare()
        events.append("observe")
        return reader()

    assert run() is True
    assert events == ["enter", "observe", "exit"]
    assert hasattr(_run_vm_ha_planned_transfer, "__wrapped__")


HELP_ENV = {"COLUMNS": "180", "LINES": "200"}
EXPECTED_ROOT_COMMANDS = (
    "create-config",
    "prep-network",
    "validate-config",
    "apply",
    "status",
    "support-bundle",
    "pair",
    "access",
    "prefer",
    "failover",
    "failback",
    "add-routes-local",
    "list-routes-local",
    "list-routes-remote",
    "restart-tunnel",
    "create-from-peer-config",
    "destroy",
)
EXPECTED_PUBLIC_COMMAND_PATHS = (
    ("create-config",),
    ("prep-network",),
    ("validate-config",),
    ("apply",),
    ("status",),
    ("support-bundle",),
    ("pair",),
    ("pair", "create-config"),
    ("pair", "apply"),
    ("pair", "status"),
    ("access",),
    ("access", "add-operator"),
    ("prefer",),
    ("prefer", "tunnel"),
    ("failover",),
    ("failover", "vm"),
    ("failover", "tunnel"),
    ("failback",),
    ("failback", "vm"),
    ("failback", "tunnel"),
    ("add-routes-local",),
    ("list-routes-local",),
    ("list-routes-remote",),
    ("restart-tunnel",),
    ("create-from-peer-config",),
    ("destroy",),
)


@pytest.fixture(autouse=True)
def _isolate_vm_ha_apply_identity_preflight(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Keep unrelated CLI orchestration tests below the online identity boundary."""

    monkeypatch.setattr(
        "nebius_vpngw.deploy.release_policy.require_targets", lambda *_a, **_k: None
    )

    # These orchestration tests already replace all cloud/guest transports.
    # Desired attachment effects and real SDK requests have their own boundary tests.
    from nebius_vpngw.deploy.apply_command import CommandJournal

    monkeypatch.setattr(
        "nebius_vpngw.deploy.apply_command.CommandJournal",
        lambda project, gateway, **kwargs: CommandJournal(
            project, gateway, root=kwargs.get("root", tmp_path / "apply" / project / gateway)
        ),
    )
    monkeypatch.setattr(
        "nebius_vpngw.deploy.security_group_apply.inspect_plan",
        lambda *_args, **_kwargs: {"desired_ids": [], "members": {}},
    )
    monkeypatch.setattr(
        "nebius_vpngw.deploy.security_group_apply.require_plan", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(
        "nebius_vpngw.deploy.security_group_apply.AttachmentJournal.pending", lambda _self: None
    )
    monkeypatch.setattr(
        "nebius_vpngw.deploy.ordinary_route_command.prepare", lambda *_args, **_kwargs: None
    )
    credentials = SimpleNamespace(
        service_account_id="service-account-test",
        project_id="project-test",
        resource_bindings=lambda: {},
        approval_records=lambda: [],
        by_node=lambda: {},
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli.inspect_managed_vm_ha_credentials",
        lambda **_kwargs: SimpleNamespace(
            action="reuse",
            command_action="reuse",
            project_id="project-test",
            gateway_name="nebius-vpn-gw",
            credentials=credentials,
            source_path=Path("/private/managed-vm-ha-credentials.json"),
            approval_record=lambda: {"action": "reuse"},
        ),
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli.ensure_managed_vm_ha_credentials",
        lambda managed_plan, **_kwargs: SimpleNamespace(
            credentials=managed_plan.credentials,
        ),
    )

    def release_runtime(_ssh, _target, _instance, _local, request):
        assert request["action"] == "release-runtime"
        return {"status": "verified"}

    monkeypatch.setattr("nebius_vpngw.deploy.ordinary_apply.remote", release_runtime)
    monkeypatch.setattr("nebius_vpngw.deploy.vm_ha_package.stage", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        "nebius_vpngw.deploy.ha_created_packages.prepare", lambda **kwargs: kwargs["artifact"]
    )
    from nebius_vpngw.deploy import package_recovery

    real_package_recovery = package_recovery.prepare

    def selected_package_owner(recovery, *, effect, members, **kwargs):
        # CLI orchestration fixtures below deliberately omit package envelopes.
        # Real guest/coordinator state machines are tested in their owner suites.
        if not members():
            return effect()
        return real_package_recovery(recovery, effect=effect, members=members, **kwargs)

    monkeypatch.setattr(package_recovery, "prepare", selected_package_owner)
    artifact = SimpleNamespace(
        path=Path("fixture-release.whl"), sha256="f" * 64, dependency_plans=(), capabilities=()
    )
    monkeypatch.setattr("nebius_vpngw.cli._unchanged_vm_ha_apply", lambda *args, **kwargs: False)
    monkeypatch.setattr(
        "nebius_vpngw.cli._plan_vm_ha_package_dependencies", lambda artifact, **kwargs: artifact
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._resolve_vm_ha_agent_artifact",
        lambda _ssh_policy: artifact,
    )


def _public_command_paths(
    command: Command,
    prefix: tuple[str, ...] = (),
) -> list[tuple[str, ...]]:
    if not isinstance(command, TyperGroup):
        return []
    ctx = Context(command)
    paths: list[tuple[str, ...]] = []
    for name in command.list_commands(ctx):
        child = command.get_command(ctx, name)
        assert child is not None
        if child.hidden:
            continue
        path = (*prefix, name)
        paths.append(path)
        paths.extend(_public_command_paths(child, path))
    return paths


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("Security Associations (0 up, 0 connecting):\n  none\n", True),
        ("no active connections\n", True),
        ("peer[1]: ESTABLISHED 1 minute ago\n", False),
        ("Security Associations (0 up, 0 connecting):\n", False),
    ],
)
def test_ipsec_status_distinguishes_cold_standby_from_parse_failure(
    output: str, expected: bool
) -> None:
    assert _ipsec_status_reports_no_active_tunnels(output) is expected


def test_vm_ha_binding_preflight_defers_standalone_resource_to_exact_sdk_read() -> None:
    observation = {"members": [], "route_targets": []}

    assert _vm_ha_observation_matches_bindings(
        observation,
        {"disk:nebius-vpn-gw-1": "disk-1"},
    )
    assert not _vm_ha_observation_matches_bindings(
        observation,
        {"compute:nebius-vpn-gw-1": "compute-1"},
    )


def _lifecycle_state(
    *, status: VMHALifecycleStatus = VMHALifecycleStatus.ACTIVE
) -> VMHALifecycleState:
    transaction = VMHAMigrationTransaction(
        operation_id="test-operation",
        approval_kind="migration",
        approval_digest="a" * 64,
        desired_state_digest="b" * 64,
        current_state_digest="c" * 64,
        checkpoint="fixture",
        pending_effect=None,
        completed_effects=(),
        resource_bindings=(("shared-allocation-id", "shared-private"),),
        revision=1,
        predecessor_sha256=None,
    )
    return VMHALifecycleState(
        status=status,
        project_id="project-test",
        gateway_name="nebius-vpn-gw",
        cluster_id="cluster",
        allocation_id="shared-private",
        allocation_name="nebius-vpn-gw-cluster-shared-private-ip",
        members=(
            VMHALifecycleMember(
                instance_index=0,
                instance_name="nebius-vpn-gw-0",
                node_id="node-active",
                role="active",
                compute_id="compute-0",
                network_interface_name="eth0",
                public_ip="203.0.113.10",
                compute_revision="11",
                disk_id="disk-0",
                network_interface_subnet_id="subnet-1",
                primary_allocation_id="primary-0",
                public_allocation_id="public-0",
                alias_allocation_ids=("shared-private",),
            ),
            VMHALifecycleMember(
                instance_index=1,
                instance_name="nebius-vpn-gw-1",
                node_id="node-passive",
                role="passive",
                compute_id="compute-1",
                network_interface_name="eth0",
                public_ip="203.0.113.11",
                compute_revision="12",
                disk_id="disk-1",
                network_interface_subnet_id="subnet-1",
                primary_allocation_id="primary-1",
                public_allocation_id="public-1",
            ),
        ),
        route_runtime_id="route-runtime",
        route_targets=("route-table-1:10.0.0.0/8",),
        transaction=transaction,
    )


def _runtime_credential_bindings(
    *, service_account_id: str = "service-account-test", authorized_key_id: str = "key-a"
) -> dict[str, str]:
    return {
        "credential-authorized-key:node-active": authorized_key_id,
        "credential-authorized-key:node-passive": authorized_key_id,
        "credential-service-account:node-active": service_account_id,
        "credential-service-account:node-passive": service_account_id,
        "credential-sha256:node-active": "d" * 64,
        "credential-sha256:node-passive": "d" * 64,
    }


def _runtime_credentials(
    *, service_account_id: str = "service-account-test", authorized_key_id: str = "key-a"
) -> SimpleNamespace:
    bindings = _runtime_credential_bindings(
        service_account_id=service_account_id,
        authorized_key_id=authorized_key_id,
    )
    return SimpleNamespace(
        service_account_id=service_account_id,
        resource_bindings=lambda: bindings,
    )


def _lifecycle_with_credential_bindings(
    *,
    status: VMHALifecycleStatus,
    bindings: dict[str, str],
) -> VMHALifecycleState:
    state = _lifecycle_state(status=status)
    assert state.transaction is not None
    transaction = replace(
        state.transaction,
        resource_bindings=tuple(
            sorted(
                {
                    **dict(state.transaction.resource_bindings),
                    **bindings,
                }.items()
            )
        ),
    )
    return replace(state, transaction=transaction)


def test_active_vm_ha_lifecycle_rejects_missing_credential_bindings() -> None:
    with pytest.raises(ValueError, match="binding is incomplete"):
        _validate_vm_ha_lifecycle_credential_transition(
            _lifecycle_state(),
            _runtime_credentials(),
        )


def test_active_vm_ha_lifecycle_rejects_authorized_key_rotation() -> None:
    state = _lifecycle_with_credential_bindings(
        status=VMHALifecycleStatus.ACTIVE,
        bindings=_runtime_credential_bindings(authorized_key_id="key-old"),
    )

    with pytest.raises(ValueError, match="identity changed"):
        _validate_vm_ha_lifecycle_credential_transition(
            state,
            _runtime_credentials(authorized_key_id="key-new"),
        )


def test_active_vm_ha_lifecycle_rejects_service_account_rebinding() -> None:
    state = _lifecycle_with_credential_bindings(
        status=VMHALifecycleStatus.ACTIVE,
        bindings=_runtime_credential_bindings(service_account_id="service-account-old"),
    )
    credentials = _runtime_credentials(service_account_id="service-account-new")

    with pytest.raises(ValueError, match="identity changed"):
        _validate_vm_ha_lifecycle_credential_transition(
            state,
            credentials,
        )


@pytest.mark.parametrize(
    "status",
    (VMHALifecycleStatus.PROVISIONING, VMHALifecycleStatus.ACTIVATING),
)
def test_pending_vm_ha_lifecycle_requires_exact_credential_identity(
    status: VMHALifecycleStatus,
) -> None:
    credentials = _runtime_credentials()

    with pytest.raises(ValueError, match="binding is incomplete"):
        _validate_vm_ha_lifecycle_credential_transition(
            _lifecycle_state(status=status),
            credentials,
        )

    state = _lifecycle_with_credential_bindings(
        status=status,
        bindings=_runtime_credential_bindings(),
    )
    _validate_vm_ha_lifecycle_credential_transition(
        state,
        credentials,
    )


def test_vm_ha_lifecycle_rejects_partial_credential_binding() -> None:
    state = _lifecycle_with_credential_bindings(
        status=VMHALifecycleStatus.ACTIVE,
        bindings={"credential-service-account:node-active": "service-account-test"},
    )

    with pytest.raises(ValueError, match="binding is incomplete"):
        _validate_vm_ha_lifecycle_credential_transition(
            state,
            _runtime_credentials(),
        )


def test_load_local_config_drops_unset_gateway_group_network_id_placeholder(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    sample_config["gateway_group"]["network_id"] = "${NETWORK_ID}"
    config_path = tmp_path / "placeholder.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")

    loaded = load_local_config(config_path)

    assert loaded["gateway_group"]["network_id"] is None


def test_update_external_ips_replaces_indentless_sequence(tmp_path: Path) -> None:
    path = tmp_path / "indentless.config.yaml"
    original = {
        "gateway_group": {
            "name": "gateway",
            "external_ips": [["198.51.100.5"], []],
            "network_id": "network-a",
        }
    }
    path.write_text(yaml.safe_dump(original, sort_keys=False), encoding="utf-8")
    desired = [["198.51.100.5"], ["203.0.113.20"]]
    _update_external_ips_in_yaml(path, desired)
    assert yaml.safe_load(path.read_text()) == {
        "gateway_group": {**original["gateway_group"], "external_ips": desired}
    }
    first = path.read_bytes()
    assert not _update_external_ips_in_yaml(path, desired)
    assert path.read_bytes() == first


@pytest.mark.parametrize("observed_name", ["vpn-10", "site-vpn-1", "vpn-1-backup", "vpn-1"])
def test_remote_restart_requires_exact_tunnel_identity(observed_name: str) -> None:
    from tests.unit.test_ipsec_observation import sas

    from nebius_vpngw.cli import _build_remote_tunnel_restart_script

    namespace = {"__name__": "restart_helper_test"}
    # The remote bootstrap installs guest-only modules; do not leak them into
    # subsequent local CLI or packaging tests in this interpreter.
    with patch.dict("sys.modules"):
        exec(_build_remote_tunnel_restart_script(), namespace)
        observer = namespace["_module"].observation
        assert observer.child_ready(sas(name=observed_name), "vpn-1", 100) is (
            observed_name == "vpn-1"
        )


def test_status_ipsec_fallback_does_not_borrow_another_bgp_peer(tmp_path, monkeypatch):
    from nebius_vpngw import cli

    cfg = {
        "connections": [
            {
                "name": "bgp-site",
                "routing_mode": "bgp",
                "tunnels": [
                    {"name": "known", "inner_remote_ip": "169.254.1.2"},
                    {"name": "missing", "inner_remote_ip": "169.254.2.2"},
                ],
            },
            {"name": "static-site", "routing_mode": "static", "tunnels": [{"name": "static"}]},
        ]
    }
    instance = SimpleNamespace(
        hostname="gateway-0", external_ip="192.0.2.100", config_yaml=yaml.safe_dump(cfg)
    )
    plan = SimpleNamespace(
        vm_ha=None,
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-test1"),
        iter_instance_configs=lambda: (instance,),
    )
    manager = _ContextManagedNamespace(
        _get_client=lambda: None, get_vm_public_ip=lambda _: instance.external_ip
    )
    table = _vpn_gateway_status_table()

    def run_command(command, **_kwargs):
        remote = command[-1]
        if "summary json" in remote:
            payload = {
                "peers": {
                    "169.254.1.2": {
                        "state": "Established",
                        "peerUptime": "00:01:00",
                    }
                }
            }
            return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")
        if "<vici-probe>" in remote:
            from tests.unit.test_ipsec_observation import event

            from nebius_vpngw.ipsec_observation import Inventory

            output = Inventory.from_events(
                [
                    event(name=name, uid=str(i + 1), ifid=f"{100 + i:08x}")
                    for i, name in enumerate(("known", "missing", "static"))
                ]
            ).json()
            return SimpleNamespace(returncode=0, stdout=output, stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="unavailable")

    monkeypatch.setattr(cli, "_resolve_local_config", lambda *a, **k: tmp_path / "config.yaml")
    monkeypatch.setattr(cli, "_load_config_with_region_override", lambda *a, **k: cfg)
    monkeypatch.setattr(cli, "merge_with_peer_configs", lambda *a: plan)
    monkeypatch.setattr(cli, "_ensure_authentication", lambda **k: None)
    monkeypatch.setattr(cli, "VMManager", lambda **k: manager)
    monkeypatch.setattr(
        cli, "_build_status_ssh_context", lambda *a, **k: SimpleNamespace(unavailable_members=())
    )
    monkeypatch.setattr(cli, "_status_ssh_target_command", lambda *a, **k: ["ssh"])
    monkeypatch.setattr(cli, "_render_packet_health", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_vpn_gateway_status_table", lambda: table)
    monkeypatch.setattr(subprocess, "run", run_command)
    monkeypatch.setattr(
        subprocess, "Popen", Mock(side_effect=AssertionError("unexpected external process"))
    )
    status(local_config_file=tmp_path / "config.yaml", project_id=None, region=None)
    bgp_by_tunnel = {
        str(row[0]): str(row[4])
        for row in zip(*(column._cells for column in table.columns), strict=True)
    }
    assert bgp_by_tunnel["known"] == "[green]Established[/green]"
    assert bgp_by_tunnel["missing"] == "-"
    assert bgp_by_tunnel["static"] == "-"


def test_update_external_ips_in_yaml_is_idempotent(tmp_path: Path) -> None:
    config_path = tmp_path / "rewrite.config.yaml"
    config_path.write_text(
        "\n".join(
            [
                "gateway_group:",
                '  name: "nebius-vpn-gw"',
                "  instance_count: 1",
                "  external_ips: []",
                '  # network_id: "vpcnetwork-abc123def456"',
                "  subnet:",
                '    name: "vpngw-subnet"',
                "    cidr: null",
                "    prefix_length: 24",
                "",
            ]
        ),
        encoding="utf-8",
    )

    external_ips = [["203.0.113.10"]]

    _update_external_ips_in_yaml(config_path, external_ips)
    first_render = config_path.read_text(encoding="utf-8")

    _update_external_ips_in_yaml(config_path, external_ips)
    second_render = config_path.read_text(encoding="utf-8")

    assert second_render == first_render
    assert '  external_ips:\n    - ["203.0.113.10"]\n' in first_render
    assert '  # network_id: "vpcnetwork-abc123def456"\n  subnet:\n' in first_render
    assert config_path.stat().st_mode & 0o777 == 0o600


def test_update_external_ips_targets_only_gateway_group_and_replaces_atomically(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "targeted.config.yaml"
    original = """external_ips:
  - [\"198.51.100.5\"]
gateway_group:
  name: nebius-vpn-gw
  instance_count: 1
  external_ips: []
  subnet:
    name: vpngw-subnet
"""
    config_path.write_text(original, encoding="utf-8")

    _update_external_ips_in_yaml(config_path, [["203.0.113.10"]])

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert payload["external_ips"] == [["198.51.100.5"]]
    assert payload["gateway_group"]["external_ips"] == [["203.0.113.10"]]

    preserved = config_path.read_text(encoding="utf-8")
    original_link = os.link

    def fail_candidate(source, destination):
        if Path(source).name == "expected":
            return original_link(source, destination)
        raise OSError("publication failure")

    with (
        patch("nebius_vpngw.cli.os.link", side_effect=fail_candidate),
        pytest.raises(OSError, match="publication failed"),
    ):
        _update_external_ips_in_yaml(config_path, [["203.0.113.20"]])
    assert config_path.read_text(encoding="utf-8") == preserved
    assert list(tmp_path.iterdir()) == [config_path]


def test_update_external_ips_replaces_blank_and_comment_separated_sequence(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "formatted.config.yaml"
    config_path.write_text(
        """gateway_group:
  name: nebius-vpn-gw
  instance_count: 2
  external_ips:
    - [\"198.51.100.5\"]

    # The second VM was intentionally left empty.
    - []
  subnet:
    name: vpngw-subnet
""",
        encoding="utf-8",
    )

    _update_external_ips_in_yaml(
        config_path,
        [["203.0.113.10"], ["203.0.113.20"]],
    )

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert payload["gateway_group"]["external_ips"] == [
        ["203.0.113.10"],
        ["203.0.113.20"],
    ]


def test_external_ips_assigned_ignores_placeholders() -> None:
    assert not _external_ips_assigned([["${VPNGW_IP}"], []])
    assert _external_ips_assigned([["203.0.113.10"], []])


def test_existing_public_ip_selector_defaults_to_distinct_ha_assignments() -> None:
    console = Console(record=True, width=140)
    candidates = [
        PublicAllocationCandidate(
            allocation_id="allocation-1",
            name="reserved-a",
            address="203.0.113.10",
            resource_version=1,
        ),
        PublicAllocationCandidate(
            allocation_id="allocation-2",
            name="reserved-b",
            address="203.0.113.20",
            resource_version=2,
        ),
    ]

    with (
        patch("nebius_vpngw.cli.typer.prompt", side_effect=["existing", "2"]) as prompt,
        patch("nebius_vpngw.cli.typer.confirm", return_value=True) as confirm,
    ):
        matrix, selected = _select_existing_public_allocations(
            console,
            gateway_group={"vm_ha": {"enabled": True}},
            desired_matrix=[[], []],
            candidates=candidates,
        )

    assert matrix == [["203.0.113.20"], ["203.0.113.10"]]
    assert selected[(0, 0)].allocation_id == "allocation-2"
    assert selected[(1, 0)].allocation_id == "allocation-1"
    assert "initial active" in prompt.call_args_list[1].args[0]
    assert "initial passive" in confirm.call_args.args[0]


def test_existing_public_ip_selector_can_leave_missing_slots_on_auto() -> None:
    candidate = PublicAllocationCandidate(
        allocation_id="allocation-1",
        name="reserved-a",
        address="203.0.113.10",
        resource_version=1,
    )

    with patch("nebius_vpngw.cli.typer.prompt", return_value="auto"):
        matrix, selected = _select_existing_public_allocations(
            Console(record=True),
            gateway_group={},
            desired_matrix=[[]],
            candidates=[candidate],
        )

    assert matrix == [[]]
    assert selected == {}


def test_external_ip_yaml_update_rejects_symlink_and_fingerprint_race(tmp_path: Path) -> None:
    target = tmp_path / "target.config.yaml"
    target.write_text("gateway_group:\n  external_ips: []\n", encoding="utf-8")
    link = tmp_path / "link.config.yaml"
    link.symlink_to(target)

    with pytest.raises(OSError):
        _update_external_ips_in_yaml(link, [["203.0.113.10"]])
    assert target.read_text(encoding="utf-8") == "gateway_group:\n  external_ips: []\n"

    from nebius_vpngw import cli as cli_module

    source_text = target.read_text(encoding="utf-8")
    fingerprint = cli_module._file_fingerprint(target)
    target.write_text('gateway_group:\n  external_ips: [["198.51.100.5"]]\n', encoding="utf-8")
    with pytest.raises(OSError, match="changed"):
        _update_external_ips_in_yaml(
            target,
            [["203.0.113.10"]],
            expected_fingerprint=fingerprint,
            source_text=source_text,
        )
    assert "198.51.100.5" in target.read_text(encoding="utf-8")


def test_prep_network_help_and_interactive_flags() -> None:
    help_result = CliRunner().invoke(app, ["prep-network", "--help"])
    help_output = unstyle(help_result.output)
    assert help_result.exit_code == 0
    assert "--interactive" in help_output
    assert "--no-interactive" in help_output

    conflict = CliRunner().invoke(
        app,
        ["prep-network", "--interactive", "--no-interactive"],
    )
    conflict_output = unstyle(conflict.output)
    assert conflict.exit_code == 2
    assert "cannot be used together" in conflict_output


@pytest.fixture
def ordinary_deployment_boundary(monkeypatch, tmp_path):
    """Isolate deployment I/O in tests of trust, IAM, readiness and HA removal.

    The real plan/approval/receipt path is exercised in test_ordinary_apply.py.
    These tests retain their original host-push spies after successful readiness.
    """
    monkeypatch.setattr(
        "nebius_vpngw.deploy.release_policy.require_targets", lambda *_a, **_k: None
    )
    from nebius_vpngw import cli
    from nebius_vpngw.deploy import ordinary_apply

    pinned = tmp_path / "mock-agent.whl"
    pinned.write_bytes(b"unit-test artifact")
    original_pin = ordinary_apply.pin_agent_artifact
    monkeypatch.setattr(
        ordinary_apply,
        "pin_agent_artifact",
        lambda ssh, instances, local, lifetimes: (
            original_pin(ssh, instances, local, lifetimes)
            if any(
                "replay_window" in t
                for c in local.get("connections", [])
                for t in c.get("tunnels", [])
            )
            else pinned
        ),
    )

    monkeypatch.setattr(
        cli,
        "_prepare_ordinary_apply",
        lambda *args, **kwargs: (
            {},
            {},
            False,
            SimpleNamespace(
                resumed=False,
                plan=SimpleNamespace(effects=()),
                approval=None,
                routes=None,
                publication=None,
            ),
        ),
    )
    monkeypatch.setattr(
        ordinary_apply,
        "inspect_plan",
        lambda ssh, target, instance, local, **kwargs: SimpleNamespace(
            target=target,
            instance=instance,
            target_identity=kwargs["target_identity"],
            observation={"config_sha256": None},
            noop=False,
            close=lambda: None,
        ),
    )
    monkeypatch.setattr(
        ordinary_apply,
        "execute_plan",
        lambda ssh, prepared, local, **kwargs: ssh.push_config_and_reload(
            prepared.target, prepared.instance, local, fail_closed=True
        ),
    )
    monkeypatch.setattr(ordinary_apply, "stage_plan", lambda *args, **kwargs: None)


@pytest.fixture
def approved_disruption(monkeypatch):
    """An operator explicitly accepts the new boundary in HA effect-owner tests."""
    from nebius_vpngw import cli

    monkeypatch.setattr(cli, "_approve_disruption", lambda *args, **kwargs: True)


def _static_route_plan() -> ResolvedDeploymentPlan:
    return ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=1,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        gateway={"local_prefixes": ["10.0.0.0/16"]},
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            )
        ],
        manage_routes=True,
    )


def _gateway_discovery_error(code: StatusCode) -> RequestError:
    return RequestError(  # type: ignore[arg-type]
        SimpleNamespace(code=code)
    )


def _gateway_discovery_plan(
    *instance_names: str,
    vm_ha: object | None = None,
) -> SimpleNamespace:
    instances = tuple(SimpleNamespace(hostname=name, external_ip=None) for name in instance_names)
    return SimpleNamespace(
        gateway_group=SimpleNamespace(
            security_group_ids=(), name="nebius-vpn-gw", region="eu-test1"
        ),
        vm_ha=vm_ha,
        iter_instance_configs=lambda: instances,
    )


def _configured_gateway_response(name: str) -> object:
    return observed.instance_message(id=f"compute-{name}", name=name, parent_id="project-test")


def test_status_route_inventory_reads_every_page_before_rendering(monkeypatch) -> None:
    from nebius.api.nebius.vpc import v1 as vpc

    requests = []

    def list_page(request: vpc.ListRoutesRequest) -> SimpleNamespace:
        requests.append(request)
        route = observed.route_message(id=f"route-{len(requests)}", parent_id=request.parent_id)
        return SimpleNamespace(
            items=[route],
            next_page_token="next" if not request.page_token else "",
        )

    monkeypatch.setattr(vpc, "RouteServiceClient", lambda _sdk: SimpleNamespace(list=list_page))

    routes = _list_status_routes(cloud_client(), route_table_id="route-table-1")

    assert [route.id for route in routes] == ["route-1", "route-2"]
    assert [request.page_token for request in requests] == ["", "next"]
    assert all(request.parent_id == "route-table-1" for request in requests)
    assert all(request.page_size == 1000 for request in requests)


def test_status_route_inventory_fails_as_unavailable_after_an_earlier_page(monkeypatch) -> None:
    from nebius.api.nebius.vpc import v1 as vpc

    def list_page(request: vpc.ListRoutesRequest) -> SimpleNamespace:
        if not request.page_token:
            return SimpleNamespace(items=[object()], next_page_token="next")
        raise RuntimeError("provider detail")

    monkeypatch.setattr(vpc, "RouteServiceClient", lambda _sdk: SimpleNamespace(list=list_page))

    with pytest.raises(RuntimeError, match="^Status route inventory is unavailable$"):
        _list_status_routes(cloud_client(), route_table_id="route-table-1")


def test_configured_gateway_vms_exist_uses_exact_names_until_one_exists() -> None:
    service = Mock()
    service.list.return_value.wait.return_value = SimpleNamespace(items=[], next_page_token="")
    service.get_by_name.side_effect = [
        SimpleNamespace(wait=Mock(side_effect=_gateway_discovery_error(StatusCode.NOT_FOUND))),
        SimpleNamespace(wait=Mock(return_value=_configured_gateway_response("nebius-vpn-gw-1"))),
    ]

    with patch(
        "nebius.api.nebius.compute.v1.InstanceServiceClient",
        return_value=service,
    ):
        assert _configured_gateway_vms_exist(
            cloud_client(),
            project_id="project-test",
            instance_names=("nebius-vpn-gw-0", "nebius-vpn-gw-1"),
        )

    assert [
        (call.args[0].parent_id, call.args[0].name) for call in service.get_by_name.call_args_list
    ] == [
        ("project-test", "nebius-vpn-gw-0"),
        ("project-test", "nebius-vpn-gw-1"),
    ]
    service.list.assert_called_once()


def test_configured_gateway_vms_exist_returns_false_only_when_all_are_absent() -> None:
    service = Mock()
    service.list.return_value.wait.return_value = SimpleNamespace(items=[], next_page_token="")
    service.get_by_name.side_effect = [
        SimpleNamespace(wait=Mock(side_effect=_gateway_discovery_error(StatusCode.NOT_FOUND))),
        SimpleNamespace(wait=Mock(side_effect=_gateway_discovery_error(StatusCode.NOT_FOUND))),
    ]

    with patch(
        "nebius.api.nebius.compute.v1.InstanceServiceClient",
        return_value=service,
    ):
        assert not _configured_gateway_vms_exist(
            cloud_client(),
            project_id="project-test",
            instance_names=("nebius-vpn-gw-0", "nebius-vpn-gw-1"),
        )


def test_configured_gateway_vms_exist_accepts_an_immediate_exact_response() -> None:
    service = Mock()
    service.get_by_name.return_value = _configured_gateway_response("nebius-vpn-gw-0")

    with patch(
        "nebius.api.nebius.compute.v1.InstanceServiceClient",
        return_value=service,
    ):
        assert _configured_gateway_vms_exist(
            cloud_client(),
            project_id="project-test",
            instance_names=("nebius-vpn-gw-0",),
        )


@pytest.mark.parametrize(
    "provider_error",
    (
        _gateway_discovery_error(StatusCode.UNAUTHENTICATED),
        RuntimeError("NOT_FOUND from an untyped provider boundary"),
    ),
)
def test_configured_gateway_vms_exist_fails_closed_on_query_errors(
    provider_error: BaseException,
) -> None:
    service = Mock()
    service.get_by_name.return_value = SimpleNamespace(wait=Mock(side_effect=provider_error))

    with (
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(_GatewayVMDiscoveryError) as raised,
    ):
        _configured_gateway_vms_exist(
            cloud_client(),
            project_id="project-test",
            instance_names=("nebius-vpn-gw-0",),
        )

    assert str(raised.value) == "Unable to query configured gateway VMs."
    assert isinstance(raised.value.__cause__, NebiusReadUnavailable)
    assert raised.value.__cause__.__cause__ is provider_error
    assert "untyped provider boundary" not in str(raised.value)


@pytest.mark.parametrize(
    "response",
    (
        None,
        observed.instance_message(id="", parent_id="", name=""),
        observed.instance_message(parent_id="project-test", name=""),
        observed.instance_message(parent_id="project-test", name="stale-prefix-match-0"),
    ),
)
def test_configured_gateway_vms_exist_rejects_missing_or_inexact_identity(
    response: object,
) -> None:
    service = Mock()
    service.get_by_name.return_value = response

    with (
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(
            _GatewayVMDiscoveryError,
            match=r"^Unable to query configured gateway VMs\.$",
        ),
    ):
        _configured_gateway_vms_exist(
            cloud_client(),
            project_id="project-test",
            instance_names=("nebius-vpn-gw-0",),
        )


def test_ensure_gateway_vms_exist_accepts_one_exact_configured_vm() -> None:
    service = Mock()
    service.get_by_name.return_value = _configured_gateway_response("nebius-vpn-gw-0")
    manager = _ContextManagedNamespace(_get_client=cloud_client)

    with (
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
    ):
        _ensure_gateway_vms_exist(
            _static_route_plan(),
            project_id="project-test",
            region="eu-test1",
            auth_token=None,
            tenant_id=None,
            action="list local routes",
        )


def test_ensure_gateway_vms_exist_preserves_absent_exit_contract(capsys) -> None:
    service = Mock()
    service.list.return_value.wait.return_value = SimpleNamespace(items=[], next_page_token="")
    service.get_by_name.return_value = SimpleNamespace(
        wait=Mock(side_effect=_gateway_discovery_error(StatusCode.NOT_FOUND))
    )
    manager = _ContextManagedNamespace(_get_client=cloud_client)

    with (
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(typer.Exit) as raised,
    ):
        _ensure_gateway_vms_exist(
            _static_route_plan(),
            project_id="project-test",
            region="eu-test1",
            auth_token=None,
            tenant_id=None,
            action="list local routes",
        )

    output = capsys.readouterr().out
    assert raised.value.exit_code == 1
    assert "No configured gateway VMs found." in output
    assert "nebius-vpngw apply" in output


def test_ensure_gateway_vms_exist_sanitizes_query_failure(capsys) -> None:
    provider_error = RuntimeError("PRIVATE_PROVIDER_DETAIL")
    service = Mock()
    service.get_by_name.return_value = SimpleNamespace(wait=Mock(side_effect=provider_error))
    manager = _ContextManagedNamespace(_get_client=cloud_client)

    with (
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(typer.Exit) as raised,
    ):
        _ensure_gateway_vms_exist(
            _static_route_plan(),
            project_id="project-test",
            region="eu-test1",
            auth_token=None,
            tenant_id=None,
            action="list local routes",
        )

    output = capsys.readouterr().out
    assert raised.value.exit_code == 1
    assert "Unable to query configured gateway VMs." in output
    assert "PRIVATE_PROVIDER_DETAIL" not in output


def test_should_prompt_add_routes_after_initial_static_creation() -> None:
    plan = _static_route_plan()
    changes = [
        (
            "nebius-vpn-gw-0",
            VMDiff(
                change_type=ChangeType.SAFE,
                differences=["VM does not exist (will create)"],
                destructive_fields=[],
            ),
        )
    ]

    assert _should_prompt_add_routes_after_apply(plan, changes, recreate_gw=False)
    assert not _should_prompt_add_routes_after_apply(plan, changes, recreate_gw=True)


def test_missing_standby_direct_apply_points_to_vm_ha_without_claiming_a_digest(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "config dir" / "gateway's config.yaml"

    refusal, next_action = _missing_standby_apply_approval_lines(config_path)

    assert (
        refusal == "Missing standby replacement must be approved through the current HA apply plan."
    )
    assert "digest" not in refusal
    assert next_action == (
        "Next: run nebius-vpngw apply --local-config-file "
        f"{shlex.quote(str(config_path))} to create the missing non-owner VM."
    )


def test_apply_prints_add_routes_hint_after_initial_static_creation(
    ordinary_deployment_boundary, tmp_path: Path
) -> None:
    config_path = tmp_path / "static.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    changes = [
        (
            "nebius-vpn-gw-0",
            VMDiff(
                change_type=ChangeType.SAFE,
                differences=["VM does not exist (will create)"],
                destructive_fields=[],
            ),
        )
    ]
    manager_events: list[str] = []

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            manager_events.append("construct")

        def __enter__(self):
            manager_events.append("enter")
            return self

        def __exit__(self, *_args) -> None:
            manager_events.append("exit")

        def discover_former_vm_ha_candidate_members(
            self, spec, *, allow_unmarked_runtime_probe=False
        ):
            return {}

        def check_changes(self, spec) -> list[tuple[str, VMDiff]]:
            return changes

        def ensure_group(self, spec, recreate=False, local_prefixes=None) -> dict[str, str]:
            return {item.hostname: item.external_ip for item in plan.iter_instance_configs()}

    class FakeSSHPush:
        def deactivate_vm_ha(self, target, cfg) -> bool:
            return False

        def push_config_and_reload(self, target, inst_cfg, cfg, *, fail_closed=False) -> None:
            return None

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 0
    assert "Apply completed successfully." in result.stdout
    assert "IMPORTANT: For static routing, run:" in result.stdout
    assert "add-routes-local --local-config-file" in result.stdout
    assert "<your-config.yaml>" not in result.stdout
    assert manager_events == [
        "construct",
        "enter",
        "construct",
        "enter",
        "exit",
        "exit",
    ]


def test_apply_missing_attached_disk_stops_before_deployment(
    ordinary_deployment_boundary, tmp_path: Path
) -> None:
    from nebius_vpngw.deploy.vm_manager import VMManager

    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    manager = VMManager(project_id="project-test", region="eu-west1")
    service = Mock()
    service.get.return_value.wait.side_effect = _gateway_discovery_error(StatusCode.NOT_FOUND)

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, **_kwargs):
            pass

        def check_changes(self, spec):
            return manager.check_changes(spec)

        ensure_group = Mock()

    vm = observed.instance(parent_id="project-test", boot_disk_id="disk-attached")
    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=_static_route_plan()),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch.object(manager, "_get_client", return_value=cloud_client()),
        patch.object(manager, "_get_vm_by_name", return_value=vm),
        patch("nebius.api.nebius.compute.v1.DiskServiceClient", return_value=service),
        patch("nebius_vpngw.cli.SSHPush") as push,
        patch("nebius_vpngw.cli.publish_vm_ha_ssh_trust") as publish,
    ):
        result = CliRunner().invoke(app, ["apply", "-c", str(config_path)])

    assert result.exit_code != 0
    assert "attached boot disk is unavailable" in result.output
    assert "Apply completed successfully" not in result.stdout
    assert "VM does not exist" not in result.stdout
    FakeVMManager.ensure_group.assert_not_called()
    push.assert_called_once_with()  # local artifact admission only; no connection
    publish.assert_not_called()
    service.create.assert_not_called()
    manager.close()


def test_ordinary_apply_publishes_prepinned_trust_before_compute_mutation(
    ordinary_deployment_boundary,
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {
            "vm_spec": {
                "ssh_username": "operator",
                "ssh_private_key_path": str(tmp_path / "id_ed25519"),
                "ssh_public_key": "ssh-ed25519 fixture",
            }
        },
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    changes = [
        (
            "nebius-vpn-gw-0",
            VMDiff(
                change_type=ChangeType.SAFE,
                differences=["VM does not exist (will create)"],
                destructive_fields=[],
            ),
        )
    ]
    policy = SimpleNamespace(managed_action="create")
    trace: list[str] = []

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            self.policy = kwargs.get("ssh_policy")
            trace.append("construct-runtime" if self.policy is policy else "construct-discovery")

        def prepare_ordinary_ssh_policy(self, spec, instances, **kwargs):
            assert kwargs["trust_scope"].cluster_id == "ordinary-v1"
            assert kwargs["management_public_key"] == "ssh-ed25519 fixture"
            assert kwargs["username"] == "operator"
            trace.append("preflight")
            return policy

        def check_changes(self, spec):
            trace.append("check-changes")
            return changes

        def ensure_group(self, spec, recreate=False, local_prefixes=None):
            assert self.policy is policy
            trace.append("ensure-group")
            return {item.hostname: item.external_ip for item in plan.iter_instance_configs()}

    class FakeSSHPush:
        def deactivate_vm_ha(self, target, cfg) -> bool:
            return False

        def push_config_and_reload(self, target, inst_cfg, cfg, *, fail_closed=False) -> None:
            return None

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
        patch(
            "nebius_vpngw.cli.publish_vm_ha_ssh_trust",
            side_effect=lambda selected: trace.append(
                "publish" if selected is policy else "publish-wrong-policy"
            ),
        ),
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 0, result.stdout
    assert trace.index("preflight") < trace.index("check-changes")
    assert trace.index("check-changes") < trace.index("publish")
    assert trace.index("publish") < trace.index("construct-runtime")
    assert trace.index("construct-runtime") < trace.index("ensure-group")


def test_ordinary_dry_run_runs_trust_preflight_without_effects(
    ordinary_deployment_boundary, tmp_path: Path
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {
            "vm_spec": {
                "ssh_public_key": "ssh-ed25519 fixture",
            }
        },
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    trace: list[str] = []
    policy = SimpleNamespace(managed_action=None)

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            trace.append("construct")

        def prepare_ordinary_ssh_policy(self, spec, instances, **kwargs):
            assert kwargs["dry_run"] is True
            trace.append("preflight")
            return policy

        def check_changes(self, spec):
            trace.append("check-changes")
            return []

        def ensure_group(self, *args, **kwargs):
            raise AssertionError("dry-run must not provision")

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=_static_route_plan()),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.publish_vm_ha_ssh_trust") as publish_trust,
        patch("nebius_vpngw.cli.SSHPush") as ssh_push,
    ):
        result = CliRunner().invoke(
            app,
            ["apply", "--local-config-file", str(config_path), "--dry-run"],
        )

    assert result.exit_code == 0, result.stdout
    assert trace == ["construct", "preflight", "check-changes"]
    assert "Dry-run complete" in result.stdout
    publish_trust.assert_not_called()
    assert ssh_push.call_count == 2  # local artifact admission and read-only SSH inspection


def test_ordinary_dry_run_reports_required_enrollment_without_learning(
    ordinary_deployment_boundary,
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {"ssh_public_key": "ssh-ed25519 fixture"}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    enroll = Mock(side_effect=AssertionError("dry-run learned network trust"))

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def prepare_ordinary_ssh_policy(self, *args, **kwargs):
            raise LegacyOrdinarySSHEnrollmentRequired({"nebius-vpn-gw-0"})

        def check_changes(self, _spec):
            return []

        enroll_ordinary_ssh_host_keys = enroll

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=_static_route_plan()),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.publish_vm_ha_ssh_trust") as publish,
    ):
        result = CliRunner().invoke(
            app,
            ["apply", "--local-config-file", str(config_path), "--dry-run"],
        )

    assert result.exit_code == 1, result.stdout
    assert "Dry-run blocked" in result.stdout
    enroll.assert_not_called()
    publish.assert_not_called()


def test_ordinary_apply_enrolls_then_repreflights_before_publication(
    ordinary_deployment_boundary,
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {"ssh_public_key": "ssh-ed25519 fixture"}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    policy = SimpleNamespace(managed_action="enroll")
    enrollment = {"nebius-vpn-gw-0": object()}
    trace: list[str] = []
    discovery_count = 0

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            self.runtime = kwargs.get("ssh_policy") is policy

        def prepare_ordinary_ssh_policy(self, *args, **kwargs):
            nonlocal discovery_count
            discovery_count += 1
            trace.append(f"preflight-{discovery_count}")
            if discovery_count == 1:
                raise LegacyOrdinarySSHEnrollmentRequired({"nebius-vpn-gw-0"})
            assert kwargs["legacy_host_key_enrollments"] is enrollment
            return policy

        def check_changes(self, _spec):
            trace.append("check-changes")
            return []

        def enroll_ordinary_ssh_host_keys(self, *args, **kwargs):
            trace.append("enroll")
            return enrollment

        def ensure_group(self, *args, **kwargs):
            assert self.runtime
            trace.append("ensure-group")
            return {item.hostname: item.external_ip for item in plan.iter_instance_configs()}

    class FakeSSHPush:
        def deactivate_vm_ha(self, *args, **kwargs) -> bool:
            return False

        def push_config_and_reload(self, *args, **kwargs) -> None:
            return None

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
        patch(
            "nebius_vpngw.cli.publish_vm_ha_ssh_trust",
            side_effect=lambda selected: trace.append(
                "publish" if selected is policy else "publish-wrong"
            ),
        ),
    ):
        result = CliRunner().invoke(app, ["apply", "-c", str(config_path)])

    assert result.exit_code == 0, result.stdout
    assert trace == [
        "preflight-1",
        "check-changes",
        "enroll",
        "preflight-2",
        "check-changes",
        "publish",
        "ensure-group",
    ]


def test_never_ha_sa_apply_selects_sa_before_compute_and_needs_no_operator_or_vpc_read(
    ordinary_deployment_boundary,
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {"ssh_public_key": "ssh-ed25519 fixture"}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    requests: list[object] = []
    sa_calls: list[str] = []
    trace: list[str] = []

    class AllocationService:
        def __init__(self, client) -> None:
            assert client is not None

        def list(self, request):
            requests.append(request)
            raise PermissionError("allocation list denied")

    class FakeSSHPush:
        def deactivate_vm_ha(self, target, cfg) -> bool:
            return False

        def push_config_and_reload(self, *args, **kwargs) -> None:
            return None

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=_static_route_plan()),
        patch(
            "nebius_vpngw.cli._ensure_authentication",
            side_effect=PermissionError("operator authentication is unavailable"),
        ) as operator_auth,
        patch(
            "nebius.api.nebius.vpc.v1.AllocationServiceClient",
            AllocationService,
        ),
        patch(
            "nebius_vpngw.deploy.vm_manager.VMManager._get_client",
            return_value=cloud_client(),
        ),
        patch(
            "nebius_vpngw.deploy.vm_manager.VMManager._get_vm_by_name_for_ordinary_ssh_preflight",
            side_effect=lambda _, name: (trace.append(f"compute:{name}"), None)[1],
        ) as compute_read,
        patch(
            "nebius_vpngw.deploy.vm_manager.require_vm_ha_ssh_policy",
            return_value=SimpleNamespace(managed_action=None),
        ),
        patch(
            "nebius_vpngw.deploy.vm_manager.VMManager.check_changes",
            return_value=[],
        ) as check_changes,
        patch(
            "nebius_vpngw.deploy.vm_manager.VMManager.ensure_group",
            return_value={},
        ),
        patch(
            "nebius_vpngw.vpngw_sa.ensure_service_account_and_token",
            side_effect=lambda **kwargs: (
                sa_calls.append(kwargs["sa_name"]),
                trace.append("sa-token"),
                "sa-token",
            )[-1],
        ),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
    ):
        result = CliRunner().invoke(
            app,
            ["apply", "--local-config-file", str(config_path), "--sa", "test-sa"],
        )

    assert result.exit_code == 1
    assert "incomplete gateway target set" in result.output
    check_changes.assert_called_once()
    operator_auth.assert_not_called()
    compute_read.assert_called_once()
    assert requests == []
    assert sa_calls == ["test-sa"]
    assert trace == ["sa-token", "compute:nebius-vpn-gw-0"]
    assert "Analyzing configuration changes" in result.stdout
    assert "Using the short-lived token for the requested Nebius Service Account." in (
        result.stdout
    )
    assert "Using the explicitly supplied Nebius IAM token." not in result.stdout


@pytest.mark.parametrize("sa_name", [None, "test-sa"], ids=("operator", "service-account"))
def test_unmarked_resources_do_not_trigger_implicit_ha_discovery_or_teardown(
    ordinary_deployment_boundary,
    tmp_path: Path,
    sa_name: str | None,
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    former = {
        "nebius-vpn-gw-0": "203.0.113.10",
        "nebius-vpn-gw-1": "203.0.113.11",
    }
    identities = {name: f"identity-{name}" for name in former}
    trace: list[str] = []

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            trace.append(f"manager:{kwargs.get('auth_token')}")
            self.provenance = None

        def discover_former_vm_ha_candidate_members(
            self, spec, *, allow_unmarked_runtime_probe=False, lifecycle_state=None
        ):
            if lifecycle_state is None:
                assert allow_unmarked_runtime_probe
                trace.append("candidate:unmarked")
            else:
                assert lifecycle_state.status is VMHALifecycleStatus.ACTIVE
                self.provenance = FormerVMHAProvenance.LIFECYCLE_STATE
                trace.append("candidate:persisted-active")
            return former

        @property
        def former_vm_ha_candidate_provenance(self):
            return self.provenance

        def verify_vm_ha_existing_identities(self, existing, **kwargs) -> None:
            assert existing == former
            trace.append("ssh-pins")

        def discover_former_vm_ha_members(
            self, spec, *, legacy_identities=None, lifecycle_state=None
        ):
            assert legacy_identities == identities
            trace.append(
                "classify:persisted" if lifecycle_state is not None else "classify:runtime"
            )
            return former

        def former_vm_ha_lifecycle_state(self, spec):
            trace.append("adopt")
            return _lifecycle_state()

        def verify_former_vm_ha_member_snapshot(self, spec, expected, **kwargs) -> None:
            assert expected == former
            assert kwargs.get("lifecycle_state") is not None
            trace.append(f"recheck:{kwargs['lifecycle_state'].status.value}")

        def check_changes(self, spec):
            trace.append("check-changes")
            return []

        def ensure_group(self, spec, recreate=False, local_prefixes=None):
            trace.append("ensure-group")
            return {"nebius-vpn-gw-0": former["nebius-vpn-gw-0"]}

        def wait_for_vm_network(self, *args, **kwargs) -> bool:
            return True

    class FakeSSHPush:
        def inspect_legacy_vm_ha_identity(self, target, name, cfg):
            trace.append(f"runtime:{name}")
            return identities[name]

        def deactivate_vm_ha(self, target, cfg, *, instance_name=None, retire_member=False) -> bool:
            trace.append(f"deactivate:{target}")
            return True

        def verify_vm_ha_deactivated(
            self, target, cfg, *, instance_name=None, retire_member=False
        ) -> None:
            trace.append(f"terminal:{target}")

        def push_config_and_reload(self, *args, **kwargs) -> None:
            return None

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=_static_route_plan()),
        patch(
            "nebius_vpngw.cli._apply_operator_auth_token",
            side_effect=lambda: trace.append("operator-auth") or None,
        ) as operator_auth,
        patch(
            "nebius_vpngw.vpngw_sa.ensure_service_account_and_token",
            side_effect=lambda **kwargs: trace.append("sa-auth") or "sa-token",
        ),
        patch("nebius_vpngw.cli.require_vm_ha_ssh_policy", return_value=object()),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
    ):
        args = ["apply", "--local-config-file", str(config_path)]
        if sa_name is not None:
            args.extend(["--sa", sa_name])
        result = CliRunner().invoke(app, args)

        assert result.exit_code == 0, result.stdout
        auth_event = "sa-auth" if sa_name is not None else "operator-auth"
        token = "sa-token" if sa_name is not None else None
        assert (
            trace.index(auth_event) < trace.index(f"manager:{token}") < trace.index("check-changes")
        )
    if sa_name is not None:
        operator_auth.assert_not_called()
    assert "candidate:unmarked" not in trace
    assert "ssh-pins" not in trace
    assert "classify:runtime" not in trace
    assert "adopt" not in trace
    assert not any(event.startswith("deactivate:") for event in trace)
    assert not any(event.startswith("terminal:") for event in trace)
    assert not VMHALifecycleStore(config_path).path.exists()


@pytest.mark.parametrize(
    ("lifecycle_record_version", "resume_after_writer_stop"),
    [(4, False), (3, False), (4, True)],
    ids=("v4", "v3-successor", "v4-resume-after-writer-stop"),
)
def test_ha_to_non_ha_deactivates_and_verifies_every_former_member_before_ensure_group(
    ordinary_deployment_boundary,
    tmp_path: Path,
    lifecycle_record_version: int,
    resume_after_writer_stop: bool,
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    lifecycle_store = VMHALifecycleStore(config_path)
    initial_lifecycle = replace(_lifecycle_state(), record_version=lifecycle_record_version)
    if resume_after_writer_stop:
        active_lifecycle = initial_lifecycle
        lifecycle_store.write_verified(active_lifecycle)
        initial_lifecycle = active_lifecycle.with_status(
            VMHALifecycleStatus.REMOVAL_IN_PROGRESS,
            checkpoint="removal-mutation-services-stopped",
        )
        lifecycle_store.write_verified(
            initial_lifecycle,
            predecessor_sha256=active_lifecycle.record_sha256,
        )
    if lifecycle_record_version == 3:
        lifecycle_store.path.write_text(
            json.dumps(initial_lifecycle.to_dict(), indent=2) + "\n",
            encoding="utf-8",
        )
    elif not resume_after_writer_stop:
        lifecycle_store.write_verified(initial_lifecycle)
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    trace: list[tuple[object, ...]] = []
    former = {
        "nebius-vpn-gw-0": "203.0.113.10",
        "nebius-vpn-gw-1": "203.0.113.11",
    }
    manager_tokens: list[str | None] = []

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            manager_tokens.append(kwargs.get("auth_token"))

        def discover_former_vm_ha_candidate_members(self, spec, *, lifecycle_state=None):
            assert lifecycle_state == initial_lifecycle
            trace.append(("discover", spec.instance_count))
            return former

        @property
        def former_vm_ha_candidate_provenance(self):
            return FormerVMHAProvenance.LIFECYCLE_STATE

        def discover_former_vm_ha_members(
            self, spec, *, legacy_identities=None, lifecycle_state=None
        ):
            assert lifecycle_state == initial_lifecycle
            if resume_after_writer_stop:
                assert legacy_identities is None
            else:
                assert legacy_identities == {
                    "nebius-vpn-gw-0": "identity-nebius-vpn-gw-0",
                    "nebius-vpn-gw-1": "identity-nebius-vpn-gw-1",
                }
            return former

        def verify_vm_ha_existing_identities(self, existing, **kwargs) -> None:
            trace.append(("authenticate", tuple(existing)))

        def verify_former_vm_ha_member_snapshot(
            self, spec, expected, *, legacy_identities=None, lifecycle_state=None
        ) -> None:
            assert lifecycle_state is not None
            assert lifecycle_state.has_same_identity(_lifecycle_state())
            if lifecycle_state.status is VMHALifecycleStatus.ACTIVE:
                assert legacy_identities == {
                    "nebius-vpn-gw-0": "identity-nebius-vpn-gw-0",
                    "nebius-vpn-gw-1": "identity-nebius-vpn-gw-1",
                }
            trace.append(("recheck", tuple(expected)))

        def check_changes(self, spec):
            trace.append(("check_changes",))
            return []

        def ensure_group(self, spec, recreate=False, local_prefixes=None):
            trace.append(("ensure_group", spec.instance_count))
            return {"nebius-vpn-gw-0": former["nebius-vpn-gw-0"]}

        def wait_for_vm_network(self, *args, **kwargs) -> bool:
            return True

    class FakeSSHPush:
        def inspect_legacy_vm_ha_identity(self, target, name, cfg):
            trace.append(("inspect", name, target))
            return f"identity-{name}"

        def inhibit_vm_ha_removal(self, target, name, cfg, *, node_id, operation_id):
            assert not any(event[0] == "deactivate" for event in trace)
            trace.append(("inhibit", name, target))
            return {
                "schema": "nebius-vpngw/vm-ha-removal-inhibition-v1",
                "cluster_id": "cluster",
                "node_id": node_id,
                "generation_id": "a" * 64,
                "operation_id": operation_id,
            }

        def verify_vm_ha_removal_quiescent(self, target, name, cfg, *, inhibition) -> None:
            assert len([event for event in trace if event[0] == "inhibit"]) == 2
            trace.append(("quiescent", name, target))

        def stop_vm_ha_mutation_services(self, target, name, cfg) -> None:
            assert len([event for event in trace if event[0] == "quiescent"]) == 2
            trace.append(("stop-mutation", name, target))

        def deactivate_vm_ha(self, target, cfg, *, instance_name=None, retire_member=False) -> bool:
            assert instance_name in former
            assert former[instance_name] == target
            trace.append(("deactivate", target, retire_member))
            return True

        def verify_vm_ha_deactivated(
            self, target, cfg, *, instance_name=None, retire_member=False
        ) -> None:
            assert instance_name in former
            assert former[instance_name] == target
            trace.append(("verify", target, retire_member))

        def push_config_and_reload(self, *args, **kwargs) -> None:
            trace.append(("ordinary-push", args[0]))

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch(
            "nebius_vpngw.cli._ensure_authentication",
            side_effect=AssertionError(
                "operator authentication must not be used for service-account removal"
            ),
        ) as operator_auth,
        patch(
            "nebius_vpngw.vpngw_sa.ensure_service_account_and_token",
            side_effect=lambda **kwargs: trace.append(("sa-auth",)) or "sa-token",
        ),
        patch("nebius_vpngw.cli.require_vm_ha_ssh_policy", return_value=object()),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
    ):
        result = CliRunner().invoke(
            app, ["apply", "--local-config-file", str(config_path), "--sa", "test-sa"]
        )

    assert result.exit_code == 0, result.stdout
    ensure_index = trace.index(("ensure_group", 1))
    before_removal = [
        ("sa-auth",),
        ("discover", 1),
        ("authenticate", ("nebius-vpn-gw-0", "nebius-vpn-gw-1")),
    ]
    if not resume_after_writer_stop:
        before_removal.extend(
            [
                ("inspect", "nebius-vpn-gw-0", "203.0.113.10"),
                ("inspect", "nebius-vpn-gw-1", "203.0.113.11"),
            ]
        )
    before_removal.append(("check_changes",))
    if not resume_after_writer_stop:
        before_removal.extend(
            [
                ("inspect", "nebius-vpn-gw-0", "203.0.113.10"),
                ("inspect", "nebius-vpn-gw-1", "203.0.113.11"),
            ]
        )
    removal_trace = [
        ("recheck", ("nebius-vpn-gw-0", "nebius-vpn-gw-1")),
    ]
    if not resume_after_writer_stop:
        removal_trace.extend(
            [
                ("inhibit", "nebius-vpn-gw-0", "203.0.113.10"),
                ("inhibit", "nebius-vpn-gw-1", "203.0.113.11"),
                ("quiescent", "nebius-vpn-gw-0", "203.0.113.10"),
                ("quiescent", "nebius-vpn-gw-1", "203.0.113.11"),
                ("stop-mutation", "nebius-vpn-gw-0", "203.0.113.10"),
                ("stop-mutation", "nebius-vpn-gw-1", "203.0.113.11"),
            ]
        )
    removal_trace.extend(
        [
            ("deactivate", "203.0.113.10", False),
            ("deactivate", "203.0.113.11", True),
            ("verify", "203.0.113.10", False),
            ("verify", "203.0.113.11", True),
            ("recheck", ("nebius-vpn-gw-0", "nebius-vpn-gw-1")),
        ]
    )
    assert trace[:ensure_index] == before_removal + removal_trace
    operator_auth.assert_not_called()
    assert manager_tokens == ["sa-token", "sa-token"]
    terminal = lifecycle_store.read(
        expected_project_id="project-test",
        expected_gateway_name="nebius-vpn-gw",
    )
    assert terminal is not None
    assert terminal.record_version == 4
    assert terminal.status is VMHALifecycleStatus.REMOVED


@pytest.mark.parametrize("service_account_error", [None, RuntimeError("setup failed")])
def test_ha_to_non_ha_requested_sa_fails_closed_before_discovery(
    ordinary_deployment_boundary,
    tmp_path: Path,
    service_account_error: RuntimeError | None,
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    VMHALifecycleStore(config_path).write_verified(_lifecycle_state())
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
    }

    def requested_service_account(**kwargs):
        if service_account_error is not None:
            raise service_account_error
        return None

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=_static_route_plan()),
        patch(
            "nebius_vpngw.cli._ensure_authentication",
            side_effect=AssertionError(
                "operator authentication must not be used for service-account removal"
            ),
        ) as operator_auth,
        patch(
            "nebius_vpngw.vpngw_sa.ensure_service_account_and_token",
            side_effect=requested_service_account,
        ),
        patch("nebius_vpngw.cli.VMManager") as vm_manager,
    ):
        result = CliRunner().invoke(
            app, ["apply", "--local-config-file", str(config_path), "--sa", "test-sa"]
        )

    assert result.exit_code == 1
    assert "ambient credential fallback is disabled" in result.stdout
    operator_auth.assert_not_called()
    vm_manager.assert_not_called()


def test_removed_tombstone_makes_consecutive_ordinary_sa_apply_teardown_free(
    ordinary_deployment_boundary,
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    VMHALifecycleStore(config_path).write_verified(_lifecycle_state())
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    former = {
        "nebius-vpn-gw-0": "203.0.113.10",
        "nebius-vpn-gw-1": "203.0.113.11",
    }
    trace: list[str] = []

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            trace.append(f"manager:{kwargs.get('auth_token')}")

        def discover_former_vm_ha_candidate_members(self, spec, *, lifecycle_state=None):
            trace.append("discover")
            return former

        @property
        def former_vm_ha_candidate_provenance(self):
            return FormerVMHAProvenance.LIFECYCLE_STATE

        def discover_former_vm_ha_members(
            self, spec, *, legacy_identities=None, lifecycle_state=None
        ):
            return former

        def verify_vm_ha_existing_identities(self, existing, **kwargs) -> None:
            return None

        def verify_former_vm_ha_member_snapshot(self, spec, expected, **kwargs) -> None:
            trace.append("recheck")

        def check_changes(self, spec):
            trace.append("analyze")
            return []

        def ensure_group(self, spec, recreate=False, local_prefixes=None):
            return {"nebius-vpn-gw-0": "203.0.113.10"}

        def wait_for_vm_network(self, *args, **kwargs) -> bool:
            return True

    class FakeSSHPush:
        def inspect_legacy_vm_ha_identity(self, target, name, cfg):
            return f"identity-{name}"

        def inhibit_vm_ha_removal(self, target, name, cfg, *, node_id, operation_id):
            trace.append(f"inhibit:{target}")
            return {
                "schema": "nebius-vpngw/vm-ha-removal-inhibition-v1",
                "cluster_id": "cluster",
                "node_id": node_id,
                "generation_id": "a" * 64,
                "operation_id": operation_id,
            }

        def verify_vm_ha_removal_quiescent(self, target, name, cfg, *, inhibition) -> None:
            trace.append(f"quiescent:{target}")

        def stop_vm_ha_mutation_services(self, target, name, cfg) -> None:
            trace.append(f"stop-mutation:{target}")

        def deactivate_vm_ha(self, target, cfg, *, instance_name=None, retire_member=False) -> bool:
            trace.append(f"deactivate:{target}")
            return True

        def verify_vm_ha_deactivated(
            self, target, cfg, *, instance_name=None, retire_member=False
        ) -> None:
            trace.append(f"verify:{target}")

        def push_config_and_reload(self, *args, **kwargs) -> None:
            trace.append("ordinary-push")

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch(
            "nebius_vpngw.cli._ensure_authentication",
            side_effect=lambda **kwargs: trace.append("operator-auth") or "operator-token",
        ) as operator_auth,
        patch(
            "nebius_vpngw.vpngw_sa.ensure_service_account_and_token",
            side_effect=lambda **kwargs: trace.append("sa-auth") or "sa-token",
        ),
        patch("nebius_vpngw.cli.require_vm_ha_ssh_policy", return_value=object()),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
    ):
        first = CliRunner().invoke(
            app, ["apply", "--local-config-file", str(config_path), "--sa", "test-sa"]
        )
        second = CliRunner().invoke(
            app, ["apply", "--local-config-file", str(config_path), "--sa", "test-sa"]
        )

    assert first.exit_code == second.exit_code == 0
    operator_auth.assert_not_called()
    assert trace.count("sa-auth") == 2
    assert trace.count("discover") == 1
    assert trace.count("analyze") == 2
    assert [item for item in trace if item.startswith("deactivate:")] == [
        "deactivate:203.0.113.10",
        "deactivate:203.0.113.11",
    ]
    assert trace.count("ordinary-push") == 2
    removed = VMHALifecycleStore(config_path).read(
        expected_project_id="project-test", expected_gateway_name="nebius-vpn-gw"
    )
    assert removed is not None and removed.status is VMHALifecycleStatus.REMOVED


@pytest.mark.parametrize("failure_stage", ["recheck", "deactivate", "verify"])
def test_ha_to_non_ha_failure_blocks_all_ordinary_provisioning(
    ordinary_deployment_boundary, tmp_path: Path, failure_stage: str
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    VMHALifecycleStore(config_path).write_verified(_lifecycle_state())
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    ordinary_effects: list[str] = []
    former = {
        "nebius-vpn-gw-0": "203.0.113.10",
        "nebius-vpn-gw-1": "203.0.113.11",
    }

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            self.provenance = FormerVMHAProvenance.CURRENT_MARKER

        def discover_former_vm_ha_candidate_members(
            self, spec, *, allow_unmarked_runtime_probe=False, lifecycle_state=None
        ):
            if lifecycle_state is not None:
                self.provenance = FormerVMHAProvenance.LIFECYCLE_STATE
            return former

        @property
        def former_vm_ha_candidate_provenance(self):
            return self.provenance

        def discover_former_vm_ha_members(
            self, spec, *, legacy_identities=None, lifecycle_state=None
        ):
            return former

        def former_vm_ha_lifecycle_state(self, spec):
            return _lifecycle_state()

        def verify_vm_ha_existing_identities(self, existing, **kwargs) -> None:
            return None

        def verify_former_vm_ha_member_snapshot(
            self, spec, expected, *, legacy_identities=None, lifecycle_state=None
        ) -> None:
            if failure_stage == "recheck":
                raise RuntimeError("identity changed")

        def check_changes(self, spec):
            return []

        def ensure_group(self, spec, recreate=False, local_prefixes=None):
            ordinary_effects.append("ensure_group")
            return {}

    class FakeSSHPush:
        def inspect_legacy_vm_ha_identity(self, target, name, cfg):
            return f"identity-{name}"

        def inhibit_vm_ha_removal(self, target, name, cfg, *, node_id, operation_id):
            return {
                "schema": "nebius-vpngw/vm-ha-removal-inhibition-v1",
                "cluster_id": "cluster",
                "node_id": node_id,
                "generation_id": "a" * 64,
                "operation_id": operation_id,
            }

        def verify_vm_ha_removal_quiescent(self, target, name, cfg, *, inhibition) -> None:
            return None

        def stop_vm_ha_mutation_services(self, target, name, cfg) -> None:
            return None

        def deactivate_vm_ha(self, target, cfg, *, instance_name=None, retire_member=False) -> bool:
            if failure_stage == "deactivate":
                raise RuntimeError("remote command failed")
            return True

        def verify_vm_ha_deactivated(
            self, target, cfg, *, instance_name=None, retire_member=False
        ) -> None:
            if failure_stage == "verify":
                raise RuntimeError("teardown incomplete")

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="discovery-token"),
        patch("nebius_vpngw.cli.require_vm_ha_ssh_policy", return_value=object()),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 1
    assert "Former VM-HA teardown failed before ordinary provisioning" in result.stdout
    assert ordinary_effects == []


@pytest.mark.parametrize("recreate_gw", [False, True])
@pytest.mark.parametrize("additional_member", [None, "missing", "present"])
def test_ha_to_non_ha_destructive_abort_happens_before_teardown(
    ordinary_deployment_boundary, tmp_path: Path, recreate_gw: bool, additional_member: str | None
) -> None:
    config_path = tmp_path / "ordinary.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    if additional_member:
        plan.gateway_group.instance_count = 3
        plan.per_instance.extend(
            InstanceResolvedConfig(
                instance_index=index,
                hostname=f"nebius-vpn-gw-{index}",
                external_ip=f"192.0.2.{index + 1}",
                config_yaml="gateway: {}\n",
            )
            for index in (1, 2)
        )
    teardown: list[str] = []
    former = {
        "nebius-vpn-gw-0": "203.0.113.10",
        "nebius-vpn-gw-1": "203.0.113.11",
    }
    destructive = VMDiff(
        change_type=ChangeType.DESTRUCTIVE,
        differences=["boot disk shape changed"],
        destructive_fields=["boot_disk"],
    )

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            self.provenance = FormerVMHAProvenance.CURRENT_MARKER

        def discover_former_vm_ha_candidate_members(
            self, spec, *, allow_unmarked_runtime_probe=False, lifecycle_state=None
        ):
            if lifecycle_state is not None:
                self.provenance = FormerVMHAProvenance.LIFECYCLE_STATE
            return former

        @property
        def former_vm_ha_candidate_provenance(self):
            return self.provenance

        def discover_former_vm_ha_members(
            self, spec, *, legacy_identities=None, lifecycle_state=None
        ):
            return former

        def former_vm_ha_lifecycle_state(self, spec):
            return _lifecycle_state()

        def verify_vm_ha_existing_identities(self, existing, **kwargs) -> None:
            return None

        def check_changes(self, spec):
            return [("nebius-vpn-gw-0", destructive)]

        def discover_ordinary_gateway_members(self, spec):
            return {
                **former,
                **({"nebius-vpn-gw-2": "192.0.2.3"} if additional_member == "present" else {}),
            }

    class FakeSSHPush:
        def inspect_legacy_vm_ha_identity(self, target, name, cfg):
            return f"identity-{name}"

        def deactivate_vm_ha(self, *args, **kwargs) -> bool:
            teardown.append("deactivate")
            return True

    args = ["apply", "--local-config-file", str(config_path)]
    if recreate_gw:
        args.append("--recreate-gw")
    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli.require_vm_ha_ssh_policy", return_value=object()),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.VMHALifecycleStore.read", return_value=_lifecycle_state()),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
    ):
        result = CliRunner().invoke(app, args, input="n\n")

    assert result.exit_code == 1
    if additional_member == "missing":
        assert "bootstrap SSH public key" in result.output
    else:
        assert isinstance(result.exception, SystemExit)
        assert "removal separately" in result.output
    assert teardown == []


@pytest.mark.parametrize(
    "scenario",
    ["ready", "identity", "gateway-bootstrap-timeout", "gateway-reachability-timeout"],
)
def test_apply_waits_for_readiness_but_not_identity_failure(
    ordinary_deployment_boundary,
    tmp_path: Path,
    scenario: str,
) -> None:
    config_path = tmp_path / "static.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {"ssh_username": "operator"}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    pushed_targets: list[str] = []

    ssh_not_ready = {
        "reachable": False,
        "cloud_init_complete": False,
        "strongswan_installed": False,
        "frr_installed": False,
        "agent_installed": False,
        "esp4_ready": False,
        "esp4_reboot_pending": False,
        "message": "SSH not ready yet",
    }
    pending_health = {
        "reachable": True,
        "cloud_init_complete": True,
        "strongswan_installed": True,
        "frr_installed": True,
        "agent_installed": False,
        "esp4_ready": False,
        "esp4_reboot_pending": True,
        "message": "ESP4/kernel update prepared; waiting for gateway reboot",
    }
    ready_health = {
        "reachable": True,
        "cloud_init_complete": True,
        "strongswan_installed": True,
        "frr_installed": True,
        "agent_installed": True,
        "esp4_ready": True,
        "esp4_reboot_pending": False,
        "message": "VM ready",
    }
    health_results = [ssh_not_ready, pending_health, pending_health, ready_health]

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def discover_former_vm_ha_candidate_members(
            self, spec, *, allow_unmarked_runtime_probe=False
        ):
            return {}

        def verify_vm_ha_existing_identities(
            self, existing, *, policy=None, username="ubuntu"
        ) -> None:
            assert existing == {}

        def check_changes(self, spec) -> list[tuple[str, VMDiff]]:
            return []

        def ensure_group(self, spec, recreate=False, local_prefixes=None) -> dict[str, str]:
            return {"nebius-vpn-gw-0": "203.0.113.10"}

        def wait_for_vm_network(self, vm_name, vm_ip, timeout=180, *, username="ubuntu") -> bool:
            assert username == "operator"
            return scenario != "gateway-reachability-timeout"

        def check_vm_health(self, vm_name, vm_ip, *, username="ubuntu") -> dict[str, object]:
            assert username == "operator"
            if scenario == "gateway-bootstrap-timeout":
                return pending_health
            if scenario == "identity":
                raise RuntimeError("SSH host identity verification failed for fixture")
            return health_results.pop(0)

    class FakeSSHPush:
        def deactivate_vm_ha(self, target, cfg) -> bool:
            return False

        def push_config_and_reload(self, target, inst_cfg, cfg, *, fail_closed=False) -> None:
            pushed_targets.append(target)

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", return_value=FakeSSHPush()),
        patch("nebius_vpngw.cli.print", wraps=rich_print) as print_mock,
        patch("time.sleep", return_value=None),
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    if scenario.endswith("-timeout"):
        assert result.exit_code == 1
        assert f"({scenario})" in result.stdout
        assert pushed_targets == []
    elif scenario == "identity":
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert pushed_targets == []
    else:
        assert result.exit_code == 0
        assert pushed_targets == ["203.0.113.10"]
        print_mock.assert_any_call("nebius-vpn-gw-0 (203.0.113.10): SSH not ready yet")
        assert "SSH not ready yet" in result.stdout
        assert "waiting for reboot" in result.stdout
        assert "Config push gate passed" in result.stdout


def test_prep_network_allows_missing_peer_psk_placeholders(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    sample_config["region_id"] = "eu-east1"
    sample_config["gateway_group"]["region"] = "eu-west1"
    sample_config["connections"][0]["tunnels"][0]["psk"] = "${GCP_TUNNEL_1_PSK}"
    sample_config["connections"][0]["tunnels"].append(
        {
            "name": "tunnel-2",
            "gateway_instance_index": 0,
            "ha_role": "passive",
            "remote_public_ip": "198.51.100.11",
            "psk": "${GCP_TUNNEL_2_PSK}",
            "inner_cidr": "169.254.19.0/30",
            "inner_local_ip": "169.254.19.1",
            "inner_remote_ip": "169.254.19.2",
        }
    )
    config_path = tmp_path / "prep-network.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")
    loader_calls: list[dict[str, t.Any]] = []

    def tracked_load(path: Path, **kwargs: t.Any) -> dict[str, t.Any]:
        loader_calls.append(kwargs)
        return load_local_config(path, **kwargs)

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            assert kwargs["region"] == "eu-north1"
            assert kwargs["region_id"] == "eu-north1"

        def prepare_network_foundation(self, spec: GatewayGroupSpec) -> str:
            assert spec.name == "nebius-vpn-gw"
            assert spec.instance_count == 1
            assert spec.region == "eu-north1"
            return "subnet-1"

        def prepare_public_allocations_in_subnet(
            self,
            spec: GatewayGroupSpec,
            *,
            subnet_id: str,
            desired_external_ips: list[list[str]] | None = None,
        ) -> list[list[str]]:
            assert spec.name == "nebius-vpn-gw"
            assert spec.instance_count == 1
            assert spec.region == "eu-north1"
            assert subnet_id == "subnet-1"
            assert desired_external_ips == [[]]
            return [["203.0.113.10"]]

    with (
        patch("nebius_vpngw.cli.load_local_config", side_effect=tracked_load),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli._update_external_ips_in_yaml", return_value=True),
    ):
        result = CliRunner().invoke(
            app,
            [
                "prep-network",
                "--local-config-file",
                str(config_path),
                "--region",
                "eu-north1",
            ],
        )

    assert result.exit_code == 0
    assert "Reserved public IPs:" in result.stdout
    assert "203.0.113.10" in result.stdout
    assert loader_calls == [
        {
            "allow_missing_placeholders": True,
            "validate_schema": False,
            "region_override": "eu-north1",
        }
    ]
    persisted = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert persisted["region_id"] == "eu-east1"
    assert persisted["gateway_group"]["region"] == "eu-west1"


def test_prep_network_reports_allocations_when_yaml_update_fails(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    config_path = tmp_path / "prep-network-update-failure.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def prepare_network_foundation(self, spec: GatewayGroupSpec) -> str:
            return "subnet-1"

        def prepare_public_allocations_in_subnet(
            self,
            spec: GatewayGroupSpec,
            *,
            subnet_id: str,
            desired_external_ips: list[list[str]] | None = None,
        ) -> list[list[str]]:
            assert subnet_id == "subnet-1"
            return [["203.0.113.20"]]

    with (
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch(
            "nebius_vpngw.cli._update_external_ips_in_yaml",
            side_effect=OSError("read-only config"),
        ),
    ):
        result = CliRunner().invoke(
            app,
            ["prep-network", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 1
    assert "Reserved public IPs:" in result.stdout
    assert "203.0.113.20" in result.stdout
    assert "Failed to update YAML with allocated IPs" in result.stdout
    assert "read-only config" in result.stdout


def test_prep_network_completes_and_publishes_partial_external_ip_matrix(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    sample_config["gateway_group"]["instance_count"] = 2
    sample_config["gateway_group"]["external_ips"] = [["203.0.113.10"], []]
    config_path = tmp_path / "partial-prep.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def prepare_network_foundation(self, spec: GatewayGroupSpec) -> str:
            assert spec.instance_count == 2
            return "subnet-1"

        def prepare_public_allocations_in_subnet(
            self,
            spec: GatewayGroupSpec,
            *,
            subnet_id: str,
            desired_external_ips: list[list[str]] | None,
        ) -> list[list[str]]:
            assert subnet_id == "subnet-1"
            assert desired_external_ips == [["203.0.113.10"], []]
            return [["203.0.113.10"], ["203.0.113.20"]]

    with (
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch(
            "nebius_vpngw.cli._update_external_ips_in_yaml",
            return_value=True,
        ) as update,
    ):
        result = CliRunner().invoke(
            app,
            [
                "prep-network",
                "--local-config-file",
                str(config_path),
                "--no-interactive",
            ],
        )

    assert result.exit_code == 0, result.output
    assert update.call_args.args == (
        config_path,
        [["203.0.113.10"], ["203.0.113.20"]],
    )
    assert update.call_args.kwargs["expected_fingerprint"] is not None


def test_prep_network_reverifies_selected_allocation_after_convergence(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    config_path = tmp_path / "selected-prep.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")
    candidate = PublicAllocationCandidate(
        allocation_id="allocation-1",
        name="reserved-a",
        address="203.0.113.10",
        resource_version=4,
    )

    class FakeVMManager(_ContextManagedFake):
        verification_calls: list[dict[tuple[int, int], PublicAllocationCandidate]] = []

        def __init__(self, *args, **kwargs) -> None:
            pass

        def prepare_network_foundation(self, spec: GatewayGroupSpec) -> str:
            return "subnet-1"

        def list_eligible_public_allocations(
            self,
            spec: GatewayGroupSpec,
            *,
            subnet_id: str,
        ) -> list[PublicAllocationCandidate]:
            return [candidate]

        def verify_selected_public_allocations(
            self,
            spec: GatewayGroupSpec,
            *,
            subnet_id: str,
            selections: dict[tuple[int, int], PublicAllocationCandidate],
        ) -> None:
            self.verification_calls.append(selections)

        def prepare_public_allocations_in_subnet(
            self,
            spec: GatewayGroupSpec,
            *,
            subnet_id: str,
            desired_external_ips: list[list[str]] | None,
        ) -> list[list[str]]:
            assert desired_external_ips == [[candidate.address]]
            return [[candidate.address]]

    FakeVMManager.verification_calls = []
    with (
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.typer.prompt", return_value="existing"),
        patch("nebius_vpngw.cli.typer.confirm", return_value=True),
        patch("nebius_vpngw.cli._update_external_ips_in_yaml", return_value=True),
    ):
        result = CliRunner().invoke(
            app,
            [
                "prep-network",
                "--local-config-file",
                str(config_path),
                "--interactive",
            ],
        )

    assert result.exit_code == 0, result.output
    assert FakeVMManager.verification_calls == [
        {(0, 0): candidate},
        {(0, 0): candidate},
    ]


@pytest.mark.parametrize(
    "mutation",
    ("too-many-instances", "flat-external-ips", "multiple-nics"),
)
def test_prep_network_rejects_malformed_gateway_shape_before_authentication(
    tmp_path: Path,
    sample_config: dict,
    mutation: str,
) -> None:
    if mutation == "too-many-instances":
        sample_config["gateway_group"]["instance_count"] = 11
    elif mutation == "flat-external-ips":
        sample_config["gateway_group"]["external_ips"] = ["203.0.113.10"]
    else:
        sample_config["gateway_group"]["vm_spec"]["num_nics"] = 2
    config_path = tmp_path / f"invalid-{mutation}.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")

    with (
        patch("nebius_vpngw.cli._ensure_authentication") as authenticate,
        patch("nebius_vpngw.cli.VMManager") as manager,
    ):
        result = CliRunner().invoke(
            app,
            [
                "prep-network",
                "--local-config-file",
                str(config_path),
                "--no-interactive",
            ],
        )

    assert result.exit_code == 1
    assert "Invalid gateway network-preparation configuration" in result.output
    authenticate.assert_not_called()
    manager.assert_not_called()


def test_prep_network_rejects_missing_project_before_authentication(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    sample_config["project_id"] = "${PROJECT_ID}"
    config_path = tmp_path / "prep-network-missing-project.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")

    with patch("nebius_vpngw.cli._ensure_authentication") as authenticate:
        result = CliRunner().invoke(
            app,
            ["prep-network", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 1
    authenticate.assert_not_called()
    assert "project_id is required for prep-network" in result.stdout


def test_prep_network_reports_region_failure_before_cloud_access(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    sample_config.pop("region_id", None)
    sample_config["gateway_group"].pop("region", None)
    config_path = tmp_path / "prep-network-missing-region.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")

    with patch(
        "nebius_vpngw.cli._ensure_authentication",
        side_effect=AssertionError("region failure must precede authentication"),
    ):
        result = CliRunner().invoke(
            app,
            ["prep-network", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 1
    assert "Failed to resolve Nebius region" in result.stdout
    assert "Nebius region authority region_id must resolve" in result.stdout


def test_bgp_forwarding_reports_routes_independently_of_override(monkeypatch):
    from tests.unit.test_ha_tunnel_selection import config

    from nebius_vpngw import cli
    from nebius_vpngw.ha_tunnel_policy import connection_policies

    cfg = config("bgp")
    preferred, backup = connection_policies(cfg)[0].paths
    rows = [
        {"dst": "10.1.0.0/16", "protocol": "bgp", "dev": backup.interface, "gateway": backup.peer},
        {"dst": "10.3.0.0/16", "protocol": "bgp", "dev": "foreign", "gateway": "169.254.88.2"},
    ]
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=json.dumps(rows)),
    )
    state = {"selected": {}}

    def report():
        return "\n".join(cli._bgp_forwarding_lines(cfg, state, ["ssh", "owner"]))

    assert "10.1.0.0/16 via backup" in report()
    assert "normal policy" in report()
    assert "10.3.0.0" not in report()
    assert "failback tunnel" not in report()
    state["operation"] = {"connection": "site", "phase": "activate", "result": "outstanding"}
    assert "pending" in report()
    state["operation"] = {
        "connection": "site",
        "phase": "failed",
        "result": "normal-policy-restored",
    }
    assert "failed" in report()
    state.pop("operation")
    state["selected"]["site"] = "backup"
    assert "override" in report()
    assert "normal policy" not in report()
    rows[0]["gateway"] = preferred.peer
    assert "via backup" not in report()
    assert "unknown" in report()
    rows[0]["gateway"] = backup.peer
    rows[0]["table"] = 999
    assert "unknown" in report()
    rows[0]["table"] = 254
    rows[0]["flags"] = ["dead"]
    assert "unknown" in report()
    rows[0]["flags"] = ["onlink"]
    assert "via backup" in report()
    rows.append(dict(rows[0]))
    assert "unknown" in report()


def test_bgp_forwarding_unknown_when_observation_fails(monkeypatch):
    from tests.unit.test_ha_tunnel_selection import config

    from nebius_vpngw import cli

    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1))
    lines = cli._bgp_forwarding_lines(config("bgp"), {"selected": {}}, ["ssh", "owner"])
    assert "unknown" in " ".join(lines)
    assert not cli._bgp_forwarding_lines(config("static"), {"selected": {}}, ["ssh", "owner"])


def test_detect_cross_connection_ecmp_warnings_for_active_paths() -> None:
    routes = {
        "10.10.0.0/24": [
            {"peerId": "169.254.10.2", "multipath": True},
            {"peerId": "169.254.12.2", "multipath": True},
            {"peerId": "169.254.11.2", "multipath": False},
            {"peerId": "169.254.13.2", "multipath": False},
        ]
    }
    peer_connection_map = {
        "169.254.10.2": "gcp-ha-vpn",
        "169.254.11.2": "gcp-ha-vpn",
        "169.254.12.2": "gcp-ha-vpn2",
        "169.254.13.2": "gcp-ha-vpn2",
    }
    peer_tunnel_map = {
        "169.254.10.2": "nebius-204-12-170-147-tunnel-1",
        "169.254.11.2": "nebius-204-12-170-147-tunnel-2",
        "169.254.12.2": "gcp-ha-vpn2-tunnel-1",
        "169.254.13.2": "gcp-ha-vpn2-tunnel-2",
    }
    peer_role_map = {
        "169.254.10.2": "active",
        "169.254.11.2": "passive",
        "169.254.12.2": "active",
        "169.254.13.2": "passive",
    }

    warnings = _detect_cross_connection_ecmp_warnings(
        routes,
        peer_connection_map,
        peer_tunnel_map,
        peer_role_map,
    )

    assert len(warnings) == 1
    assert warnings[0]["prefix"] == "10.10.0.0/24"
    assert warnings[0]["connections"] == ["gcp-ha-vpn", "gcp-ha-vpn2"]


def test_format_ecmp_warning_lines_groups_prefix_and_tunnels() -> None:
    warning_lines = _format_ecmp_warning_lines(
        {
            "nebius-vpn-gw-0": [
                {
                    "prefix": "10.10.0.0/24",
                    "entries": [
                        {
                            "connection": "gcp-ha-vpn",
                            "tunnel": "nebius-204-12-170-147-tunnel-1",
                            "peer_ip": "169.254.10.2",
                        },
                        {
                            "connection": "gcp-ha-vpn2",
                            "tunnel": "gcp-ha-vpn2-tunnel-1",
                            "peer_ip": "169.254.12.2",
                        },
                    ],
                }
            ]
        }
    )

    assert "Gateway VM: nebius-vpn-gw-0" in warning_lines
    assert "  Overlapping prefix: 10.10.0.0/24" in warning_lines
    assert "  Active tunnels carrying this prefix:" in warning_lines
    assert "    - nebius-204-12-170-147-tunnel-1 (connection: gcp-ha-vpn)" in warning_lines
    assert "    - gcp-ha-vpn2-tunnel-1 (connection: gcp-ha-vpn2)" in warning_lines


def test_cli_help_command_order() -> None:
    click_app = get_command(app)
    command_names = click_app.list_commands(Context(click_app))

    assert command_names == list(EXPECTED_ROOT_COMMANDS)
    assert [_registered_command_name(command) for command in app.registered_commands] == [
        name
        for name in EXPECTED_ROOT_COMMANDS
        if name not in {"access", "prefer", "failover", "failback", "pair"}
    ]
    for group_name in ("failover", "failback"):
        group = click_app.commands[group_name]
        assert isinstance(group, TyperGroup)
        assert group.list_commands(Context(group)) == ["vm", "tunnel"]


def test_vm_ha_apply_order_is_passive_first_and_non_ha_order_is_unchanged() -> None:
    active = SimpleNamespace(vm_ha_node=SimpleNamespace(role=SimpleNamespace(value="active")))
    passive = SimpleNamespace(vm_ha_node=SimpleNamespace(role=SimpleNamespace(value="passive")))
    ha_plan = SimpleNamespace(vm_ha=object(), iter_instance_configs=lambda: iter([active, passive]))
    ordinary_plan = SimpleNamespace(
        vm_ha=None, iter_instance_configs=lambda: iter([active, passive])
    )

    assert _vm_ha_apply_order(ha_plan) == [passive, active]
    assert _vm_ha_apply_order(ordinary_plan) == [active, passive]


@pytest.mark.parametrize(
    ("plan_vm_ha", "local_config_was_explicit", "approval_flags_present", "message"),
    [
        (None, True, False, "gateway_group.vm_ha"),
        (object(), False, False, "--local-config-file"),
        (object(), True, True, "cannot be combined"),
    ],
)
def test_vm_ha_peer_rotation_preparation_rejects_unsupported_requests(
    plan_vm_ha: object | None,
    local_config_was_explicit: bool,
    approval_flags_present: bool,
    message: str,
) -> None:
    plan = SimpleNamespace(vm_ha=plan_vm_ha)

    with pytest.raises(typer.BadParameter, match=message):
        _validate_vm_ha_peer_rotation_preparation(
            plan,
            local_config_was_explicit=local_config_was_explicit,
            approval_flags_present=approval_flags_present,
        )


def test_vm_ha_peer_rotation_preparation_accepts_explicit_vm_ha_request() -> None:
    _validate_vm_ha_peer_rotation_preparation(
        SimpleNamespace(vm_ha=object()),
        local_config_was_explicit=True,
        approval_flags_present=False,
    )


@pytest.mark.parametrize(
    "approval_option",
    (
        "--approve-vm-ha-migration",
        "--recover-vm-ha-migration",
        "--replace-failed-vm-ha-passive",
    ),
)
def test_vm_ha_peer_rotation_preparation_rejects_each_approval_flag_before_effects(
    tmp_path: Path,
    approval_option: str,
) -> None:
    config_path = tmp_path / "vm-ha.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    plan = SimpleNamespace(vm_ha=object(), validate=lambda: None)

    class ForbiddenVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            raise AssertionError("VMManager must not be constructed")

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value={}),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli.VMManager", ForbiddenVMManager),
    ):
        result = CliRunner().invoke(
            app,
            [
                "apply",
                "--local-config-file",
                str(config_path),
                "--prepare-vm-ha-peer-rotation",
                approval_option,
                "approval-digest",
            ],
        )

    assert result.exit_code != 0
    assert "invalid-arguments" in result.output


def test_vm_ha_managed_apply_orders_exact_non_owner_before_promoted_owner() -> None:
    active = SimpleNamespace(
        vm_ha_node=SimpleNamespace(
            node_id="node-active",
            role=SimpleNamespace(value="active"),
        )
    )
    passive = SimpleNamespace(
        vm_ha_node=SimpleNamespace(
            node_id="node-passive",
            role=SimpleNamespace(value="passive"),
        )
    )
    plan = SimpleNamespace(
        vm_ha=object(),
        iter_instance_configs=lambda: iter([active, passive]),
    )
    lifecycle = _lifecycle_state(status=VMHALifecycleStatus.ACTIVATING)
    assert lifecycle.transaction is not None
    lifecycle = replace(
        lifecycle,
        transaction=replace(
            lifecycle.transaction,
            resource_bindings=(
                ("shared-allocation-id", "shared-private"),
                ("shared-allocation-owner-compute", "compute-1"),
                ("shared-allocation-owner-nic", "eth0"),
            ),
        ),
    )
    binding = SimpleNamespace(
        nodes=(
            SimpleNamespace(
                node_id="node-active",
                compute_id="compute-0",
                network_interface_name="eth0",
            ),
            SimpleNamespace(
                node_id="node-passive",
                compute_id="compute-1",
                network_interface_name="eth0",
            ),
        )
    )

    owner = _vm_ha_bound_owner_node_id(binding, lifecycle)

    assert owner == "node-passive"
    assert _vm_ha_apply_order_for_owner(plan, owner) == [active, passive]


def test_vm_ha_authoritative_binding_materializes_exact_current_owner() -> None:
    previous = _lifecycle_state(status=VMHALifecycleStatus.PROVISIONING)
    members = (
        replace(previous.members[0], alias_allocation_ids=()),
        replace(previous.members[1], alias_allocation_ids=("shared-private",)),
    )
    binding = SimpleNamespace(
        cluster_id="cluster",
        shared_allocation_id="shared-private",
        route_runtime_id="route-runtime",
        nebius_service_account_id="service-account-a",
        nebius_authorized_key_id="authorized-key-a",
        route_targets=(
            VMHARouteTarget(
                project_id="project-test",
                network_id="network-a",
                workload_subnet_id="subnet-a",
                route_table_id="route-table-a",
            ),
        ),
        nodes=(
            SimpleNamespace(
                node_id="node-active",
                role=SimpleNamespace(value="active"),
                compute_id="compute-0",
                network_interface_name="eth0",
                nebius_credentials_sha256="d" * 64,
            ),
            SimpleNamespace(
                node_id="node-passive",
                role=SimpleNamespace(value="passive"),
                compute_id="compute-1",
                network_interface_name="eth0",
                nebius_credentials_sha256="d" * 64,
            ),
        ),
    )
    plan = SimpleNamespace(
        gateway_group=SimpleNamespace(security_group_ids=(), name="nebius-vpn-gw")
    )

    state = _active_vm_ha_lifecycle_state(
        plan=plan,
        runtime_binding=binding,
        members=members,
        project_id="project-test",
        previous=previous,
        status=VMHALifecycleStatus.ACTIVATING,
    )

    assert state.transaction is not None
    bindings = dict(state.transaction.resource_bindings)
    assert bindings["shared-allocation-owner-compute"] == "compute-1"
    assert bindings["shared-allocation-owner-nic"] == "eth0"

    with pytest.raises(RuntimeError, match="no exact shared-alias owner"):
        _active_vm_ha_lifecycle_state(
            plan=plan,
            runtime_binding=binding,
            members=tuple(replace(member, alias_allocation_ids=()) for member in members),
            project_id="project-test",
            previous=previous,
            status=VMHALifecycleStatus.ACTIVATING,
        )


def test_vm_ha_approval_digest_binds_current_revisions_and_recovery_domain() -> None:
    members = (
        SimpleNamespace(
            instance_index=0,
            node_id="node-a",
            role=SimpleNamespace(value="active"),
        ),
        SimpleNamespace(
            instance_index=1,
            node_id="node-b",
            role=SimpleNamespace(value="passive"),
        ),
    )
    generation = SimpleNamespace(
        generation_id="a" * 64,
        digests=SimpleNamespace(
            configuration="a" * 64,
            static_routes="b" * 64,
            bgp_policy="c" * 64,
        ),
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(
            cluster_id="cluster-a",
            members=members,
            generation=generation,
        ),
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway"),
    )
    observation = {
        "members": [
            {
                "compute_id": "compute-a",
                "compute_revision": "11",
                "instance_name": "gateway-0",
                "present": True,
            },
            {"instance_name": "gateway-1", "present": False},
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {"present": False},
    }

    migration = _vm_ha_migration_plan_digest(
        plan,
        observation,
        approval_kind="migration",
    )
    recovery = _vm_ha_migration_plan_digest(
        plan,
        observation,
        approval_kind="recovery",
    )
    changed = json.loads(json.dumps(observation))
    changed["members"][0]["compute_revision"] = "12"

    assert migration != recovery
    assert migration != _vm_ha_migration_plan_digest(
        plan,
        changed,
        approval_kind="migration",
    )


def test_activation_recovery_approval_requires_exact_configured_active_reset() -> None:
    plan_members = (
        SimpleNamespace(
            instance_index=0,
            node_id="node-active",
            role=SimpleNamespace(value="active"),
        ),
        SimpleNamespace(
            instance_index=1,
            node_id="node-passive",
            role=SimpleNamespace(value="passive"),
        ),
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(
            cluster_id="cluster",
            members=plan_members,
            generation=SimpleNamespace(
                generation_id="a" * 64,
                digests=SimpleNamespace(
                    configuration="a" * 64,
                    static_routes="b" * 64,
                    bgp_policy="c" * 64,
                ),
            ),
        ),
        gateway_group=SimpleNamespace(security_group_ids=(), name="nebius-vpn-gw"),
    )
    lifecycle = _lifecycle_state(status=VMHALifecycleStatus.ACTIVATING)
    assert lifecycle.transaction is not None
    lifecycle = replace(
        lifecycle,
        members=(
            replace(lifecycle.members[0], alias_allocation_ids=()),
            replace(lifecycle.members[1], alias_allocation_ids=("shared-private",)),
        ),
        transaction=replace(
            lifecycle.transaction,
            desired_state_digest=_canonical_digest(_vm_ha_desired_approval_state(plan)),
            checkpoint="before-activate-node-passive",
            pending_effect="activate-node-passive",
            resource_bindings=(
                ("shared-allocation-id", "shared-private"),
                ("shared-allocation-owner-compute", "compute-1"),
                ("shared-allocation-owner-nic", "eth0"),
            ),
        ),
    )
    observation = {
        "members": [
            {
                "aliases": ["shared-private"],
                "boot_disk_id": "disk-0",
                "compute_id": "compute-0",
                "compute_revision": "13",
                "instance_name": "nebius-vpn-gw-0",
                "network_interface_name": "eth0",
                "primary_allocation_id": "primary-0",
                "public_allocation_id": "public-0",
                "public_ip": "203.0.113.10",
                "subnet_id": "subnet-1",
                "present": True,
            },
            {
                "aliases": [],
                "boot_disk_id": "disk-1",
                "compute_id": "compute-1",
                "compute_revision": "14",
                "instance_name": "nebius-vpn-gw-1",
                "network_interface_name": "eth0",
                "primary_allocation_id": "primary-1",
                "public_allocation_id": "public-1",
                "public_ip": "203.0.113.11",
                "subnet_id": "subnet-1",
                "present": True,
            },
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "owner": {
                "compute_id": "compute-0",
                "network_interface_name": "eth0",
            },
            "present": True,
        },
    }

    approval = _vm_ha_activation_recovery_approval_state(
        plan,
        lifecycle,
        observation,
    )

    assert approval["lifecycle_record_sha256"] == lifecycle.record_sha256
    assert approval["recovery_mode"] == "configured-active-fenced-reset"

    foreign = json.loads(json.dumps(observation))
    foreign["members"][0]["boot_disk_id"] = "foreign-disk"
    with pytest.raises(ValueError, match="member identity changed"):
        _vm_ha_activation_recovery_approval_state(plan, lifecycle, foreign)

    stale_owner = json.loads(json.dumps(observation))
    stale_owner["shared_allocation"]["owner"]["compute_id"] = "compute-1"
    with pytest.raises(ValueError, match="configured-active cloud owner"):
        _vm_ha_activation_recovery_approval_state(plan, lifecycle, stale_owner)


def test_changed_activation_intent_is_classified_before_exact_resume():
    from nebius_vpngw.cli import _require_vm_ha_resume_intent

    state = _lifecycle_state(status=VMHALifecycleStatus.ACTIVATING)
    assert state.transaction is not None
    path = Path("gateway with spaces.yaml")
    _require_vm_ha_resume_intent(state, state.transaction.desired_state_digest, path)
    changed = "1" * 64 if state.transaction.desired_state_digest != "1" * 64 else "2" * 64
    with pytest.raises(RuntimeError, match="cannot resume") as error:
        _require_vm_ha_resume_intent(state, changed, path)
    assert "--local-config-file 'gateway with spaces.yaml' --repair" in str(error.value)
    assert "no overall outage limit" in str(error.value)


def test_failed_passive_replacement_digest_binds_checkpoint_and_exact_observation() -> None:
    members = (
        VMHALifecycleMember(
            instance_index=0,
            instance_name="gateway-0",
            node_id="node-active",
            role="active",
            compute_id="compute-0",
            network_interface_name="eth0",
            public_ip="203.0.113.10",
            compute_revision="10",
            disk_id="disk-0",
            network_interface_subnet_id="subnet-1",
            primary_allocation_id="primary-0",
            public_allocation_id="public-0",
            alias_allocation_ids=("shared-1",),
        ),
        VMHALifecycleMember(
            instance_index=1,
            instance_name="gateway-1",
            node_id="node-passive",
            role="passive",
            compute_id="compute-1",
            network_interface_name="eth0",
            public_ip="203.0.113.11",
            compute_revision="11",
            disk_id="disk-1",
            network_interface_subnet_id="subnet-1",
            primary_allocation_id="primary-1",
            public_allocation_id="public-1",
        ),
    )
    original = {
        "members": [
            {
                "aliases": ["shared-1"],
                "boot_disk_id": "disk-0",
                "compute_id": "compute-0",
                "compute_revision": "10",
                "instance_name": "gateway-0",
                "present": True,
            },
            {
                "aliases": [],
                "boot_disk_id": "disk-1",
                "compute_id": "compute-1",
                "compute_revision": "11",
                "instance_name": "gateway-1",
                "present": True,
            },
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-1",
            "owner": {"compute_id": "compute-0", "network_interface_name": "eth0"},
            "present": True,
        },
    }
    state = VMHALifecycleState.start_provisioning(
        project_id="project-test",
        gateway_name="gateway",
        cluster_id="cluster",
        allocation_name="gateway-cluster-shared-private-ip",
        members=members,
        operation_id="e" * 64,
        approval_kind="migration",
        approval_digest="a" * 64,
        desired_state_digest="b" * 64,
        current_state_digest="c" * 64,
        initial_resource_bindings={
            "compute:gateway-0": "compute-0",
            "compute:gateway-1": "compute-1",
            "disk:gateway-0": "disk-0",
            "disk:gateway-1": "disk-1",
            "primary-allocation:gateway-1:eth0": "primary-1",
            "public-allocation:gateway-1:eth0": "public-1",
        },
        current_observation=original,
    )
    assert state.transaction is not None
    transaction = state.transaction.advance(
        predecessor_sha256=state.record_sha256,
        completed_effect="provision-gateway-1-boot-disk",
    )
    state = replace(state, transaction=transaction)
    state = replace(
        state,
        transaction=transaction.advance(
            predecessor_sha256=state.record_sha256,
            completed_effect="provision-gateway-1-compute",
        ),
    )
    plan = SimpleNamespace(vm_ha=object())
    current = json.loads(json.dumps(original))
    current["members"][1]["compute_revision"] = "12"

    with pytest.raises(ValueError, match="no durable bootstrap-timeout evidence"):
        _vm_ha_failed_passive_replacement_plan(plan, state, current)
    transaction = state.transaction
    assert transaction is not None
    state = replace(
        state,
        transaction=transaction.advance(
            predecessor_sha256=state.record_sha256,
            completed_effect="verify-1-bootstrap-timeout-gateway-1",
        ),
    )
    passive_name, digest = _vm_ha_failed_passive_replacement_plan(plan, state, current)

    assert passive_name == "gateway-1"
    assert len(digest) == 64
    changed = json.loads(json.dumps(current))
    changed["members"][0]["compute_revision"] = "changed"
    with pytest.raises(ValueError, match="unrelated cloud drift"):
        _vm_ha_failed_passive_replacement_plan(plan, state, changed)


@pytest.mark.parametrize("after_repair", (False, True))
@pytest.mark.parametrize("drift", (None, "compute", "disk", "allocation", "route"))
def test_missing_standby_approval_binds_managed_ssh_rotation(
    tmp_path: Path, after_repair: bool, drift: str | None
) -> None:
    members = (
        VMHALifecycleMember(
            instance_index=0,
            instance_name="gateway-0",
            node_id="node-active",
            role="active",
            compute_id="compute-0",
            network_interface_name="eth0",
            public_ip="203.0.113.10",
            compute_revision="10",
            disk_id="disk-0",
            network_interface_subnet_id="subnet-1",
            primary_allocation_id="primary-0",
            public_allocation_id="public-0",
            alias_allocation_ids=("shared-1",),
        ),
        VMHALifecycleMember(
            instance_index=1,
            instance_name="gateway-1",
            node_id="node-passive",
            role="passive",
            compute_id="compute-1",
            network_interface_name="eth0",
            public_ip="203.0.113.11",
            compute_revision="11",
            disk_id="disk-1",
            network_interface_subnet_id="subnet-1",
            primary_allocation_id="primary-1",
            public_allocation_id="public-1",
        ),
    )
    desired = {"desired": "unchanged"}
    state = VMHALifecycleState.start_provisioning(
        project_id="project-test",
        gateway_name="gateway",
        cluster_id="cluster",
        allocation_name="gateway-cluster-shared-private-ip",
        members=members,
        operation_id="initial-operation",
        approval_kind="migration",
        approval_digest="a" * 64,
        desired_state_digest=_canonical_digest(desired),
        current_state_digest="c" * 64,
        initial_resource_bindings={
            "compute:gateway-0": "compute-0",
            "compute:gateway-1": "compute-1",
            "disk:gateway-0": "disk-0",
            "disk:gateway-1": "disk-1",
            "primary-allocation:gateway-0:eth0": "primary-0",
            "primary-allocation:gateway-1:eth0": "primary-1",
            "public-allocation:gateway-0:eth0": "public-0",
            "public-allocation:gateway-1:eth0": "public-1",
            "shared-allocation-id": "shared-1",
            "shared-allocation-owner-compute": "compute-0",
            "shared-allocation-owner-nic": "eth0",
        },
    )
    state = replace(
        state,
        status=VMHALifecycleStatus.ACTIVE,
        allocation_id="shared-1",
        route_runtime_id="route-runtime-1",
        route_targets=("route-table-1:10.0.0.0/8",),
    )
    observation = {
        "members": [
            {
                "aliases": ["shared-1"],
                "boot_disk_id": "disk-0",
                "compute_id": "compute-0",
                "compute_revision": "10",
                "instance_name": "gateway-0",
                "network_interface_name": "eth0",
                "present": True,
                "primary_allocation_id": "primary-0",
                "public_allocation_id": "public-0",
                "state": "running",
            },
            {"instance_name": "gateway-1", "present": False},
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-1",
            "owner": {
                "compute_id": "compute-0",
                "network_interface_name": "eth0",
            },
            "present": True,
        },
    }
    rotation = VMHASSHIdentityRotationIntent(
        hostname="gateway-1",
        trust_scope_sha256="d" * 64,
        old_fingerprint="SHA256:old",
        predecessor_receipt_sha256="e" * 64,
        predecessor_projection_sha256="f" * 64,
    )
    plan = SimpleNamespace(vm_ha=object())
    assert state.transaction is not None
    resources = dict(state.transaction.resource_bindings)
    if after_repair:
        from nebius_vpngw.repair_guest import GUARD

        resources["heartbeat-initial-artifact"] = "a" * 64
        for member in members:
            resources["repair-reset:" + member.instance_name] = json.dumps(
                {
                    "operation": state.transaction.operation_id,
                    "compute": member.compute_id,
                    "disk": member.disk_id,
                    "artifact": "a" * 64,
                    "boot": "boot-" + member.node_id,
                    "guard": hashlib.sha256(GUARD).hexdigest(),
                }
            )
    if drift == "route":
        resources["route:managed-route"] = "foreign-route"
    state = replace(
        state,
        transaction=replace(
            state.transaction,
            approval_kind="repair" if after_repair else "migration",
            resource_bindings=tuple(sorted(resources.items())),
            checkpoint="activation-complete",
            completed_effects=("repair-reset-node-active", "repair-reset-node-passive")
            if after_repair
            else (),
        ),
    )
    before = state.record_sha256
    if drift == "compute":
        observation["members"][0]["compute_id"] = "foreign-compute"
    elif drift == "disk":
        observation["members"][0]["boot_disk_id"] = "foreign-disk"
    elif drift == "allocation":
        observation["shared_allocation"]["allocation_id"] = "foreign-allocation"

    with patch(
        "nebius_vpngw.cli._vm_ha_desired_approval_state",
        return_value=desired,
    ):
        if drift is not None:
            with pytest.raises(ValueError, match="owner is not stable|identity drift"):
                _vm_ha_missing_standby_replacement_plan(plan, state, observation)
            return
        without_rotation = _vm_ha_missing_standby_replacement_plan(
            plan,
            state,
            observation,
        )
        with_rotation = _vm_ha_missing_standby_replacement_plan(
            plan,
            state,
            observation,
            ssh_identity_rotation=rotation,
        )
        changed_predecessor = _vm_ha_missing_standby_replacement_plan(
            plan,
            state,
            observation,
            ssh_identity_rotation=replace(
                rotation,
                predecessor_receipt_sha256="1" * 64,
            ),
        )

    assert with_rotation.ssh_identity_rotation == rotation
    assert with_rotation.approval_digest != without_rotation.approval_digest
    assert with_rotation.operation_id != without_rotation.operation_id
    assert changed_predecessor.approval_digest != with_rotation.approval_digest
    assert state.record_sha256 == before
    assert dict(state.transaction.resource_bindings) == resources
    successor = VMHALifecycleState.start_missing_standby_replacement(
        state,
        target_instance_name=without_rotation.target_instance_name,
        replacement_cycle=without_rotation.replacement_cycle,
        replacement_disk_name=without_rotation.replacement_disk_name,
        operation_id=without_rotation.operation_id,
        approval_digest=without_rotation.approval_digest,
        desired_state_digest=state.transaction.desired_state_digest,
        current_state_digest=_canonical_digest(observation),
        current_observation=observation,
        artifact_sha256="a" * 64,
    )
    store = VMHALifecycleStore(tmp_path / "gateway.yaml")
    store.write_verified(state)
    if after_repair:
        altered = dict(successor.transaction.resource_bindings)
        del altered["repair-reset:gateway-1"]
        with pytest.raises(ValueError, match="changed prior audit history"):
            store.write_verified(
                replace(
                    successor,
                    transaction=replace(
                        successor.transaction, resource_bindings=tuple(sorted(altered.items()))
                    ),
                ),
                predecessor_sha256=before,
            )
        assert (
            store.read(expected_project_id="project-test", expected_gateway_name="gateway") == state
        )
    store.write_verified(successor, predecessor_sha256=before)
    assert (
        store.read(expected_project_id="project-test", expected_gateway_name="gateway") == successor
    )


def test_missing_standby_approval_ignores_only_the_live_owners_bgp_churn() -> None:
    from nebius_vpngw.deploy.vm_ha_routes import ManagedRouteKind

    members = (
        VMHALifecycleMember(
            instance_index=0,
            instance_name="gateway-0",
            node_id="node-active",
            role="active",
            compute_id="compute-0",
            network_interface_name="eth0",
            public_ip="203.0.113.10",
            compute_revision="10",
            disk_id="disk-0",
            network_interface_subnet_id="subnet-1",
            primary_allocation_id="primary-0",
            public_allocation_id="public-0",
            alias_allocation_ids=("shared-1",),
        ),
        VMHALifecycleMember(
            instance_index=1,
            instance_name="gateway-1",
            node_id="node-passive",
            role="passive",
            compute_id="compute-1",
            network_interface_name="eth0",
            public_ip="203.0.113.11",
            compute_revision="11",
            disk_id="disk-1",
            network_interface_subnet_id="subnet-1",
            primary_allocation_id="primary-1",
            public_allocation_id="public-1",
        ),
    )
    desired = {"desired": "unchanged"}
    state = VMHALifecycleState.start_provisioning(
        project_id="project-test",
        gateway_name="gateway",
        cluster_id="cluster",
        allocation_name="gateway-cluster-shared-private-ip",
        members=members,
        operation_id="initial-operation",
        approval_kind="migration",
        approval_digest="a" * 64,
        desired_state_digest=_canonical_digest(desired),
        current_state_digest="c" * 64,
        initial_resource_bindings={
            "compute:gateway-0": "compute-0",
            "compute:gateway-1": "compute-1",
            "disk:gateway-0": "disk-0",
            "disk:gateway-1": "disk-1",
            "primary-allocation:gateway-0:eth0": "primary-0",
            "primary-allocation:gateway-1:eth0": "primary-1",
            "public-allocation:gateway-0:eth0": "public-0",
            "public-allocation:gateway-1:eth0": "public-1",
            "shared-allocation-id": "shared-1",
            "shared-allocation-owner-compute": "compute-0",
            "shared-allocation-owner-nic": "eth0",
        },
    )
    state = replace(
        state,
        status=VMHALifecycleStatus.ACTIVE,
        allocation_id="shared-1",
        route_runtime_id="route-runtime-1",
        route_targets=("route-table-1:10.0.0.0/8",),
    )
    target = VMHARouteTarget(
        project_id="project-test",
        network_id="network-1",
        workload_subnet_id="subnet-workload",
        route_table_id="route-table-1",
    )

    def route(route_id: str, prefix: str, kind: ManagedRouteKind = ManagedRouteKind.BGP) -> dict:
        return {
            "allocation_id": "shared-1",
            "authority_labels": NebiusSDKRouteBackend._authority_labels(
                cluster_id="cluster",
                allocation_id="shared-1",
                route_target=target,
                route_kind=kind,
            ),
            "name": route_id,
            "prefix": prefix,
            "route_id": route_id,
            "route_table_id": "route-table-1",
        }

    reviewed = {
        "members": [
            {
                "aliases": ["shared-1"],
                "boot_disk_id": "disk-0",
                "compute_id": "compute-0",
                "compute_revision": "10",
                "instance_name": "gateway-0",
                "network_interface_name": "eth0",
                "present": True,
                "primary_allocation_id": "primary-0",
                "public_allocation_id": "public-0",
                "state": "running",
            },
            {"instance_name": "gateway-1", "present": False},
        ],
        "route_targets": [target.model_dump()],
        "routes": [
            route("bgp", "192.168.1.0/24"),
            route("static", "192.168.9.0/24", ManagedRouteKind.STATIC),
        ],
        "shared_allocation": {
            "allocation_id": "shared-1",
            "owner": {"compute_id": "compute-0", "network_interface_name": "eth0"},
            "present": True,
            "resource_revision": "5",
        },
    }
    # A flap relearns the prefix under a new id, learns another and advances
    # the shared allocation's revision.
    flapped = json.loads(json.dumps(reviewed))
    flapped["routes"] = [
        route("bgp-relearned", "192.168.1.0/24"),
        route("bgp-new", "192.168.2.0/24"),
        route("static", "192.168.9.0/24", ManagedRouteKind.STATIC),
    ]
    flapped["shared_allocation"]["resource_revision"] = "8"
    static_changed = json.loads(json.dumps(reviewed))
    static_changed["routes"][1]["prefix"] = "192.168.10.0/24"
    plan = SimpleNamespace(vm_ha=object())

    with patch("nebius_vpngw.cli._vm_ha_desired_approval_state", return_value=desired):
        approval = _vm_ha_missing_standby_replacement_plan(plan, state, reviewed)
        after_flap = _vm_ha_missing_standby_replacement_plan(plan, state, flapped)
        after_static = _vm_ha_missing_standby_replacement_plan(plan, state, static_changed)

    assert after_flap.approval_digest == approval.approval_digest
    assert after_flap.operation_id == approval.operation_id
    assert after_static.approval_digest != approval.approval_digest


def test_vm_ha_apply_stops_before_external_mutation_when_runtime_is_blocked(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "vm-ha-blocked.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    plan = SimpleNamespace(
        vm_ha=object(), validate=lambda: None, iter_instance_configs=lambda: iter(())
    )

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value={}),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch(
            "nebius_vpngw.cli._vm_ha_activation_blockers",
            return_value=("authoritative-runtime-unavailable",),
        ),
        patch("nebius_vpngw.cli.VMManager") as manager,
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 1
    assert "BLOCKED before external mutation" in result.stdout
    manager.assert_not_called()


def test_vm_ha_apply_authenticates_runtime_credentials_before_effect_boundaries(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "vm-ha-credential-blocked.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    planned_instances = (
        SimpleNamespace(vm_ha_node=SimpleNamespace(node_id="node-active")),
        SimpleNamespace(vm_ha_node=SimpleNamespace(node_id="node-passive")),
    )
    plan = SimpleNamespace(
        vm_ha=object(),
        gateway_group=SimpleNamespace(name="gateway"),
        validate=lambda: None,
        iter_instance_configs=lambda: iter(planned_instances),
    )
    local_cfg = {
        "project_id": "project-test",
        "gateway_group": {"name": "gateway", "vm_spec": {}},
    }

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch(
            "nebius_vpngw.cli.inspect_managed_vm_ha_credentials",
            side_effect=VMHACredentialIdentityError("authentication-failed"),
        ) as preflight,
        patch("nebius_vpngw.cli._ensure_authentication") as authenticate,
        patch("nebius_vpngw.cli.VMHALifecycleStore") as lifecycle_store,
        patch("nebius_vpngw.cli.VMManager") as manager,
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 1
    assert "runtime credential inspection failed" in result.stdout
    assert "authentication-failed" in result.stdout
    preflight.assert_called_once()
    authenticate.assert_not_called()
    lifecycle_store.assert_called_once_with(config_path)
    lifecycle_store.return_value.write_verified.assert_not_called()
    manager.assert_not_called()


def test_vm_ha_apply_failed_retained_trust_preflight_does_not_create_default_directory(
    tmp_path: Path, monkeypatch
) -> None:
    config_path = tmp_path / "vm-ha.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    members = (
        SimpleNamespace(hostname="gateway-0", external_ip="203.0.113.10"),
        SimpleNamespace(hostname="gateway-1", external_ip="203.0.113.11"),
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster-a"),
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-west1"),
        validate=lambda: None,
        iter_instance_configs=lambda: iter(members),
    )
    monkeypatch.delenv("VPNGW_SSH_KNOWN_HOSTS_FILE", raising=False)
    monkeypatch.delenv("VPNGW_SSH_HOST_KEYS_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    calls: list[str] = []

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            calls.append("construct")

        def discover_vm_ha_members(self, spec):
            calls.append("discover")
            return {member.hostname: member.external_ip for member in members}

    with (
        patch(
            "nebius_vpngw.cli.load_local_config",
            return_value={
                "tenant_id": "tenant-a",
                "project_id": "project-a",
                "region_id": "eu-west1",
            },
        ),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 1
    assert "SSH trust preflight failed before external mutation" in result.stdout
    assert "retained-ssh-identity-unavailable" in result.stdout
    assert calls == ["construct", "discover"]
    scope = VMHASSHTrustScope(
        tenant_id="tenant-a",
        project_id="project-a",
        region_id="eu-west1",
        gateway_name="gateway",
        cluster_id="cluster-a",
    )
    default_directory = tmp_path / ".ssh" / "nebius-vpngw" / "host-keys" / "gateway" / scope.digest
    assert not default_directory.exists()
    assert not tuple(default_directory.glob("*.key"))


def test_vm_ha_apply_routes_cli_auth_failure_around_ssh_preflight_to_renderer(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "vm-ha.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    members = (
        SimpleNamespace(hostname="gateway-0", external_ip="203.0.113.10"),
        SimpleNamespace(hostname="gateway-1", external_ip="203.0.113.11"),
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster-a"),
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-west1"),
        validate=lambda: None,
        iter_instance_configs=lambda: iter(members),
    )

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def discover_vm_ha_members(self, spec):
            raise NebiusCLIAuthenticationError("PRIVATE_CLI_AUTH_DETAIL")

    with (
        patch(
            "nebius_vpngw.cli.load_local_config",
            return_value={
                "tenant_id": "tenant-a",
                "project_id": "project-a",
                "region_id": "eu-west1",
            },
        ),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 1
    assert "authentication-or-provider-unavailable" in result.stdout
    assert "Restore the selected authentication" in result.stdout
    assert "Repair prerequisite:" in result.stdout
    assert "SSH trust preflight failed" not in result.stdout
    assert "PRIVATE_CLI_AUTH_DETAIL" not in result.stdout
    assert "Traceback" not in result.stdout


@pytest.mark.parametrize("routing_mode", ("static", "bgp"))
def test_vm_ha_apply_ssh_recovery_is_shared_across_routing_modes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    routing_mode: str,
) -> None:
    config_path = tmp_path / f"vm-ha-{routing_mode}.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    members = (
        SimpleNamespace(hostname="gateway-0", external_ip="203.0.113.10"),
        SimpleNamespace(hostname="gateway-1", external_ip="203.0.113.11"),
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster-a"),
        gateway_group=SimpleNamespace(
            security_group_ids=(),
            name="gateway",
            region="eu-west1",
            routing_mode=routing_mode,
        ),
        validate=lambda: None,
        iter_instance_configs=lambda: iter(members),
    )
    local_cfg = {
        "tenant_id": "tenant-a",
        "project_id": "project-a",
        "region_id": "eu-west1",
        "gateway_group": {"routing_mode": routing_mode, "vm_spec": {}},
    }
    monkeypatch.delenv("VPNGW_SSH_KNOWN_HOSTS_FILE", raising=False)
    monkeypatch.delenv("VPNGW_SSH_HOST_KEYS_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def discover_vm_ha_members(self, spec):
            return {member.hostname: member.external_ip for member in members}

        def vm_ha_ssh_trust_bindings(self, spec, **kwargs):
            assert kwargs["retained_hosts"] == {member.hostname for member in members}
            return {member.hostname: (lambda: None) for member in members}

        def recover_vm_ha_ssh_host_keys(self, hostnames, **kwargs):
            raise AssertionError("recovery must stay lazy inside the shared resolver")

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch(
            "nebius_vpngw.cli.require_vm_ha_ssh_policy",
            side_effect=RuntimeError("stop after shared SSH recovery wiring"),
        ) as require_policy,
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 1
    assert "SSH trust preflight failed before external mutation" in result.stdout
    assert require_policy.call_args.args[0] == (
        ("gateway-0", "203.0.113.10"),
        ("gateway-1", "203.0.113.11"),
    )
    assert require_policy.call_args.kwargs["retained_hosts"] == {
        "gateway-0",
        "gateway-1",
    }
    assert require_policy.call_args.kwargs["allow_default_known_hosts_import"] is True
    assert set(require_policy.call_args.kwargs["default_known_hosts_bindings"]) == {
        "gateway-0",
        "gateway-1",
    }
    assert callable(require_policy.call_args.kwargs["host_identity_recovery"])


@pytest.mark.parametrize("staged_recreate", [False, True])
def test_vm_ha_apply_retains_lifecycle_identity_before_replacement(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    staged_recreate: bool,
) -> None:
    config_path = tmp_path / "vm-ha-replacement.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    lifecycle = _lifecycle_state(
        status=VMHALifecycleStatus.ACTIVE if staged_recreate else VMHALifecycleStatus.PROVISIONING
    )
    vm_ha_spec = SimpleNamespace(
        cluster_id=lifecycle.cluster_id,
        members=tuple(
            SimpleNamespace(
                instance_index=member.instance_index,
                node_id=member.node_id,
                role=SimpleNamespace(value=member.role),
            )
            for member in lifecycle.members
        ),
    )
    instances = tuple(
        SimpleNamespace(hostname=member.instance_name, external_ip=member.public_ip)
        for member in lifecycle.members
    )
    plan = SimpleNamespace(
        vm_ha=vm_ha_spec,
        gateway_group=SimpleNamespace(
            security_group_ids=(),
            name=lifecycle.gateway_name,
            region="eu-west1",
            vm_ha=vm_ha_spec,
        ),
        validate=lambda: None,
        iter_instance_configs=lambda: iter(instances),
    )
    local_cfg = {
        "tenant_id": "tenant-a",
        "project_id": lifecycle.project_id,
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
    }
    existing = {instances[0].hostname: instances[0].external_ip}
    if staged_recreate:
        existing[instances[1].hostname] = instances[1].external_ip
    monkeypatch.delenv("VPNGW_SSH_KNOWN_HOSTS_FILE", raising=False)
    monkeypatch.delenv("VPNGW_SSH_HOST_KEYS_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def discover_vm_ha_members(self, spec):
            return existing

        def vm_ha_ssh_trust_bindings(self, spec, **kwargs):
            assert kwargs["retained_hosts"] == set(existing)
            return {hostname: (lambda: None) for hostname in existing}

    def resolve_policy(hosts, **kwargs):
        if staged_recreate:
            from nebius_vpngw.deploy.ssh_policy import require_vm_ha_ssh_policy

            host_key = paramiko.RSAKey.generate(1024)
            known_hosts = tmp_path / "known_hosts"
            known_hosts.write_text(
                "".join(
                    f"{name},{address} {host_key.get_name()} {host_key.get_base64()}\n"
                    for name, address in hosts
                )
            )
            known_hosts.chmod(0o600)
            # Exercise the real fresh-host gate with no original laptop key.
            require_vm_ha_ssh_policy(
                hosts,
                environment={"VPNGW_SSH_KNOWN_HOSTS_FILE": str(known_hosts)},
                enrollment_hosts=kwargs["enrollment_hosts"],
                retained_hosts=kwargs["retained_hosts"],
                management_key_path=tmp_path / "unavailable-original-key",
                management_public_key=None,
                require_management_key=True,
            )
        raise RuntimeError("stop after lifecycle retention classification")

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch("nebius_vpngw.cli.VMHALifecycleStore.read", return_value=lifecycle),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch(
            "nebius_vpngw.cli.require_vm_ha_ssh_policy",
            side_effect=resolve_policy,
        ) as require_policy,
    ):
        result = CliRunner().invoke(
            app,
            [
                "apply",
                "--local-config-file",
                str(config_path),
                *(["--recreate-gw"] if staged_recreate else []),
            ],
        )

    assert result.exit_code == 1
    assert "stop after lifecycle retention classification" not in result.output
    assert require_policy.call_args.kwargs["enrollment_hosts"] == (
        set() if staged_recreate else {instances[1].hostname}
    )
    assert require_policy.call_args.kwargs["retained_hosts"] == {
        instance.hostname for instance in instances
    }


@pytest.mark.parametrize(
    ("problem", "expected_next_action"),
    (
        (
            VMHAReplacementSSHIdentityProblem.OPERATOR_SOURCE_CONFLICT,
            "remove VPNGW_SSH_KNOWN_HOSTS_FILE and VPNGW_SSH_HOST_KEYS_DIR from the "
            "intended product-managed invocation, then rerun apply to resume the "
            "checkpointed SSH identity rotation",
        ),
        (
            VMHAReplacementSSHIdentityProblem.MANAGED_PREDECESSOR_UNAVAILABLE,
            "restore the exact product-managed SSH trust predecessor bound to the "
            "checkpointed rotation, then rerun apply",
        ),
    ),
)
def test_vm_ha_apply_planner_projects_persisted_rotation_problem(
    tmp_path: Path,
    problem: VMHAReplacementSSHIdentityProblem,
    expected_next_action: str,
) -> None:
    config_path = tmp_path / "vm-ha-replacement.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    lifecycle = _lifecycle_state(status=VMHALifecycleStatus.PROVISIONING)
    vm_ha_spec = SimpleNamespace(
        cluster_id=lifecycle.cluster_id,
        members=tuple(
            SimpleNamespace(
                instance_index=member.instance_index,
                node_id=member.node_id,
                role=SimpleNamespace(value=member.role),
            )
            for member in lifecycle.members
        ),
    )
    instances = tuple(
        SimpleNamespace(hostname=member.instance_name, external_ip=member.public_ip)
        for member in lifecycle.members
    )
    plan = SimpleNamespace(
        vm_ha=vm_ha_spec,
        gateway={},
        gateway_group=SimpleNamespace(
            security_group_ids=(),
            name=lifecycle.gateway_name,
            region="eu-west1",
            vm_ha=vm_ha_spec,
        ),
        validate=lambda: None,
        iter_instance_configs=lambda: iter(instances),
    )
    local_cfg = {
        "tenant_id": "tenant-a",
        "project_id": lifecycle.project_id,
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
    }
    existing = {instances[0].hostname: instances[0].external_ip}
    rotation = VMHASSHIdentityRotationIntent(
        hostname=instances[1].hostname,
        trust_scope_sha256="d" * 64,
        old_fingerprint="SHA256:old",
        predecessor_receipt_sha256="e" * 64,
        predecessor_projection_sha256="f" * 64,
    )
    replacement = SimpleNamespace(
        target_instance_name=instances[1].hostname,
        authorization_persisted=True,
        ssh_identity_rotation=rotation,
    )

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def discover_vm_ha_members(self, spec):
            return existing

        def observe_vm_ha_migration_state(self, spec, local_prefixes=None, **_kwargs):
            return {"observation": "owner-only"}

    def reject_checkpointed_rotation(*_args, **kwargs):
        assert kwargs["rotate_identity_hosts"] == (instances[1].hostname,)
        raise VMHAReplacementSSHIdentityUnavailable(
            "checkpointed rotation prerequisite is unavailable",
            problem=problem,
        )

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch("nebius_vpngw.cli.VMHALifecycleStore.read", return_value=lifecycle),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch(
            "nebius_vpngw.cli._vm_ha_missing_standby_replacement_plan",
            return_value=replacement,
        ),
        patch(
            "nebius_vpngw.cli.require_vm_ha_ssh_policy",
            side_effect=reject_checkpointed_rotation,
        ),
        pytest.raises(_VMHAApplyPlanningFailed) as raised,
    ):
        _plan_vm_ha_apply_convergence(config_path)

    assert raised.value.reason == "replacement-ssh-identity-unavailable"
    assert raised.value.next_action == expected_next_action


def test_vm_ha_nebius_credential_failure_precedes_auth_manager_and_cloud(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "vm-ha-invalid-credentials.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    with (
        patch(
            "nebius_vpngw.cli.load_local_config",
            side_effect=ValueError("VM-HA Nebius credentials for node-a are unavailable"),
        ),
        patch("nebius_vpngw.cli._ensure_authentication") as authenticate,
        patch("nebius_vpngw.cli.VMManager") as manager,
        patch("nebius_vpngw.cli.VMHACloudAdapter") as cloud,
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 1
    assert "configuration-invalid" in result.stdout
    assert isinstance(result.exception, SystemExit)
    assert "Nebius credentials for node-a are unavailable" not in result.output
    authenticate.assert_not_called()
    manager.assert_not_called()
    cloud.assert_not_called()


@pytest.mark.parametrize("with_removed_tombstone", [False, True])
@pytest.mark.parametrize("execute", [False, True])
@pytest.mark.parametrize("cloud_drift", [False, True])
def test_vm_ha_migration_preserves_approval_through_durable_intent(
    tmp_path: Path,
    monkeypatch,
    with_removed_tombstone: bool,
    ordinary_handoff_preview,
    execute: bool,
    cloud_drift: bool,
) -> None:
    config_path = tmp_path / "vm-ha-migration.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    lifecycle_store = VMHALifecycleStore(config_path)
    removed = _lifecycle_state(status=VMHALifecycleStatus.REMOVED)
    if with_removed_tombstone:
        lifecycle_store.write_verified(removed)

    generation = SimpleNamespace(
        generation_id="a" * 64,
        digests=SimpleNamespace(
            configuration="a" * 64,
            static_routes="b" * 64,
            bgp_policy="c" * 64,
        ),
    )
    members = (
        SimpleNamespace(
            instance_index=0,
            node_id="node-active",
            role=SimpleNamespace(value="active"),
        ),
        SimpleNamespace(
            instance_index=1,
            node_id="node-passive",
            role=SimpleNamespace(value="passive"),
        ),
    )
    instances = tuple(
        SimpleNamespace(
            instance_index=member.instance_index,
            hostname=f"nebius-vpn-gw-{member.instance_index}",
            external_ip=f"203.0.113.{10 + member.instance_index}",
            vm_ha_node=member,
        )
        for member in members
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(
            cluster_id="cluster",
            generation=generation,
            members=members,
        ),
        gateway_group=SimpleNamespace(
            security_group_ids=(), name="nebius-vpn-gw", region="eu-west1"
        ),
        gateway={"local_prefixes": ["10.0.0.0/8"]},
        validate=lambda: None,
        iter_instance_configs=lambda: iter(instances),
    )
    plan.gateway_group.vm_ha = plan.vm_ha
    local_cfg = {
        "project_id": "project-test",
        "gateway_group": {"vm_spec": {}},
    }
    calls: list[str] = []
    manager_events: list[str] = []
    trust_policy = SimpleNamespace(
        managed_action="create",
        transport_targets=tuple((item.hostname, item.external_ip) for item in instances),
        pin_targets=tuple((item.hostname, item.hostname) for item in instances),
        fresh_identity_approval_sha256="1" * 64,
    )
    reservation_entered = [False]
    from nebius_vpngw.deploy.vm_ha_package import VMHAPackagePlan

    package = VMHAPackagePlan(
        "203.0.113.99",
        instances[0],
        None,
        {"wheel_sha256": "f" * 64},
        {},
        [],
        ["install"],
        "compute-active",
        None,
    )
    staged_parents = []

    def package_plan(artifact, **kwargs):
        artifact.dependency_plans = ((instances[0].hostname, package),)
        return artifact

    def stage(_ssh, selected, *_args, **_kwargs):
        assert selected is package
        assert len(selected.manifest["ha_parent"]) == 64
        staged_parents.append(selected.manifest["ha_parent"])

    monkeypatch.setattr("nebius_vpngw.cli._plan_vm_ha_package_dependencies", package_plan)
    monkeypatch.setattr("nebius_vpngw.deploy.vm_ha_package.stage", stage)

    def reserve(*args, **kwargs):
        assert kwargs["package"] is package
        assert staged_parents == [package.manifest["ha_parent"]]
        reservation_entered[0] = True
        return nullcontext(Mock())

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            manager_events.append("construct")

        def __enter__(self):
            manager_events.append("enter")
            return self

        def __exit__(self, *_args) -> None:
            manager_events.append("exit")

        def discover_vm_ha_members(self, spec):
            calls.append("discover")
            return {"nebius-vpn-gw-0": "203.0.113.99"}

        def verify_vm_ha_existing_identities(self, existing, **kwargs) -> None:
            calls.append("verify-existing")

        def check_changes(self, spec):
            calls.append("check-changes")
            return []

        def observe_vm_ha_migration_state(self, spec, local_prefixes, **_kwargs):
            return {
                "members": [
                    {
                        "instance_name": "nebius-vpn-gw-0",
                        "present": True,
                        "compute_id": "compute-active",
                        "boot_disk_id": "disk-active",
                        "compute_revision": "changed"
                        if cloud_drift and reservation_entered[0]
                        else "1",
                    }
                ],
                "shared_allocation": {"present": False},
                "route_targets": [],
                "routes": [],
            }

        def ensure_group(self, *args, **kwargs):
            raise AssertionError("dry-run must not provision")

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch(
            "nebius_vpngw.cli.require_vm_ha_ssh_policy",
            return_value=trust_policy,
        ) as require_trust,
        patch(
            "nebius_vpngw.deploy.provisioning_trust.publish", return_value={"trust": "verified"}
        ) as publish_trust,
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush") as ssh_push,
        patch("nebius_vpngw.cli._approve_disruption", return_value=True)
        if execute
        else nullcontext(),
        patch(
            "nebius_vpngw.deploy.ordinary_handoff.reserve",
            side_effect=reserve,
        )
        if execute
        else nullcontext(),
        patch.object(
            VMHALifecycleState,
            "start_provisioning",
            side_effect=AssertionError("durable boundary reached"),
        ) as durable_intent,
    ):
        result = CliRunner().invoke(
            app,
            ["apply", "--local-config-file", str(config_path), *([] if execute else ["--dry-run"])],
            input="y\n" if execute else None,
        )

    if not reservation_entered[0] and result.exception is not None:
        import traceback

        pytest.fail("".join(traceback.format_exception(result.exception.__context__)))
    if execute:
        assert reservation_entered[0], (result.stdout, result.exception)
        if cloud_drift:
            durable_intent.assert_not_called()
            assert "approval-state-changed" in result.stdout
            return
        assert "approval became stale" not in result.stdout, result.stdout
        assert durable_intent.call_count == 1, (result.stdout, result.exception)
        assert isinstance(result.exception, SystemExit)
        assert result.exit_code == 1
        assert "durable boundary reached" not in result.output
        return
    durable_intent.assert_not_called()
    assert "ha_parent" not in package.manifest
    assert staged_parents == []
    assert result.exit_code == 0, result.stdout
    assert "Ordinary gateway to VM-HA migration plan" in result.stdout
    assert (
        "Dry-run complete; no lifecycle, cloud, route, or host state was changed" in result.stdout
    )
    assert calls == ["discover", "verify-existing", "check-changes"]
    assert manager_events == ["construct", "enter", "exit"]
    assert require_trust.call_args.args[0] == (
        ("nebius-vpn-gw-0", "203.0.113.99"),
        ("nebius-vpn-gw-1", "203.0.113.11"),
    )
    assert require_trust.call_args.kwargs["additional_aliases"] == {
        "nebius-vpn-gw-0": ("203.0.113.10",),
        "nebius-vpn-gw-1": (),
    }
    assert require_trust.call_args.kwargs["persist_default_host_keys"] is False
    assert "would create the per-deployment SSH trust store" in result.stdout
    publish_trust.assert_not_called()
    ordinary_handoff_preview.assert_called_once()
    assert ssh_push.return_value.method_calls == []
    observed = lifecycle_store.read(
        expected_project_id="project-test",
        expected_gateway_name="nebius-vpn-gw",
    )
    assert observed == (removed if with_removed_tombstone else None)


@pytest.mark.parametrize("credential_action", ("reuse", "create"))
def test_fresh_ha_approval_survives_ephemeral_ssh_key_generation(
    tmp_path, monkeypatch, credential_action
):
    from nebius_vpngw import cli as cli_module
    from nebius_vpngw.deploy import credential_enrollment, ssh_policy

    config = tmp_path / "fresh-ha.yaml"
    config.write_text("version: 1\n")
    members = tuple(
        SimpleNamespace(
            instance_index=index,
            node_id=f"node-{index}",
            role=SimpleNamespace(value="active" if index == 0 else "passive"),
        )
        for index in range(2)
    )
    instances = tuple(
        SimpleNamespace(
            instance_index=member.instance_index,
            hostname=f"nebius-vpn-gw-{member.instance_index}",
            external_ip=f"203.0.113.{10 + member.instance_index}",
            vm_ha_node=member,
        )
        for member in members
    )
    generation = SimpleNamespace(
        generation_id="a" * 64,
        digests=SimpleNamespace(
            configuration="a" * 64, static_routes="b" * 64, bgp_policy="c" * 64
        ),
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster", generation=generation, members=members),
        gateway_group=SimpleNamespace(
            security_group_ids=(), name="nebius-vpn-gw", region="eu-west1"
        ),
        gateway={"local_prefixes": ["10.0.0.0/8"]},
        validate=lambda: None,
        iter_instance_configs=lambda: iter(instances),
    )
    plan.gateway_group.vm_ha = plan.vm_ha
    local = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "gateway_group": {"vm_spec": {}},
    }
    enrollment_calls = []
    if credential_action == "create":
        existing_plan = cli_module.inspect_managed_vm_ha_credentials()
        new_plan = SimpleNamespace(
            **{
                **vars(existing_plan),
                "action": "create",
                "command_action": "create",
                "credentials": None,
                "approval_record": lambda: {"action": "create"},
            }
        )
        monkeypatch.setattr(
            cli_module, "inspect_managed_vm_ha_credentials", lambda **kwargs: new_plan
        )

        def enroll(parent, _journal, selected, **kwargs):
            assert selected is new_plan
            assert kwargs["node_ids"] == ("node-0", "node-1")
            enrollment_calls.append(parent.state["bindings"]["runtime"]["approval"])
            parent.verified("credentials", {"enrolled": "exact-approved-plan"})
            return SimpleNamespace(
                credentials=existing_plan.credentials,
            )

        monkeypatch.setattr(credential_enrollment, "execute", enroll)
    policies = []
    monkeypatch.delenv(ssh_policy.KNOWN_HOSTS_ENV, raising=False)
    monkeypatch.delenv(ssh_policy.HOST_KEYS_DIR_ENV, raising=False)
    monkeypatch.setattr(ssh_policy.Path, "home", lambda: tmp_path)

    def prepare_trust(pairs, **kwargs):
        policy = ssh_policy.require_vm_ha_ssh_policy(
            pairs,
            enrollment_hosts=kwargs["enrollment_hosts"],
            trust_scope=kwargs["trust_scope"],
            managed_root=tmp_path / "trust",
            allow_managed_repair=kwargs["allow_managed_repair"],
            persist_default_host_keys=kwargs["persist_default_host_keys"],
        )
        policies.append(policy)
        return policy

    class Manager(_ContextManagedFake):
        def __init__(self, **kwargs):
            pass

        def discover_vm_ha_members(self, _spec):
            return {}

        def verify_vm_ha_existing_identities(self, *_args, **_kwargs):
            pass

        def check_changes(self, _spec):
            return []

        def observe_vm_ha_migration_state(self, *_args, **_kwargs):
            return {
                "members": [],
                "shared_allocation": {"present": False},
                "route_targets": [],
                "routes": [],
            }

    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch("nebius_vpngw.cli.require_vm_ha_ssh_policy", side_effect=prepare_trust),
        patch("nebius_vpngw.cli.VMManager", Manager),
        patch.object(
            VMHALifecycleState,
            "start_provisioning",
            side_effect=AssertionError("durable boundary reached"),
        ) as durable,
    ):
        command = ["apply", "-c", str(config), "--output-format", "json"]
        previews = [CliRunner().invoke(app, [*command, "--dry-run"]) for _ in range(2)]
        for preview in previews:
            assert preview.exit_code == 0, preview.stderr
        approvals = [json.loads(result.stdout)["approval"] for result in previews]
        assert policies[0].managed_receipt_sha256 != policies[1].managed_receipt_sha256
        assert not (tmp_path / ".ssh").exists() and not (tmp_path / "trust").exists()
        assert approvals[0] == approvals[1]
        original_target = instances[1].external_ip
        instances[1].external_ip = "203.0.113.12"
        changed = CliRunner().invoke(app, [*command, "--approve-disruption", approvals[0]])
        assert "approval-state-changed" in changed.output
        durable.assert_not_called()
        assert not (tmp_path / ".ssh").exists() and not (tmp_path / "trust").exists()
        instances[1].external_ip = original_target
        unapproved = CliRunner().invoke(app, command)
        assert json.loads(unapproved.stdout)["recovery"]["reason_code"] == "approval-required", (
            unapproved.stdout
        )
        assert enrollment_calls == []
        durable.assert_not_called()
        result = CliRunner().invoke(app, [*command, "--approve-disruption", approvals[0]])
        assert durable.call_count == 1, (result.stdout, result.exception)
        assert result.exit_code == 1
        assert "durable boundary reached" not in result.output
        assert enrollment_calls == ([approvals[0]] if credential_action == "create" else [])


def test_vm_ha_checkpoint_retains_the_ordinary_active_ssh_provenance() -> None:
    active = SimpleNamespace(
        instance_index=0,
        instance_name="gateway-0",
        role="active",
        compute_id="compute-0",
    )
    passive = SimpleNamespace(
        instance_index=1,
        instance_name="gateway-1",
        role="passive",
        compute_id="compute-1",
    )
    plan = SimpleNamespace(
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway"),
        vm_ha=SimpleNamespace(
            members=(
                SimpleNamespace(instance_index=0, role=SimpleNamespace(value="active")),
                SimpleNamespace(instance_index=1, role=SimpleNamespace(value="passive")),
            )
        ),
    )
    lifecycle = SimpleNamespace(
        members=(active, passive),
        transaction=SimpleNamespace(
            approval_kind="migration",
            completed_effects=("provision-gateway-1-compute",),
            resource_bindings=(
                ("compute:gateway-0", "compute-0"),
                ("compute:gateway-1", "compute-1"),
            ),
        ),
    )

    assert _vm_ha_ordinary_migration_ssh_hosts(plan, lifecycle, None) == {"gateway-0"}
    lifecycle.transaction.completed_effects = ()
    assert _vm_ha_ordinary_migration_ssh_hosts(plan, lifecycle, None) == set()
    lifecycle.transaction.completed_effects = (
        "provision-gateway-0-compute",
        "provision-gateway-1-compute",
    )
    assert _vm_ha_ordinary_migration_ssh_hosts(plan, lifecycle, None) == set()


def test_vm_ha_active_lifecycle_does_not_reread_ordinary_ssh_predecessor() -> None:
    lifecycle = SimpleNamespace(status=VMHALifecycleStatus.ACTIVE)
    assert (
        _vm_ha_ordinary_migration_ssh_import_hosts(
            lifecycle,
            None,
            {"gateway-0"},
        )
        == set()
    )
    lifecycle.status = VMHALifecycleStatus.ACTIVATING
    assert _vm_ha_ordinary_migration_ssh_import_hosts(
        lifecycle,
        None,
        {"gateway-0"},
    ) == {"gateway-0"}


def test_vm_ha_post_compute_refresh_rebinds_exact_current_members() -> None:
    instances = (
        SimpleNamespace(hostname="gateway-0", external_ip="203.0.113.10"),
        SimpleNamespace(hostname="gateway-1", external_ip="203.0.113.11"),
    )
    plan = SimpleNamespace(
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway"),
        vm_ha=object(),
        iter_instance_configs=lambda: iter(instances),
    )

    def active_binding() -> None:
        return None

    def passive_binding() -> None:
        return None

    manager = SimpleNamespace(
        discover_vm_ha_members=lambda _spec: {
            "gateway-0": "203.0.113.10",
            "gateway-1": "203.0.113.11",
        },
        vm_ha_ssh_trust_bindings=Mock(
            return_value={
                "gateway-0": active_binding,
                "gateway-1": passive_binding,
            }
        ),
        set_ssh_policy=Mock(),
    )
    refreshed = object()
    handoff = Mock()

    with patch(
        "nebius_vpngw.cli.require_vm_ha_ssh_policy",
        return_value=refreshed,
    ) as require_policy:
        result = _refresh_vm_ha_ssh_policy_after_compute(
            plan=plan,
            vm_manager=manager,
            vm_ips={
                "gateway-0": "203.0.113.10",
                "gateway-1": "203.0.113.11",
            },
            trust_scope=VMHASSHTrustScope(
                tenant_id="tenant-test",
                project_id="project-test",
                region_id="eu-west1",
                gateway_name="gateway",
                cluster_id="cluster-test",
            ),
            management_key_path=Path("/tmp/management-key"),
            management_public_key="ssh-ed25519 fixture",
            ordinary_migration_hosts={"gateway-0"},
            ordinary_handoffs=(handoff,),
        )

    assert result is refreshed
    manager.vm_ha_ssh_trust_bindings.assert_called_once_with(
        plan.gateway_group,
        retained_hosts={"gateway-0", "gateway-1"},
        ordinary_migration_hosts={"gateway-0"},
    )
    assert require_policy.call_args.args[0] == (
        ("gateway-0", "203.0.113.10"),
        ("gateway-1", "203.0.113.11"),
    )
    assert require_policy.call_args.kwargs["enrollment_hosts"] == ()
    assert require_policy.call_args.kwargs["allow_managed_repair"] is False
    assert require_policy.call_args.kwargs["allow_default_known_hosts_import"] is False
    assert require_policy.call_args.kwargs["default_known_hosts_bindings"] == {
        "gateway-0": active_binding,
        "gateway-1": passive_binding,
    }
    manager.set_ssh_policy.assert_called_once_with(refreshed)
    handoff.rebind_ssh.assert_called_once()
    assert handoff.rebind_ssh.call_args.args[0]._ssh_policy is refreshed


@pytest.mark.parametrize(
    ("failing_stage_role", "final_transition_fault", "peer_shapes", "start_destroyed"),
    [
        (None, None, (("gcp", "static"),), False),
        (None, "peer-channel-endpoint", (("gcp", "static"),), False),
        (None, "peer-channel-tls", (("gcp", "static"),), False),
        (None, "peer-evidence-unavailable", (("gcp", "static"),), False),
        (None, "peer-evidence-late", (("gcp", "static"),), False),
        (None, "peer-evidence-unavailable-json", (("gcp", "static"),), False),
        *[
            (None, "pair-" + boundary, (("generic", mode),), False)
            for boundary in (
                "prepared",
                "unlock-before",
                "unlock-after",
                "originating",
                "forwarding",
            )
            for mode in ("static", "bgp")
        ],
        (None, "prepare", (("gcp", "static"),), False),
        (None, "retained-prepare", (("gcp", "static"),), False),
        (None, "retained-prepare", (("gcp", "bgp"),), False),
        (None, "retained-prepare-activation-failure", (("gcp", "static"),), False),
        (None, "retained-prepare-activation-failure", (("gcp", "bgp"),), False),
        *[
            (None, "retained-prepare-" + boundary, (("gcp", mode),), False)
            for boundary in (
                "parent",
                "before-authorization",
                "after-authorization",
                "after-standby-restart",
                "receipt-before",
                "receipt-after",
            )
            for mode in ("static", "bgp")
        ],
        (None, "unchanged-plan", (("gcp", "bgp"),), False),
        (None, "initial-bootstrap", (("gcp", "static"),), False),
        (None, "fresh-parent-before-lifecycle", (("gcp", "static"),), False),
        (None, "fresh-parent-before-lifecycle", (("gcp", "bgp"),), False),
        (None, "attachment-corrective", (("gcp", "static"),), False),
        (None, "combined-attachments", (("gcp", "static"),), False),
        (None, "combined-attachments", (("gcp", "bgp"),), False),
        (None, "combined-upgrade-recovery", (("gcp", "static"),), False),
        (None, "parent-before-lifecycle", (("gcp", "static"),), False),
        (None, "parent-before-lifecycle", (("gcp", "bgp"),), False),
        (None, "parent-corrective", (("gcp", "static"),), False),
        (None, "completed-replacement", (("gcp", "static"),), False),
        (None, "completed-replacement", (("gcp", "bgp"),), False),
        (None, "prepare", (("aws", "bgp"),), False),
        (None, "prepare", (("azure", "static"), ("azure", "bgp")), False),
        (None, "prepare", (("cisco", "static"),), False),
        (None, "prepare", (("generic", "bgp"),), False),
        ("passive", None, (("gcp", "static"),), False),
        ("active", None, (("gcp", "static"),), False),
        (None, "before-write", (("gcp", "static"),), False),
        (None, "before-write-reversed-owner", (("gcp", "static"),), False),
        (None, "owner-failover-before-lock", (("gcp", "static"),), False),
        (None, "before-write-once", (("gcp", "static"),), False),
        (None, "before-write-once-v3", (("gcp", "static"),), False),
        (None, "after-write", (("gcp", "static"),), False),
        (None, "relock-failure", (("gcp", "static"),), False),
        (None, "package-failure", (("gcp", "static"),), False),
        (None, "package-known-failure", (("gcp", "static"),), False),
        (None, "package-first-failure", (("gcp", "static"),), False),
        (None, "package-artifact", (("gcp", "static"),), False),
        (None, "package-permission", (("gcp", "static"),), False),
        (None, "package-timeout", (("gcp", "static"),), False),
        (None, "package-authentication", (("gcp", "static"),), False),
        (None, "package-ssh", (("gcp", "static"),), False),
        (None, "package-channel", (("gcp", "static"),), False),
        (None, "package-eof", (("gcp", "static"),), False),
        (None, "stopped-readback-pending", (("gcp", "static"),), False),
        (None, "stopped-readback-blocked", (("gcp", "bgp"),), False),
        (None, None, (("gcp", "bgp"),), True),
        (None, "destroyed-lock-cycle", (("gcp", "bgp"),), True),
        (None, "destroyed-route-source", (("gcp", "static"),), True),
        (None, "destroyed-both", (("gcp", "bgp"),), True),
        (None, "destroyed-new-compute", (("gcp", "bgp"),), True),
    ]
    + [
        (None, f"recovery-package-{role}-{kind}", (("gcp", "static"),), False)
        for role in ("passive", "active")
        for kind in ("verification", "io")
    ]
    + [
        (None, f"upgrade-{phase}-{role}", (("gcp", "static"),), False)
        for phase in (
            "lock",
            "quiescent",
            "stopped-guarded",
            "package",
            "bootstrap",
            "unmarked-bootstrap",
            "mismatch-bootstrap",
        )
        for role in ("passive", "active")
    ],
)
def test_vm_ha_apply_delivers_nebius_credentials_passive_first_and_never_activates_partial_stage(
    approved_disruption,
    monkeypatch,
    tmp_path: Path,
    failing_stage_role: str | None,
    final_transition_fault: str | None,
    peer_shapes: tuple[tuple[str, str], ...],
    start_destroyed: bool,
) -> None:
    destroyed_runtime_bindings = {}
    if (final_transition_fault or "").startswith("destroyed-"):
        assert start_destroyed
        if final_transition_fault in {"destroyed-lock-cycle", "destroyed-both"}:
            destroyed_runtime_bindings["apply-lock-cycle"] = "operation-before-destroy"
        if final_transition_fault in {"destroyed-route-source", "destroyed-both"}:
            destroyed_runtime_bindings["ordinary-route-source"] = json.dumps(
                {"schema": "nebius-vpngw.ordinary-route-migration.v1", "sources": {}}
            )
        final_transition_fault = None
    stopped_readback_failure = (
        final_transition_fault
        if (final_transition_fault or "").startswith("stopped-readback-")
        else None
    )
    if stopped_readback_failure:
        final_transition_fault = "upgrade-package-passive"
    reversed_owner_case = final_transition_fault == "before-write-reversed-owner"
    if reversed_owner_case:
        final_transition_fault = "before-write"
    reversed_owner = False
    owner_node_id = "node-a"
    owner_compute_id = "compute-0"
    compute_states = {"compute-0": "running", "compute-1": "running"}
    deployment_roles = ["passive", "active"]
    config_path = tmp_path / "vm-ha.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    original_config = config_path.read_bytes()
    binding = SimpleNamespace(
        cluster_id="cluster-a",
        shared_allocation_id="shared-private",
        route_runtime_id="route-runtime-a",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest="b" * 64,
        bgp_policy_digest="c" * 64,
        nebius_project_id="project-test",
        nebius_service_account_id="service-account-test",
        nebius_authorized_key_id="authorized-key-test",
        nodes=(
            SimpleNamespace(
                node_id="node-a",
                role=SimpleNamespace(value="active"),
                compute_id="compute-0",
                network_interface_name="eth0",
                nebius_credentials_path="/installed/node-a.json",
                nebius_credentials_sha256="d" * 64,
            ),
            SimpleNamespace(
                node_id="node-b",
                role=SimpleNamespace(value="passive"),
                compute_id="compute-1",
                network_interface_name="eth0",
                nebius_credentials_path="/installed/node-b.json",
                nebius_credentials_sha256="d" * 64,
            ),
        ),
        route_targets=(
            VMHARouteTarget(
                project_id="project-test",
                network_id="network-a",
                workload_subnet_id="subnet-a",
                route_table_id="route-table-a",
            ),
        ),
    )
    binding.route_runtime_id = VMHARuntimeBinding.derive_route_runtime_id(
        binding.cluster_id, binding.shared_allocation_id, binding.route_targets
    )
    generation = SimpleNamespace(
        generation_id="a" * 64,
        digests=SimpleNamespace(
            configuration="a" * 64,
            static_routes="b" * 64,
            bgp_policy="c" * 64,
        ),
    )
    active = SimpleNamespace(
        instance_index=0,
        hostname="gateway-0",
        external_ip="",
        vm_ha_node=SimpleNamespace(
            instance_index=0,
            node_id="node-a",
            role=SimpleNamespace(value="active"),
        ),
        vm_ha_generation=generation,
    )
    passive = SimpleNamespace(
        instance_index=1,
        hostname="gateway-1",
        external_ip="",
        vm_ha_node=SimpleNamespace(
            instance_index=1,
            node_id="node-b",
            role=SimpleNamespace(value="passive"),
        ),
        vm_ha_generation=generation,
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(
            cluster_id="cluster-a",
            generation=generation,
            members=(active.vm_ha_node, passive.vm_ha_node),
        ),
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-west1"),
        gateway={},
        manage_routes=False,
        should_manage_routes=lambda: False,
        validate=lambda: None,
        iter_instance_configs=lambda: iter([active, passive]),
    )
    local_cfg = {
        "project_id": "project-test",
        "gateway_group": {"vm_spec": {}},
        "connections": [
            {"name": f"peer-{index}", "vendor": vendor, "routing_mode": mode}
            for index, (vendor, mode) in enumerate(peer_shapes)
        ],
    }
    plan.gateway_group.vm_ha = plan.vm_ha
    invocation = [1]

    class UpgradeEvents(list):
        def append(self, event):
            super().append(event)
            if (
                invocation[0] == 2
                and final_transition_fault == "combined-upgrade-recovery"
                and event[:2] == ("package", "passive")
            ):
                raise RuntimeError("injected before release frontier")
            if (
                invocation[0] == 2
                and final_transition_fault == "parent-corrective"
                and event[:2] == ("clear", "active")
            ):
                raise RuntimeError("injected after owner release")
            if invocation[0] == 2 and final_transition_fault == f"upgrade-{event[0]}-{event[1]}":
                raise RuntimeError("injected upgrade barrier interruption")

    observed = UpgradeEvents()
    source_bundles: list[object] = []
    ensure_calls = 0
    resume_calls = 0
    active_write_attempts = 0
    written_states: list[VMHALifecycleState] = []
    destroyed_sha256: str | None = None
    discovery_reads = 0

    class BoundResult(dict):
        vm_ha_runtime_binding = binding

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def discover_vm_ha_members(self, spec):
            nonlocal discovery_reads
            discovery_reads += 1
            if final_transition_fault == "destroyed-new-compute" and discovery_reads >= 3:
                return {"gateway-0": "203.0.113.10"}
            if ensure_calls:
                return {
                    "gateway-0": "203.0.113.10",
                    "gateway-1": "203.0.113.11",
                }
            return {}

        def verify_vm_ha_existing_identities(
            self, existing, *, policy=None, username="ubuntu"
        ) -> None:
            expected = (
                {
                    "gateway-0": "203.0.113.10",
                    "gateway-1": "203.0.113.11",
                }
                if ensure_calls
                else {}
            )
            assert existing == expected

        def check_changes(self, spec) -> list[tuple[str, VMDiff]]:
            return []

        def observe_vm_ha_migration_state(self, spec, local_prefixes=None, **_kwargs):
            if ensure_calls == 0:
                return {
                    "members": [],
                    "project_id": "project-test",
                    "route_targets": [
                        target.model_dump(mode="json") for target in binding.route_targets
                    ],
                    "routes": [],
                    "shared_allocation": {
                        "allocation_name": "gateway-cluster-a-shared-private-ip",
                        "present": False,
                    },
                }
            return {
                "members": [
                    {
                        "instance_name": f"gateway-{index}",
                        "present": True,
                        "compute_id": f"compute-{index}",
                        "state": compute_states[f"compute-{index}"],
                        "boot_disk_id": f"disk-{index}",
                        "compute_revision": str(11 + index),
                        "network_interface_name": "eth0",
                        "subnet_id": "subnet-a",
                        "primary_allocation_id": f"primary-{index}",
                        "public_allocation_id": f"public-{index}",
                        "public_ip": f"203.0.113.{10 + index}",
                        "aliases": ["shared-private"]
                        if f"compute-{index}" == owner_compute_id
                        else [],
                    }
                    for index in range(2)
                ],
                "project_id": "project-test",
                "route_targets": [
                    target.model_dump(mode="json") for target in binding.route_targets
                ],
                "routes": [],
                "shared_allocation": {
                    "allocation_id": "shared-private",
                    "allocation_name": "gateway-cluster-a-shared-private-ip",
                    "owner": {
                        "compute_id": owner_compute_id,
                        "network_interface_name": "eth0",
                    },
                    "present": True,
                },
            }

        def set_vm_ha_lifecycle_journal(self, journal) -> None:
            self.journal = journal

        def finalize_vm_ha_provisioning(self, spec, local_prefixes, public_targets):
            return (
                VMHALifecycleMember(
                    0,
                    "gateway-0",
                    "node-a",
                    "active",
                    "compute-0",
                    "eth0",
                    public_targets["gateway-0"],
                    "11",
                    "disk-0",
                    "subnet-a",
                    "primary-0",
                    "public-0",
                    () if reversed_owner else ("shared-private",),
                ),
                VMHALifecycleMember(
                    1,
                    "gateway-1",
                    "node-b",
                    "passive",
                    "compute-1",
                    "eth0",
                    public_targets["gateway-1"],
                    "12",
                    "disk-1",
                    "subnet-a",
                    "primary-1",
                    "public-1",
                    ("shared-private",) if reversed_owner else (),
                ),
            )

        def ensure_group(self, spec, recreate=False, local_prefixes=None):
            nonlocal ensure_calls
            ensure_calls += 1
            for index in range(2):
                effect = f"provision-gateway-{index}-compute"
                self.journal.begin(effect)
                self.journal.complete(
                    effect,
                    resource_updates={
                        f"compute:gateway-{index}": f"compute-{index}",
                        f"disk:gateway-{index}": f"disk-{index}",
                    },
                )
            return BoundResult({"gateway-0": "203.0.113.10", "gateway-1": "203.0.113.11"})

        def resume_vm_ha_activation(self, spec, local_prefixes=None):
            nonlocal resume_calls
            resume_calls += 1
            return BoundResult({"gateway-0": "203.0.113.10", "gateway-1": "203.0.113.11"})

        def wait_for_vm_network(self, vm_name, vm_ip, timeout=180, *, username="ubuntu") -> bool:
            return True

        def check_vm_health(self, vm_name, vm_ip, *, username="ubuntu") -> dict[str, object]:
            if final_transition_fault == "initial-bootstrap" and invocation[0] == 1:
                raise RuntimeError("injected initial bootstrap interruption")
            if (
                invocation[0] == 2
                and final_transition_fault
                and "bootstrap" in final_transition_fault
                and final_transition_fault.endswith(
                    "-" + ("active" if vm_name == "gateway-0" else "passive")
                )
            ):
                raise RuntimeError("injected upgrade bootstrap interruption")
            return {
                "reachable": True,
                "cloud_init_complete": True,
                "strongswan_installed": True,
                "frr_installed": True,
                "agent_installed": True,
                "esp4_ready": True,
                "esp4_reboot_pending": False,
                "message": "ready",
            }

    from nebius_vpngw.deploy.ssh_push import SSHPush

    stop_dispatches = []

    class FakeSSHPush:
        def prepare_client_authentication(self, vm_spec):
            assert vm_spec == local_cfg["gateway_group"]["vm_spec"]

        def stage_vm_ha_config(
            self,
            target,
            inst_cfg,
            cfg,
            *,
            runtime_binding,
            nebius_credentials_path,
        ):
            nonlocal reversed_owner, owner_node_id, owner_compute_id, deployment_roles
            if final_transition_fault == "owner-failover-before-lock":
                assert compute_states[f"compute-{inst_cfg.instance_index}"] == "running"
            observed.append(("stage", inst_cfg.vm_ha_node.role.value, runtime_binding))
            source_bundles.append(nebius_credentials_path)
            if inst_cfg.vm_ha_node.role.value == failing_stage_role:
                raise RuntimeError("injected credential staging failure")
            if (
                final_transition_fault == "owner-failover-before-lock"
                and invocation[0] == 2
                and inst_cfg.vm_ha_node.node_id == owner_node_id
            ):
                # The owner is staged last, after the ACTIVATING transition froze
                # the cloud proof: an automatic failover lands before any lock.
                reversed_owner = True
                owner_node_id = "node-b"
                owner_compute_id = "compute-1"
                compute_states["compute-0"] = "stopped"
                deployment_roles = ["active", "passive"]
            return SimpleNamespace(
                node_id=inst_cfg.vm_ha_node.node_id,
                generation_id="a" * 64,
                staged_file_sha256="d" * 64,
                configuration_digest="a" * 64,
                static_routes_digest="b" * 64,
                bgp_policy_digest="c" * 64,
            )

        def ensure_vm_ha_agent_package(
            self, target, inst_cfg, cfg, *, artifact=None, checkpoint_conversion=None
        ):
            assert artifact is not None
            role = inst_cfg.vm_ha_node.role.value
            observed.append(("package", role, binding))
            if (
                final_transition_fault
                and final_transition_fault.startswith("package-")
                and role
                == ("passive" if final_transition_fault == "package-first-failure" else "active")
            ):
                from nebius_vpngw.deploy.ssh_push import (
                    VMHAAgentArtifactError,
                    VMHAAgentArtifactProblem,
                )

                raise {
                    "package-failure": RuntimeError("injected active package failure TOP_SECRET"),
                    "package-known-failure": VMHAAgentPackageError(
                        "VM-HA exact agent package installation failed"
                    ),
                    "package-first-failure": VMHAAgentPackageError(
                        "VM-HA package predecessor changed after approval"
                    ),
                    "package-artifact": VMHAAgentArtifactError(
                        VMHAAgentArtifactProblem.CHANGED, "TOP_SECRET_PATH"
                    ),
                    "package-permission": PermissionError("TOP_SECRET_PATH"),
                    "package-timeout": TimeoutError("TOP_SECRET_ENDPOINT"),
                    "package-authentication": paramiko.AuthenticationException("TOP_SECRET"),
                    "package-ssh": paramiko.SSHException("TOP_SECRET"),
                    "package-channel": paramiko.ChannelException(1, "TOP_SECRET"),
                    "package-eof": EOFError("TOP_SECRET_REMOTE_DETAIL"),
                }[final_transition_fault]
            return {
                "schema": "nebius-vpngw/vm-ha-package-v1",
                "package_version": "test",
                "cryptography_version": "test",
                "cffi_version": "test",
            }

        def install_vm_ha_apply_lock(self, target, inst_cfg, cfg, *, runtime_binding, operation_id):
            self.apply_operation_id = operation_id
            if invocation[0] == 1:
                assert [role for phase, role, _binding in observed if phase == "package"][
                    -2:
                ] == deployment_roles
            observed.append(("lock", inst_cfg.vm_ha_node.role.value, runtime_binding))
            if (
                final_transition_fault == "relock-failure"
                and inst_cfg.vm_ha_node.role.value == "passive"
                and sum(phase == "lock" for phase, _role, _binding in observed) > 2
            ):
                raise RuntimeError("injected passive relock failure TOP_SECRET")
            return SimpleNamespace(
                node_id=inst_cfg.vm_ha_node.node_id,
                generation_id=inst_cfg.vm_ha_generation.generation_id,
                operation_id=operation_id,
            )

        def verify_vm_ha_apply_inhibition_quiescent(
            self, target, hostname, cfg, *, node_id, operation_id
        ):
            assert [role for phase, role, _ in observed if phase == "lock"][-2:] == deployment_roles
            observed.append(("quiescent", "active" if node_id == "node-a" else "passive", binding))

        def stop_vm_ha_mutation_services(self, target, hostname, cfg):
            assert [role for phase, role, _ in observed if phase == "quiescent"][
                -2:
            ] == deployment_roles
            stop_dispatches.append(
                (invocation[0], "active" if hostname == "gateway-0" else "passive")
            )
            observed.append(
                ("stopped-guarded", "active" if hostname == "gateway-0" else "passive", binding)
            )

        def install_vm_ha_apply_owner_adoption(
            self,
            target,
            inst_cfg,
            cfg,
            *,
            runtime_binding,
            lock_receipt,
        ):
            observed.append(("adopt", inst_cfg.vm_ha_node.role.value, runtime_binding))
            assert lock_receipt.node_id == inst_cfg.vm_ha_node.node_id
            return SimpleNamespace(node_id=lock_receipt.node_id)

        def push_config_and_reload(
            self,
            target,
            inst_cfg,
            cfg,
            *,
            staged_receipt,
            runtime_binding,
            agent_artifact,
            apply_operation_id,
            initialize_checkpoint,
            activation_recovery=None,
            deadline=None,
            serialize_activation=False,
        ) -> None:
            if (
                final_transition_fault == "retained-prepare-activation-failure"
                and invocation[0] == 3
                and inst_cfg.vm_ha_node.role.value == "active"
            ):
                raise RuntimeError("injected continuation activation failure")
            if activation_recovery is not None:
                from nebius_vpngw.deploy.activation_driver import activate

                return activate(
                    self,
                    target,
                    inst_cfg,
                    cfg,
                    recovery=activation_recovery,
                    staged_receipt=staged_receipt,
                    runtime_binding=runtime_binding,
                    agent_artifact=agent_artifact,
                    apply_operation_id=apply_operation_id,
                    initialize_checkpoint=initialize_checkpoint,
                )
            assert agent_artifact is not None
            assert apply_operation_id == self.apply_operation_id
            assert isinstance(initialize_checkpoint, bool)
            observed.append(("activate", inst_cfg.vm_ha_node.role.value, runtime_binding))

        def activation_control(self, target, inst_cfg, cfg, request, *, deadline):
            import time

            from test_ha_activation import observation

            result = observation(failed=None)
            result.update(materialized=True, complete=True, clock=time.monotonic())
            return result

        def clear_vm_ha_apply_lock(self, target, inst_cfg, cfg, *, receipt) -> None:
            if (
                invocation[0] == 1
                and inst_cfg.vm_ha_node.node_id == owner_node_id
                and final_transition_fault == "pair-unlock-before"
            ):
                raise KeyboardInterrupt("before owner unlock")
            observed.append(("clear", inst_cfg.vm_ha_node.role.value, binding))
            if (
                invocation[0] == 1
                and inst_cfg.vm_ha_node.node_id == owner_node_id
                and final_transition_fault == "pair-unlock-after"
            ):
                raise KeyboardInterrupt("after owner unlock")

    original_write_verified = VMHALifecycleStore.write_verified

    def write_verified_with_final_fault(
        store,
        state,
        *,
        predecessor_sha256=None,
    ) -> None:
        nonlocal active_write_attempts
        written_states.append(state)
        if state.status is VMHALifecycleStatus.ACTIVE:
            active_write_attempts += 1
        if (
            state.status is VMHALifecycleStatus.ACTIVE
            and final_transition_fault in {"before-write", "relock-failure"}
            and (not reversed_owner_case or invocation[0] == 2)
        ):
            raise RuntimeError("injected final ACTIVE persistence failure")
        if (
            state.status is VMHALifecycleStatus.ACTIVE
            and final_transition_fault in {"before-write-once", "before-write-once-v3"}
            and active_write_attempts == 1
        ):
            raise RuntimeError("injected one-time final ACTIVE persistence failure")
        original_write_verified(
            store,
            state,
            predecessor_sha256=predecessor_sha256,
        )
        if state.status is VMHALifecycleStatus.ACTIVE and final_transition_fault == "after-write":
            raise RuntimeError("injected post-write verification failure")

    waited_phases = []
    waited_budgets = []

    def wait_with_controller_shaped_status(*, predicate, inst_cfg, **_kwargs):
        waited_phases.append(_kwargs.get("phase"))
        waited_budgets.append(_kwargs.get("timeout_seconds"))
        if (
            final_transition_fault == "pair-forwarding"
            and invocation[0] == 1
            and _kwargs.get("phase") == "verify-owner-forwarding-and-routes"
        ):
            raise KeyboardInterrupt("before owner verification")
        base = {
            "node_id": inst_cfg.vm_ha_node.node_id,
            "apply_locked": _kwargs.get("expected_apply_locked") is True,
            "apply_operation_id": _kwargs.get("expected_operation_id"),
            "guard_boot_id": "boot-" + inst_cfg.vm_ha_node.node_id,
            "apply_convergence": {
                "fresh": True,
                "data_plane_mode": "passive",
                "boot_id": "boot-" + inst_cfg.vm_ha_node.node_id,
            },
            "controller_capabilities": ["independent-heartbeat-v6"],
            "heartbeat": {"schema_version": 6, "peer_v6_fresh": True},
            "observed_owner_node_id": owner_node_id,
            "ownership_epoch": "7",
            "pending_operation_id": None,
            "promotion_ready": False,
            "route_reconciliation": {
                "allocation_id": "shared-private",
                "digests": {
                    "configuration": "a" * 64,
                    "static_routes": "b" * 64,
                    "bgp_policy": "c" * 64,
                },
                "generation_id": "a" * 64,
                "operation_id": "route-operation-a",
                "owner_node_id": owner_node_id,
                "ownership_epoch": "7",
                "ownership_incarnation": 0,
                "route_runtime_id": binding.route_runtime_id,
            },
        }
        role = inst_cfg.vm_ha_node.role.value
        if str(_kwargs.get("phase", "")).startswith("verify-peer-channel-"):
            if (final_transition_fault or "").startswith("peer-evidence-"):
                from nebius_vpngw import cli as owner
                from nebius_vpngw.deploy.apply_diagnostics import Failure, VerificationFailure

                _kwargs["observation_callback"](
                    owner._VMHAWaitObservation(
                        "peer-heartbeat-tls-failure", owner.time.monotonic(), 2.0, 28.0
                    )
                )
                latest = (
                    "status-observation-unavailable"
                    if final_transition_fault.startswith("peer-evidence-unavailable")
                    else "status-arrived-after-deadline"
                )
                raise VerificationFailure(
                    Failure(_kwargs["phase"], "peer-heartbeat-tls-failure"),
                    Failure(_kwargs["phase"], latest),
                )
            if (final_transition_fault or "").startswith("peer-channel-"):
                from nebius_vpngw.deploy.apply_diagnostics import Failure, VerificationFailure

                reason = (
                    "peer-heartbeat-endpoint-unreachable"
                    if final_transition_fault == "peer-channel-endpoint"
                    else "peer-heartbeat-tls-failure"
                )
                raise VerificationFailure(
                    Failure(_kwargs["phase"], "peer-heartbeat-stale"),
                    Failure(_kwargs["phase"], reason),
                )
            # The pre-fence gate proves only the peer heartbeat channel; it
            # must accept fresh peers and reject a silent channel outright.
            assert predicate(base)
            assert not predicate(
                {**base, "heartbeat": {"schema_version": 6, "peer_v6_fresh": False}}
            )
            return base
        if _kwargs.get("phase") == "verify-owner-origination":
            # The controller publishes nested origination evidence while the
            # owner is still forwarding-fenced. Paired cold start must reach
            # this barrier before either region has learned remote routes.
            originating = {
                **base,
                "data_plane_mode": "originating",
                "origination": {"required": True, "ready": True},
            }
            assert predicate(originating)
            for evidence in (
                None,
                {},
                "ready",
                {"required": True, "ready": False},
                {"required": False, "ready": True},
                {"required": True, "ready": 1},
            ):
                assert not predicate({**originating, "origination": evidence})
            assert not predicate({**originating, "observed_owner_node_id": "foreign-owner"})
            assert not predicate({**originating, "data_plane_mode": "passive"})
            return originating
        # Controller-owned materialization has already established the
        # current-boot passive guard before the exact apply lock is checked.
        candidates = [{**base, "data_plane_mode": "passive"}]
        if inst_cfg.vm_ha_node.node_id != owner_node_id:
            pass
        else:
            later_valid_lineage = {
                **base,
                "data_plane_mode": "active",
                "promotion_ready": True,
                "route_reconciliation": {
                    **base["route_reconciliation"],
                    "ownership_incarnation": 1,
                },
            }
            invalid_lineage = {
                **base,
                "data_plane_mode": "active",
                "promotion_ready": True,
                "route_reconciliation": {
                    **base["route_reconciliation"],
                    "ownership_incarnation": -1,
                },
            }
            wrong_revision = {
                **base,
                "data_plane_mode": "active",
                "promotion_ready": True,
                "route_reconciliation": {
                    **base["route_reconciliation"],
                    "ownership_epoch": "8",
                },
            }
            if predicate(later_valid_lineage):
                if _kwargs.get("phase") != "verify-owner-origination":
                    assert not predicate(invalid_lineage)
                    assert not predicate(wrong_revision)
                return later_valid_lineage
            candidates.append({**base, "data_plane_mode": "active", "promotion_ready": True})
        for payload in candidates:
            if predicate(payload):
                return payload
        raise AssertionError(f"status predicate rejected controller-shaped {role} states")

    def fetch_controller_status(**kwargs):
        role = kwargs["inst_cfg"].vm_ha_node.role.value
        last = next(
            (
                phase
                for phase, member_role, _ in reversed(observed)
                if member_role == role and phase in {"lock", "clear"}
            ),
            None,
        )
        if (last == "lock") != bool(kwargs.get("expected_apply_locked")):
            from nebius_vpngw.cli import _VMHAAgentStatusStale

            raise _VMHAAgentStatusStale("expected lock transition", predicate="apply-lock-held")
        mode = (
            "active"
            if kwargs["inst_cfg"].vm_ha_node.node_id == owner_node_id and last == "clear"
            else "passive"
        )
        return wait_with_controller_shaped_status(
            predicate=lambda payload: (
                cli._owner_activation_predicate(payload, owner=owner_node_id, binding=binding)
                is None
                if mode == "active"
                else payload.get("data_plane_mode") == mode
            ),
            **kwargs,
        )

    idempotent_result = None
    continuation_result = None
    prepared_state = None
    credential_bindings = {
        "credential-service-account:node-a": "service-account-test",
        "credential-authorized-key:node-a": "authorized-key-test",
        "credential-sha256:node-a": "d" * 64,
        "credential-service-account:node-b": "service-account-test",
        "credential-authorized-key:node-b": "authorized-key-test",
        "credential-sha256:node-b": "d" * 64,
    }
    verified_credentials = SimpleNamespace(
        service_account_id="service-account-test",
        project_id="project-test",
        resource_bindings=lambda: credential_bindings,
        approval_records=lambda: [
            {"node_id": "node-a", "credential_sha256": "d" * 64},
            {"node_id": "node-b", "credential_sha256": "d" * 64},
        ],
    )
    if start_destroyed:
        active_members = (
            VMHALifecycleMember(
                0,
                "gateway-0",
                "node-a",
                "active",
                "deleted-compute-0",
                "eth0",
                "203.0.113.10",
                "11",
                "deleted-disk-0",
                "subnet-a",
                "deleted-primary-0",
                "retained-public-0",
                ("deleted-shared-private",),
            ),
            VMHALifecycleMember(
                1,
                "gateway-1",
                "node-b",
                "passive",
                "deleted-compute-1",
                "eth0",
                "203.0.113.11",
                "12",
                "deleted-disk-1",
                "subnet-a",
                "deleted-primary-1",
                "retained-public-1",
            ),
        )
        active_state = VMHALifecycleState(
            status=VMHALifecycleStatus.ACTIVE,
            project_id="project-test",
            gateway_name="gateway",
            cluster_id="cluster-a",
            allocation_id="deleted-shared-private",
            allocation_name="gateway-cluster-a-shared-private-ip",
            members=active_members,
            route_runtime_id="deleted-route-runtime",
            route_targets=(
                json.dumps(
                    VMHARouteTarget(
                        project_id="project-test",
                        network_id="network-a",
                        workload_subnet_id="subnet-a",
                        route_table_id="route-table-a",
                    ).model_dump(mode="json"),
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            ),
            transaction=VMHAMigrationTransaction(
                operation_id="operation-before-destroy",
                approval_kind="migration",
                approval_digest="9" * 64,
                desired_state_digest="8" * 64,
                current_state_digest="7" * 64,
                checkpoint="active",
                pending_effect=None,
                completed_effects=(),
                resource_bindings=tuple(
                    sorted(
                        {
                            **credential_bindings,
                            "compute:gateway-0": "deleted-compute-0",
                            "compute:gateway-1": "deleted-compute-1",
                            "disk:gateway-0": "deleted-disk-0",
                            "disk:gateway-1": "deleted-disk-1",
                            "primary-allocation:gateway-0:eth0": "deleted-primary-0",
                            "primary-allocation:gateway-1:eth0": "deleted-primary-1",
                            "public-allocation:gateway-0:eth0": "retained-public-0",
                            "public-allocation:gateway-1:eth0": "retained-public-1",
                            "route-runtime-id": "deleted-route-runtime",
                            "shared-allocation-id": "deleted-shared-private",
                            "heartbeat-upgrade-artifact": "e" * 64,
                            **destroyed_runtime_bindings,
                        }.items()
                    )
                ),
                revision=1,
                predecessor_sha256=None,
            ),
        )
        destruction = VMHALifecycleState.start_destruction(
            active_state,
            operation_id="operation-destroy",
            approval_digest="6" * 64,
            desired_state_digest="5" * 64,
            current_state_digest="4" * 64,
            destroy_plan_json='{"schema":"test-destroy"}',
            current_observation={},
        )
        destroyed = destruction.with_status(
            VMHALifecycleStatus.DESTROYED,
            checkpoint="destruction-verified-absent",
        )
        store = VMHALifecycleStore(config_path)
        store.write_verified(active_state, predecessor_sha256=None)
        store.write_verified(destruction, predecessor_sha256=active_state.record_sha256)
        store.write_verified(destroyed, predecessor_sha256=destruction.record_sha256)
        destroyed_sha256 = destroyed.record_sha256

    from nebius_vpngw import cli

    prepare_stopped = cli._prepare_stopped_vm_ha_packages
    known_hosts = tmp_path / "package-test-known-hosts"
    known_hosts.write_text("# Transport is replaced by FakeSSHPush in this command test.\n")
    package_policy = cli.SSHTrustPolicy(
        known_hosts_file=known_hosts,
        known_hosts_sha256=hashlib.sha256(known_hosts.read_bytes()).hexdigest(),
    )

    def verify_package_barrier(**kwargs):
        for phase in ("lock", "quiescent", "stopped-guarded"):
            assert [role for step, role, _binding in observed if step == phase][
                -2:
            ] == deployment_roles
        # This orchestration fixture omits package envelopes. Supply the exact
        # preplanned identities required by the real parallel coordinator; real
        # key resolution and package contents have separate owner tests.
        artifact = kwargs["artifact"]
        if (final_transition_fault or "").startswith("retained-prepare"):
            return prepare_stopped(**kwargs)
        kwargs["artifact"] = SimpleNamespace(
            **{
                **vars(artifact),
                "dependency_plans": tuple(
                    (
                        instance.hostname,
                        SimpleNamespace(
                            instance=instance,
                            target=target,
                            manifest={"wheel_sha256": artifact.sha256},
                        ),
                    )
                    for instance, target, _ in kwargs["staged"]
                ),
            }
        )
        return prepare_stopped(**kwargs)

    def stopped_readback(ssh, instance, target, local, *, artifact, receipt, binding, operation_id):
        if stopped_readback_failure and invocation[0] == 3:
            from nebius_vpngw.deploy.apply_diagnostics import ObservationUnavailable

            raise ObservationUnavailable(
                "package-stopped-barrier",
                "guest-writer-unsettled",
                retryable=stopped_readback_failure.endswith("pending"),
            )
        role = instance.vm_ha_node.role.value
        assert any(phase == "stopped-guarded" and member == role for phase, member, _ in observed)
        assert receipt.node_id == instance.vm_ha_node.node_id and len(operation_id) == 64
        # These are fresh proof events. Unlike stop-dispatch, they perform no stop.
        observed.extend(
            (phase, role, binding) for phase in ("stopped-readback", "quiescent", "stopped-guarded")
        )

    monkeypatch.setattr("nebius_vpngw.deploy.stopped_upgrade.verify", stopped_readback)

    if (final_transition_fault or "").startswith("retained-prepare"):
        import datetime

        from nebius_vpngw.deploy.vm_ha_package import VMHAPackagePlan

        class ReleaseClock(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 1, 1, 0, 0, invocation[0], tzinfo=tz)

        monkeypatch.setattr(datetime, "datetime", ReleaseClock)

        def proven_package_plans(artifact, **_kwargs):
            artifact.dependency_plans = tuple(
                (
                    instance.hostname,
                    VMHAPackagePlan(
                        f"203.0.113.{10 + instance.instance_index}",
                        instance,
                        None,
                        {"wheel_sha256": artifact.sha256, "version": "0.8.1"},
                        {},
                        [],
                        ["install"],
                        f"compute-{instance.instance_index}",
                        None,
                    ),
                )
                for instance in (active, passive)
            )
            return artifact

        monkeypatch.setattr(
            "nebius_vpngw.cli._plan_vm_ha_package_dependencies", proven_package_plans
        )
        # Guest package recovery has separate owner tests; preserve this
        # fixture's package-effect seam while exercising real release receipts,
        # lifecycle completion, command handoff and activation recovery.
        monkeypatch.setattr(
            "nebius_vpngw.deploy.package_recovery.prepare", lambda _recovery, **kw: kw["effect"]()
        )

    def preview_with_prior_reservation(args, *, successor=True):
        def successor_packages(artifact, **options):
            if successor:
                assert not options["reservations"], "old artifact reservation reached successor"
                if final_transition_fault == "combined-upgrade-recovery":
                    assert options["resume_parent"] is None, "old parent reached successor"
                else:
                    assert options["resume_parent"] is not None
            else:
                assert set(options["reservations"]) == {"gateway-0", "gateway-1"}
                assert options["resume_parent"] is not None
            return artifact

        with (
            patch(
                "nebius_vpngw.deploy.package_reservation.read",
                return_value={"request": {"action": "prepare-guarded"}},
            ),
            patch(
                "nebius_vpngw.cli._plan_vm_ha_package_dependencies",
                side_effect=successor_packages,
            ),
        ):
            return CliRunner().invoke(app, [*args, "--dry-run"])

    from contextvars import ContextVar

    pair_receipts = []

    class PairPhases:
        def reached(self, phase, receipt):
            assert receipt["execution"] and receipt["artifact"] == "f" * 64
            assert receipt["evidence"] is not None
            pair_receipts.append((invocation[0], phase, receipt["execution"]))
            if invocation[0] == 1 and final_transition_fault == "pair-" + phase:
                raise KeyboardInterrupt("pair coordinator interrupted")

        def report(self, _result):
            pass

    pair_context = ContextVar("test-pair-phases", default=None)
    pair_context.set(PairPhases())
    with (
        patch(
            "nebius_vpngw.deploy.pair_phases.CURRENT",
            pair_context,
        )
        if final_transition_fault and final_transition_fault.startswith("pair-")
        else nullcontext(),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch(
            "nebius_vpngw.cli.inspect_managed_vm_ha_credentials",
            return_value=SimpleNamespace(
                action="reuse",
                command_action="reuse",
                credentials=verified_credentials,
                source_path=Path("/private/managed-vm-ha-credentials.json"),
                approval_record=lambda: {
                    "action": "reuse",
                    "runtime_credentials": verified_credentials.approval_records(),
                },
            ),
        ),
        patch(
            "nebius_vpngw.cli.require_vm_ha_ssh_policy",
            return_value=package_policy,
        ) as resolve_policy,
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", wraps=SSHPush, return_value=FakeSSHPush()),
        patch(
            "nebius_vpngw.cli._prepare_stopped_vm_ha_packages", side_effect=verify_package_barrier
        ),
        patch(
            "nebius_vpngw.cli._prepare_vm_ha_managed_mtls",
            return_value=SimpleNamespace(changed=False, operation_id=None),
        ),
        patch.multiple(
            "nebius_vpngw.cli",
            _wait_for_vm_ha_agent_status=Mock(side_effect=wait_with_controller_shaped_status),
            _fetch_vm_ha_agent_status=Mock(side_effect=fetch_controller_status),
        ),
        patch.object(
            VMHALifecycleStore,
            "write_verified",
            write_verified_with_final_fault,
        ),
    ):
        apply_args = ["apply", "--local-config-file", str(config_path)]
        if final_transition_fault == "peer-evidence-unavailable-json":
            apply_args.extend(["--output-format", "json"])
        if final_transition_fault == "prepare":
            apply_args.append("--prepare-vm-ha-peer-rotation")
        fresh_execution = None
        if final_transition_fault == "fresh-parent-before-lifecycle":
            from nebius_vpngw.deploy.apply_command import CommandJournal

            with patch(
                "nebius_vpngw.deploy.ha_command.HACommand.start_runtime",
                side_effect=TimeoutError("interrupted before first lifecycle publication"),
            ):
                interrupted = CliRunner().invoke(app, apply_args)
            assert interrupted.exit_code != 0
            assert not observed and ensure_calls == 0
            parent = CommandJournal("project-test", "gateway")
            saved = parent.snapshot()
            fresh_execution = saved["transaction"]["execution_id"]
            assert saved["bindings"]["runtime"]["packages"]["checkpoint"] is None
            assert all(
                m["kind"] == "created" for m in saved["bindings"]["runtime"]["members"].values()
            )
            final_transition_fault = None
        first_result = CliRunner().invoke(app, apply_args)
        if (final_transition_fault or "").startswith("peer-evidence-"):
            assert first_result.exit_code == 0, first_result.output
            verification = [
                (phase, budget)
                for phase, budget in zip(waited_phases, waited_budgets, strict=True)
                if str(phase).startswith(("verify-peer-channel-", "verify-fenced-"))
            ]
            assert [budget for _, budget in verification] == [30.0, 30.0, 300.0, 300.0]
            assert all(phase.startswith("verify-peer-channel-") for phase, _ in verification[:2])
            assert all(phase.startswith("verify-fenced-") for phase, _ in verification[2:])
            assert "peer check was unknown" in first_result.output
            assert "previous observation: peer-heartbeat-tls-failure" in first_result.output
            if final_transition_fault == "peer-evidence-unavailable-json":
                assert isinstance(json.loads(first_result.stdout), dict)
                assert "peer check was unknown" not in first_result.stdout
                assert "peer check was unknown" in first_result.stderr
            return
        if (final_transition_fault or "").startswith("peer-channel-"):
            assert first_result.exit_code != 0, first_result.stdout
            assert not any(str(phase).startswith("verify-fenced-") for phase in waited_phases)
            assert "peer-heartbeat-stale" in first_result.stdout
            expected = (
                "peer-heartbeat-endpoint-unreachable"
                if final_transition_fault == "peer-channel-endpoint"
                else "peer-heartbeat-tls-failure"
            )
            assert expected in first_result.stdout
            return
        if final_transition_fault == "destroyed-new-compute":
            assert first_result.exit_code != 0
            assert not observed and ensure_calls == 0
            assert discovery_reads >= 3
            return
        assert (
            any(
                call.kwargs.get("destroyed_hosts") == {"gateway-0", "gateway-1"}
                for call in resolve_policy.call_args_list
            )
            == start_destroyed
        )
        if final_transition_fault == "unchanged-plan":
            from nebius_vpngw import cli as owner
            from nebius_vpngw.deploy.apply_command import CommandJournal

            assert first_result.exit_code == 0, first_result.stdout
            parent = CommandJournal("project-test", "gateway")
            lifecycle = VMHALifecycleStore(config_path)
            before = (parent.path.read_bytes(), lifecycle.path.read_bytes(), list(observed))
            # Host/artifact/fresh-health predicate has separate coverage; exercise
            # the real engine's typed stop-before-mutation planning boundary here.
            with patch("nebius_vpngw.cli._unchanged_vm_ha_apply", return_value=True):
                report = owner._plan_vm_ha_apply_convergence(config_path)
                for flag in ("--approve-vm-ha-migration", "--recover-vm-ha-migration"):
                    stale = CliRunner().invoke(app, [*apply_args, flag, "a" * 64])
                    assert stale.exit_code != 0
                    assert "No migration or recovery approval" in stale.stdout
            assert report.kind == "unchanged"
            assert report.effects == ()
            assert not report.impact.vpn_traffic_interruption
            assert before == (parent.path.read_bytes(), lifecycle.path.read_bytes(), list(observed))
            return
        if final_transition_fault and final_transition_fault.startswith("pair-"):
            from nebius_vpngw.deploy.apply_command import CommandJournal

            assert first_result.exit_code != 0, first_result.stdout
            trace = [(phase, role) for phase, role, _ in observed]
            assert ("clear", "passive") not in trace
            if final_transition_fault == "pair-prepared":
                assert not any(phase == "clear" for phase, _ in trace)
                assert [(phase, role) for phase, role in trace if phase == "lock"] == [
                    ("lock", "passive"),
                    ("lock", "active"),
                ]
            else:
                assert trace[-1] == ("lock", "active")
            parent = CommandJournal("project-test", "gateway")
            original_execution = parent.pending()["execution_id"]
            invocation[0] = 2
            resumed = CliRunner().invoke(app, apply_args)
            if resumed.exit_code:
                errors = []
                error = resumed.exception
                while error is not None and len(errors) < 10:
                    errors.append(repr(error))
                    error = error.__cause__ or error.__context__
                pytest.fail(str(errors))

            assert parent.pending() is None
            assert parent.snapshot()["transaction"]["execution_id"] == original_execution
            assert [(phase, role) for phase, role, _ in observed][-2:] == [
                ("clear", "active"),
                ("clear", "passive"),
            ]
            assert [phase for turn, phase, _ in pair_receipts if turn == 2] == [
                "prepared",
                "originating",
            ]
            # Resume retains the prepared artifact and does not stop or reinstall
            # writers merely to reach the interrupted unlock.
            assert sum(phase == "package" for phase, _role, _ in observed) == 2

            return
        if fresh_execution is not None:
            assert first_result.exit_code == 0, (first_result.stdout, first_result.exception)
            assert parent.snapshot()["transaction"]["execution_id"] == fresh_execution
            assert parent.pending() is None
        if final_transition_fault == "parent-before-lifecycle":
            from nebius_vpngw import cli
            from nebius_vpngw.deploy.apply_command import CommandJournal

            assert first_result.exit_code == 0, first_result.stdout
            before_lifecycle = VMHALifecycleStore(config_path).read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            with patch(
                "nebius_vpngw.deploy.ha_command.HACommand.start_runtime",
                side_effect=RuntimeError("before lifecycle publication"),
            ):
                failed = CliRunner().invoke(app, apply_args)
            assert failed.exit_code != 0
            parent = CommandJournal("project-test", "gateway")
            execution = parent.pending()["execution_id"]
            packages = parent.snapshot()["bindings"]["runtime"]["packages"]
            assert packages["checkpoint"] == before_lifecycle.record_sha256
            assert packages["parent"] != before_lifecycle.transaction.operation_id
            boundary = len(observed)
            with (
                patch("nebius_vpngw.cli._unchanged_vm_ha_apply", return_value=True),
                patch(
                    "nebius_vpngw.cli._plan_vm_ha_package_dependencies",
                    wraps=cli._plan_vm_ha_package_dependencies,
                ) as prepare,
            ):
                continued = CliRunner().invoke(app, apply_args)
            assert continued.exit_code == 0, (continued.stdout, continued.exception)
            assert parent.pending() is None
            assert parent.snapshot()["transaction"]["execution_id"] == execution
            assert prepare.call_args.kwargs["resume_parent"] == packages["parent"]
            assert prepare.call_args.kwargs["resume_manifests"] == packages["manifests"]
            assert (
                VMHALifecycleStore(config_path)
                .read(expected_project_id="project-test", expected_gateway_name="gateway")
                .transaction.operation_id
                == packages["parent"]
            )
            assert any(phase == "activate" for phase, _role, _ in observed[boundary:])
            return
        if final_transition_fault == "parent-corrective":
            from test_vm_ha_corrective import record

            from nebius_vpngw.deploy.apply_command import CommandJournal

            assert first_result.exit_code == 0, first_result.stdout
            invocation[0] = 2
            failed = CliRunner().invoke(app, apply_args)
            assert failed.exit_code != 0
            store = VMHALifecycleStore(config_path)
            checkpoint = store.read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            parent = CommandJournal("project-test", "gateway")
            original = parent.path.read_bytes()
            old_execution = parent.pending()["execution_id"]
            same_artifact = preview_with_prior_reservation(apply_args, successor=False)
            assert same_artifact.exit_code == 0, (same_artifact.stdout, same_artifact.exception)
            assert parent.path.read_bytes() == original
            proposed = record(checkpoint)
            proposed["owner"] = "node-a"
            proposed.pop("approval")
            corrective = SimpleNamespace(
                resumed=False, record=proposed, instances=(active, passive)
            )
            invocation[0] = 3
            boundary = len(observed)
            with (
                patch(
                    "nebius_vpngw.cli._resolve_vm_ha_agent_artifact",
                    return_value=SimpleNamespace(
                        path=Path("fixture-release.whl"),
                        sha256=proposed["artifact"],
                        dependency_plans=(),
                        capabilities=(),
                    ),
                ),
                patch("nebius_vpngw.cli._plan_vm_ha_corrective", return_value=corrective),
            ):
                preview = preview_with_prior_reservation(apply_args)
                assert preview.exit_code == 0, (preview.stdout, preview.exception)
                assert parent.path.read_bytes() == original and observed[boundary:] == []
                with patch(
                    "nebius_vpngw.cli.ensure_managed_vm_ha_credentials",
                    side_effect=RuntimeError("after parent successor"),
                ) as checkpoint_fault:
                    interrupted = CliRunner().invoke(app, apply_args)
                assert interrupted.exit_code != 0
                assert "after parent successor" not in interrupted.stdout
                checkpoint_fault.assert_called_once()
                successor = parent.snapshot()
                assert successor["transaction"]["execution_id"] != old_execution
                predecessor = successor["bindings"]["runtime"]["successor"]["predecessor"]
                assert (parent.root / "history" / (predecessor + ".json")).read_bytes() == original
                saved = parent.path.read_bytes()
                repeated = CliRunner().invoke(app, [*apply_args, "--dry-run"])
                assert repeated.exit_code == 0, (repeated.stdout, repeated.exception)
                assert parent.path.read_bytes() == saved and observed[boundary:] == []
            return
        if (final_transition_fault or "").startswith("retained-prepare"):
            from nebius_vpngw.deploy.apply_command import CommandJournal

            assert first_result.exit_code == 0, first_result.stdout
            invocation[0] = 2
            receipt_fault = "receipt-" in final_transition_fault
            if receipt_fault:

                def interrupt_receipt(command, state):
                    if final_transition_fault.endswith("receipt-after"):
                        command.journal.verified("runtime", command.prepared_receipt(state))
                    raise TimeoutError("interrupted preparation receipt")

                with patch(
                    "nebius_vpngw.deploy.ha_command.HACommand.finish_preparation", interrupt_receipt
                ):
                    prepared = CliRunner().invoke(
                        app, [*apply_args, "--prepare-vm-ha-peer-rotation"]
                    )
                assert prepared.exit_code != 0
            else:
                prepared = CliRunner().invoke(app, [*apply_args, "--prepare-vm-ha-peer-rotation"])
                assert prepared.exit_code == 0, (prepared.stdout, prepared.exception)
            store = VMHALifecycleStore(config_path)
            checkpoint = store.read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            assert checkpoint.status is VMHALifecycleStatus.ACTIVATING
            assert "heartbeat-upgrade-artifact" in dict(checkpoint.transaction.resource_bindings)
            release_records = {
                key: value
                for key, value in checkpoint.transaction.resource_bindings
                if key.startswith("runtime-release-record:")
            }
            assert set(release_records) == {
                "runtime-release-record:node-a",
                "runtime-release-record:node-b",
            }
            assert {json.loads(raw)["verified_at"] for raw in release_records.values()} == {
                "2026-01-01T00:00:02+00:00"
            }
            parent = CommandJournal("project-test", "gateway")
            prepared_command = parent.snapshot()
            assert prepared_command is not None
            assert prepared_command["transaction"]["phase"] == (
                "pending" if receipt_fault else "complete"
            )
            assert prepared_command["bindings"]["runtime"]["preparation"] is True
            prepared_execution = prepared_command["transaction"]["execution_id"]
            command_bytes, lifecycle_bytes = parent.path.read_bytes(), store.path.read_bytes()
            boundary = len(observed)
            invocation[0] = 3
            if final_transition_fault == "retained-prepare":
                with patch("nebius_vpngw.cli._unchanged_vm_ha_apply", return_value=False):
                    drifted = CliRunner().invoke(
                        app, [*apply_args, "--prepare-vm-ha-peer-rotation"]
                    )
                assert drifted.exit_code != 0

                def stale_status(**kwargs):
                    status = wait_with_controller_shaped_status(**kwargs)
                    status["apply_convergence"]["fresh"] = False
                    return status

                with (
                    patch("nebius_vpngw.cli._unchanged_vm_ha_apply", return_value=True),
                    patch(
                        "nebius_vpngw.cli._wait_for_vm_ha_agent_status", side_effect=stale_status
                    ),
                ):
                    unknown = CliRunner().invoke(
                        app, [*apply_args, "--prepare-vm-ha-peer-rotation"]
                    )
                assert unknown.exit_code != 0
                assert parent.path.read_bytes() == command_bytes
                assert store.path.read_bytes() == lifecycle_bytes
                assert observed[boundary:] == []
            with patch("nebius_vpngw.cli._unchanged_vm_ha_apply", return_value=True):
                repeated = CliRunner().invoke(app, [*apply_args, "--prepare-vm-ha-peer-rotation"])
            assert repeated.exit_code == 0, (repeated.stdout, repeated.exception)
            assert parent.snapshot()["transaction"]["phase"] == "complete"
            assert parent.snapshot()["transaction"]["execution_id"] == prepared_execution
            if not receipt_fault:
                assert parent.path.read_bytes() == command_bytes
            assert store.path.read_bytes() == lifecycle_bytes
            assert observed[boundary:] == []
            activation_fault = final_transition_fault == "retained-prepare-activation-failure"
            continuation_fault = (
                final_transition_fault != "retained-prepare"
                and not receipt_fault
                and not activation_fault
            )
            if continuation_fault:
                if final_transition_fault.endswith("-standby-restart"):
                    from nebius_vpngw.deploy import activation_driver

                    original_activate = activation_driver.activate

                    def interrupt_restart(*args, **kwargs):
                        original_activate(*args, **kwargs)
                        raise TimeoutError("interrupted after verified standby restart")

                    with patch.object(activation_driver, "activate", interrupt_restart):
                        interrupted = CliRunner().invoke(app, apply_args)
                elif final_transition_fault.endswith("-parent"):
                    with patch(
                        "nebius_vpngw.deploy.ha_command.HACommand.start_runtime",
                        side_effect=TimeoutError("interrupted after continuation parent"),
                    ):
                        interrupted = CliRunner().invoke(app, apply_args)
                else:
                    checkpoint = (
                        "before-"
                        if final_transition_fault.endswith("before-authorization")
                        else "after-"
                    ) + "authorize-peer-rotation-continuation"

                    def interrupt_authorization(store, state, **kwargs):
                        assert parent.pending() is not None
                        assert parent.pending()["execution_id"] != prepared_execution
                        original_write_verified(store, state, **kwargs)
                        if state.transaction.checkpoint == checkpoint:
                            raise TimeoutError("interrupted continuation authorization")

                    with patch.object(
                        VMHALifecycleStore, "write_verified", interrupt_authorization
                    ):
                        interrupted = CliRunner().invoke(app, apply_args)
                assert interrupted.exit_code != 0, interrupted.stdout
                if not final_transition_fault.endswith("-standby-restart"):
                    assert observed[boundary:] == []
                execution = parent.pending()["execution_id"]
            continued = CliRunner().invoke(app, apply_args)
            if activation_fault:
                assert continued.exit_code != 0
                failed_state = store.read(
                    expected_project_id="project-test", expected_gateway_name="gateway"
                )
                assert failed_state.status is VMHALifecycleStatus.ACTIVATING
                assert {
                    key: value
                    for key, value in failed_state.transaction.resource_bindings
                    if key.startswith("runtime-release-record:")
                } == release_records
                assert [role for phase, role, _ in observed[boundary:] if phase == "activate"] == [
                    "passive"
                ]
                assert not any(phase == "clear" for phase, _, _ in observed[boundary:])
                assert parent.snapshot()["transaction"]["phase"] != "complete"
                invocation[0] = 4
                boundary = len(observed)
                continued = CliRunner().invoke(app, apply_args)
            assert continued.exit_code == 0, (continued.stdout, continued.exception)
            expected_activations = ["active"] if activation_fault else ["passive", "active"]
            assert [
                role for phase, role, _ in observed[boundary:] if phase == "activate"
            ] == expected_activations
            continued_state = store.read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            assert {
                key: value
                for key, value in continued_state.transaction.resource_bindings
                if key.startswith("runtime-release-record:")
            } == release_records
            assert parent.snapshot()["transaction"]["phase"] == "complete"
            assert parent.snapshot()["transaction"]["execution_id"] != prepared_execution
            if continuation_fault:
                assert parent.snapshot()["transaction"]["execution_id"] == execution
            assert (
                store.read(
                    expected_project_id="project-test", expected_gateway_name="gateway"
                ).status
                is VMHALifecycleStatus.ACTIVE
            )
            return
        if final_transition_fault in {"combined-attachments", "combined-upgrade-recovery"}:
            from copy import deepcopy

            from nebius_vpngw.deploy import security_group_apply as attachments
            from nebius_vpngw.deploy.apply_command import CommandJournal

            assert first_result.exit_code == 0, first_result.stdout
            before = [
                {
                    "name": "eth0",
                    "subnet_id": "subnet-a",
                    "network_id": "network-a",
                    "explicit_ids": [],
                    "effective_ids": ["sg-default"],
                }
            ]
            desired = [{**before[0], "explicit_ids": ["sg-b"], "effective_ids": ["sg-b"]}]
            attachment_plan = {
                "desired_ids": ["sg-b"],
                "members": {
                    f"gateway-{index}": {
                        "compute_id": f"compute-{index}",
                        "before": before,
                        "desired": desired,
                    }
                    for index in range(2)
                },
            }
            fresh = deepcopy(attachment_plan)
            child = attachments.AttachmentJournal("project-test", "gateway", root=tmp_path / "sg")
            calls = []

            def execute(_manager, _ssh, selected, _local, _instances, journal, **kwargs):
                calls.append(kwargs)
                assert selected == attachment_plan
                if len(calls) == 1:
                    raise TimeoutError("injected after HA runtime completion")
                with journal:
                    journal.begin(
                        selected,
                        scope=kwargs["scope"],
                        approval=kwargs["approval"],
                        operation_id=kwargs["operation_id"],
                    )
                    journal.state["transaction"].update(
                        phase="complete", verified=list(selected["members"])
                    )
                    journal.save()
                for member in fresh["members"].values():
                    member["before"] = member["desired"]

            with (
                patch(
                    "nebius_vpngw.deploy.security_group_apply.AttachmentJournal", return_value=child
                ),
                patch.object(
                    child,
                    "pending",
                    side_effect=lambda: (
                        record
                        if (record := child.read_transaction()) and record["phase"] == "pending"
                        else None
                    ),
                ),
                patch(
                    "nebius_vpngw.deploy.security_group_apply.inspect_plan",
                    side_effect=lambda *_args, **_kwargs: deepcopy(fresh),
                ),
                patch("nebius_vpngw.deploy.security_group_apply.execute", side_effect=execute),
            ):
                invocation[0] = 2
                failed = CliRunner().invoke(app, apply_args)
                assert failed.exit_code != 0, failed.stdout
                if final_transition_fault == "combined-upgrade-recovery":
                    parent = CommandJournal("project-test", "gateway")
                    old_parent, old_child = parent.path.read_bytes(), child.path.read_bytes()
                    assert child.read_transaction()["operations"] == {}
                    assert parent.pending()["progress"]["runtime"] == "started"
                    checkpoint = VMHALifecycleStore(config_path).read(
                        expected_project_id="project-test", expected_gateway_name="gateway"
                    )
                    recovery = SimpleNamespace(
                        approval_state={
                            "lifecycle": checkpoint.record_sha256,
                            "artifact": "c" * 64,
                        },
                        authorization_persisted=False,
                    )
                    invocation[0] = 3
                    with patch.multiple(
                        "nebius_vpngw.cli",
                        _resolve_vm_ha_agent_artifact=Mock(
                            return_value=SimpleNamespace(
                                path=Path("fixture-release.whl"),
                                sha256="c" * 64,
                                dependency_plans=(),
                                capabilities=(),
                            ),
                        ),
                        _plan_vm_ha_corrective=Mock(return_value=None),
                        _plan_vm_ha_upgrade_recovery=Mock(return_value=recovery),
                    ):
                        preview = preview_with_prior_reservation(apply_args)
                        assert preview.exit_code == 0, (preview.stdout, preview.exception)
                        assert (parent.path.read_bytes(), child.path.read_bytes()) == (
                            old_parent,
                            old_child,
                        )
                        with patch.object(
                            child,
                            "replace_unstarted",
                            side_effect=RuntimeError("before SG successor"),
                        ) as checkpoint_fault:
                            interrupted = CliRunner().invoke(app, apply_args)
                        assert interrupted.exit_code != 0
                        checkpoint_fault.assert_called_once()
                        assert "before SG successor" not in interrupted.output
                        assert child.path.read_bytes() == old_child
                        pending = parent.pending()
                        assert pending["execution_id"] != child.read_transaction()["operation_id"]
                        replay = CliRunner().invoke(app, [*apply_args, "--dry-run"])
                        assert replay.exit_code == 0, (replay.stdout, replay.exception)
                        with patch(
                            "nebius_vpngw.cli.ensure_managed_vm_ha_credentials",
                            side_effect=RuntimeError("after SG successor"),
                        ) as checkpoint_fault:
                            interrupted = CliRunner().invoke(app, apply_args)
                        assert interrupted.exit_code != 0
                        checkpoint_fault.assert_called_once()
                        assert "after SG successor" not in interrupted.output
                        assert child.read_transaction()["operation_id"] == pending["execution_id"]
                        replay = CliRunner().invoke(app, [*apply_args, "--dry-run"])
                        assert replay.exit_code == 0, (replay.stdout, replay.exception)
                        assert child.read_transaction()["operations"] == {}
                    return
                assert "operation-timeout" in failed.stdout
                assert "injected after HA runtime completion" not in failed.stdout
                parent = CommandJournal("project-test", "gateway")
                assert parent.pending()["progress"]["runtime"] == "verified"
                original_approval = child.read_transaction()["approval"]
                assert original_approval != _canonical_digest(
                    {"scope": child.read_transaction()["scope"], "attachments": attachment_plan}
                )
                boundary = len(observed)
                saved = parent.path.read_bytes(), child.path.read_bytes()
                with patch("nebius_vpngw.cli._unchanged_vm_ha_apply", return_value=True):
                    preview = CliRunner().invoke(app, [*apply_args, "--dry-run"])
                    assert preview.exit_code == 0, (preview.stdout, preview.exception)
                    assert (parent.path.read_bytes(), child.path.read_bytes()) == saved
                    resumed = CliRunner().invoke(app, apply_args)
                    assert resumed.exit_code == 0, (resumed.stdout, resumed.exception)
                    assert parent.pending() is None
                    saved = parent.path.read_bytes(), child.path.read_bytes()
                    repeated = CliRunner().invoke(app, apply_args)
                    assert repeated.exit_code == 0, (repeated.stdout, repeated.exception)
                    assert (parent.path.read_bytes(), child.path.read_bytes()) == saved
                assert observed[boundary:] == []
                assert (
                    len(calls) == 2
                    and calls[0]["approval"] == calls[1]["approval"] == original_approval
                )
                assert calls[0]["operation_id"] == calls[1]["operation_id"]
            return
        if final_transition_fault == "attachment-corrective":
            from nebius_vpngw.deploy import security_group_apply as attachments

            assert first_result.exit_code == 0, first_result.stdout
            attachment_plan = {"desired_ids": [], "members": {}}
            attachment_journal = attachments.AttachmentJournal(
                "project-test", "gateway", root=tmp_path / "attachments"
            )
            with attachment_journal:
                attachment_journal.begin(
                    attachment_plan,
                    scope=_canonical_digest(
                        {"desired": local_cfg, "artifact": "e" * 64, "project": "project-test"}
                    ),
                    approval="d" * 64,
                )
            original = attachment_journal.path.read_bytes()
            corrective = SimpleNamespace(
                resumed=False,
                instances=(active, passive),
                record={
                    "prior_artifact": "e" * 64,
                    "artifact": "f" * 64,
                    "prior_record": "c" * 64,
                    "operation": "b" * 64,
                    "children": {"node-a": {}, "node-b": {}},
                },
            )
            invocation[0] = 2
            boundary = len(observed)
            with (
                patch(
                    "nebius_vpngw.deploy.security_group_apply.AttachmentJournal",
                    return_value=attachment_journal,
                ),
                patch.object(
                    attachment_journal,
                    "pending",
                    side_effect=attachment_journal.read_transaction,
                ),
                patch("nebius_vpngw.cli._plan_vm_ha_corrective", return_value=corrective),
            ):
                preview = CliRunner().invoke(app, [*apply_args, "--dry-run"])
                assert preview.exit_code == 0, (preview.stdout, preview.exception)
                assert attachment_journal.path.read_bytes() == original
                assert observed[boundary:] == []
                # Stop after the command has published its new attachment scope,
                # before runtime or credential effects. A replay must retain the
                # reviewed successor, not borrow the failed release's approval.
                with patch(
                    "nebius_vpngw.cli.ensure_managed_vm_ha_credentials",
                    side_effect=RuntimeError("injected after attachment prelude"),
                ) as checkpoint_fault:
                    interrupted = CliRunner().invoke(app, apply_args)
                    assert interrupted.exit_code != 0
                    assert "injected after attachment prelude" not in interrupted.stdout
                    checkpoint_fault.assert_called_once()
                pending = attachment_journal.read_transaction()
                assert pending["approval"] != "d" * 64
                assert pending["corrective_successor"]["prior_approval"] == "d" * 64
                assert (
                    attachment_journal.root / "history" / (pending["history"] + ".json")
                ).read_bytes() == original
                saved = attachment_journal.path.read_bytes()
                resumed_preview = CliRunner().invoke(app, [*apply_args, "--dry-run"])
                assert resumed_preview.exit_code == 0, (
                    resumed_preview.stdout,
                    resumed_preview.exception,
                )
                assert attachment_journal.path.read_bytes() == saved
                assert observed[boundary:] == []
            return
        if final_transition_fault == "owner-failover-before-lock":
            assert first_result.exit_code == 0, first_result.stdout
            store = VMHALifecycleStore(config_path)
            invocation[0] = 2
            boundary = len(observed)
            refused = CliRunner().invoke(app, apply_args)
            assert refused.exit_code != 0, refused.stdout
            assert "apply-owner-changed" in refused.stdout
            # The refusal precedes every lock, stop and owner-adoption marker.
            trace = [(phase, role) for phase, role, _ in observed[boundary:]]
            assert [phase for phase, _ in trace] == ["stage", "stage"]
            persisted = store.read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            assert persisted.status is VMHALifecycleStatus.ACTIVATING
            assert persisted.transaction.pending_effect is None
            assert not any(
                effect.startswith(("install-", "stop-", "prepare-heartbeat-", "activate-"))
                for effect in persisted.transaction.completed_effects
            )
            from nebius_vpngw.deploy.vm_ha_apply_owner import REFRESHED_PREFIX

            bindings = dict(persisted.transaction.resource_bindings)
            assert bindings["shared-allocation-owner-compute"] == "compute-1"
            leaves = dict(persisted.transaction.observation)
            assert json.loads(leaves["/members/0/state"]) == "stopped"
            assert json.loads(leaves["/members/1/state"]) == "running"
            audit = json.loads(bindings[REFRESHED_PREFIX + "1"])
            assert audit["displaced_owner"] == {
                "compute_id": "compute-0",
                "network_interface_name": "eth0",
            }
            # Model independent controller rearm between CLI invocations. This
            # changes only fake cloud state and does not qualify rearm itself.
            assert compute_states["compute-0"] == "stopped"
            compute_states["compute-0"] = "running"
            # A plain rerun re-plans against the current owner instead of
            # refusing with checkpoint-binding-changed.
            invocation[0] = 3
            resume_boundary = len(observed)
            resumed = CliRunner().invoke(app, apply_args)
            assert resumed.exit_code == 0, resumed.stdout
            replay = [(phase, role) for phase, role, _ in observed[resume_boundary:]]
            assert [(phase, role) for phase, role in replay if phase == "lock"] == [
                ("lock", "active"),
                ("lock", "passive"),
            ]
            assert [(phase, role) for phase, role in replay if phase == "adopt"] == [
                ("adopt", "passive")
            ]
            restored = store.read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            assert restored.status is VMHALifecycleStatus.ACTIVE
            return
        if reversed_owner_case:
            assert first_result.exit_code == 0, first_result.stdout
            reversed_owner = True
            owner_node_id = "node-b"
            owner_compute_id = "compute-1"
            deployment_roles = ["active", "passive"]
            invocation[0] = 2
            observed.clear()
            source_bundles.clear()
            first_result = CliRunner().invoke(app, apply_args)
        if final_transition_fault and final_transition_fault.startswith("recovery-package-"):
            assert first_result.exit_code == 0, first_result.stdout
            _, _, failed_role, failure_kind = final_transition_fault.split("-")
            packages = tuple(
                (
                    instance.hostname,
                    SimpleNamespace(
                        instance=instance,
                        digest="e" * 64,
                        manifest={},
                        target_identity=instance.hostname,
                        target=instance.hostname,
                    ),
                )
                for instance in (passive, active)
            )
            artifact = SimpleNamespace(
                path=Path("fixture-release.whl"),
                sha256="f" * 64,
                dependency_plans=packages,
                capabilities=(),
            )
            checked_roles = []

            def verify_prepared(_ssh, package, _local, **kwargs):
                role = package.instance.vm_ha_node.role.value
                checked_roles.append(role)
                if role == failed_role:
                    if failure_kind == "verification":
                        raise VMHAAgentPackageError("VM-HA prepared package verification failed")
                    raise OSError("TOP_SECRET_ARTIFACT_PATH")

            # Recovery admission and durable host effects have separate real-store
            # coverage. Exercise their public apply continuation here, including
            # its actual lock/stop barrier and later package-verification failure.
            with (
                patch("nebius_vpngw.cli._resolve_vm_ha_agent_artifact", return_value=artifact),
                patch(
                    "nebius_vpngw.cli._plan_vm_ha_upgrade_recovery",
                    return_value=SimpleNamespace(approval_state={}, authorization_persisted=False),
                ),
                patch(
                    "nebius_vpngw.cli._execute_vm_ha_upgrade_recovery",
                    side_effect=lambda _context, **kwargs: kwargs["journal"].state,
                ),
                patch(
                    "nebius_vpngw.deploy.vm_ha_package.verify_prepared",
                    side_effect=verify_prepared,
                ),
            ):
                invocation[0] = 2
                boundary = len(observed)
                failed = CliRunner().invoke(app, apply_args)

            assert checked_roles == (
                ["passive"] if failed_role == "passive" else ["passive", "active"]
            )
            assert isinstance(failed.exception, SystemExit), failed.exception
            assert failed.exit_code == 1
            member = 1 if failed_role == "passive" else 0
            assert "Package preparation failed on member " in failed.stdout
            assert f"(index {member})." in failed.stdout
            reason = (
                "VM-HA prepared package verification failed"
                if failure_kind == "verification"
                else "SSH or local artifact I/O failed during package preparation"
            )
            assert reason in failed.stdout
            assert failed.stdout.count("Reason:") == 1
            assert "Automatic package recovery stopped" in failed.stdout
            assert "TOP_SECRET" not in failed.stdout
            trace = [(phase, role) for phase, role, _ in observed[boundary:]]
            for phase in ("lock", "quiescent", "stopped-guarded"):
                assert (phase, "passive") in trace and (phase, "active") in trace
            assert not any(phase in {"package", "adopt", "activate", "clear"} for phase, _ in trace)
            retained = VMHALifecycleStore(config_path).read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            assert retained.status is VMHALifecycleStatus.ACTIVATING
            assert [(m.compute_id, m.disk_id) for m in retained.members] == [
                ("compute-0", "disk-0"),
                ("compute-1", "disk-1"),
            ]
            return
        if final_transition_fault == "completed-replacement":
            from nebius_vpngw.agent.vm_ha.auto_healing import AutoHealingPolicyStore

            assert first_result.exit_code == 0, first_result.stdout
            store = VMHALifecycleStore(config_path)
            before = store.read(expected_project_id="project-test", expected_gateway_name="gateway")
            assert before is not None
            completed = before.with_status(
                VMHALifecycleStatus.ACTIVE,
                checkpoint="missing-standby-replacement-complete",
            )
            store.write_verified(completed, predecessor_sha256=before.record_sha256)
            owner = AutoHealingPolicyStore(tmp_path / "owner-policy").initialize(
                cluster_id="cluster-a",
                node_id="node-a",
                peer_node_id="node-b",
                generation_id="a" * 64,
                updated_at=1.0,
            )
            # A retained-pair upgrade must not adopt/re-prove a fresh replacement.
            # Leave the real policy request and journal persistence in the path:
            # before the fix they attempt to persist without a replacement cycle.
            with patch(
                "nebius_vpngw.cli._run_vm_ha_auto_healing_action",
                return_value=[
                    {
                        "node_id": owner.node_id,
                        "record": owner.to_dict(),
                        "accepted_start": False,
                        "recovery": None,
                        "recovery_phase": None,
                    }
                ],
            ) as policy_action:
                invocation[0] = 2
                boundary = len(observed)
                upgraded = CliRunner().invoke(app, apply_args)
                assert upgraded.exit_code == 0, (upgraded.stdout, upgraded.exception)
                policy_action.assert_not_called()
            after = store.read(expected_project_id="project-test", expected_gateway_name="gateway")
            assert after.status is VMHALifecycleStatus.ACTIVE
            assert after.transaction.checkpoint == "activation-complete"
            assert after.members == completed.members
            assert not any(
                key.startswith("standby-replacement-")
                for key, _ in after.transaction.resource_bindings
            )
            assert [role for phase, role, _ in observed[boundary:] if phase == "activate"] == [
                "passive",
                "active",
            ]
            return
        if final_transition_fault == "initial-bootstrap":
            assert first_result.exit_code != 0
            store = VMHALifecycleStore(config_path)
            persisted = store.read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            assert (
                dict(persisted.transaction.resource_bindings)["heartbeat-initial-artifact"]
                == "f" * 64
            )
            assert not any(phase == "package" for phase, _, _ in observed)
            invocation[0] = 3
            resumed = CliRunner().invoke(app, apply_args)
            assert resumed.exit_code == 0, resumed.stdout
            assert (
                store.read(
                    expected_project_id="project-test", expected_gateway_name="gateway"
                ).status
                is VMHALifecycleStatus.ACTIVE
            )
            assert not any(phase == "quiescent" for phase, _, _ in observed)
            return
        if final_transition_fault and final_transition_fault.startswith("upgrade-"):
            assert first_result.exit_code == 0, first_result.stdout
            invocation[0] = 2
            boundary = len(observed)
            interrupted = CliRunner().invoke(app, apply_args)
            assert interrupted.exit_code != 0
            trace = [(phase, role) for phase, role, _ in observed[boundary:]]
            assert not any(phase in {"clear", "activate"} for phase, _ in trace)
            for i, (phase, _) in enumerate(trace):
                if phase == "package":
                    assert all(
                        (barrier, member) in trace[:i]
                        for barrier in ("lock", "quiescent", "stopped-guarded")
                        for member in ("passive", "active")
                    )
            persisted = VMHALifecycleStore(config_path).read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            assert persisted.status in {
                VMHALifecycleStatus.PROVISIONING,
                VMHALifecycleStatus.ACTIVATING,
            }
            assert "heartbeat-upgrade-artifact" in dict(persisted.transaction.resource_bindings)
            if "unmarked-bootstrap" in final_transition_fault:
                unmarked = replace(
                    persisted,
                    transaction=replace(
                        persisted.transaction,
                        resource_bindings=tuple(
                            (k, v)
                            for k, v in persisted.transaction.resource_bindings
                            if not k.startswith("heartbeat-")
                        ),
                    ),
                )
                # Seed the historical interruption before artifact intent existed.
                VMHALifecycleStore(config_path).path.write_text(
                    json.dumps(unmarked.to_dict()) + "\n", encoding="utf-8"
                )
            invocation[0] = 3
            resume_boundary = len(observed)
            if "mismatch-bootstrap" in final_transition_fault:
                with patch(
                    "nebius_vpngw.cli._resolve_vm_ha_agent_artifact",
                    return_value=SimpleNamespace(
                        path=Path("fixture-release.whl"),
                        sha256="0" * 64,
                        dependency_plans=(),
                        capabilities=(),
                    ),
                ):
                    rejected = CliRunner().invoke(app, apply_args)
                assert rejected.exit_code != 0
                assert "artifact-changed" in rejected.output
                assert not any(phase == "package" for phase, _, _ in observed[resume_boundary:])
                return
            if stopped_readback_failure:
                blocked = CliRunner().invoke(app, apply_args)
                assert blocked.exit_code != 0
                assert not any(
                    phase in {"package", "clear", "activate"}
                    for phase, _, _ in observed[resume_boundary:]
                )
                assert not any(number == 3 for number, _ in stop_dispatches)
                after = VMHALifecycleStore(config_path).read(
                    expected_project_id="project-test", expected_gateway_name="gateway"
                )
                assert after.transaction.operation_id == persisted.transaction.operation_id
                invocation[0] = 4
                resume_boundary = len(observed)
            resumed = CliRunner().invoke(app, apply_args)
            assert resumed.exit_code == 0, resumed.stdout
            replay_trace = [(phase, role) for phase, role, _ in observed[resume_boundary:]]
            if final_transition_fault == "upgrade-stopped-guarded-active":
                assert ("stopped-readback", "passive") in replay_trace
                assert ("stopped-readback", "active") not in replay_trace
                assert (invocation[0], "active") in stop_dispatches
            for phase, role in replay_trace:
                if phase == "stopped-readback":
                    assert (invocation[0], role) not in stop_dispatches
            for index, (phase, _) in enumerate(replay_trace):
                if phase == "package":
                    assert all(
                        (barrier, role) in replay_trace[:index]
                        for barrier in ("lock", "quiescent", "stopped-guarded")
                        for role in ("passive", "active")
                    )
            restored = VMHALifecycleStore(config_path).read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            assert restored.status is VMHALifecycleStatus.ACTIVE
            assert [m.compute_id for m in restored.members] == ["compute-0", "compute-1"]
            assert [(p, r) for p, r, _ in observed][-2:] == [
                ("clear", "active"),
                ("clear", "passive"),
            ]
            return
        if final_transition_fault == "before-write-once-v3":
            interrupted = VMHALifecycleStore(config_path).read(
                expected_project_id="project-test", expected_gateway_name="gateway"
            )
            assert interrupted is not None
            assert interrupted.status is VMHALifecycleStatus.ACTIVATING
            legacy = replace(interrupted, record_version=3)
            VMHALifecycleStore(config_path).path.write_text(
                json.dumps(legacy.to_dict(), indent=2) + "\n",
                encoding="utf-8",
            )
        result = (
            CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])
            if final_transition_fault in {"before-write-once", "before-write-once-v3"}
            else first_result
        )
        if (
            failing_stage_role is None
            and final_transition_fault in {None, "prepare"}
            and first_result.exit_code == 0
        ):
            with patch(
                "nebius_vpngw.cli._unchanged_vm_ha_apply",
                return_value=final_transition_fault == "prepare",
            ):
                idempotent_result = CliRunner().invoke(app, apply_args)
            if final_transition_fault == "prepare":
                prepared_state = VMHALifecycleStore(config_path).read(
                    expected_project_id="project-test", expected_gateway_name="gateway"
                )
                continuation_result = CliRunner().invoke(
                    app, ["apply", "--local-config-file", str(config_path)]
                )

    if final_transition_fault in {"before-write-once", "before-write-once-v3"}:
        assert first_result.exit_code == 1
        assert "cause-activation-safely-blocked" in first_result.stdout
        assert result.exit_code == 0, result.stdout
        assert ensure_calls == 1
        assert resume_calls == 1
        state = VMHALifecycleStore(config_path).read(
            expected_project_id="project-test", expected_gateway_name="gateway"
        )
        assert state is not None and state.status is VMHALifecycleStatus.ACTIVE
        assert state.record_version == 4
    elif final_transition_fault == "prepare":
        assert result.exit_code == 0, result.stdout
        assert idempotent_result is not None
        assert idempotent_result.exit_code == 0, idempotent_result.stdout
        assert prepared_state is not None
        assert prepared_state.status is VMHALifecycleStatus.ACTIVATING
        assert continuation_result is not None
        assert continuation_result.exit_code == 0, continuation_result.stdout
        assert "peer-rotation preparation completed successfully" in result.stdout
        assert "Releasing the current-owner lock" not in result.stdout
        preparation_trace = [
            ("stage", "passive"),
            ("stage", "active"),
            ("package", "passive"),
            ("package", "active"),
            ("lock", "passive"),
            ("lock", "active"),
            ("adopt", "active"),
            ("activate", "passive"),
            ("activate", "active"),
        ]
        ordinary_trace = preparation_trace + [("clear", "active"), ("clear", "passive")]
        assert [(phase, role) for phase, role, _ in observed] == (
            preparation_trace + ordinary_trace
        )
        state = VMHALifecycleStore(config_path).read(
            expected_project_id="project-test", expected_gateway_name="gateway"
        )
        assert state is not None and state.status is VMHALifecycleStatus.ACTIVE
        assert ensure_calls == 1
        assert resume_calls == 1
    elif failing_stage_role is None and final_transition_fault in {None, "after-write"}:
        assert result.exit_code == 0, result.stdout
        expected_trace = [
            ("stage", "passive"),
            ("stage", "active"),
            ("package", "passive"),
            ("package", "active"),
            ("lock", "passive"),
            ("lock", "active"),
            ("adopt", "active"),
            ("activate", "passive"),
            ("activate", "active"),
            ("clear", "active"),
            ("clear", "passive"),
        ]
        if final_transition_fault is None:
            assert idempotent_result is not None
            assert idempotent_result.exit_code == 0, idempotent_result.stdout
            expected_trace += [
                ("stage", "passive"),
                ("stage", "active"),
                ("lock", "passive"),
                ("lock", "active"),
                ("quiescent", "passive"),
                ("quiescent", "active"),
                ("stopped-guarded", "passive"),
                ("stopped-guarded", "active"),
                ("package", "passive"),
                ("package", "active"),
                ("adopt", "active"),
                ("activate", "passive"),
                ("activate", "active"),
                ("clear", "active"),
                ("clear", "passive"),
            ]
        assert [(phase, role) for phase, role, _ in observed] == expected_trace
        state = VMHALifecycleStore(config_path).read(
            expected_project_id="project-test", expected_gateway_name="gateway"
        )
        assert state is not None
        assert state.status is VMHALifecycleStatus.ACTIVE
        assert [member.compute_id for member in state.members] == ["compute-0", "compute-1"]
        if start_destroyed:
            clean_successors = [
                item
                for item in written_states
                if item.status is VMHALifecycleStatus.PROVISIONING
                and item.transaction is not None
                and item.transaction.revision == 1
                and item.transaction.predecessor_sha256 == destroyed_sha256
            ]
            assert len(clean_successors) == 1
            bindings = dict(clean_successors[0].transaction.resource_bindings)  # type: ignore[union-attr]
            assert set(bindings) == {
                *credential_bindings,
                "public-allocation:gateway-0:eth0",
                "public-allocation:gateway-1:eth0",
                "route-targets-digest",
                "heartbeat-initial-artifact",
                "runtime-command-approval",
                "runtime-command-execution",
                "runtime-package-manifests",
            }
            assert bindings["heartbeat-initial-artifact"] == "f" * 64
            assert bindings["public-allocation:gateway-0:eth0"] == "retained-public-0"
            assert bindings["public-allocation:gateway-1:eth0"] == "retained-public-1"
            assert config_path.read_bytes() == original_config
    else:
        assert result.exit_code == 1
        state = VMHALifecycleStore(config_path).read(
            expected_project_id="project-test", expected_gateway_name="gateway"
        )
        assert state is not None and state.status is VMHALifecycleStatus.ACTIVATING
        if final_transition_fault == "before-write":
            assert [(phase, role) for phase, role, _ in observed[-2:]] == [
                ("lock", deployment_roles[0]),
                ("lock", deployment_roles[1]),
            ]
            assert [role for phase, role, _ in observed if phase == "lock"] == deployment_roles * 2
            assert "cause-activation-safety-unverified" not in result.stdout
            assert "cause-activation-safely-blocked" in result.stdout
            assert "Apply completed successfully" not in result.stdout
        elif final_transition_fault == "relock-failure":
            assert "activation recovery is unsafe" in result.stdout
            assert "cause-activation-safety-unverified" in result.stdout
            assert "passive relock failure" not in result.stdout
            assert "TOP_SECRET" not in result.stdout
            assert [role for phase, role, _ in observed if phase == "lock"] == [
                "passive",
                "active",
                "passive",
            ]
            assert "Apply completed successfully" not in result.stdout
        elif final_transition_fault and final_transition_fault.startswith("package-"):
            assert isinstance(result.exception, SystemExit)
            assert "Existing inhibition and guards remain in place" in " ".join(
                result.stdout.split()
            )
            assert "Automatic package recovery stopped" in result.stdout
            member = 1 if final_transition_fault == "package-first-failure" else 0
            assert "Package preparation failed on member " in result.stdout
            assert f"(index {member})" in result.stdout
            reason = {
                "package-failure": "unexpected package-preparation error",
                "package-known-failure": "VM-HA exact agent package installation failed",
                "package-first-failure": "VM-HA package predecessor changed after approval",
                "package-artifact": "approved agent artifact rejected (changed)",
                "package-permission": "package preparation permission denied",
                "package-timeout": "SSH package preparation timed out",
                "package-authentication": "SSH package preparation authentication failed",
                "package-ssh": "SSH package preparation transport failed",
                "package-channel": "SSH package preparation transport failed",
                "package-eof": "SSH package preparation connection closed unexpectedly",
            }[final_transition_fault]
            assert reason in result.stdout
            assert result.stdout.count("Reason:") == 1
            assert "injected active package failure" not in result.stdout
            assert "TOP_SECRET" not in result.stdout
            assert [role for phase, role, _ in observed if phase == "package"] == (
                ["passive"]
                if final_transition_fault == "package-first-failure"
                else ["passive", "active"]
            )
            assert all(
                phase not in {"lock", "adopt", "activate", "clear"} for phase, _, _ in observed
            )
        else:
            assert all(phase != "activate" for phase, _, _ in observed)
    managed_source = Path("/private/managed-vm-ha-credentials.json")
    expected_sources = [managed_source]
    if failing_stage_role != "passive":
        expected_sources.append(managed_source)
    if final_transition_fault in {"prepare", "before-write-once", "before-write-once-v3"} or (
        failing_stage_role is None and final_transition_fault is None
    ):
        expected_sources *= 2
    assert source_bundles == expected_sources
    assert all(item is binding for _, _, item in observed)


@pytest.mark.parametrize("replacement_cycle", (1, 10, 11))
@pytest.mark.parametrize(
    ("remote_already_released", "before_first_write"),
    ((False, False), (True, False), (False, True)),
    ids=("before-remote-release", "after-remote-release-before-local-complete", "first-intent"),
)
@pytest.mark.parametrize(
    "prior_artifact_key", ("heartbeat-initial-artifact", "heartbeat-upgrade-artifact")
)
@pytest.mark.parametrize("artifact_changed_on_resume", (False, True))
def test_missing_standby_apply_resumes_pending_inhibition_release_crash_window(
    tmp_path: Path,
    replacement_cycle: int,
    remote_already_released: bool,
    before_first_write: bool,
    prior_artifact_key: str,
    artifact_changed_on_resume: bool,
) -> None:
    prior_artifact_sha256 = "e" * 64 if artifact_changed_on_resume else "f" * 64
    config_path = tmp_path / "vm-ha.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    generation = SimpleNamespace(
        generation_id="a" * 64,
        digests=SimpleNamespace(
            configuration="a" * 64,
            static_routes="b" * 64,
            bgp_policy="c" * 64,
        ),
    )
    active = SimpleNamespace(
        instance_index=0,
        hostname="gateway-0",
        external_ip="",
        vm_ha_node=SimpleNamespace(
            instance_index=0,
            node_id="node-a",
            role=SimpleNamespace(value="active"),
        ),
        vm_ha_generation=generation,
    )
    passive = SimpleNamespace(
        instance_index=1,
        hostname="gateway-1",
        external_ip="",
        vm_ha_node=SimpleNamespace(
            instance_index=1,
            node_id="node-b",
            role=SimpleNamespace(value="passive"),
        ),
        vm_ha_generation=generation,
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(
            cluster_id="cluster-a",
            generation=generation,
            members=(active.vm_ha_node, passive.vm_ha_node),
        ),
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-west1"),
        gateway={"local_prefixes": []},
        manage_routes=False,
        should_manage_routes=lambda: False,
        validate=lambda: None,
        iter_instance_configs=lambda: iter((active, passive)),
    )
    plan.gateway_group.vm_ha = plan.vm_ha
    local_cfg = {
        "project_id": "project-test",
        "gateway_group": {"vm_spec": {}},
        "connections": [],
    }
    credentials = {
        "credential-authorized-key:node-a": "authorized-key-test",
        "credential-authorized-key:node-b": "authorized-key-test",
        "credential-service-account:node-a": "service-account-test",
        "credential-service-account:node-b": "service-account-test",
        "credential-sha256:node-a": "d" * 64,
        "credential-sha256:node-b": "d" * 64,
    }
    active_members = (
        VMHALifecycleMember(
            0,
            "gateway-0",
            "node-a",
            "active",
            "compute-0",
            "eth0",
            "203.0.113.10",
            "11",
            "disk-0",
            "subnet-a",
            "primary-0",
            "public-0",
            ("shared-private",),
        ),
        VMHALifecycleMember(
            1,
            "gateway-1",
            "node-b",
            "passive",
            "compute-old",
            "eth0",
            "203.0.113.11",
            "12",
            "disk-old",
            "subnet-a",
            "primary-1",
            "public-1",
        ),
    )
    route_target = VMHARouteTarget(
        project_id="project-test",
        network_id="network-a",
        workload_subnet_id="subnet-a",
        route_table_id="route-table-a",
    )
    route_runtime_id = VMHARuntimeBinding.derive_route_runtime_id(
        "cluster-a", "shared-private", (route_target,)
    )
    before_observation = {
        "members": [
            {
                "aliases": ["shared-private"],
                "boot_disk_id": "disk-0",
                "compute_id": "compute-0",
                "compute_revision": "11",
                "instance_name": "gateway-0",
                "network_interface_name": "eth0",
                "primary_allocation_id": "primary-0",
                "public_allocation_id": "public-0",
                "public_ip": "203.0.113.10",
                "present": True,
                "state": "running",
            },
            {
                "aliases": [],
                "boot_disk_id": "disk-old",
                "compute_id": "compute-old",
                "compute_revision": "12",
                "instance_name": "gateway-1",
                "network_interface_name": "eth0",
                "primary_allocation_id": "primary-1",
                "public_allocation_id": "public-1",
                "public_ip": "203.0.113.11",
                "present": True,
                "state": "running",
            },
        ],
        "project_id": "project-test",
        "route_targets": [route_target.model_dump(mode="json")],
        "routes": [],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "allocation_name": "gateway-cluster-a-shared-private-ip",
            "owner": {
                "compute_id": "compute-0",
                "network_interface_name": "eth0",
            },
            "present": True,
        },
    }
    missing_observation = {
        **before_observation,
        "members": [
            before_observation["members"][0],
            {"instance_name": "gateway-1", "present": False},
        ],
    }
    terminal_observation = {
        **before_observation,
        "members": [
            before_observation["members"][0],
            {
                **before_observation["members"][1],
                "boot_disk_id": "disk-new",
                "compute_id": "compute-new",
                "compute_revision": "13",
            },
        ],
    }
    desired_digest = _canonical_digest(_vm_ha_desired_approval_state(plan))
    active_state = VMHALifecycleState.start_provisioning(
        project_id="project-test",
        gateway_name="gateway",
        cluster_id="cluster-a",
        allocation_name="gateway-cluster-a-shared-private-ip",
        members=active_members,
        operation_id="initial-operation",
        approval_kind="migration",
        approval_digest="d" * 64,
        desired_state_digest=desired_digest,
        current_state_digest="e" * 64,
        initial_resource_bindings={
            **_vm_ha_initial_resource_bindings(
                before_observation,
                credential_bindings=credentials,
            ),
            prior_artifact_key: prior_artifact_sha256,
            **{
                vm_ha_passive_replacement_binding_key(kind, "gateway-1", cycle): value
                for cycle in range(1, replacement_cycle)
                for kind, value in {
                    "approval": f"{cycle + 32:064x}",
                    "retired-compute": f"retired-compute-{cycle}",
                    "retired-disk": f"retired-disk-{cycle}",
                    "compute": "compute-old",
                    "disk": "disk-old",
                }.items()
            },
        },
        current_observation=before_observation,
    )
    active_state = replace(
        active_state,
        status=VMHALifecycleStatus.ACTIVE,
        allocation_id="shared-private",
        route_runtime_id=route_runtime_id,
        route_targets=(
            json.dumps(
                route_target.model_dump(mode="json"),
                sort_keys=True,
                separators=(",", ":"),
            ),
        ),
    )
    replacement_disk_name = vm_ha_missing_standby_disk_name(
        gateway_name="gateway",
        instance_name="gateway-1",
        predecessor_sha256=active_state.record_sha256,
        cycle=replacement_cycle,
    )
    replacement_state = VMHALifecycleState.start_missing_standby_replacement(
        active_state,
        target_instance_name="gateway-1",
        replacement_cycle=replacement_cycle,
        replacement_disk_name=replacement_disk_name,
        operation_id="f" * 64,
        approval_digest="1" * 64,
        desired_state_digest=desired_digest,
        current_state_digest=_canonical_digest(missing_observation),
        current_observation=missing_observation,
        artifact_sha256="f" * 64,
    )
    assert replacement_state.transaction is not None
    replacement_bindings = dict(replacement_state.transaction.resource_bindings)
    assert replacement_bindings["heartbeat-initial-artifact"] == "f" * 64
    assert "heartbeat-upgrade-artifact" not in replacement_bindings
    assert (
        replacement_bindings[
            f"standby-replacement-{replacement_cycle}-prior-{prior_artifact_key}:gateway-1"
        ]
        == prior_artifact_sha256
    )
    disk_effect = vm_ha_missing_standby_replacement_effect(
        "gateway-1", replacement_cycle, "create-boot-disk"
    )
    transaction = replacement_state.transaction.advance(
        predecessor_sha256=replacement_state.record_sha256,
        completed_effect=disk_effect,
        resource_updates={
            vm_ha_passive_replacement_binding_key(
                "disk", "gateway-1", replacement_cycle
            ): "disk-new"
        },
    )
    replacement_state = replace(replacement_state, transaction=transaction)
    compute_effect = vm_ha_missing_standby_replacement_effect(
        "gateway-1", replacement_cycle, "create-compute"
    )
    transaction = transaction.advance(
        predecessor_sha256=replacement_state.record_sha256,
        completed_effect=compute_effect,
        resource_updates={
            vm_ha_passive_replacement_binding_key(
                "compute", "gateway-1", replacement_cycle
            ): "compute-new"
        },
        observation=tuple(sorted(replacement_state.transaction.observation)),
    )
    replacement_state = replace(replacement_state, transaction=transaction)
    terminal_members = (
        active_members[0],
        replace(
            active_members[1],
            compute_id="compute-new",
            compute_revision="13",
            disk_id="disk-new",
        ),
    )
    runtime_binding = SimpleNamespace(
        cluster_id="cluster-a",
        shared_allocation_id="shared-private",
        route_runtime_id=route_runtime_id,
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest="b" * 64,
        bgp_policy_digest="c" * 64,
        nebius_project_id="project-test",
        nebius_service_account_id="service-account-test",
        nebius_authorized_key_id="authorized-key-test",
        nodes=(
            SimpleNamespace(
                node_id="node-a",
                role=SimpleNamespace(value="active"),
                compute_id="compute-0",
                network_interface_name="eth0",
                nebius_credentials_path="/installed/node-a.json",
                nebius_credentials_sha256="d" * 64,
            ),
            SimpleNamespace(
                node_id="node-b",
                role=SimpleNamespace(value="passive"),
                compute_id="compute-new",
                network_interface_name="eth0",
                nebius_credentials_path="/installed/node-b.json",
                nebius_credentials_sha256="d" * 64,
            ),
        ),
        route_targets=(route_target,),
    )
    activating_state = _active_vm_ha_lifecycle_state(
        plan=plan,
        runtime_binding=runtime_binding,
        members=terminal_members,
        project_id="project-test",
        previous=replacement_state,
        status=VMHALifecycleStatus.ACTIVATING,
    )
    assert activating_state.transaction is not None
    inhibition_effect = "install-standby-replacement-inhibition-node-a"
    transaction = activating_state.transaction.advance(
        predecessor_sha256=activating_state.record_sha256,
        completed_effect=inhibition_effect,
    )
    activating_state = replace(activating_state, transaction=transaction)
    release_effect = "release-standby-replacement-inhibition-node-a"
    transaction = transaction.advance(
        predecessor_sha256=activating_state.record_sha256,
        checkpoint=f"before-{release_effect}",
        pending_effect=release_effect,
    )
    activating_state = replace(activating_state, transaction=transaction)
    lifecycle_store = VMHALifecycleStore(config_path)
    if not before_first_write:
        from nebius_vpngw.cli import _vm_ha_command_approval_scope
        from nebius_vpngw.deploy import ha_command, ha_members
        from nebius_vpngw.deploy.apply_command import CommandJournal

        envelope = CommandJournal("project-test", "gateway")
        intent = {
            "recreate": False,
            "prepare_peer_rotation": False,
            "destructive": False,
            "managed_ssh": None,
            "managed_credentials": "reuse",
        }
        member_intent = ha_members.intent(
            active_members,
            created={"gateway-1"},
            replacement=SimpleNamespace(
                target_instance_name="gateway-1",
                replacement_cycle=replacement_cycle,
                approval_digest="1" * 64,
                retired_compute_id="compute-old",
                retired_disk_id="disk-old",
            ),
        )
        command = ha_command.create(
            envelope,
            scope=_canonical_digest(
                {"desired": local_cfg, "artifact": "f" * 64, "project": "project-test"}
            ),
            artifact="f" * 64,
            action_scope=_canonical_digest(intent),
            targets=ha_members.targets(member_intent),
            approval="2" * 64,
            runtime_scope=_canonical_digest(
                _vm_ha_command_approval_scope(
                    SimpleNamespace(
                        path=Path("fixture-release.whl"), sha256="f" * 64, dependency_plans=()
                    ),
                    local_cfg,
                    intent=intent,
                )
            ),
            report={
                "kind": "active-standby-replacement",
                "engine_digest": "1" * 64,
                "effects": [],
                "has_destructive_changes": False,
                "managed_ssh_action": None,
                "managed_credential_action": "reuse",
                "owner_refresh_required": False,
            },
            attachment_plan=None,
            members=member_intent,
            artifact_key="heartbeat-initial-artifact",
            packages={
                "parent": "f" * 64,
                "checkpoint": active_state.record_sha256,
                "manifests": {},
            },
        )
        with envelope:
            command.begin()
            command.start_runtime()
            activating_state = replace(
                activating_state,
                transaction=replace(
                    transaction,
                    resource_bindings=tuple(
                        sorted(
                            {
                                **dict(transaction.resource_bindings),
                                **command.lifecycle_bindings(),
                            }.items()
                        )
                    ),
                ),
            )
    lifecycle_store.path.write_text(
        json.dumps((active_state if before_first_write else activating_state).to_dict(), indent=2)
        + "\n",
        encoding="utf-8",
    )
    lifecycle_store.path.chmod(0o600)

    class BoundResult(dict):
        vm_ha_runtime_binding = runtime_binding

    trace: list[str] = []

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def discover_vm_ha_members(self, spec):
            if before_first_write:
                return {"gateway-0": "203.0.113.10"}
            return {
                "gateway-0": "203.0.113.10",
                "gateway-1": "203.0.113.11",
            }

        def observe_vm_ha_migration_state(self, spec, local_prefixes=None, **_kwargs):
            return missing_observation if before_first_write else terminal_observation

        def validate_missing_vm_ha_standby_replacement(
            self, spec, local_prefixes, **kwargs
        ) -> None:
            assert before_first_write
            assert kwargs["target_instance_name"] == "gateway-1"
            assert kwargs["retired_compute_id"] == active_members[1].compute_id

        def verify_vm_ha_existing_identities(self, existing, **kwargs) -> None:
            assert set(existing) == {"gateway-0"}

        def check_changes(self, spec):
            return []

        def set_vm_ha_lifecycle_journal(self, journal) -> None:
            self.journal = journal

        def replace_missing_vm_ha_standby(self, spec, local_prefixes, *, approval_digest):
            assert approval_digest == "1" * 64
            trace.append("resume-replacement-provisioning")
            return BoundResult(
                {
                    "gateway-0": "203.0.113.10",
                    "gateway-1": "203.0.113.11",
                }
            )

        def ensure_group(self, *args, **kwargs):
            raise AssertionError("release resume must not run ordinary reconciliation")

        def resume_vm_ha_activation(self, *args, **kwargs):
            raise AssertionError("replacement resume owns its exact provisioning result")

        def finalize_vm_ha_provisioning(self, *args, **kwargs):
            raise AssertionError("ACTIVATING resume must not rebind finalized members")

        def wait_for_vm_network(self, vm_name, vm_ip, timeout=180, *, username="ubuntu") -> bool:
            return True

        def check_vm_health(self, vm_name, vm_ip, *, username="ubuntu") -> dict[str, object]:
            return {
                "reachable": True,
                "cloud_init_complete": True,
                "strongswan_installed": True,
                "frr_installed": True,
                "agent_installed": True,
                "esp4_ready": True,
                "esp4_reboot_pending": False,
                "message": "ready",
            }

    remote_state = {"released": remote_already_released}

    class FakeSSHPush:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def release_vm_ha_standby_replacement_inhibition(
            self,
            target,
            hostname,
            cfg,
            *,
            inhibition,
        ) -> None:
            assert target == "203.0.113.10"
            assert hostname == "gateway-0"
            assert inhibition["operation_id"] == "f" * 64
            trace.append("release-idempotent" if remote_state["released"] else "release-first")
            remote_state["released"] = True

        def __getattr__(self, name: str):
            raise AssertionError(f"release resume must not call SSH method {name}")

    terminal_nodes: list[str] = []

    def terminal_status(*, predicate, inst_cfg, **_kwargs):
        node_id = inst_cfg.vm_ha_node.node_id
        owner = node_id == "node-a"
        payload = {
            "data_plane_mode": "active" if owner else "passive",
            "promotion_ready": owner,
            "observed_owner_node_id": "node-a",
            "ownership_epoch": "7",
            "pending_operation_id": None,
            "transfer_inhibition_operation_id": None,
            "mtls": {
                "state": "healthy",
                "operation_id": None,
                "inhibited": False,
            },
            "route_reconciliation": (
                {
                    "allocation_id": "shared-private",
                    "digests": {
                        "configuration": "a" * 64,
                        "static_routes": "b" * 64,
                        "bgp_policy": "c" * 64,
                    },
                    "generation_id": "a" * 64,
                    "operation_id": "route-operation-a",
                    "owner_node_id": "node-a",
                    "ownership_epoch": "7",
                    "ownership_incarnation": 0,
                    "route_runtime_id": route_runtime_id,
                }
                if owner
                else None
            ),
        }
        assert predicate(payload)
        terminal_nodes.append(node_id)
        return payload

    verified_credentials = SimpleNamespace(
        service_account_id="service-account-test",
        project_id="project-test",
        resource_bindings=lambda: credentials,
        approval_records=lambda: [
            {"node_id": "node-a", "credential_sha256": "d" * 64},
            {"node_id": "node-b", "credential_sha256": "d" * 64},
        ],
    )
    ssh_policy = SimpleNamespace(managed_action=None)
    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch(
            "nebius_vpngw.cli.inspect_managed_vm_ha_credentials",
            return_value=SimpleNamespace(
                action="reuse",
                command_action="reuse",
                credentials=verified_credentials,
                source_path=Path("/private/managed-vm-ha-credentials.json"),
                approval_record=lambda: {
                    "action": "reuse",
                    "runtime_credentials": verified_credentials.approval_records(),
                },
            ),
        ),
        patch("nebius_vpngw.cli.require_vm_ha_ssh_policy", return_value=ssh_policy),
        patch(
            "nebius_vpngw.cli._vm_ha_missing_standby_owner_refresh_required",
            return_value=False,
        ),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush", FakeSSHPush),
        patch(
            "nebius_vpngw.cli._wait_for_vm_ha_agent_status",
            side_effect=terminal_status,
        ),
    ):
        if before_first_write:
            preview = _vm_ha_missing_standby_replacement_plan(
                plan, active_state, missing_observation
            )
            real_write = VMHALifecycleStore.write_verified

            class FirstIntentPersisted(Exception):
                pass

            def stop_after_first_write(store, state, **kwargs):
                assert state.status is VMHALifecycleStatus.PROVISIONING
                assert state.transaction is not None and state.transaction.revision == 1
                bindings = dict(state.transaction.resource_bindings)
                assert bindings["heartbeat-initial-artifact"] == "f" * 64
                assert "heartbeat-upgrade-artifact" not in bindings
                assert (
                    bindings[
                        f"standby-replacement-{replacement_cycle}-prior-{prior_artifact_key}:gateway-1"
                    ]
                    == prior_artifact_sha256
                )
                real_write(store, state, **kwargs)
                assert (
                    store.read(expected_project_id="project-test", expected_gateway_name="gateway")
                    == state
                )
                raise FirstIntentPersisted

            with (
                patch.object(VMHALifecycleStore, "write_verified", stop_after_first_write),
                pytest.raises(FirstIntentPersisted),
            ):
                _apply_impl(
                    local_config_file=config_path,
                    recreate_gw=False,
                    sa=None,
                    project_id=None,
                    region=None,
                    dry_run=False,
                    prepare_vm_ha_peer_rotation=False,
                    approve_vm_ha_migration=None,
                    recover_vm_ha_migration=None,
                    replace_failed_vm_ha_passive=None,
                    replace_missing_vm_ha_standby=preview.approval_digest,
                )
            assert trace == []
            assert terminal_nodes == []
            return
        if artifact_changed_on_resume:
            from nebius_vpngw.deploy.apply_diagnostics import PreparationBlocked

            with (
                patch(
                    "nebius_vpngw.cli._resolve_vm_ha_agent_artifact",
                    return_value=SimpleNamespace(
                        path=Path("fixture-release.whl"),
                        sha256="0" * 64,
                        dependency_plans=(),
                        capabilities=(),
                    ),
                ),
                pytest.raises(PreparationBlocked, match="artifact-changed"),
            ):
                _apply_impl(
                    local_config_file=config_path,
                    recreate_gw=False,
                    sa=None,
                    project_id=None,
                    region=None,
                    dry_run=False,
                    prepare_vm_ha_peer_rotation=False,
                    approve_vm_ha_migration=None,
                    recover_vm_ha_migration=None,
                    replace_failed_vm_ha_passive=None,
                    replace_missing_vm_ha_standby="1" * 64,
                )
            assert trace == []
            assert (
                lifecycle_store.read(
                    expected_project_id="project-test", expected_gateway_name="gateway"
                )
                == activating_state
            )
            return
        _apply_impl(
            local_config_file=config_path,
            recreate_gw=False,
            sa=None,
            project_id=None,
            region=None,
            dry_run=False,
            prepare_vm_ha_peer_rotation=False,
            approve_vm_ha_migration=None,
            recover_vm_ha_migration=None,
            replace_failed_vm_ha_passive=None,
            replace_missing_vm_ha_standby="1" * 64,
        )

    completed = lifecycle_store.read(
        expected_project_id="project-test",
        expected_gateway_name="gateway",
    )
    assert completed is not None
    assert completed.status is VMHALifecycleStatus.ACTIVE
    assert completed.transaction is not None
    assert completed.transaction.checkpoint == "missing-standby-replacement-complete"
    assert completed.transaction.pending_effect is None
    assert release_effect in completed.transaction.completed_effects
    assert remote_state["released"] is True
    assert trace == [
        "resume-replacement-provisioning",
        "release-idempotent" if remote_already_released else "release-first",
    ]
    assert set(terminal_nodes) == {"node-a", "node-b"}
    assert len(terminal_nodes) == 2


@pytest.mark.parametrize(
    ("configured_key", "environment_key", "expected_key"),
    [
        ("~/configured-key", "/tmp/environment-key", Path("~/configured-key").expanduser()),
        (None, "~/environment-key", Path("~/environment-key").expanduser()),
        (None, None, None),
    ],
)
@pytest.mark.parametrize("operator_token", [None, "selected-operator-token"])
def test_vm_ha_apply_passes_one_resolved_management_key_to_both_managers(
    approved_disruption,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    configured_key: str | None,
    environment_key: str | None,
    expected_key: Path | None,
    operator_token: str | None,
) -> None:
    config_path = tmp_path / "vm-ha.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    vm_spec = {"ssh_private_key_path": configured_key} if configured_key else {}
    local_cfg = {
        "project_id": "project-test",
        "region_id": "eu-east1",
        "gateway_group": {"region": "eu-central1", "vm_spec": vm_spec},
    }
    generation = SimpleNamespace(
        generation_id="a" * 64,
        digests=SimpleNamespace(
            configuration="a" * 64,
            static_routes="b" * 64,
            bgp_policy="c" * 64,
        ),
    )
    members = (
        SimpleNamespace(
            instance_index=0,
            node_id="node-a",
            role=SimpleNamespace(value="active"),
        ),
        SimpleNamespace(
            instance_index=1,
            node_id="node-b",
            role=SimpleNamespace(value="passive"),
        ),
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(
            cluster_id="cluster-a",
            generation=generation,
            members=members,
        ),
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-west1"),
        gateway={},
        manage_routes=False,
        should_manage_routes=lambda: False,
        validate=lambda: None,
        iter_instance_configs=lambda: iter(
            SimpleNamespace(hostname=f"gateway-{m.instance_index}", external_ip="", vm_ha_node=m)
            for m in members
        ),
    )
    manager_keys: list[Path | None] = []
    manager_tokens: list[str | None] = []
    monkeypatch.setattr(
        nebius_auth,
        "_cli_access_token",
        lambda **_: pytest.fail("unexpected managed HA impersonation"),
    )
    manager_regions: list[tuple[str | None, str | None]] = []
    manager_events: list[str] = []
    trust_order: list[str] = []

    class BoundResult(dict):
        vm_ha_runtime_binding = object()

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            self.index = len(manager_keys)
            manager_tokens.append(kwargs.get("auth_token"))
            manager_keys.append(kwargs.get("management_key_path"))
            manager_regions.append((kwargs.get("region"), kwargs.get("region_id")))

        def __enter__(self):
            manager_events.append(f"enter:{self.index}")
            return self

        def __exit__(self, *_args) -> None:
            manager_events.append(f"exit:{self.index}")

        def discover_vm_ha_members(self, spec):
            trust_order.append("discover")
            return {}

        def verify_vm_ha_existing_identities(self, existing, **kwargs) -> None:
            trust_order.append("verify")
            return None

        def check_changes(self, spec):
            trust_order.append("check")
            return []

        def set_vm_ha_lifecycle_journal(self, journal) -> None:
            return None

        def ensure_group(self, spec, recreate=False, local_prefixes=None):
            trust_order.append("ensure")
            raise RuntimeError("fixture reached provisioning boundary")

    plan.gateway_group.vm_ha = plan.vm_ha

    if operator_token is None:
        monkeypatch.delenv("NEBIUS_IAM_TOKEN", raising=False)
    else:
        monkeypatch.setenv("NEBIUS_IAM_TOKEN", operator_token)

    if environment_key is None:
        monkeypatch.delenv("VPNGW_SSH_KEY", raising=False)
    else:
        monkeypatch.setenv("VPNGW_SSH_KEY", environment_key)
    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli._vm_ha_activation_blockers", return_value=()),
        patch(
            "nebius_vpngw.cli.require_vm_ha_ssh_policy",
            return_value=SimpleNamespace(
                managed_action="repair",
                fresh_identity_approval_sha256="1" * 64,
                transport_targets=(("gateway-0", "gateway-0"), ("gateway-1", "gateway-1")),
                pin_targets=(("gateway-0", "gateway-0"), ("gateway-1", "gateway-1")),
            ),
        ) as require_policy,
        patch(
            "nebius_vpngw.deploy.provisioning_trust.publish",
            side_effect=lambda *_args, **_kwargs: (
                trust_order.append("publish") or {"verified": True}
            ),
        ),
        patch("nebius_vpngw.cli._vm_ha_apply_order", return_value=[]),
        patch("nebius_vpngw.cli._vm_ha_bound_owner_node_id", return_value="node-a"),
        patch("nebius_vpngw.cli._vm_ha_apply_order_for_owner", return_value=[]),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
        patch("nebius_vpngw.cli.SSHPush"),
        patch(
            "nebius_vpngw.cli._prepare_vm_ha_managed_mtls",
            return_value=SimpleNamespace(changed=False, operation_id=None),
        ),
    ):
        result = CliRunner().invoke(app, ["apply", "--local-config-file", str(config_path)])

    assert result.exit_code == 1
    assert manager_tokens == [operator_token, operator_token]
    assert "fixture reached provisioning boundary" not in result.output
    assert manager_keys == [expected_key, expected_key]
    assert manager_regions == [("eu-west1", "eu-west1"), ("eu-west1", "eu-west1")]
    assert manager_events == ["enter:0", "enter:1", "exit:1", "exit:0"]
    initial_policy_call = require_policy.call_args_list[0]
    assert initial_policy_call.kwargs["trust_scope"].region_id == "eu-west1"
    assert initial_policy_call.kwargs["management_key_path"] == expected_key
    assert initial_policy_call.kwargs["require_management_key"] is True
    assert initial_policy_call.kwargs["allow_managed_repair"] is True
    assert require_policy.call_args_list[-1].kwargs["allow_managed_repair"] is False
    assert trust_order.index("verify") < trust_order.index("publish") < trust_order.index("ensure")


def test_vm_ha_activation_has_no_static_runtime_blockers_after_complete_wiring() -> None:
    assert _vm_ha_activation_blockers() == ()


def test_vm_ha_removal_holds_the_canonical_apply_lock(monkeypatch, tmp_path) -> None:
    config_path = tmp_path / "gateway.config.yaml"
    plan = SimpleNamespace(
        vm_ha=None,
        gateway_group=SimpleNamespace(security_group_ids=(), name="nebius-vpn-gw"),
    )
    lock_events: list[tuple[str, str, str]] = []

    class LifecycleStore:
        def __init__(self, path: Path) -> None:
            assert path == config_path

        def read(self, **kwargs):
            assert kwargs == {
                "expected_project_id": "project-test",
                "expected_gateway_name": "nebius-vpn-gw",
            }
            return _lifecycle_state(status=VMHALifecycleStatus.ACTIVE)

    class ApplyLock:
        def __init__(self, *, project_id: str, gateway_name: str) -> None:
            lock_events.append(("init", project_id, gateway_name))

        def __enter__(self):
            lock_events.append(("enter", "project-test", "nebius-vpn-gw"))
            return self

        def __exit__(self, *_args) -> None:
            lock_events.append(("exit", "project-test", "nebius-vpn-gw"))

    monkeypatch.setattr(
        "nebius_vpngw.cli._resolve_local_config", lambda *_args, **_kwargs: config_path
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _path: {"project_id": "project-test"},
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_args: plan)
    monkeypatch.setattr("nebius_vpngw.cli.VMHALifecycleStore", LifecycleStore)
    monkeypatch.setattr("nebius_vpngw.cli.VMHAApplyLock", ApplyLock)

    @_serialize_explicit_vm_ha_apply
    def command(
        local_config_file: Path | None = None,
        project_id: str | None = None,
        dry_run: bool = False,
    ) -> str:
        return "called"

    assert command(local_config_file=config_path, project_id=None, dry_run=False) == "called"
    assert lock_events == [
        ("init", "project-test", "nebius-vpn-gw"),
        ("enter", "project-test", "nebius-vpn-gw"),
        ("exit", "project-test", "nebius-vpn-gw"),
    ]


def test_vm_ha_apply_sanitizes_exhausted_sdk_deadline_and_restores_filter(
    monkeypatch,
    tmp_path,
    caplog,
    capsys,
) -> None:
    config_path = tmp_path / "gateway.vm-ha.config.yaml"
    plan = SimpleNamespace(
        vm_ha=object(),
        gateway_group=SimpleNamespace(security_group_ids=(), name="nebius-vpn-gw"),
    )

    class ApplyLock:
        def __init__(self, *, project_id: str, gateway_name: str) -> None:
            assert (project_id, gateway_name) == ("project-test", "nebius-vpn-gw")

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

    monkeypatch.setattr(
        "nebius_vpngw.cli._resolve_local_config", lambda *_args, **_kwargs: config_path
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _path: {"project_id": "project-test"},
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_args: plan)
    monkeypatch.setattr("nebius_vpngw.cli.VMHAApplyLock", ApplyLock)

    logger = logging.getLogger("nebius.aio.request")
    caplog.set_level(logging.ERROR, logger=logger.name)

    @_serialize_explicit_vm_ha_apply
    def command(
        local_config_file: Path | None = None,
        project_id: str | None = None,
        dry_run: bool = False,
    ) -> None:
        try:
            raise RuntimeError("PRIVATE_RETRY_DETAIL")
        except RuntimeError:
            logger.error(
                "request attempt 1 for Request failed but will be retried",
                exc_info=True,
            )
        provider_error = RequestError(  # type: ignore[arg-type]
            SimpleNamespace(code=StatusCode.DEADLINE_EXCEEDED)
        )
        raise RuntimeError("PRIVATE_PROVIDER_DETAIL") from provider_error

    with pytest.raises(typer.Exit) as raised:
        command(local_config_file=config_path)

    output = capsys.readouterr()
    assert raised.value.exit_code == 1
    assert "operation-timeout" in output.out
    assert "--local-config-file " + str(config_path) in output.out
    assert "--repair" in output.out
    assert output.out.count("Reason:") == 1
    assert "request attempt" not in caplog.text
    assert "PRIVATE_RETRY_DETAIL" not in caplog.text
    assert "PRIVATE_PROVIDER_DETAIL" not in output.out
    assert "Traceback" not in output.out

    logger.error("request attempt 2 for Request failed but will be retried")
    assert "request attempt 2" in caplog.text


def test_vm_ha_apply_sanitizes_unauthenticated_and_restores_filter(
    monkeypatch,
    tmp_path,
    caplog,
    capsys,
) -> None:
    config_path = tmp_path / "gateway.vm-ha.config.yaml"
    plan = SimpleNamespace(
        vm_ha=object(),
        gateway_group=SimpleNamespace(security_group_ids=(), name="nebius-vpn-gw"),
    )

    class ApplyLock:
        def __init__(self, *, project_id: str, gateway_name: str) -> None:
            assert (project_id, gateway_name) == ("project-test", "nebius-vpn-gw")

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

    monkeypatch.setattr(
        "nebius_vpngw.cli._resolve_local_config", lambda *_args, **_kwargs: config_path
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _path: {"project_id": "project-test"},
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_args: plan)
    monkeypatch.setattr("nebius_vpngw.cli.VMHAApplyLock", ApplyLock)

    logger = logging.getLogger("nebius.aio.request")
    caplog.set_level(logging.ERROR, logger=logger.name)

    @_serialize_explicit_vm_ha_apply
    def command(
        local_config_file: Path | None = None,
        project_id: str | None = None,
        dry_run: bool = False,
    ) -> None:
        try:
            raise RuntimeError("PRIVATE_RETRY_DETAIL")
        except RuntimeError:
            logger.error(
                "request attempt 1 for Request failed but will be retried",
                exc_info=True,
            )
        provider_error = RequestError(  # type: ignore[arg-type]
            SimpleNamespace(code=StatusCode.UNAUTHENTICATED)
        )
        raise RuntimeError("PRIVATE_PROVIDER_DETAIL") from provider_error

    with pytest.raises(typer.Exit) as raised:
        command(local_config_file=config_path)

    output = capsys.readouterr()
    assert raised.value.exit_code == 1
    assert "authentication-or-provider-unavailable" in output.out
    assert "--local-config-file " + str(config_path) in output.out
    assert "--repair" in output.out
    assert output.out.count("Reason:") == 1
    assert "request attempt" not in caplog.text
    assert "PRIVATE_RETRY_DETAIL" not in caplog.text
    assert "PRIVATE_PROVIDER_DETAIL" not in output.out
    assert "Traceback" not in output.out

    logger.error("request attempt 2 for Request failed but will be retried")
    assert "request attempt 2" in caplog.text


def test_ordinary_apply_preserves_exception_and_sdk_retry_diagnostic(
    monkeypatch,
    tmp_path,
    caplog,
) -> None:
    config_path = tmp_path / "gateway.config.yaml"
    plan = SimpleNamespace(
        vm_ha=None,
        gateway_group=SimpleNamespace(security_group_ids=(), name="nebius-vpn-gw"),
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._resolve_local_config", lambda *_args, **_kwargs: config_path
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _path: {"project_id": "project-test"},
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_args: plan)

    logger = logging.getLogger("nebius.aio.request")
    caplog.set_level(logging.ERROR, logger=logger.name)

    @_serialize_explicit_vm_ha_apply
    def command(
        local_config_file: Path | None = None,
        project_id: str | None = None,
        dry_run: bool = False,
    ) -> None:
        logger.error("request attempt 1 for Request failed but will be retried")
        raise RuntimeError("ordinary failure")

    with pytest.raises(RuntimeError, match="ordinary failure"):
        command(local_config_file=config_path, dry_run=True)

    assert "request attempt 1" in caplog.text


def test_vm_ha_sdk_code_matcher_ignores_implicit_exception_context() -> None:
    provider_error = RequestError(  # type: ignore[arg-type]
        SimpleNamespace(code=StatusCode.DEADLINE_EXCEEDED)
    )
    explicit_wrapper = RuntimeError("explicit wrapper")
    explicit_wrapper.__cause__ = provider_error

    assert has_failure(explicit_wrapper, FailureKind.PROVIDER_DEADLINE)

    try:
        raise provider_error
    except RequestError:
        try:
            raise RuntimeError("unrelated cleanup failure")
        except RuntimeError as implicit_wrapper:
            assert implicit_wrapper.__cause__ is None
            assert not has_failure(
                implicit_wrapper,
                FailureKind.PROVIDER_DEADLINE,
            )


def test_vm_ha_status_validation_binds_generation_runtime_and_apply_lock() -> None:
    digests = SimpleNamespace(
        configuration="a" * 64,
        static_routes="b" * 64,
        bgp_policy="c" * 64,
    )
    inst_cfg = SimpleNamespace(
        config_yaml=yaml.safe_dump({"vm_ha": {"cluster_id": "cluster-a"}}),
        vm_ha_node=SimpleNamespace(node_id="node-a", role=SimpleNamespace(value="active")),
        vm_ha_generation=SimpleNamespace(generation_id="a" * 64, digests=digests),
    )
    binding = SimpleNamespace(
        cluster_id="cluster-a",
        shared_allocation_id="allocation-a",
        route_runtime_id="route-runtime-a",
    )
    payload = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "controller_capabilities": ["vm-ha-standby-restoration-v3"],
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "configured_role": "active",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "allocation_id": "allocation-a",
        "route_runtime_id": "route-runtime-a",
        "apply_locked": True,
        "apply_operation_id": "d" * 64,
    }

    assert (
        _validate_vm_ha_agent_status(
            payload,
            inst_cfg=inst_cfg,
            runtime_binding=binding,
            expected_apply_locked=True,
            expected_operation_id="d" * 64,
        )
        is payload
    )
    repair = {
        "deadline_at": 15.0,
        "failure_fingerprint": ["bgp-not-ready"],
        "healthy_observations": 0,
        "operation_id": "repair-operation-a",
        "owner_node_id": "node-a",
        "ownership_epoch": "7",
        "remaining_seconds": 3.5,
    }
    assert (
        _validate_vm_ha_agent_status(
            {**payload, "repair": repair},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
            expected_apply_locked=True,
            expected_operation_id="d" * 64,
        )["repair"]
        == repair
    )
    with pytest.raises(ValueError, match="invalid repair record"):
        _validate_vm_ha_agent_status(
            {**payload, "repair": {**repair, "remaining_seconds": float("nan")}},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )
    with pytest.raises(ValueError, match="invalid repair record"):
        _validate_vm_ha_agent_status(
            {**payload, "repair": {**repair, "healthy_observations": 3}},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )
    with pytest.raises(ValueError, match="wrong apply-lock operation"):
        _validate_vm_ha_agent_status(
            {**payload, "apply_operation_id": "e" * 64},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
            expected_apply_locked=True,
            expected_operation_id="d" * 64,
        )
    with pytest.raises(ValueError, match="runtime binding"):
        _validate_vm_ha_agent_status(
            {**payload, "allocation_id": "foreign"},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )
    with pytest.raises(_VMHAAgentStatusStale, match="expected generation"):
        _validate_vm_ha_agent_status(
            {**payload, "generation_id": "e" * 64},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )
    with pytest.raises(_VMHAAgentStatusStale, match="apply-lock state"):
        _validate_vm_ha_agent_status(
            {**payload, "apply_locked": False, "apply_operation_id": None},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
            expected_apply_locked=True,
            expected_operation_id="d" * 64,
        )
    with pytest.raises(_VMHAAgentStatusPermanent, match="foreign cluster"):
        _validate_vm_ha_agent_status(
            {**payload, "cluster_id": "foreign"},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )
    with pytest.raises(_VMHAAgentStatusStale, match="standby restoration capability"):
        _validate_vm_ha_agent_status(
            {**payload, "controller_capabilities": []},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )


def test_vm_ha_status_validation_uses_runtime_generation_when_psk_is_unresolved() -> None:
    digests = SimpleNamespace(
        configuration="a" * 64,
        static_routes="b" * 64,
        bgp_policy="c" * 64,
    )
    inst_cfg = SimpleNamespace(
        config_yaml=yaml.safe_dump({"vm_ha": {"cluster_id": "cluster-a"}}),
        vm_ha_node=SimpleNamespace(node_id="node-a", role=SimpleNamespace(value="active")),
        vm_ha_generation=SimpleNamespace(generation_id="a" * 64, digests=digests),
    )
    payload = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "controller_capabilities": ["vm-ha-standby-restoration-v3"],
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "configured_role": "active",
        "generation_id": "d" * 64,
        "digests": {
            "configuration": "d" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "apply_locked": False,
        "apply_operation_id": None,
    }

    assert (
        _validate_vm_ha_agent_status(
            payload,
            inst_cfg=inst_cfg,
            require_local_generation=False,
        )
        is payload
    )
    with pytest.raises(_VMHAAgentStatusPermanent, match="generation record"):
        _validate_vm_ha_agent_status(
            {
                **payload,
                "digests": {**payload["digests"], "configuration": "e" * 64},
            },
            inst_cfg=inst_cfg,
            require_local_generation=False,
        )
    with pytest.raises(_VMHAAgentStatusStale, match="policy digests"):
        _validate_vm_ha_agent_status(
            {
                **payload,
                "digests": {**payload["digests"], "static_routes": "e" * 64},
            },
            inst_cfg=inst_cfg,
            require_local_generation=False,
        )


@pytest.mark.parametrize(
    ("state", "rearm_phase"),
    (
        ("normal", "not-owner"),
        ("suspect", "idle"),
        ("fencing", "inhibited"),
        ("ownership-transfer", "blocked"),
        ("promoting", "starting"),
        ("active", "running"),
        ("degraded-path", "not-owner"),
        ("repairing", "idle"),
        ("repair-exhausted", "inhibited"),
        ("degraded", "blocked"),
        ("blocked", "starting"),
    ),
)
def test_vm_ha_display_status_validates_every_controller_and_rearm_state(
    state: str,
    rearm_phase: str,
) -> None:
    digests = SimpleNamespace(
        configuration="a" * 64,
        static_routes="b" * 64,
        bgp_policy="c" * 64,
    )
    inst_cfg = SimpleNamespace(
        config_yaml=yaml.safe_dump({"vm_ha": {"cluster_id": "cluster-a"}}),
        vm_ha_node=SimpleNamespace(node_id="node-b", role=SimpleNamespace(value="passive")),
        vm_ha_generation=SimpleNamespace(generation_id="a" * 64, digests=digests),
    )
    binding = SimpleNamespace(
        cluster_id="cluster-a",
        shared_allocation_id="allocation-a",
        route_runtime_id="route-runtime-a",
    )
    is_owner = rearm_phase != "not-owner"
    payload = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "controller_capabilities": ["vm-ha-standby-restoration-v3"],
        "cluster_id": "cluster-a",
        "node_id": "node-b",
        "configured_role": "passive",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "allocation_id": "allocation-a",
        "route_runtime_id": "route-runtime-a",
        "apply_locked": False,
        "apply_operation_id": None,
        "auto_healing": {
            "evidence_reason": None,
            "state": "enabled",
            "peer_agrees": True,
            "accepted_start": False,
        },
        "state": state,
        "reasons": [],
        "data_plane_mode": "active" if is_owner else "passive",
        "observed_owner_node_id": "node-b" if is_owner else "node-a",
        "promotion_ready": is_owner,
        "standby_ready": not is_owner,
        "standby_tunnel_state": "not-standby" if is_owner else "warm",
        "standby_readiness_reasons": [],
        "pending_operation_id": None,
        "rearm_phase": rearm_phase,
        "rearm_reason": None,
        "phase_durations_seconds": {
            "preparation": None,
            "detection_repair": None,
            "common_cutover": None,
            "redundancy_restoration": None,
        },
        "repair": None,
        "mtls": {
            "state": "healthy",
            "cluster_id": "cluster-a",
            "node_id": "node-b",
            "compute_id": "compute-b",
            "epoch": 1,
            "certificate_fingerprint": "d" * 64,
            "spki_fingerprint": "e" * 64,
            "peer_fingerprints": ["f" * 64],
            "operation_id": None,
            "operation_kind": None,
            "target_epoch": None,
            "peer_target_epoch": None,
            "preserve_local": None,
            "inhibited": False,
            "inhibition_operation_id": None,
            "phase": None,
            "recovery": None,
            "peer": {
                "node_id": "node-a",
                "boot_id": "boot-a",
                "sequence": 1,
                "epoch": 1,
                "certificate_fingerprint": "f" * 64,
                "fresh": True,
            },
        },
    }

    assert (
        _validate_vm_ha_display_status(
            payload,
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )
        is payload
    )

    if state == "active":
        for committed_state in ("enabled", "disabled"):
            with pytest.raises(_VMHAAgentStatusPermanent, match="invalid display evidence"):
                _validate_vm_ha_display_status(
                    {
                        **payload,
                        "auto_healing": {
                            "evidence_reason": None,
                            "state": committed_state,
                            "peer_agrees": False,
                            "accepted_start": False,
                        },
                    },
                    inst_cfg=inst_cfg,
                    runtime_binding=binding,
                )

    invalid_durations = dict(payload["phase_durations_seconds"])
    invalid_durations["preparation"] = float("nan")
    with pytest.raises(_VMHAAgentStatusPermanent, match="invalid display evidence"):
        _validate_vm_ha_display_status(
            {**payload, "phase_durations_seconds": invalid_durations},
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )

    if state == "repairing":
        repair_operation = "repair-operation-a"
        repairing_owner = {
            **payload,
            "data_plane_mode": "active",
            "observed_owner_node_id": "node-b",
            "promotion_ready": False,
            "standby_ready": False,
            "standby_tunnel_state": "not-standby",
            "pending_operation_id": repair_operation,
            "repair": {
                "deadline_at": 15.0,
                "failure_fingerprint": ["bgp-not-ready"],
                "healthy_observations": 0,
                "operation_id": repair_operation,
                "owner_node_id": "node-b",
                "ownership_epoch": "7",
                "remaining_seconds": 3.5,
            },
        }
        assert (
            _validate_vm_ha_display_status(
                repairing_owner,
                inst_cfg=inst_cfg,
                runtime_binding=binding,
            )
            is repairing_owner
        )


def test_vm_ha_planned_status_requires_exact_runtime_and_standby_evidence() -> None:
    digests = SimpleNamespace(
        configuration="a" * 64,
        static_routes="b" * 64,
        bgp_policy="c" * 64,
    )
    inst_cfg = SimpleNamespace(
        config_yaml=yaml.safe_dump({"vm_ha": {"cluster_id": "cluster-a"}}),
        vm_ha_node=SimpleNamespace(node_id="node-b", role=SimpleNamespace(value="passive")),
        vm_ha_generation=SimpleNamespace(generation_id="a" * 64, digests=digests),
    )
    binding = SimpleNamespace(
        cluster_id="cluster-a",
        shared_allocation_id="allocation-a",
        route_runtime_id="route-runtime-a",
    )
    payload = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "controller_capabilities": ["vm-ha-standby-restoration-v3"],
        "cluster_id": "cluster-a",
        "node_id": "node-b",
        "configured_role": "passive",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "allocation_id": "allocation-a",
        "route_runtime_id": "route-runtime-a",
        "apply_locked": False,
        "apply_operation_id": None,
        "controller_ready_boot_id": None,
        "data_plane_mode": "passive",
        "guard_boot_id": "boot-b",
        "observed_owner_node_id": "node-a",
        "pending_operation_id": None,
        "promotion_committed": False,
        "promotion_ready": False,
        "reasons": [],
        "route_reconciliation": None,
        "standby_readiness_reasons": [],
        "standby_ready": True,
        "state": "normal",
    }

    assert (
        _validate_vm_ha_planned_status(
            payload,
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )
        is payload
    )
    stale_projection = {
        **payload,
        "state": "blocked",
        "reasons": ["current-boot-status-stale"],
        "controller_ready_boot_id": None,
        "data_plane_mode": "blocked",
        "observed_owner_node_id": None,
        "promotion_ready": False,
        "standby_ready": False,
        "standby_tunnel_state": "not-standby",
        "standby_readiness_reasons": ["current-boot-status-stale"],
    }
    assert (
        _validate_vm_ha_planned_status(
            stale_projection,
            inst_cfg=inst_cfg,
            runtime_binding=binding,
        )
        is stale_projection
    )
    for controller_state in (
        "fencing",
        "ownership-transfer",
        "degraded-path",
        "repair-exhausted",
        "degraded",
    ):
        transitional = {
            **payload,
            "state": controller_state,
            "standby_ready": False,
            "standby_tunnel_state": "not-standby",
            "standby_readiness_reasons": ["controller-effect-pending"],
        }
        assert (
            _validate_vm_ha_planned_status(
                transitional,
                inst_cfg=inst_cfg,
                runtime_binding=binding,
            )
            is transitional
        )
    invalid_cases = (
        {**payload, "digests": {"configuration": "f" * 64}},
        {**payload, "allocation_id": "foreign"},
        {**payload, "promotion_committed": True},
        {**payload, "reasons": ["unsafe\nterminal-text"]},
        {key: value for key, value in payload.items() if key != "standby_ready"},
        {**payload, "guard_boot_id": ""},
        {**payload, "controller_ready_boot_id": "boot-b"},
    )
    for invalid in invalid_cases:
        with pytest.raises((_VMHAAgentStatusPermanent, _VMHAAgentStatusStale)):
            _validate_vm_ha_planned_status(
                invalid,
                inst_cfg=inst_cfg,
                runtime_binding=binding,
            )


def test_vm_ha_status_runtime_binding_requires_authoritative_lifecycle() -> None:
    binding = _vm_ha_status_runtime_binding(_lifecycle_state())

    assert binding.cluster_id == "cluster"
    assert binding.shared_allocation_id == "shared-private"
    assert binding.route_runtime_id == "route-runtime"
    with pytest.raises(ValueError, match="authoritative runtime binding"):
        _vm_ha_status_runtime_binding(_lifecycle_state(status=VMHALifecycleStatus.PROVISIONING))


def test_vm_ha_planned_terminal_runtime_binding_includes_exact_generation() -> None:
    lifecycle = _lifecycle_state()
    instance = SimpleNamespace(
        vm_ha_generation=SimpleNamespace(
            generation_id="a" * 64,
            digests=SimpleNamespace(
                configuration="a" * 64,
                static_routes="b" * 64,
                bgp_policy="c" * 64,
            ),
        )
    )

    binding = _vm_ha_planned_terminal_runtime_binding(lifecycle, instance)

    assert binding.cluster_id == lifecycle.cluster_id
    assert binding.shared_allocation_id == lifecycle.allocation_id
    assert binding.route_runtime_id == lifecycle.route_runtime_id
    assert binding.generation_id == "a" * 64
    assert binding.configuration_digest == "a" * 64
    assert binding.static_routes_digest == "b" * 64
    assert binding.bgp_policy_digest == "c" * 64


def test_vm_ha_planned_terminal_runtime_binding_accepts_exact_persisted_replacement() -> None:
    active = _lifecycle_state()
    owner, target = active.members
    before_observation = {
        "members": [
            {
                "aliases": list(owner.alias_allocation_ids),
                "boot_disk_id": owner.disk_id,
                "compute_id": owner.compute_id,
                "compute_revision": owner.compute_revision,
                "instance_name": owner.instance_name,
                "network_interface_name": owner.network_interface_name,
                "primary_allocation_id": owner.primary_allocation_id,
                "public_allocation_id": owner.public_allocation_id,
                "public_ip": owner.public_ip,
                "present": True,
                "state": "running",
            },
            {
                "aliases": list(target.alias_allocation_ids),
                "boot_disk_id": target.disk_id,
                "compute_id": target.compute_id,
                "compute_revision": target.compute_revision,
                "instance_name": target.instance_name,
                "network_interface_name": target.network_interface_name,
                "primary_allocation_id": target.primary_allocation_id,
                "public_allocation_id": target.public_allocation_id,
                "public_ip": target.public_ip,
                "present": True,
                "state": "running",
            },
        ],
        "route_targets": [],
        "routes": [],
        "shared_allocation": {
            "allocation_id": active.allocation_id,
            "allocation_name": active.allocation_name,
            "owner": {
                "compute_id": owner.compute_id,
                "network_interface_name": owner.network_interface_name,
            },
            "present": True,
        },
    }
    missing_observation = {
        **before_observation,
        "members": [
            before_observation["members"][0],
            {"instance_name": target.instance_name, "present": False},
        ],
    }
    assert active.transaction is not None
    active = replace(
        active,
        transaction=replace(
            active.transaction,
            resource_bindings=tuple(
                sorted(_vm_ha_initial_resource_bindings(before_observation).items())
            ),
        ),
    )
    replacement_disk_name = vm_ha_missing_standby_disk_name(
        gateway_name=active.gateway_name,
        instance_name=target.instance_name,
        predecessor_sha256=active.record_sha256,
        cycle=1,
    )
    replacement_state = VMHALifecycleState.start_missing_standby_replacement(
        active,
        target_instance_name=target.instance_name,
        replacement_cycle=1,
        replacement_disk_name=replacement_disk_name,
        operation_id="e" * 64,
        approval_digest="d" * 64,
        desired_state_digest=active.transaction.desired_state_digest,
        current_state_digest=_canonical_digest(missing_observation),
        current_observation=missing_observation,
    )
    replacement = _VMHAMissingStandbyReplacementPlan(
        target_instance_name=target.instance_name,
        owner_instance_name=owner.instance_name,
        approval_digest="d" * 64,
        operation_id="e" * 64,
        replacement_cycle=1,
        replacement_disk_name=replacement_disk_name,
        retired_compute_id=target.compute_id,
        retired_disk_id=target.disk_id,
        primary_allocation_id=target.primary_allocation_id,
        public_allocation_id=target.public_allocation_id,
        authorization_persisted=True,
    )
    instance = SimpleNamespace(
        vm_ha_generation=SimpleNamespace(
            generation_id="a" * 64,
            digests=SimpleNamespace(
                configuration="a" * 64,
                static_routes="b" * 64,
                bgp_policy="c" * 64,
            ),
        )
    )

    binding = _vm_ha_planned_terminal_runtime_binding(
        replacement_state,
        instance,
        replacement=replacement,
    )

    assert binding.cluster_id == active.cluster_id
    assert binding.shared_allocation_id == active.allocation_id
    assert binding.route_runtime_id == active.route_runtime_id
    with pytest.raises(ValueError, match="persisted missing standby runtime authority"):
        _vm_ha_planned_terminal_runtime_binding(
            replacement_state,
            instance,
            replacement=replace(replacement, approval_digest="e" * 64),
        )


@pytest.mark.parametrize("pending_samples", [0, 1, 3])
def test_missing_standby_plan_waits_for_exact_identity_preflight(pending_samples: int) -> None:
    """Use real runtime binding and SSH status validation across the startup race."""
    generation = SimpleNamespace(
        generation_id="a" * 64,
        digests=SimpleNamespace(
            configuration="a" * 64, static_routes="b" * 64, bgp_policy="c" * 64
        ),
    )
    owner = SimpleNamespace(
        hostname="gateway-0",
        vm_ha_generation=generation,
        vm_ha_node=SimpleNamespace(node_id="node-a", role=SimpleNamespace(value="active")),
    )
    lifecycle = SimpleNamespace(
        status=VMHALifecycleStatus.ACTIVE,
        record_version=4,
        cluster_id="cluster-a",
        allocation_id="allocation-a",
        route_runtime_id="route-a",
        transaction=SimpleNamespace(pending_effect=None),
    )
    replacement = SimpleNamespace(
        owner_instance_name="gateway-0",
        target_instance_name="gateway-1",
        replacement_cycle=10,
        authorization_persisted=False,
    )
    ready = {
        "schema": "nebius-vpngw/vm-ha-status-v1",
        "controller_capabilities": ["independent-heartbeat-v6", "vm-ha-standby-restoration-v3"],
        "cluster_id": "cluster-a",
        "node_id": "node-a",
        "configured_role": "active",
        "generation_id": generation.generation_id,
        "digests": vars(generation.digests),
        "allocation_id": "allocation-a",
        "route_runtime_id": "route-a",
        "state": "blocked",
        "reasons": ["controller-step-failed"],
        "data_plane_mode": "blocked",
        "promotion_ready": False,
        "observed_owner_node_id": "node-a",
        "ownership_epoch": "7",
        "apply_locked": False,
        "apply_operation_id": None,
        "pending_operation_id": None,
        "transfer_inhibition_operation_id": None,
        "runtime_identity": {"state": "verified", "reason": "exact-current-boot"},
        "route_reconciliation": {
            "owner_node_id": "node-a",
            "allocation_id": "allocation-a",
            "route_runtime_id": "route-a",
            "generation_id": generation.generation_id,
            "digests": vars(generation.digests),
            "operation_id": "route-operation",
            "ownership_epoch": "7",
            "ownership_incarnation": 0,
        },
    }
    pending = {
        **ready,
        "reasons": ["controller-step-failed", "runtime-identity-blocked"],
        "runtime_identity": {"state": "blocked", "reason": "identity-proof-pending"},
    }
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    def invoke(responses):
        with (
            patch("nebius_vpngw.cli._build_ssh_base_cmd", return_value=[]),
            patch("nebius_vpngw.cli.subprocess.run", side_effect=responses) as ssh,
            patch("nebius_vpngw.cli.time.monotonic", side_effect=lambda: clock[0]),
            patch("nebius_vpngw.cli.time.sleep", side_effect=sleep),
        ):
            result = _vm_ha_missing_standby_owner_refresh_required(
                replacement=replacement,
                planned_instances=[owner],
                existing_members={"gateway-0": "192.0.2.10"},
                lifecycle_state=lifecycle,
                vm_spec={},
                management_key_path=None,
                ssh_policy=SimpleNamespace(),
            )
            return result, ssh.call_count

    def response(value):
        return SimpleNamespace(returncode=0, stdout=json.dumps(value), stderr="")

    assert invoke([response(pending)] * pending_samples + [response(ready)]) == (
        True,
        pending_samples + 1,
    )
    for changed in (
        {"runtime_identity": {"state": "blocked", "reason": "identity-mismatch"}},
        {"runtime_identity": {"state": "unknown", "reason": "identity-proof-unavailable"}},
        {"route_reconciliation": None},
        {"observed_owner_node_id": "foreign"},
        {"pending_operation_id": "in-flight"},
        {"transfer_inhibition_operation_id": "in-flight"},
        {"data_plane_mode": "active"},
    ):
        with pytest.raises(RuntimeError, match="not serving exactly"):
            invoke([response({**pending, **changed})])
    with pytest.raises(RuntimeError, match="not serving exactly"):
        invoke([response(pending), response({**ready, "route_reconciliation": None})])
    # Unknown/stale identity does not add runtime-identity-blocked to live reasons.
    for identity in (
        None,
        {"state": "unknown", "reason": "identity-proof-unavailable"},
        {"state": "unknown", "reason": "identity-proof-stale"},
        {"state": "blocked", "reason": "identity-mismatch"},
        {"state": "verified", "reason": ""},
        {"state": "verified", "reason": "exact-current-boot", "unexpected": True},
    ):
        with pytest.raises(RuntimeError, match="not serving exactly"):
            invoke([response(pending), response({**ready, "runtime_identity": identity})])
    clock[0] = 0.0
    with pytest.raises(RuntimeError, match="identity preflight did not complete"):
        invoke([response(pending)] * 100)
    assert clock[0] == 30.0
    for prior_pending in (0, 1):
        clock[0] = 0.0
        replies = iter([pending] * prior_pending + [ready])

        def deliver(*_args, _replies=replies, **_kwargs):
            value = next(_replies)
            if value is ready:
                clock[0] = 30.0
            return response(value)

        with pytest.raises(RuntimeError, match="identity preflight did not complete"):
            invoke(deliver)
    with pytest.raises(RuntimeError, match="status command returned no usable evidence"):
        invoke([SimpleNamespace(returncode=1, stdout="", stderr="transport unavailable")])


def test_missing_standby_owner_refresh_admits_only_exact_fail_closed_peer_loss() -> None:
    binding = SimpleNamespace(
        shared_allocation_id="shared-private",
        route_runtime_id="route-runtime",
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest="b" * 64,
        bgp_policy_digest="c" * 64,
    )
    owner = SimpleNamespace(
        hostname="gateway-0",
        vm_ha_node=SimpleNamespace(node_id="node-a"),
    )
    operation_id = "d" * 64
    approval_digest = "e" * 64
    replacement = SimpleNamespace(
        owner_instance_name=owner.hostname,
        target_instance_name="gateway-1",
        replacement_cycle=1,
        operation_id=operation_id,
        approval_digest=approval_digest,
        authorization_persisted=True,
    )
    transaction = SimpleNamespace(
        approval_kind="recovery",
        approval_digest=approval_digest,
        operation_id=operation_id,
        pending_effect=None,
        completed_effects=(),
        observation_guard=None,
        accepted_cloud_operation_effect=None,
        accepted_cloud_operation_id=None,
    )
    lifecycle_state = SimpleNamespace(
        record_version=4,
        status=VMHALifecycleStatus.PROVISIONING,
        transaction=transaction,
    )
    status = {
        "runtime_identity": {"state": "verified", "reason": "exact-current-boot"},
        "state": "blocked",
        "reasons": ["controller-step-failed"],
        "data_plane_mode": "blocked",
        "promotion_ready": False,
        "observed_owner_node_id": "node-a",
        "ownership_epoch": "7",
        "apply_locked": False,
        "pending_operation_id": None,
        "transfer_inhibition_operation_id": None,
        "controller_capabilities": ["independent-heartbeat-v6"],
        "route_reconciliation": {
            "owner_node_id": "node-a",
            "allocation_id": binding.shared_allocation_id,
            "route_runtime_id": binding.route_runtime_id,
            "generation_id": binding.generation_id,
            "digests": {
                "configuration": binding.configuration_digest,
                "static_routes": binding.static_routes_digest,
                "bgp_policy": binding.bgp_policy_digest,
            },
            "operation_id": "route-operation-a",
            "ownership_epoch": "7",
            "ownership_incarnation": 0,
        },
    }

    for legacy_capabilities in (
        [],
        ["vm-ha-live-peer-replacement-v2", "vm-ha-standby-replacement-inhibition-v1"],
    ):
        with (
            patch("nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding", return_value=binding),
            patch(
                "nebius_vpngw.cli._fetch_vm_ha_agent_status",
                return_value={**status, "controller_capabilities": legacy_capabilities},
            ),
            pytest.raises(RuntimeError, match="coordinated two-member heartbeat upgrade"),
        ):
            _vm_ha_missing_standby_owner_refresh_required(
                replacement=replacement,
                planned_instances=[owner],
                existing_members={owner.hostname: "203.0.113.10"},
                lifecycle_state=lifecycle_state,
                vm_spec={},
                management_key_path=None,
                ssh_policy=SimpleNamespace(),
            )

    with (
        patch(
            "nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding",
            return_value=binding,
        ),
        patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", return_value=status),
    ):
        assert _vm_ha_missing_standby_owner_refresh_required(
            replacement=replacement,
            planned_instances=[owner],
            existing_members={owner.hostname: "203.0.113.10"},
            lifecycle_state=lifecycle_state,
            vm_spec={},
            management_key_path=None,
            ssh_policy=SimpleNamespace(),
        )

    for unsafe in (
        {**status, "reasons": ["route-ledger-identity-not-exact"]},
        {**status, "pending_operation_id": "controller-effect"},
        {**status, "route_reconciliation": None},
    ):
        with (
            patch(
                "nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding",
                return_value=binding,
            ),
            patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", return_value=unsafe),
            pytest.raises(RuntimeError, match="not serving exactly"),
        ):
            _vm_ha_missing_standby_owner_refresh_required(
                replacement=replacement,
                planned_instances=[owner],
                existing_members={owner.hostname: "203.0.113.10"},
                lifecycle_state=lifecycle_state,
                vm_spec={},
                management_key_path=None,
                ssh_policy=SimpleNamespace(),
            )

    inhibition_effect = "install-standby-replacement-inhibition-node-a"
    inhibited_lifecycle = SimpleNamespace(
        record_version=4,
        status=VMHALifecycleStatus.PROVISIONING,
        transaction=SimpleNamespace(
            **{
                **vars(transaction),
                "pending_effect": inhibition_effect,
            }
        ),
    )
    guarded_after_refresh = {
        **status,
        "reasons": ["current-boot-guard-not-active"],
        "apply_operation_id": None,
        "controller_capabilities": [
            "independent-heartbeat-v6",
            "vm-ha-live-peer-replacement-v5",
            "vm-ha-standby-replacement-inhibition-v1",
        ],
    }
    with (
        patch(
            "nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding",
            return_value=binding,
        ),
        patch(
            "nebius_vpngw.cli._fetch_vm_ha_agent_status",
            return_value=guarded_after_refresh,
        ),
    ):
        assert _vm_ha_missing_standby_owner_refresh_required(
            replacement=replacement,
            planned_instances=[owner],
            existing_members={owner.hostname: "203.0.113.10"},
            lifecycle_state=inhibited_lifecycle,
            vm_spec={},
            management_key_path=None,
            ssh_policy=SimpleNamespace(),
        )

    for unsafe in (
        {**guarded_after_refresh, "pending_operation_id": "controller-effect"},
        {**guarded_after_refresh, "route_reconciliation": None},
    ):
        with (
            patch(
                "nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding",
                return_value=binding,
            ),
            patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", return_value=unsafe),
            pytest.raises(RuntimeError, match="not serving exactly"),
        ):
            _vm_ha_missing_standby_owner_refresh_required(
                replacement=replacement,
                planned_instances=[owner],
                existing_members={owner.hostname: "203.0.113.10"},
                lifecycle_state=inhibited_lifecycle,
                vm_spec={},
                management_key_path=None,
                ssh_policy=SimpleNamespace(),
            )

    inhibited = {
        **status,
        "state": "blocked",
        "reasons": ["checkpointed-action-prerequisites-changed"],
        "data_plane_mode": "passive",
        "apply_operation_id": None,
        "pending_operation_id": None,
        "transfer_inhibition_operation_id": operation_id,
        "transfer_inhibition_quiescent": True,
        "controller_capabilities": ["independent-heartbeat-v6", "vm-ha-live-peer-replacement-v2"],
    }
    with (
        patch(
            "nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding",
            return_value=binding,
        ),
        patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", return_value=inhibited),
    ):
        assert _vm_ha_missing_standby_owner_refresh_required(
            replacement=replacement,
            planned_instances=[owner],
            existing_members={owner.hostname: "203.0.113.10"},
            lifecycle_state=inhibited_lifecycle,
            vm_spec={},
            management_key_path=None,
            ssh_policy=SimpleNamespace(),
        )

    for reason in (
        "candidate-dataplane-requires-owner-only-preparation",
        "owner-routes-require-reconciliation",
        "exact-owner-ready-to-enable-forwarding",
        "replaying-checkpointed-action",
    ):
        promoting = {
            **inhibited,
            "state": "promoting",
            "reasons": [reason],
            "pending_operation_id": "controller-owner-local-effect",
            "transfer_inhibition_quiescent": False,
        }
        with (
            patch(
                "nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding",
                return_value=binding,
            ),
            patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", return_value=promoting),
        ):
            assert _vm_ha_missing_standby_owner_refresh_required(
                replacement=replacement,
                planned_instances=[owner],
                existing_members={owner.hostname: "203.0.113.10"},
                lifecycle_state=inhibited_lifecycle,
                vm_spec={},
                management_key_path=None,
                ssh_policy=SimpleNamespace(),
            )

    replaying = {
        **promoting,
        "reasons": ["replaying-checkpointed-action"],
    }
    with (
        patch(
            "nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding",
            return_value=binding,
        ),
        patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", return_value=replaying),
    ):
        assert _vm_ha_missing_standby_owner_refresh_required(
            replacement=replacement,
            planned_instances=[owner],
            existing_members={owner.hostname: "203.0.113.10"},
            lifecycle_state=inhibited_lifecycle,
            vm_spec={},
            management_key_path=None,
            ssh_policy=SimpleNamespace(),
        )

    current = {
        **inhibited,
        "controller_capabilities": [
            "independent-heartbeat-v6",
            "vm-ha-live-peer-replacement-v5",
            "vm-ha-standby-replacement-inhibition-v2",
        ],
    }
    with (
        patch(
            "nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding",
            return_value=binding,
        ),
        patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", return_value=current),
    ):
        assert not _vm_ha_missing_standby_owner_refresh_required(
            replacement=replacement,
            planned_instances=[owner],
            existing_members={owner.hostname: "203.0.113.10"},
            lifecycle_state=inhibited_lifecycle,
            vm_spec={},
            management_key_path=None,
            ssh_policy=SimpleNamespace(),
        )

    # v4 did not refresh the independent rearm service after peer replacement.
    # Require the existing explicit owner-upgrade plan even when its main
    # controller already supports live peer replacement.
    stale_rearm = {
        **current,
        "controller_capabilities": [
            "independent-heartbeat-v6",
            "vm-ha-live-peer-replacement-v4",
            "vm-ha-standby-replacement-inhibition-v2",
        ],
    }
    with (
        patch("nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding", return_value=binding),
        patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", return_value=stale_rearm),
    ):
        assert _vm_ha_missing_standby_owner_refresh_required(
            replacement=replacement,
            planned_instances=[owner],
            existing_members={owner.hostname: "203.0.113.10"},
            lifecycle_state=inhibited_lifecycle,
            vm_spec={},
            management_key_path=None,
            ssh_policy=SimpleNamespace(),
        )

    for unsafe in (
        {**inhibited, "transfer_inhibition_operation_id": "f" * 64},
        {**inhibited, "transfer_inhibition_quiescent": False},
        {**inhibited, "route_reconciliation": None},
    ):
        with (
            patch(
                "nebius_vpngw.cli._vm_ha_planned_terminal_runtime_binding",
                return_value=binding,
            ),
            patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", return_value=unsafe),
            pytest.raises(RuntimeError, match="not serving exactly"),
        ):
            _vm_ha_missing_standby_owner_refresh_required(
                replacement=replacement,
                planned_instances=[owner],
                existing_members={owner.hostname: "203.0.113.10"},
                lifecycle_state=inhibited_lifecycle,
                vm_spec={},
                management_key_path=None,
                ssh_policy=SimpleNamespace(),
            )


def test_vm_ha_cloud_authority_binds_owner_members_alias_and_routes() -> None:
    target = {
        "network_id": "network-1",
        "project_id": "project-test",
        "route_table_id": "route-table-1",
        "workload_subnet_id": "subnet-workload",
    }
    target_identity = json.dumps(target, sort_keys=True, separators=(",", ":"))
    state = replace(_lifecycle_state(), route_targets=(target_identity,))
    labels = NebiusSDKRouteBackend._authority_labels(
        cluster_id=state.cluster_id,
        allocation_id=state.allocation_id,
        route_target=VMHARouteTarget.model_validate(target),
        route_kind="bgp",
    )
    observation = {
        "members": [
            {
                "aliases": ["shared-private"],
                "compute_id": "compute-0",
                "compute_revision": "21",
                "instance_name": "nebius-vpn-gw-0",
                "network_interface_name": "eth0",
                "present": True,
                "state": "running",
            },
            {
                "aliases": [],
                "compute_id": "compute-1",
                "compute_revision": "22",
                "instance_name": "nebius-vpn-gw-1",
                "network_interface_name": "eth0",
                "present": True,
                "state": "running",
            },
        ],
        "route_targets": [target],
        "routes": [
            {
                "allocation_id": "shared-private",
                "authority_labels": labels,
                "name": "vpngw-ha-fixture",
                "prefix": "10.0.0.0/8",
                "route_table_id": "route-table-1",
            }
        ],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "owner": {
                "compute_id": "compute-0",
                "network_interface_name": "eth0",
            },
            "present": True,
        },
    }

    authority = _vm_ha_cloud_authority(state, observation)

    assert authority.lifecycle == "active"
    assert authority.condition == "exact"
    assert authority.owner_name == "nebius-vpn-gw-0"
    assert authority.owner_node_id == "node-active"
    assert authority.reasons == ()

    from nebius_vpngw.cli import _vm_ha_replacement_recovery_cloud_exact

    for pending_effect in (None, "replacement-host-recovery-refresh-node-active"):
        activating = replace(
            state,
            status=VMHALifecycleStatus.ACTIVATING,
            transaction=replace(state.transaction, pending_effect=pending_effect),
        )
        activating_authority = _vm_ha_cloud_authority(activating, observation)
        assert activating_authority.condition == "transitioning"
        assert activating_authority.reasons == ("lifecycle-activating",)
        assert _vm_ha_replacement_recovery_cloud_exact(
            activating_authority, activating, "node-active"
        )
        for changed in (
            {**observation, "routes": []},
            {
                **observation,
                "shared_allocation": {**observation["shared_allocation"], "owner": None},
            },
            {
                **observation,
                "members": [
                    observation["members"][0],
                    {**observation["members"][1], "aliases": ["shared-private"]},
                ],
            },
            {
                **observation,
                "members": [
                    observation["members"][0],
                    {**observation["members"][1], "state": "stopped"},
                ],
            },
        ):
            assert not _vm_ha_replacement_recovery_cloud_exact(
                _vm_ha_cloud_authority(activating, changed), activating, "node-active"
            )

    canonical_absence = {
        **observation,
        "members": [
            observation["members"][0],
            {"instance_name": "nebius-vpn-gw-1", "present": False},
        ],
    }
    absent_authority = _vm_ha_cloud_authority(state, canonical_absence)
    assert absent_authority.unavailable_member_node_ids == ("node-passive",)

    omitted_authority = _vm_ha_cloud_authority(
        state,
        {**observation, "members": [observation["members"][0]]},
    )
    assert omitted_authority.unavailable_member_node_ids == ()
    assert "cloud-member-identity-conflict" in omitted_authority.reasons

    malformed_member_authority = _vm_ha_cloud_authority(
        state,
        {
            **observation,
            "members": [
                observation["members"][0],
                {"instance_name": "nebius-vpn-gw-1", "present": "false"},
            ],
        },
    )
    assert malformed_member_authority.unavailable_member_node_ids == ()
    assert "cloud-member-state-malformed" in malformed_member_authority.reasons

    revision_changed = {
        **observation,
        "members": [
            {**observation["members"][0], "compute_revision": "23"},
            observation["members"][1],
        ],
    }
    revised_authority = _vm_ha_cloud_authority(state, revision_changed)
    assert revised_authority.condition == "exact"
    assert revised_authority.observation_digest != authority.observation_digest

    foreign = {
        **observation,
        "shared_allocation": {
            "allocation_id": "shared-private",
            "owner": {
                "compute_id": "foreign-compute",
                "network_interface_name": "eth0",
            },
            "present": True,
        },
    }
    foreign_authority = _vm_ha_cloud_authority(state, foreign)
    assert foreign_authority.condition == "blocked"
    assert "shared-allocation-owner-foreign" in foreign_authority.reasons

    no_alias_route_authority = _vm_ha_cloud_authority(
        state,
        {**observation, "routes": []},
    )
    assert no_alias_route_authority.condition == "blocked"
    assert no_alias_route_authority.reasons == ("route-prefixes-not-exact",)
    assert no_alias_route_authority.ownership_condition == "exact"
    assert no_alias_route_authority.ownership_digest == authority.ownership_digest
    assert foreign_authority.ownership_condition == "blocked"

    missing_target_authority = _vm_ha_cloud_authority(
        state,
        {**observation, "route_targets": [], "routes": []},
    )
    assert missing_target_authority.condition == "blocked"
    assert missing_target_authority.reasons == ("route-targets-not-exact",)
    assert missing_target_authority.ownership_condition == "blocked"

    duplicate_route_authority = _vm_ha_cloud_authority(
        state,
        {**observation, "routes": [*observation["routes"], *observation["routes"]]},
    )
    assert duplicate_route_authority.condition == "blocked"
    assert duplicate_route_authority.reasons == ("route-records-not-exact",)
    assert duplicate_route_authority.ownership_condition == "blocked"

    malformed_presence_authority = _vm_ha_cloud_authority(
        state,
        {
            **observation,
            "shared_allocation": {
                **observation["shared_allocation"],
                "present": "yes",
            },
        },
    )
    assert malformed_presence_authority.condition == "blocked"
    assert "shared-allocation-not-exact" in malformed_presence_authority.reasons

    second_target = {
        **target,
        "route_table_id": "route-table-2",
        "workload_subnet_id": "subnet-workload-2",
    }
    two_target_state = replace(
        state,
        route_targets=(
            target_identity,
            json.dumps(second_target, sort_keys=True, separators=(",", ":")),
        ),
    )
    incomplete_routes = {
        **observation,
        "route_targets": [target, second_target],
    }
    incomplete_authority = _vm_ha_cloud_authority(two_target_state, incomplete_routes)
    assert incomplete_authority.condition == "blocked"
    assert incomplete_authority.reasons == ("route-prefixes-not-exact",)
    assert incomplete_authority.ownership_condition == "blocked"

    complete_routes = {
        **incomplete_routes,
        "routes": [
            *observation["routes"],
            {
                "allocation_id": "shared-private",
                "authority_labels": NebiusSDKRouteBackend._authority_labels(
                    cluster_id=state.cluster_id,
                    allocation_id=state.allocation_id,
                    route_target=VMHARouteTarget.model_validate(second_target),
                    route_kind="bgp",
                ),
                "name": "vpngw-ha-fixture-2",
                "prefix": "10.0.0.0/8",
                "route_table_id": "route-table-2",
            },
        ],
    }
    assert _vm_ha_cloud_authority(two_target_state, complete_routes).condition == "exact"

    # Enforced routes are mandatory only on their declared source subnets.
    # The same finite prefix may remain an ordinary route on unselected sources.
    enforced_prefix = "192.0.2.0/24"
    enforced_plan = {
        "project": state.project_id,
        "gateway": state.gateway_name,
        "cluster": state.cluster_id,
        "allocation": state.allocation_id,
        "targets": [target, second_target],
        "desired": {target["workload_subnet_id"]: [enforced_prefix]},
        "sources": {},
        "requests": {},
        "predecessors": {},
        "ordinary_sources": {},
        "ordinary_predecessors": {},
    }
    enforced_state = replace(
        two_target_state,
        transaction=replace(
            two_target_state.transaction,
            resource_bindings=tuple(
                sorted(
                    [
                        *two_target_state.transaction.resource_bindings,
                        ("enforced-route-plan", json.dumps(enforced_plan)),
                    ]
                )
            ),
        ),
    )
    selected_route = {
        **observation["routes"][0],
        "prefix": enforced_prefix,
        "authority_labels": NebiusSDKRouteBackend._authority_labels(
            cluster_id=state.cluster_id,
            allocation_id=state.allocation_id,
            route_target=VMHARouteTarget.model_validate(target),
            route_kind="enforced",
        ),
    }
    selected_only = {**complete_routes, "routes": [*complete_routes["routes"], selected_route]}
    assert _vm_ha_cloud_authority(enforced_state, selected_only).condition == "exact"
    shared_route = {**complete_routes["routes"][1], "prefix": enforced_prefix}
    shared = {**selected_only, "routes": [*selected_only["routes"], shared_route]}
    assert _vm_ha_cloud_authority(enforced_state, shared).condition == "exact"
    assert (
        _vm_ha_cloud_authority(
            enforced_state, {**selected_only, "routes": [selected_route]}
        ).condition
        == "exact"
    )
    # Ordinary BGP withdrawal leaves the persistent selected route valid.
    assert _vm_ha_cloud_authority(enforced_state, selected_only).condition == "exact"
    for invalid in (
        complete_routes,  # missing selected route
        {**complete_routes, "routes": [*complete_routes["routes"], shared_route]},
        {**shared, "routes": [*shared["routes"], {**selected_route, "prefix": "198.51.100.0/24"}]},
        {**shared, "routes": [*shared["routes"], {**shared_route, "prefix": "203.0.113.0/24"}]},
    ):
        assert _vm_ha_cloud_authority(enforced_state, invalid).condition == "blocked"
    assert _vm_ha_cloud_authority(two_target_state, selected_only).condition == "blocked"
    for change in (
        {"cluster": "foreign"},
        {"allocation": "foreign"},
        {"desired": {"unknown-subnet": [enforced_prefix]}},
        {"desired": {target["workload_subnet_id"]: ["192.0.2.1/24"]}},
    ):
        bad_state = replace(
            enforced_state,
            transaction=replace(
                enforced_state.transaction,
                resource_bindings=tuple(
                    sorted(
                        [
                            *two_target_state.transaction.resource_bindings,
                            ("enforced-route-plan", json.dumps({**enforced_plan, **change})),
                        ]
                    )
                ),
            ),
        )
        with pytest.raises(ValueError):
            _vm_ha_cloud_authority(bad_state, selected_only)

    wrong_next_hop = {
        **complete_routes,
        "routes": [dict(route) for route in complete_routes["routes"]],
    }
    wrong_next_hop["routes"][1]["allocation_id"] = "foreign-allocation"
    wrong_next_hop_authority = _vm_ha_cloud_authority(two_target_state, wrong_next_hop)
    assert wrong_next_hop_authority.condition == "blocked"
    assert wrong_next_hop_authority.reasons == ("route-next-hop-not-exact",)
    assert wrong_next_hop_authority.ownership_condition == "blocked"

    foreign_route = {
        "allocation_id": "foreign-allocation",
        "authority_labels": NebiusSDKRouteBackend._authority_labels(
            cluster_id="foreign-cluster",
            allocation_id="foreign-allocation",
            route_target=VMHARouteTarget.model_validate(target),
            route_kind="static",
        ),
        "name": "vpngw-foreign-cluster",
        "prefix": "192.0.2.1/32",
        "route_table_id": "route-table-1",
    }
    isolated = _vm_ha_cloud_authority(
        state,
        {**observation, "routes": [*observation["routes"], foreign_route]},
    )
    assert isolated.condition == "exact"
    assert isolated.reasons == ()


def _vm_ha_view_record(
    node_id: str,
    owner_node_id: str,
    *,
    owner: bool,
    standby_ready: bool = True,
    state: str = "normal",
    reasons: list[str] | None = None,
    pending_operation_id: str | None = None,
    apply_locked: bool = False,
    apply_operation_id: str | None = None,
    transfer_inhibition_operation_id: str | None = None,
    transfer_inhibition_quiescent: bool = False,
    promotion_ready: bool | None = None,
    rearm_phase: str | None = None,
    rearm_reason: str | None = None,
    repair: dict[str, object] | None = None,
) -> dict[str, object]:
    local_fingerprint = ("d" if node_id == "node-active" else "e") * 64
    peer_fingerprint = ("e" if node_id == "node-active" else "d") * 64
    peer_node_id = "node-passive" if node_id == "node-active" else "node-active"
    return {
        "node_id": node_id,
        "controller_capabilities": ["vm-ha-standby-restoration-v3"],
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "a" * 64,
            "static_routes": "b" * 64,
            "bgp_policy": "c" * 64,
        },
        "state": state,
        "reasons": list(reasons or ()),
        "data_plane_mode": "active" if owner else "passive",
        "observed_owner_node_id": owner_node_id,
        "promotion_ready": owner if promotion_ready is None else promotion_ready,
        "standby_ready": False if owner else standby_ready,
        "standby_tunnel_state": "not-standby" if owner else "warm",
        "standby_readiness_reasons": [] if standby_ready or owner else list(reasons or ()),
        "apply_locked": apply_locked,
        "apply_operation_id": apply_operation_id,
        "transfer_inhibition_operation_id": transfer_inhibition_operation_id,
        "transfer_inhibition_quiescent": transfer_inhibition_quiescent,
        "pending_operation_id": pending_operation_id,
        "rearm_phase": rearm_phase or ("idle" if owner else "not-owner"),
        "rearm_reason": rearm_reason,
        "phase_durations_seconds": {
            "preparation": 1.0 if owner else None,
            "detection_repair": None,
            "common_cutover": 2.0 if owner else None,
            "redundancy_restoration": 3.0 if owner else None,
        },
        "repair": repair,
        "auto_healing": {
            "evidence_reason": None,
            "state": "enabled",
            "peer_agrees": True,
            "accepted_start": False,
        },
        "runtime_identity": {
            "state": "verified",
            "reason": "identity-verified",
        },
        "mtls": {
            "state": "healthy",
            "cluster_id": "cluster",
            "node_id": node_id,
            "compute_id": f"compute-{node_id}",
            "epoch": 1,
            "certificate_fingerprint": local_fingerprint,
            "spki_fingerprint": ("f" if node_id == "node-active" else "c") * 64,
            "peer_fingerprints": [peer_fingerprint],
            "operation_id": None,
            "operation_kind": None,
            "target_epoch": None,
            "peer_target_epoch": None,
            "preserve_local": None,
            "inhibited": False,
            "inhibition_operation_id": None,
            "phase": None,
            "recovery": None,
            "peer": {
                "node_id": peer_node_id,
                "boot_id": f"boot-{peer_node_id}",
                "sequence": 1,
                "epoch": 1,
                "certificate_fingerprint": peer_fingerprint,
                "fresh": True,
            },
        },
    }


def _vm_ha_view_members(
    *,
    owner_node_id: str = "node-active",
    standby_ready: bool = True,
    standby_state: str = "normal",
    standby_reasons: list[str] | None = None,
) -> tuple[_VMHAMemberEvidence, _VMHAMemberEvidence]:
    records = {
        "node-active": _vm_ha_view_record(
            "node-active", owner_node_id, owner=owner_node_id == "node-active"
        ),
        "node-passive": _vm_ha_view_record(
            "node-passive",
            owner_node_id,
            owner=owner_node_id == "node-passive",
            standby_ready=standby_ready,
            state=standby_state,
            reasons=standby_reasons,
        ),
    }
    if owner_node_id == "node-passive":
        records["node-active"] = _vm_ha_view_record(
            "node-active",
            owner_node_id,
            owner=False,
            standby_ready=standby_ready,
            state=standby_state,
            reasons=standby_reasons,
        )
    return (
        _VMHAMemberEvidence(
            "nebius-vpn-gw-0", "active", "node-active", "exact", "", records["node-active"]
        ),
        _VMHAMemberEvidence(
            "nebius-vpn-gw-1",
            "passive",
            "node-passive",
            "exact",
            "",
            records["node-passive"],
        ),
    )


@pytest.mark.parametrize(
    ("owner_name", "owner_node_id", "expected_roles"),
    (
        ("nebius-vpn-gw-0", "node-active", ("active", "standby")),
        ("nebius-vpn-gw-1", "node-passive", ("standby", "active")),
    ),
)
def test_vm_ha_status_view_is_healthy_for_either_authoritative_owner(
    owner_name: str,
    owner_node_id: str,
    expected_roles: tuple[str, str],
) -> None:
    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", owner_name, owner_node_id, None, ()),
        _vm_ha_view_members(owner_node_id=owner_node_id),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
    )

    assert view.overall == "HEALTHY"
    assert len(view.member_rows) == 2
    assert tuple(row[1] for row in view.member_rows) == expected_roles
    assert next(row for row in view.summary_rows if row[0] == "Action")[1] == "none"
    assert next(row for row in view.summary_rows if row[0] == "Identity")[1] == "verified"
    assert next(row for row in view.summary_rows if row[0] == "Auto-healing")[1] == "enabled"
    rendered = repr((view.summary_rows, view.member_rows))
    assert "node-active" not in rendered
    assert "node-passive" not in rendered
    assert "shared-private" not in rendered


def _vm_ha_view_with_owner(**owner_fields: object) -> tuple[_VMHAMemberEvidence, ...]:
    members = list(_vm_ha_view_members())
    members[0] = replace(members[0], record={**(members[0].record or {}), **owner_fields})
    return tuple(members)


def test_vm_ha_status_view_reports_deferred_owner_routing_as_degraded() -> None:
    rearm_command = "nebius-vpngw apply --local-config-file fixture.yaml"
    members = _vm_ha_view_with_owner(
        state="degraded",
        reasons=["owner-route-refresh-deferred-member-mismatch", "configuration-digest-mismatch"],
        promotion_ready=False,
        promotion_committed=False,
    )

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], members),
        rearm_command=rearm_command,
    )

    # The owner still forwards, so this is degraded routing, not a blocked pair.
    assert view.overall == "DEGRADED"
    overall = next(row for row in view.summary_rows if row[0] == "Overall")
    assert "owner-route-refresh-deferred-member-mismatch" in overall[2]
    assert "configuration-digest-mismatch" in overall[2]
    assert "authoritative-owner-not-serving" not in repr(view.summary_rows)
    owner = next(row for row in view.summary_rows if row[0] == "Owner")
    assert "routing degraded" in owner[2]
    action = next(row for row in view.summary_rows if row[0] == "Action")
    assert action[1] == rearm_command
    assert "routing degraded" in action[2]
    assert "members disagree" in action[2]


def test_vm_ha_status_view_reports_a_failed_owner_route_refresh_as_degraded() -> None:
    rearm_command = "nebius-vpngw apply --local-config-file fixture.yaml"
    members = _vm_ha_view_with_owner(
        state="degraded",
        reasons=["owner-route-refresh-deferred"],
    )

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], members),
        rearm_command=rearm_command,
    )

    assert view.overall == "DEGRADED"
    assert "authoritative-owner-not-serving" not in repr(view.summary_rows)
    assert "unexpected-controller-operation" not in repr(view.summary_rows)
    owner = next(row for row in view.summary_rows if row[0] == "Owner")
    assert "routing degraded" in owner[2]
    action = next(row for row in view.summary_rows if row[0] == "Action")
    assert action[1] == rearm_command
    assert "publishing BGP-learned route changes failed" in action[2]
    assert "members disagree" not in action[2]


@pytest.mark.parametrize(
    "deferral",
    [
        ["owner-route-refresh-deferred-member-mismatch", "configuration-digest-mismatch"],
        ["owner-route-refresh-deferred"],
    ],
)
@pytest.mark.parametrize(
    "override",
    [
        {"data_plane_mode": "passive"},
        {"apply_locked": True},
        {"pending_operation_id": "operation-a"},
        {"reasons": ["local-evidence-unknown"]},
    ],
)
def test_vm_ha_status_view_only_treats_an_exact_serving_deferral_as_degraded(
    override: dict[str, object],
    deferral: list[str],
) -> None:
    fields: dict[str, object] = {
        "state": "degraded",
        "reasons": deferral,
        "promotion_ready": False,
        "promotion_committed": False,
        **override,
    }
    members = _vm_ha_view_with_owner(**fields)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], members),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
    )

    assert view.overall == "BLOCKED"
    assert "authoritative-owner-not-serving" in repr(view.summary_rows)
    assert "routing degraded" not in repr(view.summary_rows)


def test_vm_ha_status_view_reports_disabled_standby_restoration_as_maintenance() -> None:
    rearm_command = "nebius-vpngw apply --local-config-file nebius-gcp-classic-vpn.config.yaml"
    members = list(_vm_ha_view_members())
    for index, member in enumerate(members):
        record = dict(member.record or {})
        record["auto_healing"] = {
            "state": "disabled",
            "peer_agrees": True,
            "accepted_start": False,
        }
        if member.node_id == "node-active":
            record["rearm_phase"] = "inhibited"
            record["rearm_reason"] = "standby-auto-healing-policy-disabled"
        members[index] = replace(member, record=record)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(members)),
        rearm_command=rearm_command,
    )

    assert view.overall == "MAINTENANCE"
    assert next(row for row in view.summary_rows if row[0] == "Redundancy")[1] == "maintenance"
    assert next(row for row in view.summary_rows if row[0] == "Auto-healing")[1] == "disabled"
    assert next(row for row in view.summary_rows if row[0] == "Action")[1] == (
        "nebius-vpngw apply --local-config-file "
        "nebius-gcp-classic-vpn.config.yaml --standby-auto-healing enabled"
    )


def test_vm_ha_status_view_keeps_maintenance_when_disabled_standby_is_stopped() -> None:
    members = list(_vm_ha_view_members())
    owner_record = dict(members[0].record or {})
    owner_record["auto_healing"] = {
        "state": "disabled",
        "peer_agrees": True,
        "accepted_start": False,
    }
    owner_record["rearm_phase"] = "inhibited"
    owner_record["rearm_reason"] = "standby-auto-healing-policy-disabled"
    members[0] = replace(members[0], record=owner_record)
    members[1] = replace(
        members[1],
        condition="unknown",
        reason="agent-status-unavailable",
        record=None,
    )

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(members)),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
    )

    assert view.overall == "MAINTENANCE"
    assert view.reasons == ("standby-auto-healing-policy-disabled",)


def test_vm_ha_status_view_blocks_split_auto_healing_policy() -> None:
    members = list(_vm_ha_view_members())
    passive_record = dict(members[1].record or {})
    passive_record["auto_healing"] = {
        "state": "disabled",
        "peer_agrees": True,
        "accepted_start": False,
    }
    members[1] = replace(members[1], record=passive_record)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(members)),
        rearm_command="unused",
    )

    assert view.overall == "BLOCKED"
    assert "standby-auto-healing-policy-invalid" in view.reasons
    assert next(row for row in view.summary_rows if row[0] == "Auto-healing")[1] == "blocked"


@pytest.mark.parametrize("committed_state", ("enabled", "disabled"))
def test_vm_ha_status_view_blocks_committed_policy_without_peer_agreement(
    committed_state: str,
) -> None:
    members = list(_vm_ha_view_members())
    for index, member in enumerate(members):
        record = dict(member.record or {})
        record["auto_healing"] = {
            "state": committed_state,
            "peer_agrees": False,
            "accepted_start": False,
        }
        members[index] = replace(member, record=record)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(members)),
        rearm_command="unused",
    )

    assert view.overall == "BLOCKED"
    assert "standby-auto-healing-peer-policy-unavailable" in view.reasons
    assert next(row for row in view.summary_rows if row[0] == "Auto-healing")[1] == "blocked"
    assert "--standby-auto-healing enabled" not in view.action


@pytest.mark.parametrize(
    ("policy_state", "accepted_start"),
    (("transitioning", False), ("enabled", True)),
)
def test_vm_ha_status_view_reports_auto_healing_transition(
    policy_state: str,
    accepted_start: bool,
) -> None:
    members = list(_vm_ha_view_members())
    for index, member in enumerate(members):
        record = dict(member.record or {})
        record["auto_healing"] = {
            "state": policy_state,
            "peer_agrees": policy_state == "enabled",
            "accepted_start": accepted_start,
        }
        members[index] = replace(member, record=record)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(members)),
        rearm_command="unused",
    )

    assert view.overall == "TRANSITIONING"
    assert next(row for row in view.summary_rows if row[0] == "Auto-healing")[1] == (
        "transitioning"
    )
    assert view.action == "wait"


def test_vm_ha_status_view_reports_unknown_auto_healing_without_member_evidence() -> None:
    members = tuple(
        replace(member, condition="unknown", reason="agent-status-unavailable", record=None)
        for member in _vm_ha_view_members()
    )

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], members),
        rearm_command="unused",
    )

    assert view.overall == "UNKNOWN"
    assert next(row for row in view.summary_rows if row[0] == "Auto-healing")[1] == "unknown"
    assert "--standby-auto-healing enabled" not in view.action


def test_vm_ha_local_config_command_shell_quotes_special_paths() -> None:
    config_path = Path("config dir/gateway's[maintenance].yaml")

    command = _vm_ha_local_config_command("nebius-vpngw apply", config_path)

    assert command == ("nebius-vpngw apply --local-config-file " + shlex.quote(str(config_path)))


def _vm_ha_rotating_view_members(
    operation_id: str,
) -> tuple[_VMHAMemberEvidence, _VMHAMemberEvidence]:
    members = list(_vm_ha_view_members())
    rotated: list[_VMHAMemberEvidence] = []
    for member in members:
        assert member.record is not None
        record = dict(member.record)
        mtls = dict(record["mtls"])
        mtls.update(
            {
                "state": "transitioning",
                "operation_id": operation_id,
                "operation_kind": "rotation",
                "target_epoch": 2,
                "peer_target_epoch": 2,
                "inhibited": True,
                "inhibition_operation_id": operation_id,
                "phase": "trust-expanded",
                "recovery": "rollback-or-resume",
            }
        )
        record.update(
            {
                "apply_locked": False,
                "apply_operation_id": None,
                "transfer_inhibition_operation_id": operation_id,
                "transfer_inhibition_quiescent": True,
                "state": "blocked" if member.node_id == "node-passive" else "active",
                "reasons": (["mtls-rotation-active"] if member.node_id == "node-passive" else []),
                "standby_ready": False,
                "standby_readiness_reasons": (
                    ["mtls-rotation-active"] if member.node_id == "node-passive" else []
                ),
                "mtls": mtls,
            }
        )
        rotated.append(replace(member, record=record))
    return t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(rotated))


def test_vm_ha_status_view_reports_resumable_managed_mtls_rotation() -> None:
    operation_id = "9" * 64

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        _vm_ha_rotating_view_members(operation_id),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
        mtls_command="nebius-vpngw apply --rotate-mtls --local-config-file fixture.yaml",
    )

    assert view.overall == "TRANSITIONING"
    assert next(row for row in view.summary_rows if row[0] == "mTLS")[1] == "rotating"
    assert next(row for row in view.summary_rows if row[0] == "Action")[1].startswith(
        "nebius-vpngw apply --rotate-mtls"
    )


@pytest.mark.parametrize("passive_only", [True, False])
def test_vm_ha_status_view_reports_inhibition_only_rotation_recovery(
    passive_only: bool,
) -> None:
    operation_id = "9" * 64
    members = list(_vm_ha_rotating_view_members(operation_id))
    for index, member in enumerate(members):
        assert member.record is not None
        record = dict(member.record)
        mtls = dict(record["mtls"])
        if passive_only and index == 0:
            record.update(
                transfer_inhibition_operation_id=None,
                transfer_inhibition_quiescent=False,
            )
            mtls.update(
                state="healthy",
                operation_id=None,
                operation_kind=None,
                phase=None,
                inhibited=False,
                inhibition_operation_id=None,
            )
        else:
            mtls.update(
                state="healthy",
                operation_id=None,
                operation_kind=None,
                phase=None,
            )
        record["mtls"] = mtls
        members[index] = replace(member, record=record)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(members)),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
        mtls_command="nebius-vpngw apply --rotate-mtls --local-config-file fixture.yaml",
    )

    assert view.overall == "TRANSITIONING"
    assert next(row for row in view.summary_rows if row[0] == "mTLS")[1] == "rotating"
    assert next(row for row in view.summary_rows if row[0] == "Action")[1].startswith(
        "nebius-vpngw apply --rotate-mtls"
    )


def test_vm_ha_status_view_blocks_rotation_and_apply_lock_coexistence() -> None:
    operation_id = "9" * 64
    members = list(_vm_ha_rotating_view_members(operation_id))
    owner = dict(members[0].record or {})
    owner.update(apply_locked=True, apply_operation_id=operation_id)
    members[0] = replace(members[0], record=owner)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(members)),
        rearm_command="unused",
    )

    assert view.overall == "BLOCKED"
    assert "managed-mtls-transaction-conflict" in repr(view.summary_rows)


def _vm_ha_interrupted_apply_view_members(
    apply_operation: str,
    mtls_operation: str,
) -> tuple[_VMHAMemberEvidence, _VMHAMemberEvidence]:
    members = list(_vm_ha_view_members())
    for index, member in enumerate(members):
        assert member.record is not None
        record = dict(member.record)
        mtls = dict(t.cast(dict[str, object], record["mtls"]))
        mtls.update(
            state="transitioning",
            operation_id=mtls_operation,
            operation_kind="recovery",
            phase="activated",
            inhibited=False,
            inhibition_operation_id=None,
        )
        record.update(
            apply_locked=True,
            apply_operation_id=apply_operation,
            mtls=mtls,
        )
        members[index] = replace(member, record=record)
    return t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(members))


def test_vm_ha_status_view_reports_interrupted_apply_mtls_as_resumable() -> None:
    apply_operation = "a" * 64
    view = _vm_ha_status_view(
        _VMHACloudAuthority(
            "active", "exact", "nebius-vpn-gw-0", "node-active", apply_operation, ()
        ),
        _vm_ha_interrupted_apply_view_members(
            apply_operation, _vm_ha_mtls_apply_operation_id(apply_operation)
        ),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
        mtls_command="nebius-vpngw apply --rotate-mtls --local-config-file fixture.yaml",
    )

    rows = repr(view.summary_rows)
    assert view.overall == "BLOCKED"
    assert "managed-mtls-apply-interrupted" in rows
    assert "managed-mtls-transaction-conflict" not in rows
    action = next(row for row in view.summary_rows if row[0] == "Action")
    assert action[1] == "nebius-vpngw apply --local-config-file fixture.yaml"
    assert "resume the interrupted VM-HA apply" in action[2]


@pytest.mark.parametrize("kind", ["timeout", "tls"])
def test_interrupted_apply_retains_peer_failure_and_compatible_recovery(kind) -> None:
    operation = "a" * 64
    members = list(
        _vm_ha_interrupted_apply_view_members(operation, _vm_ha_mtls_apply_operation_id(operation))
    )
    for index, member in enumerate(members):
        record = dict(member.record or {})
        record["heartbeat"] = {
            "peer_v6_fresh": False,
            "peer_send_error_kind": kind,
            "peer_send_consecutive_failures": 12,
        }
        members[index] = replace(member, record=record)
    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", operation, ()),
        tuple(members),
        rearm_command="nebius-vpngw apply -c fixture.yaml",
        mtls_command="nebius-vpngw apply --rotate-mtls -c fixture.yaml",
    )
    assert view.overall == "BLOCKED"
    expected = (
        "peer-heartbeat-endpoint-unreachable" if kind == "timeout" else "peer-heartbeat-tls-failure"
    )
    assert expected in repr(view.summary_rows)
    action = next(row for row in view.summary_rows if row[0] == "Action")
    assert action[1] == "nebius-vpngw apply -c fixture.yaml"
    assert "resume the interrupted VM-HA apply" in action[2]
    assert "TCP 9443" in action[2] if kind == "timeout" else "TLS" in action[2]
    assert "--rotate-mtls" not in repr(view.summary_rows)
    output = io.StringIO()
    _render_vm_ha_status(Console(file=output, width=180, color_system=None), view)
    rendered = output.getvalue()
    assert expected in rendered
    assert "TCP 9443" in rendered if kind == "timeout" else "TLS" in rendered


def test_vm_ha_status_view_keeps_conflict_for_foreign_apply_mtls_transaction() -> None:
    apply_operation = "a" * 64
    view = _vm_ha_status_view(
        _VMHACloudAuthority(
            "active", "exact", "nebius-vpn-gw-0", "node-active", apply_operation, ()
        ),
        _vm_ha_interrupted_apply_view_members(apply_operation, "b" * 64),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
        mtls_command="nebius-vpngw apply --rotate-mtls --local-config-file fixture.yaml",
    )

    rows = repr(view.summary_rows)
    assert view.overall == "BLOCKED"
    assert "managed-mtls-transaction-conflict" in rows
    assert "managed-mtls-apply-interrupted" not in rows


def _vm_ha_peer_channel_view_members(
    *,
    kind: str | None,
    failures: int,
    fresh: bool = False,
) -> tuple[_VMHAMemberEvidence, _VMHAMemberEvidence]:
    members = list(_vm_ha_view_members())
    assert members[1].record is not None
    record = dict(members[1].record)
    record["heartbeat"] = {
        "schema_version": 6,
        "peer_v6_fresh": fresh,
        "peer_send_error_kind": kind,
        "peer_send_consecutive_failures": failures,
    }
    members[1] = replace(members[1], record=record)
    return t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], tuple(members))


def test_vm_ha_status_view_degrades_unreachable_peer_heartbeat_endpoint() -> None:
    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        _vm_ha_peer_channel_view_members(kind="timeout", failures=12),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
        mtls_command="nebius-vpngw apply --rotate-mtls --local-config-file fixture.yaml",
    )

    rows = repr(view.summary_rows)
    assert "peer-heartbeat-endpoint-unreachable" in rows
    action = next(row for row in view.summary_rows if row[0] == "Action")
    assert action[1] == "repair-peer-heartbeat-path"
    assert "TCP 9443" in action[2]
    assert "security groups" in action[2]


def test_vm_ha_status_view_routes_peer_heartbeat_tls_failure_to_mtls_repair() -> None:
    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        _vm_ha_peer_channel_view_members(kind="tls", failures=12),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
        mtls_command="nebius-vpngw apply --rotate-mtls --local-config-file fixture.yaml",
    )

    rows = repr(view.summary_rows)
    assert "peer-heartbeat-tls-failure" in rows
    action = next(row for row in view.summary_rows if row[0] == "Action")
    assert action[1] == "nebius-vpngw apply --rotate-mtls --local-config-file fixture.yaml"
    assert "managed" in action[2] and "mTLS" in action[2]


def test_vm_ha_status_view_keeps_quiet_peer_heartbeat_out_of_reasons() -> None:
    for members in (
        _vm_ha_peer_channel_view_members(kind="timeout", failures=3),
        _vm_ha_peer_channel_view_members(kind="timeout", failures=12, fresh=True),
        _vm_ha_peer_channel_view_members(kind=None, failures=12),
        _vm_ha_peer_channel_view_members(kind="protocol", failures=12),
    ):
        view = _vm_ha_status_view(
            _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
            members,
            rearm_command="unused",
        )
        rows = repr(view.summary_rows)
        assert "peer-heartbeat-endpoint-unreachable" not in rows
        assert "peer-heartbeat-tls-failure" not in rows


def test_vm_ha_peer_channel_predicates_classify_only_persistent_failures() -> None:
    fresh = {"heartbeat": {"schema_version": 6, "peer_v6_fresh": True}}
    assert _vm_ha_peer_channel_up(fresh)

    recent_send = {"heartbeat": {"peer_v6_fresh": False, "peer_send_last_success_age_seconds": 3.0}}
    assert _vm_ha_peer_channel_up(recent_send)

    silent = {"heartbeat": {"peer_v6_fresh": False}}
    assert not _vm_ha_peer_channel_up(silent)
    assert _vm_ha_peer_channel_failure(silent) == "peer-heartbeat-stale"

    blocked = {
        "heartbeat": {
            "peer_v6_fresh": False,
            "peer_send_error_kind": "unreachable",
            "peer_send_consecutive_failures": 12,
        }
    }
    assert not _vm_ha_peer_channel_up(blocked)
    assert _vm_ha_peer_channel_failure(blocked) == "peer-heartbeat-endpoint-unreachable"

    tls = {
        "heartbeat": {
            "peer_v6_fresh": False,
            "peer_send_error_kind": "tls",
            "peer_send_consecutive_failures": 12,
        }
    }
    assert _vm_ha_peer_channel_failure(tls) == "peer-heartbeat-tls-failure"

    slow = {
        "heartbeat": {
            "peer_v6_fresh": False,
            "peer_send_error_kind": "timeout",
            "peer_send_consecutive_failures": 3,
        }
    }
    assert _vm_ha_peer_channel_failure(slow) == "peer-heartbeat-stale"


def test_vm_ha_status_view_blocks_member_generation_disagreement() -> None:
    members = list(_vm_ha_view_members())
    standby = dict(members[1].record or {})
    standby["generation_id"] = "d" * 64
    standby["digests"] = {
        **t.cast(dict[str, str], standby["digests"]),
        "configuration": "d" * 64,
    }
    members[1] = replace(members[1], record=standby)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )

    assert view.overall == "BLOCKED"
    assert "agent-status-conflict" in repr(view.summary_rows)


def test_vm_ha_status_view_gives_route_next_hop_repair_action() -> None:
    view = _vm_ha_status_view(
        _VMHACloudAuthority(
            "active",
            "blocked",
            "nebius-vpn-gw-0",
            "node-active",
            None,
            ("route-next-hop-not-exact",),
        ),
        _vm_ha_view_members(),
        rearm_command="unused",
    )

    assert view.overall == "BLOCKED"
    action = next(row for row in view.summary_rows if row[0] == "Action")
    assert action == (
        "Action",
        "repair-route-authority",
        "reconcile managed route next hops through the supported apply workflow, then rerun status",
    )


def test_vm_ha_status_view_treats_terminal_rearm_running_as_healthy() -> None:
    members = list(_vm_ha_view_members())
    owner = dict(members[0].record or {})
    owner["rearm_phase"] = "running"
    members[0] = replace(members[0], record=owner)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )

    assert view.overall == "HEALTHY"


def test_vm_ha_status_view_treats_exact_repair_action_as_transitioning() -> None:
    members = list(_vm_ha_view_members())
    operation_id = "boot-a:4:repair-local-dataplane:node-active"
    owner = dict(members[0].record or {})
    owner.update(
        state="repairing",
        promotion_ready=False,
        pending_operation_id=operation_id,
        repair={"operation_id": operation_id, "failure_fingerprint": ["bgp-not-ready"]},
    )
    members[0] = replace(members[0], record=owner)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )

    assert view.overall == "TRANSITIONING"
    assert "unexpected-controller-operation" not in repr(view.summary_rows)


@pytest.mark.parametrize("state", ("fencing", "ownership-transfer", "promoting"))
def test_vm_ha_status_view_treats_controller_transfer_actions_as_transitioning(
    state: str,
) -> None:
    members = list(_vm_ha_view_members())
    standby = dict(members[1].record or {})
    action_kind = {
        "fencing": "stop-former-owner",
        "ownership-transfer": "attach-candidate",
        "promoting": "confirm-candidate-ownership",
    }[state]
    target_node = "node-active" if state == "fencing" else "node-passive"
    standby.update(
        state=state,
        pending_operation_id=f"boot-a:4:{action_kind}:{target_node}",
    )
    members[1] = replace(members[1], record=standby)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )

    assert view.overall == "TRANSITIONING"
    assert "unexpected-controller-operation" not in repr(view.summary_rows)


def test_vm_ha_status_view_allows_post_effect_cloud_truth_to_lead_pending_promotion() -> None:
    members = list(_vm_ha_view_members(owner_node_id="node-passive"))
    promoted = dict(members[1].record or {})
    promoted.update(
        state="promoting",
        data_plane_mode="passive",
        observed_owner_node_id="node-active",
        promotion_ready=False,
        standby_ready=True,
        standby_tunnel_state="warm",
        pending_operation_id="boot-a:4:confirm-candidate-ownership:node-passive",
    )
    members[1] = replace(members[1], record=promoted)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-1", "node-passive", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )

    assert view.overall == "TRANSITIONING"
    assert "cloud-controller-owner-conflict" not in repr(view.summary_rows)


def test_vm_ha_status_view_treats_owner_enter_passive_action_as_transitioning() -> None:
    members = list(_vm_ha_view_members())
    owner = dict(members[0].record or {})
    owner.update(
        state="normal",
        data_plane_mode="blocked",
        promotion_ready=False,
        pending_operation_id="boot-a:4:enter-passive:node-active",
    )
    members[0] = replace(members[0], record=owner)
    authority = _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ())

    view = _vm_ha_status_view(
        authority,
        (members[0], members[1]),
        rearm_command="unused",
    )
    assert view.overall == "TRANSITIONING"
    assert "authoritative-owner-not-serving" not in repr(view.summary_rows)

    owner["pending_operation_id"] = "arbitrary-operation"
    members[0] = replace(members[0], record=owner)
    invalid = _vm_ha_status_view(
        authority,
        (members[0], members[1]),
        rearm_command="unused",
    )
    assert invalid.overall == "BLOCKED"


def test_vm_ha_status_view_observes_active_nonowner_safety_fencing() -> None:
    members = list(_vm_ha_view_members())
    standby = dict(members[1].record or {})
    standby.update(
        data_plane_mode="active",
        promotion_ready=False,
        standby_ready=False,
    )
    members[1] = replace(members[1], record=standby)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )

    assert view.overall == "TRANSITIONING"
    assert view.action == "wait"
    assert "nonowner-forwarding" in view.reasons


def test_vm_ha_status_view_accepts_exact_blocked_disable_active_action() -> None:
    members = list(_vm_ha_view_members())
    standby = dict(members[1].record or {})
    standby.update(
        state="blocked",
        data_plane_mode="active",
        promotion_ready=False,
        standby_ready=False,
        reasons=["active-node-lacks-exact-allocation-ownership"],
        pending_operation_id="boot-a:4:disable-active:node-passive",
    )
    members[1] = replace(members[1], record=standby)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )

    assert view.overall == "TRANSITIONING"
    assert "unexpected-controller-operation" not in view.reasons
    assert "active-node-lacks-exact-allocation-ownership" not in view.reasons


def test_vm_ha_status_view_rejects_wrong_member_disable_active_target() -> None:
    members = list(_vm_ha_view_members())
    standby = dict(members[1].record or {})
    standby.update(
        state="blocked",
        data_plane_mode="active",
        promotion_ready=False,
        standby_ready=False,
        reasons=["active-node-lacks-exact-allocation-ownership"],
        pending_operation_id="boot-a:4:disable-active:node-active",
    )
    members[1] = replace(members[1], record=standby)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )

    assert view.overall == "BLOCKED"
    assert "unexpected-controller-operation" in view.reasons


def test_vm_ha_status_renderer_emits_one_four_column_table() -> None:
    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-1", "node-passive", None, ()),
        _vm_ha_view_members(owner_node_id="node-passive"),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
    )
    output = io.StringIO()

    _render_vm_ha_status(
        Console(file=output, color_system=None, width=240),
        view,
    )

    rendered = output.getvalue()
    assert rendered.count("VM-HA Status — HEALTHY") == 1
    assert all(header in rendered for header in ("Gateway", "Role", "mTLS credentials", "Ready"))
    assert all(
        header not in rendered
        for header in ("Field", "Value", "Details", "Controller", "Data Plane")
    )
    summary_labels = ("Redundancy", "Identity", "Auto-healing", "Action")
    assert all(label in rendered for label in summary_labels)
    assert [rendered.index(label) for label in summary_labels] == sorted(
        rendered.index(label) for label in summary_labels
    )
    assert "Rearm" not in rendered
    assert rendered.count("nebius-vpn-gw-0") == 1
    assert rendered.count("nebius-vpn-gw-1") == 1
    assert "│ nebius-vpn-gw-0 │ standby" in rendered
    assert "│ nebius-vpn-gw-1 │ active" in rendered
    assert all(
        misleading not in rendered
        for misleading in ("owner (", "standby (", "candidate (", "(active)", "(passive)")
    )
    assert "\x1b" not in rendered
    assert "node-active" not in rendered
    assert "shared-private" not in rendered

    maintenance_command = (
        _vm_ha_local_config_command(
            "nebius-vpngw apply",
            Path("config dir/nebius-gcp-classic-vpn's[maintenance].yaml"),
        )
        + " --standby-auto-healing enabled"
    )
    sanitized = replace(
        view,
        overall="MAINTENANCE",
        summary_rows=(
            ("Redundancy", "not ready", "standby-not-ready"),
            ("Identity", "blocked", "runtime identity proof is blocked"),
            ("Auto-healing", "disabled", "automatic standby restoration is disabled"),
            (
                "Action",
                maintenance_command,
                "re-enable automatic standby restoration after maintenance",
            ),
        ),
    )
    sanitized_output = io.StringIO()
    _render_vm_ha_status(
        Console(file=sanitized_output, color_system=None, width=240),
        sanitized,
    )
    assert maintenance_command in sanitized_output.getvalue()

    narrow_output = io.StringIO()
    _render_vm_ha_status(
        Console(file=narrow_output, color_system=None, width=60),
        sanitized,
    )
    assert f"Action  {maintenance_command}" in narrow_output.getvalue()

    private_config_path = Path("config dir/customer's-private[transition].yaml")
    nonmaintenance_command = _vm_ha_local_config_command(
        "nebius-vpngw apply --rotate-mtls",
        private_config_path,
    )
    nonmaintenance = replace(
        sanitized,
        overall="TRANSITIONING",
        summary_rows=tuple(
            (
                label,
                nonmaintenance_command if label == "Action" else value,
                detail,
            )
            for label, value, detail in sanitized.summary_rows
        ),
    )
    nonmaintenance_output = io.StringIO()
    _render_vm_ha_status(
        Console(file=nonmaintenance_output, color_system=None, width=240),
        nonmaintenance,
    )
    redacted_command = "nebius-vpngw apply --rotate-mtls --local-config-file <file>"
    assert redacted_command in nonmaintenance_output.getvalue()
    assert str(private_config_path) not in nonmaintenance_output.getvalue()
    assert "customer" not in nonmaintenance_output.getvalue()

    narrow_nonmaintenance_output = io.StringIO()
    _render_vm_ha_status(
        Console(file=narrow_nonmaintenance_output, color_system=None, width=60),
        nonmaintenance,
    )
    assert f"Action  {redacted_command}" in narrow_nonmaintenance_output.getvalue()
    assert "customer" not in narrow_nonmaintenance_output.getvalue()


def test_vm_ha_status_renderer_colors_only_semantic_health_cells(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    healthy = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        _vm_ha_view_members(),
        rearm_command="unused",
    )
    members = list(_vm_ha_view_members())
    blocked_record = dict(members[0].record or {})
    blocked_mtls = dict(t.cast(dict[str, object], blocked_record["mtls"]))
    blocked_mtls["state"] = "invalid"
    blocked_record["mtls"] = blocked_mtls
    members[0] = replace(members[0], record=blocked_record)
    blocked = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )
    maintenance = replace(
        healthy,
        overall="MAINTENANCE",
        summary_rows=(
            (
                "Redundancy",
                "maintenance",
                "standby restoration is intentionally disabled",
            ),
            (
                "Identity",
                "verified",
                "both current-boot runtime identities verified",
            ),
            (
                "Auto-healing",
                "disabled",
                "automatic standby restoration is disabled for maintenance",
            ),
            ("Action", "none", ""),
        ),
    )
    rendered_tables: list[t.Any] = []
    capture_console = SimpleNamespace(print=lambda table, **_kwargs: rendered_tables.append(table))

    _render_vm_ha_status(capture_console, healthy)
    _render_vm_ha_status(capture_console, blocked)
    _render_vm_ha_status(capture_console, maintenance)

    (
        healthy_table,
        healthy_summary,
        _healthy_action,
        blocked_table,
        blocked_summary,
        _blocked_action,
        maintenance_table,
        maintenance_summary,
        _maintenance_action,
    ) = rendered_tables
    assert [column.header for column in healthy_table.columns] == [
        "Gateway",
        "Role",
        "mTLS credentials",
        "Ready",
    ]
    assert str(healthy_table.title.spans[-1].style) == "bold green"
    assert [str(cell.style) for cell in healthy_table.columns[2]._cells] == ["green", "green"]
    assert [str(cell.style) for cell in healthy_table.columns[3]._cells] == ["green", "green"]
    assert str(blocked_table.title.spans[-1].style) == "bold red"
    assert [str(cell.style) for cell in blocked_table.columns[2]._cells] == ["red", "green"]
    assert [str(cell.style) for cell in blocked_table.columns[3]._cells] == ["red", "red"]
    assert [column.header for column in healthy_summary.columns] == ["Field", "Value", "Details"]
    assert [column.header for column in blocked_summary.columns] == ["Field", "Value", "Details"]
    assert str(maintenance_table.title.spans[-1].style) == "bold yellow"
    assert [str(cell.style) for cell in maintenance_summary.columns[1]._cells] == [
        "red",
        "white",
        "red",
    ]

    monkeypatch.delenv("NO_COLOR", raising=False)
    color_output = io.StringIO()
    _render_vm_ha_status(
        Console(
            file=color_output,
            color_system="standard",
            force_terminal=True,
            width=240,
        ),
        maintenance,
    )
    rendered_color = color_output.getvalue()
    assert "\x1b[31mmaintenance\x1b[0m" in rendered_color
    assert "\x1b[31mdisabled" in rendered_color
    assert "\x1b[31mverified" not in rendered_color


def test_vpn_gateway_status_table_has_exact_columns_and_folds_complete_tunnel_name() -> None:
    table = _vpn_gateway_status_table()
    assert [column.header for column in table.columns] == [
        "Tunnel",
        "Configured Role",
        "Gateway VM",
        "IPsec",
        "BGP",
        "Peer IP",
        "Encryption",
        "Uptime",
    ]
    assert table.columns[0].overflow == "fold"
    tunnel_name = "tunnel-" + "x" * 57
    table.add_row(
        tunnel_name,
        "active",
        "gateway-0",
        "Established",
        "Established",
        "192.0.2.1",
        "AES_GCM",
        "1m",
    )
    output = io.StringIO()
    Console(file=output, color_system=None, width=100).print(table)
    first_column_fragments = [
        line.split("│")[1].strip()
        for line in output.getvalue().splitlines()
        if line.startswith("│") and line.split("│")[1].strip() != "Tunnel"
    ]
    assert "…" not in "".join(first_column_fragments)
    assert "".join(first_column_fragments) == tunnel_name


def test_service_probe_recovery_suppresses_only_its_buffered_transient_detail() -> None:
    rows = {"gateway-1": {"frr": "[red]error[/red]"}}
    details = {("gateway-1", "frr"): "transient startup output"}

    assert not _mark_service_probe_recovered(
        service_rows_by_host=rows,
        failed_service_details=details,
        hostname="gateway-1",
        service_name="frr",
        returncode=1,
        stdout="inactive\n",
    )
    assert rows["gateway-1"]["frr"] == "[red]error[/red]"
    assert details == {("gateway-1", "frr"): "transient startup output"}

    assert _mark_service_probe_recovered(
        service_rows_by_host=rows,
        failed_service_details=details,
        hostname="gateway-1",
        service_name="frr",
        returncode=0,
        stdout="active\n",
    )
    assert rows["gateway-1"]["frr"] == "[green]active[/green]"
    assert details == {}


def test_gateway_uptime_is_mode_neutral_and_prefers_bgp_session_evidence() -> None:
    assert (
        _gateway_tunnel_uptime(
            bgp_peer_ip=None,
            bgp_uptime={},
            ipsec_uptime="0:05:19:40",
        )
        == "0:05:19:40"
    )
    assert (
        _gateway_tunnel_uptime(
            bgp_peer_ip="169.254.0.2",
            bgp_uptime={"169.254.0.2": "1d02h03m"},
            ipsec_uptime="0:05:19:40",
        )
        == "1d02h03m"
    )
    assert (
        _gateway_tunnel_uptime(
            bgp_peer_ip="169.254.0.2",
            bgp_uptime={},
            ipsec_uptime="0:05:19:40",
        )
        == "0:05:19:40"
    )


@pytest.mark.parametrize(
    "token",
    ["never", "n/a", "unknown", "idle", "malformed", "1hgarbage"],
)
def test_unavailable_bgp_uptime_preserves_ipsec_fallback(token: str) -> None:
    parsed = _parse_bgp_uptime(token)

    assert parsed is None
    assert (
        _gateway_tunnel_uptime(
            bgp_peer_ip="169.254.0.2",
            bgp_uptime={} if parsed is None else {"169.254.0.2": parsed},
            ipsec_uptime="0:05:19:40",
        )
        == "0:05:19:40"
    )


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("93784", "1:02:03:04"),
        ("26:03:04", "1:02:03:04"),
        ("1d2h3m4s", "1:02:03:04"),
    ],
)
def test_bgp_uptime_normalizes_supported_frr_formats(token: str, expected: str) -> None:
    assert _parse_bgp_uptime(token) == expected


def test_status_preflight_accepts_one_present_vm_ha_member(
    tmp_path: Path,
    capsys,
) -> None:
    class StatusCollectionReached(RuntimeError):
        pass

    config_path = tmp_path / "gateway.vm-ha.config.yaml"
    plan = _gateway_discovery_plan(
        "nebius-vpn-gw-0",
        "nebius-vpn-gw-1",
        vm_ha=object(),
    )
    manager = _ContextManagedNamespace(
        _get_client=cloud_client,
        get_vm_public_ip=Mock(side_effect=StatusCollectionReached),
    )
    service = Mock()
    service.list.return_value.wait.return_value = SimpleNamespace(items=[], next_page_token="")
    service.get_by_name.side_effect = [
        SimpleNamespace(wait=Mock(side_effect=_gateway_discovery_error(StatusCode.NOT_FOUND))),
        _configured_gateway_response("nebius-vpn-gw-1"),
    ]

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch(
            "nebius_vpngw.cli._load_config_with_region_override",
            return_value={"project_id": "project-test"},
        ),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value=None),
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(StatusCollectionReached),
    ):
        status(local_config_file=config_path, project_id=None, region=None)

    output = capsys.readouterr().out
    assert "Collecting gateway VM status..." in output
    service.list.assert_called_once()


def test_status_preflight_preserves_all_absent_success_exit(
    tmp_path: Path,
    capsys,
) -> None:
    config_path = tmp_path / "gateway.config.yaml"
    plan = _gateway_discovery_plan("nebius-vpn-gw-0", "nebius-vpn-gw-1")
    manager = _ContextManagedNamespace(_get_client=cloud_client)
    service = Mock()
    service.list.return_value.wait.return_value = SimpleNamespace(items=[], next_page_token="")
    service.get_by_name.side_effect = [
        SimpleNamespace(wait=Mock(side_effect=_gateway_discovery_error(StatusCode.NOT_FOUND))),
        SimpleNamespace(wait=Mock(side_effect=_gateway_discovery_error(StatusCode.NOT_FOUND))),
    ]

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch(
            "nebius_vpngw.cli._load_config_with_region_override",
            return_value={"project_id": "project-test"},
        ),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value=None),
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(typer.Exit) as raised,
    ):
        status(local_config_file=config_path, project_id=None, region=None)

    output = capsys.readouterr().out
    assert raised.value.exit_code == 0
    assert "No configured gateway VMs found." in output
    assert "nebius-vpngw apply" in output


def test_status_preflight_sanitizes_query_failure(tmp_path: Path, capsys) -> None:
    config_path = tmp_path / "gateway.config.yaml"
    plan = _gateway_discovery_plan("nebius-vpn-gw-0")
    manager = _ContextManagedNamespace(_get_client=cloud_client)
    service = Mock()
    service.get_by_name.return_value = SimpleNamespace(
        wait=Mock(side_effect=RuntimeError("PRIVATE_PROVIDER_DETAIL"))
    )

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch(
            "nebius_vpngw.cli._load_config_with_region_override",
            return_value={"project_id": "project-test"},
        ),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value=None),
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
        patch(
            "nebius.api.nebius.compute.v1.InstanceServiceClient",
            return_value=service,
        ),
        pytest.raises(typer.Exit) as raised,
    ):
        status(local_config_file=config_path, project_id=None, region=None)

    output = capsys.readouterr().out
    assert raised.value.exit_code == 1
    assert "Unable to query configured gateway VMs." in output
    assert "PRIVATE_PROVIDER_DETAIL" not in output
    assert "Traceback" not in output


def test_status_zero_sa_rows_preserve_all_configured_tunnel_identity() -> None:
    table = _vpn_gateway_status_table()

    _add_configured_no_active_tunnel_rows(
        table,
        "gateway-0",
        {
            "gateway-0": {
                "tunnel-active": "active",
                "tunnel-passive": "passive",
                "tunnel-disabled": "disable",
            }
        },
        {
            "gateway-0": {
                "tunnel-active": "192.0.2.10",
                "tunnel-passive": "192.0.2.11",
                "tunnel-disabled": "192.0.2.12",
            }
        },
    )

    rows = list(zip(*(column._cells for column in table.columns), strict=True))
    assert [[str(cell) for cell in row] for row in rows] == [
        [
            "tunnel-active",
            "[green]active[/green]",
            "gateway-0",
            "[yellow]NONE[/yellow]",
            "-",
            "192.0.2.10",
            "-",
            "-",
        ],
        [
            "tunnel-passive",
            "[yellow]passive[/yellow]",
            "gateway-0",
            "[yellow]NONE[/yellow]",
            "-",
            "192.0.2.11",
            "-",
            "-",
        ],
        [
            "tunnel-disabled",
            "[red]disabled[/red]",
            "gateway-0",
            "[yellow]NONE[/yellow]",
            "-",
            "192.0.2.12",
            "-",
            "-",
        ],
    ]


def test_status_zero_sa_rows_distinguish_a_vm_without_configured_tunnels() -> None:
    table = _vpn_gateway_status_table()

    _add_configured_no_active_tunnel_rows(table, "gateway-0", {}, {})

    rows = list(zip(*(column._cells for column in table.columns), strict=True))
    assert [[str(cell) for cell in row] for row in rows] == [
        [
            "No configured tunnels",
            "-",
            "gateway-0",
            "[yellow]NONE[/yellow]",
            "-",
            "-",
            "-",
            "-",
        ]
    ]


@pytest.mark.parametrize(
    ("remote_command", "output", "expected"),
    (
        ("sudo swanctl --list-sas", "", False),
        ("sudo swanctl --list-sas", "no active SAs\n", False),
        ("sudo swanctl --list-sas", "tunnel-a: malformed\n", False),
        (
            "sudo swanctl --list-sas",
            "tunnel-a: #1, CONNECTING, IKEv2\n",
            False,
        ),
        (
            "sudo swanctl --list-sas",
            "tunnel-a: #1, ESTABLISHED, IKEv2\n",
            False,
        ),
        (
            "sudo ipsec statusall",
            "tunnel-a[1]: ESTABLISHED 8 minutes ago, 10.0.0.1[10.0.0.1]...192.0.2.10[192.0.2.10]\n",
            False,
        ),
        ("sudo ipsec statusall", "Security Associations (0 up, 0 connecting):\nnone\n", False),
    ),
)
def test_status_retry_clears_stale_error_only_with_established_sa_evidence(
    remote_command: str,
    output: str,
    expected: bool,
) -> None:
    assert _tunnel_probe_retry_has_established_sa(["ssh", remote_command], output) is expected


@pytest.mark.parametrize("preferred_swanctl", (True, False))
def test_status_partial_runtime_observation_keeps_every_configured_tunnel(
    tmp_path: Path,
    preferred_swanctl: bool,
) -> None:
    config_path = tmp_path / "gateway.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    instance = SimpleNamespace(hostname="gateway-0", external_ip="192.0.2.100")
    plan = SimpleNamespace(
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-test1"),
        vm_ha=None,
        iter_instance_configs=lambda: (instance,),
    )
    local_cfg = {
        "defaults": {"routing": {"mode": "static"}},
        "gateway_group": {"routing_mode": "static", "vm_spec": {}},
        "connections": [
            {
                "name": "peer-a",
                "routing_mode": "static",
                "tunnels": [
                    {
                        "name": "tunnel-active",
                        "gateway_instance_index": 0,
                        "remote_public_ip": "192.0.2.10",
                        "ha_role": "active",
                    },
                    {
                        "name": "tunnel-passive",
                        "gateway_instance_index": 0,
                        "remote_public_ip": "192.0.2.11",
                        "ha_role": "passive",
                    },
                ],
            }
        ],
    }
    instance.config_yaml = yaml.safe_dump(local_cfg)
    table = _vpn_gateway_status_table()
    commands: list[str] = []

    def run_command(command: list[str], **_kwargs: t.Any) -> SimpleNamespace:
        remote_command = str(command[-1])
        commands.append(remote_command)
        if "<vici-probe>" in remote_command:
            from tests.unit.test_ipsec_observation import event

            from nebius_vpngw.ipsec_observation import Inventory

            rows = [
                event(name="tunnel-active"),
                {"runtime-only": {"uniqueid": "2", "state": "CONNECTING"}},
            ]
            if preferred_swanctl:
                rows.append(event(name="tunnel-active", state="DELETING", uid="3"))
            return SimpleNamespace(
                returncode=0, stdout=Inventory.from_events(rows).json(), stderr=""
            )
        if "systemctl is-active" in remote_command or "pgrep -x charon" in remote_command:
            return SimpleNamespace(returncode=0, stdout="active\n", stderr="")
        if "table_220_rule" in remote_command:
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps(
                    {
                        "table_220": False,
                        "broad_apipa": False,
                        "orphaned_count": 0,
                        "status": "healthy",
                    }
                ),
                stderr="",
            )
        return SimpleNamespace(returncode=1, stdout="", stderr="unexpected command")

    manager = _ContextManagedNamespace(
        _get_client=lambda: None,
        get_vm_public_ip=lambda _hostname: "192.0.2.100",
    )
    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value=None),
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
        patch("nebius_vpngw.cli._vpn_gateway_status_table", return_value=table),
        patch("subprocess.run", side_effect=run_command),
        patch("subprocess.Popen", side_effect=AssertionError("unexpected external process")),
        patch("nebius_vpngw.packet_health.collect_gateways", return_value={}) as packet_probe,
    ):
        status(local_config_file=config_path, project_id=None, region=None)

    packet_probe.assert_called_once()
    assert packet_probe.call_args.args[0]["gateway-0"][1] == {
        "tunnel-active": None,
        "tunnel-passive": None,
    }
    rows = [
        [str(cell) for cell in row]
        for row in zip(*(column._cells for column in table.columns), strict=True)
    ]
    assert all(len(row) == 8 for row in rows)
    assert [row[0] for row in rows] == [
        "tunnel-active",
        "tunnel-passive",
        "runtime-only",
    ]
    assert rows[0][1:4] == [
        "[green]active[/green]",
        "gateway-0",
        "[green]Established[/green]",
    ]
    assert rows[1] == [
        "tunnel-passive",
        "[yellow]passive[/yellow]",
        "gateway-0",
        "[yellow]NONE[/yellow]",
        "-",
        "192.0.2.11",
        "-",
        "-",
    ]
    assert rows[2][1:4] == ["-", "gateway-0", "[yellow]Connecting[/yellow]"]
    assert not any(
        "ipsec statusall" in command or "swanctl --list-sas" in command for command in commands
    )


@pytest.mark.parametrize(
    ("broad_route", "expected_cell", "expected_overall", "note"),
    (
        (
            "169.254.0.0/16 via 169.254.169.1 dev eth0 proto dhcp src 10.0.0.2 metric 100 \n",
            "EXISTS",
            "Issues Found",
            False,
        ),
        ("169.254.0.0/16 dev eth0 scope link \n", "EXISTS", "Issues Found", False),
        ("", "OK", "Healthy", False),
    ),
)
def test_status_routing_health_keeps_unproven_broad_apipa_as_error(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    broad_route: str,
    expected_cell: str,
    expected_overall: str,
    note: bool,
) -> None:
    """Protocol alone proves neither harmlessness nor eligible cleanup authority."""

    config_path = tmp_path / "gateway.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    instance = SimpleNamespace(hostname="gateway-0", external_ip="192.0.2.100")
    plan = SimpleNamespace(
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-test1"),
        vm_ha=None,
        iter_instance_configs=lambda: (instance,),
    )
    local_cfg = {
        "defaults": {"routing": {"mode": "static"}},
        "gateway_group": {"routing_mode": "static", "vm_spec": {}},
        "connections": [],
    }
    instance.config_yaml = yaml.safe_dump(local_cfg)
    native = {
        ("ip", "rule", "show"): "0:\tfrom all lookup local\n32766:\tfrom all lookup main\n",
        ("ip", "-j", "-4", "route", "show", "table", "all"): "[]",
        ("ip", "route", "show", "169.254.0.0/16"): broad_route,
        ("ip", "route", "show"): "",
    }

    def run_command(command: list[str], **_kwargs: t.Any) -> SimpleNamespace:
        if command[0] == "ip":  # the routing-health probe, executed below
            return SimpleNamespace(returncode=0, stdout=native[tuple(command)], stderr="")
        remote_command = str(command[-1])
        if "table_220_rule" in remote_command:
            source = remote_command.split('python3 -c "', 1)[1].rsplit('"', 1)[0]
            output = io.StringIO()
            with redirect_stdout(output):
                exec(compile(source, "routing-health-probe", "exec"), {})
            return SimpleNamespace(returncode=0, stdout=output.getvalue(), stderr="")
        if "systemctl is-active" in remote_command or "pgrep -x charon" in remote_command:
            return SimpleNamespace(returncode=0, stdout="active\n", stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="unexpected command")

    manager = _ContextManagedNamespace(
        _get_client=lambda: None,
        get_vm_public_ip=lambda _hostname: "192.0.2.100",
    )
    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value=None),
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
        patch(
            "nebius_vpngw.cli._vpn_gateway_status_table", return_value=_vpn_gateway_status_table()
        ),
        patch("subprocess.run", side_effect=run_command),
        patch("subprocess.Popen", side_effect=AssertionError("unexpected external process")),
        patch("nebius_vpngw.packet_health.collect_gateways", return_value={}),
    ):
        status(local_config_file=config_path, project_id=None, region=None)

    output = unstyle(capsys.readouterr().out)
    row = next(line for line in output.splitlines() if "gateway-0" in line and "routes" in line)
    assert [cell.strip() for cell in row.strip("│ ").split("│")][2:] == [
        expected_cell,
        "0 routes",
        expected_overall,
    ]
    assert ("re-adds 169.254.0.0/16 at each lease" in output) is note


def test_status_skips_all_vm_ha_work_for_non_ha_plan(tmp_path: Path) -> None:
    config_path = tmp_path / "gateway.config.yaml"
    plan = SimpleNamespace(
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-test1"),
        vm_ha=None,
        iter_instance_configs=lambda: (),
    )
    manager = _ContextManagedNamespace(_get_client=lambda: None)

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch(
            "nebius_vpngw.cli.load_local_config",
            return_value={
                "gateway": {},
                "gateway_group": {},
            },
        ),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value=None),
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
        patch("nebius_vpngw.cli.VMHALifecycleStore") as lifecycle_store,
        patch("nebius_vpngw.cli._fetch_vm_ha_agent_status") as fetch_status,
        patch("nebius_vpngw.cli._render_vm_ha_status") as render_status,
    ):
        status(local_config_file=config_path, project_id=None, region=None)

    lifecycle_store.assert_not_called()
    fetch_status.assert_not_called()
    render_status.assert_not_called()


def test_status_loads_real_config_without_resolving_unused_psk(
    tmp_path: Path,
    sample_config: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    variable = "STATUS_COMMAND_UNUSED_PSK"
    monkeypatch.delenv(variable, raising=False)
    sample_config["connections"][0]["tunnels"][0]["psk"] = f"${{{variable}}}"
    config_path = tmp_path / "gateway.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")
    plan = SimpleNamespace(
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-test1"),
        vm_ha=None,
        iter_instance_configs=lambda: (),
    )
    manager = _ContextManagedNamespace(_get_client=lambda: None)
    loaded_configs: list[dict[str, t.Any]] = []

    def merge(config: dict[str, t.Any], peer_files: list[Path]) -> SimpleNamespace:
        assert peer_files == []
        loaded_configs.append(config)
        return plan

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.merge_with_peer_configs", side_effect=merge),
        patch("nebius_vpngw.cli._ensure_authentication", return_value=None),
        patch("nebius_vpngw.cli.VMManager", return_value=manager),
    ):
        status(local_config_file=config_path, project_id=None, region=None)

    assert loaded_configs[0]["connections"][0]["tunnels"][0]["psk"] == f"${{{variable}}}"


def test_status_passes_one_explicit_region_to_plan_and_manager(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    sample_config["region_id"] = "eu-east1"
    sample_config["gateway_group"]["region"] = "eu-west1"
    config_path = tmp_path / "status-region.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")
    plan = SimpleNamespace(
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-north1"),
        vm_ha=None,
        iter_instance_configs=lambda: (),
    )
    manager_kwargs: list[dict[str, t.Any]] = []

    def merge(config: dict[str, t.Any], peer_files: list[Path]) -> SimpleNamespace:
        assert peer_files == []
        assert config["region_id"] == "eu-north1"
        assert config["gateway_group"]["region"] == "eu-north1"
        return plan

    def manager_factory(*_args, **kwargs):
        manager_kwargs.append(kwargs)
        return _ContextManagedNamespace(_get_client=lambda: None)

    with (
        patch("nebius_vpngw.cli.merge_with_peer_configs", side_effect=merge),
        patch("nebius_vpngw.cli._ensure_authentication", return_value=None),
        patch("nebius_vpngw.cli.VMManager", side_effect=manager_factory),
    ):
        status(local_config_file=config_path, project_id=None, region="eu-north1")

    assert manager_kwargs[0]["region"] == "eu-north1"
    assert manager_kwargs[0]["region_id"] == "eu-north1"
    persisted = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert persisted["region_id"] == "eu-east1"
    assert persisted["gateway_group"]["region"] == "eu-west1"


def test_destroy_passes_one_explicit_region_without_persisting_it(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    sample_config["region_id"] = "eu-east1"
    sample_config["gateway_group"]["region"] = "eu-west1"
    config_path = tmp_path / "destroy-region.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")
    manager_kwargs: list[dict[str, t.Any]] = []

    class FakeVMManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            manager_kwargs.append(kwargs)

    with (
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch("nebius_vpngw.cli.VMManager", FakeVMManager),
    ):
        result = CliRunner().invoke(
            app,
            [
                "destroy",
                "--local-config-file",
                str(config_path),
                "--region",
                "eu-north1",
            ],
            input="n\n",
        )

    assert result.exit_code == 0, result.output
    assert manager_kwargs[0]["region"] == "eu-north1"
    assert manager_kwargs[0]["region_id"] == "eu-north1"
    persisted = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    assert persisted["region_id"] == "eu-east1"
    assert persisted["gateway_group"]["region"] == "eu-west1"


def test_destroy_yes_executes_verified_coordinator_without_prompt(
    tmp_path: Path,
    sample_config: dict,
) -> None:
    config_path = tmp_path / "destroy-yes.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")

    with (
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch(
            "nebius_vpngw.cli.VMManager",
            side_effect=lambda *_args, **_kwargs: _ContextManagedFake(),
        ),
        patch(
            "nebius_vpngw.cli.execute_destroy",
            return_value=SimpleNamespace(
                already_absent=False,
                deleted_compute=1,
                deleted_disks=1,
                deleted_routes=1,
                deleted_allocations=1,
            ),
        ) as execute,
    ):
        result = CliRunner().invoke(
            app,
            [
                "destroy",
                "--local-config-file",
                str(config_path),
                "--yes",
            ],
        )

    assert result.exit_code == 0, result.output
    assert "Proceed with destruction?" not in result.output
    assert "Destroy completed and verified successfully" in result.output
    execute.assert_called_once()


@pytest.mark.parametrize("pending", [False, True])
def test_destroy_sanitizes_unexpected_provider_failure(
    tmp_path: Path,
    sample_config: dict,
    pending: bool,
) -> None:
    from nebius_vpngw.deploy.destroy import DestroyFailure

    config_path = tmp_path / "destroy-failure.config.yaml"
    config_path.write_text(yaml.safe_dump(sample_config, sort_keys=False), encoding="utf-8")

    with (
        patch("nebius_vpngw.cli._ensure_authentication", return_value="token"),
        patch(
            "nebius_vpngw.cli.VMManager",
            side_effect=lambda *_args, **_kwargs: _ContextManagedFake(),
        ),
        patch(
            "nebius_vpngw.cli.execute_destroy",
            side_effect=(
                DestroyFailure("destroy-replacement-pending", "provider detail must not escape")
                if pending
                else Exception("provider detail must not escape")
            ),
        ),
    ):
        result = CliRunner().invoke(
            app,
            [
                "destroy",
                "--local-config-file",
                str(config_path),
                "--yes",
            ],
        )

    assert result.exit_code == 1
    assert "Destroy failed safely" in result.output
    if pending:
        assert "Reason: destroy-replacement-pending" in result.output
        assert "--resume-replacement" in result.output
        assert "rerun this exact destroy command" not in result.output
    else:
        assert "Reason: destroy-operation-failed" in result.output
        assert "rerun this exact destroy command" in result.output
    assert "provider detail must not escape" not in result.output
    assert "Traceback" not in result.output


@pytest.mark.parametrize(
    ("missing_pin", "cloud_missing", "expected_overall", "expected_fetches"),
    (
        (None, False, "HEALTHY", 4),
        ("nebius-vpn-gw-1", False, "DEGRADED", 2),
        (None, True, "BLOCKED", 2),
    ),
)
def test_status_collects_read_only_vm_ha_evidence_and_renders_one_view(
    tmp_path: Path,
    missing_pin: str | None,
    cloud_missing: bool,
    expected_overall: str,
    expected_fetches: int,
) -> None:
    config_path = tmp_path / "gateway.config.yaml"
    target = {
        "network_id": "network-1",
        "project_id": "project-test",
        "route_table_id": "route-table-1",
        "workload_subnet_id": "subnet-workload",
    }
    lifecycle = replace(
        _lifecycle_state(),
        route_targets=(json.dumps(target, sort_keys=True, separators=(",", ":")),),
    )
    digests = SimpleNamespace(
        configuration="a" * 64,
        static_routes="b" * 64,
        bgp_policy="c" * 64,
    )
    configs = (
        SimpleNamespace(
            hostname="nebius-vpn-gw-0",
            external_ip=None,
            config_yaml=yaml.safe_dump({"vm_ha": {"cluster_id": "cluster"}}),
            vm_ha_node=SimpleNamespace(node_id="node-active", role=SimpleNamespace(value="active")),
            vm_ha_generation=SimpleNamespace(generation_id="a" * 64, digests=digests),
        ),
        SimpleNamespace(
            hostname="nebius-vpn-gw-1",
            external_ip="192.0.2.11" if cloud_missing else None,
            config_yaml=yaml.safe_dump({"vm_ha": {"cluster_id": "cluster"}}),
            vm_ha_node=SimpleNamespace(
                node_id="node-passive", role=SimpleNamespace(value="passive")
            ),
            vm_ha_generation=SimpleNamespace(generation_id="a" * 64, digests=digests),
        ),
    )
    gateway_group = SimpleNamespace(
        security_group_ids=(), name="nebius-vpn-gw", region="eu-test1", vm_ha=object()
    )
    plan = SimpleNamespace(
        gateway_group=gateway_group,
        vm_ha=object(),
        iter_instance_configs=lambda: configs,
    )
    observation = {
        "members": [
            {
                "aliases": ["shared-private"],
                "compute_id": "compute-0",
                "instance_name": "nebius-vpn-gw-0",
                "network_interface_name": "eth0",
                "present": True,
                "state": "running",
            },
            {
                "instance_name": "nebius-vpn-gw-1",
                "present": not cloud_missing,
                **(
                    {}
                    if cloud_missing
                    else {
                        "aliases": [],
                        "compute_id": "compute-1",
                        "network_interface_name": "eth0",
                        "state": "running",
                    }
                ),
            },
        ],
        "route_targets": [target],
        "routes": [
            {
                "allocation_id": "shared-private",
                "authority_labels": NebiusSDKRouteBackend._authority_labels(
                    cluster_id=lifecycle.cluster_id,
                    allocation_id=lifecycle.allocation_id,
                    route_target=VMHARouteTarget.model_validate(target),
                    route_kind="bgp",
                ),
                "name": "vpngw-ha-fixture",
                "prefix": "10.0.0.0/8",
                "route_table_id": "route-table-1",
            }
        ],
        "shared_allocation": {
            "allocation_id": "shared-private",
            "owner": {
                "compute_id": "compute-0",
                "network_interface_name": "eth0",
            },
            "present": True,
        },
    }
    observation_calls: list[tuple[object, list[str]]] = []

    class ReadOnlyManager(_ContextManagedFake):
        def _get_client(self) -> None:
            return None

        def get_vm_public_ip(self, hostname: str) -> str | None:
            if cloud_missing and hostname == "nebius-vpn-gw-1":
                return None
            return {
                "nebius-vpn-gw-0": "192.0.2.10",
                "nebius-vpn-gw-1": "192.0.2.11",
            }[hostname]

        def observe_vm_ha_migration_state(
            self, spec: object, prefixes: list[str], **_kwargs: object
        ) -> dict[str, object]:
            observation_calls.append((spec, prefixes))
            return observation

    records = {
        "nebius-vpn-gw-0": {
            **_vm_ha_view_record(
                "node-active",
                "node-active",
                owner=True,
                rearm_phase="running",
            ),
            "schema": "nebius-vpngw/vm-ha-status-v1",
            "cluster_id": "cluster",
            "configured_role": "active",
            "generation_id": "a" * 64,
            "digests": {
                "configuration": "a" * 64,
                "static_routes": "b" * 64,
                "bgp_policy": "c" * 64,
            },
            "allocation_id": "shared-private",
            "route_runtime_id": "route-runtime",
        },
        "nebius-vpn-gw-1": {
            **_vm_ha_view_record("node-passive", "node-active", owner=False, standby_ready=True),
            "schema": "nebius-vpngw/vm-ha-status-v1",
            "cluster_id": "cluster",
            "configured_role": "passive",
            "generation_id": "a" * 64,
            "digests": {
                "configuration": "a" * 64,
                "static_routes": "b" * 64,
                "bgp_policy": "c" * 64,
            },
            "allocation_id": "shared-private",
            "route_runtime_id": "route-runtime",
        },
    }
    rendered: list[t.Any] = []
    policies = {
        "nebius-vpn-gw-0": object(),
        "nebius-vpn-gw-1": object(),
    }

    def require_member_policy(host_pairs, *, enrollment_hosts, trust_scope):
        pairs = tuple(host_pairs)
        assert len(pairs) == 1
        assert enrollment_hosts == set()
        assert trust_scope.project_id == "project-test"
        if pairs[0][0] == missing_pin:
            raise ValueError("missing exact pin")
        return policies[pairs[0][0]]

    with (
        patch.dict(
            os.environ,
            {"VPNGW_SSH_KNOWN_HOSTS_FILE": str(tmp_path / "known_hosts")},
        ),
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch(
            "nebius_vpngw.cli.load_local_config",
            return_value={
                "project_id": "project-test",
                "gateway": {
                    "local_prefixes": ["10.0.0.0/8"],
                },
                "gateway_group": {
                    "vm_spec": {
                        "ssh_username": "operator",
                        "ssh_private_key_path": str(tmp_path / "id_ed25519"),
                    }
                },
                "connections": [],
            },
        ),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value=None),
        patch("nebius_vpngw.cli.VMManager", return_value=ReadOnlyManager()),
        patch(
            "nebius_vpngw.cli.VMHALifecycleStore",
            return_value=SimpleNamespace(read=lambda **_kwargs: lifecycle),
        ),
        patch(
            "nebius_vpngw.cli.require_vm_ha_ssh_policy",
            side_effect=require_member_policy,
        ) as require_policy,
        patch("nebius_vpngw.cli._build_ssh_base_cmd", return_value=["ssh"]) as build_ssh,
        patch(
            "nebius_vpngw.cli._fetch_vm_ha_agent_status",
            side_effect=lambda **kwargs: records[kwargs["hostname"]],
        ) as fetch_status,
        patch(
            "nebius_vpngw.cli._render_vm_ha_status",
            side_effect=lambda _console, view: rendered.append(view),
        ),
        patch(
            "subprocess.run",
            return_value=SimpleNamespace(returncode=1, stdout="", stderr=""),
        ) as run_command,
    ):
        status(local_config_file=config_path, project_id=None, region=None)

    assert observation_calls == [
        (gateway_group, ["10.0.0.0/8"]),
        (gateway_group, ["10.0.0.0/8"]),
    ]
    assert require_policy.call_count == 2
    assert build_ssh.call_count > 0
    available_policies = {
        hostname: policy for hostname, policy in policies.items() if hostname != missing_pin
    }
    probed_policies = {
        hostname: policy
        for hostname, policy in available_policies.items()
        if not cloud_missing or hostname != "nebius-vpn-gw-1"
    }
    assert {
        (call.kwargs["hostname"], call.kwargs["ssh_policy"]) for call in build_ssh.call_args_list
    } == set(available_policies.items())
    assert fetch_status.call_count == expected_fetches
    assert {
        (
            call.kwargs["hostname"],
            call.kwargs["username"],
            call.kwargs["key_path"],
            call.kwargs["ssh_policy"],
        )
        for call in fetch_status.call_args_list
    } == {
        (
            hostname,
            "operator",
            tmp_path / "id_ed25519",
            policy,
        )
        for hostname, policy in probed_policies.items()
    }
    assert len(rendered) == 1
    assert rendered[0].overall == expected_overall
    assert len(rendered[0].member_rows) == 2
    assert any(
        call.args
        and isinstance(call.args[0], list)
        and isinstance(call.args[0][-1], str)
        and "table_220_rule" in call.args[0][-1]
        and "'table', 'all'" in call.args[0][-1]
        and "table_220_routes" in call.args[0][-1]
        and "('220', 'ipsec')" in call.args[0][-1]
        and "'table', '220'" not in call.args[0][-1]
        and "tokens[index + 1] == '220'" in call.args[0][-1]
        and "startswith('220:')" not in call.args[0][-1]
        and "table_220_error" in call.args[0][-1]
        and "broad_apipa_error" in call.args[0][-1]
        for call in run_command.call_args_list
    )
    if missing_pin is not None:
        missing_row = next(row for row in rendered[0].member_rows if row[0] == missing_pin)
        assert missing_row[2:] == ("unknown", "unknown")
    if cloud_missing:
        missing_row = next(row for row in rendered[0].member_rows if row[0] == "nebius-vpn-gw-1")
        assert missing_row[2:] == ("unknown", "unknown")


def test_vm_ha_status_view_degrades_hygiene_and_recommends_periodic_repair() -> None:
    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        _vm_ha_view_members(
            standby_ready=False,
            standby_state="degraded",
            standby_reasons=[
                "routing-hygiene-not-ready",
                "routing-hygiene-not-ready",
            ],
        ),
        rearm_command="nebius-vpngw apply --local-config-file fixture.yaml",
    )

    assert view.overall == "DEGRADED"
    overall = next(row for row in view.summary_rows if row[0] == "Overall")
    action = next(row for row in view.summary_rows if row[0] == "Action")
    assert overall[2].count("routing-hygiene-not-ready") == 1
    assert action[1] == "wait"
    assert "five-minute routing-maintenance cycle" in action[2]
    assert "supported apply workflow" in action[2]


def test_vm_ha_status_view_distinguishes_transition_block_and_unknown() -> None:
    transitioning_members = list(_vm_ha_view_members())
    owner = dict(transitioning_members[0].record or {})
    owner.update(
        state="ownership-transfer",
        data_plane_mode="blocked",
        promotion_ready=False,
        observed_owner_node_id=None,
        apply_locked=True,
        apply_operation_id="operation-a",
    )
    transitioning_members[0] = replace(transitioning_members[0], record=owner)
    transitioning = _vm_ha_status_view(
        _VMHACloudAuthority(
            "activating",
            "transitioning",
            "nebius-vpn-gw-0",
            "node-active",
            "operation-a",
            ("lifecycle-activating",),
        ),
        (transitioning_members[0], transitioning_members[1]),
        rearm_command="unused",
    )
    assert transitioning.overall == "TRANSITIONING"

    foreign_lock_members = list(_vm_ha_view_members())
    foreign_lock_owner = dict(foreign_lock_members[0].record or {})
    foreign_lock_owner.update(
        apply_locked=True,
        apply_operation_id="foreign-operation",
    )
    foreign_lock_members[0] = replace(foreign_lock_members[0], record=foreign_lock_owner)
    foreign_lock = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (foreign_lock_members[0], foreign_lock_members[1]),
        rearm_command="unused",
    )
    assert foreign_lock.overall == "BLOCKED"

    conflicting_members = list(_vm_ha_view_members())
    conflicting = dict(conflicting_members[1].record or {})
    conflicting.update(
        data_plane_mode="active",
        promotion_ready=True,
        observed_owner_node_id="node-passive",
    )
    conflicting_members[1] = replace(conflicting_members[1], record=conflicting)
    blocked = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (conflicting_members[0], conflicting_members[1]),
        rearm_command="unused",
    )
    assert blocked.overall == "BLOCKED"

    unknown_members = tuple(
        replace(member, condition="unknown", reason="agent-status-unavailable", record=None)
        for member in _vm_ha_view_members()
    )
    unknown = _vm_ha_status_view(
        _VMHACloudAuthority(
            "unknown", "unknown", None, None, None, ("cloud-observation-unavailable",)
        ),
        t.cast(tuple[_VMHAMemberEvidence, _VMHAMemberEvidence], unknown_members),
        rearm_command="unused",
    )
    assert unknown.overall == "UNKNOWN"
    assert tuple(row[1] for row in unknown.member_rows) == ("unknown", "unknown")


def test_vm_ha_status_view_missing_standby_is_degraded_without_raw_error() -> None:
    members = list(_vm_ha_view_members())
    members[1] = replace(
        members[1],
        condition="unknown",
        reason="agent-status-unavailable",
        record=None,
    )
    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )

    assert view.overall == "DEGRADED"
    rendered = repr((view.summary_rows, view.member_rows))
    assert "Traceback" not in rendered
    assert "standby-status-unavailable" in rendered
    assert view.member_rows[1] == ("nebius-vpn-gw-1", "standby", "unknown", "unknown")


def test_vm_ha_status_view_redacts_unknown_remote_reason_values() -> None:
    sentinels = (
        "allocation-abc123",
        "node-deadbeef",
        "operation-feedface",
        "/private/status/path",
        "RuntimeError: private endpoint",
    )
    members = list(_vm_ha_view_members())
    standby = dict(members[1].record or {})
    standby.update(
        state="degraded",
        standby_ready=False,
        reasons=[sentinels[0]],
        standby_readiness_reasons=[sentinels[1]],
        rearm_reason=sentinels[2],
        repair={"failure_fingerprint": [sentinels[3], sentinels[4]]},
    )
    members[1] = replace(members[1], record=standby)

    view = _vm_ha_status_view(
        _VMHACloudAuthority("active", "exact", "nebius-vpn-gw-0", "node-active", None, ()),
        (members[0], members[1]),
        rearm_command="unused",
    )
    rendered = repr((view.summary_rows, view.member_rows))

    assert view.overall == "DEGRADED"
    assert "controller-reported-condition" in rendered
    assert all(sentinel not in rendered for sentinel in sentinels)


@pytest.mark.parametrize(
    "reason",
    (
        "automatic-retry-exhausted",
        "compute-start-permanent-failure",
        "compute-start-retry-scheduled",
        "standby-readiness-timeout",
        "standby-auto-healing-recovery-authority-stale-or-foreign",
        "standby-auto-healing-recovery-completion-failed",
        "standby-auto-healing-recovery-consume-failed",
        "standby-auto-healing-recovery-invalid",
        "standby-auto-healing-recovery-policy-changed",
        "standby-auto-healing-recovery-policy-unavailable",
        "standby-restoration-authorization-invalid",
        "standby-restoration-authority-stale-or-foreign",
        "standby-restoration-blocked",
        "standby-restoration-not-committed",
        "standby-restoration-policy-changed",
        "standby-restoration-policy-unavailable",
        "standby-restoration-start-identity-changed",
    ),
)
def test_vm_ha_status_preserves_closed_restoration_reason_codes(reason: str) -> None:
    assert _safe_vm_ha_reason(reason) == reason


def test_vm_ha_status_wait_fails_immediately_on_identity_mismatch() -> None:
    with (
        patch(
            "nebius_vpngw.cli._fetch_vm_ha_agent_status",
            side_effect=_VMHAAgentStatusPermanent("foreign node"),
        ),
        patch("nebius_vpngw.cli.time.sleep") as sleep,
        pytest.raises(ValueError, match="foreign node"),
    ):
        _wait_for_vm_ha_agent_status(predicate=lambda _payload: True, target="fixture")

    sleep.assert_not_called()


def test_vm_ha_status_fetch_rejects_malformed_json_without_retry() -> None:
    with (
        patch("nebius_vpngw.cli._build_ssh_base_cmd", return_value=[]),
        patch(
            "nebius_vpngw.cli.subprocess.run",
            return_value=SimpleNamespace(returncode=0, stdout="{", stderr=""),
        ),
        pytest.raises(_VMHAAgentStatusPermanent, match="malformed status JSON"),
    ):
        _fetch_vm_ha_agent_status(
            target="192.0.2.1",
            hostname="gateway-0",
            username="ubuntu",
            key_path=None,
            ssh_policy=object(),
            inst_cfg=object(),
        )


def test_vm_ha_status_wait_retries_same_node_staleness_then_succeeds() -> None:
    expected = {"data_plane_mode": "blocked"}
    with (
        patch(
            "nebius_vpngw.cli._fetch_vm_ha_agent_status",
            side_effect=[
                _VMHAAgentStatusStale("previous generation"),
                expected,
            ],
        ) as fetch,
        patch("nebius_vpngw.cli.time.sleep") as sleep,
    ):
        assert (
            _wait_for_vm_ha_agent_status(
                predicate=lambda payload: payload is expected,
                target="fixture",
            )
            is expected
        )

    assert fetch.call_count == 2
    sleep.assert_called_once()


def test_vm_ha_status_wait_timeout_retains_last_stale_diagnostic() -> None:
    with (
        patch(
            "nebius_vpngw.cli._fetch_vm_ha_agent_status",
            side_effect=_VMHAAgentStatusStale("expected apply lock is not visible"),
        ),
        patch("nebius_vpngw.cli.time.monotonic", side_effect=[0.0, 0.0, 2.0]),
        patch("nebius_vpngw.cli.time.sleep"),
        pytest.raises(
            RuntimeError,
            match="predicate=status-observation-stale",
        ),
    ):
        _wait_for_vm_ha_agent_status(
            predicate=lambda _payload: True,
            timeout_seconds=1.0,
            target="fixture",
        )


@pytest.mark.parametrize("late_success", [False, True])
def test_vm_ha_status_wait_bounds_fetch_and_rejects_late_success(late_success: bool) -> None:
    elapsed = [0.0]
    fetch_timeouts = []

    def fetch(**kwargs):
        fetch_timeouts.append(kwargs.get("timeout_seconds"))
        elapsed[0] = 1.1 if late_success else 0.75
        return {"ready": late_success}

    def sleep(seconds):
        elapsed[0] += seconds

    with (
        patch("nebius_vpngw.cli._fetch_vm_ha_agent_status", side_effect=fetch),
        patch("nebius_vpngw.cli.time.monotonic", side_effect=lambda: elapsed[0]),
        patch("nebius_vpngw.cli.time.sleep", side_effect=sleep),
        pytest.raises(RuntimeError, match="status verification failed"),
    ):
        _wait_for_vm_ha_agent_status(
            predicate=lambda payload: payload["ready"],
            timeout_seconds=1.0,
            poll_seconds=2.0,
            target="fixture",
        )

    assert fetch_timeouts == [1.0]
    assert elapsed[0] == pytest.approx(1.1 if late_success else 1.0)


def test_vm_ha_service_account_requires_reviewed_current_project_role(monkeypatch) -> None:
    observed: dict[str, object] = {}

    def fake_ensure(*args, **kwargs):
        observed["roles"] = kwargs["role_ids"]
        observed["strict"] = kwargs["strict_role_grants"]
        return "token"

    monkeypatch.setattr(vpngw_sa, "ensure_service_account_and_token", fake_ensure)

    assert (
        vpngw_sa.ensure_vm_ha_service_account_and_token(
            "gateway-ha",
            "tenant",
            "project",
            "region",
            verified_role_ids=("editor",),
        )
        == "token"
    )
    assert observed["roles"] == ("editor",)
    assert observed["strict"] is True

    with pytest.raises(ValueError, match="reviewed allowlist"):
        vpngw_sa.ensure_vm_ha_service_account_and_token(
            "gateway-ha",
            "tenant",
            "project",
            "region",
            verified_role_ids=("roles/editor",),
        )

    with pytest.raises(ValueError, match="reviewed allowlist"):
        vpngw_sa.ensure_vm_ha_service_account_and_token(
            "gateway-ha",
            "tenant",
            "project",
            "region",
            verified_role_ids=("compute.editor", "vpc.editor"),
        )


def test_requested_service_account_never_falls_back_to_ambient_credentials(
    monkeypatch,
) -> None:
    monkeypatch.delenv("NEBIUS_IAM_TOKEN", raising=False)
    monkeypatch.setattr(vpngw_sa, "ensure_service_account_and_token", lambda **kwargs: None)

    with pytest.raises(typer.Exit):
        _requested_apply_service_account_token(
            sa_name="gateway-runtime",
            tenant_id=None,
            project_id="project-test",
            region_id=None,
        )

    assert "NEBIUS_IAM_TOKEN" not in os.environ


def test_apply_authentication_preserves_explicit_ambient_token_provenance(
    monkeypatch,
) -> None:
    monkeypatch.setenv("NEBIUS_IAM_TOKEN", "explicit-operator-token")

    assert _apply_operator_auth_token() == "explicit-operator-token"
    assert os.environ["NEBIUS_IAM_TOKEN"] == "explicit-operator-token"


def test_apply_authentication_uses_renewable_cli_profile_without_exporting_token(
    monkeypatch,
) -> None:
    monkeypatch.delenv("NEBIUS_IAM_TOKEN", raising=False)

    assert _apply_operator_auth_token() is None
    assert "NEBIUS_IAM_TOKEN" not in os.environ


def test_apply_rejects_service_account_override_for_vm_ha(tmp_path: Path) -> None:
    config_path = tmp_path / "vm-ha.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")
    plan = SimpleNamespace(
        vm_ha=object(),
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway-a", region="eu-north1"),
        validate=lambda: None,
        iter_instance_configs=lambda: iter(()),
    )
    with (
        patch(
            "nebius_vpngw.cli.load_local_config",
            return_value={"project_id": "project-a", "gateway_group": {"vm_spec": {}}},
        ),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli.inspect_managed_vm_ha_credentials") as inspect_credentials,
    ):
        result = CliRunner().invoke(
            app,
            ["apply", "--local-config-file", str(config_path), "--sa", "custom-sa"],
        )

    assert result.exit_code == 1
    assert "--sa is supported only" in result.stdout
    assert "ordinary gateways" in result.stdout
    inspect_credentials.assert_not_called()


def test_vm_ha_operator_command_rejects_stale_agent_identity(monkeypatch) -> None:
    generation = SimpleNamespace(generation_id="a" * 64)
    active = SimpleNamespace(
        hostname="gateway-0",
        external_ip="203.0.113.10",
        vm_ha_node=SimpleNamespace(node_id="node-a", role=SimpleNamespace(value="active")),
        vm_ha_generation=generation,
    )
    passive = SimpleNamespace(
        hostname="gateway-1",
        external_ip="203.0.113.11",
        vm_ha_node=SimpleNamespace(node_id="node-b", role=SimpleNamespace(value="passive")),
        vm_ha_generation=generation,
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster-a"),
        iter_instance_configs=lambda: iter([active, passive]),
    )
    local_cfg = {"gateway_group": {"vm_spec": {}}}
    monkeypatch.setattr("nebius_vpngw.cli.load_local_config", lambda _: local_cfg)
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_, **__: None)
    observed_timeout: list[float] = []

    def run(*args, **kwargs):
        observed_timeout.append(kwargs["timeout"])
        return SimpleNamespace(
            returncode=0,
            stderr="",
            stdout=json.dumps(
                {
                    "schema": "nebius-vpngw/vm-ha-status-v1",
                    "cluster_id": "cluster-a",
                    "node_id": "another-node",
                    "configured_role": "passive",
                    "generation_id": "a" * 64,
                }
            ),
        )

    monkeypatch.setattr("nebius_vpngw.cli.subprocess.run", run)

    with pytest.raises(ValueError, match="stale node identity"):
        _run_vm_ha_operator_command(
            local_config_file=Path("config.yaml"),
            agent_flag="--vm-ha-status",
            timeout_seconds=1.25,
        )
    assert len(observed_timeout) == 1
    assert 0 < observed_timeout[0] <= 1.25


def test_vm_ha_operator_command_suppresses_remote_failure_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _manual_failback_plan()
    local_cfg = {"gateway_group": {"vm_spec": {}}}
    sensitive_marker = "remote-sensitive-payload-must-not-escape"
    monkeypatch.setattr("nebius_vpngw.cli.load_local_config", lambda _: local_cfg)
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_, **__: None)
    monkeypatch.setattr(
        "nebius_vpngw.cli.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=1,
            stdout="",
            stderr=f"Traceback: request failed with sensitive={sensitive_marker}",
        ),
    )

    with pytest.raises(RuntimeError) as failure:
        _run_vm_ha_operator_command(
            local_config_file=Path("config.yaml"),
            agent_flag="--vm-ha-status",
        )

    assert str(failure.value) == (
        "VM-HA remote agent action failed; run status and inspect VM-HA service journals"
    )
    assert sensitive_marker not in str(failure.value)
    assert "Traceback" not in str(failure.value)


def _manual_failback_plan() -> SimpleNamespace:
    generation = SimpleNamespace(
        generation_id="a" * 64,
        digests=SimpleNamespace(
            configuration="a" * 64,
            static_routes="b" * 64,
            bgp_policy="c" * 64,
        ),
    )
    active = SimpleNamespace(
        hostname="nebius-vpn-gw-0",
        external_ip="203.0.113.10",
        vm_ha_node=SimpleNamespace(node_id="node-active", role=SimpleNamespace(value="active")),
        vm_ha_generation=generation,
    )
    passive = SimpleNamespace(
        hostname="nebius-vpn-gw-1",
        external_ip="203.0.113.11",
        vm_ha_node=SimpleNamespace(node_id="node-passive", role=SimpleNamespace(value="passive")),
        vm_ha_generation=generation,
    )
    return SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster"),
        gateway_group=SimpleNamespace(
            security_group_ids=(), name="nebius-vpn-gw", region="eu-west1"
        ),
        iter_instance_configs=lambda: iter((active, passive)),
    )


@pytest.mark.parametrize(
    "diagnostic,expected",
    (
        ("Connection timed out during banner exchange", True),
        ("ssh: connect to host 203.0.113.10 port 22: Operation timed out", True),
        ("Connection to 203.0.113.10 port 22 timed out", True),
        (
            "kex_exchange_identification: read: Connection reset by peer\n"
            "Connection reset by 203.0.113.10 port 22",
            True,
        ),
        ("Connection timed out during banner exchange\nPermission denied (publickey).", False),
        ("Host key verification failed.\nConnection to 203.0.113.10 port 22 timed out", False),
        ("Connection closed by 203.0.113.10 port 22\nunknown diagnostic", False),
        ("", False),
        ("remote application timed out", False),
    ),
)
def test_vm_ha_status_transport_classifier_requires_complete_known_diagnostics(
    diagnostic: str,
    expected: bool,
) -> None:
    from nebius_vpngw.cli import _vm_ha_status_transport_failed

    assert _vm_ha_status_transport_failed(255, diagnostic) is expected
    assert not _vm_ha_status_transport_failed(1, diagnostic)


@pytest.mark.parametrize(
    "agent_flag", ("--vm-ha-manual-failover", "--vm-ha-manual-failback", "--vm-ha-rearm-request")
)
def test_vm_ha_mutating_operator_never_raises_retryable_status_failure(
    monkeypatch: pytest.MonkeyPatch,
    agent_flag: str,
) -> None:
    from nebius_vpngw.cli import _VMHAStatusTransportUnavailable

    monkeypatch.setattr("nebius_vpngw.cli.load_local_config", lambda _: {"gateway_group": {}})
    monkeypatch.setattr(
        "nebius_vpngw.cli.merge_with_peer_configs", lambda *_: _manual_failback_plan()
    )
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_, **__: None)
    calls = []

    def run(*args, **kwargs):
        calls.append(args)
        return SimpleNamespace(
            returncode=255, stdout="", stderr="Connection timed out during banner exchange"
        )

    monkeypatch.setattr("nebius_vpngw.cli.subprocess.run", run)
    with pytest.raises(RuntimeError) as failure:
        _run_vm_ha_operator_command(local_config_file=Path("config.yaml"), agent_flag=agent_flag)
    assert not isinstance(failure.value, _VMHAStatusTransportUnavailable)
    assert len(calls) == 1


@pytest.mark.parametrize("second_duration", (1.0, 3.0))
def test_vm_ha_status_members_share_one_deadline_and_reject_late_evidence(
    monkeypatch: pytest.MonkeyPatch,
    second_duration: float,
) -> None:
    from nebius_vpngw.cli import _VMHAStatusTransportUnavailable

    plan = _manual_failback_plan()
    monkeypatch.setattr("nebius_vpngw.cli.load_local_config", lambda _: {"gateway_group": {}})
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_, **__: None)
    clock = [0.0]
    monkeypatch.setattr("nebius_vpngw.cli.time.monotonic", lambda: clock[0])
    timeouts = []

    def run(*args, **kwargs):
        timeouts.append(kwargs["timeout"])
        role = "passive" if len(timeouts) == 1 else "active"
        clock[0] += 8.0 if len(timeouts) == 1 else second_duration
        return SimpleNamespace(
            returncode=0,
            stderr="",
            stdout=json.dumps(
                {
                    "schema": "nebius-vpngw/vm-ha-status-v1",
                    "cluster_id": "cluster",
                    "node_id": f"node-{role}",
                    "configured_role": role,
                    "generation_id": "a" * 64,
                }
            ),
        )

    monkeypatch.setattr("nebius_vpngw.cli.subprocess.run", run)
    if second_duration > 2:
        with pytest.raises(_VMHAStatusTransportUnavailable):
            _run_vm_ha_operator_command(
                local_config_file=Path("config.yaml"),
                agent_flag="--vm-ha-status",
                timeout_seconds=10,
            )
    else:
        records = _run_vm_ha_operator_command(
            local_config_file=Path("config.yaml"), agent_flag="--vm-ha-status", timeout_seconds=10
        )
        assert len(records) == 2
    assert timeouts == [10.0, 2.0]


@pytest.mark.parametrize("operation", ("failover", "failback"))
@pytest.mark.parametrize("output_format", ("text", "json"))
def test_planned_preparation_transport_failure_has_safe_actionable_guidance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    output_format: str,
) -> None:
    from nebius_vpngw.cli import _VMHAStatusTransportUnavailable

    config = tmp_path / "config.yaml"
    config.write_text("project_id: project-test\n")

    def unavailable(**kwargs):
        raise _VMHAStatusTransportUnavailable("private-detail-must-not-escape")

    monkeypatch.setattr("nebius_vpngw.cli._prepare_vm_ha_planned_target", unavailable)
    monkeypatch.setattr(
        "nebius_vpngw.cli._run_vm_ha_operator_command",
        lambda **_: pytest.fail("no request allowed"),
    )
    result = CliRunner().invoke(
        app, [operation, "vm", "--local-config-file", str(config), "--output-format", output_format]
    )
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "preparation is not yet verified" in result.stderr
    assert "ssh-status-transport-unavailable" in result.stderr
    assert "No transfer request was submitted" in result.stderr
    assert "status --local-config-file" in result.stderr
    assert "retry the same command" in result.stderr
    assert "private-detail" not in result.output


def _manual_failback_compute(
    *,
    state: InstanceCloudState,
    alias_present: bool,
    revision: str,
    allocation_id: str = "shared-private",
) -> SimpleNamespace:
    return SimpleNamespace(
        state=state,
        resource_version=revision,
        has_alias_allocation=lambda nic, allocation: (
            alias_present if (nic, allocation) == ("eth0", allocation_id) else False
        ),
    )


def test_manual_failback_starts_only_exact_stopped_configured_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    passive_owner = AllocationOwner("compute-1", "eth0")
    observations = iter(
        (
            SimpleNamespace(
                allocation=SimpleNamespace(owner=passive_owner),
                former=_manual_failback_compute(
                    state=InstanceCloudState.STOPPED, alias_present=False, revision="22"
                ),
                candidate=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
                ),
            ),
            SimpleNamespace(
                allocation=SimpleNamespace(owner=passive_owner),
                former=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=False, revision="23"
                ),
                candidate=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
                ),
            ),
            SimpleNamespace(
                allocation=SimpleNamespace(owner=passive_owner),
                former=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=False, revision="23"
                ),
                candidate=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
                ),
            ),
        )
    )
    adapter = SimpleNamespace(observe_cluster=lambda **kwargs: next(observations))
    starts: list[tuple[str, str]] = []
    cloud = SimpleNamespace(
        get_instance=lambda *_: None,
        stop_instance=lambda *_: None,
        get_allocation=lambda *_: None,
        set_alias_allocation=lambda *_: None,
        start_instance=lambda instance_id, operation_id: starts.append((instance_id, operation_id)),
    )
    waits: list[tuple[str, str, str, float]] = []

    class FakeManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def _get_client(self) -> object:
            return cloud_client()

        def wait_for_vm_ha_member_ssh(
            self, name: str, public_ip: str, *, username: str, timeout: float
        ) -> None:
            waits.append((name, public_ip, username, timeout))

    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _: {
            "project_id": "project-test",
            "tenant_id": "tenant-test",
            "region_id": "region-test",
            "gateway_group": {"vm_spec": {"ssh_username": "ubuntu"}},
        },
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHALifecycleStore",
        lambda _: SimpleNamespace(read=lambda **kwargs: lifecycle),
    )
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_args, **_kw: object())
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_kw: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr("nebius_vpngw.cli.NebiusSDKCloudClient", lambda _sdk, **_kwargs: cloud)
    monkeypatch.setattr("nebius_vpngw.cli.VMHACloudAdapter", lambda **_kw: adapter)
    monkeypatch.setattr("nebius_vpngw.cli.time.sleep", lambda _seconds: None)
    operator_calls: list[tuple[str, str | None]] = []

    def operator(**kwargs):
        operator_calls.append((kwargs["agent_flag"], kwargs.get("configured_role")))
        if kwargs["agent_flag"] == "--vm-ha-rearm-request":
            return [{"schema": "nebius-vpngw/vm-ha-rearm-request-v1"}]
        return [
            {
                "standby_ready": True,
                "standby_readiness_reasons": [],
                "data_plane_mode": "passive",
                "observed_owner_node_id": "node-passive",
                "apply_locked": False,
                "pending_operation_id": None,
            }
        ]

    monkeypatch.setattr("nebius_vpngw.cli._run_vm_ha_operator_command", operator)

    _prepare_vm_ha_manual_failback_target(local_config_file=Path("config.yaml"))

    assert starts == []
    assert operator_calls == [
        ("--vm-ha-rearm-request", "passive"),
        ("--vm-ha-status", "active"),
        ("--vm-ha-status", "active"),
    ]
    assert len(waits) == 1
    assert waits[0][:3] == ("nebius-vpn-gw-0", "203.0.113.10", "ubuntu")
    assert 0 < waits[0][3] <= 300


@pytest.mark.parametrize(
    "scenario",
    (
        "healthy",
        "timeout",
        "authentication",
        "host-key",
        "unknown",
        "remote-error",
        "config-drift",
        "lifecycle-drift",
        "owner-drift",
        "standby-stopped",
        "deadline",
        "persistent",
        "late-status",
        "unhealthy-after-retry",
        "malformed-after-retry",
    ),
)
def test_manual_failback_does_not_start_an_already_active_exact_owner(
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    active_owner = AllocationOwner("compute-0", "eth0")
    observation = SimpleNamespace(
        allocation=SimpleNamespace(owner=active_owner),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=False, revision="22"
        ),
    )
    adapter = SimpleNamespace(observe_cluster=lambda **kwargs: observation)
    starts: list[tuple[str, str]] = []
    waits: list[str] = []
    cloud = SimpleNamespace(
        get_instance=lambda *_: None,
        stop_instance=lambda *_: None,
        get_allocation=lambda *_: None,
        set_alias_allocation=lambda *_: None,
        start_instance=lambda instance_id, operation_id: starts.append((instance_id, operation_id)),
    )

    class FakeManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def _get_client(self) -> object:
            return cloud_client()

        def wait_for_vm_ha_member_ssh(self, name: str, *_args, **_kwargs) -> None:
            waits.append(name)

    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _: {
            "project_id": "project-test",
            "gateway_group": {"vm_spec": {}},
        },
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHALifecycleStore",
        lambda _: SimpleNamespace(read=lambda **kwargs: lifecycle),
    )
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_args, **_kw: object())
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_kw: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr("nebius_vpngw.cli.NebiusSDKCloudClient", lambda _sdk, **_kwargs: cloud)
    monkeypatch.setattr("nebius_vpngw.cli.VMHACloudAdapter", lambda **_kw: adapter)
    operator_calls: list[tuple[str, str | None]] = []

    clock = [0.0]
    monkeypatch.setattr("nebius_vpngw.cli.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("nebius_vpngw.cli.time.sleep", lambda n: clock.__setitem__(0, clock[0] + n))
    stderr = {
        "authentication": "Permission denied (publickey).",
        "host-key": "Host key verification failed.",
        "unknown": "unrecognized private diagnostic",
    }.get(scenario, "Connection timed out during banner exchange\n")
    monkeypatch.setattr(
        "nebius_vpngw.cli.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=1 if scenario == "remote-error" else 255,
            stdout="",
            stderr=stderr,
        ),
    )
    monkeypatch.setattr("nebius_vpngw.cli._build_ssh_base_cmd", lambda *_, **__: ["ssh"])

    def operator(**kwargs):
        operator_calls.append((kwargs["agent_flag"], kwargs.get("configured_role")))
        if scenario == "late-status":
            clock[0] = 301.0
        if scenario == "persistent":
            clock[0] += 30.0
        if scenario not in {"healthy", "late-status"} and (
            len(operator_calls) == 1 or scenario == "persistent"
        ):
            if scenario == "config-drift":
                monkeypatch.setattr(
                    "nebius_vpngw.cli._load_config_with_region_override", lambda *_, **__: {}
                )
            elif scenario == "lifecycle-drift":
                monkeypatch.setattr(
                    "nebius_vpngw.cli.VMHALifecycleStore",
                    lambda _: SimpleNamespace(read=lambda **kwargs: None),
                )
            elif scenario == "owner-drift":
                observation.allocation.owner = AllocationOwner("foreign", "eth0")
            elif scenario == "standby-stopped":
                observation.candidate.state = InstanceCloudState.STOPPED
            elif scenario == "deadline":
                clock[0] = 301.0
            return _run_vm_ha_operator_command(**kwargs)
        if scenario == "malformed-after-retry":
            raise ValueError("malformed status")
        return [
            {
                "node_id": "node-active",
                "state": "active",
                "promotion_ready": True,
                "redundancy_ready": True,
                "data_plane_mode": "active",
                "observed_owner_node_id": "node-active",
                "apply_locked": False,
                "pending_operation_id": None,
            },
            {
                "node_id": "node-passive",
                "state": "normal",
                "standby_ready": scenario != "unhealthy-after-retry",
                "standby_readiness_reasons": [],
                "data_plane_mode": "passive",
                "observed_owner_node_id": "node-active",
                "apply_locked": False,
                "pending_operation_id": None,
            },
        ]

    monkeypatch.setattr("nebius_vpngw.cli._run_vm_ha_operator_command", operator)

    if scenario in {"healthy", "timeout"}:
        _prepare_vm_ha_manual_failback_target(local_config_file=Path("config.yaml"))
    else:
        with pytest.raises((RuntimeError, ValueError)):
            _prepare_vm_ha_manual_failback_target(local_config_file=Path("config.yaml"))

    assert starts == []
    assert waits == ["nebius-vpn-gw-0", "nebius-vpn-gw-1"]
    attempts = 2 if scenario in {"timeout", "unhealthy-after-retry", "malformed-after-retry"} else 1
    if scenario == "persistent":
        attempts = 10
        assert clock[0] == 309.0
    assert operator_calls == [("--vm-ha-status", None)] * attempts


def test_manual_failback_rearms_stopped_standby_when_active_already_owns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    active_owner = AllocationOwner("compute-0", "eth0")
    stopped = SimpleNamespace(
        allocation=SimpleNamespace(owner=active_owner),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.STOPPED, alias_present=False, revision="22"
        ),
    )
    running = SimpleNamespace(
        allocation=SimpleNamespace(owner=active_owner),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=False, revision="23"
        ),
    )
    observations = iter((stopped, running, running, running))

    class FakeManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def _get_client(self) -> object:
            return cloud_client()

        def wait_for_vm_ha_member_ssh(self, name: str, *_args, **_kwargs) -> None:
            waits.append(name)

    cloud = SimpleNamespace(
        get_instance=lambda *_: None,
        stop_instance=lambda *_: None,
        get_allocation=lambda *_: None,
        set_alias_allocation=lambda *_: None,
    )
    waits: list[str] = []
    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _: {"project_id": "project-test", "gateway_group": {"vm_spec": {}}},
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHALifecycleStore",
        lambda _: SimpleNamespace(read=lambda **kwargs: lifecycle),
    )
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_args, **_kw: object())
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_kw: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr("nebius_vpngw.cli.NebiusSDKCloudClient", lambda _sdk, **_kw: cloud)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHACloudAdapter",
        lambda **_kw: SimpleNamespace(observe_cluster=lambda **kwargs: next(observations)),
    )
    monkeypatch.setattr("nebius_vpngw.cli.time.sleep", lambda _seconds: None)
    operator_calls: list[tuple[str, str | None]] = []

    def operator(**kwargs):
        operator_calls.append((kwargs["agent_flag"], kwargs.get("configured_role")))
        if kwargs["agent_flag"] == "--vm-ha-rearm-request":
            return [{"schema": "nebius-vpngw/vm-ha-rearm-request-v1"}]
        standby = {
            "node_id": "node-passive",
            "state": "normal",
            "standby_ready": True,
            "standby_readiness_reasons": [],
            "data_plane_mode": "passive",
            "observed_owner_node_id": "node-active",
            "apply_locked": False,
            "pending_operation_id": None,
        }
        if kwargs.get("configured_role") == "passive":
            return [standby]
        return [
            {
                "node_id": "node-active",
                "state": "active",
                "promotion_ready": True,
                "data_plane_mode": "active",
                "observed_owner_node_id": "node-active",
                "apply_locked": False,
                "pending_operation_id": None,
            },
            standby,
        ]

    monkeypatch.setattr("nebius_vpngw.cli._run_vm_ha_operator_command", operator)

    _prepare_vm_ha_manual_failback_target(local_config_file=Path("config.yaml"))

    assert waits == ["nebius-vpn-gw-1"]
    assert operator_calls == [
        ("--vm-ha-rearm-request", "active"),
        ("--vm-ha-status", "passive"),
        ("--vm-ha-status", "passive"),
        ("--vm-ha-status", None),
    ]


def test_manual_failback_reproves_promoted_owner_after_pinned_ssh_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    passive_owner = AllocationOwner("compute-1", "eth0")
    foreign_owner = AllocationOwner("foreign", "eth0")
    observations = iter(
        (
            SimpleNamespace(
                allocation=SimpleNamespace(owner=passive_owner),
                former=_manual_failback_compute(
                    state=InstanceCloudState.STOPPED, alias_present=False, revision="22"
                ),
                candidate=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
                ),
            ),
            SimpleNamespace(
                allocation=SimpleNamespace(owner=passive_owner),
                former=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=False, revision="23"
                ),
                candidate=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
                ),
            ),
            SimpleNamespace(
                allocation=SimpleNamespace(owner=foreign_owner),
                former=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=False, revision="23"
                ),
                candidate=_manual_failback_compute(
                    state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
                ),
            ),
        )
    )
    cloud = SimpleNamespace(
        get_instance=lambda *_: None,
        stop_instance=lambda *_: None,
        get_allocation=lambda *_: None,
        set_alias_allocation=lambda *_: None,
        start_instance=lambda *_args: None,
    )

    class FakeManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def _get_client(self) -> object:
            return cloud_client()

        def wait_for_vm_ha_member_ssh(self, *_args, **_kwargs) -> None:
            pass

    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _: {"project_id": "project-test", "gateway_group": {"vm_spec": {}}},
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHALifecycleStore",
        lambda _: SimpleNamespace(read=lambda **kwargs: lifecycle),
    )
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_args, **_kw: object())
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_kw: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr("nebius_vpngw.cli.NebiusSDKCloudClient", lambda _sdk, **_kwargs: cloud)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHACloudAdapter",
        lambda **_kw: SimpleNamespace(observe_cluster=lambda **kwargs: next(observations)),
    )
    monkeypatch.setattr("nebius_vpngw.cli.time.sleep", lambda _seconds: None)
    monkeypatch.setattr(
        "nebius_vpngw.cli._run_vm_ha_operator_command",
        lambda **kwargs: (
            [{"schema": "nebius-vpngw/vm-ha-rearm-request-v1"}]
            if kwargs["agent_flag"] == "--vm-ha-rearm-request"
            else [
                {
                    "standby_ready": True,
                    "standby_readiness_reasons": [],
                    "data_plane_mode": "passive",
                    "observed_owner_node_id": "node-passive",
                    "apply_locked": False,
                    "pending_operation_id": None,
                }
            ]
        ),
    )

    with pytest.raises(RuntimeError, match="owner or target evidence drifted"):
        _prepare_vm_ha_manual_failback_target(local_config_file=Path("config.yaml"))


def test_manual_failback_rejects_foreign_owner_before_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    observation = SimpleNamespace(
        allocation=SimpleNamespace(owner=AllocationOwner("foreign", "eth0")),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.STOPPED, alias_present=False, revision="22"
        ),
    )
    cloud = SimpleNamespace(
        get_instance=lambda *_: None,
        stop_instance=lambda *_: None,
        get_allocation=lambda *_: None,
        set_alias_allocation=lambda *_: None,
        start_instance=lambda *_args: pytest.fail("foreign owner must not start a Compute"),
    )

    class FakeManager(_ContextManagedFake):
        def __init__(self, *args, **kwargs) -> None:
            pass

        def _get_client(self) -> object:
            return cloud_client()

    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _: {"project_id": "project-test", "gateway_group": {"vm_spec": {}}},
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHALifecycleStore",
        lambda _: SimpleNamespace(read=lambda **kwargs: lifecycle),
    )
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_args, **_kw: object())
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_kw: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr("nebius_vpngw.cli.NebiusSDKCloudClient", lambda _sdk, **_kwargs: cloud)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHACloudAdapter",
        lambda **_kw: SimpleNamespace(observe_cluster=lambda **kwargs: observation),
    )

    with pytest.raises(RuntimeError, match="no exact current owner"):
        _prepare_vm_ha_manual_failback_target(local_config_file=Path("config.yaml"))


@pytest.mark.parametrize(
    ("first_status", "unsafe", "expected_calls"),
    (
        pytest.param(
            {
                "standby_ready": False,
                "standby_readiness_reasons": ["current-boot-status-stale"],
                "data_plane_mode": "blocked",
                "observed_owner_node_id": None,
                "apply_locked": False,
                "pending_operation_id": None,
            },
            False,
            3,
            id="retry-stale-current-boot-projection",
        ),
        pytest.param(
            {
                "standby_ready": False,
                "standby_readiness_reasons": [],
                "data_plane_mode": "active",
                "observed_owner_node_id": "node-active",
                "apply_locked": False,
                "pending_operation_id": None,
            },
            True,
            1,
            id="reject-current-active",
        ),
        pytest.param(
            {
                "standby_ready": False,
                "standby_readiness_reasons": [],
                "data_plane_mode": "passive",
                "observed_owner_node_id": "foreign-node",
                "apply_locked": False,
                "pending_operation_id": None,
            },
            True,
            1,
            id="reject-foreign-owner",
        ),
    ),
)
def test_manual_failover_preflight_accepts_only_exact_running_active_owner(
    monkeypatch: pytest.MonkeyPatch,
    first_status: dict[str, object],
    unsafe: bool,
    expected_calls: int,
) -> None:
    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    active_owner = AllocationOwner("compute-0", "eth0")
    observation = SimpleNamespace(
        allocation=SimpleNamespace(owner=active_owner),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=False, revision="22"
        ),
    )

    class LifecycleStore:
        def __init__(self, _path: Path) -> None:
            pass

        def read(self, **_kwargs):
            return lifecycle

    class FakeManager(_ContextManagedFake):
        def __init__(self, **_kwargs) -> None:
            pass

        def _get_client(self):
            return cloud_client()

        def wait_for_vm_ha_member_ssh(self, *_args, **_kwargs) -> None:
            return None

    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _path: {
            "project_id": "project-test",
            "gateway_group": {"vm_spec": {}},
        },
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr("nebius_vpngw.cli.VMHALifecycleStore", LifecycleStore)
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_, **__: None)
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr(
        "nebius_vpngw.cli.NebiusSDKCloudClient",
        lambda _sdk, **_kwargs: SimpleNamespace(
            get_instance=lambda *_: None,
            stop_instance=lambda *_: None,
            get_allocation=lambda *_: None,
            set_alias_allocation=lambda *_: None,
        ),
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHACloudAdapter",
        lambda **_kwargs: SimpleNamespace(observe_cluster=lambda **_observe_kwargs: observation),
    )
    status_records = iter(
        (
            first_status,
            {
                "standby_ready": True,
                "standby_readiness_reasons": [],
                "data_plane_mode": "passive",
                "observed_owner_node_id": "node-active",
                "apply_locked": False,
                "pending_operation_id": None,
            },
            {
                "standby_ready": True,
                "standby_readiness_reasons": [],
                "data_plane_mode": "passive",
                "observed_owner_node_id": "node-active",
                "apply_locked": False,
                "pending_operation_id": None,
            },
        )
    )
    status_calls: list[str] = []
    status_timeouts: list[float] = []
    clock = [100.0]

    def operator(**kwargs):
        status_calls.append(kwargs["agent_flag"])
        status_timeouts.append(kwargs["timeout_seconds"])
        assert 0 < kwargs["timeout_seconds"] <= 300
        return [next(status_records)]

    monkeypatch.setattr("nebius_vpngw.cli._run_vm_ha_operator_command", operator)
    monkeypatch.setattr("nebius_vpngw.cli.time.monotonic", lambda: clock[0])
    monkeypatch.setattr(
        "nebius_vpngw.cli.time.sleep",
        lambda seconds: clock.__setitem__(0, clock[0] + seconds),
    )

    if unsafe:
        with pytest.raises(RuntimeError, match="unsafe standby evidence"):
            _require_vm_ha_manual_failover_target(local_config_file=Path("config.yaml"))
    else:
        _require_vm_ha_manual_failover_target(local_config_file=Path("config.yaml"))
    assert status_calls == ["--vm-ha-status"] * expected_calls
    assert status_timeouts == pytest.approx([300.0] if unsafe else [300.0, 299.0, 299.0])


def test_manual_failover_preflight_rearms_stopped_passive_through_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    stopped = SimpleNamespace(
        allocation=SimpleNamespace(owner=AllocationOwner("compute-0", "eth0")),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.STOPPED, alias_present=False, revision="22"
        ),
    )
    running = SimpleNamespace(
        allocation=SimpleNamespace(owner=AllocationOwner("compute-0", "eth0")),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=False, revision="23"
        ),
    )
    observations = iter((stopped, running, running))

    class LifecycleStore:
        def __init__(self, _path: Path) -> None:
            pass

        def read(self, **_kwargs):
            return lifecycle

    class FakeManager(_ContextManagedFake):
        def __init__(self, **_kwargs) -> None:
            pass

        def _get_client(self):
            return cloud_client()

        def wait_for_vm_ha_member_ssh(self, *_args, **_kwargs) -> None:
            return None

    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _path: {
            "project_id": "project-test",
            "gateway_group": {"vm_spec": {}},
        },
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr("nebius_vpngw.cli.VMHALifecycleStore", LifecycleStore)
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_, **__: None)
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr(
        "nebius_vpngw.cli.NebiusSDKCloudClient",
        lambda _sdk, **_kwargs: SimpleNamespace(
            get_instance=lambda *_: None,
            stop_instance=lambda *_: None,
            get_allocation=lambda *_: None,
            set_alias_allocation=lambda *_: None,
        ),
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHACloudAdapter",
        lambda **_kwargs: SimpleNamespace(
            observe_cluster=lambda **_observe_kwargs: next(observations)
        ),
    )
    calls: list[tuple[str, str | None]] = []

    def operator(**kwargs):
        calls.append((kwargs["agent_flag"], kwargs.get("configured_role")))
        assert 0 < kwargs["timeout_seconds"] <= 300
        if kwargs["agent_flag"] == "--vm-ha-rearm-request":
            return [{"schema": "nebius-vpngw/vm-ha-rearm-request-v1"}]
        return [
            {
                "standby_ready": True,
                "standby_readiness_reasons": [],
                "data_plane_mode": "passive",
                "observed_owner_node_id": "node-active",
                "apply_locked": False,
                "pending_operation_id": None,
            }
        ]

    monkeypatch.setattr("nebius_vpngw.cli._run_vm_ha_operator_command", operator)
    monkeypatch.setattr("nebius_vpngw.cli.time.sleep", lambda _seconds: None)

    _require_vm_ha_manual_failover_target(local_config_file=Path("config.yaml"))
    assert calls == [
        ("--vm-ha-rearm-request", "active"),
        ("--vm-ha-status", "passive"),
        ("--vm-ha-status", "passive"),
    ]


@pytest.mark.parametrize("changed_key", [False, True])
def test_vm_ha_rearm_starts_only_exact_stopped_alias_free_passive(
    monkeypatch: pytest.MonkeyPatch,
    changed_key: bool,
) -> None:
    from nebius_vpngw.deploy import ssh_policy as trust
    from nebius_vpngw.deploy.recovery import SSHAccessFailure

    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    active_owner = AllocationOwner("compute-0", "eth0")
    stopped = SimpleNamespace(
        allocation=SimpleNamespace(owner=active_owner),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.STOPPED, alias_present=False, revision="22"
        ),
    )
    running = SimpleNamespace(
        allocation=SimpleNamespace(owner=active_owner),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=False, revision="23"
        ),
    )
    observations = iter((stopped, running, running))
    starts: list[tuple[str, str]] = []
    waits: list[str] = []

    class LifecycleStore:
        def __init__(self, _path: Path) -> None:
            pass

        def read(self, **_kwargs):
            return lifecycle

    cloud = SimpleNamespace(
        get_instance=lambda *_: None,
        stop_instance=lambda *_: None,
        get_allocation=lambda *_: None,
        set_alias_allocation=lambda *_: None,
        start_instance=lambda compute_id, operation_id: starts.append((compute_id, operation_id)),
    )

    class FakeManager(_ContextManagedFake):
        def __init__(self, **_kwargs) -> None:
            pass

        def _get_client(self):
            return cloud_client()

        def wait_for_vm_ha_member_ssh(self, hostname: str, *_args, **_kwargs) -> None:
            waits.append(hostname)
            if changed_key and len(waits) == 1:
                raise SSHAccessFailure("ssh-host-key-changed")

        def discover_vm_ha_members(self, _group):
            return {member.instance_name: member.public_ip for member in lifecycle.members}

        def vm_ha_ssh_trust_bindings(self, _group, **kwargs):
            assert kwargs["require_lifecycle_identity"] is True
            return {member.instance_name: object() for member in lifecycle.members}

        def set_ssh_policy(self, _policy):
            pass

    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _path: {
            "project_id": "project-test",
            "gateway_group": {"vm_spec": {}},
        },
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr("nebius_vpngw.cli.VMHALifecycleStore", LifecycleStore)
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_, **__: None)
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr("nebius_vpngw.cli.NebiusSDKCloudClient", lambda _sdk, **_kwargs: cloud)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHACloudAdapter",
        lambda **_kwargs: SimpleNamespace(
            observe_cluster=lambda **_observe_kwargs: next(observations)
        ),
    )
    monkeypatch.setattr("nebius_vpngw.cli.time.sleep", lambda _seconds: None)
    operator_calls: list[tuple[str, str | None]] = []

    def operator(**kwargs):
        operator_calls.append((kwargs["agent_flag"], kwargs.get("configured_role")))
        if kwargs["agent_flag"] == "--vm-ha-rearm-request":
            return [{"schema": "nebius-vpngw/vm-ha-rearm-request-v1"}]
        return [
            {
                "standby_ready": True,
                "standby_readiness_reasons": [],
                "data_plane_mode": "passive",
                "observed_owner_node_id": "node-active",
                "apply_locked": False,
                "pending_operation_id": None,
            }
        ]

    monkeypatch.setattr("nebius_vpngw.cli._run_vm_ha_operator_command", operator)

    reconciled = []
    published = []
    policy = SimpleNamespace(managed_action="reconcile")
    if changed_key:
        monkeypatch.setattr(
            "nebius_vpngw.cli._vm_ha_ssh_trust_scope",
            lambda *_: SimpleNamespace(digest="a" * 64),
        )

        def prepare(hosts, **kwargs):
            assert set(hosts) == {member.instance_name for member in lifecycle.members}
            assert kwargs["predecessor_policy"] is None
            reconciled.append(hosts)
            return policy

        monkeypatch.setattr(trust, "prepare_retained_vm_ha_ssh_policy", prepare)
        monkeypatch.setattr("nebius_vpngw.cli.publish_vm_ha_ssh_trust", published.append)
    token = trust.APPLY_POLICIES.set({} if changed_key else None)
    try:
        _prepare_vm_ha_configured_passive_standby(local_config_file=Path("config.yaml"))
    finally:
        trust.APPLY_POLICIES.reset(token)
    assert len(reconciled) == int(changed_key)
    assert published == ([policy] if changed_key else [])

    assert starts == []
    assert operator_calls == [
        ("--vm-ha-rearm-request", "active"),
        ("--vm-ha-status", "passive"),
        ("--vm-ha-status", "passive"),
    ]
    assert waits == ["nebius-vpn-gw-1"] * (2 if changed_key else 1)


@pytest.mark.parametrize(
    ("request_acknowledged", "progress_sequence", "compute_finishes"),
    (
        (False, (True,), True),
        (False, (False, True), True),
        (False, (False,), True),
        (True, (True,), True),
        (True, (False, True), True),
        (True, (False,), True),
        (False, (True,), False),
        (True, (True,), False),
    ),
)
def test_vm_ha_rearm_retry_race_resumes_only_with_exact_consumed_progress(
    monkeypatch: pytest.MonkeyPatch,
    progress_sequence: tuple[bool, ...],
    request_acknowledged: bool,
    compute_finishes: bool,
) -> None:
    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    active_owner = AllocationOwner("compute-0", "eth0")

    def observation(state: InstanceCloudState, revision: str):
        return SimpleNamespace(
            allocation=SimpleNamespace(owner=active_owner),
            former=_manual_failback_compute(
                state=InstanceCloudState.RUNNING,
                alias_present=True,
                revision="21",
            ),
            candidate=_manual_failback_compute(
                state=state,
                alias_present=False,
                revision=revision,
            ),
        )

    observations = iter(
        (
            observation(InstanceCloudState.STOPPED, "22"),
            observation(InstanceCloudState.STOPPED, "22"),
            observation(InstanceCloudState.STOPPED, "22"),
            observation(InstanceCloudState.RUNNING, "23"),
            observation(InstanceCloudState.RUNNING, "23"),
        )
    )
    waits: list[str] = []

    class LifecycleStore:
        def __init__(self, _path: Path) -> None:
            pass

        def read(self, **_kwargs):
            return lifecycle

    class FakeManager(_ContextManagedFake):
        def __init__(self, **_kwargs) -> None:
            pass

        def _get_client(self):
            return cloud_client()

        def wait_for_vm_ha_member_ssh(self, hostname: str, *_args, **_kwargs) -> None:
            waits.append(hostname)

    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _path: {
            "project_id": "project-test",
            "gateway_group": {"vm_spec": {}},
        },
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr("nebius_vpngw.cli.VMHALifecycleStore", LifecycleStore)
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_, **__: None)
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr(
        "nebius_vpngw.cli.NebiusSDKCloudClient",
        lambda _sdk, **_kwargs: SimpleNamespace(
            get_instance=lambda *_: None,
            stop_instance=lambda *_: None,
            get_allocation=lambda *_: None,
            set_alias_allocation=lambda *_: None,
        ),
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHACloudAdapter",
        lambda **_kwargs: SimpleNamespace(
            observe_cluster=lambda **_observe_kwargs: next(observations)
        ),
    )
    monkeypatch.setattr("nebius_vpngw.cli.time.sleep", lambda _seconds: None)
    operator_calls: list[tuple[str, str | None]] = []

    def operator(**kwargs):
        operator_calls.append((kwargs["agent_flag"], kwargs.get("configured_role")))
        if kwargs["agent_flag"] == "--vm-ha-rearm-request":
            if request_acknowledged:
                return [{"schema": "nebius-vpngw/vm-ha-rearm-request-v1"}]
            raise RuntimeError("rearm writer busy")
        if kwargs.get("configured_role") == "active":
            return [
                {
                    "state": "active",
                    "promotion_ready": True,
                    "data_plane_mode": "active",
                    "observed_owner_node_id": "node-active",
                    "apply_locked": False,
                    "pending_operation_id": None,
                    "rearm_phase": "starting",
                    "rearm_reason": None,
                }
            ]
        return [
            {
                "standby_ready": True,
                "standby_readiness_reasons": [],
                "data_plane_mode": "passive",
                "observed_owner_node_id": "node-active",
                "apply_locked": False,
                "pending_operation_id": None,
            }
        ]

    monkeypatch.setattr("nebius_vpngw.cli._run_vm_ha_operator_command", operator)
    progress_values = iter(progress_sequence)
    exact_progress = Mock(side_effect=lambda: next(progress_values, progress_sequence[-1]))

    if not compute_finishes:
        deadline_reads = 0

        def observation_clock() -> float:
            nonlocal deadline_reads
            if exact_progress.call_count >= 2 - int(request_acknowledged):
                deadline_reads += 1
            # Allow the exact owner status read to finish, then exhaust the
            # existing budget before another Compute observation.
            return 300.0 if deadline_reads > 1 else 0.0

        monkeypatch.setattr(
            "nebius_vpngw.cli.time.monotonic",
            observation_clock,
        )
        with pytest.raises(
            RuntimeError, match="original standby Start has not become Running"
        ) as raised:
            _prepare_vm_ha_planned_target(
                local_config_file=Path("config.yaml"),
                target_role=None,
                before_rearm_request=lambda *_args: None,
                rearm_request_progress_is_exact=exact_progress,
            )
        assert raised.value.pending is True
        assert raised.value.diagnostics == ("controller-observation-budget-exhausted",)
        assert operator_calls.count(("--vm-ha-rearm-request", "active")) == 1
        assert waits == []
        return

    if not any(progress_sequence):
        monkeypatch.setattr(
            "nebius_vpngw.cli.time.monotonic",
            lambda: 300.0 if exact_progress.call_count else 0.0,
        )
        expected_message = (
            "original standby Start needs fresh exact recovery evidence"
            if request_acknowledged
            else "rearm writer busy"
        )
        with pytest.raises(RuntimeError, match=expected_message) as raised:
            _prepare_vm_ha_planned_target(
                local_config_file=Path("config.yaml"),
                target_role=None,
                before_rearm_request=lambda *_args: None,
                rearm_request_progress_is_exact=exact_progress,
            )
        if request_acknowledged:
            assert raised.value.pending is True
            assert raised.value.reason == "waiting-for-authority"
            assert raised.value.diagnostics == ("controller-observation-unavailable",)
        exact_progress.assert_called_once_with()
        assert operator_calls == [("--vm-ha-rearm-request", "active")]
        assert waits == []
        return

    prepared = _prepare_vm_ha_planned_target(
        local_config_file=Path("config.yaml"),
        target_role=None,
        before_rearm_request=lambda *_args: None,
        rearm_request_progress_is_exact=exact_progress,
    )

    assert prepared.outcome == "standby-ready"
    assert prepared.terminal_context is not None
    assert (
        prepared.terminal_context.request_timeout_seconds,
        prepared.terminal_context.cutover_timeout_seconds,
        prepared.terminal_context.restoration_timeout_seconds,
    ) == (300.0, 600.0, 300.0)
    assert exact_progress.call_count == (
        (3 if progress_sequence[0] is False else 2) - int(request_acknowledged)
    )
    assert operator_calls == [
        ("--vm-ha-rearm-request", "active"),
        *([] if request_acknowledged else [("--vm-ha-status", "active")]),
        ("--vm-ha-status", "active"),
        ("--vm-ha-status", "passive"),
        ("--vm-ha-status", "passive"),
    ]
    assert waits == ["nebius-vpn-gw-1"]


@pytest.mark.parametrize(
    ("command", "target_role"),
    (("failback", "active"), ("failover", "passive")),
)
@pytest.mark.parametrize("output_format", (None, "text", "json"))
def test_repeated_planned_transfer_is_a_request_free_noop_in_selected_format(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    target_role: str,
    output_format: str | None,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("project_id: project-test\n", encoding="utf-8")
    authentication = "Authenticating with Nebius...\n✓ Authentication successful\n"

    def prepare(**_kwargs):
        print(authentication, end="")
        return SimpleNamespace(outcome="already-owner", record={})

    monkeypatch.setattr(
        "nebius_vpngw.cli._prepare_vm_ha_planned_target",
        prepare,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._run_vm_ha_operator_command",
        lambda **_kwargs: pytest.fail("same-owner command must not submit a transfer request"),
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._wait_for_vm_ha_planned_transfer",
        lambda **_kwargs: pytest.fail("same-owner command must not wait for a transfer"),
    )

    args = [command, "vm", "--local-config-file", str(config_path)]
    if output_format is not None:
        args.extend(("--output-format", output_format))
    result = CliRunner().invoke(app, args)

    assert result.exit_code == 0, result.output
    operation_name = "Failback" if command == "failback" else "Failover"
    if output_format == "json":
        assert json.loads(result.stdout) == {
            "outcome": "already-owner",
            "request_submitted": False,
            "schema": "nebius-vpngw/vm-ha-planned-transfer-result-v1",
            "target_role": target_role,
        }
        assert result.stderr == authentication
    else:
        assert result.stdout == authentication
        assert result.stderr == (
            f"{operation_name} not needed: the {target_role} VM already owns the gateway.\n"
        )
    help_result = CliRunner().invoke(app, [command, "vm", "--help"])
    help_output = unstyle(help_result.stdout)
    assert help_result.exit_code == 0
    assert "no-op" in help_output
    assert "--output-format" in help_output
    assert "text" in help_output
    assert "json" in help_output


@pytest.mark.parametrize(
    ("command", "target_role", "agent_flag", "configured_role"),
    (
        ("failback", "active", "--vm-ha-manual-failback", "active"),
        ("failover", "passive", "--vm-ha-manual-failover", "passive"),
    ),
)
@pytest.mark.parametrize("output_format", (None, "text", "json"))
def test_nested_vm_transfer_waits_and_uses_selected_output_format(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    target_role: str,
    agent_flag: str,
    configured_role: str,
    output_format: str | None,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("project_id: project-test\n", encoding="utf-8")
    preparation_calls: list[str] = []
    operator_calls: list[tuple[str, str | None]] = []
    wait_calls: list[tuple[str, str]] = []
    request_record = {
        "schema": f"nebius-vpngw/vm-ha-manual-{command}-v1",
        "cluster_id": "[bold]literal[/bold] " + "long identity " * 20,
        "node_id": f"node-{target_role}",
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }

    def prepare(**kwargs):
        print("Authenticating with Nebius...")
        preparation_calls.append(kwargs["target_role"])
        return SimpleNamespace(
            outcome="standby-ready",
            record={},
            terminal_context=SimpleNamespace(
                target_role=kwargs["target_role"],
                request_timeout_seconds=300.0,
            ),
        )

    def operator(**kwargs):
        print("Operator request progress")
        operator_calls.append((kwargs["agent_flag"], kwargs.get("configured_role")))
        return [request_record]

    def wait(**kwargs):
        print("Terminal observation progress")
        wait_calls.append((kwargs["operation_name"], kwargs["request_fingerprint"]))
        return SimpleNamespace(cutover_seconds=8.1, total_seconds=12.3)

    monkeypatch.setattr("nebius_vpngw.cli._prepare_vm_ha_planned_target", prepare)
    monkeypatch.setattr("nebius_vpngw.cli._run_vm_ha_operator_command", operator)
    monkeypatch.setattr(
        "nebius_vpngw.cli._wait_for_vm_ha_planned_transfer",
        wait,
    )

    args = [command, "vm", "--local-config-file", str(config_path)]
    if output_format is not None:
        args.extend(("--output-format", output_format))
    result = CliRunner().invoke(app, args)

    assert result.exit_code == 0, result.output
    assert preparation_calls == [target_role]
    assert operator_calls == [(agent_flag, configured_role)]
    assert wait_calls == [
        (
            "Failback" if command == "failback" else "Failover",
            planned_request_fingerprint(request_record),
        )
    ]
    if output_format == "json":
        assert json.loads(result.stdout) == request_record
    else:
        assert result.stdout == (
            "Authenticating with Nebius...\nOperator request progress\n"
            "Terminal observation progress\n"
        )
    expected_stderr = "Authenticating with Nebius...\n" if output_format == "json" else ""
    expected_stderr += (
        "Failing back to the active VM...\n"
        if command == "failback"
        else "Failing over to the passive VM...\n"
    )
    if output_format == "json":
        expected_stderr += "Operator request progress\nTerminal observation progress\n"
    expected_stderr += (
        "Failback to the active VM is done successfully in 12.3s.\n"
        if command == "failback"
        else "Failover to the passive VM is done successfully in 12.3s.\n"
    )
    assert result.stderr == expected_stderr


@pytest.mark.parametrize("output_format", ("text", "json"))
def test_planned_transfer_failure_uses_selected_output_format(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    output_format: str,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("project_id: project-test\n", encoding="utf-8")
    monkeypatch.setattr(
        "nebius_vpngw.cli._prepare_vm_ha_planned_target",
        lambda **_kwargs: SimpleNamespace(
            outcome="standby-ready",
            record={},
            terminal_context=SimpleNamespace(
                target_role="active",
                request_timeout_seconds=300.0,
            ),
        ),
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._run_vm_ha_operator_command",
        lambda **_kwargs: [
            {
                "schema": "nebius-vpngw/vm-ha-manual-failback-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-active",
                "generation_id": "a" * 64,
                "requested_at": 10.0,
            }
        ],
    )

    def fail_wait(**_kwargs):
        print("Terminal observation progress")
        raise RuntimeError("terminal cloud ownership evidence drifted")

    monkeypatch.setattr("nebius_vpngw.cli._wait_for_vm_ha_planned_transfer", fail_wait)

    result = CliRunner().invoke(
        app,
        [
            "failback",
            "vm",
            "--local-config-file",
            str(config_path),
            "--output-format",
            output_format,
        ],
    )

    assert result.exit_code == 1
    if output_format == "json":
        assert json.loads(result.stdout) == {
            "schema": "nebius-vpngw/vm-ha-manual-failback-v1",
            "cluster_id": "cluster-a",
            "node_id": "node-active",
            "generation_id": "a" * 64,
            "requested_at": 10.0,
        }
    else:
        assert result.stdout == "Terminal observation progress\n"
    expected_stderr = "Failing back to the active VM...\n"
    if output_format == "json":
        expected_stderr += "Terminal observation progress\n"
    assert result.stderr == expected_stderr + (
        "Failback failed: VM-HA operation failed safely; run status and inspect "
        "VM-HA service journals\n"
    )
    assert "successfully" not in result.stderr


@pytest.mark.parametrize("output_format", ("text", "json"))
@pytest.mark.parametrize(
    ("failure", "expected_failure"),
    (
        (
            _VMHAPlannedCutoverVerificationUnavailable(elapsed_seconds=300.0),
            "Failback outcome is not yet verified: terminal cutover observation remained "
            "unavailable. The VM-HA controller may still be completing the transfer; run "
            "'nebius-vpngw status --local-config-file <file>' before retrying and inspect "
            "VM-HA service journals only if status is not healthy.\n",
        ),
        (
            _VMHAPlannedCutoverVerificationIncomplete(
                elapsed_seconds=600.0,
                budget_seconds=600.0,
            ),
            "Failback cutover is not yet verified after 600.0s total: exact ownership "
            "reproof did not stabilize within its 600.0s cutover deadline. The VM-HA "
            "controller may still be completing the transfer; run 'nebius-vpngw status "
            "--local-config-file <file>' before retrying and inspect VM-HA service "
            "journals only if status is not healthy.\n",
        ),
        (
            _VMHAPlannedRestorationVerificationUnavailable(
                cutover_seconds=229.6,
                restoration_seconds=70.4,
                total_seconds=300.0,
            ),
            "Failback cutover succeeded in 229.6s, but standby restoration is not yet "
            "verified after 70.4s (300.0s total): terminal observation remained "
            "unavailable. Automatic background restoration may still be running; run "
            "'nebius-vpngw status --local-config-file <file>' and use 'nebius-vpngw "
            "apply --local-config-file <file>' only if status reports a blocked recovery.\n",
        ),
    ),
)
def test_planned_transfer_observer_loss_reports_unverified_in_selected_format(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    output_format: str,
    failure: RuntimeError,
    expected_failure: str,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("project_id: project-test\n", encoding="utf-8")
    request_record = {
        "schema": "nebius-vpngw/vm-ha-manual-failback-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-active",
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }
    monkeypatch.setattr(
        "nebius_vpngw.cli._prepare_vm_ha_planned_target",
        lambda **_kwargs: SimpleNamespace(
            outcome="standby-ready",
            record={},
            terminal_context=SimpleNamespace(
                target_role="active",
                request_timeout_seconds=300.0,
            ),
        ),
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._run_vm_ha_operator_command",
        lambda **_kwargs: [request_record],
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._wait_for_vm_ha_planned_transfer",
        lambda **_kwargs: (_ for _ in ()).throw(failure),
    )

    result = CliRunner().invoke(
        app,
        [
            "failback",
            "vm",
            "--local-config-file",
            str(config_path),
            "--output-format",
            output_format,
        ],
    )

    assert result.exit_code == 1
    if output_format == "json":
        assert json.loads(result.stdout) == request_record
    else:
        assert result.stdout == ""
    assert result.stderr == "Failing back to the active VM...\n" + expected_failure
    assert "failed safely" not in result.stderr
    assert "done successfully" not in result.stderr


@pytest.mark.parametrize("output_format", ("text", "json"))
@pytest.mark.parametrize(
    "error_prefix",
    ("provider preparation failed", "Failback provider preparation failed"),
)
def test_planned_transfer_preparation_failure_is_redacted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    output_format: str,
    error_prefix: str,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("project_id: project-test\n", encoding="utf-8")
    sensitive_marker = "local-sensitive-payload-must-not-escape"

    def fail_preparation(**_kwargs: object) -> t.NoReturn:
        raise RuntimeError(f"{error_prefix} with sensitive={sensitive_marker}")

    monkeypatch.setattr(
        "nebius_vpngw.cli._prepare_vm_ha_planned_target",
        fail_preparation,
    )

    result = CliRunner().invoke(
        app,
        [
            "failback",
            "vm",
            "--local-config-file",
            str(config_path),
            "--output-format",
            output_format,
        ],
    )

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == (
        "Failback failed: VM-HA operation failed safely; run status and inspect "
        "VM-HA service journals\n"
    )
    assert sensitive_marker not in result.output
    assert "Traceback" not in result.output


@pytest.mark.parametrize("command", ("failback", "failover"))
def test_planned_transfer_rejects_invalid_output_format_before_callback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("project_id: project-test\n", encoding="utf-8")
    monkeypatch.setattr(
        "nebius_vpngw.cli._resolve_local_config",
        lambda *_args, **_kwargs: pytest.fail(
            "invalid output format must be rejected before config resolution"
        ),
    )

    result = CliRunner().invoke(
        app,
        [
            command,
            "vm",
            "--local-config-file",
            str(config_path),
            "--output-format",
            "yaml",
        ],
    )

    stderr = unstyle(result.stderr)
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Invalid value for '--output-format'" in stderr
    assert "text" in stderr
    assert "json" in stderr


def test_planned_transfer_reports_safe_partial_completion_when_rearm_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text("project_id: project-test\n", encoding="utf-8")
    monkeypatch.setattr(
        "nebius_vpngw.cli._prepare_vm_ha_planned_target",
        lambda **_kwargs: SimpleNamespace(
            outcome="standby-ready",
            record={},
            terminal_context=SimpleNamespace(
                target_role="passive",
                request_timeout_seconds=300.0,
            ),
        ),
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._run_vm_ha_operator_command",
        lambda **_kwargs: [
            {
                "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
                "cluster_id": "cluster-a",
                "node_id": "node-passive",
                "generation_id": "a" * 64,
                "requested_at": 10.0,
            }
        ],
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._wait_for_vm_ha_planned_transfer",
        lambda **_kwargs: (_ for _ in ()).throw(
            _VMHAPlannedRedundancyRestorationError(
                "compute-start-failed",
                cutover_seconds=41.2,
                restoration_seconds=32.2,
                total_seconds=73.4,
            )
        ),
    )

    result = CliRunner().invoke(
        app,
        ["failover", "vm", "--local-config-file", str(config_path)],
    )

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == (
        "Failing over to the passive VM...\n"
        "Failover cutover succeeded in 41.2s, but standby restoration failed after "
        "32.2s (73.4s total): compute-start-failed. Run 'nebius-vpngw apply "
        "--local-config-file <file>' to recover the blocked standby restoration.\n"
    )
    assert "done successfully" not in result.stderr


def _planned_transfer_observer_test_context(
    *,
    status_reader: t.Callable[[], dict[str, t.Any]],
    cloud_reader: t.Callable[[], t.Any],
    standby_status_reader: t.Callable[[], dict[str, t.Any]],
    timeout_seconds: float = 2.0,
) -> _VMHAPlannedTerminalContext:
    return _VMHAPlannedTerminalContext(
        target_role="active",
        former_role="passive",
        target_member=SimpleNamespace(node_id="node-active"),
        former_member=SimpleNamespace(node_id="node-passive"),
        target_owner=AllocationOwner("compute-active", "eth0"),
        allocation_id="allocation-a",
        runtime_binding=SimpleNamespace(),
        status_reader=status_reader,
        standby_status_reader=standby_status_reader,
        cloud_reader=cloud_reader,
        request_timeout_seconds=timeout_seconds,
        cutover_timeout_seconds=timeout_seconds,
        restoration_timeout_seconds=timeout_seconds,
    )


def _planned_reproof_test_entry(
    sequence: int,
    action: str,
    state: str,
    *,
    target_node_id: str = "node-passive",
) -> dict[str, t.Any]:
    return {
        "sequence": sequence,
        "action": action,
        "state": state,
        "operation_id": f"boot-a:{sequence}:{action}:{target_node_id}",
        "boot_id": "boot-a",
        "ownership_epoch": "7",
        "recorded_at": float(sequence),
        "error_type": None,
    }


def _planned_reproof_test_progress(
    fingerprint: str,
    history: list[dict[str, t.Any]],
    *,
    target_role: str = "passive",
) -> dict[str, t.Any]:
    former_role = "passive" if target_role == "active" else "active"
    return {
        "schema": "nebius-vpngw/vm-ha-transfer-progress-v1",
        "cluster_id": "cluster-a",
        "candidate_node_id": f"node-{target_role}",
        "former_owner_node_id": f"node-{former_role}",
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "b" * 64,
            "static_routes": "c" * 64,
            "bgp_policy": "d" * 64,
        },
        "route_runtime_id": "route-runtime-a",
        "intent": "planned-failback" if target_role == "active" else "planned-failover",
        "request_fingerprint": fingerprint,
        "first_operation_id": f"boot-a:1:stop-former-owner:node-{former_role}",
        "ownership_incarnation": 1,
        "history": history,
    }


def _planned_reproof_test_context(
    *,
    status_reader: t.Callable[[], dict[str, t.Any]],
    cloud_reader: t.Callable[[], t.Any],
    standby_status_reader: t.Callable[[], dict[str, t.Any]],
    target_role: str = "passive",
    cutover_timeout_seconds: float = 600.0,
    restoration_timeout_seconds: float = 300.0,
) -> _VMHAPlannedTerminalContext:
    former_role = "passive" if target_role == "active" else "active"
    return _VMHAPlannedTerminalContext(
        target_role=target_role,
        former_role=former_role,
        target_member=SimpleNamespace(
            node_id=f"node-{target_role}",
            compute_id=f"compute-{target_role}",
            network_interface_name="eth0",
        ),
        former_member=SimpleNamespace(
            node_id=f"node-{former_role}",
            compute_id=f"compute-{former_role}",
            network_interface_name="eth0",
        ),
        target_owner=AllocationOwner(f"compute-{target_role}", "eth0"),
        allocation_id="allocation-a",
        runtime_binding=SimpleNamespace(
            shared_allocation_id="allocation-a",
            generation_id="a" * 64,
            configuration_digest="b" * 64,
            static_routes_digest="c" * 64,
            bgp_policy_digest="d" * 64,
            route_runtime_id="route-runtime-a",
        ),
        status_reader=status_reader,
        standby_status_reader=standby_status_reader,
        cloud_reader=cloud_reader,
        request_timeout_seconds=300.0,
        cutover_timeout_seconds=cutover_timeout_seconds,
        restoration_timeout_seconds=restoration_timeout_seconds,
    )


@pytest.mark.parametrize(
    "error",
    (
        OSError("sensitive local path"),
        subprocess.TimeoutExpired("sensitive command", 5.0),
        _VMHAAgentStatusStale("sensitive stale identity"),
        _VMHARemoteAgentUnavailable("sensitive remote output"),
    ),
)
def test_planned_terminal_agent_reader_closes_retry_safe_failures(
    error: BaseException,
) -> None:
    with pytest.raises(_VMHAPlannedTerminalObservationUnavailable) as failure:
        _read_vm_ha_planned_terminal_agent(
            lambda: (_ for _ in ()).throw(error),
            source="target-agent",
            mismatch_message="wrong cardinality",
        )

    assert failure.value.source == "target-agent"
    assert "sensitive" not in str(failure.value)


@pytest.mark.parametrize(
    "error",
    (
        TimeoutError("sensitive timeout"),
        ConnectionError("sensitive endpoint"),
        RetryableHACloudError("sensitive retry detail"),
        AmbiguousHACloudError("sensitive ambiguous detail"),
    ),
)
def test_planned_terminal_cloud_reader_closes_retry_safe_failures(
    error: BaseException,
) -> None:
    with pytest.raises(_VMHAPlannedTerminalObservationUnavailable) as failure:
        _read_vm_ha_planned_terminal_cloud(lambda: (_ for _ in ()).throw(error))

    assert failure.value.source == "cloud"
    assert "sensitive" not in str(failure.value)


def test_planned_terminal_readers_keep_permanent_and_malformed_failures_immediate() -> None:
    with pytest.raises(_VMHAAgentStatusPermanent, match="foreign identity"):
        _read_vm_ha_planned_terminal_agent(
            lambda: (_ for _ in ()).throw(_VMHAAgentStatusPermanent("foreign identity")),
            source="target-agent",
            mismatch_message="wrong cardinality",
        )
    with pytest.raises(RuntimeError, match="wrong cardinality"):
        _read_vm_ha_planned_terminal_agent(
            lambda: [],
            source="target-agent",
            mismatch_message="wrong cardinality",
        )
    with pytest.raises(PermanentHACloudError, match="invalid resource"):
        _read_vm_ha_planned_terminal_cloud(
            lambda: (_ for _ in ()).throw(PermanentHACloudError("invalid resource"))
        )


@pytest.mark.parametrize("guard_mode", ("active", "blocked"))
def test_planned_reproof_predicate_rejects_foreign_or_unsafe_evidence(guard_mode: str) -> None:
    request = {
        "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-passive",
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }
    fingerprint = planned_request_fingerprint(request)
    initial_progress = _planned_reproof_test_progress(
        fingerprint,
        [_planned_reproof_test_entry(1, "enable-active", "completed")],
    )
    blocked = {
        "state": "blocked",
        "promotion_committed": False,
        "data_plane_mode": guard_mode,
        "apply_locked": False,
        "reasons": ["local-ownership-lacks-establishment-proof"],
        "pending_operation_id": "boot-a:2:disable-active:node-passive",
        "transfer_progress": initial_progress,
    }
    context = _planned_reproof_test_context(
        status_reader=lambda: {},
        cloud_reader=lambda: None,
        standby_status_reader=lambda: {},
    )

    assert _vm_ha_planned_reproof_converging(
        blocked,
        context=context,
        request_fingerprint=fingerprint,
    )
    for rejected in (
        {**blocked, "apply_locked": True},
        {**blocked, "data_plane_mode": "passive"},
        {**blocked, "transfer_progress": None},
        {**blocked, "pending_operation_id": None},
        {**blocked, "reasons": ["controller-step-failed"]},
        {
            **blocked,
            "reasons": ["local-ownership-lacks-establishment-proof", "controller-step-failed"],
        },
        {**blocked, "pending_operation_id": "boot-a:2:disable-active:node-active"},
        {
            **blocked,
            "transfer_progress": {
                **initial_progress,
                "request_fingerprint": "f" * 64,
            },
        },
        {**blocked, "promotion_committed": True},
    ):
        assert not _vm_ha_planned_reproof_converging(
            rejected,
            context=context,
            request_fingerprint=fingerprint,
        )

    detach = _planned_reproof_test_entry(
        2,
        "detach-candidate-for-reproof",
        "attempting",
    )
    detaching = {
        "state": "ownership-transfer",
        "promotion_committed": False,
        "data_plane_mode": "passive",
        "apply_locked": False,
        "reasons": ["candidate-attachment-requires-reproof"],
        "pending_operation_id": detach["operation_id"],
        "transfer_progress": _planned_reproof_test_progress(
            fingerprint,
            [*initial_progress["history"], detach],
        ),
    }
    assert _vm_ha_planned_reproof_converging(
        detaching,
        context=context,
        request_fingerprint=fingerprint,
    )
    assert not _vm_ha_planned_reproof_converging(
        {**detaching, "data_plane_mode": "active"},
        context=context,
        request_fingerprint=fingerprint,
    )


@pytest.mark.parametrize("target_role", ("active", "passive"))
@pytest.mark.parametrize("race", ("cloud", "final-agent"))
@pytest.mark.parametrize("guard_mode", ("active", "blocked"))
def test_planned_transfer_observes_exact_reproof_before_terminal_cutover(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    race: str,
    target_role: str,
    guard_mode: str,
) -> None:
    from nebius_vpngw.agent.main import _project_current_vm_ha_status

    operation = "failback" if target_role == "active" else "failover"
    target_node_id = f"node-{target_role}"
    request = {
        "schema": f"nebius-vpngw/vm-ha-manual-{operation}-v1",
        "cluster_id": "cluster-a",
        "node_id": target_node_id,
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }
    fingerprint = planned_request_fingerprint(request)
    initial_entry = _planned_reproof_test_entry(
        1,
        "enable-active",
        "completed",
        target_node_id=target_node_id,
    )
    initial_progress = _planned_reproof_test_progress(
        fingerprint,
        [initial_entry],
        target_role=target_role,
    )

    def bridge_record(
        *, state: str, data_plane_mode: str, reason: str, pending: str
    ) -> dict[str, t.Any]:
        return {
            "state": state,
            "promotion_committed": False,
            "data_plane_mode": data_plane_mode,
            "apply_locked": False,
            "reasons": [reason],
            "pending_operation_id": pending,
            "transfer_progress": initial_progress,
        }

    reproof_actions = (
        ("detach-candidate-for-reproof", "ownership-transfer"),
        ("attach-candidate", "ownership-transfer"),
        ("confirm-candidate-ownership", "promoting"),
        ("reconcile-routes", "promoting"),
        ("enable-active", "promoting"),
    )
    completed: list[dict[str, t.Any]] = [initial_entry]
    reproof_records: list[dict[str, t.Any]] = []
    for sequence, (action, state) in enumerate(reproof_actions, start=2):
        attempt = _planned_reproof_test_entry(
            sequence,
            action,
            "attempting",
            target_node_id=target_node_id,
        )
        reproof_records.append(
            {
                "state": state,
                "promotion_committed": False,
                "data_plane_mode": "passive",
                "apply_locked": False,
                "reasons": ["candidate-attachment-requires-reproof"],
                "pending_operation_id": attempt["operation_id"],
                "transfer_progress": _planned_reproof_test_progress(
                    fingerprint,
                    [*completed, attempt],
                    target_role=target_role,
                ),
            }
        )
        completed.append({**attempt, "state": "completed"})

    route_receipt = {
        "owner_node_id": target_node_id,
        "allocation_id": "allocation-a",
        "route_runtime_id": "route-runtime-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "b" * 64,
            "static_routes": "c" * 64,
            "bgp_policy": "d" * 64,
        },
        "operation_id": "route-operation",
        "ownership_epoch": "7",
        "ownership_incarnation": 1,
    }
    terminal = {
        "promotion_committed": True,
        "state": "active",
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": target_node_id,
        "former_owner_compute_state": "stopped",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "apply_locked": False,
        "pending_operation_id": None,
        "guard_boot_id": "boot-a",
        "controller_ready_boot_id": "boot-a",
        "ownership_epoch": "7",
        "route_reconciliation": route_receipt,
    }
    restored = {
        **terminal,
        "former_owner_compute_state": "running",
        "rearm_phase": "running",
        "redundancy_ready": True,
    }
    blocked = bridge_record(
        state="blocked",
        data_plane_mode="active",
        reason="local-ownership-lacks-establishment-proof",
        pending=f"boot-a:2:disable-active:{target_node_id}",
    )
    # The guard is updated by the effect before the next controller status
    # publication. Exercise the real projection of that intermediate state.
    blocked["guard_boot_id"] = "boot-a"
    blocked = _project_current_vm_ha_status(
        blocked,
        state_dir=tmp_path,
        guard={"guard_boot_id": "boot-a", "data_plane_mode": guard_mode},
        current_boot_id="boot-a",
        clock=lambda: 0.0,
    )
    assert blocked["data_plane_mode"] == guard_mode
    passive = bridge_record(
        state="normal",
        data_plane_mode="blocked",
        reason="non-owner-must-remain-passive",
        pending=f"boot-a:3:enter-passive:{target_node_id}",
    )
    status_records = iter(
        [
            terminal,
            blocked,
            passive,
            *reproof_records,
            terminal,
            terminal,
            restored,
            restored,
        ]
    )
    matching_cloud = SimpleNamespace(
        allocation=SimpleNamespace(owner=AllocationOwner(f"compute-{target_role}", "eth0")),
        former=_manual_failback_compute(
            state=(
                InstanceCloudState.RUNNING
                if target_role == "active"
                else InstanceCloudState.STOPPED
            ),
            alias_present=target_role == "active",
            revision="42",
            allocation_id="allocation-a",
        ),
        candidate=_manual_failback_compute(
            state=(
                InstanceCloudState.RUNNING
                if target_role == "passive"
                else InstanceCloudState.STOPPED
            ),
            alias_present=target_role == "passive",
            revision="42",
            allocation_id="allocation-a",
        ),
    )
    mismatching_cloud = SimpleNamespace(
        allocation=SimpleNamespace(owner=None),
        former=_manual_failback_compute(
            state=matching_cloud.former.state,
            alias_present=False,
            revision="42",
            allocation_id="allocation-a",
        ),
        candidate=_manual_failback_compute(
            state=matching_cloud.candidate.state,
            alias_present=False,
            revision="42",
            allocation_id="allocation-a",
        ),
    )
    restored_cloud = SimpleNamespace(
        allocation=matching_cloud.allocation,
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING,
            alias_present=target_role == "active",
            revision="42",
            allocation_id="allocation-a",
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.RUNNING,
            alias_present=target_role == "passive",
            revision="42",
            allocation_id="allocation-a",
        ),
    )
    cloud_records = iter(
        [
            mismatching_cloud if race == "cloud" else matching_cloud,
            matching_cloud,
            restored_cloud,
            restored_cloud,
        ]
    )
    standby = {
        "state": "normal",
        "standby_ready": True,
        "standby_readiness_reasons": [],
        "data_plane_mode": "passive",
        "observed_owner_node_id": target_node_id,
        "apply_locked": False,
        "pending_operation_id": None,
    }
    context = _planned_reproof_test_context(
        status_reader=lambda: next(status_records),
        cloud_reader=lambda: next(cloud_records),
        standby_status_reader=lambda: standby,
        target_role=target_role,
    )
    now = [0.0]

    completion = _wait_for_vm_ha_planned_transfer(
        context=context,
        operation_name=operation.title(),
        started_at=-350.0,
        request_fingerprint=fingerprint,
        clock=lambda: now[0],
        sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )

    assert completion.cutover_seconds == 357.0
    assert completion.restoration_seconds == 1.0
    assert completion.total_seconds == 358.0
    progress_output = capsys.readouterr().err
    assert "unassigning shared IP for ownership reproof" in progress_output
    assert progress_output.count("cutover completed") == 1
    assert "failed safely" not in progress_output


@pytest.mark.parametrize("guard_mode", ("active", "blocked"))
def test_planned_transfer_reproof_timeout_is_fixed_and_cannot_admit_late_proof(
    guard_mode: str,
) -> None:
    request = {
        "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-passive",
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }
    fingerprint = planned_request_fingerprint(request)
    progress = _planned_reproof_test_progress(
        fingerprint,
        [_planned_reproof_test_entry(1, "enable-active", "completed")],
    )
    now = [0.0]
    status_reads = 0

    def status_reader() -> dict[str, t.Any]:
        nonlocal status_reads
        status_reads += 1
        return {
            "state": "blocked",
            "promotion_committed": False,
            "data_plane_mode": guard_mode,
            "apply_locked": False,
            "reasons": ["local-ownership-lacks-establishment-proof"],
            "pending_operation_id": "boot-a:2:disable-active:node-passive",
            "transfer_progress": progress,
        }

    context = _planned_reproof_test_context(
        status_reader=status_reader,
        cloud_reader=lambda: pytest.fail("deadline must precede terminal cloud proof"),
        standby_status_reader=lambda: pytest.fail("deadline must precede standby proof"),
        cutover_timeout_seconds=2.0,
    )

    with pytest.raises(_VMHAPlannedCutoverVerificationIncomplete) as failure:
        _wait_for_vm_ha_planned_transfer(
            context=context,
            operation_name="Failover",
            started_at=-58.0,
            request_fingerprint=fingerprint,
            clock=lambda: now[0],
            sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        )

    assert failure.value.elapsed_seconds == 60.0
    assert failure.value.budget_seconds == 2.0
    assert status_reads == 2


@pytest.mark.parametrize(
    ("reader_name", "failure_call"),
    (
        ("status", 1),
        ("status", 2),
        ("status", 3),
        ("cloud", 1),
        ("cloud", 2),
        ("cloud", 3),
        ("standby", 1),
        ("standby", 2),
    ),
)
def test_planned_transfer_retries_each_terminal_observer_within_phase_deadline(
    monkeypatch: pytest.MonkeyPatch,
    reader_name: str,
    failure_call: int,
) -> None:
    now = [0.0]
    calls = {"status": 0, "cloud": 0, "standby": 0}

    def read(name: str) -> dict[str, t.Any]:
        calls[name] += 1
        if name == reader_name and calls[name] == failure_call:
            source = "cloud" if name == "cloud" else f"{name}-agent"
            if source == "status-agent":
                source = "target-agent"
            raise _VMHAPlannedTerminalObservationUnavailable(t.cast(t.Any, source))
        return {}

    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_cutover_status_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_cutover_cloud_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_owner_redundancy_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_restored_cloud_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_standby_matches",
        lambda *_args, **_kwargs: True,
    )
    context = _planned_transfer_observer_test_context(
        status_reader=lambda: read("status"),
        cloud_reader=lambda: read("cloud"),
        standby_status_reader=lambda: read("standby"),
    )

    completion = _wait_for_vm_ha_planned_transfer(
        context=context,
        operation_name="Failback",
        started_at=0.0,
        clock=lambda: now[0],
        sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        poll_seconds=0.1,
    )

    assert completion.total_seconds < (
        context.cutover_timeout_seconds + context.restoration_timeout_seconds
    )
    assert calls[reader_name] > failure_call


@pytest.mark.parametrize(
    ("reader_name", "failure_call", "expected_error"),
    (
        ("status", 1, _VMHAPlannedCutoverVerificationUnavailable),
        ("status", 2, _VMHAPlannedCutoverVerificationUnavailable),
        ("cloud", 1, _VMHAPlannedCutoverVerificationUnavailable),
        ("status", 3, _VMHAPlannedRestorationVerificationUnavailable),
        ("cloud", 2, _VMHAPlannedRestorationVerificationUnavailable),
        ("cloud", 3, _VMHAPlannedRestorationVerificationUnavailable),
        ("standby", 1, _VMHAPlannedRestorationVerificationUnavailable),
        ("standby", 2, _VMHAPlannedRestorationVerificationUnavailable),
    ),
)
def test_planned_transfer_persistent_loss_at_each_terminal_read_is_unverified(
    monkeypatch: pytest.MonkeyPatch,
    reader_name: str,
    failure_call: int,
    expected_error: type[RuntimeError],
) -> None:
    now = [0.0]
    calls = {"status": 0, "cloud": 0, "standby": 0}

    def read(name: str) -> dict[str, t.Any]:
        calls[name] += 1
        if name == reader_name and calls[name] >= failure_call:
            source = "cloud" if name == "cloud" else f"{name}-agent"
            if source == "status-agent":
                source = "target-agent"
            raise _VMHAPlannedTerminalObservationUnavailable(t.cast(t.Any, source))
        return {}

    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_cutover_status_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_cutover_cloud_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_owner_redundancy_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_restored_cloud_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_standby_matches",
        lambda *_args, **_kwargs: True,
    )
    context = _planned_transfer_observer_test_context(
        timeout_seconds=1.0,
        status_reader=lambda: read("status"),
        cloud_reader=lambda: read("cloud"),
        standby_status_reader=lambda: read("standby"),
    )

    with pytest.raises(expected_error) as failure:
        _wait_for_vm_ha_planned_transfer(
            context=context,
            operation_name="Failback",
            started_at=0.0,
            clock=lambda: now[0],
            sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
            poll_seconds=0.25,
        )

    if isinstance(failure.value, _VMHAPlannedCutoverVerificationUnavailable):
        assert failure.value.elapsed_seconds == 1.0
    else:
        assert isinstance(
            failure.value,
            _VMHAPlannedRestorationVerificationUnavailable,
        )
        assert failure.value.cutover_seconds == 0.0
        assert failure.value.restoration_seconds == 1.0
        assert failure.value.total_seconds == 1.0


def test_planned_transfer_late_terminal_read_cannot_authorize_cutover(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    now = [0.0]
    status_calls = 0

    def status_reader() -> dict[str, t.Any]:
        nonlocal status_calls
        status_calls += 1
        if status_calls == 2:
            now[0] = 1.1
        return {}

    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_cutover_status_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_cutover_cloud_matches",
        lambda *_args, **_kwargs: True,
    )
    context = _planned_transfer_observer_test_context(
        timeout_seconds=1.0,
        status_reader=status_reader,
        cloud_reader=lambda: {},
        standby_status_reader=lambda: {},
    )

    with pytest.raises(RuntimeError, match="did not complete within 1.1s"):
        _wait_for_vm_ha_planned_transfer(
            context=context,
            operation_name="Failback",
            started_at=0.0,
            clock=lambda: now[0],
            sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        )

    assert "cutover completed" not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("target_role", "operation_name", "expected_progress"),
    (
        (
            "active",
            "Failback",
            "Failback in progress: 5.0s elapsed, cutting over...\n"
            "Failback cutover completed in 6.0s; restoring standby redundancy...\n"
            "Failback in progress: 8.0s elapsed, starting former owner as standby...\n"
            "Failback in progress: 12.0s elapsed, waiting for standby readiness...\n",
        ),
        (
            "passive",
            "Failover",
            "Failover in progress: 5.0s elapsed, cutting over...\n"
            "Failover cutover completed in 6.0s; restoring standby redundancy...\n"
            "Failover in progress: 8.0s elapsed, starting former owner as standby...\n"
            "Failover in progress: 12.0s elapsed, waiting for standby readiness...\n",
        ),
    ),
)
def test_planned_transfer_waits_for_committed_status_and_independent_cloud(
    capsys: pytest.CaptureFixture[str],
    target_role: str,
    operation_name: str,
    expected_progress: str,
) -> None:
    lifecycle = _lifecycle_state()
    members = {member.role: member for member in lifecycle.members}
    target = members[target_role]
    former_role = "passive" if target_role == "active" else "active"
    former = members[former_role]
    runtime_binding = SimpleNamespace(
        shared_allocation_id=lifecycle.allocation_id,
        route_runtime_id=lifecycle.route_runtime_id,
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest="b" * 64,
        bgp_policy_digest="c" * 64,
    )
    cutover_status = {
        "promotion_committed": True,
        "state": "active",
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": target.node_id,
        "former_owner_compute_state": "stopped",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "ownership_epoch": "42",
        "apply_locked": False,
        "pending_operation_id": None,
        "guard_boot_id": "boot-a",
        "controller_ready_boot_id": "boot-a",
        "route_reconciliation": {
            "owner_node_id": target.node_id,
            "allocation_id": lifecycle.allocation_id,
            "route_runtime_id": lifecycle.route_runtime_id,
            "generation_id": "a" * 64,
            "digests": {
                "configuration": "a" * 64,
                "static_routes": "b" * 64,
                "bgp_policy": "c" * 64,
            },
            "operation_id": "route-operation",
            "ownership_epoch": "42",
            "ownership_incarnation": 1,
        },
    }
    restored_status = {
        **cutover_status,
        "former_owner_compute_state": "running",
        "rearm_phase": "running",
        "redundancy_ready": True,
    }
    starting_status = {
        **cutover_status,
        "former_owner_compute_state": "transitional",
        "rearm_phase": "starting",
    }
    now = [0.0]

    def status_reader() -> dict[str, t.Any]:
        if now[0] < 6.0:
            return {"state": "promoting", "promotion_committed": False}
        if now[0] >= 12.0:
            return restored_status
        return starting_status if now[0] >= 8.0 else cutover_status

    def cloud_reader() -> t.Any:
        former_state = InstanceCloudState.RUNNING if now[0] >= 12.0 else InstanceCloudState.STOPPED
        active = _manual_failback_compute(
            state=InstanceCloudState.RUNNING if target_role == "active" else former_state,
            alias_present=target_role == "active",
            revision="42",
        )
        passive = _manual_failback_compute(
            state=InstanceCloudState.RUNNING if target_role == "passive" else former_state,
            alias_present=target_role == "passive",
            revision="42",
        )
        return SimpleNamespace(
            allocation=SimpleNamespace(
                owner=AllocationOwner(target.compute_id, target.network_interface_name)
            ),
            former=active,
            candidate=passive,
        )

    standby_status = {
        "state": "normal",
        "standby_ready": True,
        "standby_readiness_reasons": [],
        "data_plane_mode": "passive",
        "observed_owner_node_id": target.node_id,
        "apply_locked": False,
        "pending_operation_id": None,
    }
    context = _VMHAPlannedTerminalContext(
        target_role=target_role,
        former_role=former_role,
        target_member=target,
        former_member=former,
        target_owner=AllocationOwner(target.compute_id, target.network_interface_name),
        allocation_id=lifecycle.allocation_id,
        runtime_binding=runtime_binding,
        status_reader=status_reader,
        standby_status_reader=lambda: standby_status,
        cloud_reader=cloud_reader,
        request_timeout_seconds=20.0,
        cutover_timeout_seconds=20.0,
        restoration_timeout_seconds=20.0,
    )

    elapsed = _wait_for_vm_ha_planned_transfer(
        context=context,
        operation_name=operation_name,
        started_at=0.0,
        clock=lambda: now[0],
        sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )

    assert elapsed.cutover_seconds == 6.0
    assert elapsed.restoration_seconds == 6.0
    assert elapsed.total_seconds == 12.0
    assert capsys.readouterr().err == expected_progress


def test_planned_transfer_restoration_has_an_independent_deadline() -> None:
    lifecycle = _lifecycle_state()
    members = {member.role: member for member in lifecycle.members}
    target = members["active"]
    former = members["passive"]
    runtime_binding = SimpleNamespace(
        shared_allocation_id=lifecycle.allocation_id,
        route_runtime_id=lifecycle.route_runtime_id,
        generation_id="a" * 64,
        configuration_digest="a" * 64,
        static_routes_digest="b" * 64,
        bgp_policy_digest="c" * 64,
    )
    cutover_status = {
        "promotion_committed": True,
        "state": "active",
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": target.node_id,
        "former_owner_compute_state": "stopped",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "ownership_epoch": "42",
        "apply_locked": False,
        "pending_operation_id": None,
        "guard_boot_id": "boot-a",
        "controller_ready_boot_id": "boot-a",
        "route_reconciliation": {
            "owner_node_id": target.node_id,
            "allocation_id": lifecycle.allocation_id,
            "route_runtime_id": lifecycle.route_runtime_id,
            "generation_id": "a" * 64,
            "digests": {
                "configuration": "a" * 64,
                "static_routes": "b" * 64,
                "bgp_policy": "c" * 64,
            },
            "operation_id": "route-operation",
            "ownership_epoch": "42",
            "ownership_incarnation": 1,
        },
    }
    restored_status = {
        **cutover_status,
        "former_owner_compute_state": "running",
        "rearm_phase": "running",
        "redundancy_ready": True,
    }
    now = [0.0]

    def status_reader() -> dict[str, t.Any]:
        if now[0] < 1.0:
            return {"state": "promoting", "promotion_committed": False}
        return restored_status if now[0] >= 2.5 else cutover_status

    def cloud_reader() -> t.Any:
        former_state = InstanceCloudState.RUNNING if now[0] >= 2.5 else InstanceCloudState.STOPPED
        return SimpleNamespace(
            allocation=SimpleNamespace(
                owner=AllocationOwner(target.compute_id, target.network_interface_name)
            ),
            former=_manual_failback_compute(
                state=InstanceCloudState.RUNNING,
                alias_present=True,
                revision="42",
            ),
            candidate=_manual_failback_compute(
                state=former_state,
                alias_present=False,
                revision="42",
            ),
        )

    context = _VMHAPlannedTerminalContext(
        target_role="active",
        former_role="passive",
        target_member=target,
        former_member=former,
        target_owner=AllocationOwner(target.compute_id, target.network_interface_name),
        allocation_id=lifecycle.allocation_id,
        runtime_binding=runtime_binding,
        status_reader=status_reader,
        standby_status_reader=lambda: {
            "state": "normal",
            "standby_ready": True,
            "standby_readiness_reasons": [],
            "data_plane_mode": "passive",
            "observed_owner_node_id": target.node_id,
            "apply_locked": False,
            "pending_operation_id": None,
        },
        cloud_reader=cloud_reader,
        request_timeout_seconds=2.0,
        cutover_timeout_seconds=2.0,
        restoration_timeout_seconds=2.0,
    )

    completion = _wait_for_vm_ha_planned_transfer(
        context=context,
        operation_name="Failback",
        started_at=0.0,
        clock=lambda: now[0],
        sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        poll_seconds=0.5,
    )

    assert completion.cutover_seconds == 1.0
    assert completion.restoration_seconds == 1.5
    assert completion.total_seconds == 2.5


def test_planned_transfer_reader_latency_reports_background_restoration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [0.0]
    reads = 0

    def status_reader() -> dict[str, t.Any]:
        nonlocal reads
        reads += 1
        if reads == 3:
            now[0] = 1.1
        return {}

    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_cutover_status_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_cutover_cloud_matches",
        lambda *_args, **_kwargs: True,
    )
    monkeypatch.setattr(
        "nebius_vpngw.cli._vm_ha_planned_owner_redundancy_matches",
        lambda *_args, **_kwargs: False,
    )
    context = _VMHAPlannedTerminalContext(
        target_role="active",
        former_role="passive",
        target_member=SimpleNamespace(node_id="node-active"),
        former_member=SimpleNamespace(node_id="node-passive"),
        target_owner=AllocationOwner("compute-active", "eth0"),
        allocation_id="allocation-a",
        runtime_binding=SimpleNamespace(),
        status_reader=status_reader,
        standby_status_reader=lambda: {},
        cloud_reader=lambda: SimpleNamespace(),
        request_timeout_seconds=1.0,
        cutover_timeout_seconds=1.0,
        restoration_timeout_seconds=1.0,
    )

    with pytest.raises(_VMHAPlannedRedundancyRestorationError) as timeout:
        _wait_for_vm_ha_planned_transfer(
            context=context,
            operation_name="Failback",
            started_at=0.0,
            clock=lambda: now[0],
            sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
            poll_seconds=0.5,
        )

    assert timeout.value.background_continues is True


def test_planned_transfer_waits_through_exact_controller_effect_retry(
    capsys: pytest.CaptureFixture[str],
) -> None:
    request = {
        "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-passive",
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }
    fingerprint = planned_request_fingerprint(request)
    lifecycle = _lifecycle_state()
    members = {member.role: member for member in lifecycle.members}
    target = members["passive"]
    former = members["active"]
    runtime_binding = SimpleNamespace(
        shared_allocation_id=lifecycle.allocation_id,
        generation_id="a" * 64,
        configuration_digest="b" * 64,
        static_routes_digest="c" * 64,
        bgp_policy_digest="d" * 64,
        route_runtime_id=lifecycle.route_runtime_id,
    )
    operation_id = "boot-a:1:stop-former-owner:node-active"
    base_progress = {
        "schema": "nebius-vpngw/vm-ha-transfer-progress-v1",
        "cluster_id": "cluster-a",
        "candidate_node_id": target.node_id,
        "former_owner_node_id": former.node_id,
        "allocation_id": lifecycle.allocation_id,
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "b" * 64,
            "static_routes": "c" * 64,
            "bgp_policy": "d" * 64,
        },
        "route_runtime_id": lifecycle.route_runtime_id,
        "intent": "planned-failover",
        "request_fingerprint": fingerprint,
        "first_operation_id": operation_id,
        "ownership_incarnation": 1,
    }
    attempt = {
        "sequence": 1,
        "action": "stop-former-owner",
        "state": "attempting",
        "operation_id": operation_id,
        "boot_id": "boot-a",
        "ownership_epoch": "7",
        "recorded_at": 10.0,
        "error_type": None,
    }
    failure = {
        **attempt,
        "sequence": 2,
        "state": "failed",
        "recorded_at": 11.0,
        "error_type": "effect-failed",
    }
    retry = {**attempt, "sequence": 3, "recorded_at": 12.0}
    cutover_status = {
        "promotion_committed": True,
        "state": "active",
        "promotion_ready": True,
        "data_plane_mode": "active",
        "observed_owner_node_id": target.node_id,
        "former_owner_compute_state": "stopped",
        "former_attachment_absent": True,
        "candidate_attachment_exact": True,
        "ownership_re_read_exact": True,
        "ownership_epoch": "42",
        "apply_locked": False,
        "pending_operation_id": None,
        "guard_boot_id": "boot-a",
        "controller_ready_boot_id": "boot-a",
        "route_reconciliation": {
            "owner_node_id": target.node_id,
            "allocation_id": lifecycle.allocation_id,
            "route_runtime_id": lifecycle.route_runtime_id,
            "generation_id": "a" * 64,
            "digests": {
                "configuration": "b" * 64,
                "static_routes": "c" * 64,
                "bgp_policy": "d" * 64,
            },
            "operation_id": "route-operation",
            "ownership_epoch": "42",
            "ownership_incarnation": 1,
        },
    }
    restored_status = {
        **cutover_status,
        "former_owner_compute_state": "running",
        "rearm_phase": "running",
        "redundancy_ready": True,
    }
    now = [0.0]

    def status_reader() -> dict[str, t.Any]:
        if now[0] < 1.0:
            return {
                "state": "promoting",
                "promotion_committed": False,
                "pending_operation_id": operation_id,
                "transfer_progress": {**base_progress, "history": [attempt]},
            }
        if now[0] < 2.0:
            return {
                "state": "blocked",
                "reasons": ["controller-step-failed"],
                "pending_operation_id": operation_id,
                "transfer_progress": {
                    **base_progress,
                    "history": [attempt, failure],
                },
            }
        if now[0] < 3.0:
            return {
                "state": "promoting",
                "promotion_committed": False,
                "pending_operation_id": operation_id,
                "transfer_progress": {
                    **base_progress,
                    "history": [attempt, failure, retry],
                },
            }
        return restored_status if now[0] >= 4.0 else cutover_status

    def cloud_reader() -> t.Any:
        former_state = InstanceCloudState.RUNNING if now[0] >= 4.0 else InstanceCloudState.STOPPED
        return SimpleNamespace(
            allocation=SimpleNamespace(
                owner=AllocationOwner(target.compute_id, target.network_interface_name)
            ),
            former=_manual_failback_compute(
                state=former_state,
                alias_present=False,
                revision="42",
            ),
            candidate=_manual_failback_compute(
                state=InstanceCloudState.RUNNING,
                alias_present=True,
                revision="42",
            ),
        )

    context = _VMHAPlannedTerminalContext(
        target_role="passive",
        former_role="active",
        target_member=target,
        former_member=former,
        target_owner=AllocationOwner(target.compute_id, target.network_interface_name),
        allocation_id=lifecycle.allocation_id,
        runtime_binding=runtime_binding,
        status_reader=status_reader,
        standby_status_reader=lambda: {
            "state": "normal",
            "standby_ready": True,
            "standby_readiness_reasons": [],
            "data_plane_mode": "passive",
            "observed_owner_node_id": target.node_id,
            "apply_locked": False,
            "pending_operation_id": None,
        },
        cloud_reader=cloud_reader,
        request_timeout_seconds=10.0,
        cutover_timeout_seconds=10.0,
        restoration_timeout_seconds=10.0,
    )

    completion = _wait_for_vm_ha_planned_transfer(
        context=context,
        operation_name="Failover",
        started_at=0.0,
        request_fingerprint=fingerprint,
        clock=lambda: now[0],
        sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        poll_seconds=0.5,
    )

    assert completion.cutover_seconds == 3.0
    assert completion.restoration_seconds == 1.0
    assert completion.total_seconds == 4.0
    assert capsys.readouterr().err == (
        "Failover in progress: 0.0s elapsed, stopping current owner...\n"
        "Failover in progress: 1.0s elapsed, stopping current owner failed; "
        "forwarding remains fenced while the controller retries...\n"
        "Failover in progress: 2.0s elapsed, stopping current owner...\n"
        "Failover cutover completed in 3.0s; restoring standby redundancy...\n"
        "Failover in progress: 4.0s elapsed, waiting for standby readiness...\n"
    )


def test_planned_transfer_requires_exact_owned_retry_evidence_and_stays_bounded() -> None:
    fingerprint = "e" * 64
    operation_id = "boot-a:1:stop-former-owner:node-active"
    failed_entry = {
        "sequence": 1,
        "action": "stop-former-owner",
        "state": "failed",
        "operation_id": operation_id,
        "boot_id": "boot-a",
        "ownership_epoch": "7",
        "recorded_at": 10.0,
        "error_type": "effect-failed",
    }
    transfer_progress = {
        "schema": "nebius-vpngw/vm-ha-transfer-progress-v1",
        "cluster_id": "cluster-a",
        "candidate_node_id": "node-passive",
        "former_owner_node_id": "node-active",
        "allocation_id": "shared-private",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "b" * 64,
            "static_routes": "c" * 64,
            "bgp_policy": "d" * 64,
        },
        "route_runtime_id": "route-runtime-a",
        "intent": "planned-failover",
        "request_fingerprint": fingerprint,
        "first_operation_id": operation_id,
        "ownership_incarnation": 1,
        "history": [failed_entry],
    }
    record = {
        "pending_operation_id": "boot-a:2:stop-former-owner:node-active",
        "transfer_progress": transfer_progress,
    }
    context = _VMHAPlannedTerminalContext(
        target_role="passive",
        former_role="active",
        target_member=SimpleNamespace(node_id="node-passive"),
        former_member=SimpleNamespace(node_id="node-active"),
        target_owner=AllocationOwner("compute-1", "eth0"),
        allocation_id="shared-private",
        runtime_binding=SimpleNamespace(
            generation_id="a" * 64,
            configuration_digest="b" * 64,
            static_routes_digest="c" * 64,
            bgp_policy_digest="d" * 64,
            route_runtime_id="route-runtime-a",
        ),
        status_reader=lambda: {},
        standby_status_reader=lambda: {},
        cloud_reader=lambda: None,
        request_timeout_seconds=10.0,
        cutover_timeout_seconds=10.0,
        restoration_timeout_seconds=10.0,
    )

    unowned = _vm_ha_planned_progress_observation(
        record,
        context=context,
        request_fingerprint=fingerprint,
        after_sequence=0,
    )
    foreign = _vm_ha_planned_progress_observation(
        record,
        context=context,
        request_fingerprint="f" * 64,
        after_sequence=0,
    )
    mislabeled_operation_id = "boot-a:1:attach-candidate:node-passive"
    mislabeled_record = {
        **record,
        "pending_operation_id": mislabeled_operation_id,
        "transfer_progress": {
            **transfer_progress,
            "history": [{**failed_entry, "operation_id": mislabeled_operation_id}],
        },
    }
    mislabeled = _vm_ha_planned_progress_observation(
        mislabeled_record,
        context=context,
        request_fingerprint=fingerprint,
        after_sequence=0,
    )
    owned_record = {
        **record,
        "state": "blocked",
        "reasons": ["controller-step-failed"],
        "pending_operation_id": operation_id,
    }
    malformed_record = {
        **owned_record,
        "transfer_progress": {**transfer_progress, "schema": "malformed"},
    }
    stale_boot_record = {
        **owned_record,
        "transfer_progress": {
            **transfer_progress,
            "history": [{**failed_entry, "boot_id": "boot-b"}],
        },
    }
    now = [0.0]

    assert unowned is not None
    assert unowned.retryable_failure is None
    assert foreign is None
    assert mislabeled is not None
    assert mislabeled.retryable_failure is None
    assert (
        _vm_ha_planned_progress_observation(
            malformed_record,
            context=context,
            request_fingerprint=fingerprint,
            after_sequence=0,
        )
        is None
    )
    stale_boot = _vm_ha_planned_progress_observation(
        stale_boot_record,
        context=context,
        request_fingerprint=fingerprint,
        after_sequence=0,
    )
    assert stale_boot is not None
    assert stale_boot.retryable_failure is None
    for rejected_record in (malformed_record, stale_boot_record):
        with pytest.raises(RuntimeError, match="controller-step-failed") as rejected:
            _wait_for_vm_ha_planned_transfer(
                context=replace(
                    context,
                    status_reader=lambda record=rejected_record: record,
                    standby_status_reader=lambda: pytest.fail(
                        "rejected retry evidence cannot reach standby proof"
                    ),
                    cloud_reader=lambda: pytest.fail(
                        "rejected retry evidence cannot reach cloud proof"
                    ),
                ),
                operation_name="Failover",
                started_at=0.0,
                request_fingerprint=fingerprint,
                clock=lambda: 0.0,
                sleeper=lambda _seconds: pytest.fail(
                    "rejected retry evidence must fail immediately"
                ),
            )
        assert "Forwarding remains fenced" in str(rejected.value)
    with pytest.raises(RuntimeError, match="still retrying stopping current owner") as timeout:
        _wait_for_vm_ha_planned_transfer(
            context=replace(
                context,
                cutover_timeout_seconds=1.0,
                status_reader=lambda: owned_record,
                standby_status_reader=lambda: pytest.fail(
                    "retry deadline must precede standby proof"
                ),
                cloud_reader=lambda: pytest.fail("retry deadline must precede cloud proof"),
            ),
            operation_name="Failover",
            started_at=0.0,
            request_fingerprint=fingerprint,
            clock=lambda: now[0],
            sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        )
    assert "Forwarding remains fenced" in str(timeout.value)

    now[0] = 0.0

    def slow_status_reader() -> dict[str, t.Any]:
        now[0] = 1.1
        return owned_record

    with pytest.raises(RuntimeError, match="still retrying stopping current owner") as timeout:
        _wait_for_vm_ha_planned_transfer(
            context=replace(
                context,
                cutover_timeout_seconds=1.0,
                status_reader=slow_status_reader,
                standby_status_reader=lambda: pytest.fail(
                    "retry deadline must precede standby proof"
                ),
                cloud_reader=lambda: pytest.fail("retry deadline must precede cloud proof"),
            ),
            operation_name="Failover",
            started_at=0.0,
            request_fingerprint=fingerprint,
            clock=lambda: now[0],
            sleeper=lambda _seconds: pytest.fail(
                "a status read that reaches the deadline must not sleep"
            ),
        )
    assert "Forwarding remains fenced" in str(timeout.value)


def test_planned_transfer_reports_exact_lineage_bound_phase_changes_immediately(
    capsys: pytest.CaptureFixture[str],
) -> None:
    request = {
        "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-passive",
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }
    fingerprint = planned_request_fingerprint(request)
    target = SimpleNamespace(node_id="node-passive")
    former = SimpleNamespace(node_id="node-active")
    runtime_binding = SimpleNamespace(
        generation_id="a" * 64,
        configuration_digest="b" * 64,
        static_routes_digest="c" * 64,
        bgp_policy_digest="d" * 64,
        route_runtime_id="route-runtime-a",
    )
    base_progress = {
        "schema": "nebius-vpngw/vm-ha-transfer-progress-v1",
        "cluster_id": "cluster-a",
        "candidate_node_id": target.node_id,
        "former_owner_node_id": former.node_id,
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "b" * 64,
            "static_routes": "c" * 64,
            "bgp_policy": "d" * 64,
        },
        "route_runtime_id": "route-runtime-a",
        "intent": "planned-failover",
        "request_fingerprint": fingerprint,
        "first_operation_id": "boot-a:1:stop-former-owner:node-active",
        "ownership_incarnation": 1,
    }
    stop_attempt = {
        "sequence": 1,
        "action": "stop-former-owner",
        "state": "attempting",
        "operation_id": "boot-a:1:stop-former-owner:node-active",
        "boot_id": "boot-a",
        "ownership_epoch": "7",
        "recorded_at": 10.0,
        "error_type": None,
    }
    stop_complete = {**stop_attempt, "sequence": 2, "state": "completed", "recorded_at": 11.0}
    detach_attempt = {
        **stop_attempt,
        "sequence": 3,
        "action": "detach-former-attachment",
        "state": "attempting",
        "operation_id": "boot-a:2:detach-former-attachment:node-active",
        "recorded_at": 12.0,
    }
    now = [0.0]

    def status_reader() -> dict[str, t.Any]:
        if now[0] >= 2.0:
            return {"state": "blocked", "reasons": ["controller-step-failed"]}
        history = [stop_attempt] if now[0] < 1.0 else [stop_attempt, stop_complete, detach_attempt]
        return {
            "state": "promoting",
            "promotion_committed": False,
            "transfer_progress": {**base_progress, "history": history},
        }

    context = _VMHAPlannedTerminalContext(
        target_role="passive",
        former_role="active",
        target_member=target,
        former_member=former,
        target_owner=AllocationOwner("compute-passive", "eth0"),
        allocation_id="allocation-a",
        runtime_binding=runtime_binding,
        status_reader=status_reader,
        standby_status_reader=lambda: pytest.fail("blocked trial cannot reach standby"),
        cloud_reader=lambda: pytest.fail("blocked trial cannot reach terminal cloud proof"),
        request_timeout_seconds=10.0,
        cutover_timeout_seconds=10.0,
        restoration_timeout_seconds=10.0,
    )

    with pytest.raises(RuntimeError, match="controller-step-failed"):
        _wait_for_vm_ha_planned_transfer(
            context=context,
            operation_name="Failover",
            started_at=0.0,
            request_fingerprint=fingerprint,
            clock=lambda: now[0],
            sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        )

    assert capsys.readouterr().err == (
        "Failover in progress: 0.0s elapsed, stopping current owner...\n"
        "Failover in progress: 1.0s elapsed, unassigning shared IP...\n"
    )


def test_planned_transfer_falls_back_after_fine_progress_disappears(
    capsys: pytest.CaptureFixture[str],
) -> None:
    request = {
        "schema": "nebius-vpngw/vm-ha-manual-failover-v1",
        "cluster_id": "cluster-a",
        "node_id": "node-passive",
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }
    fingerprint = planned_request_fingerprint(request)
    target = SimpleNamespace(node_id="node-passive")
    former = SimpleNamespace(node_id="node-active")
    runtime_binding = SimpleNamespace(
        generation_id="a" * 64,
        configuration_digest="b" * 64,
        static_routes_digest="c" * 64,
        bgp_policy_digest="d" * 64,
        route_runtime_id="route-runtime-a",
    )
    progress = {
        "schema": "nebius-vpngw/vm-ha-transfer-progress-v1",
        "cluster_id": "cluster-a",
        "candidate_node_id": target.node_id,
        "former_owner_node_id": former.node_id,
        "allocation_id": "allocation-a",
        "generation_id": "a" * 64,
        "digests": {
            "configuration": "b" * 64,
            "static_routes": "c" * 64,
            "bgp_policy": "d" * 64,
        },
        "route_runtime_id": "route-runtime-a",
        "intent": "planned-failover",
        "request_fingerprint": fingerprint,
        "first_operation_id": "boot-a:1:stop-former-owner:node-active",
        "ownership_incarnation": 1,
        "history": [
            {
                "sequence": 1,
                "action": "stop-former-owner",
                "state": "attempting",
                "operation_id": "boot-a:1:stop-former-owner:node-active",
                "boot_id": "boot-a",
                "ownership_epoch": "7",
                "recorded_at": 10.0,
                "error_type": None,
            }
        ],
    }
    now = [0.0]

    def status_reader() -> dict[str, t.Any]:
        if now[0] >= 6.0:
            return {"state": "blocked", "reasons": ["controller-step-failed"]}
        record: dict[str, t.Any] = {
            "state": "promoting",
            "promotion_committed": False,
        }
        if now[0] < 1.0:
            record["transfer_progress"] = progress
        return record

    context = _VMHAPlannedTerminalContext(
        target_role="passive",
        former_role="active",
        target_member=target,
        former_member=former,
        target_owner=AllocationOwner("compute-passive", "eth0"),
        allocation_id="allocation-a",
        runtime_binding=runtime_binding,
        status_reader=status_reader,
        standby_status_reader=lambda: pytest.fail("blocked trial cannot reach standby"),
        cloud_reader=lambda: pytest.fail("blocked trial cannot reach terminal cloud proof"),
        request_timeout_seconds=10.0,
        cutover_timeout_seconds=10.0,
        restoration_timeout_seconds=10.0,
    )

    with pytest.raises(RuntimeError, match="controller-step-failed"):
        _wait_for_vm_ha_planned_transfer(
            context=context,
            operation_name="Failover",
            started_at=0.0,
            request_fingerprint=fingerprint,
            clock=lambda: now[0],
            sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        )

    assert capsys.readouterr().err == (
        "Failover in progress: 0.0s elapsed, stopping current owner...\n"
        "Failover in progress: 5.0s elapsed, cutting over...\n"
    )


def test_planned_transfer_rejects_blocked_controller_without_success_wait() -> None:
    context = _VMHAPlannedTerminalContext(
        target_role="active",
        former_role="passive",
        target_member=SimpleNamespace(node_id="node-active"),
        former_member=SimpleNamespace(node_id="node-passive"),
        target_owner=AllocationOwner("compute-0", "eth0"),
        allocation_id="shared-private",
        runtime_binding=SimpleNamespace(),
        status_reader=lambda: {
            "state": "blocked",
            "reasons": ["controller-step-failed"],
        },
        standby_status_reader=lambda: pytest.fail(
            "blocked status must precede standby success proof"
        ),
        cloud_reader=lambda: pytest.fail("blocked status must precede cloud success proof"),
        request_timeout_seconds=20.0,
        cutover_timeout_seconds=20.0,
        restoration_timeout_seconds=20.0,
    )

    with pytest.raises(RuntimeError, match="controller-step-failed") as blocked:
        _wait_for_vm_ha_planned_transfer(
            context=context,
            operation_name="Failback",
            started_at=0.0,
            clock=lambda: 1.0,
            sleeper=lambda _seconds: None,
        )

    assert "Forwarding remains fenced" in str(blocked.value)
    assert "nebius-vpngw status --local-config-file <file>" in str(blocked.value)
    assert "journalctl -u nebius-vpngw-vm-ha.service" in str(blocked.value)


def test_planned_transfer_timeout_is_bounded() -> None:
    now = [0.0]
    context = _VMHAPlannedTerminalContext(
        target_role="active",
        former_role="passive",
        target_member=SimpleNamespace(node_id="node-active"),
        former_member=SimpleNamespace(node_id="node-passive"),
        target_owner=AllocationOwner("compute-0", "eth0"),
        allocation_id="shared-private",
        runtime_binding=SimpleNamespace(),
        status_reader=lambda: {"state": "promoting", "promotion_committed": False},
        standby_status_reader=lambda: pytest.fail("timeout must precede standby success proof"),
        cloud_reader=lambda: pytest.fail("timeout must precede cloud success proof"),
        request_timeout_seconds=2.0,
        cutover_timeout_seconds=2.0,
        restoration_timeout_seconds=2.0,
    )

    with pytest.raises(RuntimeError, match=r"within 2\.0s"):
        _wait_for_vm_ha_planned_transfer(
            context=context,
            operation_name="Failback",
            started_at=0.0,
            clock=lambda: now[0],
            sleeper=lambda seconds: now.__setitem__(0, now[0] + seconds),
        )


@pytest.mark.parametrize(
    "arguments",
    (
        ("vm-ha-failover",),
        ("vm-ha-failback",),
        ("set-vm-ha-mtls",),
        ("failover", "legacy-tunnel"),
        ("failback", "legacy-tunnel"),
        ("failover",),
        ("failback",),
    ),
)
def test_removed_or_incomplete_transfer_paths_fail_before_effects(
    monkeypatch: pytest.MonkeyPatch,
    arguments: tuple[str, ...],
) -> None:
    monkeypatch.setattr(
        "nebius_vpngw.cli._resolve_local_config",
        lambda *_args, **_kwargs: pytest.fail("parser rejection must precede config access"),
    )

    result = CliRunner().invoke(app, list(arguments))

    assert result.exit_code != 0
    if len(arguments) == 1 and arguments[0] in {"failover", "failback"}:
        assert "Usage:" in result.output
        assert "vm" in result.output
        assert "tunnel" in result.output


def test_vm_ha_rearm_rejects_foreign_owner_before_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lifecycle = _lifecycle_state()
    plan = _manual_failback_plan()
    observation = SimpleNamespace(
        allocation=SimpleNamespace(owner=AllocationOwner("foreign", "eth0")),
        former=_manual_failback_compute(
            state=InstanceCloudState.RUNNING, alias_present=True, revision="21"
        ),
        candidate=_manual_failback_compute(
            state=InstanceCloudState.STOPPED, alias_present=False, revision="22"
        ),
    )
    starts: list[tuple[str, str]] = []

    class LifecycleStore:
        def __init__(self, _path: Path) -> None:
            pass

        def read(self, **_kwargs):
            return lifecycle

    cloud = SimpleNamespace(
        get_instance=lambda *_: None,
        stop_instance=lambda *_: None,
        get_allocation=lambda *_: None,
        set_alias_allocation=lambda *_: None,
        start_instance=lambda compute_id, operation_id: starts.append((compute_id, operation_id)),
    )

    class FakeManager(_ContextManagedFake):
        def __init__(self, **_kwargs) -> None:
            pass

        def _get_client(self):
            return cloud_client()

    monkeypatch.setattr(
        "nebius_vpngw.cli.load_local_config",
        lambda _path: {
            "project_id": "project-test",
            "gateway_group": {"vm_spec": {}},
        },
    )
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda *_: plan)
    monkeypatch.setattr("nebius_vpngw.cli.VMHALifecycleStore", LifecycleStore)
    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", lambda *_, **__: None)
    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", lambda **_: "token")
    monkeypatch.setattr("nebius_vpngw.cli.VMManager", FakeManager)
    monkeypatch.setattr("nebius_vpngw.cli.NebiusSDKCloudClient", lambda _sdk, **_kwargs: cloud)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHACloudAdapter",
        lambda **_kwargs: SimpleNamespace(observe_cluster=lambda **_observe_kwargs: observation),
    )

    with pytest.raises(RuntimeError, match="no exact current owner"):
        _prepare_vm_ha_configured_passive_standby(local_config_file=Path("config.yaml"))

    assert starts == []


def test_cli_help_examples_cover_every_public_command() -> None:
    click_app = get_command(app)

    assert tuple(_public_command_paths(click_app)) == EXPECTED_PUBLIC_COMMAND_PATHS
    assert set(_COMMAND_EXAMPLES) == set(EXPECTED_PUBLIC_COMMAND_PATHS)


def test_top_level_help_includes_quick_start_examples() -> None:
    runner = CliRunner()
    result = runner.invoke(app, ["--help"], env=HELP_ENV)
    output = unstyle(result.output)
    normalized_output = " ".join(output.split())

    assert result.exit_code == 0
    assert "Usage:" in output
    assert "Examples:" in output
    assert "COMMAND --help" in output
    for example in _ROOT_HELP_EXAMPLES:
        assert " ".join(example.split()) in normalized_output


def test_removed_vm_ha_status_surfaces_are_absent_from_help_and_parser() -> None:
    runner = CliRunner()
    root_help = runner.invoke(app, ["--help"], env=HELP_ENV)
    status_help = runner.invoke(app, ["status", "--help"], env=HELP_ENV)

    assert root_help.exit_code == 0
    assert status_help.exit_code == 0
    assert "vm-ha-recover" not in root_help.output
    assert "vm-ha-status" not in root_help.output
    assert "vm-ha-state" not in root_help.output
    assert "--vm-ha-only" not in status_help.output


@pytest.mark.parametrize("command_name", ("apply", "prep-network", "status", "destroy"))
def test_region_commands_publish_one_precedence_contract(command_name: str) -> None:
    command = get_command(app).commands[command_name]
    region_options = [parameter for parameter in command.params if parameter.name == "region"]

    assert len(region_options) == 1
    assert region_options[0].help == _NEBIUS_REGION_HELP
    assert all(parameter.name != "zone" for parameter in command.params)


@pytest.mark.parametrize("command_path", tuple(_COMMAND_EXAMPLES))
def test_each_cli_command_help_renders_with_its_examples(
    command_path: tuple[str, ...],
) -> None:
    result = CliRunner().invoke(app, [*command_path, "--help"], env=HELP_ENV)
    output = unstyle(result.output)
    normalized_output = " ".join(output.split())

    assert result.exit_code == 0
    assert "Usage:" in output
    assert "Examples:" in output
    for example in _COMMAND_EXAMPLES[command_path]:
        assert " ".join(example.split()) in normalized_output


@pytest.mark.parametrize("command_path", EXPECTED_PUBLIC_COMMAND_PATHS)
def test_each_cli_command_example_uses_supported_syntax(
    command_path: tuple[str, ...], tmp_path: Path, monkeypatch
) -> None:
    for filename in (
        "nebius-vpngw.config.yaml",
        "gateway.config.yaml",
        "gateway.vm-ha.config.yaml",
        "peer-vpn.txt",
        "alice.pub",
        "a.config.yaml",
        "b.config.yaml",
    ):
        (tmp_path / filename).touch()
    (tmp_path / "regional").mkdir()
    (tmp_path / "regional" / "pair.json").touch()
    monkeypatch.chdir(tmp_path)

    command: Command = get_command(app)
    for segment in command_path:
        assert isinstance(command, TyperGroup)
        command = command.commands[segment]
    for example in _COMMAND_EXAMPLES[command_path]:
        words = shlex.split(example)
        assert words[0] == "nebius-vpngw"
        assert tuple(words[1 : 1 + len(command_path)]) == command_path
        with command.make_context(command_path[-1], words[1 + len(command_path) :]):
            pass


def test_apply_help_exposes_the_supported_service_account_option() -> None:
    result = CliRunner().invoke(app, ["apply", "--help"], env=HELP_ENV)
    output = unstyle(result.stdout)

    assert result.exit_code == 0
    assert "--sa" in output
    assert "Service Account" in output
    assert "--prepare-vm-ha-peer-rotation" in output
    assert "VM-HA IPsec peer credential change" in " ".join(output.split())
    normalized = " ".join(output.replace("│", " ").split())
    assert "uses operator authentication" in normalized
    assert "cannot combine with --sa" in normalized


def test_destroy_help_publishes_topology_and_retention_contract() -> None:
    result = CliRunner().invoke(app, ["destroy", "--help"], env=HELP_ENV)
    output = unstyle(result.stdout)
    normalized = " ".join(output.split())

    assert result.exit_code == 0
    assert "ordinary or VM-HA gateway compute" in normalized
    assert "default-No confirmation" in normalized
    assert "public IP allocations are retained" in normalized
    assert "--yes" in output


def test_route_and_operator_help_mentions_multi_connection_behavior() -> None:
    click_app = get_command(app)

    list_remote_help = click_app.commands["list-routes-remote"].help or ""
    add_routes_cmd = click_app.commands["add-routes-local"]
    add_routes_help = add_routes_cmd.help or ""
    failover_group = click_app.commands["failover"]
    assert isinstance(failover_group, TyperGroup)
    failover_command = failover_group.commands["tunnel"]
    failover_help = failover_command.params[0].help or ""
    failback_group = click_app.commands["failback"]
    assert isinstance(failback_group, TyperGroup)
    failback_command = failback_group.commands["tunnel"]
    restart_command = click_app.commands["restart-tunnel"]
    restart_help = restart_command.params[0].help or ""

    assert "owning gateway VM" in list_remote_help
    assert "selected connection" in list_remote_help

    assert "--swap-route-table" in add_routes_help
    assert "rollback command" in add_routes_help

    option_help_by_name = {param.name: param.help or "" for param in add_routes_cmd.params}
    assert "rollback command" in option_help_by_name["swap_route_table"]
    assert "Skip the confirmation prompt for" in option_help_by_name["yes"]
    assert "--swap-route-table" in option_help_by_name["yes"]

    assert "multi-connection topologies" in failover_help
    assert "BGP accepts the preferred or backup path" in failover_help
    assert "Omit for the sole alternative" in failover_help
    failback_help = failback_command.params[0].help or ""
    assert "Configured preferred tunnel on the current gateway owner (Static/BGP)" in failback_help
    assert "The backup can carry traffic" in failback_command.help
    for command in (failover_command, failback_command):
        assert "Required when selection is ambiguous" in command.params[0].help
        command_help = command.help or ""
        assert "HA owner" in command_help
        assert "Single-VM gateway (Static/BGP)" in command_help
    assert "only the owning gateway VM" in restart_help
    normalized_restart_command_help = " ".join((restart_command.help or "").split())
    assert "supported only on regular gateways (non-HA)" in normalized_restart_command_help
    assert "unsupported for VM-HA-enabled gateways" in normalized_restart_command_help
    assert "controller owns data-plane repair" in normalized_restart_command_help


def test_export_rollback_from_relative_config_skips_route_setup(tmp_path, monkeypatch):
    from nebius_vpngw import cli
    from nebius_vpngw.deploy import ordinary_route_rollback

    monkeypatch.chdir(tmp_path)
    path = Path("pair/b.config.yaml")
    path.parent.mkdir()
    path.write_text("version: 1\n")
    monkeypatch.setattr(cli, "load_local_config", lambda _: {"project_id": "project-test"})
    monkeypatch.setattr(cli, "merge_with_peer_configs", lambda *_: _static_route_plan())
    monkeypatch.setattr(cli, "_build_route_ssh_policy", lambda *a, **k: pytest.fail("SSH setup"))
    calls = []
    monkeypatch.setattr(
        ordinary_route_rollback,
        "export_rollbacks",
        lambda directory, **kwargs: calls.append((directory, kwargs)),
    )
    options = ["add-routes-local", "-c", str(path), "--export-rollback"]
    result = CliRunner().invoke(app, options)
    assert result.exit_code == 0, result.output
    assert calls == [
        (
            tmp_path / "pair/.nebius-vpngw-rollbacks",
            {"project": "project-test", "gateway": "nebius-vpn-gw"},
        )
    ]
    for flag in ("--swap-route-table", "--summarize", "--yes"):
        assert CliRunner().invoke(app, [*options, flag]).exit_code != 0
    assert len(calls) == 1


def test_add_routes_local_swap_route_table_requires_confirmation(
    tmp_path: Path, monkeypatch
) -> None:
    runner = CliRunner()
    config_path = tmp_path / "swap.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "project_id": "project-test",
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    auth_calls = {"count": 0}

    monkeypatch.setattr("nebius_vpngw.cli.load_local_config", lambda path: local_cfg)
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda cfg, peers: plan)

    def fake_authentication(*, required: bool, show_progress: bool) -> str:
        auth_calls["count"] += 1
        return "token"

    monkeypatch.setattr("nebius_vpngw.cli._ensure_authentication", fake_authentication)

    result = runner.invoke(
        app,
        [
            "add-routes-local",
            "--local-config-file",
            str(config_path),
            "--swap-route-table",
        ],
        input="n\n",
    )

    assert result.exit_code == 0
    assert "--swap-route-table performs a blue/green subnet route-table cutover" in result.stdout
    assert "Proceed with route-table swap? [y/N]:" in result.stdout
    assert "Aborted. No changes made." in result.stdout
    assert auth_calls["count"] == 0


@pytest.mark.parametrize("relative", [False, True])
def test_add_routes_local_swap_route_table_passes_mode_and_rollback_dir(
    tmp_path: Path,
    monkeypatch,
    relative: bool,
) -> None:
    runner = CliRunner()
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "swap.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "project_id": "project-test",
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    captured: dict[str, object] = {}

    monkeypatch.setattr("nebius_vpngw.cli.load_local_config", lambda path: local_cfg)
    monkeypatch.setattr("nebius_vpngw.cli.merge_with_peer_configs", lambda cfg, peers: plan)
    monkeypatch.setattr(
        "nebius_vpngw.cli._ensure_authentication",
        lambda *, required, show_progress: "token",
    )

    class FakeRouteManager:
        def __init__(self, project_id, auth_token=None, *, ssh_policy=None):
            captured["project_id"] = project_id
            captured["auth_token"] = auth_token
            captured["ssh_policy"] = ssh_policy

        def add_routes(
            self,
            plan_obj,
            local_cfg_obj,
            *,
            summarize: bool = False,
            swap_route_table: bool = False,
            rollback_dir=None,
        ) -> None:
            captured["plan"] = plan_obj
            captured["local_cfg"] = local_cfg_obj
            captured["summarize"] = summarize
            captured["swap_route_table"] = swap_route_table
            captured["rollback_dir"] = rollback_dir

        def ensure_bgp_advertisements_current(
            self, plan_obj, local_cfg_obj, *, vm_ha_lifecycle_guard=None
        ) -> None:
            captured["ensured_bgp"] = (plan_obj, local_cfg_obj)
            captured["lifecycle_guard"] = vm_ha_lifecycle_guard

    monkeypatch.setattr("nebius_vpngw.cli.RouteManager", FakeRouteManager)

    result = runner.invoke(
        app,
        [
            "add-routes-local",
            "--local-config-file",
            config_path.name if relative else str(config_path),
            "--swap-route-table",
        ],
        input="yes\n",
    )

    assert result.exit_code == 0
    assert captured["project_id"] == "project-test"
    assert captured["auth_token"] == "token"
    assert captured["ssh_policy"] is None
    assert captured["plan"] is plan
    assert captured["local_cfg"] is local_cfg
    assert captured["summarize"] is False
    assert captured["swap_route_table"] is True
    assert captured["rollback_dir"] == config_path.parent / ".nebius-vpngw-rollbacks"
    assert "ensured_bgp" not in captured
    assert "lifecycle_guard" not in captured


def test_build_ssh_base_cmd_enforces_host_verification(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nebius_vpngw.cli import _build_ssh_base_cmd

    monkeypatch.delenv("VPNGW_SSH_KNOWN_HOSTS_FILE", raising=False)
    ssh_cmd = _build_ssh_base_cmd(tmp_path / "id_ed25519")

    assert "LogLevel=ERROR" in ssh_cmd
    assert "StrictHostKeyChecking=yes" in ssh_cmd
    assert "StrictHostKeyChecking=no" not in ssh_cmd
    assert not any(option.startswith("UserKnownHostsFile=") for option in ssh_cmd)


def test_build_ssh_base_cmd_uses_exact_explicit_known_hosts(tmp_path: Path, monkeypatch) -> None:
    from nebius_vpngw.cli import _build_ssh_base_cmd

    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("host ssh-ed25519 AAAAfixture\n", encoding="utf-8")
    monkeypatch.setenv("VPNGW_SSH_KNOWN_HOSTS_FILE", str(known_hosts))

    ssh_cmd = _build_ssh_base_cmd(None)

    assert f"UserKnownHostsFile={known_hosts}" in ssh_cmd
    assert "GlobalKnownHostsFile=none" in ssh_cmd
    assert "KnownHostsCommand=none" in ssh_cmd


def test_build_ssh_base_cmd_rejects_missing_explicit_known_hosts(
    tmp_path: Path, monkeypatch
) -> None:
    from nebius_vpngw.cli import _build_ssh_base_cmd

    monkeypatch.setenv("VPNGW_SSH_KNOWN_HOSTS_FILE", str(tmp_path / "missing"))

    with pytest.raises(ValueError, match="non-empty readable regular file"):
        _build_ssh_base_cmd(None)


def test_status_ssh_context_isolates_one_missing_explicit_vm_ha_pin(
    tmp_path: Path, monkeypatch
) -> None:
    members = [
        SimpleNamespace(hostname="nebius-vpn-gw-0"),
        SimpleNamespace(hostname="nebius-vpn-gw-1"),
    ]
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster-a"),
        gateway_group=SimpleNamespace(
            security_group_ids=(), name="nebius-vpn-gw", region="eu-west1"
        ),
        iter_instance_configs=lambda: iter(members),
    )
    vm_ips = {
        "nebius-vpn-gw-0": "203.0.113.10",
        "nebius-vpn-gw-1": "203.0.113.11",
    }
    trusted_policy = object()
    observed_pairs: list[tuple[tuple[str, str], ...]] = []
    monkeypatch.setenv("VPNGW_SSH_KNOWN_HOSTS_FILE", str(tmp_path / "known_hosts"))

    def require_policy(host_pairs, *, enrollment_hosts, trust_scope):
        pairs = tuple(host_pairs)
        observed_pairs.append(pairs)
        assert enrollment_hosts == set()
        assert trust_scope.cluster_id == "cluster-a"
        if pairs[0][0] == "nebius-vpn-gw-1":
            raise ValueError("missing exact pin")
        return trusted_policy

    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", require_policy)
    exact_auth = object()
    monkeypatch.setattr(
        "nebius_vpngw.cli.resolve_ssh_client_auth",
        lambda *_args, **_kwargs: exact_auth,
    )
    built: list[tuple[Path | None, object | None, object | None, str | None]] = []

    def build_command(key_path, *, client_auth=None, ssh_policy=None, hostname=None):
        built.append((key_path, client_auth, ssh_policy, hostname))
        return ["ssh"]

    monkeypatch.setattr("nebius_vpngw.cli._build_ssh_base_cmd", build_command)
    key_path = tmp_path / "id_ed25519"
    context = _build_status_ssh_context(
        {
            "tenant_id": "tenant-a",
            "project_id": "project-a",
            "region_id": "eu-west1",
            "gateway_group": {
                "vm_spec": {
                    "ssh_username": "operator",
                    "ssh_private_key_path": str(key_path),
                    "ssh_public_key": "ssh-ed25519 fixture configured identity",
                }
            },
        },
        plan,
        vm_ips,
    )

    assert observed_pairs == [
        (("nebius-vpn-gw-0", "203.0.113.10"),),
        (("nebius-vpn-gw-1", "203.0.113.11"),),
    ]
    assert context.unavailable_members == frozenset({"nebius-vpn-gw-1"})
    assert _status_ssh_target_command(
        context,
        hostname="nebius-vpn-gw-0",
        target="203.0.113.10",
    ) == ["ssh", "operator@203.0.113.10"]
    assert built == [(None, exact_auth, trusted_policy, "nebius-vpn-gw-0")]
    with pytest.raises(_VMHAStatusSSHUnavailable, match="exact SSH trust"):
        _status_ssh_target_command(
            context,
            hostname="nebius-vpn-gw-1",
            target="203.0.113.11",
        )
    assert _vm_ha_member_failure_condition(_VMHAStatusSSHUnavailable("raw trust detail")) == (
        "unknown",
        "ssh-trust-unavailable",
    )


def test_status_ssh_context_resolves_managed_vm_ha_trust_at_full_member_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    members = [
        SimpleNamespace(hostname="nebius-vpn-gw-0", external_ip="203.0.113.10"),
        SimpleNamespace(hostname="nebius-vpn-gw-1", external_ip="203.0.113.11"),
    ]
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster-a"),
        gateway_group=SimpleNamespace(
            security_group_ids=(), name="nebius-vpn-gw", region="eu-west1"
        ),
        iter_instance_configs=lambda: iter(members),
    )
    managed_policy = object()
    observed: list[tuple[tuple[str, str], ...]] = []

    def existing_policy(_config, _plan, host_pairs, **_kwargs):
        observed.append(tuple(host_pairs))
        return managed_policy

    monkeypatch.delenv("VPNGW_SSH_KNOWN_HOSTS_FILE", raising=False)
    monkeypatch.setattr("nebius_vpngw.cli._existing_gateway_ssh_policy", existing_policy)

    context = _build_status_ssh_context(
        {
            "tenant_id": "tenant-a",
            "project_id": "project-a",
            "gateway_group": {"vm_spec": {}},
        },
        plan,
        {
            "nebius-vpn-gw-0": "198.51.100.10",
            "nebius-vpn-gw-1": "198.51.100.11",
        },
    )

    assert observed == [
        (
            ("nebius-vpn-gw-0", "198.51.100.10"),
            ("nebius-vpn-gw-1", "198.51.100.11"),
        )
    ]
    assert context.policies == {
        "nebius-vpn-gw-0": managed_policy,
        "nebius-vpn-gw-1": managed_policy,
    }
    assert context.unavailable_members == frozenset()


def test_status_ssh_context_rejects_managed_trust_for_an_incomplete_member_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    members = [
        SimpleNamespace(hostname="nebius-vpn-gw-0", external_ip="203.0.113.10"),
        SimpleNamespace(hostname="nebius-vpn-gw-1", external_ip="203.0.113.11"),
    ]
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster-a"),
        gateway_group=SimpleNamespace(
            security_group_ids=(), name="nebius-vpn-gw", region="eu-west1"
        ),
        iter_instance_configs=lambda: iter(members),
    )
    observed: list[tuple[tuple[str, str], ...]] = []

    def existing_policy(_config, _plan, host_pairs, **_kwargs):
        observed.append(tuple(host_pairs))
        raise ValueError("managed receipt member set is incomplete")

    monkeypatch.delenv("VPNGW_SSH_KNOWN_HOSTS_FILE", raising=False)
    monkeypatch.setattr("nebius_vpngw.cli._existing_gateway_ssh_policy", existing_policy)

    context = _build_status_ssh_context(
        {
            "tenant_id": "tenant-a",
            "project_id": "project-a",
            "gateway_group": {"vm_spec": {}},
        },
        plan,
        {
            "nebius-vpn-gw-0": "198.51.100.10",
            "nebius-vpn-gw-1": "198.51.100.11",
        },
    )

    assert observed == [
        (
            ("nebius-vpn-gw-0", "198.51.100.10"),
            ("nebius-vpn-gw-1", "198.51.100.11"),
        )
    ]
    assert context.policies == {
        "nebius-vpn-gw-0": None,
        "nebius-vpn-gw-1": None,
    }
    assert context.unavailable_members == frozenset({"nebius-vpn-gw-0", "nebius-vpn-gw-1"})


def test_vm_ha_status_does_not_probe_without_exact_client_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nebius_vpngw import cli as cli_module

    members = tuple(
        SimpleNamespace(
            hostname=f"gateway-{index}",
            vm_ha_node=SimpleNamespace(
                node_id=f"node-{index}",
                role=SimpleNamespace(value="active" if index == 0 else "passive"),
            ),
        )
        for index in range(2)
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster-a"),
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-west1"),
        iter_instance_configs=lambda: iter(members),
    )
    context = cli_module._StatusSSHContext(
        username="operator",
        key_path=tmp_path / "mismatched-key",
        client_auth=None,
        client_auth_required=True,
        policies={member.hostname: object() for member in members},
        unavailable_members=frozenset(),
        exact_trust_required=True,
    )
    fetch = Mock(return_value={})
    monkeypatch.setattr("nebius_vpngw.cli._fetch_vm_ha_agent_status", fetch)
    monkeypatch.setattr(
        "nebius_vpngw.cli.VMHALifecycleStore",
        lambda _path: SimpleNamespace(read=lambda **_kwargs: None),
    )

    snapshot = cli_module._collect_vm_ha_status_snapshot(
        local_config_file=tmp_path / "gateway.yaml",
        local_cfg={},
        plan=plan,
        project_id="project-a",
        vm_manager=SimpleNamespace(),
        vm_ips={member.hostname: f"192.0.2.{index + 10}" for index, member in enumerate(members)},
        ssh_context=context,
        require_local_generation=True,
    )

    fetch.assert_not_called()
    assert {member.reason for member in snapshot.members} == {"ssh-client-authentication-failed"}


def test_ordinary_existing_ssh_consumer_uses_published_managed_trust(monkeypatch) -> None:
    instance = SimpleNamespace(hostname="gateway-0", external_ip="203.0.113.10")
    plan = SimpleNamespace(
        vm_ha=None,
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway", region="eu-west1"),
        iter_instance_configs=lambda: iter((instance,)),
    )
    local_cfg = {
        "tenant_id": "tenant-a",
        "project_id": "project-a",
        "region_id": "eu-west1",
    }
    policy = object()
    observed: dict[str, object] = {}
    monkeypatch.delenv("VPNGW_SSH_KNOWN_HOSTS_FILE", raising=False)
    monkeypatch.setattr("nebius_vpngw.cli.managed_ssh_trust_available", lambda scope: True)

    def require_policy(host_pairs, **kwargs):
        observed["host_pairs"] = tuple(host_pairs)
        observed.update(kwargs)
        return policy

    monkeypatch.setattr("nebius_vpngw.cli.require_vm_ha_ssh_policy", require_policy)

    resolved = _existing_gateway_ssh_policy(
        local_cfg,
        plan,
        ((instance.hostname, instance.external_ip),),
    )

    assert resolved is policy
    assert observed["host_pairs"] == (("gateway-0", "203.0.113.10"),)
    assert observed["enrollment_hosts"] == set()
    assert observed["trust_scope"].cluster_id == "ordinary-v1"


def test_vm_ha_ssh_trust_scope_uses_the_resolved_plan_region() -> None:
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster-a"),
        gateway_group=SimpleNamespace(security_group_ids=(), name="gateway-a", region="eu-north1"),
    )

    scope = _vm_ha_ssh_trust_scope(
        {
            "tenant_id": "tenant-a",
            "project_id": "project-a",
            "region_id": "eu-east1",
        },
        plan,
    )

    assert scope.region_id == "eu-north1"


def test_ssh_policy_honors_an_explicit_empty_environment(tmp_path: Path, monkeypatch) -> None:
    from nebius_vpngw.deploy.ssh_policy import build_openssh_base_command

    monkeypatch.setenv("VPNGW_SSH_KNOWN_HOSTS_FILE", str(tmp_path / "missing"))

    ssh_cmd = build_openssh_base_command(environment={})

    assert not any(option.startswith("UserKnownHostsFile=") for option in ssh_cmd)


def _resolved_restart_test_configs(plan, local):
    import copy

    for instance in plan.per_instance:
        config = copy.deepcopy(local)
        for connection in config["connections"]:
            connection["tunnels"] = [
                tunnel
                for tunnel in connection["tunnels"]
                if tunnel.get("gateway_instance_index", 0) == instance.instance_index
            ]
        instance.config_yaml = json.dumps(config)


def _restart_test_response(script, timeout):
    import ast

    value = ast.literal_eval(ast.parse(script).body[-1].body[0].exc.args[0].args[0])
    assert timeout == value["budget"] + 30
    return json.dumps(
        {
            "schema": "nebius-vpngw/tunnel-restart-result-v1",
            "status": "complete",
            "completed_tunnels": [target["name"] for target in value["targets"]],
            "reset_peers": sorted(
                {target["peer"] for target in value["targets"] if target["peer"]}
            ),
        }
    )


def test_restart_tunnel_uses_inline_remote_python_and_shows_real_failure_output(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "restart.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "gateway_group": {
            "instance_count": 1,
            "vm_spec": {},
        },
        "connections": [
            {
                "name": "site-a",
                "routing_mode": "static",
                "tunnels": [
                    {
                        "name": "tunnel-1",
                        "gateway_instance_index": 0,
                    }
                ],
            }
        ],
    }
    plan = ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=1,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            )
        ],
    )
    _resolved_restart_test_configs(plan, local_cfg)
    recorded_cmd: list[str] = []
    recorded_input = ""

    def fake_run(cmd, capture_output, text, timeout, input=None):
        recorded_cmd[:] = cmd
        nonlocal recorded_input
        recorded_input = input or ""
        return SimpleNamespace(
            returncode=1,
            stdout="[TunnelMonitor] ❌ Failed to restart tunnel tunnel-1",
            stderr="Warning: Permanently added '203.0.113.10' (ED25519) to the list of known hosts.",
        )

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._require_idle_gateway_bindings"),
        patch("subprocess.run", side_effect=fake_run),
    ):
        result = CliRunner().invoke(
            app,
            ["restart-tunnel", "tunnel-1", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 1
    assert recorded_cmd[-1] == "sudo -n /usr/bin/python3 -B -"
    assert "_vpngw_tunnel_restart" in recorded_input
    assert "\nConnecting to nebius-vpn-gw-0 (203.0.113.10)..." in result.stdout
    assert "\\nConnecting to nebius-vpn-gw-0" not in result.stdout
    assert "Restart incomplete" in result.stdout


def test_restart_tunnel_full_reset_also_bounces_matching_bgp_neighbor(tmp_path: Path) -> None:
    config_path = tmp_path / "restart.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "gateway": {"local_asn": 65010},
        "defaults": {"routing": {"mode": RoutingMode.BGP}},
        "gateway_group": {
            "name": "nebius-vpn-gw",
            "instance_count": 1,
            "vm_spec": {},
        },
        "connections": [
            {
                "name": "gcp-ha-vpn",
                "routing_mode": RoutingMode.BGP,
                "tunnels": [
                    {
                        "name": "tunnel-1",
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.10.2",
                    }
                ],
            }
        ],
    }
    plan = ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=1,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            )
        ],
    )
    _resolved_restart_test_configs(plan, local_cfg)
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd, capture_output, text, timeout, input=None):
        recorded_cmds.append(cmd)
        return SimpleNamespace(
            returncode=0, stdout=_restart_test_response(input, timeout), stderr=""
        )

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._require_idle_gateway_bindings"),
        patch("subprocess.run", side_effect=fake_run),
        patch("nebius_vpngw.cli.time.sleep", return_value=None),
    ):
        result = CliRunner().invoke(
            app,
            ["restart-tunnel", "tunnel-1", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 0
    assert recorded_cmds[0][-1] == "sudo -n /usr/bin/python3 -B -"
    assert len(recorded_cmds) == 1  # One guest admission spans IPsec and BGP.
    assert "requested BGP resets completed" in result.stdout
    assert "Successfully reset tunnel 'tunnel-1'" in result.stdout
    assert "10-15 seconds" not in result.stdout


def test_restart_tunnel_static_restarts_ipsec_without_bgp_commands(tmp_path: Path) -> None:
    config_path = tmp_path / "restart-static.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "defaults": {"routing": {"mode": RoutingMode.STATIC}},
        "gateway_group": {
            "name": "nebius-vpn-gw",
            "instance_count": 1,
            "vm_spec": {},
        },
        "connections": [
            {
                "name": "static-site",
                "routing_mode": RoutingMode.STATIC,
                "tunnels": [
                    {
                        "name": "tunnel-1",
                        "gateway_instance_index": 0,
                    }
                ],
            }
        ],
    }
    plan = ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=1,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            )
        ],
    )
    _resolved_restart_test_configs(plan, local_cfg)
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd, capture_output, text, timeout, input=None):
        recorded_cmds.append(cmd)
        return SimpleNamespace(
            returncode=0, stdout=_restart_test_response(input, timeout), stderr=""
        )

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._require_idle_gateway_bindings"),
        patch("subprocess.run", side_effect=fake_run),
    ):
        result = CliRunner().invoke(
            app,
            ["restart-tunnel", "tunnel-1", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 0
    assert len(recorded_cmds) == 1
    assert recorded_cmds[0][-1] == "sudo -n /usr/bin/python3 -B -"
    assert all("vtysh" not in part for cmd in recorded_cmds for part in cmd)
    assert "Resetting matching BGP neighbor(s)" not in result.stdout
    assert "Successfully reset tunnel 'tunnel-1'" in result.stdout


def test_restart_tunnel_targets_only_owning_gateway_instance(tmp_path: Path) -> None:
    config_path = tmp_path / "restart-multivm.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "gateway": {"local_asn": 65010},
        "defaults": {"routing": {"mode": RoutingMode.BGP}},
        "gateway_group": {
            "name": "nebius-vpn-gw",
            "instance_count": 2,
            "vm_spec": {},
        },
        "connections": [
            {
                "name": "site-a",
                "routing_mode": RoutingMode.BGP,
                "tunnels": [
                    {
                        "name": "site-a-active",
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.10.2",
                    }
                ],
            },
            {
                "name": "site-b",
                "routing_mode": RoutingMode.BGP,
                "tunnels": [
                    {
                        "name": "site-b-active",
                        "gateway_instance_index": 1,
                        "inner_remote_ip": "169.254.20.2",
                    }
                ],
            },
        ],
    }
    plan = ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=2,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            ),
            InstanceResolvedConfig(
                instance_index=1,
                hostname="nebius-vpn-gw-1",
                external_ip="203.0.113.20",
                config_yaml="gateway: {}\n",
            ),
        ],
    )
    _resolved_restart_test_configs(plan, local_cfg)
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd, capture_output, text, timeout, input=None):
        recorded_cmds.append(cmd)
        return SimpleNamespace(
            returncode=0, stdout=_restart_test_response(input, timeout), stderr=""
        )

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._require_idle_gateway_bindings"),
        patch("subprocess.run", side_effect=fake_run),
        patch("nebius_vpngw.cli.time.sleep", return_value=None),
    ):
        result = CliRunner().invoke(
            app,
            ["restart-tunnel", "site-b-active", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 0
    assert all("203.0.113.20" in cmd[-2] for cmd in recorded_cmds)
    assert all("203.0.113.10" not in part for cmd in recorded_cmds for part in cmd)
    assert "Connecting to nebius-vpn-gw-1 (203.0.113.20)" in result.stdout
    assert "Connecting to nebius-vpn-gw-0" not in result.stdout


def test_restart_tunnel_fails_fast_when_tunnel_name_is_unknown(tmp_path: Path) -> None:
    config_path = tmp_path / "restart-unknown.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "gateway_group": {
            "name": "nebius-vpn-gw",
            "instance_count": 1,
            "vm_spec": {},
        },
        "connections": [
            {
                "name": "site-a",
                "routing_mode": RoutingMode.STATIC,
                "tunnels": [
                    {
                        "name": "site-a-active",
                        "gateway_instance_index": 0,
                    }
                ],
            }
        ],
    }
    plan = ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=1,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            )
        ],
    )

    _resolved_restart_test_configs(plan, local_cfg)
    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("subprocess.run") as run_mock,
    ):
        result = CliRunner().invoke(
            app,
            ["restart-tunnel", "missing-tunnel", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 1
    assert "No requested enabled tunnel found" in result.stdout
    run_mock.assert_not_called()


def test_failover_accepts_enum_routing_modes(tmp_path: Path) -> None:
    config_path = tmp_path / "failover.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "gateway": {"local_asn": 65010},
        "defaults": {"routing": {"mode": RoutingMode.BGP}},
        "gateway_group": {
            "name": "nebius-vpn-gw",
            "instance_count": 1,
            "vm_spec": {},
        },
        "connections": [
            {
                "name": "gcp-ha-vpn",
                "routing_mode": RoutingMode.BGP,
                "tunnels": [
                    {
                        "name": "tunnel-active",
                        "ha_role": HARole.ACTIVE,
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.10.2",
                        "inner_local_ip": "169.254.10.1",
                    },
                    {
                        "name": "tunnel-passive",
                        "ha_role": HARole.PASSIVE,
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.11.2",
                        "inner_local_ip": "169.254.11.1",
                    },
                ],
            }
        ],
    }
    plan = ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=1,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            )
        ],
    )
    import json

    import yaml

    for instance in plan.per_instance:
        scoped = {"gateway": local_cfg["gateway"], "connections": []}
        for connection in local_cfg["connections"]:
            tunnels = [
                dict(tunnel, ha_role=tunnel["ha_role"].value)
                for tunnel in connection["tunnels"]
                if tunnel["gateway_instance_index"] == instance.instance_index
            ]
            if tunnels:
                scoped["connections"].append(dict(connection, routing_mode="bgp", tunnels=tunnels))
        instance.config_yaml = yaml.safe_dump(scoped)
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd, capture_output, text, timeout, check=False):
        recorded_cmds.append(cmd)
        phase = "activate" if "--ordinary-tunnel-request" in cmd[-1] else "succeeded"
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "authority": {"boot_id": "fixture", "generation": "a" * 64},
                    "operation": {"id": "fixture-op", "phase": phase},
                }
            ),
            stderr="",
        )

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._require_idle_gateway_bindings"),
        patch("subprocess.run", side_effect=fake_run),
    ):
        result = CliRunner().invoke(
            app,
            ["failover", "tunnel", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 0, result.stdout
    assert "Tunnel failover verified" in result.stdout
    assert all("203.0.113.10" in cmd[-2] for cmd in recorded_cmds)
    assert "--ordinary-tunnel-request" in recorded_cmds[0][-1]
    assert "--ordinary-tunnel-status" in recorded_cmds[1][-1]


@pytest.mark.parametrize("supported", [True, False])
def test_failover_targets_selected_passive_tunnel_instance_in_multivm_config(
    tmp_path: Path,
    supported: bool,
) -> None:
    config_path = tmp_path / "failover-multivm.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "gateway": {"local_asn": 65010},
        "defaults": {"routing": {"mode": RoutingMode.BGP}},
        "gateway_group": {
            "name": "nebius-vpn-gw",
            "instance_count": 2,
            "vm_spec": {},
        },
        "connections": [
            {
                "name": "site-a",
                "routing_mode": RoutingMode.BGP,
                "tunnels": [
                    {
                        "name": "site-a-active",
                        "ha_role": HARole.ACTIVE,
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.10.2",
                    },
                    {
                        "name": "site-a-passive",
                        "ha_role": HARole.PASSIVE,
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.11.2",
                    },
                ],
            },
            {
                "name": "site-b",
                "routing_mode": RoutingMode.BGP,
                "tunnels": [
                    {
                        "name": "site-b-active",
                        "ha_role": HARole.ACTIVE,
                        "gateway_instance_index": 1,
                        "inner_remote_ip": "169.254.20.2",
                    },
                    {
                        "name": "site-b-passive",
                        "ha_role": HARole.PASSIVE,
                        "gateway_instance_index": 1,
                        "inner_remote_ip": "169.254.21.2",
                    },
                ],
            },
        ],
    }
    plan = ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=2,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            ),
            InstanceResolvedConfig(
                instance_index=1,
                hostname="nebius-vpn-gw-1",
                external_ip="203.0.113.20",
                config_yaml="gateway: {}\n",
            ),
        ],
    )
    import json

    import yaml

    for instance in plan.per_instance:
        scoped = {"gateway": local_cfg["gateway"], "connections": []}
        for connection in local_cfg["connections"]:
            tunnels = [
                dict(tunnel, ha_role=tunnel["ha_role"].value)
                for tunnel in connection["tunnels"]
                if tunnel["gateway_instance_index"] == instance.instance_index
            ]
            if tunnels:
                scoped["connections"].append(dict(connection, routing_mode="bgp", tunnels=tunnels))
        instance.config_yaml = yaml.safe_dump(scoped)
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd, capture_output, text, timeout, check=False):
        recorded_cmds.append(cmd)
        if cmd[-1].endswith("--agent-capabilities"):
            features = ["exclusive-bgp-selection-v1"] if supported else []
            return SimpleNamespace(returncode=0, stdout=json.dumps({"features": features}))
        phase = "activate" if "--ordinary-tunnel-request" in cmd[-1] else "succeeded"
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "authority": {"boot_id": "fixture", "generation": "a" * 64},
                    "operation": {"id": "fixture-op", "phase": phase},
                }
            ),
            stderr="",
        )

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._require_idle_gateway_bindings"),
        patch("subprocess.run", side_effect=fake_run),
    ):
        result = CliRunner().invoke(
            app,
            [
                "failover",
                "tunnel",
                "site-b-passive",
                "--local-config-file",
                str(config_path),
            ],
        )

    assert "--agent-capabilities" in recorded_cmds[0][-1]
    if not supported:
        assert result.exit_code != 0 and "exclusive BGP capability" in result.stdout
        assert len(recorded_cmds) == 1
        return
    assert result.exit_code == 0, result.stdout
    assert "Tunnel failover verified" in result.stdout
    assert all("203.0.113.20" in cmd[-2] for cmd in recorded_cmds)
    assert "--ordinary-tunnel-request" in recorded_cmds[1][-1]
    assert "--ordinary-tunnel-status" in recorded_cmds[2][-1]


def test_failback_accepts_enum_routing_modes(tmp_path: Path) -> None:
    config_path = tmp_path / "failback.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "gateway": {"local_asn": 65010},
        "defaults": {"routing": {"mode": RoutingMode.BGP}},
        "gateway_group": {
            "name": "nebius-vpn-gw",
            "instance_count": 1,
            "vm_spec": {},
        },
        "connections": [
            {
                "name": "gcp-ha-vpn",
                "routing_mode": RoutingMode.BGP,
                "tunnels": [
                    {
                        "name": "tunnel-active",
                        "ha_role": HARole.ACTIVE,
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.10.2",
                    },
                    {
                        "name": "tunnel-passive",
                        "ha_role": HARole.PASSIVE,
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.11.2",
                    },
                ],
            }
        ],
    }
    plan = ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=1,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            )
        ],
    )
    import json

    import yaml

    for instance in plan.per_instance:
        scoped = {"gateway": local_cfg["gateway"], "connections": []}
        for connection in local_cfg["connections"]:
            tunnels = [
                dict(tunnel, ha_role=tunnel["ha_role"].value)
                for tunnel in connection["tunnels"]
                if tunnel["gateway_instance_index"] == instance.instance_index
            ]
            if tunnels:
                scoped["connections"].append(dict(connection, routing_mode="bgp", tunnels=tunnels))
        instance.config_yaml = yaml.safe_dump(scoped)
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd, capture_output, text, timeout, check=False):
        recorded_cmds.append(cmd)
        phase = "activate" if "--ordinary-tunnel-request" in cmd[-1] else "succeeded"
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "authority": {"boot_id": "fixture", "generation": "a" * 64},
                    "operation": {"id": "fixture-op", "phase": phase},
                }
            ),
            stderr="",
        )

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._require_idle_gateway_bindings"),
        patch("subprocess.run", side_effect=fake_run),
    ):
        result = CliRunner().invoke(
            app,
            ["failback", "tunnel", "--local-config-file", str(config_path)],
        )

    assert result.exit_code == 0, result.stdout
    assert "Tunnel failback verified" in result.stdout
    assert all("203.0.113.10" in cmd[-2] for cmd in recorded_cmds)
    assert "--ordinary-tunnel-request" in recorded_cmds[0][-1]
    assert "--ordinary-tunnel-status" in recorded_cmds[1][-1]


def test_failback_targets_selected_active_tunnel_instance_in_multivm_config(tmp_path: Path) -> None:
    config_path = tmp_path / "failback-multivm.config.yaml"
    config_path.write_text("version: 1\n", encoding="utf-8")

    local_cfg = {
        "gateway": {"local_asn": 65010},
        "defaults": {"routing": {"mode": RoutingMode.BGP}},
        "gateway_group": {
            "name": "nebius-vpn-gw",
            "instance_count": 2,
            "vm_spec": {},
        },
        "connections": [
            {
                "name": "site-a",
                "routing_mode": RoutingMode.BGP,
                "tunnels": [
                    {
                        "name": "site-a-active",
                        "ha_role": HARole.ACTIVE,
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.10.2",
                    },
                    {
                        "name": "site-a-passive",
                        "ha_role": HARole.PASSIVE,
                        "gateway_instance_index": 0,
                        "inner_remote_ip": "169.254.11.2",
                    },
                ],
            },
            {
                "name": "site-b",
                "routing_mode": RoutingMode.BGP,
                "tunnels": [
                    {
                        "name": "site-b-active",
                        "ha_role": HARole.ACTIVE,
                        "gateway_instance_index": 1,
                        "inner_remote_ip": "169.254.20.2",
                    },
                    {
                        "name": "site-b-passive",
                        "ha_role": HARole.PASSIVE,
                        "gateway_instance_index": 1,
                        "inner_remote_ip": "169.254.21.2",
                    },
                ],
            },
        ],
    }
    plan = ResolvedDeploymentPlan(
        gateway_group=GatewayGroupSpec(
            ingress_policies={i: {"peer_ips": []} for i in range(2)},
            name="nebius-vpn-gw",
            instance_count=2,
            region="eu-west1",
            external_ips=[],
            vm_spec={},
        ),
        per_instance=[
            InstanceResolvedConfig(
                instance_index=0,
                hostname="nebius-vpn-gw-0",
                external_ip="203.0.113.10",
                config_yaml="gateway: {}\n",
            ),
            InstanceResolvedConfig(
                instance_index=1,
                hostname="nebius-vpn-gw-1",
                external_ip="203.0.113.20",
                config_yaml="gateway: {}\n",
            ),
        ],
    )
    import json

    import yaml

    for instance in plan.per_instance:
        scoped = {"gateway": local_cfg["gateway"], "connections": []}
        for connection in local_cfg["connections"]:
            tunnels = [
                dict(tunnel, ha_role=tunnel["ha_role"].value)
                for tunnel in connection["tunnels"]
                if tunnel["gateway_instance_index"] == instance.instance_index
            ]
            if tunnels:
                scoped["connections"].append(dict(connection, routing_mode="bgp", tunnels=tunnels))
        instance.config_yaml = yaml.safe_dump(scoped)
    recorded_cmds: list[list[str]] = []

    def fake_run(cmd, capture_output, text, timeout, check=False):
        recorded_cmds.append(cmd)
        phase = "activate" if "--ordinary-tunnel-request" in cmd[-1] else "succeeded"
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "authority": {"boot_id": "fixture", "generation": "a" * 64},
                    "operation": {"id": "fixture-op", "phase": phase},
                }
            ),
            stderr="",
        )

    with (
        patch("nebius_vpngw.cli._resolve_local_config", return_value=config_path),
        patch("nebius_vpngw.cli.load_local_config", return_value=local_cfg),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._require_idle_gateway_bindings"),
        patch("subprocess.run", side_effect=fake_run),
    ):
        result = CliRunner().invoke(
            app,
            [
                "failback",
                "tunnel",
                "site-b-active",
                "--local-config-file",
                str(config_path),
            ],
        )

    assert result.exit_code == 0, result.stdout
    assert "Tunnel failback verified" in result.stdout
    assert all("203.0.113.20" in cmd[-2] for cmd in recorded_cmds)
    assert "--ordinary-tunnel-request" in recorded_cmds[0][-1]
    assert "--ordinary-tunnel-status" in recorded_cmds[1][-1]


@pytest.mark.parametrize("pending", [True, False])
@pytest.mark.parametrize("with_recovery_digest", [True, False])
def test_pending_handoff_checks_peer_but_waits_for_credentials_before_repair(
    tmp_path, monkeypatch, approved_disruption, pending, with_recovery_digest
):
    from contextlib import contextmanager

    from nebius_vpngw import cli
    from nebius_vpngw.deploy import ordinary_handoff

    config_path = tmp_path / "migration.yaml"
    config_path.write_text("version: 1\n")
    generation = SimpleNamespace(
        generation_id="a" * 64,
        digests=SimpleNamespace(
            configuration="a" * 64, static_routes="b" * 64, bgp_policy="c" * 64
        ),
    )
    members = tuple(
        SimpleNamespace(
            instance_index=i,
            node_id=f"node-{i}",
            role=SimpleNamespace(value="active" if i == 0 else "passive"),
        )
        for i in range(2)
    )
    instances = tuple(
        SimpleNamespace(
            instance_index=i,
            hostname=f"nebius-vpn-gw-{i}",
            external_ip=f"203.0.113.{10 + i}",
            vm_ha_node=members[i],
            vm_ha_generation=generation,
            config_yaml="vm_ha:\n  cluster_id: cluster\n",
        )
        for i in range(2)
    )
    plan = SimpleNamespace(
        vm_ha=SimpleNamespace(cluster_id="cluster", generation=generation, members=members),
        gateway_group=SimpleNamespace(
            security_group_ids=(), name="nebius-vpn-gw", region="eu-west1"
        ),
        gateway={"local_prefixes": ["10.0.0.0/8"]},
        validate=lambda: None,
        iter_instance_configs=lambda: iter(instances),
    )
    plan.gateway_group.vm_ha = plan.vm_ha
    events = []
    monkeypatch.setattr(cli, "_vm_ha_migration_plan_digest", lambda *args, **kwargs: "c" * 64)

    class Manager(_ContextManagedFake):
        def __init__(self, *args, **kwargs):
            pass

        def discover_vm_ha_members(self, spec):
            return {i.hostname: i.external_ip for i in instances}

        def verify_vm_ha_existing_identities(self, *args, **kwargs):
            pass

        def check_changes(self, spec):
            return []

    packages = tuple(
        (
            instance.hostname,
            SimpleNamespace(effects=[], target_identity=f"compute-{i}", digest=str(i) * 64),
        )
        for i, instance in enumerate(instances)
    )
    monkeypatch.setattr(
        cli,
        "load_local_config",
        lambda *args: {"project_id": "project-test", "gateway_group": {"vm_spec": {}}},
    )
    monkeypatch.setattr(cli, "merge_with_peer_configs", lambda *args: plan)
    monkeypatch.setattr(cli, "_ensure_authentication", lambda **kwargs: "test-token")
    monkeypatch.setattr(cli, "_vm_ha_activation_blockers", lambda *args, **kwargs: ())
    monkeypatch.setattr(
        cli,
        "require_vm_ha_ssh_policy",
        lambda *args, **kwargs: SimpleNamespace(managed_action=None),
    )
    monkeypatch.setattr(cli, "VMManager", Manager)
    monkeypatch.setattr(cli, "SSHPush", Mock())
    monkeypatch.setattr(
        cli,
        "_vm_ha_ordinary_migration_ssh_import_hosts",
        lambda *args, **kwargs: {instances[0].hostname},
    )
    monkeypatch.setattr(
        cli,
        "_plan_vm_ha_package_dependencies",
        lambda artifact, **kwargs: SimpleNamespace(
            path=Path("fixture-release.whl"), sha256=artifact.sha256, dependency_plans=packages
        ),
    )
    monkeypatch.setattr(cli, "_confirm_vm_ha_apply_plan", lambda *args, **kwargs: True)
    monkeypatch.setattr(typer, "confirm", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        ordinary_handoff,
        "inspect",
        lambda *args: dict(
            mode="ha", pending=pending, lock={"operation_id": "b" * 64} if pending else None
        ),
    )

    def peer(*args, **kwargs):
        events.append("peer")
        return {"forwarding": False}

    monkeypatch.setattr(ordinary_handoff, "inspect_repair", peer)

    @contextmanager
    def reserve(*args, **kwargs):
        events.append("reserve")
        yield SimpleNamespace(
            prepare_package=lambda *args: events.append("prepare"),
            checkpoint_repair=lambda **kwargs: events.append("checkpoint"),
        )

    monkeypatch.setattr(ordinary_handoff, "reserve", reserve)

    def credentials(*args, **kwargs):
        events.append("credentials")
        raise RuntimeError("boundary reached")

    monkeypatch.setattr(cli, "ensure_managed_vm_ha_credentials", credentials)
    result = CliRunner().invoke(
        app,
        ["apply", "--local-config-file", str(config_path)]
        + (["--recover-vm-ha-migration", "c" * 64] if with_recovery_digest else []),
    )
    assert events == (["peer", "credentials"] if pending else ["credentials"]), (
        result.stdout,
        result.exception,
    )
    assert result.exit_code == 1
    assert "boundary reached" not in result.stdout


@pytest.mark.parametrize("recreate", [False, True])
@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("missing", [False, True])
def test_replay_window_rejects_unusable_wheel_before_ordinary_provisioning(
    ordinary_deployment_boundary, tmp_path, recreate, dry_run, missing
):
    import zipfile

    config_path = tmp_path / "ordinary.yaml"
    config_path.write_text("version: 1\n")
    local = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
        "connections": [{"tunnels": [{"name": "sample", "replay_window": 1024}]}],
    }
    plan = _static_route_plan()
    plan.per_instance[0].config_yaml = yaml.safe_dump(local)
    stale = tmp_path / "nebius_vpngw-0.0.0-py3-none-any.whl"
    with zipfile.ZipFile(stale, "w"):
        pass
    effects = []

    class Manager(_ContextManagedFake):
        def __init__(self, **kwargs):
            pass

        def check_changes(self, spec):
            return [
                (
                    "nebius-vpn-gw-0",
                    VMDiff(
                        change_type=ChangeType.SAFE,
                        differences=["VM does not exist (will create)"],
                        destructive_fields=[],
                    ),
                )
            ]

        def ensure_group(self, *args, **kwargs):
            effects.append("provision")
            raise AssertionError("Must not provision before artifact admission")

    ssh = SimpleNamespace(_build_wheel=lambda: None if missing else stale)
    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="test-token"),
        patch("nebius_vpngw.cli.VMManager", Manager),
        patch("nebius_vpngw.cli.SSHPush", return_value=ssh),
        patch(
            "nebius_vpngw.cli.publish_vm_ha_ssh_trust",
            side_effect=lambda *a, **kw: effects.append("publish"),
        ),
    ):
        result = CliRunner().invoke(
            app,
            [
                "apply",
                "--local-config-file",
                str(config_path),
                *(["--recreate-gw"] if recreate else []),
                *(["--dry-run"] if dry_run else []),
            ],
        )
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "artifact-unavailable" in result.stdout
    assert "VPNGW_AGENT_WHEEL" in result.stdout
    assert "Traceback" not in result.output
    assert effects == []


@pytest.mark.parametrize("mode", ["static", "bgp"])
@pytest.mark.parametrize("fail_verification", [False, True])
def test_pair_unchanged_apply_without_retired_command_authority(
    ordinary_deployment_boundary, monkeypatch, tmp_path, mode, fail_verification
):
    """Repair retires command authority; unchanged verification must not need it."""
    from nebius_vpngw import pair_apply
    from nebius_vpngw.deploy import ordinary_apply, pair_phases
    from nebius_vpngw.deploy.apply_command import CommandJournal
    from nebius_vpngw.deploy.recovery import RegionalFailure

    config = tmp_path / "ordinary.yaml"
    config.write_text("version: 1\n")
    local = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": mode}},
    }
    plan = _static_route_plan()
    phases, reports, verified = [], [], []

    class Manager(_ContextManagedFake):
        def __init__(self, **kwargs):
            pass

        def discover_former_vm_ha_candidate_members(self, *args, **kwargs):
            return {}

        def check_changes(self, spec):
            return [(plan.per_instance[0].hostname, VMDiff(ChangeType.NO_CHANGE, [], []))]

        def ensure_group(self, *args, **kwargs):
            return {item.hostname: item.external_ip for item in plan.iter_instance_configs()}

    def execute(ssh, prepared, local, **kwargs):
        verified.append(prepared.instance.hostname)
        if fail_verification:
            raise RuntimeError("fixture local verification failed")
        return {"status": "unchanged", "receipt": {"verified": True}}

    monkeypatch.setattr(
        ordinary_apply,
        "inspect_plan",
        lambda ssh, target, instance, local, **kwargs: SimpleNamespace(
            target=target,
            instance=instance,
            target_identity=kwargs["target_identity"],
            observation={"config_sha256": "c" * 64},
            noop=True,
            close=lambda: None,
        ),
    )
    monkeypatch.setattr(ordinary_apply, "execute_plan", execute)
    token = pair_phases.CURRENT.set(
        SimpleNamespace(reached=lambda *args: phases.append(args), report=reports.append)
    )
    try:
        with (
            patch("nebius_vpngw.cli.load_local_config", return_value=local),
            patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
            patch("nebius_vpngw.cli._ensure_authentication", return_value="test-token"),
            patch("nebius_vpngw.cli.VMManager", Manager),
            patch("nebius_vpngw.cli.SSHPush", return_value=SimpleNamespace()),
        ):
            result = CliRunner().invoke(app, ["apply", "-c", str(config)])
    finally:
        pair_phases.CURRENT.reset(token)
    assert result.exit_code == int(fail_verification), (result.output, result.exception)
    assert verified == [plan.per_instance[0].hostname]
    assert phases == []
    assert CommandJournal("project-test", plan.gateway_group.name).snapshot() is None
    assert reports[-1]["outcome"] == ("blocked" if fail_verification else "unchanged")
    for phase in ("prepared", "originating"):
        observations = {
            "a": {
                "run": "fixture",
                "side": "a",
                "phase": "failed" if fail_verification else "verifying",
                "result": reports[-1],
                "receipts": {},
            },
            "b": {"run": "fixture", "side": "b", "phase": phase, "receipts": {phase: {}}},
        }
        if fail_verification:
            with pytest.raises(RegionalFailure):
                pair_apply.release_for("fixture", phase, observations)
        else:
            assert pair_apply.release_for("fixture", phase, observations) is not None


@pytest.mark.parametrize("fail_second_stage", [False, True])
def test_ordinary_apply_stages_all_members_before_any_activation(
    ordinary_deployment_boundary, monkeypatch, tmp_path, fail_second_stage
):
    from dataclasses import replace

    from nebius_vpngw.deploy import ordinary_apply

    config = tmp_path / "ordinary.yaml"
    config.write_text("version: 1\n")
    local = {
        "tenant_id": "tenant-test",
        "project_id": "project-test",
        "region_id": "eu-west1",
        "gateway_group": {"vm_spec": {}},
        "gateway": {"local_prefixes": ["10.0.0.0/16"]},
        "defaults": {"routing": {"mode": "static"}},
    }
    plan = _static_route_plan()
    plan.gateway_group = replace(plan.gateway_group, instance_count=2)
    plan.per_instance.append(
        replace(
            plan.per_instance[0],
            instance_index=1,
            hostname="nebius-vpn-gw-1",
            external_ip="203.0.113.11",
        )
    )
    events = []

    class Manager(_ContextManagedFake):
        def __init__(self, **kwargs):
            pass

        def discover_former_vm_ha_candidate_members(self, *args, **kwargs):
            return {}

        def check_changes(self, spec):
            return [
                (
                    item.hostname,
                    VMDiff(
                        change_type=ChangeType.SAFE,
                        differences=["VM does not exist (will create)"],
                        destructive_fields=[],
                    ),
                )
                for item in plan.iter_instance_configs()
            ]

        def ensure_group(self, *args, **kwargs):
            return {item.hostname: item.external_ip for item in plan.iter_instance_configs()}

    def stage(ssh, prepared, local, *, approved):
        assert approved
        events.append(("stage", prepared.instance.hostname))
        if fail_second_stage and prepared.instance.instance_index == 1:
            raise RuntimeError("approved archive unavailable")

    monkeypatch.setattr(ordinary_apply, "stage_plan", stage)
    monkeypatch.setattr(
        ordinary_apply,
        "execute_plan",
        lambda ssh, p, local, **kw: events.append(("activate", p.instance.hostname)),
    )
    with (
        patch("nebius_vpngw.cli.load_local_config", return_value=local),
        patch("nebius_vpngw.cli.merge_with_peer_configs", return_value=plan),
        patch("nebius_vpngw.cli._ensure_authentication", return_value="test-token"),
        patch("nebius_vpngw.cli.VMManager", Manager),
        patch("nebius_vpngw.cli.SSHPush", return_value=SimpleNamespace()),
    ):
        result = CliRunner().invoke(app, ["apply", "-c", str(config)])
    assert result.exit_code == int(fail_second_stage), (result.output, result.exception)
    assert events == [
        ("stage", "nebius-vpn-gw-0"),
        ("stage", "nebius-vpn-gw-1"),
        *(
            []
            if fail_second_stage
            else [
                ("activate", "nebius-vpn-gw-0"),
                ("activate", "nebius-vpn-gw-1"),
            ]
        ),
    ]


@pytest.mark.parametrize("command", ("failover", "failback"))
@pytest.mark.parametrize("output_format", ("text", "json"))
@pytest.mark.parametrize("failure", ("blocked", "timeout"))
def test_planned_cutover_failure_reaches_cli_with_safe_phase_guidance(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    output_format: str,
    failure: str,
) -> None:
    """Exercise the real waiter through the public handler, including redaction."""
    import nebius_vpngw.cli as cli

    config_path = tmp_path / "config.yaml"
    config_path.write_text("project_id: project-test\n")
    target_role = "passive" if command == "failover" else "active"
    record = {
        "schema": f"nebius-vpngw/vm-ha-manual-{command}-v1",
        "cluster_id": "cluster-a",
        "node_id": f"node-{target_role}",
        "generation_id": "a" * 64,
        "requested_at": 10.0,
    }
    context = SimpleNamespace(
        target_role=target_role,
        request_timeout_seconds=1.0,
        cutover_timeout_seconds=1.0,
        restoration_timeout_seconds=1.0,
        status_reader=lambda: {"state": "blocked", "reasons": ["secret-canary-private-detail"]},
    )
    monkeypatch.setattr(
        cli,
        "_prepare_vm_ha_planned_target",
        lambda **kw: SimpleNamespace(
            outcome="standby-ready",
            record={},
            terminal_context=context,
        ),
    )
    monkeypatch.setattr(cli, "_run_vm_ha_operator_command", lambda **kw: [record])
    waiter = cli._wait_for_vm_ha_planned_transfer
    ticks = iter((0.0, 2.0)) if failure == "timeout" else iter((0.0, 0.0, 0.0))
    monkeypatch.setattr(
        cli,
        "_wait_for_vm_ha_planned_transfer",
        lambda **kw: waiter(
            **kw,
            clock=lambda: kw["started_at"] + next(ticks),
            sleeper=lambda _: pytest.fail("blocked or expired cutover must terminate"),
        ),
    )
    result = CliRunner().invoke(
        app,
        [command, "vm", "--local-config-file", str(config_path), "--output-format", output_format],
    )
    assert result.exit_code == 1
    assert json.loads(result.stdout) == record if output_format == "json" else result.stdout == ""
    assert (
        "blocked by the VM-HA controller" if failure == "blocked" else "did not complete within"
    ) in result.stderr
    assert "nebius-vpngw status --local-config-file <file>" in result.stderr
    assert "journalctl -u nebius-vpngw-vm-ha.service" in result.stderr
    assert "secret-canary" not in result.output
    assert "successfully" not in result.output
