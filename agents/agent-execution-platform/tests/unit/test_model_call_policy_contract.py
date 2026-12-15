"""Explicit model-call policy is independent of steps, tools and runtime authority."""

import copy
import hashlib
import json
from pathlib import Path

import pytest
from tests.unit.test_budget_allocations import snapshot
from tests.unit.test_foundation_contract import budget_policy

from ai_support.budget_allocations import project_tenant_budget_revision
from ai_support.configuration import compile_agent_configuration, compile_tenant_budget
from ai_support.contracts import ContractRegistry, canonical_json

ROOT = Path(__file__).resolve().parents[2]
MAX = 2**53 - 1
DOMAINS = ("application_db", "knowledge_db", "memory_db")


def explicit_policy():
    policy = budget_policy()
    if not any(row["dimension"] == "model_calls" for row in policy["dimensions"]):
        policy["dimensions"].append(
            {
                "dimension": "model_calls",
                "tenant_limit": 100,
                "domain_allocations": dict(zip(DOMAINS, (60, 20, 20), strict=True)),
            }
        )
    return policy


def model_row(policy):
    return next(row for row in policy["dimensions"] if row["dimension"] == "model_calls")


def fixture(name):
    if name == "AgentBudgetProfile":
        return fixture("DeploymentProfile")["spec"]["agent_budget_profiles"][0]
    if name == "AgentSettings":
        rows = json.loads((ROOT / "docs/contracts/fixtures/platform.json").read_bytes())["schemas"]
        value = copy.deepcopy(
            next(row["value"] for row in rows if row["name"] == "general-agent-settings")
        )
        value.update(resource_profile_id="runtime-test", budget_profile_id="standard-test")
        return value
    if name in {"ProjectAgentDefaults", "ProjectAgentDefaultsUpdate"}:
        purposes = dict.fromkeys(
            (
                "general",
                "code",
                "investigation",
                "decision",
                "troubleshooting",
                "judging",
                "review",
                "verification",
            )
        )
        if name == "ProjectAgentDefaultsUpdate":
            return {"expected_revision": 1, "purpose_defaults": purposes}
        return {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "revision": 1,
            "purpose_defaults": purposes,
        }
    rows = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_bytes())["fixtures"]
    return copy.deepcopy(next(row["value"] for row in rows if row["name"] == name + "-valid"))


@pytest.mark.parametrize("definition", ["Budget", "AgentBudgetProfile"])
@pytest.mark.parametrize("amount", [1, 10000])
def test_model_call_schema_exact_bounds_and_independence(definition, amount):
    value = fixture(definition)
    value.update(max_model_calls=amount, max_model_steps=1, max_tool_calls=2)
    assert ContractRegistry().validate(definition, value) == value


@pytest.mark.parametrize("definition", ["Budget", "AgentBudgetProfile"])
@pytest.mark.parametrize("amount", [None, True, False, 0, -1, 1.5, 10001, MAX + 1, "1"])
def test_model_call_schema_rejects_missing_or_invalid(definition, amount):
    value = fixture(definition)
    if amount is None:
        value.pop("max_model_calls", None)
    else:
        value["max_model_calls"] = amount
    with pytest.raises(ValueError):
        ContractRegistry().validate(definition, value)


def test_model_call_policy_detached_complete_digest_and_no_alias():
    policy = explicit_policy()
    before = copy.deepcopy(policy)
    result = compile_tenant_budget(policy)
    assert result["policy"] == before and result["qualified_for_runtime"] is False
    assert result["policy_sha256"] == hashlib.sha256(canonical_json(before)).hexdigest()
    model_row(policy)["tenant_limit"] += 1
    assert result["policy"] == before
    assert compile_tenant_budget(policy)["policy_sha256"] != result["policy_sha256"]


@pytest.mark.parametrize("field", ["tenant_limit", *DOMAINS])
@pytest.mark.parametrize("amount", [True, False, 1.0, 1.5, -1, MAX + 1, None, "1"])
def test_model_call_compiler_never_normalizes_invalid_quantities(field, amount):
    policy = explicit_policy()
    row = model_row(policy)
    target = row if field == "tenant_limit" else row["domain_allocations"]
    target[field] = amount
    with pytest.raises(ValueError):
        compile_tenant_budget(policy)


@pytest.mark.parametrize("change", ["missing", "duplicate", "duplicate_changed", *DOMAINS])
def test_schema_and_compiler_require_complete_unique_dimension(change):
    policy = explicit_policy()
    row = model_row(policy)
    if change == "missing":
        policy["dimensions"].remove(row)
    elif change.startswith("duplicate"):
        policy["dimensions"][0] = copy.deepcopy(row)
        if change == "duplicate_changed":
            policy["dimensions"][0]["tenant_limit"] += 1
    else:
        del row["domain_allocations"][change]
    with pytest.raises(ValueError):
        ContractRegistry().validate("TenantBudgetPolicy", policy)
    with pytest.raises(ValueError):
        compile_tenant_budget(policy)


@pytest.mark.parametrize("state", ["settled", "held", "unknown"])
@pytest.mark.parametrize("domain", DOMAINS)
def test_zero_model_call_allocation_denies_each_original_liability(state, domain):
    policy = explicit_policy()
    row = model_row(policy)
    row.update(tenant_limit=0, domain_allocations=dict.fromkeys(DOMAINS, 0))
    value = snapshot()
    value["policies"] = [policy]
    value["global_limits"]["model_calls"] = 0
    arguments = {"snapshot_bytes": canonical_json(value), "policy_bytes": canonical_json(policy)}
    result = project_tenant_budget_revision(**arguments)
    assert not result.changed and not result.qualified_for_runtime
    value["obligations"] = [
        {
            "obligation_id": "model-liability",
            "tenant_id": policy["tenant_id"],
            "window_id": policy["window_id"],
            "domain": domain,
            "state": state,
            "amounts": {key: int(key == "model_calls") for key in value["global_limits"]},
        }
    ]
    with pytest.raises(ValueError):
        project_tenant_budget_revision(
            snapshot_bytes=canonical_json(value), policy_bytes=arguments["policy_bytes"]
        )


@pytest.mark.parametrize("field", ["global", "tenant", *DOMAINS])
def test_model_call_conservation_is_separate_from_tool_capacity(field):
    policy = explicit_policy()
    value = snapshot()
    value["policies"] = [policy]
    value["global_limits"]["model_calls"] = 100
    if field == "global":
        value["global_limits"]["model_calls"] = 99
    elif field == "tenant":
        model_row(policy)["tenant_limit"] = 99
    else:
        model_row(policy)["domain_allocations"][field] += 1
    with pytest.raises(ValueError):
        project_tenant_budget_revision(
            snapshot_bytes=canonical_json(value), policy_bytes=canonical_json(policy)
        )


@pytest.mark.parametrize("value", [0, MAX])
def test_defaults_first_cas_zero_and_response_positive_ceiling(value):
    purposes = dict.fromkeys(
        (
            "general",
            "code",
            "investigation",
            "decision",
            "troubleshooting",
            "judging",
            "review",
            "verification",
        )
    )
    registry = ContractRegistry()
    command = {"expected_revision": value, "purpose_defaults": purposes}
    assert registry.validate("ProjectAgentDefaultsUpdate", command) == command
    response = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "revision": max(1, value),
        "purpose_defaults": purposes,
    }
    assert registry.validate("ProjectAgentDefaults", response) == response
    with pytest.raises(ValueError):
        registry.validate("ProjectAgentDefaults", {**response, "revision": 0})
    for key in purposes:
        missing = {**command, "purpose_defaults": {k: v for k, v in purposes.items() if k != key}}
        with pytest.raises(ValueError):
            registry.validate("ProjectAgentDefaultsUpdate", missing)


@pytest.mark.parametrize(
    "definition,field",
    [("ProjectAgentDefaultsUpdate", "expected_revision"), ("ProjectAgentDefaults", "revision")],
)
@pytest.mark.parametrize("value", [True, False, -1, 1.5, MAX + 1, "0"])
def test_defaults_schema_rejects_invalid_revision(definition, field, value):
    document = fixture(definition)
    document[field] = value
    with pytest.raises(ValueError):
        ContractRegistry().validate(definition, document)


def test_defaults_get_is_singleton_and_schema_mirrors_are_exact():
    api = json.loads((ROOT / "docs/contracts/openapi.json").read_bytes())
    operation = api["paths"][
        "/v1/tenants/{tenant_id}/projects/{application_project_id}/agent-defaults"
    ]["get"]
    assert {row["name"] for row in operation["parameters"]} == {
        "tenant_id",
        "application_project_id",
    }
    assert all(row["in"] == "path" for row in operation["parameters"])
    canonical = (ROOT / "docs/contracts/schemas/domain.schema.json").read_bytes()
    for name in (
        "src/ai_support/data/schemas/domain.schema.json",
        "deployment/src/aep_deployment/data/domain.schema.json",
    ):
        assert (ROOT / name).read_bytes() == canonical


@pytest.mark.parametrize("amount", [True, False, 1.0, 1.5, -1, 0, 10001])
def test_agent_compiler_rejects_nonexact_model_call_ceiling(amount):
    settings, profile = fixture("AgentSettings"), fixture("DeploymentProfile")
    for budget in profile["spec"]["agent_budget_profiles"]:
        budget["max_model_calls"] = amount
    with pytest.raises(ValueError):
        compile_agent_configuration(settings, profile)
