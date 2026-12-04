"""Only the planned, unsubmitted former-owner reboot may refresh package admission."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from nebius_vpngw.deploy import ordinary_apply, ordinary_handoff, package_reservation, vm_ha_package
from nebius_vpngw.ha_package_contract import PACKAGE_FIELDS


@pytest.fixture
def rolling_package(tmp_path, monkeypatch):
    before = dict.fromkeys(PACKAGE_FIELDS, None)
    before.update(boot_id="old-boot", files={"agent": "old-digest"}, package_version="0.7.2")
    current = deepcopy(before)
    current["boot_id"] = "restored-boot"
    inventory = {"dependencies": {"example": "1.0"}}
    plan = vm_ha_package.VMHAPackagePlan(
        "target",
        SimpleNamespace(hostname="gateway-0"),
        tmp_path / "wheel.whl",
        {"wheel_sha256": "a" * 64, "ha_parent": "b" * 64},
        before,
        [],
        ["install"],
        "gateway-0",
        SimpleNamespace(cleanup=lambda: None),
        uploaded_payload_identity="prior-boot-payload",
        _inventory=inventory,
    )
    calls = []
    ssh = object()

    def remote(selected, target, instance, local, request):
        assert selected is ssh  # A pre-transfer SSH closure cannot supply fresh authority.
        assert target == plan.target and instance is plan.instance
        assert request == {"action": "inspect-package", "manifest": plan.manifest}
        calls.append("inspect")
        return {"observation": deepcopy(current), "dependency_inventory": deepcopy(inventory)}

    monkeypatch.setattr(ordinary_apply, "remote", remote)
    monkeypatch.setattr(
        ordinary_handoff, "observe_guarded", lambda *args: {"state": "NOT_SUBMITTED"}
    )
    monkeypatch.setattr(package_reservation, "read", lambda *args: None)
    token = package_reservation.SCOPE.set((tmp_path, "c" * 32, "d" * 64))
    try:
        yield plan, current, inventory, ssh, calls
    finally:
        package_reservation.SCOPE.reset(token)


def refresh(fixture):
    plan, _current, _inventory, ssh, _calls = fixture
    vm_ha_package.refresh_unsubmitted_rolling_boot(
        ssh, plan, {}, checkpoint_conversion={"node_id": "node-0"}
    )


def test_planned_reboot_refreshes_only_boot_and_restages(rolling_package):
    plan, current, inventory, _ssh, calls = rolling_package
    original = deepcopy(plan.envelope)
    refresh(rolling_package)
    assert plan.observation == current
    assert {**plan.observation, "boot_id": "old-boot"} == original["predecessor"]
    assert plan.manifest == original["desired"] and plan._inventory == inventory
    assert plan.uploaded_payload_identity is None
    plan.assert_predecessor()
    assert calls == ["inspect", "inspect"]
    # Reconstructed current-boot plans safely re-enter without changing authority.
    refresh(rolling_package)
    assert plan.observation == current


@pytest.mark.parametrize("field", [k for k in PACKAGE_FIELDS if k != "boot_id"])
def test_non_boot_predecessor_drift_refuses_refresh(rolling_package, field):
    plan, current, _inventory, _ssh, _calls = rolling_package
    original = deepcopy(plan.envelope)
    current[field] = {"unexpected": "change"}
    with pytest.raises(vm_ha_package.VMHAAgentPackageError, match="beyond the planned reboot"):
        refresh(rolling_package)
    assert plan.envelope == original and plan.uploaded_payload_identity == "prior-boot-payload"


@pytest.mark.parametrize(
    "failure", ["inventory", "pending", "empty-boot", "missing-owner", "identity"]
)
def test_refresh_requires_exact_fresh_unsubmitted_authority(rolling_package, monkeypatch, failure):
    plan, current, inventory, _ssh, _calls = rolling_package
    original = deepcopy(plan.envelope)
    token = None
    if failure == "inventory":
        plan._inventory = {"different": "approved inventory"}
    elif failure == "pending":
        current["runtime_pending"] = {"operation": "other-work"}
    elif failure == "empty-boot":
        current["boot_id"] = ""
    elif failure == "missing-owner":
        token = package_reservation.SCOPE.set(None)
    else:

        def changed_identity(*args):
            raise RuntimeError("Compute lifecycle identity changed")

        monkeypatch.setattr(ordinary_handoff, "observe_guarded", changed_identity)
    try:
        with pytest.raises(RuntimeError):
            refresh(rolling_package)
        assert plan.envelope == original
    finally:
        if token is not None:
            package_reservation.SCOPE.reset(token)


@pytest.mark.parametrize("admission", ["plan-reservation", "protected-reservation", "owned-worker"])
def test_existing_package_admissions_are_never_rebound(rolling_package, monkeypatch, admission):
    plan, _current, _inventory, _ssh, calls = rolling_package
    original = deepcopy(plan.envelope)
    if admission == "plan-reservation":
        plan.reservation = {"immutable": True}
    elif admission == "protected-reservation":
        monkeypatch.setattr(package_reservation, "read", lambda *args: {"immutable": True})
    else:
        monkeypatch.setattr(
            ordinary_handoff, "observe_guarded", lambda *args: {"state": "PREPARED"}
        )
    refresh(rolling_package)
    assert plan.envelope == original and calls == []
    assert plan.uploaded_payload_identity == "prior-boot-payload"


@pytest.mark.parametrize("restored", [True, False])
def test_former_owner_leg_refreshes_boot_before_package_submission(
    rolling_package, monkeypatch, restored
):
    from test_rolling_executor import leg_ctx
    from test_rolling_upgrade import OWNER, RESTORED, STANDBY, rolling_state

    from nebius_vpngw.deploy import rolling_executor, rolling_upgrade

    plan, current, _inventory, _ssh, calls = rolling_package
    state = rolling_state(completed=RESTORED if restored else RESTORED[:-1])
    passive = {
        "data_plane_mode": "passive",
        "observed_owner_node_id": STANDBY,
        "pending_operation_id": None,
    }
    ctx, _journal, protocol = leg_ctx(state, [passive, passive])
    instance, _, _ = ctx.entry(OWNER)
    instance.hostname = plan.instance.hostname
    instance.vm_ha_node.node_id = OWNER
    instance.vm_ha_generation = SimpleNamespace(generation_id="generation")
    plan.instance = instance
    plan.target = "target"
    ctx.artifact.dependency_plans = ((instance.hostname, plan),)
    ctx.ssh.verify_vm_ha_apply_inhibition_quiescent = lambda *a, **k: protocol.append(
        ("quiescent",)
    )
    ctx.ssh.stop_vm_ha_mutation_services = lambda *a, **k: protocol.append(("stopped",))

    def inspect(selected, *args):
        assert selected is ctx.ssh
        assert ("quiescent",) in protocol and ("stopped",) in protocol
        calls.append("inspect-current-ssh")
        return {"observation": deepcopy(current), "dependency_inventory": deepcopy(plan._inventory)}

    monkeypatch.setattr(ordinary_apply, "remote", inspect)

    class PackageReached(Exception):
        pass

    def prepare(*args, **kwargs):
        assert plan.observation["boot_id"] == "restored-boot"
        assert rolling_upgrade.restore_effect(OWNER) in state.transaction.completed_effects
        raise PackageReached

    ctx.host._prepare_vm_ha_agent_package = prepare
    expected = PackageReached if restored else RuntimeError
    with pytest.raises(expected):
        rolling_executor._run_vm_ha_rolling_leg(
            ctx, role="owner", node_id=OWNER, expected_owner=STANDBY
        )
    assert calls == (["inspect-current-ssh"] if restored else [])
