"""Independent PW-01 oracle: pure admission, never a provider/runtime trial.

Callable: public_web_admission.admit(**inputs()) -> exactly decision(...).
Every argument is explicit. current and qualification are trusted projections
whose authenticity belongs to upstream owners; neither identifiers nor these
synthetic fixtures authenticate anything. role_profiles is the resolved role
ceiling. task lists are semantic names, current available/revoked tools are
exact IDs, and policy_sha256 is RFC 8785 canonical policy identity.

Malformed configuration or attempts to exceed a configured role/policy ceiling
raise ValueError. Current authorization=False denies the whole decision.
Current allowed/available/revoked intersections yield missing optional coverage;
required missing tools deny. Research loses eligibility when its declared
verification route is currently unavailable. Empty/unknown verification routes
are invalid configuration. No implicit fallback, grant or runtime qualification.
All inputs stay unchanged and all returned collections are independent.
"""

import hashlib
import json
import socket
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from ai_support import public_web_admission as subject
from ai_support.contracts import canonical_json

ROOT = Path(__file__).resolve().parents[2]
NAMES = ["search", "extract", "map", "crawl", "research"]
DIRECT = ["search", "extract", "map", "crawl"]


def inputs():
    base = json.loads((ROOT / "docs/contracts/fixtures/public-web.json").read_text())["base"]
    value = {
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
            "allowed_tools": NAMES.copy(),
            "available_tool_ids": [f"tavily#{name}" for name in NAMES],
            "revoked_tool_ids": [],
            "revoked_profile_ids": [],
            "policy_sha256": None,
        },
        "now": base["now"],
    }
    bind_policy(value)
    return value


def bind_policy(value):
    integration = value["integration"]
    value["current"]["policy_sha256"] = (
        hashlib.sha256(canonical_json(integration["public_web_policy"])).hexdigest()
        if integration is not None
        else None
    )


def decision(admitted, missing=()):
    return {
        "admitted_tools": sorted(admitted),
        "tool_bindings": {name: f"tavily#{name}" for name in sorted(admitted)},
        "passive_tool_ids": sorted(f"tavily#{name}" for name in admitted if name != "research"),
        "active_tool_ids": ["tavily#research"] if "research" in admitted else [],
        "missing_coverage": sorted(missing),
        "qualified_for_runtime": False,
    }


def invoke(value):
    before = deepcopy(value)
    try:
        return subject.admit(**value)
    finally:
        assert value == before, "Admission must not mutate any input"


def deny(value):
    with pytest.raises(ValueError):
        invoke(value)


def change(value, path, replacement):
    parts = path.split(".")
    target = value
    for part in parts[:-1]:
        target = target[int(part)] if isinstance(target, list) else target[part]
    key = int(parts[-1]) if isinstance(target, list) else parts[-1]
    target[key] = deepcopy(replacement)


def direct_only(value):
    policy = value["integration"]["public_web_policy"]
    policy["allowed_tools"] = DIRECT.copy()
    policy["tool_bindings"].pop("research")
    policy["research"] = None
    value["integration"]["tool_definition_ids"].remove("tavily#research")
    value["role_profiles"] = ["public-web"]
    value["task"]["selected_tools"] = DIRECT.copy()
    bind_policy(value)


def test_all_five_exact_bindings_and_effect_classes():
    assert invoke(inputs()) == decision(NAMES)


def test_direct_only_policy_is_valid_without_research():
    value = inputs()
    direct_only(value)
    value["qualification"]["action_template"] = None
    assert invoke(value) == decision(DIRECT)


@pytest.mark.parametrize("role", ["knowledge-researcher", "investigator"])
def test_knowledge_only_requires_no_optional_integration(role):
    value = inputs()
    value.update(role_id=role, role_profiles=[], integration=None, tools=[], tool_profiles=[])
    value["task"] = {"selected_tools": [], "required_tools": [], "verification_tools": []}
    value["qualification"] = None
    value["current"].update(integration_available=False, available_tool_ids=[], policy_sha256=None)
    assert invoke(value) == decision([])


def test_no_integration_reports_optional_missing_coverage():
    value = inputs()
    value["integration"] = None
    value["qualification"] = None
    value["current"].update(integration_available=False, available_tool_ids=[], policy_sha256=None)
    assert invoke(value) == decision([], NAMES)
    value["task"]["required_tools"] = ["search"]
    deny(value)


@pytest.mark.parametrize(
    ("path", "replacement", "admitted", "missing"),
    [
        ("current.integration_available", False, [], NAMES),
        ("current.allowed_tools", ["search"], ["search"], ["extract", "map", "crawl", "research"]),
        (
            "current.available_tool_ids",
            ["tavily#search"],
            ["search"],
            ["extract", "map", "crawl", "research"],
        ),
        (
            "current.revoked_tool_ids",
            ["tavily#map"],
            ["search", "extract", "crawl", "research"],
            ["map"],
        ),
        ("current.revoked_profile_ids", ["public-web-research"], DIRECT, ["research"]),
        (
            "current.revoked_tool_ids",
            ["tavily#extract"],
            ["search", "map", "crawl"],
            ["extract", "research"],
        ),
    ],
)
def test_current_intersection_narrows_optional_then_blocks_required(
    path, replacement, admitted, missing
):
    value = inputs()
    change(value, path, replacement)
    assert invoke(value) == decision(admitted, missing)
    value["task"]["required_tools"] = [missing[0]]
    deny(value)


def test_research_can_use_an_explicit_admitted_documentation_verifier():
    value = inputs()
    value["task"]["selected_tools"] = ["research"]
    value["task"]["verification_tools"] = ["documentation-read"]
    assert invoke(value) == decision(["research"])
    value["qualification"]["admitted_verification_tools"] = []
    deny(value)


def test_task_selection_does_not_inherit_other_available_tools():
    value = inputs()
    value["task"]["selected_tools"] = ["extract"]
    value["task"]["required_tools"] = ["extract"]
    value["task"]["verification_tools"] = []
    assert invoke(value) == decision(["extract"])


def test_policy_can_be_requalified_for_narrower_reviewed_bounds():
    value = inputs()
    policy = value["integration"]["public_web_policy"]
    policy["search"]["max_results"] = 3
    value["qualification"]["pricing"]["argument_bounds"]["search"]["max_results"] = 3
    bind_policy(value)
    assert invoke(value) == decision(NAMES)


@pytest.mark.parametrize(
    ("path", "replacement"),
    [
        ("role_id", "investigator"),
        ("role_profiles", ["public-web"]),
        ("role_profiles", ["public-web", "public-web", "public-web-research"]),
        ("role_profiles", ["invented"]),
        ("role_profiles", "public-web"),
        ("task.selected_tools", ["fetch"]),
        ("task.selected_tools", ["search", "search"]),
        ("task.selected_tools", "search"),
        ("task.required_tools", ["fetch"]),
        ("task.required_tools", ["search", "search"]),
        ("task.verification_tools", []),
        ("task.verification_tools", ["unqualified-fetch"]),
        ("task.verification_tools", ["extract", "extract"]),
        ("task.extra", True),
        ("current.authorized", False),
        ("current.authorized", 1),
        ("current.integration_available", 1),
        ("current.allowed_tools", ["search", "unknown"]),
        ("current.allowed_tools", ["search", "search"]),
        ("current.available_tool_ids", "tavily#search"),
        ("current.available_tool_ids", ["tavily#search", "tavily#search"]),
        ("current.revoked_tool_ids", False),
        ("current.revoked_profile_ids", "public-web"),
        ("current.extra", True),
        ("qualification.extra", True),
        ("qualification.tool_bindings.search", "tavily#extract"),
        ("qualification.traversal_evidence_ids", []),
        ("qualification.traversal_evidence_ids", "synthetic-traversal"),
        ("qualification.admitted_verification_tools", "documentation-read"),
        ("qualification.pricing.artifact_id", "different-quote"),
        ("qualification.pricing.artifact_digest", "b" * 64),
        ("qualification.pricing.valid_until", "2026-10-22T11:59:59Z"),
        ("qualification.pricing.max_credit_price_microunits", True),
        ("qualification.pricing.direct_credit_ceilings.search", -1),
        ("qualification.pricing.argument_bounds.search.max_results", 4),
        ("now", "2026-11-01T00:00:00Z"),
        ("now", "2026-02-30T00:00:00Z"),
        ("now", "2026-10-22T12:00:00"),
        ("now", True),
        ("tools.0.server_id", "foreign"),
        ("tools.0.kind", "builtin"),
        ("tools.0.effect_class", "active_read"),
        ("tools.4.effect_class", "passive_read"),
        ("tools.0.tool_id", "tavily#unknown"),
        ("tools.0.limits.max_output_bytes", 1024),
        ("tools.0.limits.deadline_seconds", 30),
        ("tools.0.limits.max_concurrency", 1),
        ("tools.0.extra", True),
        ("tool_profiles.0.tool_ids", ["tavily#research"]),
        ("tool_profiles.1.tool_ids", ["tavily#extract"]),
        ("tool_profiles.0.tool_ids", ["tavily#search", "tavily#search"]),
        ("tool_profiles.0.profile_id", "unknown"),
        ("tool_profiles.0.extra", True),
        (
            "integration.allowed_read_tools",
            ["tavily_search", "tavily_extract", "tavily_map", "tavily_crawl", "tavily_research"],
        ),
        ("integration.allowed_read_tools", ["tavily#search"]),
        ("integration.tool_definition_ids", ["tavily#search"]),
        ("integration.mcp_server_id", "foreign"),
        ("integration.deadline_seconds", 30),
        ("integration.max_concurrency", 1),
        ("integration.source_allowlist", ["other.example.com"]),
        ("integration.extra", True),
        ("qualification.action_template.effect_class", "passive_read"),
        ("qualification.action_template.approval_requirement", "human"),
        ("qualification.action_template.approval_requirement", "service_policy"),
        ("qualification.action_template.remote_idempotency", "idempotent"),
        ("qualification.action_template.compensation_template_id", "compensate"),
        ("qualification.action_template.template_id", "foreign"),
        ("qualification.action_template.executor_id", "foreign"),
        ("qualification.action_template.max_duration_seconds", 601),
        ("integration.writer_route_id", "foreign"),
    ],
)
def test_invalid_scope_identity_or_trusted_observation_rejects(path, replacement):
    value = inputs()
    change(value, path, replacement)
    deny(value)


@pytest.mark.parametrize(
    ("path", "replacement"),
    [
        ("version", True),
        ("version", 2),
        ("unknown", 1),
        ("allowed_tools", ["search", "fetch"]),
        ("allowed_tools", ["search", "search"]),
        ("tool_bindings.search", "tavily#extract"),
        ("tool_bindings.fetch", "tavily#fetch"),
        ("max_input_bytes", 0),
        ("max_output_bytes", True),
        ("max_calls_per_task", -1),
        ("max_concurrency", 1.5),
        ("deadline_seconds", 0),
        ("source_mode", "unrestricted"),
        ("domain_allowlist", ["unapproved.example.com"]),
        ("require_hard_domain_boundary", True),
        ("require_hard_domain_boundary", 0),
        ("search.depths", ["unqualified"]),
        ("search.max_results", 6),
        ("extract.max_urls", 21),
        ("map.max_depth", 2),
        ("map.allow_external", True),
        ("map.traversal_evidence_id", "unreviewed"),
        ("crawl.paths", ["/other/.*"]),
        ("crawl.max_pages", 21),
        ("research", None),
        ("research.allowed_models", ["auto"]),
        ("research.max_jobs_per_scope", 2),
        ("research.max_jobs_per_scope", True),
        ("research.hard_internal_limits", ["cancellation"]),
        ("pricing.artifact_id", "unreviewed"),
        ("pricing.artifact_digest", "c" * 64),
        ("pricing.valid_until", "2026-10-22T12:00:00Z"),
        ("pricing.valid_until", "2026-11-02T00:00:00Z"),
        ("pricing.max_credit_price_microunits", 7999),
        ("pricing.direct_credit_ceilings.search", 1),
        ("pricing.research_credit_ceilings.mini", 109),
        ("pricing.research_credit_ceilings.pro", 249),
    ],
)
def test_policy_rejection_is_not_hidden_by_a_stale_current_digest(path, replacement):
    value = inputs()
    change(value["integration"]["public_web_policy"], path, replacement)
    bind_policy(value)
    deny(value)


@pytest.mark.parametrize(
    "field",
    [
        "authorized",
        "integration_available",
        "allowed_tools",
        "available_tool_ids",
        "revoked_tool_ids",
        "revoked_profile_ids",
        "policy_sha256",
    ],
)
def test_missing_current_evidence_fails_closed(field):
    value = inputs()
    del value["current"][field]
    deny(value)


@pytest.mark.parametrize("family", ["tools", "tool_profiles"])
def test_duplicate_catalog_id_is_rejected(family):
    value = inputs()
    value[family].append(deepcopy(value[family][0]))
    deny(value)


def test_policy_identity_is_exact_after_valid_identifier_change():
    value = inputs()
    value["integration"]["public_web_policy"]["policy_id"] = "synthetic-public-web-policy-rebound"
    deny(value)
    bind_policy(value)
    assert invoke(value) == decision(NAMES)


def test_current_digest_is_not_just_a_nonempty_string():
    value = inputs()
    value["current"]["policy_sha256"] = "a" * 64
    deny(value)


def test_missing_required_tool_must_be_selected_explicitly():
    value = inputs()
    value["task"]["selected_tools"] = ["search"]
    value["task"]["required_tools"] = ["extract"]
    deny(value)


def test_direct_vendor_scope_requires_a_domain():
    value = inputs()
    direct_only(value)
    policy = value["integration"]["public_web_policy"]
    policy["source_mode"] = "vendor_official"
    policy["domain_allowlist"] = []
    bind_policy(value)
    deny(value)


def test_hard_domain_scope_can_be_used_with_direct_only_tools():
    value = inputs()
    direct_only(value)
    value["integration"]["public_web_policy"]["require_hard_domain_boundary"] = True
    bind_policy(value)
    assert invoke(value) == decision(DIRECT)


def test_research_must_not_be_present_in_any_passive_profile():
    value = inputs()
    value["tool_profiles"][0]["tool_ids"].append("tavily#research")
    deny(value)


def test_result_is_detached_and_repeated_calls_do_not_consume_authority():
    value = inputs()
    first = invoke(value)
    first["tool_bindings"].clear()
    first["admitted_tools"].clear()
    first["passive_tool_ids"].clear()
    assert invoke(value) == decision(NAMES)


def test_pure_admission_cannot_start_a_process_or_connect(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Pure admission attempted an external effect")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    assert invoke(inputs()) == decision(NAMES)
