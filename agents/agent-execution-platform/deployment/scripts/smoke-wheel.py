"""Build and validate the installed artifact outside the source checkout."""

from __future__ import annotations

import argparse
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
RESOURCES: tuple[str, ...] = ("data/domain.schema.json",)

VERIFY = """
import importlib, importlib.metadata, importlib.resources, json, pathlib, sys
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
        run([str(python), "-I", "-c", VERIFY, payload], cwd=temporary, env=env)
        for script in metadata["project"].get("scripts", {}):
            command = binaries / (script + ".exe" if os.name == "nt" else script)
            run([str(command), "--help"], cwd=temporary, env=env)
        print("Installed-wheel smoke passed")


if __name__ == "__main__":
    main()
