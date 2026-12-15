"""Pure shape refusals confer no current invocation or model authority."""

import pytest
from fastapi import HTTPException
from tests.unit.test_model_defaults import selection

from ai_support.agents.activation_defaults_reader import _selection
from ai_support.agents.activation_model_preparation import (
    CurrentActivationModelPreparation,
    prepare_activation_model_choices,
)
from ai_support.contracts import ContractRegistry, canonical_json


@pytest.mark.parametrize("value", [None, {}, {"authorized": True}, object()])
def test_projection_cannot_prepare_current_choices(value):
    with pytest.raises(ValueError):
        prepare_activation_model_choices(value, "invocation")


def test_no_public_preparation_constructor():
    with pytest.raises((TypeError, ValueError)):
        CurrentActivationModelPreparation()


@pytest.mark.parametrize(
    "change", ["missing", "extra", "partial", "float", "bool", "empty", "nul", "cache", "digest"]
)
def test_invalid_present_intent_is_rejected_without_fallback(change):
    value = selection()
    if change == "missing":
        value.pop("settings")
    elif change == "extra":
        value["eligible"] = True
    elif change == "partial":
        value["settings"].pop("temperature")
    elif change in ("float", "bool"):
        value["settings"]["max_output_tokens"] = 1.0 if change == "float" else True
    elif change in ("empty", "nul"):
        value["configuration_id"] = "" if change == "empty" else "bad\0identity"
    elif change == "cache":
        value["caching"] = {"option_id": "incomplete"}
    else:
        value["settings_capability_digest"] = "invalid"
    with pytest.raises((ValueError, HTTPException)):
        _selection(ContractRegistry(), value)


def test_complete_intent_is_only_a_pure_byte_snapshot():
    value = selection()
    raw = _selection(ContractRegistry(), value)
    assert raw == canonical_json(value)
    value["settings"]["temperature"] = 1
    assert raw != canonical_json(value)
