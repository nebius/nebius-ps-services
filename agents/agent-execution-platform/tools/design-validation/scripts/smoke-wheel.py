"""Build both distributions and verify their installed shared plan owner."""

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

PACKAGE = "aep_design_validation"
RESOURCES: tuple[str, ...] = ("fixture-registry.json",)
CONTRACT_INPUTS = (
    "deployment.json",
    "packaging.json",
    "schemas/deployment.schema.json",
    "schemas/deployment-plan.schema.json",
    "schemas/domain.schema.json",
    "fixtures/packaging.json",
    "fixtures/domain.json",
    "fixtures/deployment.json",
)

VERIFY = r"""
import hashlib, importlib, importlib.metadata, importlib.resources, json, pathlib, sys
from urllib.parse import unquote, urlsplit
artifacts, resources, contracts, contract_digests = json.loads(sys.argv[1])
prefix = pathlib.Path(sys.prefix).resolve()
for artifact in artifacts:
    package, name, version = artifact['package'], artifact['name'], artifact['version']
    module = importlib.import_module(package)
    locations = list(getattr(module, '__path__', ()))
    if getattr(module, '__file__', None):
        locations.append(module.__file__)
    assert locations, 'package has no import origin'
    assert all(pathlib.Path(p).resolve().is_relative_to(prefix) for p in locations), 'import escaped the artifact environment'
    distribution = importlib.metadata.distribution(name)
    assert distribution.version == version, 'distribution version mismatch'
    direct = json.loads(distribution.read_text('direct_url.json'))
    assert 'dir_info' not in direct and 'vcs_info' not in direct, 'source dependency installed'
    assert isinstance(direct.get('archive_info'), dict), 'wheel archive metadata missing'
    url = urlsplit(direct['url'])
    assert url.scheme == 'file' and not any((url.netloc, url.query, url.fragment)), 'nonlocal wheel URL'
    assert unquote(url.path) == artifact['wheel_path'], 'installed wheel URL differs from built wheel'
    for member, expected in artifact['members'].items():
        path = importlib.resources.files(package).joinpath(member)
        assert path.is_file(), member
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, member
for resource in resources:
    assert importlib.resources.files('aep_design_validation').joinpath(resource).is_file(), resource
assert 'aep-deployment' in importlib.metadata.requires('aep-design-validation'), 'ordinary deployment dependency missing'
from aep_deployment import plan as owner
from aep_design_validation.predicates import deployment_validation as consumer
for name in ('graph_errors', 'upgrade_errors', 'plan_errors', 'resource_key'):
    function = getattr(owner, name)
    assert getattr(consumer, name) is function, 'copied or wrapped predicate'
    assert function.__module__ == 'aep_deployment.plan'
for module in (owner, consumer):
    assert pathlib.Path(module.__file__).resolve().is_relative_to(prefix), 'predicate source fallback'
contracts = pathlib.Path(contracts)
for name, expected in contract_digests.items():
    assert hashlib.sha256((contracts / name).read_bytes()).hexdigest() == expected, name
assert importlib.resources.files('aep_deployment').joinpath('data/deployment-plan.schema.json').read_bytes() == (contracts / 'schemas/deployment-plan.schema.json').read_bytes()
checks = []
def check(condition, message):
    assert condition, message
    checks.append(message)
consumer.validate_deployment(contracts, json.loads((contracts / 'schemas/domain.schema.json').read_bytes()), check)
assert any(message.startswith('Deployment semantics ') for message in checks)
print(f'Installed complete-plan criteria: {len(checks)} passed')
# A bounded selected-project fixture uses the same original-source bytes already
# checked against both wheels. This verifies the installed CLI's actual code guard,
# without pretending that this minimal fixture is a complete valid design package.
from aep_design_validation.cli import verify_executing_code
from aep_design_validation.snapshot import DEPLOYMENT_MODULES, InvalidInput, Snapshot
selected = contracts.parent / 'selected-project'
(selected / 'docs/contracts').mkdir(parents=True)
(selected / 'docs/contracts/openapi.json').write_text('{}')
for artifact in artifacts:
    for member in artifact['members']:
        if artifact['package'] == 'aep_design_validation':
            relative = 'tools/design-validation/src/aep_design_validation/' + member
        elif member in ('__init__.py', 'plan.py'):
            relative = 'deployment/src/aep_deployment/' + member
        else:
            continue
        target = selected / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(importlib.resources.files(artifact['package']).joinpath(member).read_bytes())
verify_executing_code(Snapshot(selected))
negative_guards = 0
for relative in DEPLOYMENT_MODULES:
    target = selected / relative
    original = target.read_bytes()
    target.write_bytes(original + b'\n# selected-source mismatch\n')
    try:
        verify_executing_code(Snapshot(selected))
    except InvalidInput as exc:
        assert relative in str(exc)
        negative_guards += 1
    else:
        raise AssertionError('installed dependency mismatch was accepted')
    finally:
        target.write_bytes(original)
    captured = Snapshot(selected)
    target.write_bytes(original + b'\n# midrun drift\n')
    try:
        captured.unchanged()
    except InvalidInput as exc:
        assert relative in str(exc)
        negative_guards += 1
    else:
        raise AssertionError('installed dependency drift was accepted')
    finally:
        target.write_bytes(original)
assert negative_guards == 4
print('Installed dependency binding negative controls: 4 passed')
"""


def run(args: list[str], *, cwd: Path, env: dict[str, str]) -> None:
    subprocess.run(args, cwd=cwd, env=env, check=True, timeout=180)


def source_members(project: Path, package: str) -> dict[str, bytes]:
    root = project / "src" / package
    result = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if "__pycache__" in relative.parts or relative.name == "_version.py":
            continue
        if path.is_symlink():
            raise RuntimeError("Source package contains a symlink")
        if path.is_file():
            result[relative.as_posix()] = path.read_bytes()
    return result


def build_distribution(
    project: Path, package: str, dist: Path, env: dict[str, str]
) -> tuple[Path, dict]:
    metadata = tomllib.loads((project / "pyproject.toml").read_text())
    expected = source_members(project, package)
    # The default build creates the sdist, then builds its wheel from that sdist.
    run([sys.executable, "-m", "build", "--outdir", str(dist)], cwd=project, env=env)
    sources, wheels = list(dist.glob("*.tar.gz")), list(dist.glob("*.whl"))
    if len(sources) != 1 or len(wheels) != 1:
        raise RuntimeError("Expected one fresh source distribution and wheel per project")
    with tarfile.open(sources[0]) as archive:
        members = archive.getmembers()
        roots = {PurePosixPath(member.name).parts[0] for member in members}
        if len(roots) != 1 or any(
            member.name.startswith("/")
            or ".." in PurePosixPath(member.name).parts
            or not (member.isfile() or member.isdir())
            for member in members
        ):
            raise RuntimeError("Invalid source archive member")
        root = next(iter(roots))
        for name, content in expected.items():
            matches = [m for m in members if m.name == f"{root}/src/{package}/{name}"]
            if len(matches) != 1 or not matches[0].isfile():
                raise RuntimeError("Source archive runtime member is missing or duplicated")
            stream = archive.extractfile(matches[0])
            if stream is None or stream.read() != content:
                raise RuntimeError("Source archive runtime member differs from source")
    with ZipFile(wheels[0]) as archive:
        names = archive.namelist()
        entries = [name for name in names if name.endswith(".dist-info/METADATA")]
        if len(entries) != 1 or len(names) != len(set(names)):
            raise RuntimeError("Invalid wheel metadata or duplicate member")
        wheel_metadata = Parser().parsestr(archive.read(entries[0]).decode())
        if re.sub(r"[-_.]+", "-", wheel_metadata["Name"]).lower() != metadata["project"]["name"]:
            raise RuntimeError("Wheel distribution identity differs from project")
        metadata_root = entries[0].split("/")[0]
        for entry in archive.infolist():
            path = PurePosixPath(entry.filename)
            if (
                path.is_absolute()
                or ".." in path.parts
                or path.parts[0] not in {package, metadata_root}
                or entry.external_attr >> 16 & 0o170000 == 0o120000
            ):
                raise RuntimeError("Unexpected wheel member")
            if path.parts[0] == package and not entry.is_dir():
                relative = PurePosixPath(*path.parts[1:]).as_posix()
                if relative not in expected and relative != "_version.py":
                    raise RuntimeError("Undeclared runtime package member")
        for name, content in expected.items():
            if archive.read(f"{package}/{name}") != content:
                raise RuntimeError("Wheel runtime member differs from source")
        if package == PACKAGE and "aep-deployment" not in wheel_metadata.get_all(
            "Requires-Dist", []
        ):
            raise RuntimeError("Wheel lacks the ordinary deployment dependency")
    artifact = {
        "package": package,
        "name": metadata["project"]["name"],
        "version": wheel_metadata["Version"],
        "sdist_sha256": hashlib.sha256(sources[0].read_bytes()).hexdigest(),
        "wheel_sha256": hashlib.sha256(wheels[0].read_bytes()).hexdigest(),
        "wheel_path": str(wheels[0].resolve()),
        "members": {name: hashlib.sha256(raw).hexdigest() for name, raw in expected.items()},
    }
    return wheels[0], artifact


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    deployment = project.parents[1] / "deployment"
    metadata = tomllib.loads((project / "pyproject.toml").read_text())
    env = os.environ.copy()
    # Discard source and environment leakage; retain explicitly supplied index/cache settings.
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="wheel-smoke-") as directory:
        temporary = Path(directory).resolve()
        wheel_inputs = [
            build_distribution(deployment, "aep_deployment", temporary / "deployment-dist", env),
            build_distribution(project, PACKAGE, temporary / "design-dist", env),
        ]
        environment = temporary / "environment"
        env["UV_PROJECT_ENVIRONMENT"] = str(environment)
        run(
            [
                "uv",
                "sync",
                "--locked",
                "--python",
                sys.executable,
                "--no-install-project",
                "--no-install-package",
                "aep-deployment",
                "--no-default-groups",
            ],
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
                *(str(wheel) for wheel, _ in wheel_inputs),
            ],
            cwd=temporary,
            env=env,
        )
        contracts = temporary / "contracts"
        original_contracts = project.parents[1] / "docs/contracts"
        contract_digests = {}
        for name in CONTRACT_INPUTS:
            destination = contracts / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            raw = (original_contracts / name).read_bytes()
            destination.write_bytes(raw)
            contract_digests[name] = hashlib.sha256(raw).hexdigest()
        payload = json.dumps(
            [
                [artifact for _, artifact in wheel_inputs],
                RESOURCES,
                str(contracts),
                contract_digests,
            ]
        )
        run([str(python), "-I", "-B", "-c", VERIFY, payload], cwd=temporary, env=env)
        run(["uv", "pip", "check", "--python", str(python)], cwd=temporary, env=env)
        for script in metadata["project"].get("scripts", {}):
            command = binaries / (script + ".exe" if os.name == "nt" else script)
            run([str(command), "--help"], cwd=temporary, env=env)
        print(
            json.dumps(
                {"built_artifacts": [artifact for _, artifact in wheel_inputs]}, sort_keys=True
            )
        )
        print("Installed-wheel smoke passed")


if __name__ == "__main__":
    main()
