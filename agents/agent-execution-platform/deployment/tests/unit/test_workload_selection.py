"""Pure configuration selection checks, never installed or qualified workloads."""

import copy
import dataclasses
import hashlib
import json
from pathlib import Path

import pytest
import rfc8785

from aep_deployment import selection

CONTRACTS = Path(__file__).resolve().parents[3] / "docs/contracts"
BACKENDS = {"metrics", "logs", "traces", "kafka-operator", "kafka", "grafana", "grafana-db"}
BASELINE = {
    "protected-control",
    "installation-producer",
    "foundation",
    "cnpg",
    "barman",
    "certificates",
    "app-db",
    "temporal-db",
    "app-pooler",
    "temporal",
    "temporal-bootstrap",
    "redis",
    "frontend",
    "api",
    "slack",
    "relay",
    "knowledge",
    "controller",
    "model-gateway",
    "effect-services",
    "workers",
    "runner",
    "github",
    "mcp-adapters",
    "otel-node",
    "otel-cluster",
    "otel-export",
    "lifecycle",
    "installer",
    "skills",
    "platform",
    "external",
    "memory",
    "memory-read-mcp",
    "memory-submit-mcp",
    "sandbox",
    "knowledge-read-mcp",
    "project-lifecycle",
}


def fixture(name):
    rows = json.loads((CONTRACTS / "fixtures/domain.json").read_text())["fixtures"]
    return next(row["value"] for row in rows if row["name"] == name)


@pytest.fixture
def inputs():
    profile = fixture("DeploymentProfile-valid")
    profile["spec"]["namespace_bindings"] = {
        role: "fixture-" + role for role in profile["spec"]["namespace_bindings"]
    }
    packaging = json.loads((CONTRACTS / "packaging.json").read_text())
    deployment = json.loads((CONTRACTS / "deployment.json").read_text())
    return dict(
        profile=profile,
        packaging_catalog=packaging,
        deployment_catalog=deployment,
        selected_workload_ids=[
            row["id"] for row in packaging["workloads"] if row["id"] != "cnpg-field-gap"
        ],
    )


def reject(inputs, code):
    with pytest.raises(ValueError) as failure:
        selection.select_workloads(**inputs)
    assert type(failure.value) is ValueError
    assert str(failure.value) == code


def test_protected_control_is_a_distinct_baseline_operation(inputs):
    result = selection.select_workloads(**inputs)
    assert "protected-control" in result.enabled_workload_ids
    assert "protected-control" in result.enabled_unit_ids
    assert "lifecycle" in result.enabled_workload_ids
    assert "configuration-import" in result.enabled_unit_ids


@pytest.mark.parametrize(
    "surface,field,value",
    [
        ("workload", "kind", "Deployment"),
        ("workload", "owner", "controller"),
        ("workload", "condition", "self_hosted"),
        ("workload", "runtime_profile", "service"),
        ("workload", "artifact_ids", ["image:aep-installer", "chart:aep"]),
        ("workload", "entrypoint", "other-command"),
        ("workload", "chart_id", "chart:redis"),
        ("unit", "phase", 8),
        ("unit", "phase", True),
        ("unit", "owner", "platform"),
        ("unit", "kind", "component"),
        ("unit", "namespace_role", "data"),
        ("unit", "release_profile", "central"),
        ("unit", "needs", []),
        ("unit", "needs", ["activation"]),
        ("unit", "optional_needs", ["verification"]),
        ("unit", "workload_ids", []),
        ("unit", "multiplicity", "single"),
    ],
)
@pytest.mark.parametrize("entry", ["workload", "recipe"])
def test_protected_control_catalog_boundary_reaches_both_production_selectors(
    inputs, surface, field, value, entry
):
    catalog = inputs["packaging_catalog"] if surface == "workload" else inputs["deployment_catalog"]
    row = next(
        row
        for row in catalog["workloads" if surface == "workload" else "units"]
        if row["id"] == "protected-control"
    )
    row[field] = value
    with pytest.raises(ValueError):
        if entry == "workload":
            selection.select_workloads(**inputs)
        else:
            from aep_deployment.instance_bindings import _catalogs

            _catalogs(inputs["packaging_catalog"], inputs["deployment_catalog"])


@pytest.mark.parametrize(
    "case", ["missing-toolchain", "import-needs-activation", "import-needs-control"]
)
def test_control_bootstrap_dependency_is_closed(inputs, case):
    catalog = inputs["deployment_catalog"]
    if case == "missing-toolchain":
        next(
            row
            for row in catalog["required_artifact_dependencies"]
            if row["catalog_id"] == "image:aep-backend"
        )["requires"].remove("tool:aep-installer-toolchain")
    else:
        next(row for row in catalog["units"] if row["id"] == "configuration-import")["needs"] = [
            "activation" if case.endswith("activation") else "protected-control"
        ]
    with pytest.raises(ValueError):
        selection.select_workloads(**inputs)


def self_hosted(inputs):
    spec = inputs["profile"]["spec"]
    spec["observability"].update(
        mode="self_hosted",
        self_hosted_bundle={
            "profile_id": "vm-loki-tempo-grafana-ha",
            "target_cluster_binding_id": "bundle-cluster",
            "object_storage_binding_id": "bundle-storage",
            "release_profile_id": "bundle-release",
            "failure_domain_profile_id": "bundle-domains",
            "retention_days": {"metrics": 30, "logs": 14, "traces": 7},
            "kafka_retention_hours": 24,
            "rpo_seconds": 60,
            "rto_seconds": 300,
        },
    )
    spec["installation"]["operators"].append(
        {
            "unit_id": "kafka-operator",
            "mode": "reuse",
            "namespace": "kafka-system",
            "release_name": "strimzi",
            "owner_id": "platform-owner",
            "watch_namespace_refs": ["observability"],
        }
    )


def diagnostic(inputs, server):
    spec = inputs["profile"]["spec"]
    binding = copy.deepcopy(spec["services"][0])
    binding.update(binding_id=server + "-target", endpoint="https://diagnostic.example.invalid")
    spec["services"].append(binding)
    integration = fixture("IntegrationProfile-valid")
    integration.update(
        profile_id=server + "-diagnostic",
        binding_id=binding["binding_id"],
        mcp_server_id=server,
        allowed_read_tools=["read"],
        writer_route_id=None,
        telemetry_query_policy={
            "source_ids": ["target"],
            "signals": ["metrics"],
            "datasource_uids": ["target-metrics"],
            "query_profile_id": "bounded-read",
            "selector_policy_id": "target-only",
            "max_window_seconds": 60,
            "max_series": 100,
            "max_result_bytes": 1000,
            "max_scanned_bytes": 1000,
            "max_query_cost_units": 1,
            "min_step_seconds": 10,
            "max_concurrency": 1,
            "deadline_seconds": 10,
            "fallback": "none",
        },
    )
    spec["integration_profiles"].append(integration)
    return integration, binding


def site(inputs, *, cluster="remote-cluster", namespace="site"):
    installation = inputs["profile"]["spec"]["installation"]
    installation["enabled_optional_workload_ids"] = ["site-gateway", "site-connector"]
    binding = dict(
        site_binding_id="site-one",
        cluster_binding=cluster,
        namespace=namespace,
        release_name="connector",
    )
    installation["kubernetes_sites"] = [binding]
    return binding


def managed_grafana(inputs):
    spec = inputs["profile"]["spec"]
    identity = copy.deepcopy(spec["services"][0])
    identity.update(binding_id="grafana-provisioning", endpoint="https://grafana.example.invalid")
    spec["services"].append(identity)
    binding = {
        "binding_id": "grafana-assets",
        "mode": "managed",
        "organization_id": "product",
        "folder_uid": "owned-folder",
        "dashboard_uids": ["owned-dashboard"],
        "query_binding_ids": ["metrics-read", "logs-read", "traces-read"],
        "provisioning_service_binding_id": identity["binding_id"],
        "alert_evaluator": "grafana",
        "notification_policy_id": "owned-alerts",
    }
    spec["observability"]["grafana_bindings"] = [binding]
    spec["installation"]["enabled_optional_workload_ids"] = ["observability-resources"]
    return binding


def test_external_baseline_is_detached_deterministic_and_not_inventory_enablement(inputs):
    before = copy.deepcopy(inputs)
    result = selection.select_workloads(**inputs)
    assert inputs == before
    assert set(result.enabled_workload_ids) == BASELINE
    assert set(result.enabled_unit_ids) == {
        "protected-control",
        "delivery-bootstrap",
        "installation-reservation",
        "platform",
        "installer",
        "foundation",
        "bootstrap-pull-credentials",
        "certificates",
        "cnpg",
        "barman",
        "credentials",
        "app-db",
        "temporal-db",
        "redis",
        "otel-node",
        "otel-cluster",
        "otel-export",
        "application-schema",
        "knowledge-schema",
        "memory-schema",
        "temporal-schema",
        "temporal",
        "temporal-bootstrap",
        "core",
        "integrations",
        "configuration-import",
        "workers",
        "runtime-content",
        "verification",
        "activation",
    }
    assert result.enabled_workload_ids == tuple(sorted(result.enabled_workload_ids))
    assert result.enabled_unit_ids == tuple(sorted(result.enabled_unit_ids))
    assert result.scope == "local-workload-selection" and result.qualified_for_runtime is False
    for argument, field in [
        ("profile", "profile_sha256"),
        ("packaging_catalog", "packaging_catalog_sha256"),
        ("deployment_catalog", "deployment_catalog_sha256"),
        ("selected_workload_ids", "declared_workload_ids_sha256"),
    ]:
        assert getattr(result, field) == hashlib.sha256(rfc8785.dumps(inputs[argument])).hexdigest()
    assert selection.select_workloads(**inputs) == result
    inputs["selected_workload_ids"].clear()
    inputs["profile"]["spec"]["namespace_bindings"]["control"] = "changed"
    assert set(result.enabled_workload_ids) == BASELINE
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.qualified_for_runtime = True


def test_normative_missing_observability_mode_defaults_to_external(inputs):
    del inputs["profile"]["spec"]["observability"]["mode"]
    assert set(selection.select_workloads(**inputs).enabled_workload_ids) == BASELINE


def test_input_object_order_does_not_change_selection_or_canonical_hashes(inputs):
    expected = selection.select_workloads(**inputs)
    for key in ("profile", "packaging_catalog", "deployment_catalog"):
        inputs[key] = dict(reversed(list(inputs[key].items())))
    assert selection.select_workloads(**inputs) == expected


def test_selector_reads_only_installed_schema_resources(inputs, monkeypatch):
    read = Path.read_text
    observed = set()

    def schema_read(path, *args, **kwargs):
        assert path.parent == selection.DATA
        assert path.name in {
            "domain.schema.json",
            "packaging.schema.json",
            "deployment.schema.json",
        }
        observed.add(path.name)
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", schema_read)
    selection.select_workloads(**inputs)
    assert observed == {"domain.schema.json", "packaging.schema.json", "deployment.schema.json"}


def test_self_hosted_selects_entire_bundle_and_remains_unqualified(inputs):
    self_hosted(inputs)
    result = selection.select_workloads(**inputs)
    assert set(result.enabled_workload_ids) == BASELINE | BACKENDS
    assert set(result.enabled_unit_ids) >= BACKENDS
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("missing", sorted(BACKENDS))
def test_self_hosted_cannot_accept_partial_release_bundle(inputs, missing):
    self_hosted(inputs)
    inputs["selected_workload_ids"].remove(missing)
    reject(inputs, "selection_inventory")


@pytest.mark.parametrize(
    "servers", [("grafana",), ("victoriametrics",), ("grafana", "victoriametrics")]
)
def test_diagnostics_derive_independently_from_exact_configured_targets(inputs, servers):
    for server in servers:
        diagnostic(inputs, server)
    assert inputs["profile"]["spec"]["installation"]["enabled_optional_workload_ids"] == []
    result = selection.select_workloads(**inputs)
    expected = {server + "-mcp" for server in servers}
    assert set(result.enabled_workload_ids) == BASELINE | expected
    assert expected <= set(result.enabled_unit_ids)


@pytest.mark.parametrize("server", ["grafana", "victoriametrics"])
@pytest.mark.parametrize("missing", ["binding", "policy", "kind", "inventory"])
def test_diagnostic_requires_declared_target_policy_and_available_workload(inputs, server, missing):
    integration, binding = diagnostic(inputs, server)
    if missing == "binding":
        integration["binding_id"] = "absent"
    elif missing == "policy":
        del integration["telemetry_query_policy"]
    elif missing == "kind":
        binding["kind"] = "mcp"
    else:
        inputs["selected_workload_ids"].remove(server + "-mcp")
    reject(
        inputs, "selection_inventory" if missing == "inventory" else "selection_diagnostic_target"
    )


@pytest.mark.parametrize("workload", ["grafana-mcp", "victoriametrics-mcp"])
def test_authored_diagnostic_without_target_rejects(inputs, workload):
    inputs["profile"]["spec"]["installation"]["enabled_optional_workload_ids"] = [workload]
    reject(inputs, "selection_diagnostic_target")


def test_product_telemetry_and_unrelated_server_names_do_not_derive_diagnostics(inputs):
    integration, _ = diagnostic(inputs, "grafana-looks-similar")
    integration["profile_id"] = "grafana"
    spec = inputs["profile"]["spec"]
    spec["observability"]["query_bindings"][0]["query_dialect"] = "metricsql"
    spec["observability"]["query_bindings"][0]["backend_profile_id"] = "victoriametrics"
    assert set(selection.select_workloads(**inputs).enabled_workload_ids) == BASELINE


@pytest.mark.parametrize("only", ["temporal-ui", "codec-decoder"])
def test_temporal_optional_workloads_require_each_other(inputs, only):
    optional = inputs["profile"]["spec"]["installation"]["enabled_optional_workload_ids"]
    optional.append(only)
    reject(inputs, "selection_partner")
    optional[:] = ["temporal-ui", "codec-decoder"]
    assert set(selection.select_workloads(**inputs).enabled_workload_ids) == BASELINE | set(
        optional
    )


def test_site_pair_requires_explicit_targets_and_targets_require_pair(inputs):
    binding = site(inputs)
    result = selection.select_workloads(**inputs)
    assert {"site-gateway", "site-connector"} <= set(result.enabled_workload_ids)
    installation = inputs["profile"]["spec"]["installation"]
    installation["kubernetes_sites"] = []
    reject(inputs, "selection_site")
    installation["kubernetes_sites"] = [binding]
    installation["enabled_optional_workload_ids"] = []
    reject(inputs, "selection_site")


@pytest.mark.parametrize("only", ["site-gateway", "site-connector"])
def test_site_pair_cannot_be_partial(inputs, only):
    site(inputs)
    inputs["profile"]["spec"]["installation"]["enabled_optional_workload_ids"] = [only]
    reject(inputs, "selection_partner")


def test_site_multiplicity_is_not_collapsed_into_a_false_full_plan(inputs):
    binding = site(inputs)
    other = {**binding, "site_binding_id": "site-two", "cluster_binding": "another-cluster"}
    inputs["profile"]["spec"]["installation"]["kubernetes_sites"].append(other)
    result = selection.select_workloads(**inputs)
    assert result.enabled_unit_ids.count("site-connector") == 1
    assert result.qualified_for_runtime is False


def test_site_release_coordinates_must_be_distinct(inputs):
    binding = site(inputs)
    inputs["profile"]["spec"]["installation"]["kubernetes_sites"].append(
        {**binding, "site_binding_id": "other"}
    )
    reject(inputs, "selection_namespace")


@pytest.mark.parametrize("owner", ["operator", "site"])
@pytest.mark.parametrize("field", ["namespace", "release_name"])
def test_operator_and_site_coordinates_reject_trailing_newline(inputs, owner, field):
    if owner == "operator":
        for binding in inputs["profile"]["spec"]["installation"]["operators"]:
            binding[field] += "\n"
    else:
        binding = site(inputs)
        binding[field] += "\n"
    reject(inputs, "selection_namespace")


@pytest.mark.parametrize("operator", ["cnpg", "barman", "certificates", "kafka-operator"])
def test_required_operator_binding_is_explicit(inputs, operator):
    if operator == "kafka-operator":
        self_hosted(inputs)
    operators = inputs["profile"]["spec"]["installation"]["operators"]
    operators[:] = [row for row in operators if row["unit_id"] != operator]
    reject(inputs, "selection_operator")


def test_operator_reuse_preserves_selection_without_discovery(inputs):
    before = selection.select_workloads(**inputs)
    for operator in inputs["profile"]["spec"]["installation"]["operators"]:
        operator["mode"] = "reuse"
    after = selection.select_workloads(**inputs)
    assert after.enabled_unit_ids == before.enabled_unit_ids
    assert after.profile_sha256 != before.profile_sha256


def test_external_mode_rejects_unused_kafka_operator_install_or_reuse(inputs):
    self_hosted(inputs)
    observability = inputs["profile"]["spec"]["observability"]
    observability["mode"] = "external"
    del observability["self_hosted_bundle"]
    reject(inputs, "selection_operator")


@pytest.mark.parametrize("operator", ["cnpg", "barman"])
@pytest.mark.parametrize("hosted", [False, True])
def test_database_operators_must_watch_both_database_roles(inputs, operator, hosted):
    if hosted:
        self_hosted(inputs)
    binding = next(
        row
        for row in inputs["profile"]["spec"]["installation"]["operators"]
        if row["unit_id"] == operator
    )
    binding["watch_namespace_refs"].remove("temporal")
    reject(inputs, "selection_operator_watch")


@pytest.mark.parametrize("operator", ["cnpg", "barman"])
def test_database_operators_must_watch_self_hosted_observability(inputs, operator):
    self_hosted(inputs)
    binding = next(
        row
        for row in inputs["profile"]["spec"]["installation"]["operators"]
        if row["unit_id"] == operator
    )
    binding["watch_namespace_refs"].remove("observability")
    reject(inputs, "selection_operator_watch")


def test_external_database_watch_scope_can_omit_observability_and_include_other_static_roles(
    inputs,
):
    for binding in inputs["profile"]["spec"]["installation"]["operators"]:
        if binding["unit_id"] in {"cnpg", "barman"}:
            binding["watch_namespace_refs"] = ["data", "temporal", "control"]
    selection.select_workloads(**inputs)


def test_barman_residence_is_cnpg_namespace_not_watched_database_namespace(inputs):
    spec = inputs["profile"]["spec"]
    operators = {row["unit_id"]: row for row in spec["installation"]["operators"]}
    operators["barman"]["namespace"] = spec["namespace_bindings"]["data"]
    reject(inputs, "selection_operator_namespace")


def test_operator_watch_reference_cannot_be_an_invented_or_residence_namespace(inputs):
    operators = inputs["profile"]["spec"]["installation"]["operators"]
    operators[0]["watch_namespace_refs"] = [operators[0]["namespace"]]
    reject(inputs, "selection_namespace")


@pytest.mark.parametrize("namespace", ["Upper", "has_underscore", "x" * 64, "two/names", "-bad"])
def test_static_namespaces_are_kubernetes_namespace_names(inputs, namespace):
    inputs["profile"]["spec"]["namespace_bindings"]["control"] = namespace
    reject(inputs, "selection_namespace")


@pytest.mark.parametrize("suffix", ["", "-one"])
@pytest.mark.parametrize("owner", ["static", "operator", "local-site", "remote-site"])
def test_project_execution_namespace_range_is_cluster_scoped(inputs, suffix, owner):
    spec = inputs["profile"]["spec"]
    namespace = spec["project_execution"]["namespace_prefix"] + suffix
    if owner == "static":
        spec["namespace_bindings"]["control"] = namespace
    elif owner == "operator":
        spec["installation"]["operators"][0]["namespace"] = namespace
    else:
        site(
            inputs,
            cluster=spec["cluster_binding"] if owner == "local-site" else "remote",
            namespace=namespace,
        )
    if owner == "remote-site":
        selection.select_workloads(**inputs)
    else:
        reject(inputs, "selection_namespace")


def test_static_namespace_aliases_remain_forbidden_by_foundation(inputs):
    namespaces = inputs["profile"]["spec"]["namespace_bindings"]
    namespaces["data"] = namespaces["control"]
    reject(inputs, "selection_profile")


def test_project_prefix_must_match_exactly_before_namespace_reservation(inputs):
    spec = inputs["profile"]["spec"]
    spec["namespace_bindings"]["control"] = spec["project_execution"]["namespace_prefix"] + "-one"
    spec["project_execution"]["namespace_prefix"] += "\n"
    reject(inputs, "selection_namespace")


@pytest.mark.parametrize("case", ["missing", "boolean", "requests-over-limit"])
def test_selection_requires_the_same_explicit_namespace_allocations(inputs, case):
    spec = inputs["profile"]["spec"]
    if case == "missing":
        del spec["namespace_quotas"]
    elif case == "boolean":
        spec["namespace_quotas"]["data"]["job_objects"] = True
    else:
        spec["namespace_quotas"]["data"]["requests"]["cpu_millicores"] = (
            spec["namespace_quotas"]["data"]["limits"]["cpu_millicores"] + 1
        )
    reject(inputs, "selection_profile")


def test_namespace_allocation_changes_selection_identity_not_selected_workloads(inputs):
    before = selection.select_workloads(**inputs)
    inputs["profile"]["spec"]["namespace_quotas"]["data"]["requested_storage_bytes"] += 1
    after = selection.select_workloads(**inputs)
    assert after.profile_sha256 != before.profile_sha256
    assert after.enabled_workload_ids == before.enabled_workload_ids
    assert after.enabled_unit_ids == before.enabled_unit_ids
    assert after.qualified_for_runtime is False


def test_managed_grafana_requires_explicit_workload_identity_and_owned_inventory(inputs):
    managed_grafana(inputs)
    result = selection.select_workloads(**inputs)
    assert "observability-resources" in result.enabled_workload_ids
    assert "observability-provisioning" in result.enabled_unit_ids
    assert "grafana-mcp" not in result.enabled_workload_ids


@pytest.mark.parametrize("missing", ["selection", "identity", "query", "inventory"])
def test_managed_grafana_contradictions_reject(inputs, missing):
    binding = managed_grafana(inputs)
    if missing == "selection":
        inputs["profile"]["spec"]["installation"]["enabled_optional_workload_ids"] = []
    elif missing == "identity":
        binding["provisioning_service_binding_id"] = "absent"
    elif missing == "query":
        binding["query_binding_ids"][0] = "absent"
    else:
        binding["dashboard_uids"] = []
    reject(inputs, "selection_profile" if missing == "inventory" else "selection_provisioning")


@pytest.mark.parametrize("catalog", ["packaging_catalog", "deployment_catalog"])
def test_complete_catalog_schemas_reject_unconsumed_unknown_fields(inputs, catalog):
    inputs[catalog]["untrusted-content-must-not-appear-in-error"] = "marker"
    reject(inputs, "selection_catalog")


@pytest.mark.parametrize("kind", ["workload", "unit", "operator", "service", "integration", "site"])
def test_ambiguous_identifier_duplicates_reject(inputs, kind):
    spec = inputs["profile"]["spec"]
    if kind == "workload":
        rows, change = inputs["packaging_catalog"]["workloads"], {"entrypoint": "different"}
    elif kind == "unit":
        rows, change = inputs["deployment_catalog"]["units"], {"phase": 1}
    elif kind == "operator":
        rows, change = spec["installation"]["operators"], {"owner_id": "different"}
    elif kind == "service":
        rows, change = spec["services"], {"endpoint": "https://other.example.invalid"}
    elif kind == "integration":
        diagnostic(inputs, "grafana")
        rows, change = spec["integration_profiles"], {"protocol_revision": "different"}
    else:
        site(inputs)
        rows, change = spec["installation"]["kubernetes_sites"], {"release_name": "different"}
    rows.append({**rows[0], **change})
    reject(inputs, "selection_duplicate")


@pytest.mark.parametrize(
    "case",
    [
        "unknown-workload",
        "coverage-gap",
        "excluded-overlap",
        "unknown-unit",
        "disabled-dependency",
        "cycle",
    ],
)
def test_catalog_reference_and_enabled_unit_graph_closure(inputs, case):
    deployment = inputs["deployment_catalog"]
    units = {row["id"]: row for row in deployment["units"]}
    if case == "unknown-workload":
        units["core"]["workload_ids"].append("absent")
    elif case == "coverage-gap":
        units["core"]["workload_ids"].remove("api")
    elif case == "excluded-overlap":
        deployment["excluded_workload_ids"].append("api")
    elif case == "unknown-unit":
        units["core"]["needs"].append("absent")
    elif case == "disabled-dependency":
        units["core"]["needs"].append("grafana")
    else:
        units["platform"]["needs"].append("foundation")
    reject(
        inputs,
        "selection_unit_cycle"
        if case == "cycle"
        else "selection_unit_dependency"
        if case == "disabled-dependency"
        else "selection_catalog_reference",
    )


@pytest.mark.parametrize("case", ["missing-baseline", "unknown", "excluded", "duplicate", "empty"])
def test_release_declaration_never_grants_unknown_or_missing_workloads(inputs, case):
    ids = inputs["selected_workload_ids"]
    if case == "missing-baseline":
        ids.remove("api")
    elif case == "unknown":
        ids.append("not-a-workload")
    elif case == "excluded":
        ids.append("cnpg-field-gap")
    elif case == "duplicate":
        ids.append(ids[0])
    else:
        ids.clear()
    reject(inputs, "selection_inventory")


def test_profile_validation_and_no_caller_authority_flag(inputs):
    with pytest.raises(TypeError):
        selection.select_workloads(**inputs, verified=True)
    inputs["profile"]["spec"]["enabled_workload_ids"] = ["api"]
    reject(inputs, "selection_profile")


@pytest.mark.parametrize("name", ["packaging", "deployment"])
def test_installed_catalog_schema_is_exact_canonical_copy_without_reference_expansion(name):
    content = (selection.DATA / (name + ".schema.json")).read_bytes()
    assert content == (CONTRACTS / "schemas" / (name + ".schema.json")).read_bytes()
    assert b'"$ref"' not in content
