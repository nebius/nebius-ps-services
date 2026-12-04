"""Scripted-fake coverage for the rolling executor's leg-entry fencing protocol."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from test_rolling_upgrade import OWNER, RESTORED, STAGED, STANDBY, rolling_state

from nebius_vpngw.deploy import rolling_executor, rolling_upgrade
from nebius_vpngw.deploy.apply_diagnostics import VerificationFailure
from nebius_vpngw.deploy.vm_ha_cloud import AllocationOwner, InstanceCloudState

PASSIVE_UNDER_OWNER = {
    "data_plane_mode": "passive",
    "observed_owner_node_id": OWNER,
    "pending_operation_id": None,
}
PROMOTED_STANDBY = {
    "data_plane_mode": "active",
    "observed_owner_node_id": STANDBY,
    "pending_operation_id": None,
}
LOCK_EFFECT = rolling_upgrade.leg_effect("standby", "lock", STANDBY)


def restored_cloud(state=InstanceCloudState.RUNNING):
    former = AllocationOwner("former", "eth0")
    candidate = AllocationOwner("candidate", "eth0")
    observation = SimpleNamespace(
        allocation=SimpleNamespace(allocation_id="allocation", owner=candidate),
        former=SimpleNamespace(
            instance_id="former", state=state, has_alias_allocation=lambda *_: False
        ),
        candidate=SimpleNamespace(
            instance_id="candidate",
            state=InstanceCloudState.RUNNING,
            has_alias_allocation=lambda *_: True,
        ),
    )
    return former, candidate, observation


def test_restore_cloud_waits_for_running_before_authority_refresh():
    former, candidate, observation = restored_cloud(InstanceCloudState.STOPPED)
    clock = [0.0]
    revisions = []

    def read():
        revisions.append("starting-A" if clock[0] == 0 else "running-B")
        if clock[0]:
            observation.former.state = InstanceCloudState.RUNNING
        return observation

    rolling_executor.wait_for_restored_cloud(
        read=read,
        former_owner=former,
        candidate_owner=candidate,
        allocation_id="allocation",
        deadline=600,
        clock=lambda: clock[0],
        sleeper=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
    )
    assert revisions == ["starting-A", "running-B"]
    assert clock[0] == 1


@pytest.mark.parametrize("drift", ["owner", "alias", "former-alias", "instance", "allocation"])
def test_restore_cloud_drift_fails_before_ssh_refresh(drift):
    former, candidate, observation = restored_cloud()
    if drift == "owner":
        observation.allocation.owner = former
    elif drift == "alias":
        observation.candidate.has_alias_allocation = lambda *_: False
    elif drift == "former-alias":
        observation.former.has_alias_allocation = lambda *_: True
    elif drift == "instance":
        observation.former.instance_id = "foreign"
    else:
        observation.allocation.allocation_id = "foreign"
    with pytest.raises(VerificationFailure):
        rolling_executor.wait_for_restored_cloud(
            read=lambda: observation,
            former_owner=former,
            candidate_owner=candidate,
            allocation_id="allocation",
            deadline=600,
            clock=lambda: 0,
            sleeper=lambda _: pytest.fail("identity drift must not be retried"),
        )


@pytest.mark.parametrize("late_running", [False, True])
def test_restore_cloud_budget_rejects_pending_or_late_observation(late_running):
    former, candidate, observation = restored_cloud(InstanceCloudState.STOPPED)
    clock = [0.0]

    def read():
        if late_running:
            clock[0] = 3
            observation.former.state = InstanceCloudState.RUNNING
        return observation

    with pytest.raises(VerificationFailure) as error:
        rolling_executor.wait_for_restored_cloud(
            read=read,
            former_owner=former,
            candidate_owner=candidate,
            allocation_id="allocation",
            deadline=3,
            clock=lambda: clock[0],
            sleeper=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
        )
    assert error.value.first.predicate == "restoration-cloud-deadline-exceeded"
    assert clock[0] == 3


@dataclass(frozen=True)
class RestoreContext:
    wait_member: object
    host: object
    ssh: object = None
    ssh_policy: object = None


@pytest.mark.parametrize("refresh_seconds", [470, 601])
def test_restore_cloud_refresh_and_guest_share_one_deadline(monkeypatch, refresh_seconds):
    clock = [0.0]
    calls = []
    monkeypatch.setattr(rolling_executor.time, "monotonic", lambda: clock[0])

    def refresh(**kwargs):
        assert kwargs["deadline"] == 600
        clock[0] += refresh_seconds
        return "fresh-ssh", "fresh-policy"

    def wait(*_args, **kwargs):
        calls.append(kwargs["timeout_seconds"])
        return {}

    journal = SimpleNamespace(begin=lambda _: None, complete=lambda _: calls.append("complete"))
    ctx = RestoreContext(wait, SimpleNamespace(_refresh_vm_ha_rolling_ssh=refresh))
    if refresh_seconds > 600:
        with pytest.raises(rolling_executor._VMHARollingRestorationIncomplete):
            rolling_executor._vm_ha_rolling_wait_restored(
                ctx, journal, owner=OWNER, standby=STANDBY, restore="restore"
            )
        assert calls == []
    else:
        fresh = rolling_executor._vm_ha_rolling_wait_restored(
            ctx, journal, owner=OWNER, standby=STANDBY, restore="restore"
        )
        assert calls == [130, "complete"]
        assert fresh.ssh == "fresh-ssh" and fresh.ssh_policy == "fresh-policy"


class FakeJournal:
    def __init__(self, state):
        self.state = state
        self.calls: list[tuple[str, str]] = []

    def begin(self, effect):
        self.calls.append(("begin", effect))

    def complete(self, effect, resource_updates=None):
        self.calls.append(("complete", effect))

    def transition(self, successor):
        self.calls.append(("transition", successor.transaction.checkpoint))
        self.state = successor


class _LegStop(Exception):
    """Sentinel: the entry protocol finished and the fenced sequence began."""


def _raise(error):
    raise error


def leg_ctx(state, statuses):
    journal = FakeJournal(state)
    calls: list[tuple] = []

    def fetch(**kwargs):
        calls.append(("fetch", kwargs["expected_apply_locked"]))
        value = statuses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    inst = SimpleNamespace(
        hostname="gateway-1",
        instance_index=1,
        vm_ha_node=SimpleNamespace(node_id=STANDBY),
    )
    ssh = SimpleNamespace(
        install_vm_ha_apply_lock=lambda *a, **k: calls.append(("install",)) or "lock-receipt",
        clear_vm_ha_apply_lock=lambda *a, **k: calls.append(("clear",)),
        verify_vm_ha_apply_inhibition_quiescent=lambda *a, **k: _raise(_LegStop()),
    )
    ctx = SimpleNamespace(
        lifecycle_journal=journal,
        entry=lambda node_id: (inst, "target", SimpleNamespace(node_id=node_id)),
        ssh=ssh,
        local_cfg={},
        runtime_binding=SimpleNamespace(cluster_id="cluster-1"),
        operation_id="operation-1",
        username="ubuntu",
        management_key_path=None,
        ssh_client_auth=None,
        ssh_policy=None,
        artifact=SimpleNamespace(sha256="a" * 64),
        host=SimpleNamespace(_fetch_vm_ha_agent_status=fetch),
    )
    return ctx, journal, calls


def run_standby_leg(ctx):
    return rolling_executor._run_vm_ha_rolling_leg(
        ctx, role="standby", node_id=STANDBY, expected_owner=OWNER
    )


def test_prelock_promoted_standby_requests_role_refresh():
    ctx, journal, calls = leg_ctx(rolling_state(completed=STAGED), [PROMOTED_STANDBY])
    with pytest.raises(rolling_executor._RollingRolesContradiction):
        run_standby_leg(ctx)
    # Nothing was fenced: no lock effect, no lock install.
    assert ("install",) not in calls
    assert journal.calls == []


def test_prelock_promotion_after_transfer_is_a_typed_refusal():
    # The owner leg runs post-transfer, where a role refresh is inadmissible:
    # a promoted target refuses with the typed cause before any fencing.
    promoted_owner = {
        "data_plane_mode": "active",
        "observed_owner_node_id": OWNER,
        "pending_operation_id": None,
    }
    ctx, journal, calls = leg_ctx(rolling_state(completed=RESTORED), [promoted_owner])
    with pytest.raises(rolling_upgrade.RollingTargetPromoted, match="is not passive"):
        rolling_executor._run_vm_ha_rolling_leg(
            ctx, role="owner", node_id=OWNER, expected_owner=STANDBY
        )
    assert ("install",) not in calls
    assert journal.calls == []


def test_postlock_promotion_releases_the_lock_and_requests_refresh():
    # The probe-to-lock window: the lock is released and the (refresh-eligible)
    # contradiction restarts the legs instead of pinning reruns on the pending
    # lock effect.
    ctx, journal, calls = leg_ctx(
        rolling_state(completed=STAGED), [PASSIVE_UNDER_OWNER, PROMOTED_STANDBY]
    )
    with pytest.raises(rolling_executor._RollingRolesContradiction):
        run_standby_leg(ctx)
    assert calls.count(("clear",)) == 1
    assert ("begin", LOCK_EFFECT) in journal.calls
    assert ("complete", LOCK_EFFECT) not in journal.calls


def test_postlock_promotion_on_the_owner_leg_is_a_typed_refusal():
    promoted_owner = {
        "data_plane_mode": "active",
        "observed_owner_node_id": OWNER,
        "pending_operation_id": None,
    }
    passive_under_standby = {
        "data_plane_mode": "passive",
        "observed_owner_node_id": STANDBY,
        "pending_operation_id": None,
    }
    ctx, journal, calls = leg_ctx(
        rolling_state(completed=RESTORED), [passive_under_standby, promoted_owner]
    )
    with pytest.raises(rolling_upgrade.RollingTargetPromoted, match="promoted before fencing"):
        rolling_executor._run_vm_ha_rolling_leg(
            ctx, role="owner", node_id=OWNER, expected_owner=STANDBY
        )
    assert calls.count(("clear",)) == 1


def test_clean_leg_entry_fences_and_proceeds():
    ctx, journal, calls = leg_ctx(
        rolling_state(completed=STAGED), [PASSIVE_UNDER_OWNER, PASSIVE_UNDER_OWNER]
    )
    with pytest.raises(_LegStop):
        run_standby_leg(ctx)
    assert ("clear",) not in calls
    assert journal.calls[:2] == [("begin", LOCK_EFFECT), ("complete", LOCK_EFFECT)]


def test_resumed_fence_skips_the_entry_probes():
    state = rolling_state(completed=STAGED + (LOCK_EFFECT,))
    ctx, journal, calls = leg_ctx(state, [])
    with pytest.raises(_LegStop):
        run_standby_leg(ctx)
    assert all(call[0] != "fetch" for call in calls)
    assert ("install",) in calls  # idempotent re-fence stays


def test_inconclusive_probe_defers_to_the_fenced_verification():
    ctx, journal, calls = leg_ctx(
        rolling_state(completed=STAGED), [OSError("unreachable"), PASSIVE_UNDER_OWNER]
    )
    with pytest.raises(_LegStop):
        run_standby_leg(ctx)
    assert ("clear",) not in calls
    assert ("complete", LOCK_EFFECT) in journal.calls


def test_transition_refreshes_roles_and_restarts_legs(monkeypatch):
    journal = FakeJournal(rolling_state(completed=STAGED))
    leg_calls: list[tuple[str, str, str]] = []

    def fake_leg(ctx, *, role, node_id, expected_owner):
        leg_calls.append((role, node_id, expected_owner))
        if len(leg_calls) == 1:
            raise rolling_executor._RollingRolesContradiction(node_id)
        return None

    monkeypatch.setattr(rolling_executor, "_run_vm_ha_rolling_leg", fake_leg)
    monkeypatch.setattr(
        rolling_executor,
        "_run_vm_ha_rolling_transfer",
        lambda ctx, view: _raise(_LegStop()),
    )
    ctx = SimpleNamespace(lifecycle_journal=journal, artifact=SimpleNamespace(sha256="a" * 64))
    with pytest.raises(_LegStop):
        rolling_executor._run_vm_ha_rolling_transition(ctx)
    assert leg_calls == [("standby", STANDBY, OWNER), ("standby", OWNER, STANDBY)]
    assert ("transition", "rolling-roles-refreshed") in journal.calls


def admission_ctx(generations, planned="g" * 64):
    calls: list[tuple] = []

    def fetch(**kwargs):
        calls.append(("fetch", kwargs.get("require_local_generation")))
        return {"generation_id": generations.pop(0)}

    def wait_member(*_args, **_kwargs):
        calls.append(("wait",))
        raise _LegStop()

    staged = []
    for index, node in enumerate((OWNER, STANDBY)):
        inst = SimpleNamespace(
            hostname=f"gateway-{index}",
            instance_index=index,
            vm_ha_node=SimpleNamespace(node_id=node),
        )
        staged.append(
            (inst, f"target-{index}", SimpleNamespace(node_id=node, generation_id=planned))
        )
    package = SimpleNamespace(
        observation={"package_version": "0.7.1"}, manifest={"version": "0.7.2"}
    )
    host = SimpleNamespace(
        _fetch_vm_ha_agent_status=fetch,
        _vm_ha_mtls_pair_statuses=lambda **_k: (
            (),
            {
                OWNER: {"certificate_fingerprint": "f1"},
                STANDBY: {"certificate_fingerprint": "f2"},
            },
            True,
        ),
        _vm_ha_mtls_fast_path_cross_pinned=lambda statuses, exact: True,
        _canonical_digest=lambda values: "d" * 64,
        _run_vm_ha_auto_healing_action=lambda **_k: "healing",
        _vm_ha_auto_healing_is_terminal=lambda healing, expected: True,
    )
    ctx = SimpleNamespace(
        staged=staged,
        artifact=SimpleNamespace(dependency_plans={item[0].hostname: package for item in staged}),
        ssh=SimpleNamespace(require_vm_ha_heartbeat_v6=lambda *a, **k: None),
        local_cfg={},
        runtime_binding=SimpleNamespace(cluster_id="cluster-1"),
        local_config_file=None,
        operation_id="operation-1",
        username="ubuntu",
        management_key_path=None,
        ssh_client_auth=None,
        ssh_policy=None,
        wait_member=wait_member,
        host=host,
    )
    return ctx, calls


def test_admission_fails_fast_on_configuration_generation_change():
    ctx, calls = admission_ctx(generations=["h" * 64])
    result = rolling_executor._vm_ha_rolling_execution_admission(
        ctx, current_owner_node_id=OWNER, ordered_instances=[]
    )
    assert result is None
    # The 90-second baseline waits were never entered.
    assert ("wait",) not in calls
    assert ("fetch", False) in calls


def test_admission_with_matching_generations_reaches_the_baseline_waits():
    ctx, calls = admission_ctx(generations=["g" * 64, "g" * 64])
    with pytest.raises(_LegStop):
        rolling_executor._vm_ha_rolling_execution_admission(
            ctx, current_owner_node_id=OWNER, ordered_instances=[]
        )
    assert ("wait",) in calls


def test_admission_with_inconclusive_generation_probe_still_waits():
    ctx, calls = admission_ctx(generations=[])

    def failing_fetch(**_kwargs):
        raise OSError("unreachable")

    ctx.host._fetch_vm_ha_agent_status = failing_fetch
    with pytest.raises(_LegStop):
        rolling_executor._vm_ha_rolling_execution_admission(
            ctx, current_owner_node_id=OWNER, ordered_instances=[]
        )
    assert ("wait",) in calls


def test_timeout_expired_probe_is_inconclusive_for_the_leg():
    import subprocess

    ctx, journal, calls = leg_ctx(
        rolling_state(completed=STAGED),
        [subprocess.TimeoutExpired(cmd="ssh", timeout=5), PASSIVE_UNDER_OWNER],
    )
    with pytest.raises(_LegStop):
        run_standby_leg(ctx)
    assert ("clear",) not in calls
    assert ("complete", LOCK_EFFECT) in journal.calls


def test_admission_timeout_expired_probe_still_reaches_the_waits():
    import subprocess

    ctx, calls = admission_ctx(generations=[])

    def timing_out(**_kwargs):
        raise subprocess.TimeoutExpired(cmd="ssh", timeout=5)

    ctx.host._fetch_vm_ha_agent_status = timing_out
    with pytest.raises(_LegStop):
        rolling_executor._vm_ha_rolling_execution_admission(
            ctx, current_owner_node_id=OWNER, ordered_instances=[]
        )
    assert ("wait",) in calls


def test_admission_stale_policy_digests_fail_fast():
    ctx, calls = admission_ctx(generations=[])

    class FakeStale(ValueError):
        predicate = "policy-digests-stale"

    def stale(**_kwargs):
        raise FakeStale("digests differ")

    ctx.host._fetch_vm_ha_agent_status = stale
    assert (
        rolling_executor._vm_ha_rolling_execution_admission(
            ctx, current_owner_node_id=OWNER, ordered_instances=[]
        )
        is None
    )
    assert ("wait",) not in calls


def test_second_contradiction_after_refresh_is_a_typed_refusal(monkeypatch):
    journal = FakeJournal(rolling_state(completed=STAGED))
    leg_calls: list[tuple[str, str, str]] = []

    def fake_leg(ctx, *, role, node_id, expected_owner):
        leg_calls.append((role, node_id, expected_owner))
        raise rolling_executor._RollingRolesContradiction(node_id)

    monkeypatch.setattr(rolling_executor, "_run_vm_ha_rolling_leg", fake_leg)
    ctx = SimpleNamespace(lifecycle_journal=journal, artifact=SimpleNamespace(sha256="a" * 64))
    with pytest.raises(rolling_upgrade.RollingTargetPromoted, match="promoted again"):
        rolling_executor._run_vm_ha_rolling_transition(ctx)
    assert len(leg_calls) == 2
    assert ("transition", "rolling-roles-refreshed") in journal.calls
