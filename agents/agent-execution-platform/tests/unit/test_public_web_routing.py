"""Controller routing over owner observations. No target lookup or public egress."""

import hashlib
from copy import deepcopy
from dataclasses import replace

import pytest
from tests.unit.test_public_web_admission_oracle import bind_policy, inputs

from ai_support.public_web_research import ResearchScope
from ai_support.public_web_routing import EvidenceNeed, choose_route

SCOPE = ResearchScope("tenant", "project", "lineage", "objective", "remaining-gap")
A, B, Q = [hashlib.sha256(value).hexdigest() for value in (b"page a", b"page b", b"question")]
NEED = EvidenceNeed(
    scope=SCOPE,
    local="gap",
    organization="irrelevant",
    vendor="irrelevant",
    version="not-applicable",
    query_sha256=Q,
    urls_sha256=(),
    attempted=(),
)


def route(*, admission=None, **changes):
    owner = inputs() if admission is None else admission
    need = replace(NEED, **changes)
    before = deepcopy((owner, need))
    try:
        decision = choose_route(need, admission=owner)
    finally:
        assert (owner, need) == before
    assert decision.scope_sha256 == need.scope.digest()
    assert decision.qualified_for_runtime is False
    assert decision.version == need.version
    assert "remaining-gap" not in repr(decision)
    assert Q not in repr(decision)
    return decision


@pytest.mark.parametrize(
    ("changes", "step", "reason"),
    [
        (
            {"local": "pending", "organization": "pending", "vendor": "pending"},
            "local",
            "check-local",
        ),
        ({"local": "sufficient", "vendor": "pending"}, "stop", "sufficient"),
        ({"organization": "pending", "vendor": "pending"}, "internal", "missing-context"),
        ({"organization": "sufficient"}, "stop", "sufficient"),
        ({"vendor": "pending"}, "vendor", "documentation"),
        ({"vendor": "sufficient"}, "stop", "sufficient"),
        ({"organization": "gap"}, "stop", "missing-context"),
        ({"organization": "unavailable", "vendor": "pending"}, "stop", "missing-context"),
        ({"organization": "failed"}, "stop", "missing-context"),
        ({"local": "denied"}, "stop", "denied"),
        ({"vendor": "denied", "organization": "pending"}, "stop", "denied"),
        ({"organization": "denied"}, "stop", "denied"),
    ],
)
def test_consult_only_relevant_sources_in_order_and_never_route_around_denial(
    changes, step, reason
):
    decision = route(**changes)
    assert (decision.step, decision.reason) == (step, reason)
    assert decision.tool_id is decision.policy_sha256 is None
    assert decision.targets == ()


@pytest.mark.parametrize("vendor", ["unavailable", "gap", "failed", "irrelevant"])
@pytest.mark.parametrize("version", ["unknown", "mismatch", "matched", "not-applicable"])
def test_public_fact_or_material_gap_selects_only_search(vendor, version):
    owner = inputs()
    decision = route(organization="resolved", vendor=vendor, version=version, admission=owner)
    assert decision.step == "search"
    assert decision.reason == ("public-question" if vendor == "irrelevant" else f"vendor-{vendor}")
    assert decision.tool_id == "tavily#search"
    assert decision.policy_sha256 == owner["current"]["policy_sha256"]
    assert decision.targets == (Q,)


def test_known_and_selected_urls_go_straight_to_extract_with_no_duplicates():
    selected = dict(urls_sha256=(B, A), vendor="gap")
    assert route(**selected).targets == (B, A)
    direct = route(**selected, attempted=(A, Q))
    assert direct.step == "extract" and direct.tool_id == "tavily#extract"
    assert direct.targets == (B,)
    assert direct.reason == "known-url"
    for decision in [route(**selected, attempted=(A, B)), route(attempted=(Q,))]:
        assert (decision.step, decision.reason) == ("stop", "already-attempted")
        assert decision.targets == ()
    assert route(query_sha256=None, urls_sha256=(B,)).step == "extract"
    assert route(query_sha256=None).reason == "missing-target"


@pytest.mark.parametrize("tool", ["search", "extract"])
def test_revocation_is_missing_coverage_or_required_refusal_never_a_fallback(tool):
    owner = inputs()
    owner["current"]["revoked_tool_ids"] = [f"tavily#{tool}"]
    kwargs = dict(urls_sha256=(A,) if tool == "extract" else ())
    decision = route(admission=owner, **kwargs)
    assert (decision.step, decision.reason, decision.targets) == ("stop", "missing-coverage", ())
    owner["task"]["required_tools"] = [tool]
    with pytest.raises(ValueError, match="Invalid evidence route"):
        route(admission=owner, **kwargs)


def test_narrower_qualified_batch_must_be_followed_after_deduplication():
    owner = inputs()
    owner["integration"]["public_web_policy"]["extract"]["max_urls"] = 1
    owner["qualification"]["pricing"]["argument_bounds"]["extract"]["max_urls"] = 1
    bind_policy(owner)
    with pytest.raises(ValueError, match="Invalid evidence route"):
        route(admission=owner, urls_sha256=(A, B))
    assert route(admission=owner, urls_sha256=(A, B), attempted=(B,)).targets == (A,)


def test_no_automatic_alternate_provider():
    owner = inputs()
    owner["integration"] = None
    owner["current"]["policy_sha256"] = None
    assert route(admission=owner).reason == "missing-coverage"
    owner = inputs()
    owner["current"]["authorized"] = False
    with pytest.raises(ValueError, match="Invalid evidence route"):
        route(admission=owner)
    owner = inputs()
    owner["current"]["policy_sha256"] = A
    with pytest.raises(ValueError, match="Invalid evidence route"):
        route(admission=owner)


@pytest.mark.parametrize(
    "changes",
    [
        {"scope": None},
        {"scope": replace(SCOPE, evidence_gap_id=" ")},
        {"local": "skip"},
        {"local": "irrelevant"},
        {"organization": "maybe"},
        {"vendor": "configured"},
        {"vendor": []},
        {"version": False},
        {"version": "current"},
        {"vendor": "sufficient", "version": "mismatch"},
        {"local": "sufficient", "version": "unknown"},
        {"query_sha256": ""},
        {"query_sha256": True},
        {"attempted": [A]},
        {"attempted": (A, A)},
        {"attempted": ("bad",)},
        {"urls_sha256": (A, A)},
        {"urls_sha256": tuple(f"{i:064x}" for i in range(21))},
        {"urls_sha256": [B]},
        {"urls_sha256": (None,)},
        {"urls_sha256": ("private",)},
    ],
)
def test_invalid_inputs_fail_closed_without_echo(changes):
    with pytest.raises(ValueError, match="^Invalid evidence route$"):
        route(**changes)


def test_reject_wrong_record_type_and_unknown_admission():
    for need, owner in [(None, inputs()), (NEED, None), (NEED, {"untrusted": 1})]:
        with pytest.raises(ValueError, match="^Invalid evidence route$"):
            choose_route(need, admission=owner)
