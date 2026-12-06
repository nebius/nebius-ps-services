"""Static foundation chart contract; local Helm checks use an explicit executable."""

import copy
import hashlib
import io
import json
import os
import re
import runpy
import subprocess
import tarfile
from pathlib import Path
from types import MappingProxyType

import pytest
from jsonschema import Draft7Validator, ValidationError

from aep_deployment.foundation import compile_profile
from aep_deployment.foundation_chart import CHART, compile_foundation_values
from aep_deployment.plan import normalize_owned_resources

PROJECT = Path(__file__).resolve().parents[3]
ROLES = ("control", "integrations", "data", "temporal", "observability")


def inputs():
    fixtures = json.loads((PROJECT / "docs/contracts/fixtures/domain.json").read_text())["fixtures"]
    profile = copy.deepcopy(
        next(x["value"] for x in fixtures if x["name"] == "DeploymentProfile-valid")
    )
    profile["spec"]["namespace_bindings"] = {role: "fixture-" + role for role in ROLES}
    instance = {
        "instance_id": "foundation-instance",
        "unit_id": "foundation",
        "mode": "install",
        "cluster_binding": profile["spec"]["cluster_binding"],
        "namespace": "fixture-control",
        "release_name": "fixture-foundation",
        "owner_id": profile["metadata"]["owner"],
        "ownership_evidence_ref": None,
        "release_manifest_digest": profile["spec"]["release_manifest_digest"],
        "artifact_bindings": {"chart:aep-foundation": "explicit-selected-chart"},
        "values_digest": None,
        "needs": [],
        "postcondition_ids": ["namespace-ownership", "network-policy-enforced"],
        "site_binding_id": None,
        "configuration_digest": profile["spec"]["configuration_digest"],
        "build_id": None,
    }
    return {"profile": profile, "deployment_id": profile["metadata"]["name"], "instance": instance}


def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(child) for key, child in value.items()})
    if isinstance(value, list):
        return tuple(freeze(child) for child in value)
    return value


def test_values_are_detached_closed_deterministic_and_reuse_exact_compiler_quotas():
    supplied = inputs()
    before = copy.deepcopy(supplied)
    result = compile_foundation_values(**supplied)
    assert supplied == before
    assert result.qualified_for_runtime is False
    assert result.sha256 == hashlib.sha256(result.canonical_bytes).hexdigest()
    assert result == compile_foundation_values(**supplied)
    value = result.values
    Draft7Validator(json.loads((CHART / "values.schema.json").read_text())).validate(value)
    expected = compile_profile(supplied["profile"])["namespace_resource_quotas"]
    assert {row["metadata"]["namespace"]: row["spec"]["hard"] for row in expected} == {
        row["name"]: row["hard"] for row in value["namespaces"].values()
    }
    value["namespaces"]["control"]["hard"]["pods"] = "999"
    supplied["profile"]["spec"]["namespace_bindings"]["control"] = "changed"
    assert result.values == json.loads(result.canonical_bytes)
    assert result.values["namespaces"]["control"]["name"] == "fixture-control"
    assert result.values != value


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner_id", "other"),
        ("cluster_binding", "other"),
        ("unit_id", "core"),
        ("mode", "reuse"),
        ("mode", "reference"),
        ("site_binding_id", "site"),
        ("namespace", "fixture-data"),
        ("release_name", ""),
        ("release_name", "UPPER"),
        ("release_name", "x" * 54),
        ("release_name", "name\n"),
        ("instance_id", ""),
        ("instance_id", "x" * 513),
        ("instance_id", "id\n"),
    ],
)
def test_adapter_rejects_invalid_coordinates(field, value):
    supplied = inputs()
    supplied["instance"][field] = value
    with pytest.raises(ValueError, match="^foundation_chart_inputs$"):
        compile_foundation_values(**supplied)


@pytest.mark.parametrize(
    "mutation",
    ["deployment", "missing", "extra", "overlap", "reserved", "invalid_namespace", "unsafe_quota"],
)
def test_adapter_preserves_profile_and_closed_instance_boundary(mutation):
    supplied = inputs()
    if mutation == "deployment":
        supplied["deployment_id"] = "other"
    elif mutation == "missing":
        del supplied["instance"]["artifact_bindings"]
    elif mutation == "extra":
        supplied["instance"]["adopt"] = True
    elif mutation == "overlap":
        supplied["profile"]["spec"]["namespace_bindings"]["data"] = "fixture-control"
    elif mutation == "reserved":
        supplied["profile"]["spec"]["namespace_bindings"]["data"] = (
            supplied["profile"]["spec"]["project_execution"]["namespace_prefix"] + "-one"
        )
    elif mutation == "invalid_namespace":
        supplied["profile"]["spec"]["namespace_bindings"]["data"] = "bad\n"
    else:
        supplied["profile"]["spec"]["namespace_quotas"]["data"]["nonterminal_pods"] = True
    with pytest.raises(ValueError, match="^foundation_chart_inputs$"):
        compile_foundation_values(**supplied)


@pytest.mark.parametrize(
    "mutation",
    [
        "empty",
        "extra",
        "missing",
        "namespace_extra",
        "hard_extra",
        "numeric_quantity",
        "missing_role",
    ],
)
def test_chart_values_schema_is_closed_at_every_object(mutation):
    value = compile_foundation_values(**inputs()).values
    if mutation == "empty":
        value = {}
    elif mutation == "extra":
        value["adopt"] = True
    elif mutation == "missing":
        del value["release_name"]
    elif mutation == "namespace_extra":
        value["namespaces"]["data"]["podSecurity"] = "privileged"
    elif mutation == "hard_extra":
        value["namespaces"]["data"]["hard"]["count/secrets"] = "5"
    elif mutation == "numeric_quantity":
        value["namespaces"]["data"]["hard"]["pods"] = 1
    else:
        del value["namespaces"]["temporal"]
    with pytest.raises(ValidationError):
        Draft7Validator(json.loads((CHART / "values.schema.json").read_text())).validate(value)


def test_chart_default_is_empty_and_package_inventory_is_explicit():
    expected = {
        "Chart.yaml",
        "values.yaml",
        "values.schema.json",
        "README.md",
        "templates/_helpers.tpl",
        "templates/NOTES.txt",
        "templates/namespaces.yaml",
        "templates/quotas.yaml",
        "templates/network-policies.yaml",
    }
    assert {str(p.relative_to(CHART)) for p in CHART.rglob("*") if p.is_file()} == expected
    assert json.loads((CHART / "values.yaml").read_text()) == {}
    chart = (CHART / "Chart.yaml").read_text()
    assert "apiVersion: v2\n" in chart and "version: 0.1.0-dev.1\n" in chart
    assert "dependencies:" not in chart
    for name in expected:
        assert (
            "data/charts/aep-foundation/" + name
            in (PROJECT / "deployment/pyproject.toml").read_text()
        )
        assert (
            "src/aep_deployment/data/charts/aep-foundation/" + name
            in (PROJECT / "deployment/MANIFEST.in").read_text()
        )


@pytest.mark.parametrize("mutation", ["valid", "missing", "tampered", "duplicate", "undeclared"])
def test_existing_smoke_source_archive_chart_bytes_and_closed_inventory(tmp_path, mutation):
    smoke = runpy.run_path(str(PROJECT / "deployment/scripts/smoke-wheel.py"))
    resources = {
        name: (PROJECT / "deployment/src/aep_deployment" / name).read_bytes()
        for name in smoke["CHART_RESOURCES"]
    }
    assert len(resources) == 9
    archive = tmp_path / "source.tar.gz"
    entries = list(resources.items())
    if mutation == "missing":
        entries.pop()
    elif mutation == "tampered":
        entries[0] = (entries[0][0], b"different chart metadata")
    elif mutation == "duplicate":
        entries.append(entries[0])
    elif mutation == "undeclared":
        entries.append(("data/charts/aep-foundation/templates/workload.yaml", b"{}"))
    with tarfile.open(archive, "w:gz") as bundle:
        for name, content in entries:
            member = tarfile.TarInfo("aep-deployment/src/aep_deployment/" + name)
            member.size = len(content)
            bundle.addfile(member, io.BytesIO(content))
    if mutation == "valid":
        smoke["verify_source_archive"](archive, "aep-deployment", resources)
    else:
        with pytest.raises(RuntimeError):
            smoke["verify_source_archive"](archive, "aep-deployment", resources)


@pytest.mark.parametrize("field", ["deployment_id", "owner_id", "cluster_binding", "instance_id"])
@pytest.mark.parametrize("control", ["\x00", "\x1f", "\x7f", "\n"])
def test_identity_schema_rejects_control_characters_including_final_newline(field, control):
    value = compile_foundation_values(**inputs()).values
    value[field] = "explicit" + control
    with pytest.raises(ValidationError):
        Draft7Validator(json.loads((CHART / "values.schema.json").read_text())).validate(value)


@pytest.fixture
def helm(tmp_path):
    executable = os.environ.get("AEP_HELM_EXECUTABLE")
    if executable is None:
        pytest.skip("Set AEP_HELM_EXECUTABLE for actual offline Helm component proof")
    binary = Path(executable)
    assert binary.is_absolute() and binary.is_file()
    environment = {
        "PATH": os.defpath,
        "HOME": str(tmp_path),
        "HELM_CONFIG_HOME": str(tmp_path / "config"),
        "HELM_CACHE_HOME": str(tmp_path / "cache"),
        "HELM_DATA_HOME": str(tmp_path / "data"),
        "KUBECONFIG": str(tmp_path / "no-cluster"),
    }

    def run(*args):
        return subprocess.run(
            [str(binary), *map(str, args)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    return run


def render(helm, tmp_path, supplied=None, *, chart=CHART):
    supplied = inputs() if supplied is None else supplied
    compiled = compile_foundation_values(**supplied)
    values = tmp_path / "values.json"
    values.write_bytes(compiled.canonical_bytes)
    result = helm(
        "template",
        supplied["instance"]["release_name"],
        chart,
        "--namespace",
        supplied["instance"]["namespace"],
        "--values",
        values,
    )
    assert result.returncode == 0, result.stderr
    # JSON documents are also YAML; Helm emits source comments and document separators.
    assert len(result.stdout.encode()) <= 128 * 1024
    documents = [
        "\n".join(line for line in doc.splitlines() if not line.startswith("#"))
        for doc in re.split(r"(?m)^---\s*$", result.stdout)
    ]
    objects = [json.loads(document) for document in documents if document.strip()]
    assert len(objects) == 14 and all(type(obj) is dict for obj in objects)
    return objects, result.stdout


def test_helm_actual_fourteen_objects_and_existing_ownership_boundary(helm, tmp_path):
    supplied = inputs()
    objects, raw = render(helm, tmp_path, supplied)
    assert render(helm, tmp_path, supplied)[1] == raw
    assert len(objects) == 14
    assert {
        kind: sum(o["kind"] == kind for o in objects) for kind in {o["kind"] for o in objects}
    } == {"Namespace": 4, "ResourceQuota": 5, "NetworkPolicy": 5}
    namespaces = set(supplied["profile"]["spec"]["namespace_bindings"].values())
    control = supplied["profile"]["spec"]["namespace_bindings"]["control"]
    chart_namespaces = namespaces - {control}
    assert {o["metadata"]["name"] for o in objects if o["kind"] == "Namespace"} == chart_namespaces
    for kind in ("ResourceQuota", "NetworkPolicy"):
        assert {o["metadata"]["namespace"] for o in objects if o["kind"] == kind} == namespaces
    quotas = compile_profile(supplied["profile"])["namespace_resource_quotas"]
    for row in objects:
        assert row["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"
        assert not any(
            k.partition("/")[0] == "pod-security.kubernetes.io" for k in row["metadata"]["labels"]
        )
        if row["kind"] == "ResourceQuota":
            expected = next(
                q for q in quotas if q["metadata"]["namespace"] == row["metadata"]["namespace"]
            )
            assert row["metadata"]["name"] == expected["metadata"]["name"]
            assert row["spec"] == expected["spec"]
        elif row["kind"] == "NetworkPolicy":
            assert row["apiVersion"] == "networking.k8s.io/v1"
            assert row["metadata"]["name"] == "aep-foundation-default-deny"
            assert row["spec"] == {
                "podSelector": {},
                "policyTypes": ["Ingress", "Egress"],
                "ingress": [],
                "egress": [],
            }
    owner = supplied["instance"]
    rendered = {
        "objects": [{"owner_instance_id": owner["instance_id"], "object": obj} for obj in objects],
        "kind_scopes": {
            ("", "v1", "Namespace"): "Cluster",
            ("", "v1", "ResourceQuota"): "Namespaced",
            ("networking.k8s.io", "v1", "NetworkPolicy"): "Namespaced",
        },
    }
    grants = {
        (owner["cluster_binding"], "", "Namespace", "", name): owner["instance_id"]
        for name in chart_namespaces
    }
    normalized = normalize_owned_resources(
        profile=freeze(supplied["profile"]),
        deployment_id=supplied["deployment_id"],
        instances=freeze([owner]),
        rendered=freeze(rendered),
        cluster_owners=grants,
        observations=None,
    )
    assert len(normalized) == 14
    assert {x["namespace"] for x in normalized} == namespaces | {""}


@pytest.mark.parametrize(
    "mutation",
    [
        "empty",
        "extra",
        "missing",
        "release",
        "release_namespace",
        "control",
        "duplicate",
        "reserved",
        "prefix",
    ],
)
def test_helm_rejects_invalid_values_and_coordinates(helm, tmp_path, mutation):
    value = compile_foundation_values(**inputs()).values
    release, namespace = value["release_name"], value["release_namespace"]
    if mutation == "empty":
        value = {}
    elif mutation == "extra":
        value["adopt"] = True
    elif mutation == "missing":
        del value["namespaces"]["data"]["hard"]["pods"]
    elif mutation == "release":
        release = "other"
    elif mutation == "release_namespace":
        namespace = "other"
    elif mutation == "control":
        value["release_namespace"] = namespace = "other"
    elif mutation == "duplicate":
        value["namespaces"]["data"]["name"] = value["namespaces"]["control"]["name"]
    elif mutation == "reserved":
        value["namespaces"]["data"]["name"] = value["project_namespace_prefix"] + "-one"
    else:
        value["namespaces"]["data"]["name"] = value["project_namespace_prefix"]
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(value))
    result = helm("template", release, CHART, "--namespace", namespace, "--values", path)
    assert result.returncode != 0
    assert not result.stdout
    assert "cannot compile" not in result.stderr and "invalid escape" not in result.stderr
    if mutation in {"empty", "extra", "missing"}:
        assert "values don't meet the specifications" in result.stderr
        if mutation == "extra":
            assert "adopt" in result.stderr, result.stderr
        else:
            assert "missing" in result.stderr, result.stderr
            assert ("pods" if mutation == "missing" else "release_name") in result.stderr
    elif mutation in {"release", "release_namespace"}:
        assert "foundation release coordinates do not match values" in result.stderr
    elif mutation == "control":
        assert "foundation release namespace must be control" in result.stderr
    else:
        assert "foundation namespaces overlap or use the reserved project prefix" in result.stderr


@pytest.mark.parametrize("field", ["deployment_id", "owner_id", "cluster_binding", "instance_id"])
@pytest.mark.parametrize("control", ["\x00", "\x1f", "\x7f", "\n"])
def test_helm_identity_schema_rejects_control_characters(helm, tmp_path, field, control):
    value = compile_foundation_values(**inputs()).values
    value[field] = "explicit" + control
    path = tmp_path / "control.json"
    path.write_text(json.dumps(value))
    result = helm(
        "template",
        value["release_name"],
        CHART,
        "--namespace",
        value["release_namespace"],
        "--values",
        path,
    )
    assert result.returncode != 0 and not result.stdout
    assert "values don't meet the specifications" in result.stderr and field in result.stderr
    assert "cannot compile" not in result.stderr and "invalid escape" not in result.stderr


def test_helm_packaged_archive_has_exact_chart_bytes_and_same_render(helm, tmp_path):
    result = helm("package", CHART, "--destination", tmp_path)
    assert result.returncode == 0, result.stderr
    archive = tmp_path / "aep-foundation-0.1.0-dev.1.tgz"
    with tarfile.open(archive, "r:gz") as package:
        files = {
            m.name.removeprefix("aep-foundation/"): package.extractfile(m).read()
            for m in package.getmembers()
            if m.isfile()
        }
    # Helm may serialize Chart.yaml metadata while packaging. All other payloads stay exact.
    assert set(files) == {str(p.relative_to(CHART)) for p in CHART.rglob("*") if p.is_file()}
    for name, raw in files.items():
        if name != "Chart.yaml":
            assert raw == (CHART / name).read_bytes()
    source_metadata, archive_metadata = helm("show", "chart", CHART), helm("show", "chart", archive)
    assert source_metadata.returncode == archive_metadata.returncode == 0
    assert source_metadata.stdout == archive_metadata.stdout
    assert render(helm, tmp_path, chart=archive)[0] == render(helm, tmp_path)[0]


def test_helm_strict_lint_with_explicit_lint_release(helm, tmp_path):
    supplied = inputs()
    supplied["instance"]["release_name"] = "test-release"
    values = tmp_path / "lint-values.json"
    values.write_bytes(compile_foundation_values(**supplied).canonical_bytes)
    result = helm(
        "lint",
        CHART,
        "--strict",
        "--namespace",
        supplied["instance"]["namespace"],
        "--values",
        values,
    )
    assert result.returncode == 0, result.stdout + result.stderr
