"""Pure reference compilation; successful resolution grants no runtime authority."""

import copy
import hashlib
import json
from pathlib import Path

import pytest

from ai_support import configuration
from ai_support.contracts import DATA, canonical_json

CONTRACTS = Path(__file__).resolve().parents[2] / "docs/contracts"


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
    settings["resource_profile_id"] = "runtime-test"
    settings["budget_profile_id"] = "standard-test"
    return settings, deployment


def digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def test_exact_resolution_is_detached_bounded_and_unqualified(inputs):
    settings, deployment = inputs
    original = copy.deepcopy(inputs)
    compiled = configuration.compile_agent_configuration(settings, deployment)
    assert inputs == original
    assert compiled == {
        "settings_sha256": digest(settings),
        "deployment_profile_sha256": digest(deployment),
        "catalog_sha256": digest(json.loads((DATA / "agent-templates.json").read_text())),
        "template_id": "managed-agent",
        "runtime_profile_id": "managed-sdk",
        "output_contract_id": "task-result",
        "resource_profile": deployment["spec"]["resource_management"]["workload_profiles"][0],
        "budget_profile": deployment["spec"]["agent_budget_profiles"][0],
        "qualified_for_runtime": False,
    }
    assert len(canonical_json(compiled)) < 16384
    compiled["resource_profile"]["requests"]["memory_bytes"] = 1
    compiled["budget_profile"]["max_tokens"] = 1
    assert inputs == original
    fresh = configuration.compile_agent_configuration(settings, deployment)
    deployment["spec"]["agent_budget_profiles"][0]["max_tokens"] = 2
    assert fresh["budget_profile"]["max_tokens"] == 64000


@pytest.mark.parametrize(
    ("template_id", "output_contract_id"),
    [
        ("managed-agent", "task-result"),
        ("support-agent", "diagnostic-task-result"),
        ("decision-advisor", "decision-task-result"),
        ("troubleshooter", "troubleshooting-task-result"),
        ("judge", "judge-task-result"),
    ],
)
def test_resolves_each_release_template(inputs, template_id, output_contract_id):
    settings, deployment = inputs
    settings.update(template_id=template_id, output_contract_id=output_contract_id)
    result = configuration.compile_agent_configuration(settings, deployment)
    assert result["template_id"] == template_id
    assert result["output_contract_id"] == output_contract_id


def test_sources_are_bound_to_one_supplied_configuration(inputs):
    settings, deployment = inputs
    first = configuration.compile_agent_configuration(settings, deployment)
    revised = copy.deepcopy(deployment)
    revised["spec"]["agent_budget_profiles"][0]["max_tokens"] = 32000
    revised["spec"]["resource_management"]["workload_profiles"][0]["max_queue_items"] = 50
    second = configuration.compile_agent_configuration(settings, revised)
    assert second["budget_profile"]["max_tokens"] == 32000
    assert second["resource_profile"]["max_queue_items"] == 50
    assert second["deployment_profile_sha256"] != first["deployment_profile_sha256"]
    assert second["settings_sha256"] == first["settings_sha256"]
    settings["instructions"] = "Investigate authorized records."
    third = configuration.compile_agent_configuration(settings, revised)
    assert third["settings_sha256"] != second["settings_sha256"]
    assert third["deployment_profile_sha256"] == second["deployment_profile_sha256"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("template_id", "unreleased"),
        ("runtime_profile_id", "custom-runtime"),
        ("output_contract_id", "judge-task-result"),
        ("resource_profile_id", "unknown"),
        ("budget_profile_id", "unknown"),
        ("resource_profile_id", "workspace-test"),
        ("resource_profile_id", None),
        ("budget_profile_id", ""),
        ("resource_profile_id", ["runtime-test"]),
    ],
)
def test_rejects_unknown_mismatched_or_invalid_references(inputs, field, value):
    settings, deployment = inputs
    settings[field] = value
    with pytest.raises(ValueError):
        configuration.compile_agent_configuration(settings, deployment)


@pytest.mark.parametrize(
    "field",
    [
        "template_id",
        "runtime_profile_id",
        "output_contract_id",
        "resource_profile_id",
        "budget_profile_id",
    ],
)
def test_missing_references_never_receive_defaults(inputs, field):
    settings, deployment = inputs
    del settings[field]
    with pytest.raises(ValueError):
        configuration.compile_agent_configuration(settings, deployment)


@pytest.mark.parametrize("kind", ["resource", "budget"])
def test_duplicate_profile_ids_reject_even_when_records_differ(inputs, kind):
    settings, deployment = inputs
    if kind == "resource":
        rows = deployment["spec"]["resource_management"]["workload_profiles"]
        duplicate = {**rows[0], "max_queue_items": 101}
    else:
        rows = deployment["spec"]["agent_budget_profiles"]
        duplicate = {**rows[0], "max_tokens": 1}
    rows.append(duplicate)
    with pytest.raises(ValueError, match="Duplicate"):
        configuration.compile_agent_configuration(settings, deployment)


@pytest.mark.parametrize("selected", [True, False])
def test_contradictory_child_budgets_reject_whole_configuration(inputs, selected):
    settings, deployment = inputs
    rows = deployment["spec"]["agent_budget_profiles"]
    if not selected:
        rows.append({**rows[0], "profile_id": "unselected"})
    rows[-1].update(max_children=1, max_parallel_children=2)
    with pytest.raises(ValueError, match="Parallel children"):
        configuration.compile_agent_configuration(settings, deployment)


def test_zero_child_budget_is_valid(inputs):
    settings, deployment = inputs
    deployment["spec"]["agent_budget_profiles"][0].update(max_children=0, max_parallel_children=0)
    compiled = configuration.compile_agent_configuration(settings, deployment)
    assert compiled["budget_profile"]["max_children"] == 0
    assert compiled["budget_profile"]["max_parallel_children"] == 0


@pytest.mark.parametrize("value", [True, "10", 1.0, 1.5, -1, float("inf"), 2**53])
def test_budget_numbers_are_finite_exact_integers(inputs, value):
    settings, deployment = inputs
    deployment["spec"]["agent_budget_profiles"][0]["max_tokens"] = value
    with pytest.raises(ValueError):
        configuration.compile_agent_configuration(settings, deployment)


@pytest.mark.parametrize("nested", [True, False])
def test_resource_quantities_cannot_be_coerced_from_floats(inputs, nested):
    settings, deployment = inputs
    resource = deployment["spec"]["resource_management"]["workload_profiles"][0]
    if nested:
        resource["requests"]["runtime_pods"] = 1.0
    else:
        resource["max_queue_items"] = 100.0
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        configuration.compile_agent_configuration(settings, deployment)


@pytest.mark.parametrize(
    "case",
    ["missing_budgets", "empty_budgets", "extra_budget_field", "invalid_resource", "wrong_kind"],
)
def test_invalid_deployment_shapes_reject(inputs, case):
    settings, deployment = inputs
    spec = deployment["spec"]
    if case == "missing_budgets":
        del spec["agent_budget_profiles"]
    elif case == "empty_budgets":
        spec["agent_budget_profiles"] = []
    elif case == "extra_budget_field":
        spec["agent_budget_profiles"][0]["grant"] = True
    elif case == "invalid_resource":
        spec["resource_management"]["workload_profiles"][0]["requests"] = {}
    else:
        deployment["kind"] = "OtherConfiguration"
    with pytest.raises(ValueError):
        configuration.compile_agent_configuration(settings, deployment)


@pytest.mark.parametrize("case", ["runtime", "duplicate", "unknown", "output", "shape"])
def test_release_catalog_must_match_exact_settings(inputs, monkeypatch, tmp_path, case):
    settings, deployment = inputs
    catalog = json.loads((DATA / "agent-templates.json").read_text())
    if case == "runtime":
        catalog["runtime_profile_id"] = "other-runtime"
    elif case == "duplicate":
        catalog["templates"][-1] = copy.deepcopy(catalog["templates"][0])
    elif case == "unknown":
        catalog["templates"][0]["template_id"] = "unreleased"
    elif case == "output":
        catalog["templates"][0]["output_contract_id"] = "judge-task-result"
    else:
        catalog["templates"] = None
    (tmp_path / "agent-templates.json").write_text(json.dumps(catalog))
    monkeypatch.setattr(configuration, "DATA", tmp_path)
    with pytest.raises(ValueError, match="release catalog"):
        configuration.compile_agent_configuration(settings, deployment)
