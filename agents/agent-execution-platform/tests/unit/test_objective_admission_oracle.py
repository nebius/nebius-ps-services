"""Frozen W-01-C3/X-32 pure-owner contract, not transaction/Temporal proof.

API: admit_steer(command, observation), advance_steer(steering, observation),
and allows_work(kind, observation). Rejections raise ValueError; input mappings
are never mutated. Current authentication and all observations are supplied by
the integrating trusted owner, which must obtain them atomically.
Source: workflows-and-effects.md, Approvals, steering and cancellation.
"""

from copy import deepcopy

import pytest

from ai_support import objective_admission as owner


def command():
    return {
        "objective": "Inspect the synthetic target",
        "expected_objective_revision": 3,
        "generation": 2,
    }


def observation():
    return {
        "command_id": "steer-fixture",
        "authorized": True,
        "objective_revision": 3,
        "generation": 2,
        "generation_open": True,
        "cancel_requested": False,
        "pending_steer": None,
        "existing_command": None,
        "budget": {"spent": 9, "reserved": 4, "limit": 20},
        "deadline": "2030-01-01T01:00:00Z",
        "scope": ["synthetic-target-read"],
        "unknown_effects": ["effect-fixture"],
    }


def pending():
    return {
        "command_id": "steer-fixture",
        "state": "pending",
        "from_objective_revision": 3,
        "applied_objective_revision": None,
        "old_revision_fenced": True,
    }


def invoke(fn, *args):
    before = deepcopy(args)
    try:
        return fn(*args)
    finally:
        assert args == before, "pure admission mutated caller observations"


def test_admission_freezes_pending_and_preserves_resources():
    cmd, obs = command(), observation()
    result = invoke(owner.admit_steer, cmd, obs)
    assert result == {
        "decision": "admit",
        "objective": cmd["objective"],
        "steering": pending(),
        "retained": {k: obs[k] for k in ("budget", "deadline", "scope", "unknown_effects")},
    }
    result["retained"]["scope"].append("not-an-authorized-grant")
    assert obs["scope"] == ["synthetic-target-read"]


def test_identical_replay_precedes_stale_revision_checks():
    cmd, obs = command(), observation()
    receipt = {"command_id": "steer-fixture", "accepted_revision": 3}
    obs.update(
        objective_revision=4,
        pending_steer=pending(),
        existing_command={
            "command_id": obs["command_id"],
            "command": deepcopy(cmd),
            "receipt": receipt,
        },
    )
    assert invoke(owner.admit_steer, cmd, obs) == {"decision": "replay", "receipt": receipt}


@pytest.mark.parametrize("authorized", [False, None, 1, "true"])
def test_replay_never_bypasses_current_authorization(authorized):
    cmd, obs = command(), observation()
    obs.update(
        authorized=authorized,
        existing_command={
            "command_id": obs["command_id"],
            "command": deepcopy(cmd),
            "receipt": {"accepted": True},
        },
    )
    with pytest.raises(ValueError):
        invoke(owner.admit_steer, cmd, obs)


@pytest.mark.parametrize(
    "field,value",
    [("objective", "Changed body"), ("generation", 1), ("expected_objective_revision", 2)],
)
def test_command_identity_is_full_body_not_only_objective(field, value):
    cmd, obs = command(), observation()
    obs["existing_command"] = {
        "command_id": obs["command_id"],
        "command": deepcopy(cmd),
        "receipt": {"accepted": True},
    }
    cmd[field] = value
    with pytest.raises(ValueError):
        invoke(owner.admit_steer, cmd, obs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("objective_revision", 4),
        ("generation", 3),
        ("generation_open", False),
        ("cancel_requested", True),
        ("pending_steer", pending()),
        ("authorized", False),
        ("authorized", 1),
        ("generation_open", 1),
        ("cancel_requested", 0),
        ("objective_revision", True),
        ("generation", True),
    ],
)
def test_new_steer_denies_stale_fenced_or_unauthorized_context(field, value):
    obs = observation()
    obs[field] = value
    with pytest.raises(ValueError):
        invoke(owner.admit_steer, command(), obs)


@pytest.mark.parametrize("field", list(observation()))
def test_missing_admission_observation_denies(field):
    obs = observation()
    del obs[field]
    with pytest.raises(ValueError):
        invoke(owner.admit_steer, command(), obs)


@pytest.mark.parametrize(
    "field,value",
    [
        ("objective", ""),
        ("objective", "x" * 16001),
        ("objective", None),
        ("generation", True),
        ("generation", 2.0),
        ("generation", 0),
        ("expected_objective_revision", True),
        ("expected_objective_revision", 3.0),
        ("expected_objective_revision", -1),
        ("ordinary_message", "please steer"),
    ],
)
def test_strict_case_steer_shape(field, value):
    cmd = command()
    cmd[field] = value
    with pytest.raises(ValueError):
        invoke(owner.admit_steer, cmd, observation())


def advance_observation():
    obs = observation()
    obs.update(old_work_controlled=True, unknown_effects=[])
    return obs


def test_advance_once_after_old_work_controlled():
    obs = advance_observation()
    result = invoke(owner.advance_steer, pending(), obs)
    expected = {**pending(), "state": "applied", "applied_objective_revision": 4}
    assert result == expected
    obs["objective_revision"] = 4
    assert invoke(owner.advance_steer, result, obs) == expected


@pytest.mark.parametrize(
    "field,value",
    [
        ("old_work_controlled", False),
        ("old_work_controlled", 1),
        ("unknown_effects", ["effect-fixture"]),
        ("cancel_requested", True),
        ("authorized", False),
        ("objective_revision", 5),
        ("generation_open", False),
    ],
)
def test_advance_requires_control_and_retains_cancellation_dominance(field, value):
    obs = advance_observation()
    obs[field] = value
    with pytest.raises(ValueError):
        invoke(owner.advance_steer, pending(), obs)


@pytest.mark.parametrize("state", ["blocked", "canceled"])
def test_failed_or_canceled_steer_cannot_silently_advance(state):
    item = {**pending(), "state": state}
    with pytest.raises(ValueError):
        invoke(owner.advance_steer, item, advance_observation())


KINDS = ["model", "tool", "task", "effect", "result", "approval"]


def work_observation():
    return {
        "authorized": True,
        "objective_revision": 3,
        "current_objective_revision": 3,
        "generation": 2,
        "current_generation": 2,
        "generation_open": True,
        "cancel_requested": False,
        "steering": None,
    }


@pytest.mark.parametrize("kind", KINDS)
def test_pending_fences_every_old_revision_consumer_without_workflow(kind):
    obs = work_observation()
    assert invoke(owner.allows_work, kind, obs) is True
    for state in ("pending", "blocked", "canceled"):
        obs["steering"] = {**pending(), "state": state}
        assert invoke(owner.allows_work, kind, obs) is False


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    "field,value",
    [
        ("authorized", False),
        ("cancel_requested", True),
        ("generation_open", False),
        ("objective_revision", 2),
        ("generation", 1),
    ],
)
def test_work_denies_current_fences_and_stale_lineage(kind, field, value):
    obs = work_observation()
    obs[field] = value
    assert invoke(owner.allows_work, kind, obs) is False


def test_applied_steer_accepts_only_new_revision():
    obs = work_observation()
    obs.update(
        current_objective_revision=4,
        steering={**pending(), "state": "applied", "applied_objective_revision": 4},
    )
    assert invoke(owner.allows_work, "task", obs) is False
    obs["objective_revision"] = 4
    assert invoke(owner.allows_work, "task", obs) is True
    obs["cancel_requested"] = True
    assert invoke(owner.allows_work, "task", obs) is False


@pytest.mark.parametrize("kind", ["message", "unknown", "", None])
def test_unknown_work_kind_grants_no_authority(kind):
    with pytest.raises(ValueError):
        invoke(owner.allows_work, kind, work_observation())


@pytest.mark.parametrize("field", list(work_observation()))
def test_missing_work_observation_cannot_authorize(field):
    obs = work_observation()
    del obs[field]
    with pytest.raises(ValueError):
        invoke(owner.allows_work, "task", obs)


@pytest.mark.parametrize(
    "field", ["old_work_controlled", "unknown_effects", "authorized", "cancel_requested"]
)
def test_advance_missing_control_evidence_denies(field):
    obs = advance_observation()
    del obs[field]
    with pytest.raises(ValueError):
        invoke(owner.advance_steer, pending(), obs)
