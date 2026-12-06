"""Explicit candidate instance binding; synthetic inputs confer no authority."""

import copy
import hashlib
import importlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "docs/contracts"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def fixture(unit_id="foundation", *, reuse=False):
    values = {
        row["name"]: row["value"]
        for row in json.loads((CONTRACTS / "fixtures/domain.json").read_text())["fixtures"]
    }
    profile = values["DeploymentProfile-valid"]
    spec = profile["spec"]
    spec["namespace_bindings"] = {key: "fixture-" + key for key in spec["namespace_bindings"]}
    packaging_bytes = (CONTRACTS / "packaging.json").read_bytes()
    deployment_bytes = (CONTRACTS / "deployment.json").read_bytes()
    packaging, deployment = json.loads(packaging_bytes), json.loads(deployment_bytes)
    manifest = json.loads(
        (ROOT / "deployment/tests/fixtures/slice008/crypto/original-manifest.json").read_bytes()
    )
    manifest.update(
        packaging_catalog_digest=digest(packaging_bytes),
        deployment_catalog_digest=digest(deployment_bytes),
        configuration_schema_digest=digest((CONTRACTS / "schemas/domain.schema.json").read_bytes()),
    )
    if unit_id == "site-connector":
        spec["installation"]["enabled_optional_workload_ids"] = ["site-gateway", "site-connector"]
        spec["installation"]["kubernetes_sites"] = [
            dict(
                site_binding_id="site-one",
                cluster_binding="remote",
                namespace="site",
                release_name="site-connector",
            )
        ]
        for workload in ("site-gateway", "site-connector"):
            if workload not in manifest["selected_workload_ids"]:
                manifest["selected_workload_ids"].append(workload)
    baseline = [row["id"] for row in packaging["workloads"] if row["condition"] == "baseline"]
    manifest["selected_workload_ids"] = sorted(
        set(manifest["selected_workload_ids"]) | set(baseline)
    )
    raw_manifest = json.dumps(manifest).encode()
    spec["release_manifest_digest"] = digest(raw_manifest)
    unit = next(row for row in deployment["units"] if row["id"] == unit_id)
    required = {
        family
        for workload in packaging["workloads"]
        if workload["id"] in unit["workload_ids"] and workload["condition"] == "baseline"
        for family in workload["artifact_ids"]
    }
    if unit_id == "site-connector":
        required = set(
            next(row for row in packaging["workloads"] if row["id"] == unit_id)["artifact_ids"]
        )
    bindings = {}
    for family in required:
        candidates = [
            artifact["artifact_id"]
            for artifact in manifest["artifacts"]
            if artifact["catalog_id"] == family
        ]
        assert len(candidates) == 1, family
        bindings[family] = candidates[0]
    helm = unit["kind"] in {"release", "job"}
    values_bytes = b"replicaCount: 2\n" if helm else None
    instance = dict(
        instance_id=unit_id + ":candidate",
        unit_id=unit_id,
        mode="install" if helm or unit["kind"] == "credential" else "reference",
        cluster_binding=spec["cluster_binding"],
        namespace=spec["namespace_bindings"].get(unit["namespace_role"], ""),
        release_name=unit_id if helm else "",
        owner_id=profile["metadata"]["owner"],
        ownership_evidence_ref=None,
        release_manifest_digest=spec["release_manifest_digest"],
        configuration_digest=spec["configuration_digest"],
        artifact_bindings=bindings,
        values_digest=digest(values_bytes) if values_bytes else None,
        needs=["unexpanded:" + key for key in unit["needs"]],
        postcondition_ids=unit["postconditions"],
        site_binding_id=None,
        build_id="explicit-build" if unit_id == "workers" else None,
    )
    if unit["owner"] == "platform":
        operator = next(
            row for row in spec["installation"]["operators"] if row["unit_id"] == unit_id
        )
        if reuse:
            operator["mode"] = "reuse"
            instance["ownership_evidence_ref"] = "owner-observation"
        instance.update(
            {key: operator[key] for key in ("mode", "namespace", "release_name", "owner_id")}
        )
    if unit_id == "site-connector":
        instance.update(spec["installation"]["kubernetes_sites"][0])
    return dict(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging_bytes,
        deployment_catalog_bytes=deployment_bytes,
        instance=instance,
        values_bytes=values_bytes,
    )


def bind(**kwargs):
    return importlib.import_module("aep_deployment.instance_bindings").bind_candidate_instance(
        **kwargs
    )


def revise_manifest(request, change):
    manifest = json.loads(request["raw_manifest"])
    change(manifest)
    request["raw_manifest"] = json.dumps(manifest).encode()
    value = digest(request["raw_manifest"])
    request["profile"]["spec"]["release_manifest_digest"] = value
    request["instance"]["release_manifest_digest"] = value


@pytest.mark.parametrize(
    "unit", ["foundation", "core", "workers", "cnpg", "credentials", "platform", "site-connector"]
)
def test_binds_explicit_candidate_without_claiming_complete_plan(unit):
    request = fixture(unit)
    before = copy.deepcopy(request)
    result = bind(**request)
    assert request == before
    assert (
        result.instance == request["instance"]
        or dict(
            result.instance,
            needs=list(result.instance["needs"]),
            postcondition_ids=list(result.instance["postcondition_ids"]),
        )
        == request["instance"]
    )
    assert set(request["instance"]["artifact_bindings"].values()) <= set(
        result.artifact_closure_ids
    )
    assert result.authenticated is False
    assert result.qualified_for_apply is False
    assert result.qualified_for_runtime is False
    assert result.instance_dependencies_verified is False
    with pytest.raises(TypeError):
        result.instance["owner_id"] = "other"
    with pytest.raises(TypeError):
        result.instance["artifact_bindings"]["new"] = "other"


def test_reuse_requires_exact_operator_binding_and_evidence_reference():
    request = fixture("cnpg", reuse=True)
    assert bind(**request).instance["mode"] == "reuse"
    request["instance"]["ownership_evidence_ref"] = None
    with pytest.raises(ValueError):
        bind(**request)


def test_explicit_version_choice_is_preserved_without_first_match_selection():
    request = fixture()
    family = "chart:aep-foundation"

    def add_version(manifest):
        second = copy.deepcopy(
            next(row for row in manifest["artifacts"] if row["catalog_id"] == family)
        )
        second.update(artifact_id="foundation-second", version="2.0.0")
        manifest["artifacts"].append(second)

    revise_manifest(request, add_version)
    request["instance"]["artifact_bindings"][family] = "foundation-second"
    result = bind(**request)
    assert result.instance["artifact_bindings"][family] == "foundation-second"
    assert "foundation-second" in result.artifact_closure_ids
    assert family not in result.artifact_closure_ids


@pytest.mark.parametrize(
    "case",
    [
        "manifest",
        "configuration",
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
        "build",
        "site",
        "postcondition",
        "unknown_unit",
        "self_dependency",
    ],
)
def test_rejects_substituted_or_incomplete_instance_bindings(case):
    request = fixture()
    bind(**request)
    instance = request["instance"]
    if case in {"manifest", "configuration", "values_digest"}:
        instance[
            {
                "manifest": "release_manifest_digest",
                "configuration": "configuration_digest",
                "values_digest": "values_digest",
            }[case]
        ] = "f" * 64
    elif case == "values_bytes":
        request["values_bytes"] += b"# changed\n"
    elif case == "missing_values":
        request["values_bytes"] = None
    elif case == "extra_family":
        instance["artifact_bindings"]["image:aep-backend"] = "image:aep-backend"
    elif case == "missing_family":
        instance["artifact_bindings"].clear()
    elif case in {"unknown_artifact", "wrong_family"}:
        instance["artifact_bindings"]["chart:aep-foundation"] = (
            "missing" if case == "unknown_artifact" else "image:aep-backend"
        )
    elif case in {
        "cluster",
        "namespace",
        "release_name",
        "owner",
        "mode",
        "build",
        "site",
        "unknown_unit",
    }:
        key = {
            "cluster": "cluster_binding",
            "namespace": "namespace",
            "release_name": "release_name",
            "owner": "owner_id",
            "mode": "mode",
            "build": "build_id",
            "site": "site_binding_id",
            "unknown_unit": "unit_id",
        }[case]
        instance[key] = {"release_name": "INVALID", "mode": "reference"}.get(case, "foreign")
    elif case == "postcondition":
        instance["postcondition_ids"] = ["unrelated"]
    else:
        instance["needs"].append(instance["instance_id"])
    with pytest.raises(ValueError):
        bind(**request)


@pytest.mark.parametrize("case", ["missing", "cycle", "duplicate", "required_family"])
def test_rejects_invalid_selected_artifact_closure(case):
    request = fixture()
    bind(**request)

    def change(manifest):
        root = next(
            row for row in manifest["artifacts"] if row["artifact_id"] == "chart:aep-foundation"
        )
        if case == "missing":
            root["dependencies"] = ["missing"]
        elif case == "cycle":
            root["dependencies"] = [root["artifact_id"]]
        elif case == "duplicate":
            manifest["artifacts"].append(copy.deepcopy(root))

    if case == "required_family":
        catalog = json.loads(request["deployment_catalog_bytes"])
        catalog["required_artifact_dependencies"].append(
            {"catalog_id": "chart:aep-foundation", "requires": ["image:aep-backend"]}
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
        bind(**request)


def test_packaged_instance_schema_matches_canonical_contract():
    from aep_deployment.instance_bindings import DATA

    assert (DATA / "deployment-plan.schema.json").read_bytes() == (
        CONTRACTS / "schemas/deployment-plan.schema.json"
    ).read_bytes()


@pytest.mark.parametrize("key", ["mode", "namespace", "release_name", "owner_id"])
def test_platform_operator_coordinates_cannot_be_substituted(key):
    request = fixture("cnpg")
    bind(**request)
    request["instance"][key] = "reuse" if key == "mode" else "substituted"
    with pytest.raises(ValueError, match="^binding_operator$"):
        bind(**request)


@pytest.mark.parametrize("key", ["site_binding_id", "cluster_binding", "namespace", "release_name"])
def test_site_coordinates_cannot_be_substituted(key):
    request = fixture("site-connector")
    bind(**request)
    request["instance"][key] = "substituted"
    with pytest.raises(ValueError, match="^binding_site$"):
        bind(**request)


def test_worker_requires_explicit_build_identity():
    request = fixture("workers")
    bind(**request)
    request["instance"]["build_id"] = None
    with pytest.raises(ValueError, match="^binding_build$"):
        bind(**request)


def test_unknown_platform_owner_fails_with_bounded_binding_error():
    request = fixture()
    bind(**request)
    deployment = json.loads(request["deployment_catalog_bytes"])
    next(row for row in deployment["units"] if row["id"] == "foundation")["owner"] = "platform"
    request["deployment_catalog_bytes"] = json.dumps(deployment).encode()
    revise_manifest(
        request,
        lambda manifest: manifest.update(
            deployment_catalog_digest=digest(request["deployment_catalog_bytes"])
        ),
    )
    with pytest.raises(ValueError, match="^binding_operator$"):
        bind(**request)


@pytest.mark.parametrize("case", ["release", "digest", "bytes"])
def test_non_helm_instance_rejects_values_and_release_identity(case):
    request = fixture("credentials")
    bind(**request)
    if case == "release":
        request["instance"]["release_name"] = "unexpected"
    elif case == "digest":
        request["instance"]["values_digest"] = "a" * 64
    else:
        request["values_bytes"] = b"unexpected"
    with pytest.raises(ValueError, match="^binding_non_helm_values$"):
        bind(**request)


@pytest.mark.parametrize(
    "value",
    [b"", bytearray(b"data"), "data", b"x" * (8 * 1024 * 1024 + 1)],
    ids=["empty", "mutable", "text", "oversized"],
)
def test_values_have_finite_exact_bytes_boundary(value):
    request = fixture()
    bind(**request)
    request["values_bytes"] = value
    with pytest.raises(ValueError, match="^binding_values$"):
        bind(**request)


def test_local_project_namespace_is_reserved_but_remote_site_binding_is_explicit():
    request = fixture("site-connector")
    prefix = request["profile"]["spec"]["project_execution"]["namespace_prefix"]
    site = request["profile"]["spec"]["installation"]["kubernetes_sites"][0]
    site["namespace"] = request["instance"]["namespace"] = prefix + "-one"
    bind(**request)
    site["cluster_binding"] = request["instance"]["cluster_binding"] = request["profile"]["spec"][
        "cluster_binding"
    ]
    with pytest.raises(ValueError, match="^selection_namespace$"):
        bind(**request)


def test_transitive_shared_artifact_dependencies_and_detached_output():
    request = fixture()

    def graph(manifest):
        base = next(
            row for row in manifest["artifacts"] if row["artifact_id"] == "chart:aep-foundation"
        )
        for key, dependencies in (("left", ["shared"]), ("right", ["shared"]), ("shared", [])):
            node = copy.deepcopy(base)
            node.update(artifact_id=key, dependencies=dependencies)
            manifest["artifacts"].append(node)
        base["dependencies"] = ["left", "right"]

    revise_manifest(request, graph)
    result = bind(**request)
    assert result.artifact_closure_ids == ("chart:aep-foundation", "left", "right", "shared")
    request["instance"]["artifact_bindings"].clear()
    request["instance"]["needs"].clear()
    assert result.instance["artifact_bindings"] == {"chart:aep-foundation": "chart:aep-foundation"}
    assert result.instance["needs"]

    request = fixture()
    revise_manifest(request, graph)

    def cycle(manifest):
        next(row for row in manifest["artifacts"] if row["artifact_id"] == "shared")[
            "dependencies"
        ] = ["left"]

    revise_manifest(request, cycle)
    with pytest.raises(ValueError, match="^binding_artifact_cycle$"):
        bind(**request)
