from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_vm_ha_corrective import failed_release
from test_vm_ha_lifecycle import _replacement_observation, _replacement_state
from test_vm_ha_prehost import fixture as prehost_checkpoint
from test_vm_ha_upgrade_recovery import checkpoint

from nebius_vpngw.cli import _vm_ha_failed_passive_replacement_plan
from nebius_vpngw.deploy import vm_ha_corrective, vm_ha_upgrade_recovery
from nebius_vpngw.deploy.vm_ha_lifecycle import (
    vm_ha_passive_replacement_binding_key,
    vm_ha_passive_replacement_effect,
)


def with_replacement_history(state, cycles=(1,)):
    """A later ordinary apply retains ownership, without replacement execution."""
    target = state.members[1]
    bindings = dict(state.transaction.resource_bindings)
    retired_compute, retired_disk = "retired-vm", "retired-disk"
    for index, cycle in enumerate(cycles):
        compute = target.compute_id if index == len(cycles) - 1 else f"replacement-vm-{cycle}"
        disk = target.disk_id if index == len(cycles) - 1 else f"replacement-disk-{cycle}"
        values = {
            "approval": f"{cycle:064x}",
            "retired-compute": retired_compute,
            "retired-disk": retired_disk,
            "compute": compute,
            "disk": disk,
        }
        bindings.update(
            {vm_ha_passive_replacement_binding_key(k, target.instance_name, cycle): v
             for k, v in values.items()}
        )
        retired_compute, retired_disk = compute, disk
    return replace(
        state,
        transaction=replace(state.transaction, resource_bindings=tuple(sorted(bindings.items()))),
    )


@pytest.mark.parametrize("pending", [None, "delete-compute", "create-compute", "unrelated"])
def test_planner_replays_only_current_unfinished_cycle(pending):
    observation = _replacement_observation()
    plan = SimpleNamespace(vm_ha=True)
    state = _replacement_state().authorize_failed_passive_replacement(
        passive_instance_name="gateway-1",
        approval_digest="d" * 64,
        retired_compute_id="vm-1",
        retired_disk_id="disk-1",
        current_observation=observation,
    )
    if pending == "unrelated":
        with pytest.raises(ValueError, match="current unfinished cycle"):
            _vm_ha_failed_passive_replacement_plan(plan, state.begin_effect(pending), observation)
        return
    if pending:
        state = state.begin_effect(vm_ha_passive_replacement_effect("gateway-1", 1, pending))
    assert _vm_ha_failed_passive_replacement_plan(plan, state, observation) == ("gateway-1", "d" * 64)


@pytest.mark.parametrize("cycles", [(1,), (2,), (1, 2, 10)])
@pytest.mark.parametrize("pending", [None, "construct-authoritative-runtime-binding"])
def test_prehost_reapply_never_offers_retained_replacement_approval(cycles, pending):
    state, observation, _, _ = prehost_checkpoint()
    state = with_replacement_history(state, cycles)
    if pending:
        state = replace(state, transaction=replace(state.transaction, pending_effect=pending))
    before = state.to_dict()
    with pytest.raises(ValueError, match="no durable bootstrap-timeout evidence"):
        _vm_ha_failed_passive_replacement_plan(SimpleNamespace(vm_ha=True), state, observation)
    assert state.to_dict() == before


@pytest.mark.parametrize("cycles", [(1,), (2,), (1, 2, 10)])
@pytest.mark.parametrize("kind", ["corrective", "upgrade"])
def test_completed_replacement_history_allows_later_host_recovery(kind, cycles):
    state = with_replacement_history(failed_release() if kind == "corrective" else checkpoint(), cycles)
    validator = vm_ha_corrective if kind == "corrective" else vm_ha_upgrade_recovery
    before = state.to_dict()
    validator.validate_checkpoint(state)
    assert state.to_dict() == before


@pytest.mark.parametrize("kind", ["corrective", "upgrade"])
@pytest.mark.parametrize("mutation", [
    "missing-retired-disk", "missing-replacement-disk", "malformed-approval",
    "foreign-member", "different-compute", "different-disk", "raw-binding-drift",
    "active-approval", "active-effect", "standby-execution", "unknown-history",
    "disconnected-cycle",
])
def test_unsettled_or_ambiguous_replacement_cannot_use_host_recovery(kind, mutation):
    state = with_replacement_history(failed_release() if kind == "corrective" else checkpoint(), (1, 2))
    tx = state.transaction
    name = state.members[1].instance_name
    bindings = dict(tx.resource_bindings)
    def key(field, cycle=2):
        return vm_ha_passive_replacement_binding_key(field, name, cycle)

    if mutation == "missing-retired-disk":
        del bindings[key("retired-disk")]
    elif mutation == "missing-replacement-disk":
        del bindings[key("disk")]
    elif mutation == "malformed-approval":
        bindings[key("approval")] = "untrusted-approval"
    elif mutation == "foreign-member":
        bindings[key("approval").replace(name, "foreign")] = bindings.pop(key("approval"))
    elif mutation == "different-compute":
        bindings[key("compute")] = "foreign-vm"
    elif mutation == "different-disk":
        bindings[key("disk")] = "foreign-disk"
    elif mutation == "raw-binding-drift":
        bindings["compute:" + name] = "foreign-vm"
    elif mutation == "active-approval":
        tx = replace(tx, approval_digest=bindings[key("approval")])
    elif mutation == "active-effect":
        tx = replace(tx, completed_effects=(*tx.completed_effects, "replace-missing-" + name + "-intent"))
    elif mutation == "standby-execution":
        bindings["standby-replacement-disk-name:" + name] = "pending-disk"
    elif mutation == "unknown-history":
        bindings["passive-replacement-unknown:" + name] = "unknown"
    elif mutation == "disconnected-cycle":
        bindings[key("retired-disk")] = "unrelated-disk"
    state = replace(state, transaction=replace(tx, resource_bindings=tuple(sorted(bindings.items()))))
    validator = vm_ha_corrective if kind == "corrective" else vm_ha_upgrade_recovery
    with pytest.raises(ValueError):
        validator.validate_checkpoint(state)
