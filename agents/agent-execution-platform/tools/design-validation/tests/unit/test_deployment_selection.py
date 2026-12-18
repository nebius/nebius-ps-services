"""Independent design-predicate controls for configured diagnostic targets."""

import copy
import hashlib
import json
from pathlib import Path

import aep_deployment.plan as plan_owner
import pytest

import aep_design_validation.predicates.deployment_validation as design_predicates
from aep_design_validation.predicates.deployment_fixture_support import synthetic_context
from aep_design_validation.predicates.deployment_validation import plan_errors

CONTRACTS = Path(__file__).resolve().parents[4] / "docs/contracts"


@pytest.fixture(scope="module")
def documents():
    def load(name):
        return json.loads((CONTRACTS / name).read_text())

    return {
        "packaging": load("packaging.json"),
        "catalog": load("deployment.json"),
        "base_manifest": load("fixtures/packaging.json")["base"]["manifest"],
        "catalog_digest": hashlib.sha256((CONTRACTS / "deployment.json").read_bytes()).hexdigest(),
        "profile": next(
            row["value"]
            for row in load("fixtures/domain.json")["fixtures"]
            if row["name"] == "DeploymentProfile-valid"
        ),
    }


def context(documents, mode="external"):
    return synthetic_context(**documents, mode=mode)


def codes(documents, value):
    return plan_errors(
        value["plan"],
        documents["catalog"],
        documents["packaging"],
        value["manifests"],
        value["selection"],
        value["observed_resources"],
    )


def add_target(documents, value, server, *, enable=True):
    template = context(documents, "optional")
    integration = next(
        row
        for row in template["selection"]["integration_profiles"]
        if row["mcp_server_id"] == server
    )
    binding = next(
        row
        for row in template["selection"]["services"]
        if row["binding_id"] == integration["binding_id"]
    )
    value["selection"]["integration_profiles"].append(integration)
    value["selection"]["services"].append(binding)
    if enable:
        workload = server + "-mcp"
        value["plan"]["enabled_workload_ids"].append(workload)
        value["plan"]["steps"].append(
            next(row for row in template["plan"]["steps"] if row["unit_id"] == workload)
        )
        value["plan"]["releases"].append(
            next(
                row
                for row in template["plan"]["releases"]
                if row["release_instance_id"] == workload
            )
        )
        value["selection"]["release_owners"][workload] = template["selection"]["release_owners"][
            workload
        ]
        units = {row["id"]: row for row in documents["catalog"]["units"]}
        for instance in value["plan"]["steps"]:
            if workload in units[instance["unit_id"]]["optional_needs"]:
                instance["needs"].append(workload)
                release = next(
                    (
                        row
                        for row in value["plan"]["releases"]
                        if row["release_instance_id"] == instance["release_instance_id"]
                    ),
                    None,
                )
                if release and release["profile"] != "central":
                    dependency = dict(
                        kind="postcondition",
                        step_id=workload,
                        postcondition_id=units[workload]["postconditions"][0],
                    )
                    if dependency not in release["delivery_needs"]:
                        release["delivery_needs"].append(dependency)
    return integration, binding


@pytest.mark.parametrize("mode", ["external", "self_hosted"])
@pytest.mark.parametrize(
    "servers", [("grafana",), ("victoriametrics",), ("grafana", "victoriametrics")]
)
def test_actual_targets_derive_diagnostics_independently_of_backend_and_optional_ids(
    documents, mode, servers
):
    value = context(documents, mode)
    for server in servers:
        add_target(documents, value, server)
    assert value["selection"]["installation"]["enabled_optional_workload_ids"] == []
    before = copy.deepcopy(value)
    assert codes(documents, value) == []
    assert value == before


@pytest.mark.parametrize("server", ["grafana", "victoriametrics"])
def test_configured_target_cannot_be_omitted_from_plan(documents, server):
    value = context(documents)
    add_target(documents, value, server, enable=False)
    assert codes(documents, value) == ["DEP_SELECTION_MISMATCH"]


@pytest.mark.parametrize("mode", ["external", "self_hosted"])
def test_product_observability_does_not_imply_a_diagnostic_target(documents, mode):
    value = context(documents, mode)
    assert value["selection"]["services"]
    assert value["selection"]["integration_profiles"] == []
    value["selection"]["observability"] = {
        "query_bindings": [{"backend_profile_id": "victoriametrics"}],
        "grafana_bindings": [{"binding_id": "grafana"}],
    }
    assert codes(documents, value) == []


def test_authored_optional_diagnostics_require_declared_targets(documents):
    value = context(documents, "optional")
    value["selection"]["integration_profiles"] = []
    assert codes(documents, value) == ["DEP_SELECTION_MISMATCH"]


@pytest.mark.parametrize("server", ["grafana", "victoriametrics"])
@pytest.mark.parametrize("invalid", ["missing-binding", "wrong-kind", "missing-policy"])
def test_invalid_diagnostic_target_is_not_admitted_by_optional_selection(
    documents, server, invalid
):
    value = context(documents, "optional")
    integration = next(
        row for row in value["selection"]["integration_profiles"] if row["mcp_server_id"] == server
    )
    binding = next(
        row
        for row in value["selection"]["services"]
        if row["binding_id"] == integration["binding_id"]
    )
    if invalid == "missing-binding":
        integration["binding_id"] = "absent-target"
    elif invalid == "wrong-kind":
        binding["kind"] = "mcp"
    else:
        del integration["telemetry_query_policy"]
    assert codes(documents, value) == ["DEP_SELECTION_MISMATCH"]


def test_exact_server_id_is_required_without_name_or_endpoint_guessing(documents):
    value = context(documents)
    integration, binding = add_target(documents, value, "grafana", enable=False)
    integration["mcp_server_id"] = "grafana-lookalike"
    integration["profile_id"] = "grafana"
    binding["endpoint"] = "https://grafana.example.invalid"
    assert codes(documents, value) == []


@pytest.mark.parametrize("field", ["services", "integration_profiles"])
def test_ambiguous_target_identifiers_reject(documents, field):
    value = context(documents, "optional")
    value["selection"][field].append(copy.deepcopy(value["selection"][field][-1]))
    assert codes(documents, value) == ["DEP_SELECTION_MISMATCH"]


def test_fixture_projection_retains_actual_profile_targets_without_mutation(documents):
    inputs = copy.deepcopy(documents)
    template = context(inputs, "optional")["selection"]
    inputs["profile"]["spec"]["services"] = template["services"]
    inputs["profile"]["spec"]["integration_profiles"] = template["integration_profiles"]
    before = copy.deepcopy(inputs["profile"])
    value = context(inputs)
    assert inputs["profile"] == before
    assert value["selection"]["services"] == before["spec"]["services"]
    assert value["selection"]["integration_profiles"] == before["spec"]["integration_profiles"]
    value["selection"]["integration_profiles"].clear()
    assert inputs["profile"] == before


def test_design_validation_uses_the_installed_complete_plan_owner_directly():
    assert design_predicates.plan_errors is plan_owner.plan_errors
    assert design_predicates.graph_errors is plan_owner.graph_errors
    assert design_predicates.upgrade_errors is plan_owner.upgrade_errors
    assert design_predicates.resource_key is plan_owner.resource_key
    assert (
        design_predicates.protected_control_deployment_errors
        is plan_owner.protected_control_deployment_errors
    )


def test_packaging_and_deployment_use_captured_control_predicates():
    from aep_design_validation.predicates import packaging_validation

    assert (
        packaging_validation.protected_control_packaging_errors
        is plan_owner.protected_control_packaging_errors
    )


@pytest.mark.parametrize("mode", ["external", "self_hosted", "optional"])
def test_complete_synthetic_control_plan_preserves_ordinary_lifecycle(documents, mode):
    value = context(documents, mode)
    assert codes(documents, value) == []
    steps = {row["unit_id"]: row for row in value["plan"]["steps"]}
    assert steps["protected-control"]["needs"] == ["configuration-import"]
    assert steps["protected-control"]["phase"] == 9
    assert steps["configuration-import"]["phase"] == 7
    assert steps["configuration-import"]["workload_ids"] == ["lifecycle"]
    assert steps["activation"]["needs"] == ["verification"]


@pytest.mark.parametrize(
    "case", ["phase", "owner", "image", "chart", "missing-import", "activation-cycle"]
)
def test_complete_plan_refuses_wrong_control_joins(documents, case):
    value = context(documents)
    step = next(row for row in value["plan"]["steps"] if row["unit_id"] == "protected-control")
    release = next(
        row
        for row in value["plan"]["releases"]
        if row["release_instance_id"] == step["release_instance_id"]
    )
    if case == "phase":
        step["phase"] = 8
    elif case == "owner":
        release["owner_id"] = "another-owner"
    elif case == "image":
        release["artifact_bindings"]["image:aep-backend"] = "image:aep-installer"
    elif case == "chart":
        release["chart_id"] = "chart:redis"
    elif case == "missing-import":
        step["needs"] = []
    else:
        step["needs"] = ["activation"]
        next(row for row in value["plan"]["steps"] if row["unit_id"] == "activation")[
            "needs"
        ].append(step["step_id"])
    assert codes(documents, value)


@pytest.mark.parametrize("suite", ["packaging", "deployment"])
def test_registered_catalog_and_plan_fixture_suites(suite):
    from aep_design_validation.predicates.packaging_validation import validate_packaging

    def load(name):
        return json.loads((CONTRACTS / name).read_bytes())

    failures = []

    def check(ok, message):
        if not ok:
            failures.append(message)

    domain = load("schemas/domain.schema.json")
    if suite == "packaging":
        validate_packaging(
            CONTRACTS,
            domain,
            load("components.json")["components"],
            {row["id"] for row in load("acceptance.json")["tests"]},
            check,
        )
    else:
        design_predicates.validate_deployment(CONTRACTS, domain, check)
    assert failures == []


def test_control_mutations_are_explicitly_registered():
    root = CONTRACTS.parents[1]
    registry = json.loads(
        (
            root / "tools/design-validation/src/aep_design_validation/fixture-registry.json"
        ).read_bytes()
    )
    for name, families in (("packaging", ("cases",)), ("deployment", ("cases", "catalog_cases"))):
        path = "docs/contracts/fixtures/" + name + ".json"
        document = json.loads((root / path).read_bytes())
        for family in families:
            names = [row["name"] for row in document[family]]
            assert names == registry["files"][path]["/" + family]["case_ids"]
            assert len(names) == len(set(names))
            assert any(name.startswith("protected-control") for name in names)


def test_upstream_recipe_cannot_claim_product_chart(documents):
    catalog, packaging = copy.deepcopy(documents["catalog"]), copy.deepcopy(documents["packaging"])
    unit = next(row for row in catalog["units"] if row["id"] == "core")
    unit.update(kind="release", release_profile="upstream")
    assert "DEP_CHART_OWNER" in design_predicates.catalog_errors(catalog, packaging)


@pytest.mark.parametrize("case", ["unpaired", "unsupported", "duplicate"])
def test_catalog_shared_placement_grants_are_closed(documents, case):
    catalog = copy.deepcopy(documents["catalog"])
    unit = next(row for row in catalog["units"] if row["id"] == "foundation")
    if case == "unpaired":
        unit["shared_namespace_refs"] = []
    elif case == "unsupported":
        unit["shared_resource_gvks"][0]["kind"] = "Secret"
    else:
        unit["shared_resource_gvks"].append(copy.deepcopy(unit["shared_resource_gvks"][0]))
    assert "DEP_RESOURCE_SHARING" in design_predicates.catalog_errors(
        catalog, documents["packaging"]
    )
