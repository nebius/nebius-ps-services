"""Closed seal boundaries; SQL and original-producer proof live in integration."""

import asyncio
import copy

import pytest
from tests.unit.test_installation_database_io import payload as payload

from ai_support.deployment_control.migration_journal import _MigrationJournalOwner
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.migration_journal_transactions import (
    validate_action,
    validate_result,
)
from ai_support.local_operators.mutation_seal import record, validate_observation


@pytest.fixture
def observation(payload):
    anchor = {
        "original_installation": payload["origin"],
        "completed_enrollment": False,
        "epoch": 0,
        "sequence": 0,
        "head_sha256": "0" * 64,
    }
    return {"state": "sealed", "seal": record(anchor)}


@pytest.mark.parametrize("action", ["seal", "seal-observe"])
@pytest.mark.parametrize(
    "data", [{"seal": {}}, {"expected_head": {}}, {"operation_id": "caller"}, []]
)
def test_seal_actions_reject_caller_state(action, data):
    with pytest.raises((LocalOperatorError, TypeError)):
        validate_action(action, data)


@pytest.mark.parametrize(
    "fault",
    [
        "origin",
        "format",
        "field",
        "epoch-bool",
        "sequence-negative",
        "sequence-huge",
        "head",
        "enrollment",
    ],
)
def test_seal_readback_rejects_unbound_or_malformed_projection(payload, observation, fault):
    value = copy.deepcopy(observation)
    seal = value["seal"]
    if fault == "origin":
        seal["original_installation"]["operation_id"] = "foreign"
    elif fault == "format":
        seal["format"] = "other"
    elif fault == "field":
        seal["caller"] = True
    elif fault == "epoch-bool":
        seal["epoch"] = True
    elif fault == "sequence-negative":
        seal["sequence"] = -1
    elif fault == "sequence-huge":
        seal["sequence"] = 2**53
    elif fault == "head":
        seal["head_sha256"] = "g" * 64
    else:
        seal["completed_enrollment"] = 1
    with pytest.raises(LocalOperatorError):
        validate_observation(payload, value)


def test_seal_success_cannot_report_open(payload, observation):
    assert validate_result(payload, "seal", {}, observation) == observation
    assert validate_result(payload, "seal-observe", {}, {"state": "open", "seal": None}) == {
        "state": "open",
        "seal": None,
    }
    with pytest.raises(LocalOperatorError):
        validate_result(payload, "seal", {}, {"state": "open", "seal": None})


def test_open_observation_cannot_carry_seal(payload, observation):
    observation["state"] = "open"
    with pytest.raises(LocalOperatorError):
        validate_observation(payload, observation)


@pytest.mark.parametrize("purpose", ["seal", "seal-observation"])
@pytest.mark.parametrize("action", ["attach", "pin", "reserve", "settle", "freeze-head"])
def test_live_seal_purpose_refuses_other_capabilities_before_dispatch(purpose, action):
    owner = object.__new__(_MigrationJournalOwner)
    owner._purpose = purpose
    owner._action_started = True
    owner._attachment_attempted = owner._reservation_attempted = False
    owner._freeze_dispatched = action == "settle"
    owner._reserved = b'{"operation_id":"op","request":{"head":{}}}'

    async def forbidden(*args, **kwargs):
        raise AssertionError("Capability escaped the purpose boundary")

    owner._call = owner.fresh = forbidden
    with pytest.raises(LocalOperatorError):
        asyncio.run(
            owner.freeze_head()
            if action == "freeze-head"
            else owner.call(action, operation_id="op", request={"head": {}})
        )
