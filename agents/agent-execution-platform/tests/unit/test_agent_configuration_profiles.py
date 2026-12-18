"""Deployment profile policy admission, independent of runtime qualification."""

import copy
import json
from pathlib import Path

import pytest

from ai_support.configuration import compile_agent_configuration

CONTRACTS = Path(__file__).resolve().parents[2] / "docs/contracts"
RESOURCE_FIXTURES = json.loads((CONTRACTS / "fixtures/resources.json").read_text())
POLICY_CASES = [
    case
    for case in RESOURCE_FIXTURES["cases"]
    if case["mutations"] and all(change["path"][0] == "policy" for change in case["mutations"])
]
DISTRIBUTED_LIMITS = {
    "max_tasks_per_run": 10000,
    "max_groups_per_run": 100,
    "max_dependency_edges_per_run": 40000,
    "max_dependency_depth": 32,
    "max_graph_revisions_per_run": 100,
    "max_pending_runs_per_project": 1000,
    "max_pending_runs_per_tenant": 2**53 - 1,
    "max_pending_runs_global": 2**53 - 1,
}


@pytest.fixture
def inputs():
    domain = json.loads((CONTRACTS / "fixtures/domain.json").read_text())
    platform = json.loads((CONTRACTS / "fixtures/platform.json").read_text())
    deployment = next(
        row["value"] for row in domain["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    settings = next(
        row["value"] for row in platform["schemas"] if row["name"] == "general-agent-settings"
    )
    settings.update(resource_profile_id="runtime-test", budget_profile_id="standard-test")
    return settings, deployment


@pytest.mark.parametrize("case", POLICY_CASES, ids=lambda case: case["name"])
def test_rejects_original_independent_policy_counterexamples(inputs, case):
    settings, deployment = inputs
    policy = copy.deepcopy(RESOURCE_FIXTURES["policy"])
    for change in case["mutations"]:
        target = policy
        for part in change["path"][1:-1]:
            target = target[part]
        target[change["path"][-1]] = change["value"]
    deployment["spec"]["resource_management"] = policy
    with pytest.raises(ValueError):
        compile_agent_configuration(settings, deployment)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("local_stale_ms",), 999),
        (("node_stale_ms",), 4999),
        (("local_sample_ms",), 1000.0),
        (("workload_profiles", 0, "memory_watermarks", "recovery_percent"), 70),
        (("workload_profiles", 0, "response_reserve_bytes"), 2**31),
        (("workload_profiles", 0, "storage_reserve_bytes"), 2**32),
        (("workload_profiles", 0, "pid_reserve"), 256),
        (("workload_profiles", 0, "max_stream_bytes"), 2**31 + 1),
        (("workload_profiles", 1, "requests", "cpu_millicores"), 2001),
    ],
)
def test_invalid_policy_relationships_reject_even_unselected_profiles(inputs, path, value):
    settings, deployment = inputs
    target = deployment["spec"]["resource_management"]
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    with pytest.raises(ValueError):
        compile_agent_configuration(settings, deployment)


@pytest.mark.parametrize(
    "dimension", ["cpu_millicores", "memory_bytes", "ephemeral_bytes", "pids", "output_bytes"]
)
def test_required_resource_limits_cannot_be_zero(inputs, dimension):
    settings, deployment = inputs
    profile = deployment["spec"]["resource_management"]["workload_profiles"][0]
    profile["requests"][dimension] = profile["limits"][dimension] = 0
    with pytest.raises(ValueError):
        compile_agent_configuration(settings, deployment)


def test_exact_safe_policy_boundaries_and_zero_child_budget(inputs):
    settings, deployment = inputs
    profile = deployment["spec"]["resource_management"]["workload_profiles"][0]
    profile["requests"]["cpu_millicores"] = profile["limits"]["cpu_millicores"]
    profile["response_reserve_bytes"] = 100 * 1024 * 1024
    profile["max_allocation_bytes_per_second"] = 0
    profile["max_stream_bytes"] = profile["limits"]["memory_bytes"]
    deployment["spec"]["agent_budget_profiles"][0].update(max_children=0, max_parallel_children=0)
    before = copy.deepcopy(inputs)
    assert compile_agent_configuration(settings, deployment)["qualified_for_runtime"] is False
    assert inputs == before


@pytest.mark.parametrize("field", DISTRIBUTED_LIMITS)
def test_distributed_quantities_reject_whole_valued_floats(inputs, field):
    settings, deployment = inputs
    policy = deployment["spec"]["distributed_execution"]
    policy[field] = float(policy[field])
    before = copy.deepcopy(inputs)
    with pytest.raises(ValueError, match="integer distributed"):
        compile_agent_configuration(settings, deployment)
    assert inputs == before


@pytest.mark.parametrize("field", ["max_pending_runs_per_tenant", "max_pending_runs_global"])
def test_distributed_pending_limits_reject_inverted_scope_order(inputs, field):
    settings, deployment = inputs
    deployment["spec"]["distributed_execution"][field] = 999
    before = copy.deepcopy(inputs)
    with pytest.raises(ValueError, match="Distributed pending"):
        compile_agent_configuration(settings, deployment)
    assert inputs == before


@pytest.mark.parametrize("field", DISTRIBUTED_LIMITS)
@pytest.mark.parametrize("case", ["zero", "overflow", "boolean", "string"])
def test_distributed_quantities_keep_canonical_schema_bounds(inputs, field, case):
    settings, deployment = inputs
    deployment["spec"]["distributed_execution"][field] = {
        "zero": 0,
        "overflow": DISTRIBUTED_LIMITS[field] + 1,
        "boolean": True,
        "string": "1",
    }[case]
    with pytest.raises(ValueError):
        compile_agent_configuration(settings, deployment)


@pytest.mark.parametrize("case", ["minimum_equal", "maximum", "lowered_ordered"])
def test_distributed_exact_bounds_and_lowered_limits_preserve_input(inputs, case):
    settings, deployment = inputs
    policy = deployment["spec"]["distributed_execution"]
    policy.update(DISTRIBUTED_LIMITS if case == "maximum" else dict.fromkeys(DISTRIBUTED_LIMITS, 1))
    if case == "lowered_ordered":
        policy.update(max_pending_runs_per_tenant=2, max_pending_runs_global=3)
    before = copy.deepcopy(inputs)
    assert compile_agent_configuration(settings, deployment)["qualified_for_runtime"] is False
    assert inputs == before


@pytest.mark.parametrize(
    "case",
    [
        case
        for case in RESOURCE_FIXTURES["cases"]
        if any(mutation["path"][0] == "policy" for mutation in case["mutations"])
    ],
    ids=lambda case: case["name"],
)
def test_current_policy_cases_reach_original_configuration_consumer(inputs, case, monkeypatch):
    monkeypatch.syspath_prepend(Path(__file__).resolve().parents[2] / "tools/design-validation/src")
    from aep_design_validation.predicates.resource_validation import policy_errors

    from ai_support.contracts import ContractRegistry

    settings, deployment = inputs
    state = {"policy": copy.deepcopy(RESOURCE_FIXTURES["policy"])}
    for change in case["mutations"]:
        if change["path"][0] != "policy":
            continue
        target = state
        for part in change["path"][:-1]:
            target = target[part]
        target[change["path"][-1]] = copy.deepcopy(change["value"])
    deployment["spec"]["resource_management"] = state["policy"]
    before = copy.deepcopy(inputs)
    if policy_errors(state["policy"], ContractRegistry().schema):
        with pytest.raises(ValueError):
            compile_agent_configuration(settings, deployment)
    else:
        result = compile_agent_configuration(settings, deployment)
        assert result["resource_profile"] == state["policy"]["workload_profiles"][0]
        assert result["qualified_for_runtime"] is False
    assert inputs == before


def test_shared_reducer_runs_once_preserving_original_resource_budget_indexes(inputs, monkeypatch):
    from ai_support import configuration, resource_policy
    from ai_support.contracts import ContractRegistry

    _, deployment = inputs
    registry = ContractRegistry()
    calls = []
    original = configuration._compile_validated_resource_policy

    def observe(*, policy, cancel_event):
        calls.append((policy, cancel_event))
        return original(policy=policy, cancel_event=cancel_event)

    def forbidden(**kwargs):
        pytest.fail("schema-valid consumer fabricated a byte-entry invocation")

    monkeypatch.setattr(configuration, "_compile_validated_resource_policy", observe)
    monkeypatch.setattr(resource_policy, "_compile_resource_policy", forbidden)
    resources, budgets = configuration.agent_configuration_profiles(deployment, registry=registry)
    spec = deployment["spec"]
    assert len(calls) == 1 and calls[0][0] is spec["resource_management"] and calls[0][1] is None
    assert all(
        resources[row["profile_id"]] is row
        for row in spec["resource_management"]["workload_profiles"]
    )
    assert all(budgets[row["profile_id"]] is row for row in spec["agent_budget_profiles"])


@pytest.mark.parametrize("selected", [True, False])
def test_recovery_references_reject_selected_and_unselected_profiles(inputs, selected):
    settings, deployment = inputs
    rows = deployment["spec"]["resource_management"]["workload_profiles"]
    rows[0 if selected else 1]["recovery"]["metric_rules"][0]["signal_slot"] = "foreign"
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        compile_agent_configuration(settings, deployment)
