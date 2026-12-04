"""Provider-default caching belongs only to the Responses protocol."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from ai_support.prompt_cache_contracts import validate_cache_profile_option

PROJECT = Path(__file__).resolve().parents[3]


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


@pytest.mark.parametrize("protocol", ["messages", "responses"])
def test_provider_default_is_responses_only_with_coherent_observations(protocol):
    corpus = json.loads((PROJECT / "tests/fixtures/prompt_cache_contracts.json").read_text())
    case = next(
        case for case in corpus["profile_cases"] if case["id"] == "profile.valid.provider_default"
    )
    state = deepcopy(case["input"])
    for key in ("profile", "wire", "observation"):
        state[key]["protocol"] = protocol
    observed = state["observation"]
    observed["profile_digest"] = _digest(state["profile"])
    observed["wire_contract_digest"] = _digest(state["wire"])
    assert observed["native_fields"] == {}

    schema = json.loads((PROJECT / "src/ai_support/data/schemas/domain.schema.json").read_text())
    for name, value in (("ModelProfile", state["profile"]), ("ModelWireContract", state["wire"])):
        Draft202012Validator(
            {**schema, "$ref": "#/$defs/" + name}, format_checker=FormatChecker()
        ).validate(value)

    before = deepcopy(state)
    if protocol == "messages":
        with pytest.raises(ValueError, match="Unsupported cache mode, protocol or lifetime"):
            validate_cache_profile_option(
                state["profile"], state["wire"], state["option_id"], observed
            )
    else:
        result = validate_cache_profile_option(
            state["profile"], state["wire"], state["option_id"], observed
        )
        assert result == case["expected_option"]
        assert result is not state["profile"]["cache_capabilities"]["options"][0]
        assert result is not observed["option"]
    assert state == before
