from __future__ import annotations

import json
from dataclasses import replace

import pytest
from test_vm_ha_lifecycle import _missing_standby_state

from nebius_vpngw.deploy.recovery import CAUSES
from nebius_vpngw.deploy.vm_ha_apply_owner import (
    REFRESHED_PREFIX,
    ApplyOwnerChanged,
    bound_owner,
    refresh_blocker,
    refresh_owner,
    require_unchanged,
    validate_successor,
)
from nebius_vpngw.deploy.vm_ha_lifecycle import (
    VMHALifecycleStatus,
    _validate_successor,
    normalize_vm_ha_observation,
    vm_ha_effective_resource_bindings,
)

STAGED = ("stage-node-0", "stage-node-1")
NODE_IDS = {("vm-0", "eth0"): "node-0", ("vm-1", "eth0"): "node-1"}


def observation(owner: int, *, revisions=(7, 8), routes=(), states=("running", "running")) -> dict:
    return {
        "members": [
            {
                "aliases": ["allocation-1"] if index == owner else [],
                "boot_disk_id": f"disk-{index}",
                "compute_id": f"vm-{index}",
                "compute_revision": str(revisions[index]),
                "instance_name": f"gateway-{index}",
                "network_interface_name": "eth0",
                "present": True,
                "state": states[index],
            }
            for index in range(2)
        ],
        "route_targets": [],
        "routes": list(routes),
        "shared_allocation": {
            "allocation_id": "allocation-1",
            "owner": {"compute_id": f"vm-{owner}", "network_interface_name": "eth0"},
            "present": True,
        },
    }


def activating(*, completed=STAGED, pending=None, bindings=None, states=("running", "running")):
    active = _missing_standby_state(start_replacement=False)
    merged = dict(active.transaction.resource_bindings)
    merged.update(bindings or {})
    return replace(
        active,
        status=VMHALifecycleStatus.ACTIVATING,
        transaction=replace(
            active.transaction,
            pending_effect=pending,
            completed_effects=tuple(sorted(completed)),
            resource_bindings=tuple(sorted(merged.items())),
            observation=normalize_vm_ha_observation(observation(0, states=states)),
        ),
    )


class Journal:
    def __init__(self, state):
        self.state = state
        self.written = []

    def transition(self, state):
        _validate_successor(self.state, state)
        self.written.append(state)
        self.state = state


def test_refresh_rebinds_moved_owner_and_round_trips_validation():
    previous = activating()
    successor = refresh_owner(previous, observation=observation(1, revisions=(8, 9)))
    assert bound_owner(successor) == ("vm-1", "eth0")
    assert [m.alias_allocation_ids for m in successor.members] == [(), ("allocation-1",)]
    assert [m.compute_revision for m in successor.members] == ["8", "9"]
    bindings = dict(successor.transaction.resource_bindings)
    audit = json.loads(bindings[REFRESHED_PREFIX + "1"])
    assert audit["displaced_owner"] == {"compute_id": "vm-0", "network_interface_name": "eth0"}
    assert audit["owner"] == {"compute_id": "vm-1", "network_interface_name": "eth0"}
    assert REFRESHED_PREFIX + "1" not in vm_ha_effective_resource_bindings(bindings)
    assert validate_successor(previous, successor) is True
    _validate_successor(previous, successor)


@pytest.mark.parametrize(
    "completed, pending",
    [
        (STAGED + ("install-apply-lock-node-1",), None),
        (STAGED, "install-apply-lock-node-1"),
        (STAGED + ("stop-upgrade-writers-node-1",), None),
        (STAGED + ("install-owner-adoption-node-0",), None),
        (STAGED + ("prepare-rolling-upgrade",), None),
    ],
)
def test_refresh_is_refused_once_fencing_started(completed, pending):
    state = activating(completed=completed, pending=pending)
    assert refresh_blocker(state) is not None
    with pytest.raises(ValueError, match="not admitted"):
        refresh_owner(state, observation=observation(1))


def test_journal_only_upgrade_intent_does_not_block_refresh():
    state = activating(completed=STAGED + ("prepare-heartbeat-upgrade",))
    assert refresh_blocker(state) is None


def test_refresh_refuses_drift_beyond_ownership():
    route = {"route_id": "route-1", "revision": "3"}
    with pytest.raises(ValueError, match="beyond ownership at: /routes, /routes/0/revision"):
        refresh_owner(activating(), observation=observation(1, routes=[route]))


def test_refresh_refuses_unchanged_or_inexact_owner():
    with pytest.raises(ValueError, match="changed exact cloud owner"):
        refresh_owner(activating(), observation=observation(0))
    misplaced = observation(1)
    misplaced["members"][0]["aliases"] = ["allocation-1"]
    with pytest.raises(ValueError, match="alias placement"):
        refresh_owner(activating(), observation=misplaced)


def test_tampered_or_forged_refresh_records_are_refused():
    previous = activating()
    successor = refresh_owner(previous, observation=observation(1))
    bindings = dict(successor.transaction.resource_bindings)
    bindings["shared-allocation-owner-compute"] = "vm-0"
    tampered = replace(
        successor,
        transaction=replace(
            successor.transaction, resource_bindings=tuple(sorted(bindings.items()))
        ),
    )
    with pytest.raises(ValueError):
        validate_successor(previous, tampered)
    forged = replace(
        previous,
        transaction=previous.transaction.advance(
            predecessor_sha256=previous.record_sha256,
            resource_updates={REFRESHED_PREFIX + "1": "{}"},
        ),
    )
    with pytest.raises(ValueError, match="lacks its exact transition"):
        _validate_successor(previous, forged)


def test_require_unchanged_refreshes_then_refuses_with_rerun_action():
    journal = Journal(activating())
    with pytest.raises(ApplyOwnerChanged, match="moved from node-0 to node-1") as raised:
        require_unchanged(journal, observation(1), node_ids=NODE_IDS)
    assert "rerun the same apply to re-plan" in str(raised.value)
    assert raised.value.first.predicate == "apply-owner-changed"
    assert "apply-owner-changed" in CAUSES
    assert len(journal.written) == 1 and bound_owner(journal.state) == ("vm-1", "eth0")
    # The refreshed binding now matches the cloud: the rerun proceeds.
    require_unchanged(journal, observation(1), node_ids=NODE_IDS)
    assert len(journal.written) == 1


def test_require_unchanged_after_fencing_refuses_without_rebinding():
    journal = Journal(activating(completed=STAGED + ("install-apply-lock-node-1",)))
    with pytest.raises(ApplyOwnerChanged, match="checkpoint-binding-changed until the cloud"):
        require_unchanged(journal, observation(1), node_ids=NODE_IDS)
    assert journal.written == []


def test_require_unchanged_is_silent_for_the_bound_owner():
    journal = Journal(activating())
    require_unchanged(journal, observation(0), node_ids=NODE_IDS)
    assert journal.written == []


def test_normal_failover_persists_stopped_former_owner_before_retry():
    journal = Journal(activating())
    moved = observation(1, revisions=(8, 9), states=("stopped", "running"))
    with pytest.raises(ApplyOwnerChanged):
        require_unchanged(journal, moved, node_ids=NODE_IDS)
    assert len(journal.written) == 1
    assert bound_owner(journal.state) == ("vm-1", "eth0")
    leaves = dict(journal.state.transaction.observation)
    assert json.loads(leaves["/members/0/state"]) == "stopped"
    assert json.loads(leaves["/members/1/state"]) == "running"
    require_unchanged(journal, moved, node_ids=NODE_IDS)
    assert len(journal.written) == 1


@pytest.mark.parametrize("state", ["stopped", "stopping", "error", "unknown", None])
def test_refresh_refuses_non_running_new_owner(state):
    with pytest.raises(ValueError, match="current owner running"):
        refresh_owner(activating(), observation=observation(1, states=("stopped", state)))


@pytest.mark.parametrize("state", ["stopping", "error", "unknown", None])
def test_refresh_refuses_unhealthy_displaced_owner(state):
    with pytest.raises(ValueError, match="displaced owner running or stopped"):
        refresh_owner(activating(), observation=observation(1, states=(state, "running")))


def test_refresh_accepts_unchanged_stopped_former_owner():
    successor = refresh_owner(
        activating(states=("stopped", "running")),
        observation=observation(1, states=("stopped", "running")),
    )
    assert bound_owner(successor) == ("vm-1", "eth0")


@pytest.mark.parametrize("before", [("stopped", "running"), ("running", "stopped")])
def test_refresh_refuses_other_member_state_transitions(before):
    with pytest.raises(ValueError, match="beyond ownership at: /members/"):
        refresh_owner(activating(states=before), observation=observation(1))


@pytest.mark.parametrize("index", [0, 1])
def test_refresh_refuses_missing_member_state(index):
    moved = observation(1, states=("stopped", "running"))
    del moved["members"][index]["state"]
    with pytest.raises(ValueError, match="owner running"):
        refresh_owner(activating(), observation=moved)
