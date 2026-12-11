"""Whole installation compilation; no runtime, fencing or delivery claims."""

import copy
import dataclasses
import hashlib
import json

import pytest
from tests.unit.installation_fixtures import (
    expand_dependencies,
    fixture,
    owner_binding,
    refresh_values,
)

from aep_deployment.instance_graph import compile_candidate_graph


@pytest.mark.parametrize("flags", [{}, {"sites": True}])
def test_compiles_closed_candidate_graph_without_qualifying_targets_or_runtime(flags):
    request = fixture(**flags)
    before = copy.deepcopy(request)
    result = compile_candidate_graph(**request)
    assert request == before
    assert result.graph.plan == request["plan"]
    assert sum(row.release["profile"] == "central" for row in result.release_bindings) == 1
    assert (
        not result.authenticated
        and not result.qualified_for_apply
        and not result.qualified_for_runtime
    )
    assert all(not row.qualified_for_runtime for row in result.release_bindings)


def test_expands_every_explicit_worker_dependency_inside_one_central_release():
    request = fixture()
    plan = request["plan"]
    worker = copy.deepcopy(next(row for row in plan["steps"] if row["unit_id"] == "workers"))
    worker.update(step_id="second-worker", build_id="second-build")
    plan["steps"].append(worker)
    build = copy.deepcopy(plan["worker_builds"][0])
    build["build_id"] = "second-build"
    plan["worker_builds"].append(build)
    request["candidate_worker_builds"].append(copy.deepcopy(build))
    recipes = {row["id"]: row for row in compile_candidate_graph(**fixture()).selection.recipes}
    expand_dependencies(plan["steps"], recipes)
    for release in plan["releases"]:
        if any(dependency.get("step_id") == "workers" for dependency in release["delivery_needs"]):
            release["delivery_needs"].append(
                {
                    "kind": "postcondition",
                    "step_id": "second-worker",
                    "postcondition_id": worker["postcondition_ids"][0],
                }
            )
    refresh_values(request)
    result = compile_candidate_graph(**request)
    runtime = next(row for row in result.graph.plan["steps"] if row["unit_id"] == "runtime-content")
    assert {"workers", "second-worker"} <= set(runtime["needs"])
    assert len(result.release_bindings) == len(
        compile_candidate_graph(**fixture()).release_bindings
    )
    next(row for row in plan["steps"] if row["unit_id"] == "runtime-content")["needs"].remove(
        "second-worker"
    )
    with pytest.raises(ValueError, match="^graph_prerequisite$"):
        compile_candidate_graph(**request)


def test_self_hosted_optional_graph_keeps_active_optional_prerequisites():
    request = fixture(sites=True, self_hosted=True, optional=True)
    from aep_deployment.installation_graph import compile_installation_graph

    structural = compile_installation_graph(
        **{
            key: request[key]
            for key in (
                "plan",
                "candidate_worker_builds",
                "retained_worker_builds",
                "expected_release_owners",
            )
        }
    )
    with pytest.raises(ValueError, match="^binding_product_values_schema$"):
        compile_candidate_graph(**request)
    rows = {row["unit_id"]: row for row in structural.plan["steps"]}
    assert {
        "grafana",
        "kafka-operator",
        "grafana-mcp",
        "victoriametrics-mcp",
        "site-connector",
    } <= rows.keys()
    assert "traces" in rows["otel-node"]["needs"]
    next(row for row in request["plan"]["steps"] if row["unit_id"] == "otel-node")["needs"].remove(
        "traces"
    )
    with pytest.raises(ValueError, match="^graph_prerequisite$"):
        compile_candidate_graph(**request)


def test_returns_detached_immutable_graph():
    request = fixture()
    result = compile_candidate_graph(**request)
    request["plan"]["steps"][0]["needs"].append("changed")
    request["values_by_release"].clear()
    assert all("changed" not in row["needs"] for row in result.graph.plan["steps"])
    result.release_bindings[0].release["owner_id"] = "changed"
    assert result.release_bindings[0].release["owner_id"] != "changed"
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.qualified_for_apply = True


@pytest.mark.parametrize(
    "value,code",
    [
        (None, "graph_values_inventory"),
        ([], "graph_values_inventory"),
        ({"product": bytearray(b"data")}, "graph_values_limit"),
    ],
)
def test_rejects_invalid_values_mapping(value, code):
    request = fixture()
    if type(value) is dict:
        request["values_by_release"].update(value)
    else:
        request["values_by_release"] = value
    with pytest.raises(ValueError, match="^" + code + "$"):
        compile_candidate_graph(**request)


@pytest.mark.parametrize(
    "case,code",
    [
        ("unit_missing", "graph_unit_inventory"),
        ("duplicate_id", "installation_step_identity"),
        ("multiplicity", "graph_multiplicity"),
        ("missing_edge", "graph_prerequisite"),
        ("dangling", "installation_step_dependency"),
        ("phase", "installation_step_dependency"),
        ("cycle", "installation_cycle"),
        ("collision", "installation_release_collision"),
        ("values_missing", "graph_values_inventory"),
        ("values_extra", "graph_values_inventory"),
    ],
)
def test_rejects_incomplete_or_conflicting_candidate_graph(case, code):
    request = fixture()
    plan = request["plan"]
    index = {row["unit_id"]: row for row in plan["steps"]}
    if case == "unit_missing":
        plan["steps"].remove(index["platform"])
        for step in plan["steps"]:
            step["needs"] = [need for need in step["needs"] if need != "platform"]
    elif case in {"duplicate_id", "multiplicity"}:
        extra = copy.deepcopy(index["foundation"])
        extra["postcondition_ids"].append("extra")
        if case == "multiplicity":
            extra["step_id"] = "second-foundation"
        plan["steps"].append(extra)
    elif case == "missing_edge":
        index["core"]["needs"].remove("application-schema")
    elif case == "dangling":
        index["core"]["needs"].append("missing")
    elif case == "phase":
        index["foundation"]["needs"].append("core")
    elif case == "cycle":
        index["foundation"]["needs"].append(index["foundation"]["step_id"])
    elif case == "collision":
        other = plan["releases"][1]
        for key in ("cluster_binding", "namespace", "release_name"):
            other[key] = plan["releases"][0][key]
        request["expected_release_owners"][other["release_instance_id"]] = owner_binding(other)
    elif case == "values_missing":
        request["values_by_release"].pop("product")
    else:
        request["values_by_release"]["extra"] = b"{}"
    with pytest.raises(ValueError, match="^" + code + "$"):
        compile_candidate_graph(**request)


@pytest.mark.parametrize("case", ["missing", "duplicate"])
def test_requires_exact_one_to_one_site_coverage(case):
    request = fixture(sites=True)
    step = next(row for row in request["plan"]["steps"] if row["unit_id"] == "site-connector")
    if case == "missing":
        request["profile"]["spec"]["installation"]["kubernetes_sites"].append(
            {
                "site_binding_id": "unrepresented",
                "cluster_binding": "remote-third",
                "namespace": "connector",
                "release_name": "connector",
            }
        )
    else:
        extra = copy.deepcopy(step)
        extra["step_id"] = "duplicate-site"
        request["plan"]["steps"].append(extra)
        for dependent in request["plan"]["steps"]:
            if step["step_id"] in dependent["needs"]:
                dependent["needs"].append(extra["step_id"])
    with pytest.raises(ValueError, match="^graph_sites$"):
        compile_candidate_graph(**request)


def test_bounds_values_and_rejects_legacy_instance_api(monkeypatch):
    request = fixture()
    monkeypatch.setattr("aep_deployment.instance_graph.MAX_TOTAL_VALUES_BYTES", 1)
    with pytest.raises(ValueError, match="^graph_values_limit$"):
        compile_candidate_graph(**request)
    with pytest.raises(TypeError, match="instances"):
        compile_candidate_graph(**request, instances=[])


@pytest.mark.parametrize(
    "field",
    [
        "deployment_id",
        "owner_id",
        "configuration_digest",
        "deployment_catalog_digest",
        "release_manifest_digest",
    ],
)
def test_frozen_plan_must_match_current_inputs(field):
    request = fixture()
    request["plan"][field] = "e" * 64
    code = "installation_chart_profile" if field == "owner_id" else "graph_input_binding"
    with pytest.raises(ValueError, match="^" + code + "$"):
        compile_candidate_graph(**request)


@pytest.mark.parametrize(
    "unit",
    [
        "foundation",
        "installation-reservation",
        "application-schema",
        "activation",
        "cnpg",
        "site-connector",
    ],
)
def test_delivery_cannot_omit_bootstrap_reservation_or_step_prerequisites(unit):
    request = fixture(sites=True)
    step = next(row for row in request["plan"]["steps"] if row["unit_id"] == unit)
    release = next(
        row
        for row in request["plan"]["releases"]
        if row["release_instance_id"] == step["release_instance_id"]
    )
    release["delivery_needs"].clear()
    with pytest.raises(ValueError, match="^graph_delivery_prerequisite$"):
        compile_candidate_graph(**request)


def test_retained_manifest_aggregate_bound_is_checked_before_any_decode(monkeypatch):
    from aep_deployment.instance_graph import _verify_build_sources

    request = fixture()
    first = request["raw_manifest"]
    value = json.loads(first)
    value["release_id"] = "another-retained-release"
    second = json.dumps(value).encode()
    manifests = {hashlib.sha256(content).hexdigest(): content for content in (first, second)}
    retained = [
        dict(
            request["candidate_worker_builds"][0],
            build_id=f"old-{index}",
            release_manifest_digest=digest,
        )
        for index, digest in enumerate(manifests)
    ]
    maximum = max(len(first), len(second)) + 1
    assert len(first) < maximum and len(second) < maximum < len(first) + len(second)
    monkeypatch.setattr("aep_deployment.instance_graph.MAX_TOTAL_MANIFEST_BYTES", maximum)
    monkeypatch.setattr(
        "aep_deployment.instance_graph._decode",
        lambda *args: pytest.fail("decoded before aggregate limit"),
    )
    with pytest.raises(ValueError, match="^graph_manifest_limit$"):
        _verify_build_sources(
            None,
            request["candidate_worker_builds"],
            retained,
            manifests,
            dict(
                release_manifest_digest=retained[0]["release_manifest_digest"],
                retained_worker_builds=retained,
                active_build_manifest_digests=list(manifests),
            ),
        )


def upgrade_request():
    request = fixture()
    predecessor = request["raw_manifest"]
    old_digest = hashlib.sha256(predecessor).hexdigest()
    manifest = json.loads(predecessor)
    manifest["release_id"] = "candidate-after-upgrade"
    manifest["upgrade_edges"] = [
        dict(
            from_release_manifest_digest=old_digest,
            from_data_version=1,
            to_data_version=1,
            ordered_unit_ids=["core", "workers"],
            migration_checksums=[],
            retained_build_policy="coexist",
            compatible_build_manifest_digests=[old_digest],
            rollback_policy="binary_only",
            qualification_ref="synthetic-only",
        )
    ]
    current = json.dumps(manifest).encode()
    current_digest = hashlib.sha256(current).hexdigest()
    request["raw_manifest"] = current
    request["profile"]["spec"]["release_manifest_digest"] = current_digest
    request["plan"]["release_manifest_digest"] = current_digest
    for row in request["candidate_worker_builds"] + request["plan"]["worker_builds"]:
        row["release_manifest_digest"] = current_digest
    retained = dict(
        request["candidate_worker_builds"][0],
        build_id="retained-build",
        release_manifest_digest=old_digest,
        configuration_digest="f" * 64,
    )
    request["retained_worker_builds"] = [copy.deepcopy(retained)]
    request["retained_manifest_bytes"] = {old_digest: predecessor}
    request["plan"]["worker_builds"].append(copy.deepcopy(retained))
    request["plan"]["upgrade_from"] = dict(
        release_manifest_digest=old_digest,
        data_version=1,
        active_build_manifest_digests=[old_digest],
        rollback_requested=False,
        retained_worker_builds=[copy.deepcopy(retained)],
    )
    worker = copy.deepcopy(
        next(row for row in request["plan"]["steps"] if row["unit_id"] == "workers")
    )
    worker.update(step_id="retained-worker", build_id=retained["build_id"])
    request["plan"]["steps"].append(worker)
    for step in request["plan"]["steps"]:
        if "workers" in step["needs"]:
            step["needs"].append("retained-worker")
    for release in request["plan"]["releases"]:
        if any(row.get("step_id") == "workers" for row in release["delivery_needs"]):
            release["delivery_needs"].append(
                dict(
                    kind="postcondition",
                    step_id="retained-worker",
                    postcondition_id=worker["postcondition_ids"][0],
                )
            )
    refresh_values(request)
    return request


def test_retained_worker_union_requires_original_manifest_and_supported_upgrade():
    request = upgrade_request()
    result = compile_candidate_graph(**request)
    assert len(result.graph.plan["worker_builds"]) == 2
    assert sum(row.release["profile"] == "central" for row in result.release_bindings) == 1


@pytest.mark.parametrize(
    "case,code",
    [
        ("undeclared-history", "graph_retained_inventory"),
        ("retained-record-drift", "graph_retained_inventory"),
        ("active-inventory-drift", "graph_retained_inventory"),
        ("missing-predecessor", "graph_worker_sources"),
        ("unsupported-edge", "graph_upgrade"),
        ("incompatible-build", "graph_upgrade"),
    ],
)
def test_upgrade_input_and_policy_mismatches_fail_closed(case, code):
    request = upgrade_request()
    if case == "undeclared-history":
        request["plan"]["upgrade_from"] = None
    elif case == "retained-record-drift":
        request["plan"]["upgrade_from"]["retained_worker_builds"][0]["configuration_digest"] = (
            "e" * 64
        )
    elif case == "active-inventory-drift":
        request["plan"]["upgrade_from"]["active_build_manifest_digests"] = []
    elif case == "missing-predecessor":
        request["retained_manifest_bytes"].clear()
    else:
        manifest = json.loads(request["raw_manifest"])
        if case == "unsupported-edge":
            manifest["upgrade_edges"].clear()
        else:
            manifest["upgrade_edges"][0]["compatible_build_manifest_digests"].clear()
        raw = json.dumps(manifest).encode()
        digest = hashlib.sha256(raw).hexdigest()
        request["raw_manifest"] = raw
        request["profile"]["spec"]["release_manifest_digest"] = digest
        request["plan"]["release_manifest_digest"] = digest
        request["candidate_worker_builds"][0]["release_manifest_digest"] = digest
        request["plan"]["worker_builds"][0]["release_manifest_digest"] = digest
    with pytest.raises(ValueError, match="^" + code + "$"):
        compile_candidate_graph(**request)
