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

PACKAGE = "ai_support"
RESOURCES: tuple[str, ...] = (
    "data/human-access.json",
    "data/agent-templates.json",
    "data/schemas/capabilities.schema.json",
    "data/schemas/domain.schema.json",
    "data/schemas/role-catalog.schema.json",
)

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
from ai_support.agent_profiles import install_routes
from ai_support.agents.service import install_routes as install_agent_routes
from ai_support.agents.migration import migrate_agents
from ai_support.specialist_contracts import SpecialistContracts
catalog = SpecialistContracts()
profiles = catalog.profiles()
assert callable(install_routes) and len(profiles) == 9
assert callable(install_agent_routes) and callable(migrate_agents)
from fastapi import FastAPI
agent_app = FastAPI()
install_agent_routes(agent_app, None, body=None, query=None, output=None,
                     admitted_response=None, origin='https://example.invalid')
assert sum(route.path.endswith('/agents/{id}/disable') and
           route.methods == {'POST'} and route.operation_id == 'disable_project_agent'
           for route in agent_app.routes) == 1
assert len({profile['template_id'] for profile in profiles}) == 5
profiles[0]['examples'].clear()
assert catalog.profiles()[0]['examples'], 'catalog listing leaked mutable storage'
from ai_support.model_connections.service import install_routes as install_model_routes
from ai_support.model_connections.migration import migrate_models
from ai_support.configuration import compile_agent_configuration, verify_role_artifact
from ai_support.release_manifest import verify_release_manifest
assert callable(install_model_routes) and callable(migrate_models)
assert callable(compile_agent_configuration) and callable(verify_role_artifact)
assert callable(verify_release_manifest)
from ai_support.release_inventory import verify_release_inventory
from ai_support.federation_drafts.service import install_routes as install_federation_routes
from ai_support.federation_drafts.migration import migrate_federation
from ai_support.federation_drafts.policy import approved_profiles
assert callable(verify_release_inventory)
assert callable(install_federation_routes) and callable(migrate_federation)
assert callable(approved_profiles)
from ai_support.release_artifacts import verify_release_artifacts
assert callable(verify_release_artifacts)
from ai_support.release_evidence import verify_release_evidence
assert callable(verify_release_evidence)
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
