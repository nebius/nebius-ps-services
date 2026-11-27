"""Supplemental pure admission cases; synthetic data confers no authority."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.public_web_admission import admit


@pytest.fixture
def value():
    root = Path(__file__).resolve().parents[3]
    base = json.loads((root / "docs/contracts/fixtures/public-web.json").read_text())["base"]
    result = {
        "role_id": "knowledge-researcher",
        "role_profiles": base["role"]["tool_profiles"],
        "task": base["task"],
        "integration": base["integration"],
        "tools": base["registry"]["tools"],
        "tool_profiles": base["registry"]["tool_profiles"],
        "qualification": {
            "tool_bindings": base["qualified_tool_bindings"],
            "pricing": base["qualified_pricing"],
            "traversal_evidence_ids": base["qualified_traversal_ids"],
            "action_template": base["action_template"],
            "admitted_verification_tools": base["admitted_verification_tools"],
        },
        "current": {
            "authorized": True,
            "integration_available": True,
            "allowed_tools": base["task"]["selected_tools"].copy(),
            "available_tool_ids": [tool["tool_id"] for tool in base["registry"]["tools"]],
            "revoked_tool_ids": [],
            "revoked_profile_ids": [],
            "policy_sha256": None,
        },
        "now": base["now"],
    }
    bind(result)
    return result


def bind(value):
    value["current"]["policy_sha256"] = hashlib.sha256(
        canonical_json(value["integration"]["public_web_policy"])
    ).hexdigest()


def test_reviewed_ids_and_upstream_names_are_not_invented(value):
    remap = {tool["tool_id"]: "reviewed:" + str(i) for i, tool in enumerate(value["tools"])}
    for i, tool in enumerate(value["tools"]):
        tool["tool_id"] = remap[tool["tool_id"]]
        tool["name"] = f"reviewed_tool_{i}"
    for profile in value["tool_profiles"]:
        profile["tool_ids"] = [remap[tool_id] for tool_id in profile["tool_ids"]]
    integration = value["integration"]
    integration["tool_definition_ids"] = list(remap.values())
    integration["allowed_read_tools"] = [tool["name"] for tool in value["tools"][:-1]]
    bindings = {
        name: remap[tool_id] for name, tool_id in value["qualification"]["tool_bindings"].items()
    }
    value["qualification"]["tool_bindings"] = bindings.copy()
    integration["public_web_policy"]["tool_bindings"] = bindings.copy()
    value["current"]["available_tool_ids"] = list(remap.values())
    bind(value)
    before = deepcopy(value)
    result = admit(**value)
    assert result["tool_bindings"] == bindings
    assert result["active_tool_ids"] == [bindings["research"]]
    assert result["passive_tool_ids"] == sorted(remap.values())[:-1]
    assert value == before


def test_research_ceiling_comes_from_the_supplied_quote(value):
    policy = value["integration"]["public_web_policy"]
    quote = value["qualification"]["pricing"]
    for price in (policy["pricing"], quote):
        price["research_credit_ceilings"] = {"mini": 17, "pro": 31}
        price["max_credit_price_microunits"] = 23
    bind(value)
    assert "research" in admit(**value)["admitted_tools"]


def test_external_verifier_survives_direct_profile_revocation(value):
    value["task"]["verification_tools"] = ["documentation-read"]
    value["current"]["revoked_profile_ids"] = ["public-web"]
    result = admit(**value)
    assert result["admitted_tools"] == ["research"]
    assert result["missing_coverage"] == ["crawl", "extract", "map", "search"]
    assert result["passive_tool_ids"] == []


def test_equivalent_offset_is_a_valid_current_time(value):
    value["now"] = "2026-10-22T05:00:00-07:00"
    assert admit(**value)["missing_coverage"] == []


@pytest.mark.parametrize("replacement", [1.0, True, "1"])
def test_policy_version_requires_an_exact_integer(value, replacement):
    value["integration"]["public_web_policy"]["version"] = replacement
    bind(value)
    before = deepcopy(value)
    with pytest.raises(ValueError):
        admit(**value)
    assert value == before


@pytest.mark.parametrize("replacement", [1.0, True, "1", 0])
def test_tool_limits_do_not_coerce_types(value, replacement):
    value["tools"][0]["limits"]["max_concurrency"] = replacement
    with pytest.raises(ValueError):
        admit(**value)


@pytest.mark.parametrize(
    "field",
    [
        "tool_bindings",
        "pricing",
        "traversal_evidence_ids",
        "action_template",
        "admitted_verification_tools",
    ],
)
def test_incomplete_qualification_is_not_optional_unavailability(value, field):
    del value["qualification"][field]
    value["current"]["integration_available"] = False
    with pytest.raises(ValueError):
        admit(**value)


def test_malformed_policy_still_denies_when_currently_unavailable(value):
    value["current"]["integration_available"] = False
    value["integration"]["public_web_policy"]["search"]["unexpected"] = True
    bind(value)
    with pytest.raises(ValueError):
        admit(**value)


def test_duplicate_upstream_name_is_ambiguous(value):
    value["tools"][0]["name"] = value["tools"][1]["name"]
    with pytest.raises(ValueError):
        admit(**value)


def test_selected_research_cannot_exceed_policy_even_when_optional(value):
    policy = value["integration"]["public_web_policy"]
    policy["allowed_tools"].remove("research")
    del policy["tool_bindings"]["research"]
    policy["research"] = None
    value["integration"]["tool_definition_ids"].remove("tavily#research")
    value["qualification"]["action_template"] = None
    bind(value)
    with pytest.raises(ValueError):
        admit(**value)
