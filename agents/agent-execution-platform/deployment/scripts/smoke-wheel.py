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
RESOURCES: tuple[str, ...] = (
    "data/domain.schema.json",
    "data/deployment.schema.json",
    "data/packaging.schema.json",
    "data/deployment-plan.schema.json",
)

VERIFY = """
import hashlib, importlib, importlib.metadata, importlib.resources, json, pathlib, sys
package, name, version, resources = json.loads(sys.argv[1])
module = importlib.import_module(package)
locations = list(getattr(module, '__path__', ()))
if getattr(module, '__file__', None):
    locations.append(module.__file__)
assert locations, 'package has no import origin'
assert all(pathlib.Path(p).resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
           for p in locations), 'import escaped the artifact environment'
assert importlib.metadata.version(name) == version, 'distribution version mismatch'
for resource in resources:
    assert importlib.resources.files(package).joinpath(resource).is_file(), resource
from aep_deployment.domain_storage import validate_binding
try:
    validate_binding({})
except ValueError as exc:
    assert str(exc) == 'Invalid domain storage binding', 'schema consumer failed'
else:
    raise AssertionError('schema validation did not reject an invalid binding')
from aep_deployment.plan import normalize_owned_resources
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
from aep_deployment.selection import compile_selection
selection_inputs = json.loads(pathlib.Path(sys.argv[2]).read_text())
for key in ('raw_manifest', 'packaging_catalog_bytes', 'deployment_catalog_bytes'):
    selection_inputs[key] = selection_inputs[key].encode()
selected = compile_selection(**selection_inputs)
assert {'runner', 'sandbox', 'frontend'} <= set(selected.enabled_workload_ids)
assert 'grafana' not in selected.enabled_workload_ids
assert {r['id'] for r in selected.recipes} >= {'credentials', 'runtime-content', 'activation'}
assert not selected.authenticated and not selected.qualified_for_apply
assert not selected.qualified_for_runtime
from aep_deployment.instance_bindings import bind_candidate_instance
profile = selection_inputs['profile']
recipe = next(r for r in selected.recipes if r['id'] == 'foundation')
values = b'replicaCount: 2\\n'
instance = dict(instance_id='foundation', unit_id='foundation', mode='install',
    cluster_binding=profile['spec']['cluster_binding'],
    namespace=profile['spec']['namespace_bindings']['control'], release_name='foundation',
    owner_id=profile['metadata']['owner'], ownership_evidence_ref=None,
    release_manifest_digest=selected.release_manifest_sha256,
    configuration_digest=selected.configuration_digest,
    artifact_bindings={'chart:aep-foundation': 'chart:aep-foundation'},
    values_digest=hashlib.sha256(values).hexdigest(), needs=[],
    postcondition_ids=list(recipe['postconditions']), site_binding_id=None, build_id=None)
bound = bind_candidate_instance(**selection_inputs, instance=instance, values_bytes=values)
assert bound.artifact_closure_ids == ('chart:aep-foundation',)
assert not bound.authenticated and not bound.instance_dependencies_verified
assert not bound.qualified_for_apply and not bound.qualified_for_runtime
from aep_deployment.instance_graph import compile_candidate_graph
graph_inputs = json.loads(pathlib.Path(sys.argv[3]).read_text())
graph_inputs['values_by_instance'] = {
    key: bytes.fromhex(value) if value is not None else None
    for key, value in graph_inputs['values_by_instance'].items()}
graph = compile_candidate_graph(**selection_inputs, **graph_inputs)
assert graph.instance_dependencies_verified and not graph.target_expansion_verified
assert not graph.authenticated and not graph.qualified_for_apply
assert not graph.qualified_for_runtime
assert len(graph.bindings) == len(selected.recipes)
spec = profile['spec']
names = tuple(spec['namespace_bindings'].values())
ownership_profile = dict(metadata=profile['metadata'], spec=dict(
    cluster_binding=spec['cluster_binding'], namespace_bindings=spec['namespace_bindings'],
    project_execution=spec['project_execution'], installation=dict(operators=(), kubernetes_sites=())))
objects = tuple(dict(owner_instance_id='foundation', object=obj) for name in names for obj in (
    dict(apiVersion='v1', kind='Namespace', metadata=dict(name=name)),
    dict(apiVersion='v1', kind='ResourceQuota', metadata=dict(name='aep-foundation', namespace=name))))
grants = {(spec['cluster_binding'], '', 'Namespace', '', name): 'foundation' for name in names}
normalized = normalize_owned_resources(profile=ownership_profile, deployment_id=profile['metadata']['name'],
    instances=(bound.instance,), cluster_owners=grants, observations=None,
    rendered=dict(kind_scopes={('', 'v1', 'Namespace'): 'Cluster',
                              ('', 'v1', 'ResourceQuota'): 'Namespaced'}, objects=objects))
assert len(normalized) == 10
"""


def run(args: list[str], *, cwd: Path, env: dict[str, str]) -> None:
    subprocess.run(args, cwd=cwd, env=env, check=True, timeout=180)


def package_member(path: PurePosixPath) -> bool:
    return not any(part.startswith(".") or part == "__pycache__" for part in path.parts) and (
        path.suffix in {".py", ".pyi"} or path.name == "py.typed" or path.as_posix() in RESOURCES
    )


def verify_source_archive(path: Path, distribution: str) -> None:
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


def selection_fixture(project: Path) -> dict:
    """Supply public structural fixtures; the installed consumer performs compilation."""
    contracts = project.parent / "docs/contracts"
    values = {
        item["name"]: item["value"]
        for item in json.loads((contracts / "fixtures/domain.json").read_text())["fixtures"]
    }
    profile = values["DeploymentProfile-valid"]
    profile["spec"]["namespace_bindings"] = {
        key: "smoke-" + key for key in profile["spec"]["namespace_bindings"]
    }
    manifest = json.loads(
        (project / "tests/fixtures/slice008/crypto/original-manifest.json").read_bytes()
    )
    packaging = (contracts / "packaging.json").read_text()
    deployment = (contracts / "deployment.json").read_text()
    manifest["selected_workload_ids"] = [
        row["id"] for row in json.loads(packaging)["workloads"] if row["condition"] == "baseline"
    ]
    manifest["packaging_catalog_digest"] = hashlib.sha256(packaging.encode()).hexdigest()
    manifest["deployment_catalog_digest"] = hashlib.sha256(deployment.encode()).hexdigest()
    manifest["configuration_schema_digest"] = hashlib.sha256(
        (contracts / "schemas/domain.schema.json").read_bytes()
    ).hexdigest()
    raw_manifest = json.dumps(manifest)
    profile["spec"]["release_manifest_digest"] = hashlib.sha256(raw_manifest.encode()).hexdigest()
    return dict(
        profile=profile,
        raw_manifest=raw_manifest,
        packaging_catalog_bytes=packaging,
        deployment_catalog_bytes=deployment,
    )


def graph_fixture(inputs: dict) -> dict:
    """Create unsigned explicit baseline inputs; the installed code checks them."""
    profile = inputs["profile"]
    spec = profile["spec"]
    packaging = json.loads(inputs["packaging_catalog_bytes"])
    manifest = json.loads(inputs["raw_manifest"])
    enabled = set(manifest["selected_workload_ids"])
    units = {
        row["id"]: row
        for row in json.loads(inputs["deployment_catalog_bytes"])["units"]
        if not row["workload_ids"] or enabled.intersection(row["workload_ids"])
    }
    instances, values = [], {}
    for key, unit in units.items():
        families = {
            family
            for workload in packaging["workloads"]
            if workload["id"] in enabled.intersection(unit["workload_ids"])
            for family in workload["artifact_ids"]
        }
        bindings = {}
        for family in families:
            candidates = [
                row["artifact_id"] for row in manifest["artifacts"] if row["catalog_id"] == family
            ]
            if len(candidates) != 1:
                raise RuntimeError("Smoke fixture requires explicit artifact choice")
            bindings[family] = candidates[0]
        helm = unit["kind"] in {"release", "job"}
        content = b"replicaCount: 2\n" if helm else None
        instance = dict(
            instance_id=key,
            unit_id=key,
            mode="install" if helm or unit["kind"] == "credential" else "reference",
            cluster_binding=spec["cluster_binding"],
            namespace=spec["namespace_bindings"].get(unit["namespace_role"], ""),
            release_name=key if helm else "",
            owner_id=profile["metadata"]["owner"],
            ownership_evidence_ref=None,
            release_manifest_digest=spec["release_manifest_digest"],
            configuration_digest=spec["configuration_digest"],
            artifact_bindings=bindings,
            values_digest=hashlib.sha256(content).hexdigest() if content else None,
            needs=sorted(set(unit["needs"]) | (set(unit["optional_needs"]) & units.keys())),
            postcondition_ids=unit["postconditions"],
            site_binding_id=None,
            build_id="candidate-build" if key == "workers" else None,
        )
        if unit["owner"] == "platform":
            operator = next(
                row for row in spec["installation"]["operators"] if row["unit_id"] == key
            )
            instance.update(
                {
                    field: operator[field]
                    for field in ("mode", "namespace", "release_name", "owner_id")
                }
            )
            if instance["mode"] == "reuse":
                instance["ownership_evidence_ref"] = "smoke-owner-reference"
        instances.append(instance)
        values[key] = content.hex() if content else None
    return dict(instances=instances, values_by_instance=values)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    metadata = tomllib.loads((project / "pyproject.toml").read_text())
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
        verify_source_archive(sources[0], metadata["project"]["name"])
        wheels = list(dist.glob("*.whl"))
        if len(wheels) != 1:
            raise RuntimeError("Expected exactly one freshly built wheel")
        with ZipFile(wheels[0]) as archive:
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
        payload = json.dumps(
            [PACKAGE, metadata["project"]["name"], wheel_metadata["Version"], RESOURCES]
        )
        selection_inputs = temporary / "selection-inputs.json"
        inputs = selection_fixture(project)
        selection_inputs.write_text(json.dumps(inputs))
        graph_inputs = temporary / "graph-inputs.json"
        graph_inputs.write_text(json.dumps(graph_fixture(inputs)))
        run(
            [str(python), "-I", "-c", VERIFY, payload, str(selection_inputs), str(graph_inputs)],
            cwd=temporary,
            env=env,
        )
        for script in metadata["project"].get("scripts", {}):
            command = binaries / (script + ".exe" if os.name == "nt" else script)
            run([str(command), "--help"], cwd=temporary, env=env)
        print("Installed-wheel smoke passed")


if __name__ == "__main__":
    main()
