"""Pure objective predicates over trusted, atomically obtained observations.

These decisions neither authenticate a caller nor execute a transition. The
integrating owner must bind the command and observations to the same authority,
persist admission/fences atomically, and control old work before advancing.
The contract registry is loaded at import; predicates perform no external I/O.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from ai_support.contracts import ContractRegistry, canonical_json

_CONTRACTS = ContractRegistry()
_RETAINED = {"budget", "deadline", "scope", "unknown_effects"}
_ADMISSION_FIELDS = _RETAINED | {
    "command_id",
    "authorized",
    "objective_revision",
    "generation",
    "generation_open",
    "cancel_requested",
    "pending_steer",
    "existing_command",
}
_WORK_FIELDS = {
    "authorized",
    "objective_revision",
    "current_objective_revision",
    "generation",
    "current_generation",
    "generation_open",
    "cancel_requested",
    "steering",
}
_WORK_KINDS = {"model", "tool", "task", "effect", "result", "approval"}


def _object(value: Any, fields: set[str] | None = None) -> None:
    if type(value) is not dict or (fields is not None and set(value) != fields):
        raise ValueError("Invalid observation shape")
    canonical_json(value)


def _positive_integer(value: Any) -> None:
    if type(value) is not int or value < 1:
        raise ValueError("Expected a positive integer")


def _identity(value: Any) -> None:
    if type(value) is not str or not 1 <= len(value) <= 512:
        raise ValueError("Invalid command identity")


def _booleans(observation: dict[str, Any]) -> None:
    for field in ("authorized", "generation_open", "cancel_requested"):
        if type(observation[field]) is not bool:
            raise ValueError("Expected an explicit boolean observation")


def _command(command: Any) -> None:
    _object(command, {"objective", "expected_objective_revision", "generation"})
    _positive_integer(command["expected_objective_revision"])
    _positive_integer(command["generation"])
    _CONTRACTS.validate("CaseSteer", command)


def _steering(steering: Any) -> None:
    _object(
        steering,
        {
            "command_id",
            "state",
            "from_objective_revision",
            "applied_objective_revision",
            "old_revision_fenced",
        },
    )
    _CONTRACTS.validate("WorkSteeringState", steering)
    _positive_integer(steering["from_objective_revision"])
    if steering["old_revision_fenced"] is not True:
        raise ValueError("Old objective must remain fenced")
    if steering["state"] == "applied":
        _positive_integer(steering["applied_objective_revision"])
        if steering["applied_objective_revision"] != steering["from_objective_revision"] + 1:
            raise ValueError("Steering must advance exactly one revision")


def _admission_observation(observation: Any, *, advancing: bool = False) -> None:
    fields = _ADMISSION_FIELDS | {"old_work_controlled"} if advancing else _ADMISSION_FIELDS
    _object(observation, fields)
    _identity(observation["command_id"])
    _booleans(observation)
    _positive_integer(observation["objective_revision"])
    _positive_integer(observation["generation"])
    _object(observation["budget"])
    if type(observation["deadline"]) is not str or not observation["deadline"]:
        raise ValueError("Missing retained deadline")
    for field in ("scope", "unknown_effects"):
        value = observation[field]
        if type(value) is not list or any(type(item) is not str or not item for item in value):
            raise ValueError("Invalid retained observation")
    if observation["pending_steer"] is not None:
        _steering(observation["pending_steer"])
    existing = observation["existing_command"]
    if existing is not None:
        _object(existing, {"command_id", "command", "receipt"})
        _identity(existing["command_id"])
        _command(existing["command"])
        _object(existing["receipt"])
    if advancing and type(observation["old_work_controlled"]) is not bool:
        raise ValueError("Expected explicit old-work control evidence")


def admit_steer(command: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    """Propose a pending fence, or replay an exact currently authorized command.

    A replay is only a copy of the original receipt, even if current lineage is
    now stale, closed or canceled. It never grants execution authority. Budget,
    deadline, scope and unresolved effects are retained without interpretation.
    Invalid input, unauthorized callers and admission conflicts raise ValueError.
    """
    _command(command)
    _admission_observation(observation)
    if not observation["authorized"]:
        raise ValueError("Current authorization required")
    existing = observation["existing_command"]
    if existing is not None:
        if existing["command_id"] != observation["command_id"] or existing["command"] != command:
            raise ValueError("Command identity conflicts with the recorded request")
        return {"decision": "replay", "receipt": deepcopy(existing["receipt"])}
    if (
        observation["cancel_requested"]
        or not observation["generation_open"]
        or observation["pending_steer"] is not None
        or command["expected_objective_revision"] != observation["objective_revision"]
        or command["generation"] != observation["generation"]
    ):
        raise ValueError("Objective admission is fenced or stale")
    return {
        "decision": "admit",
        "objective": command["objective"],
        "steering": {
            "command_id": observation["command_id"],
            "state": "pending",
            "from_objective_revision": observation["objective_revision"],
            "applied_objective_revision": None,
            "old_revision_fenced": True,
        },
        "retained": deepcopy({field: observation[field] for field in _RETAINED}),
    }


def advance_steer(steering: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    """Propose one revision advance after controlled cleanup, or return it again.

    Cancellation, closed generations, revoked authority and unresolved effects
    deny advancement, including replay of an applied steering state. The caller
    owns generation binding and atomic persistence of the returned state.
    """
    _steering(steering)
    _admission_observation(observation, advancing=True)
    if (
        not observation["authorized"]
        or observation["cancel_requested"]
        or not observation["generation_open"]
        or not observation["old_work_controlled"]
        or observation["unknown_effects"]
        or steering["command_id"] != observation["command_id"]
        or steering["state"] not in {"pending", "applied"}
    ):
        raise ValueError("Steering cannot advance under current control observations")
    observed_steering = observation["pending_steer"]
    if observed_steering is not None and observed_steering != steering:
        raise ValueError("A different steering transition is observed")
    revision = (
        steering["applied_objective_revision"]
        if steering["state"] == "applied"
        else steering["from_objective_revision"]
    )
    if observation["objective_revision"] != revision:
        raise ValueError("Steering revision is stale")
    result = {
        **deepcopy(steering),
        "state": "applied",
        "applied_objective_revision": steering["from_objective_revision"] + 1,
    }
    _steering(result)
    return result


def allows_work(kind: str, observation: dict[str, Any]) -> bool:
    """Check current work lineage and fences; malformed observations raise ValueError.

    This predicate does not attest to budget, deadline, grant or effect checks.
    Every integrating consumer must independently perform those checks too.
    """
    if type(kind) is not str or kind not in _WORK_KINDS:
        raise ValueError("Unknown work kind")
    _object(observation, _WORK_FIELDS)
    _booleans(observation)
    for field in (
        "objective_revision",
        "current_objective_revision",
        "generation",
        "current_generation",
    ):
        _positive_integer(observation[field])
    steering = observation["steering"]
    if steering is not None:
        _steering(steering)
    if (
        not observation["authorized"]
        or not observation["generation_open"]
        or observation["cancel_requested"]
        or observation["objective_revision"] != observation["current_objective_revision"]
        or observation["generation"] != observation["current_generation"]
    ):
        return False
    return steering is None or (
        steering["state"] == "applied"
        and steering["applied_objective_revision"] == observation["current_objective_revision"]
    )
