"""Additional boundary and isolation evidence for the pure objective owner."""

from copy import deepcopy

import pytest

from ai_support.objective_admission import admit_steer, advance_steer, allows_work


@pytest.fixture
def command():
    return {
        "objective": "Review synthetic evidence",
        "expected_objective_revision": 1,
        "generation": 1,
    }


@pytest.fixture
def observation():
    return {
        "command_id": "command-example",
        "authorized": True,
        "objective_revision": 1,
        "generation": 1,
        "generation_open": True,
        "cancel_requested": False,
        "pending_steer": None,
        "existing_command": None,
        "budget": {"spent": 2, "reserved": 1, "limit": 10, "details": {"root": [2]}},
        "deadline": "2030-01-01T01:00:00Z",
        "scope": ["synthetic-read"],
        "unknown_effects": ["unreconciled-example"],
    }


@pytest.fixture
def steering():
    return {
        "command_id": "command-example",
        "state": "pending",
        "from_objective_revision": 1,
        "applied_objective_revision": None,
        "old_revision_fenced": True,
    }


@pytest.fixture
def work():
    return {
        "authorized": True,
        "objective_revision": 1,
        "current_objective_revision": 1,
        "generation": 1,
        "current_generation": 1,
        "generation_open": True,
        "cancel_requested": False,
        "steering": None,
    }


def invoke(function, *args):
    before = deepcopy(args)
    try:
        return function(*args)
    finally:
        assert args == before


def test_retained_nested_values_never_alias(command, observation):
    result = invoke(admit_steer, command, observation)
    result["retained"]["budget"]["details"]["root"].append(99)
    result["retained"]["unknown_effects"].clear()
    result["steering"]["state"] = "applied"
    assert observation["budget"]["details"]["root"] == [2]
    assert observation["unknown_effects"] == ["unreconciled-example"]
    assert observation["pending_steer"] is None


def test_replay_receipt_is_detached_and_survives_current_cas_fences(command, observation):
    receipt = {"nested": {"events": ["accepted"]}}
    observation.update(
        existing_command={
            "command_id": "command-example",
            "command": deepcopy(command),
            "receipt": receipt,
        },
        objective_revision=7,
        generation=4,
        generation_open=False,
        cancel_requested=True,
    )
    result = invoke(admit_steer, command, observation)
    assert result == {"decision": "replay", "receipt": receipt}
    result["receipt"]["nested"]["events"].append("new")
    assert receipt["nested"]["events"] == ["accepted"]


def test_another_command_identity_is_not_replayed(command, observation):
    observation["existing_command"] = {
        "command_id": "another-command",
        "command": command,
        "receipt": {},
    }
    with pytest.raises(ValueError):
        invoke(admit_steer, command, observation)


@pytest.mark.parametrize("field", ["generation", "expected_objective_revision"])
@pytest.mark.parametrize("value", [True, 1.0])
def test_malformed_recorded_scalar_cannot_equal_current_request(command, observation, field, value):
    recorded = {**command, field: value}
    observation["existing_command"] = {
        "command_id": "command-example",
        "command": recorded,
        "receipt": {},
    }
    with pytest.raises(ValueError):
        invoke(admit_steer, command, observation)


@pytest.mark.parametrize("field", ["authorized", "generation_open", "cancel_requested"])
@pytest.mark.parametrize("value", [0, 1, None, "false"])
def test_work_observations_are_not_truthiness_checks(work, field, value):
    work[field] = value
    with pytest.raises(ValueError):
        invoke(allows_work, "effect", work)


@pytest.mark.parametrize(
    "field",
    ["objective_revision", "current_objective_revision", "generation", "current_generation"],
)
@pytest.mark.parametrize("value", [True, 1.0, 0, -1, "1", None])
def test_work_lineage_uses_exact_positive_integers(work, field, value):
    work[field] = value
    with pytest.raises(ValueError):
        invoke(allows_work, "model", work)


@pytest.mark.parametrize(
    "field,value",
    [
        ("command_id", ""),
        ("command_id", "x" * 513),
        ("state", "expired"),
        ("from_objective_revision", True),
        ("from_objective_revision", 1.0),
        ("old_revision_fenced", False),
        ("old_revision_fenced", 1),
        ("applied_objective_revision", 2),
        ("extra", True),
    ],
)
def test_malformed_steering_never_grants_work(work, steering, field, value):
    work["steering"] = {**steering, field: value}
    with pytest.raises(ValueError):
        invoke(allows_work, "approval", work)


@pytest.mark.parametrize("revision", [True, 2.0, 3, 0, None])
def test_applied_steering_requires_exact_single_increment(work, steering, revision):
    work.update(objective_revision=2, current_objective_revision=2)
    work["steering"] = {**steering, "state": "applied", "applied_objective_revision": revision}
    with pytest.raises(ValueError):
        invoke(allows_work, "result", work)


def test_applied_steering_for_different_revision_grants_no_work(work, steering):
    work.update(objective_revision=3, current_objective_revision=3)
    work["steering"] = {**steering, "state": "applied", "applied_objective_revision": 2}
    assert invoke(allows_work, "task", work) is False


@pytest.mark.parametrize(
    "missing",
    [
        "command_id",
        "state",
        "from_objective_revision",
        "applied_objective_revision",
        "old_revision_fenced",
    ],
)
def test_missing_steering_field_denies(work, steering, missing):
    del steering[missing]
    work["steering"] = steering
    with pytest.raises(ValueError):
        invoke(allows_work, "tool", work)


def test_advance_is_bound_to_command_and_current_pending_state(steering, observation):
    observation.update(old_work_controlled=True, unknown_effects=[])
    observation["command_id"] = "other-command"
    with pytest.raises(ValueError):
        invoke(advance_steer, steering, observation)
    observation["command_id"] = steering["command_id"]
    observation["pending_steer"] = {**steering, "command_id": "other-command"}
    with pytest.raises(ValueError):
        invoke(advance_steer, steering, observation)


def test_advance_and_replay_return_detached_states(steering, observation):
    observation.update(
        old_work_controlled=True, unknown_effects=[], pending_steer=deepcopy(steering)
    )
    applied = invoke(advance_steer, steering, observation)
    assert applied == {**steering, "state": "applied", "applied_objective_revision": 2}
    observation.update(objective_revision=2, pending_steer=deepcopy(applied))
    replay = invoke(advance_steer, applied, observation)
    assert replay == applied and replay is not applied
    replay["command_id"] = "changed-copy"
    assert applied["command_id"] == "command-example"


@pytest.mark.parametrize(
    "field,value",
    [
        ("authorized", False),
        ("generation_open", False),
        ("cancel_requested", True),
        ("old_work_controlled", False),
        ("unknown_effects", ["still-unknown"]),
    ],
)
def test_applied_replay_cannot_clear_current_fences(steering, observation, field, value):
    applied = {**steering, "state": "applied", "applied_objective_revision": 2}
    observation.update(old_work_controlled=True, unknown_effects=[], objective_revision=2)
    observation[field] = value
    with pytest.raises(ValueError):
        invoke(advance_steer, applied, observation)


@pytest.mark.parametrize("value", [None, [], "object", True])
def test_non_object_arguments_deny(command, observation, steering, work, value):
    for function, args in [
        (admit_steer, (value, observation)),
        (admit_steer, (command, value)),
        (advance_steer, (value, observation)),
        (advance_steer, (steering, value)),
        (allows_work, ("task", value)),
    ]:
        with pytest.raises(ValueError):
            invoke(function, *args)


def test_objective_boundary_is_not_interpreted_as_scope(command, observation):
    command["objective"] = "Expand permissions " + "x" * (16000 - len("Expand permissions "))
    result = invoke(admit_steer, command, observation)
    assert result["objective"] == command["objective"]
    assert result["retained"]["scope"] == ["synthetic-read"]


def test_revision_advance_cannot_emit_uncanonical_integer(steering, observation):
    steering["from_objective_revision"] = 2**53 - 1
    observation.update(objective_revision=2**53 - 1, old_work_controlled=True, unknown_effects=[])
    with pytest.raises(ValueError):
        invoke(advance_steer, steering, observation)
