"""Bounded startup choices; content identity never certifies active configuration."""

import copy
import hashlib
import json
import threading
from pathlib import Path

import pytest

from ai_support.api import create_app
from ai_support.authoring_options import load_startup_options, project_options
from ai_support.contracts import ContractRegistry, canonical_json

CONTRACTS = Path(__file__).resolve().parents[2] / "docs/contracts"
REGISTRY = ContractRegistry()


@pytest.fixture
def profile():
    domain = json.loads((CONTRACTS / "fixtures/domain.json").read_text())
    return next(
        row["value"] for row in domain["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )


def load(profile):
    return load_startup_options(
        profile,
        REGISTRY,
        public_origin="https://aep.example.invalid",
        release_id="authoring-test",
    )


def scoped(snapshot, tenant="tenant-test", project="project-test"):
    return project_options(snapshot, REGISTRY, tenant_id=tenant, application_project_id=project)


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def test_exact_allowlists_and_complete_scoped_digest(profile):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    original = copy.deepcopy(profile)
    result = scoped(load(profile))
    resources = profile["spec"]["resource_management"]["workload_profiles"]
    expected = {
        "tenant_id": "tenant-test",
        "application_project_id": "project-test",
        "source": "startup_configuration",
        "release_id": "authoring-test",
        "declared_configuration_digest": profile["spec"]["configuration_digest"],
        "deployment_profile_sha256": digest(profile),
        "resource_profiles": [
            {key: resources[0][key] for key in ("profile_id", "requests", "limits")}
        ],
        "budget_profiles": profile["spec"]["agent_budget_profiles"],
        "qualified_for_runtime": False,
    }
    assert result == {**expected, "projection_sha256": digest(expected)}
    assert profile == original
    assert len(canonical_json(result)) < 4096


def test_retained_snapshot_and_results_cannot_be_mutated_through_callers(profile):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    snapshot = load(profile)
    assert isinstance(snapshot, bytes)
    expected = scoped(snapshot)
    profile["spec"]["agent_budget_profiles"][0]["max_tokens"] = 1
    changed = scoped(snapshot)
    changed["resource_profiles"][0]["requests"]["cpu_millicores"] = 1
    changed["budget_profiles"][0]["max_tokens"] = 1
    assert scoped(snapshot) == expected


def test_scope_and_unexposed_source_changes_are_bound(profile):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    first = scoped(load(profile))
    for tenant, project in (("other-tenant", "project-test"), ("tenant-test", "other-project")):
        assert (
            scoped(load(profile), tenant, project)["projection_sha256"]
            != first["projection_sha256"]
        )
    profile["spec"]["resource_management"]["workload_profiles"][0]["max_queue_items"] = 50
    changed = scoped(load(profile))
    assert changed["declared_configuration_digest"] == first["declared_configuration_digest"]
    assert changed["resource_profiles"] == first["resource_profiles"]
    assert changed["deployment_profile_sha256"] != first["deployment_profile_sha256"]
    assert changed["projection_sha256"] != first["projection_sha256"]


def test_all_choices_are_bounded_and_sorted_without_pagination(profile):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    resources = profile["spec"]["resource_management"]["workload_profiles"]
    resources[:] = [
        dict(copy.deepcopy(resources[0]), profile_id=f"runtime-{i:02}") for i in range(31, -1, -1)
    ]
    budgets = profile["spec"]["agent_budget_profiles"]
    budgets[:] = [dict(budgets[0], profile_id=f"budget-{i:02}") for i in range(63, -1, -1)]
    result = scoped(load(profile))
    assert [p["profile_id"] for p in result["resource_profiles"]] == [
        f"runtime-{i:02}" for i in range(32)
    ]
    assert [p["profile_id"] for p in result["budget_profiles"]] == [
        f"budget-{i:02}" for i in range(64)
    ]
    assert len(canonical_json(result)) < 1024 * 1024
    resources.append(dict(resources[0], profile_id="too-many"))
    with pytest.raises(ValueError):
        load(profile)


def test_no_runtime_choices_never_invents_a_default(profile):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    for resource in profile["spec"]["resource_management"]["workload_profiles"]:
        resource["workload_class"] = "control"
    assert scoped(load(profile))["resource_profiles"] == []
    assert load(None) is None


@pytest.mark.parametrize("value", [True, 1.0, float("inf"), 2**53])
def test_invalid_budget_numbers_are_not_normalized_into_choices(profile, value):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    profile["spec"]["agent_budget_profiles"][0]["max_tokens"] = value
    with pytest.raises(ValueError):
        load(profile)


@pytest.mark.parametrize(
    "field",
    ["max_tokens", "max_tool_calls", "max_cost_microunits", "max_model_steps", "max_duration_ms"],
)
def test_every_budget_quantity_accepts_exact_safe_bound_and_rejects_overflow(profile, field):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    budget = profile["spec"]["agent_budget_profiles"][0]
    budget[field] = 2**53 - 1
    assert scoped(load(profile))["budget_profiles"][0][field] == 2**53 - 1
    budget[field] = 2**53
    with pytest.raises(ValueError):
        load(profile)


@pytest.mark.parametrize("target", ["top", "resource", "budget", "qualification"])
def test_output_contract_rejects_extra_private_fields_and_qualification(profile, target):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    retained = json.loads(load(profile))
    if target == "top":
        retained["endpoint"] = "https://private.example.invalid"
    elif target == "resource":
        retained["resource_profiles"][0]["response_reserve_bytes"] = 1
    elif target == "budget":
        retained["budget_profiles"][0]["secret_ref"] = "unexposed-reference"
    else:
        retained["qualified_for_runtime"] = True
    with pytest.raises(ValueError):
        scoped(canonical_json(retained))


@pytest.mark.parametrize(
    ("tenant", "project"),
    [("", "project"), ("tenant", ""), (None, "project"), ("tenant", "p" * 513)],
)
def test_invalid_output_scope_rejects(profile, tenant, project):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    with pytest.raises(ValueError):
        scoped(load(profile), tenant, project)


@pytest.mark.parametrize(
    "case",
    [
        "origin",
        "duplicate_resource",
        "duplicate_budget",
        "unselected",
        "child",
        "missing",
        "budget_count",
        "distributed_project_order",
        "distributed_tenant_order",
        "distributed_float",
    ],
)
def test_invalid_startup_profiles_fail_before_runtime_setup(profile, case):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    resources = profile["spec"]["resource_management"]["workload_profiles"]
    budgets = profile["spec"]["agent_budget_profiles"]
    if case == "origin":
        profile["spec"]["public_origin"] = "https://other.example.invalid"
    elif case == "duplicate_resource":
        resources.append(dict(resources[0], max_queue_items=1))
    elif case == "duplicate_budget":
        budgets.append(dict(budgets[0], max_tokens=1))
    elif case == "unselected":
        resources[1]["requests"]["cpu_millicores"] = 2001
    elif case == "child":
        budgets[0].update(max_children=0, max_parallel_children=1)
    elif case == "missing":
        del profile["spec"]["agent_budget_profiles"]
    elif case == "budget_count":
        budgets[:] = [dict(budgets[0], profile_id=f"budget-{i}") for i in range(65)]
    else:
        policy = profile["spec"]["distributed_execution"]
        if case == "distributed_project_order":
            policy["max_pending_runs_per_tenant"] = 999
        elif case == "distributed_tenant_order":
            policy["max_pending_runs_global"] = 999
        else:
            policy["max_tasks_per_run"] = float(policy["max_tasks_per_run"])
    # Invalid resource/dependency placeholders deliberately cannot initialize a runtime.
    # The declared profile failure must be raised before those owners are touched.
    settings = {
        "deployment_id": "authoring-test",
        "public_origin": "https://aep.example.invalid",
        "contracts_dir": str(CONTRACTS),
        "database_urls": {"application_db": "unused"},
        "database_binding": {"database_name": "application_db"},
        "session_secret": b"x" * 32,
        "kubernetes_runtime": {},
        "recovery_generation_file": "/unused",
        "deployment_profile": profile,
    }
    refusal = "[Dd]istributed" if case.startswith("distributed_") else None
    with pytest.raises(ValueError, match=refusal):
        load(profile)
    with pytest.raises(ValueError, match=refusal):
        create_app(settings, cancel_event=threading.Event())


@pytest.mark.parametrize("change", ["recovery", "qualification"])
def test_recovery_declarations_bind_source_identity_without_expanding_options(profile, change):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    first = scoped(load(profile))
    policy = profile["spec"]["resource_management"]
    if change == "recovery":
        policy["workload_profiles"][0]["recovery"]["metric_rules"][2]["threshold"] += 1
    else:
        policy["platform_qualification"]["bound_methods"][0]["measurement_error"] += 1
        policy["platform_profile_digest"] = digest(policy["platform_qualification"])
    second = scoped(load(profile))
    assert second["resource_profiles"] == first["resource_profiles"]
    assert second["budget_profiles"] == first["budget_profiles"]
    assert second["deployment_profile_sha256"] != first["deployment_profile_sha256"]
    assert second["projection_sha256"] != first["projection_sha256"]
    assert second["qualified_for_runtime"] is False


def test_unselected_recovery_rule_refuses_startup_options(profile):
    profile["spec"]["public_origin"] = "https://aep.example.invalid"
    profile["spec"]["resource_management"]["workload_profiles"][1]["recovery"][
        "required_pressure_conditions"
    ] = ["foreign"]
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        load(profile)
