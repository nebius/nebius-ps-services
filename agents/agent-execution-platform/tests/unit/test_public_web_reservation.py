"""Offline cost projections. These calls acquire no grant, lease or budget hold."""

from copy import deepcopy

import pytest
from tests.unit.test_domain_budgets import request
from tests.unit.test_public_web_admission_oracle import bind_policy, inputs

from ai_support.domain_budgets.inputs import MAXIMUM, validated
from ai_support.public_web_admission import prepare_passive_read


def trial(tool="search"):
    admission = inputs()
    reservation = request()
    del reservation["amounts"]
    reservation["deadline"] = "2026-10-22T12:01:00Z"
    return {
        "admission": admission,
        "tool": tool,
        "tool_id": f"tavily#{tool}",
        "policy_sha256": admission["current"]["policy_sha256"],
        "reservation": reservation,
        "task_calls": 7,
        "tenant_in_flight": 1,
        "provider_in_flight": 1,
    }


def rebind(args):
    bind_policy(args["admission"])
    args["policy_sha256"] = args["admission"]["current"]["policy_sha256"]


def project(args):
    before = deepcopy(args)
    try:
        return prepare_passive_read(**args)
    finally:
        assert args == before


@pytest.mark.parametrize(
    ("tool", "credits"), [("search", 2), ("extract", 8), ("map", 4), ("crawl", 12)]
)
def test_each_attempt_uses_qualified_maximum_and_existing_budget_owner(tool, credits):
    args = trial(tool)
    planned = project(args)
    assert planned == {
        **args["reservation"],
        "amounts": {
            "tokens": 0,
            "model_calls": 0,
            "tool_calls": 1,
            "cost_microunits": credits * 8000,
        },
    }
    assert validated(planned) == planned
    planned["amounts"]["cost_microunits"] = 0
    assert project(args)["amounts"]["cost_microunits"] == credits * 8000
    args["reservation"]["request_id"] = "next-attempt"
    args["task_calls"] += 1
    with pytest.raises(ValueError):
        project(args)


def test_conservative_policy_wins_over_lower_quote_and_detects_product_overflow():
    args = trial()
    price = args["admission"]["integration"]["public_web_policy"]["pricing"]
    price["max_credit_price_microunits"] = MAXIMUM // 3
    price["direct_credit_ceilings"]["search"] = 3
    rebind(args)
    assert project(args)["amounts"]["cost_microunits"] == 3 * (MAXIMUM // 3)
    price["max_credit_price_microunits"] += 1
    rebind(args)
    with pytest.raises(ValueError):
        project(args)


@pytest.mark.parametrize("name", ["task_calls", "tenant_in_flight", "provider_in_flight"])
@pytest.mark.parametrize("invalid", [None, False, -1, 1.0, "1", 10**100])
def test_exact_finite_counts(name, invalid):
    args = trial()
    args[name] = invalid
    with pytest.raises(ValueError):
        project(args)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("tenant_in_flight", 2),
        ("provider_in_flight", 2),
        ("task_calls", 8),
        ("tool_id", "tavily#map"),
        ("policy_sha256", "0" * 64),
        ("admission", None),
        ("reservation", []),
    ],
)
def test_no_override_or_saturated_concurrency(name, value):
    args = trial()
    args[name] = value
    with pytest.raises(ValueError):
        project(args)


@pytest.mark.parametrize("tool", ["research", "other", None, []])
def test_only_passive_reads(tool):
    with pytest.raises(ValueError):
        project(trial(tool))


@pytest.mark.parametrize(
    "change",
    [
        {"deadline": "2026-10-22T12:00:00Z"},
        {"deadline": "2026-10-22T12:10:00.000001Z"},
        {"deadline": "invalid"},
        {"expected_fence": 0},
        {"expected_envelope_revision": True},
        {"request_digest": "invalid"},
        {"amounts": {}},
        {"instructions": "unqualified"},
    ],
)
def test_rejects_late_or_overridden_requests_before_budget_participation(change):
    args = trial()
    args["reservation"].update(change)
    with pytest.raises(ValueError):
        project(args)


def test_expiring_quote_caps_the_attempt_even_with_time_left_under_policy():
    args = trial()
    price = args["admission"]["integration"]["public_web_policy"]["pricing"]
    price["valid_until"] = "2026-10-22T12:01:00Z"
    rebind(args)
    project(args)
    args["reservation"]["deadline"] = "2026-10-22T12:01:00.000001Z"
    with pytest.raises(ValueError):
        project(args)


@pytest.mark.parametrize("loss", ["stale", "underpriced", "revoked", "denied"])
def test_current_authority_and_exact_qualification_are_required(loss):
    args = trial()
    admission = args["admission"]
    if loss == "stale":
        admission["now"] = "2026-11-01T00:00:00Z"
    elif loss == "underpriced":
        admission["qualification"]["pricing"]["direct_credit_ceilings"]["search"] += 1
    elif loss == "revoked":
        admission["current"]["revoked_tool_ids"] = [args["tool_id"]]
    else:
        admission["current"]["authorized"] = False
    with pytest.raises(ValueError):
        project(args)


@pytest.mark.parametrize(
    "fault",
    [
        "absent",
        "unqualified",
        "tool_catalog",
        "unknown_binding",
        "wrong_effect",
        "profile_removed",
        "non_string_key",
        "deep",
        "underestimated_call",
    ],
)
def test_preparation_stops_on_invalid_metadata_even_with_available_budget(fault):
    args = trial()
    admission = args["admission"]
    if fault == "absent":
        admission["integration"] = None
    elif fault == "unqualified":
        admission["qualification"] = None
    elif fault == "tool_catalog":
        admission["tools"] = {}
    elif fault == "unknown_binding":
        admission["qualification"]["tool_bindings"]["unknown"] = "other"
    elif fault == "wrong_effect":
        admission["tools"][0]["effect_class"] = "active_read"
    elif fault == "profile_removed":
        admission["tool_profiles"] = []
    elif fault == "non_string_key":
        admission["task"][1] = False
    elif fault == "deep":
        nested = admission["task"]
        for _ in range(34):
            nested = nested.setdefault("unknown", {})
    else:
        admission["integration"]["public_web_policy"]["pricing"]["max_credit_price_microunits"] -= 1
        rebind(args)
    with pytest.raises(ValueError, match="^Invalid passive read reservation$"):
        project(args)


def test_first_call_can_use_the_exact_deadline_with_an_equivalent_local_offset():
    args = trial("map")
    args.update(task_calls=0, tenant_in_flight=0, provider_in_flight=0)
    args["admission"]["now"] = "2026-10-22T05:00:00-07:00"
    args["reservation"]["deadline"] = "2026-10-22T12:10:00Z"
    assert project(args)["amounts"]["cost_microunits"] == 32000


def test_policy_price_cannot_outlast_the_quote_within_the_same_microsecond():
    args = trial()
    admission = args["admission"]
    admission["qualification"]["pricing"]["valid_until"] = "2026-11-01T01:00:00.0000001+01:00"
    price = admission["integration"]["public_web_policy"]["pricing"]
    price["valid_until"] = "2026-11-01T00:00:00.000000100Z"
    rebind(args)
    assert project(args)["amounts"]["cost_microunits"] == 16000
    price["valid_until"] = "2026-11-01T00:00:00.000000101Z"
    rebind(args)
    with pytest.raises(ValueError, match="Invalid passive read reservation"):
        project(args)


def test_deadline_and_pricing_distinguish_adjacent_fractional_instants():
    args = trial()
    args["admission"]["now"] = "2026-10-22T12:00:00.000000001Z"
    args["reservation"]["deadline"] = "2026-10-22T12:10:00Z"
    assert project(args)["amounts"]["cost_microunits"] == 16000
    args["reservation"]["deadline"] = "2026-10-22T12:10:00.000001Z"
    with pytest.raises(ValueError):
        project(args)
