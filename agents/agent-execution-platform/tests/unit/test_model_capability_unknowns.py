"""Unknown capability values stay unavailable; qualification is never inferred."""

from copy import deepcopy
from typing import get_type_hints

import pytest

from ai_support.contracts import ContractRegistry
from ai_support.prompt_cache_contracts import validate_cache_contract
from ai_support.prompt_cache_types import PromptCacheOptionsView

SUPPORTED = {
    "state": "unavailable",
    "qualification_record_id": None,
    "reasoning_effort_values": [],
    "recommended_reasoning_effort": None,
    "temperature_range": None,
    "max_output_tokens": None,
    "settings_digest": None,
}
CACHE = {
    "state": "unavailable",
    "capability_digest": None,
    "policy_digest": None,
    "default_option_id": None,
    "options": [],
    "blocking_code": "cache_qualification_required",
}
QUALIFIED = {
    **SUPPORTED,
    "state": "qualified",
    "qualification_record_id": "synthetic-qualification",
    "max_output_tokens": 1000,
    "settings_digest": "a" * 64,
}


@pytest.mark.parametrize(
    "value,accepted",
    [
        (SUPPORTED, True),
        (QUALIFIED, True),
        ({**QUALIFIED, "max_output_tokens": None}, False),
        ({**QUALIFIED, "settings_digest": None}, False),
        ({**QUALIFIED, "qualification_record_id": None}, False),
        ({**SUPPORTED, "max_output_tokens": 0}, False),
        ({**SUPPORTED, "settings_digest": "unknown"}, False),
        ({**SUPPORTED, "qualification_record_id": "invented"}, False),
        ({key: value for key, value in SUPPORTED.items() if key != "max_output_tokens"}, False),
        ({key: value for key, value in SUPPORTED.items() if key != "settings_digest"}, False),
    ],
    ids=[
        "unavailable-unknowns",
        "qualified-known",
        "qualified-null-maximum",
        "qualified-null-digest",
        "qualified-null-record",
        "unavailable-zero-maximum",
        "unavailable-invalid-digest",
        "unavailable-claimed-record",
        "missing-maximum",
        "missing-digest",
    ],
)
def test_supported_settings_unknowns_preserve_strict_qualification(value, accepted):
    before = deepcopy(value)
    registry = ContractRegistry()
    if accepted:
        assert registry.validate("SupportedModelSettings", value) == before
    else:
        with pytest.raises(ValueError):
            registry.validate("SupportedModelSettings", value)
    assert value == before


@pytest.mark.parametrize(
    "value,accepted",
    [
        (CACHE, True),
        (
            {
                **CACHE,
                "state": "not_applicable",
                "capability_digest": "a" * 64,
                "blocking_code": None,
            },
            True,
        ),
        ({**CACHE, "state": "not_applicable", "blocking_code": None}, False),
        (
            {
                **CACHE,
                "state": "ready",
                "policy_digest": "b" * 64,
                "default_option_id": "automatic",
                "options": [
                    {
                        "option_id": "automatic",
                        "label": "Automatic",
                        "mode": "automatic",
                        "wire_mode": "openai_implicit",
                        "ttl": "30m",
                        "billing_basis": "token",
                    }
                ],
                "blocking_code": None,
            },
            False,
        ),
        ({key: value for key, value in CACHE.items() if key != "capability_digest"}, False),
        ({**CACHE, "default_option_id": "invented"}, False),
        ({**CACHE, "blocking_code": None}, False),
    ],
    ids=[
        "unavailable-unknown",
        "not-applicable-known",
        "not-applicable-null",
        "ready-null",
        "missing-digest",
        "unavailable-default",
        "unavailable-no-blocker",
    ],
)
def test_cache_unknowns_preserve_ready_and_not_applicable_contracts(value, accepted):
    before = deepcopy(value)
    if accepted:
        result = validate_cache_contract("PromptCacheOptionsView", value)
        assert result == before and result is not value
    else:
        with pytest.raises(ValueError):
            validate_cache_contract("PromptCacheOptionsView", value)
    assert value == before


def test_generated_cache_unknown_digest_is_required_and_nullable():
    assert "capability_digest" in PromptCacheOptionsView.__required_keys__
    assert get_type_hints(PromptCacheOptionsView)["capability_digest"] == str | None
