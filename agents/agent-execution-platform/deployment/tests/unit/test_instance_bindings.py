"""One actual release binds its chart, values and logical lifecycle steps."""

import copy
import json

import pytest
from tests.unit.installation_fixtures import CONTRACTS, digest, fixture

from aep_deployment.instance_bindings import DATA, bind_candidate_release


def request_for(unit="core", *, reuse=False):
    whole = fixture(sites=unit == "site-connector")
    step = next(row for row in whole["plan"]["steps"] if row["unit_id"] == unit)
    key = step["release_instance_id"]
    release = next(row for row in whole["plan"]["releases"] if row["release_instance_id"] == key)
    if reuse:
        operator = next(
            row
            for row in whole["profile"]["spec"]["installation"]["operators"]
            if row["unit_id"] == unit
        )
        operator["mode"] = release["mode"] = "reuse"
        release["ownership_evidence_ref"] = "synthetic-owner-evidence"
    return {
        name: whole[name]
        for name in (
            "profile",
            "raw_manifest",
            "packaging_catalog_bytes",
            "deployment_catalog_bytes",
        )
    } | dict(
        release=release,
        steps=[row for row in whole["plan"]["steps"] if row["release_instance_id"] == key],
        values_bytes=whole["values_by_release"][key],
        worker_builds=whole["plan"]["worker_builds"] if release["profile"] == "central" else [],
        retained_manifest_bytes={},
    )


def revise_manifest(request, change):
    manifest = json.loads(request["raw_manifest"])
    change(manifest)
    request["raw_manifest"] = json.dumps(manifest).encode()
    request["profile"]["spec"]["release_manifest_digest"] = digest(request["raw_manifest"])


@pytest.mark.parametrize(
    "unit", ["foundation", "core", "workers", "cnpg", "application-schema", "site-connector"]
)
def test_binds_explicit_candidate_without_claiming_complete_plan(unit):
    request = request_for(unit)
    before = copy.deepcopy(request)
    result = bind_candidate_release(**request)
    assert request == before
    assert result.release == request["release"]
    assert (
        not result.authenticated
        and not result.qualified_for_apply
        and not result.qualified_for_runtime
    )
    result.release["artifact_bindings"].clear()
    assert result.release["artifact_bindings"]


def test_reuse_requires_exact_operator_binding_and_evidence_reference():
    request = request_for("cnpg", reuse=True)
    bind_candidate_release(**request)
    request["release"]["ownership_evidence_ref"] = None
    with pytest.raises(ValueError, match="^binding_reuse$"):
        bind_candidate_release(**request)


def test_explicit_version_choice_is_preserved_without_first_match_selection():
    request = request_for()

    def add_version(manifest):
        chart = copy.deepcopy(
            next(row for row in manifest["artifacts"] if row["artifact_id"] == "chart:aep")
        )
        chart.update(artifact_id="selected-product-version", version="2.0.0")
        manifest["artifacts"].append(chart)

    revise_manifest(request, add_version)
    request["release"]["artifact_bindings"]["chart:aep"] = "selected-product-version"
    request["release"]["source"]["artifact_id"] = "selected-product-version"
    refresh_binding_values(request)
    result = bind_candidate_release(**request)
    assert "selected-product-version" in result.artifact_closure_ids
    assert "chart:aep" not in result.artifact_closure_ids


@pytest.mark.parametrize(
    "case",
    [
        "values_digest",
        "values_bytes",
        "missing_values",
        "extra_family",
        "missing_family",
        "unknown_artifact",
        "wrong_family",
        "cluster",
        "namespace",
        "release_name",
        "owner",
        "mode",
        "site",
        "unknown_unit",
        "postcondition",
        "wrong_profile",
        "source_artifact",
    ],
)
def test_rejects_substituted_or_incomplete_release_bindings(case):
    request = request_for()
    release = request["release"]
    if case == "values_digest":
        release["values_digest"] = "f" * 64
    elif case == "values_bytes":
        request["values_bytes"] += b" changed"
    elif case == "missing_values":
        request["values_bytes"] = None
    elif case == "extra_family":
        release["artifact_bindings"]["extra"] = "extra"
    elif case == "missing_family":
        release["artifact_bindings"].pop("image:aep-backend")
    elif case in {"unknown_artifact", "wrong_family"}:
        release["artifact_bindings"]["chart:aep"] = (
            "missing" if case == "unknown_artifact" else "image:aep-backend"
        )
        release["source"]["artifact_id"] = release["artifact_bindings"]["chart:aep"]
    elif case in {"cluster", "namespace", "release_name", "owner", "mode", "site"}:
        field = {
            "cluster": "cluster_binding",
            "namespace": "namespace",
            "release_name": "release_name",
            "owner": "owner_id",
            "mode": "mode",
            "site": "site_binding_id",
        }[case]
        release[field] = {"release_name": "INVALID", "mode": "reference"}.get(case, "foreign")
    elif case == "unknown_unit":
        request["steps"][0]["unit_id"] = "unknown"
    elif case == "postcondition":
        request["steps"][0]["postcondition_ids"] = ["unrelated"]
    elif case == "wrong_profile":
        release["profile"] = "lifecycle"
    else:
        release["source"]["artifact_id"] = "other-chart"
    with pytest.raises(ValueError):
        bind_candidate_release(**request)


@pytest.mark.parametrize("case", ["missing", "cycle", "duplicate", "required_family"])
def test_rejects_invalid_selected_artifact_closure(case):
    request = request_for()

    def change(manifest):
        root = next(row for row in manifest["artifacts"] if row["artifact_id"] == "chart:aep")
        if case == "missing":
            root["dependencies"] = ["missing"]
        elif case == "cycle":
            root["dependencies"] = [root["artifact_id"]]
        elif case == "duplicate":
            manifest["artifacts"].append(copy.deepcopy(root))

    if case == "required_family":
        catalog = json.loads(request["deployment_catalog_bytes"])
        catalog["required_artifact_dependencies"].append(
            {"catalog_id": "chart:aep", "requires": ["image:aep-backend"]}
        )
        request["deployment_catalog_bytes"] = json.dumps(catalog).encode()
        revise_manifest(
            request,
            lambda manifest: manifest.update(
                deployment_catalog_digest=digest(request["deployment_catalog_bytes"])
            ),
        )
    else:
        revise_manifest(request, change)
    with pytest.raises(ValueError):
        bind_candidate_release(**request)


def test_packaged_schema_matches_canonical_contract():
    assert (DATA / "deployment-plan.schema.json").read_bytes() == (
        CONTRACTS / "schemas/deployment-plan.schema.json"
    ).read_bytes()


@pytest.mark.parametrize("key", ["mode", "namespace", "release_name", "owner_id"])
def test_platform_operator_coordinates_cannot_be_substituted(key):
    request = request_for("cnpg")
    request["release"][key] = "reuse" if key == "mode" else "foreign"
    with pytest.raises(ValueError, match="^binding_operator$"):
        bind_candidate_release(**request)


@pytest.mark.parametrize("key", ["site_binding_id", "cluster_binding", "namespace", "release_name"])
def test_site_coordinates_cannot_be_substituted(key):
    request = request_for("site-connector")
    request["release"][key] = "foreign"
    with pytest.raises(ValueError, match="^binding_site$"):
        bind_candidate_release(**request)


@pytest.mark.parametrize("value", [None, b"", "text", bytearray(b"data"), memoryview(b"data")])
def test_values_have_finite_exact_bytes_boundary(value):
    request = request_for()
    request["values_bytes"] = value
    with pytest.raises(ValueError, match="^binding_values$"):
        bind_candidate_release(**request)


def test_logical_step_cannot_be_submitted_as_an_independent_release():
    request = request_for()
    request["release"] = request["steps"][0]
    with pytest.raises(ValueError, match="^selection_schema$"):
        bind_candidate_release(**request)


def test_source_revision_is_exact_and_no_mutable_ref_is_accepted():
    request = request_for()
    chart = next(
        row
        for row in json.loads(request["raw_manifest"])["artifacts"]
        if row["artifact_id"] == "chart:aep"
    )
    request["release"]["source"] = dict(
        kind="git",
        repository_binding_id="approved-public-source",
        commit=chart["source_commit"],
        chart_path="agents/agent-execution-platform/deployment/src/aep_deployment/data/charts/aep",
        artifact_id="chart:aep",
    )
    with pytest.raises(ValueError, match="^binding_chart_source$"):
        bind_candidate_release(**request)
    descriptor = {
        key: request["release"]["source"][key]
        for key in ("repository_binding_id", "commit", "chart_path")
    }
    revise_manifest(
        request,
        lambda manifest: next(
            row for row in manifest["artifacts"] if row["artifact_id"] == "chart:aep"
        ).update(chart_source=descriptor),
    )
    refresh_binding_values(request)
    bind_candidate_release(**request)
    for field in ("repository_binding_id", "chart_path"):
        old = request["release"]["source"][field]
        request["release"]["source"][field] = "other-source"
        with pytest.raises(ValueError, match="^binding_chart_source$"):
            bind_candidate_release(**request)
        request["release"]["source"][field] = old
    request["release"]["source"]["commit"] = "f" * 40
    with pytest.raises(ValueError, match="^binding_chart_source$"):
        bind_candidate_release(**request)
    request["release"]["source"]["commit"] = "main"
    with pytest.raises(ValueError, match="^selection_schema$"):
        bind_candidate_release(**request)


def test_transitive_shared_artifact_dependencies_and_detached_output():
    request = request_for()

    def graph(manifest):
        base = next(row for row in manifest["artifacts"] if row["artifact_id"] == "chart:aep")
        for key, dependencies in (("left", ["shared"]), ("right", ["shared"]), ("shared", [])):
            node = copy.deepcopy(base)
            node.update(artifact_id=key, dependencies=dependencies)
            manifest["artifacts"].append(node)
        base["dependencies"] = ["left", "right"]

    revise_manifest(request, graph)
    refresh_binding_values(request)
    result = bind_candidate_release(**request)
    assert {"chart:aep", "left", "right", "shared"} <= set(result.artifact_closure_ids)
    request["release"]["artifact_bindings"].clear()
    assert result.release["artifact_bindings"]
    request = request_for()
    revise_manifest(request, graph)

    def cycle(manifest):
        next(row for row in manifest["artifacts"] if row["artifact_id"] == "shared")[
            "dependencies"
        ] = ["left"]

    revise_manifest(request, cycle)
    with pytest.raises(ValueError, match="^binding_artifact_cycle$"):
        bind_candidate_release(**request)


def refresh_binding_values(request):
    import rfc8785

    from aep_deployment.instance_bindings import _prepare_inputs
    from aep_deployment.product_chart import _product_values

    context = _prepare_inputs(
        **{
            key: request[key]
            for key in (
                "profile",
                "raw_manifest",
                "packaging_catalog_bytes",
                "deployment_catalog_bytes",
            )
        }
    )
    for build in request["worker_builds"]:
        build["release_manifest_digest"] = context.selection.release_manifest_sha256
    rows = json.loads(request["values_bytes"])["workloads"]
    runtime = {
        row["step_id"] + "/" + row["workload_id"]: dict(
            runtime=row["runtime"], image_artifact_id=row["image_artifact_id"]
        )
        for row in rows
    }
    values = _product_values(
        context,
        request["release"],
        request["steps"],
        request["worker_builds"],
        runtime,
        request["retained_manifest_bytes"],
    )
    request["values_bytes"] = rfc8785.dumps(values)
    request["release"]["values_digest"] = digest(request["values_bytes"])


@pytest.mark.parametrize(
    "payload", [b"{}", b"{", b'{"profile":"central","profile":"central"}', b'{"x":NaN}']
)
def test_digest_correct_non_product_values_are_rejected(payload):
    request = request_for()
    request["values_bytes"] = payload
    request["release"]["values_digest"] = digest(payload)
    with pytest.raises(ValueError):
        bind_candidate_release(**request)


@pytest.mark.parametrize("entrypoint", ["binding", "graph"])
@pytest.mark.parametrize(
    "case",
    [
        "unknown",
        "owner",
        "source",
        "quota",
        "inputs",
        "image",
        "resources",
        "namespace",
        "missing",
        "extra",
        "duplicate",
        "foundation",
        "operation",
        "root",
        "mount",
        "probes",
        "identity",
    ],
)
def test_digest_correct_values_cannot_replace_selected_contract(entrypoint, case):
    from aep_deployment.instance_graph import compile_candidate_graph

    whole = fixture()
    release = next(row for row in whole["plan"]["releases"] if row["profile"] == "central")
    values = json.loads(whole["values_by_release"]["product"])
    rows = values["workloads"]
    row = rows[0]
    if case == "unknown":
        values["arbitrary_manifest"] = {}
    elif case == "owner":
        values["owner_id"] = "foreign"
    elif case == "source":
        values["source"]["artifact_id"] = "other"
    elif case == "quota":
        values["namespaces"]["control"]["hard"]["requests.cpu"] = "1m"
    elif case == "inputs":
        values["inputs"]["profile_digest"] = "f" * 64
    elif case == "image":
        row["image"] = "example.invalid/other@sha256:" + "f" * 64
    elif case == "resources":
        row["resources"]["requests"]["memory"] = "1"
    elif case == "namespace":
        row["namespace"] = "fixture-identity"
    elif case == "missing":
        rows.pop()
    elif case == "extra":
        rows.append(dict(row, step_id="unselected"))
    elif case == "duplicate":
        rows.append(copy.deepcopy(row))
    elif case == "foundation":
        values["foundation_step_id"] = "other"
    elif case == "operation":
        values["operation_id"] = "other"
    elif case == "root":
        row["runtime"]["uid"] = 0
    elif case == "mount":
        row["runtime"]["volumes"] = [
            dict(name="data", kind="memory", source_name=None, size_bytes=1024)
        ]
        row["runtime"]["volume_mounts"] = [dict(name="data", mount_path="/", read_only=False)]
    elif case == "probes":
        row["runtime"]["readiness"] = None
    else:
        core = [value for value in rows if value["step_id"] == "core"]
        core[1]["runtime"]["service_account_name"] = core[0]["runtime"]["service_account_name"]
    payload = json.dumps(values).encode()
    release["values_digest"] = digest(payload)
    if entrypoint == "graph":
        whole["values_by_release"]["product"] = payload
        with pytest.raises(ValueError):
            compile_candidate_graph(**whole)
    else:
        request = request_for()
        request.update(release=release, values_bytes=payload)
        with pytest.raises(ValueError):
            bind_candidate_release(**request)
