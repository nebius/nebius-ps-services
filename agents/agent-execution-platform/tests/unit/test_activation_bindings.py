"""Non-authorizing refusal checks; positive custody is exercised over native SQL."""

import pytest
from fastapi import HTTPException
from tests.integration.backend.test_agent_drafts import settings

from ai_support.agents import activation_bindings as bindings
from ai_support.agents.activation_bindings import (
    CurrentActivationBindingContext,
    read_activation_binding_context,
)
from ai_support.agents.invocation_records import sha
from ai_support.agents.specialist_contracts import SpecialistContracts
from ai_support.contracts import ContractRegistry, canonical_json


@pytest.mark.parametrize("value", [None, {}, {"authorized": True}, object()])
def test_supplied_projection_cannot_mint_current_candidate_context(value):
    with pytest.raises(ValueError):
        read_activation_binding_context(value, "invocation")


def test_context_has_no_public_constructor():
    with pytest.raises((TypeError, ValueError)):
        CurrentActivationBindingContext()


@pytest.mark.parametrize(
    "change", ["schema", "output", "profile", "digest", "helpers", "scorer", "blank"]
)
def test_pure_settings_rejections_do_not_create_authority(change):
    value = settings()
    if change == "schema":
        value["unexpected"] = "rejected"
    elif change == "output":
        value["output_contract_id"] = "task-result"
    elif change == "profile":
        value["profile"] = {"profile_id": "missing", "revision": 1, "digest": "0" * 64}
    elif change == "helpers":
        value["helpers"] = [{}]
    elif change == "scorer":
        value["scorer_selection"] = {}
    elif change == "blank":
        value["name"] = " "
    reference = {"candidate_digest": "0" * 64 if change == "digest" else sha(canonical_json(value))}
    with pytest.raises((ValueError, HTTPException)):
        bindings._settings_slot(
            "root", None, reference, value, ContractRegistry(), SpecialistContracts(), {}
        )


@pytest.mark.parametrize("error", [RuntimeError("verification_cancelled"), OSError("unavailable")])
def test_unrelated_errors_are_not_reclassified(monkeypatch, error):
    registry = ContractRegistry()

    def fail(*args):
        raise error

    monkeypatch.setattr(registry, "validate", fail)
    with pytest.raises(type(error)) as caught:
        bindings._settings_slot("root", None, {}, settings(), registry, SpecialistContracts(), {})
    assert caught.value is error
