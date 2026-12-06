"""Native offline Helm rendering; no Kubernetes installation or capacity claim."""

import copy
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

import pytest
import yaml

from ai_support.chart_archives import ChartInspector

CHART = Path(__file__).resolve().parents[1]
ROOT = CHART.parents[2]
ROLES = ("control", "data", "integrations", "observability", "temporal")


def values():
    return dict(
        deployment_id="example-deployment",
        owner_id="example-owner",
        instance_id="foundation",
        cluster_binding="example-cluster",
        release_manifest_digest="a" * 64,
        configuration_digest="b" * 64,
        release_name="example-foundation",
        bootstrap_namespace="example-bootstrap",
        operator_namespaces=["example-operators"],
        project_namespace_prefix="example-project",
        namespace_bindings={role: "example-" + role for role in ROLES},
        quotas={
            role: dict(
                requests_cpu_millis=1000,
                limits_cpu_millis=2000,
                requests_memory_mib=512,
                limits_memory_mib=1024,
                storage_gib=10,
                pods=10,
                persistent_volume_claims=5,
            )
            for role in ROLES
        },
    )


@pytest.fixture(scope="module")
def helm(tmp_path_factory):
    executable = os.environ.get("AEP_HELM_EXECUTABLE") or shutil.which("helm")
    assert executable, "Helm 4.3.2 is required for the explicit chart verification lane"
    executable = Path(executable).resolve(strict=True)
    fingerprint = hashlib.sha256(executable.read_bytes()).hexdigest()
    directory = tmp_path_factory.mktemp("isolated-helm")
    config = directory / "kubeconfig"
    config.write_text(
        "apiVersion: v1\nkind: Config\nclusters: []\ncontexts: []\nusers: []\ncurrent-context: ''\n"
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("HELM_") and key != "KUBECONFIG"
    }
    env["KUBECONFIG"] = str(config)
    for key in ("HELM_CACHE_HOME", "HELM_CONFIG_HOME", "HELM_DATA_HOME", "HELM_PLUGINS"):
        env[key] = str(directory / key.lower())

    def run(*args):
        return subprocess.run(
            [str(executable), *args],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    version = run("version", "--template", "{{.Version}}")
    assert version.returncode == 0 and version.stdout.strip() == "v4.3.2"
    yield run
    assert hashlib.sha256(executable.read_bytes()).hexdigest() == fingerprint


def render(helm, tmp_path, settings=None, *, release=None, namespace=None, archive=None):
    settings = values() if settings is None else settings
    path = tmp_path / "values.json"
    path.write_text(json.dumps(settings))
    return helm(
        "template",
        release or settings["release_name"],
        str(archive or CHART),
        "--namespace",
        namespace or settings["namespace_bindings"]["control"],
        "--values",
        str(path),
    )


def test_renders_only_explicit_namespaces_and_quotas(helm, tmp_path):
    result = render(helm, tmp_path)
    assert result.returncode == 0, result.stderr
    objects = list(yaml.safe_load_all(result.stdout))
    assert len(objects) == 10
    namespaces = {item["metadata"]["name"] for item in objects if item["kind"] == "Namespace"}
    assert namespaces == set(values()["namespace_bindings"].values())
    assert {item["kind"] for item in objects} == {"Namespace", "ResourceQuota"}
    for item in objects:
        assert item["apiVersion"] == "v1"
        annotations = item["metadata"]["annotations"]
        assert annotations["helm.sh/resource-policy"] == "keep"
        assert annotations["aep/deployment-id"] == "example-deployment"
        assert annotations["aep/owner-id"] == "example-owner"
        assert annotations["aep/instance-id"] == "foundation"
        assert "helm.sh/hook" not in annotations
        assert item["metadata"]["labels"]["app.kubernetes.io/instance"] == "example-foundation"
        if item["kind"] == "ResourceQuota":
            assert item["metadata"]["namespace"] in namespaces
            assert item["spec"]["hard"] == {
                "requests.cpu": "1000m",
                "limits.cpu": "2000m",
                "requests.memory": "512Mi",
                "limits.memory": "1024Mi",
                "requests.storage": "10Gi",
                "pods": "10",
                "persistentvolumeclaims": "5",
            }
    assert render(helm, tmp_path).stdout == result.stdout


@pytest.mark.parametrize(
    "case",
    [
        "alias",
        "bootstrap",
        "operator",
        "project",
        "project_exact",
        "cpu",
        "memory",
        "extra",
        "secret",
        "missing_quota",
        "negative",
        "oversized",
        "namespace",
        "digest",
    ],
)
def test_rejects_unsafe_or_incomplete_values(helm, tmp_path, case):
    settings = values()
    assert render(helm, tmp_path, settings).returncode == 0
    if case == "alias":
        settings["namespace_bindings"]["data"] = settings["namespace_bindings"]["control"]
    elif case in {"bootstrap", "operator", "project", "project_exact"}:
        settings["namespace_bindings"]["data"] = {
            "bootstrap": settings["bootstrap_namespace"],
            "operator": settings["operator_namespaces"][0],
            "project": settings["project_namespace_prefix"] + "-one",
            "project_exact": settings["project_namespace_prefix"],
        }[case]
    elif case in {"cpu", "memory"}:
        field = "requests_cpu_millis" if case == "cpu" else "requests_memory_mib"
        settings["quotas"]["data"][field] = 100000
    elif case in {"extra", "secret"}:
        settings[case] = "unsupported"
    elif case == "missing_quota":
        del settings["quotas"]["data"]
    elif case in {"negative", "oversized"}:
        settings["quotas"]["data"]["pods"] = -1 if case == "negative" else 2**40
    elif case == "namespace":
        settings["namespace_bindings"]["data"] = "INVALID"
    else:
        settings["configuration_digest"] = "changed"
    assert render(helm, tmp_path, settings).returncode != 0


def test_requires_values_and_exact_release_binding(helm, tmp_path):
    assert helm("template", "unconfigured", str(CHART)).returncode != 0
    assert render(helm, tmp_path, release="other-release").returncode != 0
    assert render(helm, tmp_path, namespace="other-namespace").returncode != 0


def test_zero_quotas_are_explicit_and_never_replaced_by_defaults(helm, tmp_path):
    settings = values()
    settings["quotas"] = {role: dict.fromkeys(settings["quotas"][role], 0) for role in ROLES}
    result = render(helm, tmp_path, settings)
    assert result.returncode == 0, result.stderr
    for item in yaml.safe_load_all(result.stdout):
        if item["kind"] == "ResourceQuota":
            assert set(item["spec"]["hard"].values()) == {"0m", "0Mi", "0Gi", "0"}


def test_annotation_identity_is_quoted_without_changing_object_structure(helm, tmp_path):
    settings = values()
    settings["owner_id"] = 'owner: "quoted" / example'
    result = render(helm, tmp_path, settings)
    assert result.returncode == 0, result.stderr
    objects = list(yaml.safe_load_all(result.stdout))
    assert len(objects) == 10
    for item in objects:
        annotations = item["metadata"]["annotations"]
        assert annotations["aep/owner-id"] == settings["owner_id"]
        assert annotations["aep/cluster-binding"] == settings["cluster_binding"]
        assert annotations["aep/release-manifest-digest"] == settings["release_manifest_digest"]
        assert annotations["aep/configuration-digest"] == settings["configuration_digest"]


def test_native_lint_and_packaged_chart_structure(helm, tmp_path):
    settings = values()
    settings["release_name"] = "test-release"
    path = tmp_path / "lint-values.json"
    path.write_text(json.dumps(settings))
    lint = helm("lint", str(CHART), "--strict", "--namespace", "example-control", "-f", str(path))
    assert lint.returncode == 0, lint.stdout + lint.stderr
    package = helm("package", str(CHART), "--destination", str(tmp_path))
    assert package.returncode == 0, package.stderr
    archive = tmp_path / "aep-foundation-0.1.0.tgz"
    with tarfile.open(archive) as packaged:
        members = packaged.getnames()
        assert not any(
            "/tests/" in name or "__pycache__" in name or name.endswith(".pyc") for name in members
        )
    ChartInspector(time.monotonic() + 5).inspect(
        archive.read_bytes(), dict(name="aep-foundation", version="0.1.0", origin="first_party")
    )
    assert render(helm, tmp_path, archive=archive).stdout == render(helm, tmp_path).stdout


NORMALIZE = """
import json, sys
from pathlib import Path
from types import MappingProxyType
from aep_deployment.plan import normalize_owned_resources
def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(freeze(item) for item in value)
    return value
data = json.loads(Path(sys.argv[1]).read_text())
settings = data['settings']
profile = dict(metadata=dict(name=settings['deployment_id'], owner=settings['owner_id']), spec=dict(
    cluster_binding=settings['cluster_binding'], namespace_bindings=settings['namespace_bindings'],
    project_execution=dict(namespace_prefix=settings['project_namespace_prefix']),
    installation=dict(operators=[], kubernetes_sites=[])))
instance = dict(instance_id=settings['instance_id'], unit_id='foundation', mode='install',
    cluster_binding=settings['cluster_binding'], namespace=settings['namespace_bindings']['control'],
    release_name=settings['release_name'], owner_id=settings['owner_id'], ownership_evidence_ref=None,
    release_manifest_digest=settings['release_manifest_digest'], artifact_bindings={},
    values_digest='c' * 64, needs=[], postcondition_ids=[], site_binding_id=None,
    configuration_digest=settings['configuration_digest'], build_id=None)
grants = {(settings['cluster_binding'], '', 'Namespace', '', name): settings['instance_id']
          for name in data['granted_namespaces']}
rendered = dict(kind_scopes={('', 'v1', 'Namespace'): 'Cluster',
                            ('', 'v1', 'ResourceQuota'): 'Namespaced'},
    objects=[dict(owner_instance_id=settings['instance_id'], object=row) for row in data['objects']])
try:
    result = normalize_owned_resources(profile=freeze(profile), deployment_id=settings['deployment_id'],
        instances=freeze([instance]), cluster_owners=freeze(grants), rendered=freeze(rendered), observations=None)
except ValueError as error:
    print(json.dumps(dict(error=str(error))))
else:
    print(json.dumps(dict(count=len(result))))
"""


def normalize(objects, tmp_path, granted=None):
    settings = values()
    path = tmp_path / "normalization.json"
    path.write_text(
        json.dumps(
            dict(
                settings=settings,
                objects=objects,
                granted_namespaces=list(settings["namespace_bindings"].values())
                if granted is None
                else granted,
            )
        )
    )
    result = subprocess.run(
        [
            "uv",
            "run",
            "--project",
            str(ROOT / "deployment"),
            "--locked",
            "--no-sync",
            "python",
            "-c",
            NORMALIZE,
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return json.loads(result.stdout)


def test_rendered_foundation_passes_ownership_normalizer(helm, tmp_path):
    rendered = render(helm, tmp_path)
    assert rendered.returncode == 0, rendered.stderr
    objects = list(yaml.safe_load_all(rendered.stdout))
    assert normalize(objects, tmp_path) == {"count": 10}
    assert normalize(objects, tmp_path, granted=[]) == {"error": "resource_ownership"}
    foreign = copy.deepcopy(objects)
    next(row for row in foreign if row["kind"] == "ResourceQuota")["metadata"]["namespace"] = (
        "foreign"
    )
    assert normalize(foreign, tmp_path) == {"error": "resource_scope"}
