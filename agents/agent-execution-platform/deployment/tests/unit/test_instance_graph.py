"""Whole candidate graph fixtures remain unsigned and structurally scoped."""

import copy
import hashlib
import importlib
import json
from pathlib import Path

import pytest

from aep_deployment.instance_bindings import compile_selection

ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "docs/contracts"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def fixture(*, sites=False, self_hosted=False, optional=False):
    values = {
        row["name"]: row["value"]
        for row in json.loads((CONTRACTS / "fixtures/domain.json").read_text())["fixtures"]
    }
    profile = values["DeploymentProfile-valid"]
    spec = profile["spec"]
    spec["namespace_bindings"] = {key: "fixture-" + key for key in spec["namespace_bindings"]}
    packaging = (CONTRACTS / "packaging.json").read_bytes()
    deployment = (CONTRACTS / "deployment.json").read_bytes()
    manifest = json.loads(
        (ROOT / "deployment/tests/fixtures/slice008/crypto/original-manifest.json").read_bytes()
    )
    manifest.update(
        packaging_catalog_digest=digest(packaging),
        deployment_catalog_digest=digest(deployment),
        configuration_schema_digest=digest((CONTRACTS / "schemas/domain.schema.json").read_bytes()),
    )
    if sites:
        spec["installation"]["enabled_optional_workload_ids"] = ["site-gateway", "site-connector"]
        spec["installation"]["kubernetes_sites"] = [
            dict(
                site_binding_id="site-" + str(index),
                cluster_binding="remote-" + str(index),
                namespace="connector",
                release_name="connector",
            )
            for index in (1, 2)
        ]
    workloads = json.loads(packaging)["workloads"]
    if optional:
        from tests.unit.test_workload_selection import diagnostic

        for server in ("grafana", "victoriametrics"):
            diagnostic({"profile": profile}, server)
        spec["installation"]["enabled_optional_workload_ids"].extend(
            row["id"]
            for row in workloads
            if row["condition"] not in {"baseline", "self_hosted", "cnpg_field_gap", "sites"}
        )
    if self_hosted:
        spec["observability"].update(
            mode="self_hosted",
            self_hosted_bundle=dict(
                profile_id="vm-loki-tempo-grafana-ha",
                target_cluster_binding_id="cluster",
                object_storage_binding_id="storage",
                release_profile_id="release",
                failure_domain_profile_id="domains",
                retention_days=dict(metrics=30, logs=14, traces=7),
                kafka_retention_hours=24,
                rpo_seconds=0,
                rto_seconds=60,
            ),
        )
        spec["installation"]["operators"].append(
            dict(
                unit_id="kafka-operator",
                mode="reuse",
                namespace="kafka-system",
                release_name="kafka",
                owner_id="platform",
                watch_namespace_refs=["observability"],
            )
        )
    manifest["selected_workload_ids"] = sorted(
        {
            row["id"]
            for row in workloads
            if row["condition"] == "baseline" or self_hosted and row["condition"] == "self_hosted"
        }
        | set(spec["installation"]["enabled_optional_workload_ids"])
    )
    raw_manifest = json.dumps(manifest).encode()
    spec["release_manifest_digest"] = digest(raw_manifest)
    request = dict(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging,
        deployment_catalog_bytes=deployment,
    )
    selected = compile_selection(**request)
    instances, values_by_instance = [], {}
    for recipe in selected.recipes:
        unit = recipe["id"]
        bindings = {}
        for family in {
            family
            for workload in workloads
            if workload["id"] in recipe["workload_ids"]
            for family in workload["artifact_ids"]
        }:
            candidates = [
                row["artifact_id"] for row in manifest["artifacts"] if row["catalog_id"] == family
            ]
            assert len(candidates) == 1, family
            bindings[family] = candidates[0]
        targets = spec["installation"]["kubernetes_sites"] if unit == "site-connector" else [None]
        for target in targets:
            key = unit + (":" + target["site_binding_id"] if target else "")
            helm = recipe["kind"] in {"release", "job"}
            content = b"replicaCount: 2\n" if helm else None
            instance = dict(
                instance_id=key,
                unit_id=unit,
                mode="install" if helm or recipe["kind"] == "credential" else "reference",
                cluster_binding=spec["cluster_binding"],
                namespace=spec["namespace_bindings"].get(recipe["namespace_role"], ""),
                release_name=unit if helm else "",
                owner_id=profile["metadata"]["owner"],
                ownership_evidence_ref=None,
                release_manifest_digest=digest(raw_manifest),
                configuration_digest=spec["configuration_digest"],
                artifact_bindings=bindings,
                values_digest=digest(content) if content else None,
                needs=[],
                postcondition_ids=list(recipe["postconditions"]),
                site_binding_id=None,
                build_id="candidate-build" if unit == "workers" else None,
            )
            if recipe["owner"] == "platform":
                operator = next(
                    row for row in spec["installation"]["operators"] if row["unit_id"] == unit
                )
                instance.update(
                    {
                        key: operator[key]
                        for key in ("mode", "namespace", "release_name", "owner_id")
                    }
                )
                if instance["mode"] == "reuse":
                    instance["ownership_evidence_ref"] = "explicit-owner-evidence"
            if target:
                instance.update(target)
            instances.append(instance)
            values_by_instance[key] = content
    request.update(instances=instances, values_by_instance=values_by_instance)
    expand_dependencies(request)
    return request


def expand_dependencies(request):
    recipes = json.loads(request["deployment_catalog_bytes"])["units"]
    instances = request["instances"]
    active = {row["unit_id"] for row in instances}
    for instance in instances:
        recipe = next(row for row in recipes if row["id"] == instance["unit_id"])
        units = set(recipe["needs"]) | (set(recipe["optional_needs"]) & active)
        instance["needs"] = sorted(
            row["instance_id"] for row in instances if row["unit_id"] in units
        )


def compile_graph(**request):
    return importlib.import_module("aep_deployment.instance_graph").compile_candidate_graph(
        **request
    )


@pytest.mark.parametrize("sites", [False, True])
def test_compiles_closed_candidate_graph_without_qualifying_targets_or_runtime(sites):
    request = fixture(sites=sites)
    before = copy.deepcopy(request)
    result = compile_graph(**request)
    assert request == before
    assert len(result.bindings) == len(request["instances"])
    visited = set()
    for binding in result.bindings:
        assert set(binding.instance["needs"]) <= visited
        visited.add(binding.instance["instance_id"])
        assert binding.instance_dependencies_verified is False
    assert result.instance_dependencies_verified is True
    assert result.target_expansion_verified is False
    assert result.authenticated is False
    assert result.qualified_for_apply is False
    assert result.qualified_for_runtime is False
    request["instances"].reverse()
    assert compile_graph(**request) == result


def test_expands_every_explicit_worker_instance_dependency():
    request = fixture()
    worker = copy.deepcopy(next(row for row in request["instances"] if row["unit_id"] == "workers"))
    worker.update(
        instance_id="worker-second", release_name="worker-second", build_id="second-build"
    )
    request["instances"].append(worker)
    request["values_by_instance"][worker["instance_id"]] = request["values_by_instance"]["workers"]
    expand_dependencies(request)
    result = compile_graph(**request)
    runtime = next(
        row.instance for row in result.bindings if row.instance["unit_id"] == "runtime-content"
    )
    assert {"workers", "worker-second"} <= set(runtime["needs"])
    next(row for row in request["instances"] if row["unit_id"] == "runtime-content")[
        "needs"
    ].remove("worker-second")
    with pytest.raises(ValueError, match="^graph_prerequisite$"):
        compile_graph(**request)


def test_self_hosted_optional_graph_keeps_active_optional_prerequisites():
    request = fixture(sites=True, self_hosted=True, optional=True)
    result = compile_graph(**request)
    rows = {binding.instance["unit_id"]: binding.instance for binding in result.bindings}
    assert {
        "grafana",
        "kafka-operator",
        "grafana-mcp",
        "victoriametrics-mcp",
        "site-connector",
    } <= rows.keys()
    assert "traces" in rows["otel-node"]["needs"]
    next(row for row in request["instances"] if row["unit_id"] == "otel-node")["needs"].remove(
        "traces"
    )
    with pytest.raises(ValueError, match="^graph_prerequisite$"):
        compile_graph(**request)


def test_returns_detached_immutable_graph():
    request = fixture()
    result = compile_graph(**request)
    request["instances"][0]["needs"].append("changed")
    request["values_by_instance"].clear()
    assert all("changed" not in row.instance["needs"] for row in result.bindings)
    with pytest.raises(TypeError):
        result.bindings[0].instance["owner_id"] = "changed"


@pytest.mark.parametrize("value", [None, [], {"core": bytearray(b"data")}])
def test_rejects_invalid_values_mapping(value):
    request = fixture()
    compile_graph(**request)
    if type(value) is dict:
        request["values_by_instance"].update(value)
        code = "graph_values_type"
    else:
        request["values_by_instance"] = value
        code = "graph_values_inventory"
    with pytest.raises(ValueError, match="^" + code + "$"):
        compile_graph(**request)


@pytest.mark.parametrize(
    "case",
    [
        "unit_missing",
        "duplicate_id",
        "multiplicity",
        "missing_edge",
        "dangling",
        "phase",
        "cycle",
        "collision",
        "values_missing",
        "values_extra",
        "values_total",
    ],
)
def test_rejects_incomplete_or_conflicting_candidate_graph(case):
    request = fixture()
    compile_graph(**request)
    instances = request["instances"]
    index = {row["unit_id"]: row for row in instances}
    expected = {
        "unit_missing": "graph_unit_inventory",
        "duplicate_id": "graph_duplicate",
        "multiplicity": "graph_multiplicity",
        "missing_edge": "graph_prerequisite",
        "dangling": "graph_dependency",
        "phase": "graph_phase",
        "cycle": "graph_cycle",
        "collision": "graph_release_collision",
        "values_missing": "graph_values_inventory",
        "values_extra": "graph_values_inventory",
        "values_total": "graph_values_limit",
    }[case]
    if case == "unit_missing":
        instances.remove(index["platform"])
        del request["values_by_instance"]["platform"]
    elif case in {"duplicate_id", "multiplicity"}:
        extra = copy.deepcopy(index["foundation"])
        if case == "multiplicity":
            extra.update(instance_id="second-foundation", release_name="second-foundation")
        instances.append(extra)
        request["values_by_instance"][extra["instance_id"]] = request["values_by_instance"][
            "foundation"
        ]
    elif case == "missing_edge":
        index["foundation"]["needs"].clear()
    elif case == "dangling":
        index["foundation"]["needs"].append("missing")
    elif case == "phase":
        index["foundation"]["needs"].append("workers")
    elif case == "cycle":
        index["platform"]["needs"].append("installer")
        index["installer"]["needs"].append("platform")
    elif case == "collision":
        index["core"]["release_name"] = index["foundation"]["release_name"]
    elif case == "values_missing":
        del request["values_by_instance"]["core"]
    elif case == "values_extra":
        request["values_by_instance"]["unknown"] = None
    else:
        large = b"x" * (8 * 1024 * 1024)
        for row in [row for row in instances if row["values_digest"] is not None][:9]:
            request["values_by_instance"][row["instance_id"]] = large
            row["values_digest"] = digest(large)
    with pytest.raises(ValueError, match="^" + expected + "$"):
        compile_graph(**request)


@pytest.mark.parametrize("case", ["missing", "duplicate"])
def test_requires_exact_one_to_one_site_coverage(case):
    request = fixture(sites=True)
    compile_graph(**request)
    sites = [row for row in request["instances"] if row["unit_id"] == "site-connector"]
    if case == "missing":
        request["instances"].remove(sites[1])
        del request["values_by_instance"][sites[1]["instance_id"]]
        expand_dependencies(request)
    else:
        for key in ("site_binding_id", "cluster_binding", "namespace", "release_name"):
            sites[1][key] = sites[0][key]
    with pytest.raises(ValueError, match="^graph_sites$"):
        compile_graph(**request)


def test_bounds_instance_count_and_input_shape():
    request = fixture()
    compile_graph(**request)
    for invalid in ([], [request["instances"][0]] * 501, None):
        changed = {**request, "instances": invalid}
        with pytest.raises(ValueError, match="^graph_instances$"):
            compile_graph(**changed)
