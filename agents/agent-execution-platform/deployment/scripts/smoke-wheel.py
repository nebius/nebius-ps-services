"""Build and validate the installed artifact outside the source checkout."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from email.parser import Parser
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

PACKAGE = "aep_deployment"
CHART_RESOURCES: tuple[str, ...] = tuple(
    "data/charts/aep-foundation/" + name
    for name in (
        "Chart.yaml",
        "values.yaml",
        "values.schema.json",
        "README.md",
        "templates/_helpers.tpl",
        "templates/NOTES.txt",
        "templates/namespaces.yaml",
        "templates/quotas.yaml",
        "templates/network-policies.yaml",
    )
)
WORKER_CHART_RESOURCES: tuple[str, ...] = tuple(
    "data/charts/aep-workers/" + name
    for name in (
        "Chart.yaml",
        "values.yaml",
        "values.schema.json",
        "README.md",
        "templates/_helpers.tpl",
        "templates/NOTES.txt",
        "templates/deployment.yaml",
        "templates/serviceaccount.yaml",
    )
)
RESOURCES: tuple[str, ...] = (
    "data/domain.schema.json",
    "data/packaging.schema.json",
    "data/deployment.schema.json",
    "data/deployment-plan.schema.json",
    *CHART_RESOURCES,
    *WORKER_CHART_RESOURCES,
)

VERIFY = r"""
import hashlib, importlib, importlib.metadata, importlib.resources, json, os, pathlib, re, subprocess, sys, tarfile
from types import MappingProxyType
package, name, version, resources, runtime_inputs, helm_executable = json.loads(sys.argv[1])
module = importlib.import_module(package)
locations = list(getattr(module, '__path__', ()))
if getattr(module, '__file__', None):
    locations.append(module.__file__)
assert locations, 'package has no import origin'
assert all(pathlib.Path(p).resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
           for p in locations), 'import escaped the artifact environment'
assert importlib.metadata.version(name) == version, 'distribution version mismatch'
for resource, expected_sha256 in resources.items():
    path = importlib.resources.files(package).joinpath(resource)
    assert path.is_file(), resource
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha256, resource
from aep_deployment.selection import select_workloads, WorkloadSelection, _catalog
assert WorkloadSelection.__dataclass_fields__['qualified_for_runtime'].default is False
for catalog in ('packaging', 'deployment'):
    try:
        _catalog({}, catalog)
    except ValueError as exc:
        assert str(exc) == 'selection_catalog', 'catalog schema consumer failed'
    else:
        raise AssertionError('catalog schema accepted an invalid catalog')
try:
    select_workloads(profile={}, packaging_catalog={}, deployment_catalog={}, selected_workload_ids=[])
except ValueError as exc:
    assert str(exc) == 'selection_profile', 'selection schema consumer failed'
else:
    raise AssertionError('selection accepted an invalid profile')
from aep_deployment.domain_storage import validate_binding
try:
    validate_binding({})
except ValueError as exc:
    assert str(exc) == 'Invalid domain storage binding', 'schema consumer failed'
else:
    raise AssertionError('schema validation did not reject an invalid binding')
from aep_deployment.plan import normalize_owned_resources
from jsonschema import Draft202012Validator, ValidationError
plan_schema = json.loads(importlib.resources.files(package).joinpath('data/deployment-plan.schema.json').read_bytes())
Draft202012Validator.check_schema(plan_schema)
try:
    Draft202012Validator(plan_schema).validate({})
except ValidationError:
    pass
else:
    raise AssertionError('installed complete-plan schema accepted an empty plan')
profile = {'metadata': {'name': 'smoke', 'owner': 'owner'}, 'spec': {
    'cluster_binding': 'cluster', 'namespace_bindings': {'control': 'control'},
    'project_execution': {'namespace_prefix': 'aep-project'},
    'installation': {'operators': (), 'kubernetes_sites': ()},
}}
instance = dict(instance_id='core', unit_id='core', mode='install',
    cluster_binding='cluster', namespace='control', release_name='core', owner_id='owner',
    ownership_evidence_ref=None, release_manifest_digest='a' * 64, artifact_bindings={},
    values_digest='b' * 64, needs=(), postcondition_ids=(), site_binding_id=None,
    configuration_digest='c' * 64, build_id=None)
result = normalize_owned_resources(profile=profile, deployment_id='smoke',
    instances=(instance,), cluster_owners={}, observations=None, rendered={
        'kind_scopes': {('', 'v1', 'ConfigMap'): 'Namespaced'},
        'objects': ({'owner_instance_id': 'core', 'object': {
            'apiVersion': 'v1', 'kind': 'ConfigMap',
            'metadata': {'name': 'settings', 'namespace': 'control'}}},),
    })
assert result == ({'cluster_binding': 'cluster', 'api_group': '', 'kind': 'ConfigMap',
    'namespace': 'control', 'name': 'settings', 'owner_instance_id': 'core'},)
try:
    result[0]['name'] = 'changed'
except TypeError:
    pass
else:
    raise AssertionError('normalized ownership is mutable')
from aep_deployment.runtime_templates import compile_runtime_content
profile_path, manifest_path, output_path = map(pathlib.Path, runtime_inputs)
profile_command = [sys.executable, '-I', '-m', 'aep_deployment.foundation', str(profile_path)]
profile_result = subprocess.run(profile_command, capture_output=True, check=True, timeout=15)
profile_output = json.loads(profile_result.stdout)
assert profile_output['qualified_for_runtime'] is False
assert 'canonical_profile' not in profile_output
assert profile_output['namespace_resource_quotas'] == [
    {'apiVersion': 'v1', 'kind': 'ResourceQuota',
     'metadata': {'name': 'aep-foundation-quota', 'namespace': 'fixture-' + role},
     'spec': {'hard': {
         'requests.cpu': '1000m', 'limits.cpu': '2000m',
         'requests.memory': '1073741824', 'limits.memory': '1073741824',
         'requests.ephemeral-storage': '268435456', 'limits.ephemeral-storage': '536870912',
         'pods': '20', 'count/jobs.batch': '20', 'persistentvolumeclaims': '10',
         'requests.storage': '17179869184'}}}
    for role in ('control', 'integrations', 'data', 'temporal', 'observability')]
missing_quota = json.loads(profile_path.read_bytes())
del missing_quota['spec']['namespace_quotas']
missing_path = profile_path.with_name('missing-namespace-quotas.json')
missing_path.write_text(json.dumps(missing_quota))
rejected_profile = subprocess.run(profile_command[:-1] + [str(missing_path)],
    capture_output=True, check=False, timeout=15)
assert rejected_profile.returncode != 0
assert not rejected_profile.stdout.strip()
from aep_deployment.foundation_chart import CHART, compile_foundation_values
assert CHART.resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
helm_env = {'PATH': os.defpath, 'HOME': str(profile_path.parent),
    'HELM_CONFIG_HOME': str(profile_path.parent / 'helm-config'),
    'HELM_CACHE_HOME': str(profile_path.parent / 'helm-cache'),
    'HELM_DATA_HOME': str(profile_path.parent / 'helm-data'),
    'KUBECONFIG': str(profile_path.parent / 'no-cluster')}
def helm(*args):
    return subprocess.run([helm_executable, *map(str, args)], env=helm_env,
        capture_output=True, check=True, text=True, timeout=30)
helm('package', CHART, '--destination', profile_path.parent)
archives = list(profile_path.parent.glob('*.tgz'))
assert len(archives) == 1
archive = archives[0]
chart_names = {key.removeprefix('data/charts/aep-foundation/')
    for key in resources if key.startswith('data/charts/aep-foundation/')}
assert len(chart_names) == 9
with tarfile.open(archive, 'r:gz') as bundle:
    members = bundle.getmembers()
    assert all(member.isfile() for member in members)
    assert len(members) == len(chart_names)
    assert {member.name for member in members} == {'aep-foundation/' + name for name in chart_names}
    for member in members:
        name = member.name.removeprefix('aep-foundation/')
        if name != 'Chart.yaml':
            assert bundle.extractfile(member).read() == (CHART / name).read_bytes()
assert helm('show', 'chart', CHART).stdout == helm('show', 'chart', archive).stdout
foundation_profile = json.loads(profile_path.read_bytes())
foundation_instance = dict(instance, instance_id='foundation-smoke', unit_id='foundation',
    cluster_binding=foundation_profile['spec']['cluster_binding'],
    namespace=foundation_profile['spec']['namespace_bindings']['control'],
    release_name='smoke-foundation', owner_id=foundation_profile['metadata']['owner'],
    release_manifest_digest=foundation_profile['spec']['release_manifest_digest'],
    artifact_bindings={'chart:aep-foundation': hashlib.sha256(archive.read_bytes()).hexdigest()},
    configuration_digest=foundation_profile['spec']['configuration_digest'])
values = compile_foundation_values(profile=foundation_profile,
    deployment_id=foundation_profile['metadata']['name'], instance=foundation_instance)
assert values.qualified_for_runtime is False
assert values.sha256 == hashlib.sha256(values.canonical_bytes).hexdigest()
assert {row['metadata']['namespace']: row['spec']['hard']
    for row in profile_output['namespace_resource_quotas']} == {
    row['name']: row['hard'] for row in values.values['namespaces'].values()}
foundation_instance['values_digest'] = values.sha256
values_path = profile_path.with_name('foundation-values.json')
values_path.write_bytes(values.canonical_bytes)
def render(chart):
    output = helm('template', foundation_instance['release_name'], chart,
        '--namespace', foundation_instance['namespace'], '--values', values_path).stdout
    assert len(output.encode()) <= 128 * 1024
    docs = ['\n'.join(line for line in doc.splitlines() if not line.startswith('#'))
        for doc in re.split(r'(?m)^---\s*$', output)]
    result = [json.loads(doc) for doc in docs if doc.strip()]
    assert len(result) == 14 and all(type(row) is dict for row in result)
    return result
objects = render(CHART)
assert render(archive) == objects
namespaces = set(foundation_profile['spec']['namespace_bindings'].values())
chart_namespaces = namespaces - {foundation_profile['spec']['namespace_bindings']['control']}
assert {row['kind'] for row in objects} == {'Namespace', 'ResourceQuota', 'NetworkPolicy'}
for kind in ('Namespace', 'ResourceQuota', 'NetworkPolicy'):
    rows = [row for row in objects if row['kind'] == kind]
    expected_namespaces = chart_namespaces if kind == 'Namespace' else namespaces
    assert len(rows) == len(expected_namespaces)
    coordinate = 'name' if kind == 'Namespace' else 'namespace'
    assert {row['metadata'][coordinate] for row in rows} == expected_namespaces
for row in objects:
    assert row['metadata']['annotations']['helm.sh/resource-policy'] == 'keep'
    assert not any(key.startswith('pod-security.kubernetes.io/') for key in row['metadata']['labels'])
    if row['kind'] == 'ResourceQuota':
        expected = next(item for item in profile_output['namespace_resource_quotas']
            if item['metadata']['namespace'] == row['metadata']['namespace'])
        assert row['apiVersion'] == 'v1' and row['metadata']['name'] == 'aep-foundation-quota'
        assert row['spec'] == expected['spec']
    elif row['kind'] == 'NetworkPolicy':
        assert row['apiVersion'] == 'networking.k8s.io/v1'
        assert row['metadata']['name'] == 'aep-foundation-default-deny'
        assert row['spec'] == dict(podSelector={}, policyTypes=['Ingress', 'Egress'], ingress=[], egress=[])
    else:
        assert row['apiVersion'] == 'v1'
def freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: freeze(child) for key, child in value.items()})
    if isinstance(value, list):
        return tuple(map(freeze, value))
    return value
normalized = normalize_owned_resources(profile=freeze(foundation_profile),
    deployment_id=foundation_profile['metadata']['name'], instances=freeze([foundation_instance]),
    rendered=freeze({'objects': [{'owner_instance_id': foundation_instance['instance_id'], 'object': obj}
        for obj in objects], 'kind_scopes': {('', 'v1', 'Namespace'): 'Cluster',
        ('', 'v1', 'ResourceQuota'): 'Namespaced', ('networking.k8s.io', 'v1', 'NetworkPolicy'): 'Namespaced'}}),
    cluster_owners={(foundation_instance['cluster_binding'], '', 'Namespace', '', name):
        foundation_instance['instance_id'] for name in chart_namespaces}, observations=None)
assert len(normalized) == 14
compiled = compile_runtime_content(profile_bytes=profile_path.read_bytes(),
    release_manifest_bytes=manifest_path.read_bytes(), resource_profile_id='runtime-test')
assert compiled.qualified_for_runtime is False
rendered = json.loads(compiled.canonical_bytes)
assert rendered['pod_template']['spec']['containers'][0]['image'].startswith(
    'registry.example.invalid/product/aep-agent-runner@sha256:')
assert 'command' not in rendered['pod_template']['spec']['containers'][0]
assert 'serviceAccountName' not in rendered['pod_template']['spec']
assert rendered['qualified_for_runtime'] is False
command = [sys.executable, '-I', '-m', 'aep_deployment.foundation', str(profile_path),
    '--release-manifest', str(manifest_path), '--resource-profile-id', 'runtime-test',
    '--runtime-content-output', str(output_path)]
completed = subprocess.run(command, capture_output=True, check=True, timeout=15)
assert output_path.read_bytes() == compiled.canonical_bytes
assert json.loads(completed.stdout) == {'sha256': compiled.sha256, 'qualified_for_runtime': False}
from aep_deployment.worker_chart import CHART as WORKER_CHART, compile_worker_values
assert WORKER_CHART.resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
worker_manifest = json.loads(manifest_path.read_bytes())
worker_image = worker_manifest['artifacts'][0]
worker_image.update(name='aep-backend', artifact_id='artifact:backend-smoke',
    catalog_id='image:aep-backend', repository='registry.example.invalid/product/aep-backend')
worker_raw = json.dumps(worker_manifest).encode()
worker_profile = json.loads(profile_path.read_bytes())
worker_profile['spec']['release_manifest_digest'] = hashlib.sha256(worker_raw).hexdigest()
worker_instance = dict(foundation_instance, instance_id='workers-smoke', unit_id='workers',
    release_name='smoke-workers', build_id='smoke-build',
    release_manifest_digest=worker_profile['spec']['release_manifest_digest'],
    artifact_bindings={'image:aep-backend': 'artifact:backend-smoke'})
worker_values = compile_worker_values(profile=worker_profile,
    deployment_id=worker_profile['metadata']['name'], instance=worker_instance,
    release_manifest_bytes=worker_raw, environment_id='smoke-only',
    resource_profile_id='control-test', service_account_name='smoke-case-worker',
    issuer_config_map='smoke-public-issuer')
assert worker_values.qualified_for_runtime is False
assert worker_values.sha256 == hashlib.sha256(worker_values.canonical_bytes).hexdigest()
assert worker_values.values['inputs']['artifact_id'] == 'artifact:backend-smoke'
assert worker_values.values['inputs']['release_manifest_sha256'] == hashlib.sha256(worker_raw).hexdigest()
helm('package', WORKER_CHART, '--destination', profile_path.parent)
worker_archives = list(profile_path.parent.glob('aep-workers-*.tgz'))
assert len(worker_archives) == 1
worker_archive = worker_archives[0]
worker_names = {key.removeprefix('data/charts/aep-workers/')
    for key in resources if key.startswith('data/charts/aep-workers/')}
assert len(worker_names) == 8
with tarfile.open(worker_archive, 'r:gz') as bundle:
    members = bundle.getmembers()
    assert all(member.isfile() for member in members) and len(members) == 8
    assert {member.name for member in members} == {'aep-workers/' + name for name in worker_names}
    for member in members:
        name = member.name.removeprefix('aep-workers/')
        if name != 'Chart.yaml':
            assert bundle.extractfile(member).read() == (WORKER_CHART / name).read_bytes()
assert helm('show', 'chart', WORKER_CHART).stdout == helm('show', 'chart', worker_archive).stdout
worker_values_path = profile_path.with_name('worker-values.json')
worker_values_path.write_bytes(worker_values.canonical_bytes)
def worker_render(chart):
    output = helm('template', worker_instance['release_name'], chart,
        '--namespace', worker_instance['namespace'], '--values', worker_values_path).stdout
    assert len(output.encode()) <= 128 * 1024
    docs = ['\n'.join(line for line in doc.splitlines() if not line.startswith('#'))
        for doc in re.split(r'(?m)^---\s*$', output)]
    return [json.loads(doc) for doc in docs if doc.strip()]
worker_objects = worker_render(WORKER_CHART)
assert worker_render(worker_archive) == worker_objects
assert len(worker_objects) == 2
assert {row['kind'] for row in worker_objects} == {'Deployment', 'ServiceAccount'}
worker_pod = next(row for row in worker_objects if row['kind'] == 'Deployment')['spec']['template']['spec']
worker_sa = next(row for row in worker_objects if row['kind'] == 'ServiceAccount')
assert worker_pod['serviceAccountName'] == worker_sa['metadata']['name'] == 'smoke-case-worker'
assert worker_sa['automountServiceAccountToken'] is False
assert worker_pod['automountServiceAccountToken'] is False
assert worker_pod['securityContext'] == {'runAsNonRoot': True, 'runAsUser': 65532,
    'runAsGroup': 65532, 'seccompProfile': {'type': 'RuntimeDefault'}}
assert len(worker_pod['containers']) == 1 and 'initContainers' not in worker_pod
worker_container = worker_pod['containers'][0]
assert worker_container['image'] == worker_values.values['image']
assert worker_container['resources'] == worker_values.values['resources']
assert worker_container['securityContext'] == {'readOnlyRootFilesystem': True,
    'allowPrivilegeEscalation': False, 'privileged': False, 'capabilities': {'drop': ['ALL']}}
worker_command = ['/opt/aep/venv/bin/python', '-I', '-B', '-m', 'ai_support.case_worker']
assert worker_container['command'] == worker_command + ['run']
assert worker_container['livenessProbe'] == {'exec': {'command': worker_command + ['live']}, 'timeoutSeconds': 2}
assert worker_container['readinessProbe'] == {'exec': {'command': worker_command + ['ready']}, 'timeoutSeconds': 2}
assert worker_pod['volumes'] == [
    {'name': 'aep-worker-identity', 'emptyDir': {'medium': 'Memory', 'sizeLimit': '1Mi'}},
    {'name': 'aep-worker-trust', 'configMap': {'name': 'smoke-public-issuer',
        'defaultMode': 292, 'items': [{'key': 'issuer.pem', 'path': 'issuer.pem'}]}}]
assert worker_container['volumeMounts'] == [
    {'name': 'aep-worker-identity', 'mountPath': '/run/aep/worker-identity', 'readOnly': False},
    {'name': 'aep-worker-trust', 'mountPath': '/run/aep/worker-trust/issuer.pem',
        'subPath': 'issuer.pem', 'readOnly': True}]
manifest_path.write_bytes(manifest_path.read_bytes() + b' ')
rejected = subprocess.run(command, capture_output=True, check=False, timeout=15)
assert rejected.returncode == 2
assert output_path.read_bytes() == compiled.canonical_bytes
"""


def run(args: list[str], *, cwd: Path, env: dict[str, str]) -> None:
    subprocess.run(args, cwd=cwd, env=env, check=True, timeout=180)


def package_member(path: PurePosixPath) -> bool:
    return not any(part.startswith(".") or part == "__pycache__" for part in path.parts) and (
        path.suffix in {".py", ".pyi"} or path.name == "py.typed" or path.as_posix() in RESOURCES
    )


def verify_source_archive(path: Path, distribution: str, resources: dict[str, bytes]) -> None:
    egg_info = re.sub(r"[-_.]+", "_", distribution) + ".egg-info"
    with tarfile.open(path) as archive:
        roots = {PurePosixPath(member.name).parts[0] for member in archive}
        if len(roots) != 1:
            raise RuntimeError("Expected one source archive root")
        for member in archive:
            parts = PurePosixPath(member.name).parts
            if member.name.startswith("/") or ".." in parts:
                raise RuntimeError("Unsafe source archive path")
            if member.isdir():
                continue
            if not member.isfile():
                raise RuntimeError("Non-regular source archive member")
            relative = PurePosixPath(*parts[1:])
            name = relative.as_posix()
            allowed = (
                name
                in {
                    "pyproject.toml",
                    "MANIFEST.in",
                    "README.md",
                    "PKG-INFO",
                    "setup.cfg",
                    "scripts/smoke-wheel.py",
                }
                or len(relative.parts) == 1
                and re.fullmatch(r"(?:LICENSE|COPYING|NOTICE)(?:\..+)?", name)
                or relative.is_relative_to(f"src/{PACKAGE}")
                and package_member(relative.relative_to(f"src/{PACKAGE}"))
                or relative.is_relative_to(f"src/{egg_info}")
                or relative.is_relative_to("tests")
                and relative.suffix == ".py"
            )
            if not allowed:
                raise RuntimeError(f"Unexpected source archive member: {name}")
        root = next(iter(roots))
        for name, expected in resources.items():
            members = [m for m in archive.getmembers() if m.name == f"{root}/src/{PACKAGE}/{name}"]
            if len(members) != 1:
                raise RuntimeError("Source archive resource differs from source")
            stream = archive.extractfile(members[0])
            if stream is None or stream.read() != expected:
                raise RuntimeError("Source archive resource differs from source")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    metadata = tomllib.loads((project / "pyproject.toml").read_text())
    helm_value = os.environ.get("AEP_HELM_EXECUTABLE", "")
    helm = Path(helm_value)
    if (
        not helm_value
        or not helm.is_absolute()
        or not helm.is_file()
        or not os.access(helm, os.X_OK)
    ):
        raise RuntimeError("Set AEP_HELM_EXECUTABLE to an explicit verified local Helm executable")
    resources = {name: (project / "src" / PACKAGE / name).read_bytes() for name in RESOURCES}
    env = os.environ.copy()
    # Keep index credentials in their intended environment; discard import/venv leakage.
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="wheel-smoke-") as directory:
        temporary = Path(directory).resolve()
        dist = temporary / "dist"
        # Default build creates an sdist, then a wheel in fresh extracted staging.
        run([sys.executable, "-m", "build", "--outdir", str(dist)], cwd=project, env=env)
        sources = list(dist.glob("*.tar.gz"))
        if len(sources) != 1:
            raise RuntimeError("Expected exactly one freshly built source distribution")
        verify_source_archive(sources[0], metadata["project"]["name"], resources)
        wheels = list(dist.glob("*.whl"))
        if len(wheels) != 1:
            raise RuntimeError("Expected exactly one freshly built wheel")
        with ZipFile(wheels[0]) as archive:
            for module in (
                "runtime_templates.py",
                "foundation.py",
                "selection.py",
                "foundation_chart.py",
                "worker_chart.py",
                "plan.py",
            ):
                if (
                    archive.read(f"{PACKAGE}/{module}")
                    != (project / "src" / PACKAGE / module).read_bytes()
                ):
                    raise RuntimeError("Runtime compiler artifact differs from source")
            for name, expected in resources.items():
                member = f"{PACKAGE}/{name}"
                if archive.namelist().count(member) != 1 or archive.read(member) != expected:
                    raise RuntimeError("Wheel resource differs from source")
            entries = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
            if len(entries) != 1:
                raise RuntimeError("Expected one wheel METADATA file")
            metadata_root = entries[0].split("/")[0]
            for name in archive.namelist():
                path = PurePosixPath(name)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or path.parts[0] not in {PACKAGE, metadata_root}
                ):
                    raise RuntimeError(f"Unexpected wheel member: {name}")
                if (
                    path.parts[0] == PACKAGE
                    and not name.endswith("/")
                    and not package_member(PurePosixPath(*path.parts[1:]))
                ):
                    raise RuntimeError(f"Undeclared package resource: {name}")
            wheel_metadata = Parser().parsestr(archive.read(entries[0]).decode())
        environment = temporary / "environment"
        env["UV_PROJECT_ENVIRONMENT"] = str(environment)
        run(
            ["uv", "sync", "--locked", "--no-install-project", "--no-default-groups"],
            cwd=project,
            env=env,
        )
        binaries = environment / ("Scripts" if os.name == "nt" else "bin")
        python = binaries / ("python.exe" if os.name == "nt" else "python")
        run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                str(python),
                "--no-deps",
                "--no-index",
                str(wheels[0]),
            ],
            cwd=temporary,
            env=env,
        )
        fixtures = json.loads((project.parent / "docs/contracts/fixtures/domain.json").read_text())[
            "fixtures"
        ]
        profile = next(row["value"] for row in fixtures if row["name"] == "DeploymentProfile-valid")
        profile["spec"]["namespace_bindings"] = {
            key: "fixture-" + key for key in profile["spec"]["namespace_bindings"]
        }
        manifest = next(row["value"] for row in fixtures if row["name"] == "ReleaseManifest-valid")
        image = next(row for row in manifest["artifacts"] if row["kind"] == "image")
        image.update(
            name="aep-agent-runner",
            artifact_id="image:aep-agent-runner",
            catalog_id="image:aep-agent-runner",
            repository="registry.example.invalid/product/aep-agent-runner",
        )
        manifest["artifacts"] = [image]
        raw_manifest = json.dumps(manifest).encode()
        profile["spec"]["release_manifest_digest"] = hashlib.sha256(raw_manifest).hexdigest()
        profile_path = temporary / "profile.json"
        manifest_path = temporary / "manifest.json"
        profile_path.write_text(json.dumps(profile))
        manifest_path.write_bytes(raw_manifest)
        payload = json.dumps(
            [
                PACKAGE,
                metadata["project"]["name"],
                wheel_metadata["Version"],
                {name: hashlib.sha256(content).hexdigest() for name, content in resources.items()},
                [str(profile_path), str(manifest_path), str(temporary / "runtime-content.json")],
                str(helm),
            ]
        )
        run([str(python), "-I", "-c", VERIFY, payload], cwd=temporary, env=env)
        for script in metadata["project"].get("scripts", {}):
            command = binaries / (script + ".exe" if os.name == "nt" else script)
            run([str(command), "--help"], cwd=temporary, env=env)
        print("Installed-wheel smoke passed")


if __name__ == "__main__":
    main()
