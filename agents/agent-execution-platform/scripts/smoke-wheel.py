"""Build and validate the installed artifact outside the source checkout."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import runpy
import stat
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from email.parser import Parser
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

PACKAGE = "ai_support"
RUNTIME_LOCK = "data/agent-runtime.uv.lock"
RESOURCE_SCHEMA = "schemas/resource-control-v1.schema.json"
SUPPORT_INSTRUCTIONS = "data/support-agent-skills/skills/"
CATALOG_SOURCES = (
    "agent-templates.json",
    "capabilities.json",
    "support-agent-skills/catalog.json",
)
RESOURCES: tuple[str, ...] = (
    RUNTIME_LOCK,
    "data/application-migrations.json",
    "data/knowledge-migrations.json",
    "data/memory-migrations.json",
    "data/human-access.json",
    "data/current-human-access.json",
    "data/mandatory-duty-policy.json",
    *("data/" + name for name in CATALOG_SOURCES),
    "data/schemas/capabilities.schema.json",
    "data/schemas/domain.schema.json",
    "data/" + RESOURCE_SCHEMA,
    "data/schemas/role-catalog.schema.json",
    "data/schemas/model-credential-approvals.schema.json",
    "data/schemas/model-catalog-approvals.schema.json",
)

VERIFY = r"""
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
from ai_support.resource_contract import load_resource_contract_schema
assert len(load_resource_contract_schema()) == 1_415_756
import inspect
from ai_support.agent_profiles import install_routes
from ai_support.project_lifecycle import suspend_project
assert callable(suspend_project)
from ai_support.access.user_sessions import revoke_sessions
from ai_support.access.user_session_migration import migrate_user_sessions
assert callable(revoke_sessions) and callable(migrate_user_sessions)
from ai_support.federation_drafts.disablement import FederationDisablement
from ai_support.federation_drafts.disablement_migration import migrate_federation_disablement
assert callable(FederationDisablement) and callable(migrate_federation_disablement)
from ai_support.agents.service import install_routes as install_agent_routes
from ai_support.agents.migration import migrate_agents
from ai_support.agents.specialist_contracts import SpecialistContracts
catalog = SpecialistContracts()
profiles = catalog.profiles()
assert callable(install_routes) and len(profiles) == 9
from ai_support.agents.duty_policy import load_duty_policy, command, DutyPolicyError
duty_policy = load_duty_policy()
assert duty_policy.policy_id == 'mandatory-duty-assignment-v1'
assert duty_policy.revision == 1 and duty_policy.qualified_for_runtime is False
assert command({'action': 'publish', 'expected_head_revision': 0,
                'expected_policy_sha256': duty_policy.canonical_sha256})['action'] == 'publish'
try:
    command({'action': 'publish', 'expected_head_revision': 0.0,
             'expected_policy_sha256': duty_policy.canonical_sha256})
except DutyPolicyError:
    pass
else:
    raise AssertionError('duty policy command normalized an integral float')
assert callable(install_agent_routes) and callable(migrate_agents)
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
from ai_support.deployment_control.installation_intent import reserve_intent
from ai_support.deployment_control import installation_git, installation_intent_state
from ai_support.deployment_control import _installation_git_child
from ai_support.deployment_control import installation_originals
from ai_support.deployment_control import installation_target
from ai_support.deployment_control import installation_issuer
from ai_support.deployment_control import installation_journal
assert callable(reserve_intent) and callable(installation_git.InstallationGit)
assert callable(installation_intent_state.original_state)
assert callable(installation_originals.review_installation_originals)
assert callable(installation_target.observe_installation_target)
assert callable(installation_issuer.issue_installation_intent)
assert callable(installation_journal.initialize_installation_journal)
for installed in (
    installation_git, installation_intent_state, _installation_git_child,
    installation_originals, installation_target, installation_issuer, installation_journal,
):
    assert pathlib.Path(installed.__file__).resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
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
from ai_support.release_compatibility import verify_release_compatibility
assert callable(verify_release_compatibility)
from ai_support.release_archives import verify_release_archives
from ai_support.federation_drafts.credentials import install_routes as install_credentials
from ai_support.federation_drafts.credential_migration import migrate_federation_credentials
assert callable(verify_release_archives)
from ai_support.configuration_artifacts import (
    verify_configuration_revision, verify_and_assemble_configuration,
    verify_configuration_references,
)
for verifier in (
    verify_role_artifact, verify_release_manifest, verify_release_inventory,
    verify_release_artifacts, verify_release_evidence, verify_release_compatibility,
    verify_release_archives, verify_configuration_revision,
    verify_and_assemble_configuration, verify_configuration_references,
):
    cancellation = inspect.signature(verifier).parameters['cancel_event']
    assert cancellation.kind is inspect.Parameter.KEYWORD_ONLY
    assert cancellation.default is inspect.Parameter.empty
assert callable(install_credentials) and callable(migrate_federation_credentials)
from ai_support.cloud_workspaces.service import install_routes as install_workspace_routes
from ai_support.cloud_workspaces.migration import migrate_cloud_workspaces
assert callable(install_workspace_routes) and callable(migrate_cloud_workspaces)
from ai_support.resource_measurements import read_cgroup_measurements, compare_cgroup_counters
assert callable(read_cgroup_measurements) and callable(compare_cgroup_counters)
from ai_support.resource_reservations import inputs, migration, store, transitions
for installed in (inputs, migration, store, transitions):
    assert pathlib.Path(installed.__file__).resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
assert len(inputs.physical_pool_id('node', 'fixture-platform', 'fixture-node', 'memory_bytes')) == 64
assert callable(migration.migrate_resource_reservations) and callable(store.reserve)
assert callable(store.retain) and callable(store.release)
from ai_support.resource_measurement_process import CgroupMeasurementProcess
import tempfile
with tempfile.TemporaryDirectory(prefix='measurement-wheel-') as folder:
    scope = pathlib.Path(folder).resolve()
    files = {
        'cgroup.type': 'domain', 'memory.max': '1024', 'pids.max': '32',
        'cpu.max': '200000 100000', 'cpuset.cpus.effective': '0-1',
        'memory.current': '700', 'pids.current': '4',
        'memory.events': 'low 0\nhigh 0\nmax 0\noom 0\noom_kill 0',
        'memory.stat': 'anon 500\nfile 200\nkernel 0\nshmem 0',
        'cpu.stat': 'usage_usec 1\nuser_usec 1\nsystem_usec 0\nnr_periods 1\nnr_throttled 0\nthrottled_usec 0',
        'pids.events': 'max 0', 'cgroup.events': 'populated 1\nfrozen 0',
    }
    for name, value in files.items():
        (scope / name).write_text(value + '\n')
    identity = (scope.stat().st_dev, scope.stat().st_ino)
    owner = CgroupMeasurementProcess(str(scope), expected_identity=identity)
    try:
        measurement = owner.capture()
        assert measurement.memory_bytes == 700 and measurement.directory_identity == identity
        assert measurement.completeness == 'partial' and not measurement.qualified_for_runtime
        assert owner.quiescent
    finally:
        assert owner.stop(cleanup_timeout_ms=1000)
from ai_support.contracts import ContractRegistry
from ai_support.extensions.bundle_candidates import BundleCandidateExpectations, inspect_bundle_candidate
expectations = BundleCandidateExpectations('fixture-tenant', 'fixture-project', 1, 1, 1, 1)
selected, previous = [], []
for origin in ('platform', 'tenant', 'project'):
    identity = origin + '/opaque/component'
    selected.append({
        'component_id': identity, 'origin': origin, 'kind': 'skill',
        'artifact_digest': 'a' * 64, 'version': 'v1', 'mandatory': origin == 'tenant',
        'dependency_ids': previous, 'eligible_role_ids': ['diagnostician'],
    })
    previous = [identity]
candidate = {
    'tenant_id': 'fixture-tenant', 'application_project_id': 'fixture-project',
    'tenant_revision': 1, 'project_revision': 1, 'policy_revision': 1,
    'project_authorization_revision': 1, 'bundle_digest': 'd' * 64,
    'created_at': '2026-12-06T00:00:00Z', 'components': selected,
}
inspected = inspect_bundle_candidate(
    json.dumps(candidate).encode(), expectations=expectations,
    platform_components=json.dumps(selected[:1]).encode(),
    tenant_components=json.dumps(selected[1:2]).encode(),
    project_components=json.dumps(selected[2:]).encode(),
)
assert len(inspected.component_order) == 3
assert not inspected.qualified_for_runtime and not inspected.declared_digest_verified
from ai_support.model_connections.credential_policy import load_approvals
try:
    load_approvals({}, None, ContractRegistry())
except ValueError as error:
    assert str(error) == 'Invalid model credential approvals'
else:
    raise AssertionError('malformed model credential approvals were admitted')
from ai_support.model_connections.catalog_policy import load_catalog_approvals
from ai_support.model_gateway.catalog_executor import CatalogExecutor
from ai_support.model_gateway.catalog_startup import catalog_control_config, catalog_gateway, run_catalog_gateway
assert callable(CatalogExecutor) and callable(catalog_control_config) and callable(catalog_gateway)
assert callable(run_catalog_gateway)
try:
    load_catalog_approvals({}, None, ContractRegistry(), None)
except ValueError as error:
    assert str(error) == 'Invalid catalog approvals'
else:
    raise AssertionError('malformed catalog approvals were admitted')
import os as catalog_os
import subprocess as catalog_subprocess
from ai_support.model_gateway.cli import main as catalog_main
assert callable(catalog_main)
catalog_environment = {
    key: catalog_os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'TMPDIR', 'LANG')
    if key in catalog_os.environ
}
catalog_help = catalog_subprocess.run(
    [sys.executable, '-I', '-B', '-m', 'ai_support.model_gateway', '--help'],
    capture_output=True, text=True, timeout=10, env=catalog_environment,
)
assert catalog_help.returncode == 0 and not catalog_help.stderr
assert 'catalog' in catalog_help.stdout and '--config' in catalog_help.stdout
catalog_refusal = catalog_subprocess.run(
    [sys.executable, '-I', '-B', '-m', 'ai_support.model_gateway', 'catalog',
     '--config', 'relative-startup.json'],
    capture_output=True, text=True, timeout=10, env=catalog_environment,
)
assert catalog_refusal.returncode != 0
assert 'relative-startup.json' not in catalog_refusal.stdout + catalog_refusal.stderr
assert 'Traceback' not in catalog_refusal.stdout + catalog_refusal.stderr
"""

VERIFY_LOCK = """
import hashlib, importlib.resources, json, pathlib, sys
package, resource, expected_file, report_file = json.loads(sys.argv[1])
location = importlib.resources.files(package).joinpath(resource)
path = pathlib.Path(str(location))
assert not path.is_symlink() and path.resolve().is_relative_to(pathlib.Path(sys.prefix).resolve())
with location.open('rb') as stream:
    actual = stream.read(1024 * 1024 + 1)
expected = pathlib.Path(expected_file).read_bytes()
assert 0 < len(actual) <= 1024 * 1024 and actual == expected, 'runtime lock mismatch'
report = {'resource': resource, 'sha256': hashlib.sha256(actual).hexdigest(),
          'size': len(actual), 'installed_path': str(location), 'prefix': sys.prefix}
pathlib.Path(report_file).write_text(json.dumps(report, sort_keys=True) + '\\n')
print(json.dumps(report, sort_keys=True))
"""

VERIFY_CATALOGS = """
import hashlib, importlib.resources, json, pathlib, sys
package, expected_files, report_file = json.loads(sys.argv[1])
report = {}
for name, expected_file in expected_files.items():
    location = importlib.resources.files(package).joinpath('data', *name.split('/'))
    path = pathlib.Path(str(location))
    prefix = pathlib.Path(sys.prefix).resolve()
    assert path.resolve().is_relative_to(prefix), 'catalog resource escaped environment'
    assert not any(parent.is_symlink() for parent in (path, *path.parents)
                   if parent.is_relative_to(prefix)), 'catalog resource is a link'
    with location.open('rb') as stream:
        actual = stream.read(1024 * 1024 + 1)
    expected = pathlib.Path(expected_file).read_bytes()
    assert 0 < len(actual) <= 1024 * 1024 and actual == expected, 'catalog source mismatch'
    report[name] = {'sha256': hashlib.sha256(actual).hexdigest(), 'size': len(actual)}
pathlib.Path(report_file).write_text(json.dumps(report, sort_keys=True) + '\\n')
print(json.dumps(report, sort_keys=True))
"""

VERIFY_SUPPORT_INSTRUCTIONS = """
import hashlib, importlib.resources, json, os, pathlib, stat, sys
package, expected_files, report_file = json.loads(sys.argv[1])
base = pathlib.Path(str(importlib.resources.files(package).joinpath('data', 'support-agent-skills')))
root = base / 'skills'
assert root.resolve().is_relative_to(pathlib.Path(sys.prefix).resolve()), 'foreign support resources'
assert not any(path.is_symlink() for path in (root, *root.parents)), 'linked support resources'
assert root.is_dir(), 'missing support resources'
actual_paths = set()
for directory, folders, files in os.walk(root, followlinks=False):
    assert not any((pathlib.Path(directory) / name).is_symlink() for name in (*folders, *files)), 'linked instruction'
    actual_paths.update(str((pathlib.Path(directory) / name).relative_to(base)) for name in files)
assert actual_paths == set(expected_files), 'support instruction inventory mismatch'
report = {}
for name, expected_file in expected_files.items():
    path = base / name
    mode = path.stat(follow_symlinks=False).st_mode
    assert stat.S_ISREG(mode) and not mode & 0o111, 'non-instruction resource'
    with path.open('rb') as stream:
        actual = stream.read(1024 * 1024 + 1)
    assert 0 < len(actual) <= 1024 * 1024 and actual == pathlib.Path(expected_file).read_bytes(), 'instruction bytes differ'
    report[name] = {'sha256': hashlib.sha256(actual).hexdigest(), 'size': len(actual)}
pathlib.Path(report_file).write_text(json.dumps(report, sort_keys=True) + '\\n')
print(json.dumps(report, sort_keys=True))
"""


def run(args: list[str], *, cwd: Path, env: dict[str, str]) -> None:
    subprocess.run(args, cwd=cwd, env=env, check=True, timeout=180)


def package_member(path: PurePosixPath) -> bool:
    return not any(part.startswith(".") or part == "__pycache__" for part in path.parts) and (
        path.suffix in {".py", ".pyi"}
        or path.name == "py.typed"
        or path.as_posix() in RESOURCES
        or path.as_posix().startswith(SUPPORT_INSTRUCTIONS)
        and path.suffix == ".md"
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
                    "scripts/agent_runtime_proof.py",
                    "uv.lock",
                    "src/_aep_build.py",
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


def verify_lock_archives(source: Path, wheel: Path, expected: bytes) -> dict[str, str | int]:
    """Compare raw bytes independently at both archive boundaries."""
    if type(expected) is not bytes or not 0 < len(expected) <= 1024 * 1024:
        raise RuntimeError("runtime lock source")
    with tarfile.open(source) as archive:
        roots = {PurePosixPath(member.name).parts[0] for member in archive}
        if len(roots) != 1:
            raise RuntimeError("runtime lock source archive")
        root = roots.pop()
        locks = [member for member in archive if member.name == root + "/uv.lock"]
        hooks = [member for member in archive if member.name == root + "/src/_aep_build.py"]
        if (
            len(locks) != 1
            or not locks[0].isfile()
            or locks[0].size != len(expected)
            or len(hooks) != 1
            or not hooks[0].isfile()
            or any(member.name == f"{root}/src/{PACKAGE}/{RUNTIME_LOCK}" for member in archive)
        ):
            raise RuntimeError("runtime lock source archive")
        stream = archive.extractfile(locks[0])
        assert stream is not None
        with stream:
            if stream.read(len(expected) + 1) != expected:
                raise RuntimeError("runtime lock source archive")
    with ZipFile(wheel) as archive:
        name = f"{PACKAGE}/{RUNTIME_LOCK}"
        if (
            archive.namelist().count(name) != 1
            or archive.getinfo(name).file_size != len(expected)
            or any(PurePosixPath(path).name == "_aep_build.py" for path in archive.namelist())
            or archive.read(name) != expected
        ):
            raise RuntimeError("runtime lock wheel")
    digest = hashlib.sha256(expected).hexdigest()
    return {
        "source_sha256": digest,
        "sdist_sha256": digest,
        "wheel_sha256": digest,
        "size": len(expected),
    }


def catalog_source_bytes(project: Path) -> dict[str, bytes]:
    expected = {}
    for name in CATALOG_SOURCES:
        content = (project / "docs/contracts" / name).read_bytes()
        if not 0 < len(content) <= 1024 * 1024:
            raise RuntimeError("catalog source size")
        if (project / "src" / PACKAGE / "data" / name).read_bytes() != content:
            raise RuntimeError("catalog source projection")
        expected[name] = content
    return expected


def verify_catalog_archives(
    source: Path, wheel: Path, expected: dict[str, bytes]
) -> dict[str, dict[str, str | int]]:
    """Require each canonical source exactly once and byte-identical in both archives."""
    if set(expected) != set(CATALOG_SOURCES) or any(
        type(content) is not bytes or not 0 < len(content) <= 1024 * 1024
        for content in expected.values()
    ):
        raise RuntimeError("catalog source inputs")
    return _verify_catalog_archive_members(source, wheel, expected)


def permission_source_bytes(project: Path) -> dict[str, bytes]:
    """Preserve immutable migration input separately from current contract bytes."""
    data = project / "src" / PACKAGE / "data"
    historical = (data / "human-access.json").read_bytes()
    if len(historical) != 126719 or hashlib.sha256(historical).hexdigest() != (
        "6580c72d9f2f21135ea616b51a1c756153a0ec7b0e902c4c7c847d3baddc6954"
    ):
        raise RuntimeError("historical permission input")
    current = (data / "current-human-access.json").read_bytes()
    if (
        not 0 < len(current) <= 1024 * 1024
        or current != (project / "docs/contracts/human-access.json").read_bytes()
    ):
        raise RuntimeError("current permission source projection")
    return {"human-access.json": historical, "current-human-access.json": current}


def verify_permission_archives(
    source: Path, wheel: Path, expected: dict[str, bytes]
) -> dict[str, dict[str, str | int]]:
    if set(expected) != {"human-access.json", "current-human-access.json"} or any(
        type(raw) is not bytes or not 0 < len(raw) <= 1024 * 1024 for raw in expected.values()
    ):
        raise RuntimeError("permission archive inputs")
    return _verify_catalog_archive_members(source, wheel, expected)


def verify_resource_schema_archives(
    source: Path, wheel: Path, project: Path
) -> dict[str, dict[str, str | int]]:
    """Bind both archives to the fixed resource schema independently of the runtime loader."""
    asset = project / "src" / PACKAGE / "data" / RESOURCE_SCHEMA
    descriptor = os.open(asset, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != 1_415_756:
            raise RuntimeError("resource contract source")
        raw = stream.read(1_415_756 + 1)
    if len(raw) != 1_415_756 or hashlib.sha256(raw).hexdigest() != (
        "baa84bebc4f219859bd26b079c32e98ce00e7b5eabcc1fdfbb3f4b6bb28d54fa"
    ):
        raise RuntimeError("resource contract source")
    return _verify_catalog_archive_members(source, wheel, {RESOURCE_SCHEMA: raw})


def _verify_catalog_archive_members(source, wheel, expected):
    with tarfile.open(source) as archive, ZipFile(wheel) as installed:
        members = archive.getmembers()
        roots = {PurePosixPath(member.name).parts[0] for member in members}
        if len(roots) != 1:
            raise RuntimeError("catalog source archive")
        root = roots.pop()
        for name, content in expected.items():
            relative = f"{PACKAGE}/data/{name}"
            matches = [member for member in members if member.name == f"{root}/src/{relative}"]
            if len(matches) != 1 or not matches[0].isfile() or matches[0].size != len(content):
                raise RuntimeError("catalog source archive")
            stream = archive.extractfile(matches[0])
            assert stream is not None
            with stream:
                if stream.read(len(content) + 1) != content:
                    raise RuntimeError("catalog source archive")
            if (
                installed.namelist().count(relative) != 1
                or stat.S_IFMT(installed.getinfo(relative).external_attr >> 16)
                not in {0, stat.S_IFREG}
                or installed.getinfo(relative).file_size != len(content)
                or installed.read(relative) != content
            ):
                raise RuntimeError("catalog wheel archive")
    return {
        name: {
            "source_sha256": hashlib.sha256(content).hexdigest(),
            "sdist_sha256": hashlib.sha256(content).hexdigest(),
            "wheel_sha256": hashlib.sha256(content).hexdigest(),
            "size": len(content),
        }
        for name, content in expected.items()
    }


def support_instruction_source_bytes(project: Path) -> dict[str, bytes]:
    generator = runpy.run_path(str(project / "tools/specialist-contracts/generate.py"))
    sources = generator["source_bytes"](project)
    prefix = "support-agent-skills/"
    expected = {
        name.removeprefix(prefix): content
        for name, content in sources.items()
        if name.startswith(prefix + "skills/")
    }
    data = project / "src" / PACKAGE / "data"
    actual = generator["projected_instruction_paths"](data)
    if actual != {prefix + name for name in expected}:
        raise RuntimeError("support instruction source inventory")
    for name, content in expected.items():
        if generator["read_instruction"](data / prefix / name) != content:
            raise RuntimeError("support instruction source bytes")
    return expected


def verify_support_instruction_archives(
    source: Path, wheel: Path, expected: dict[str, bytes]
) -> dict[str, dict[str, str | int]]:
    if (
        not expected
        or len(expected) > 64
        or any(
            not name.startswith("skills/")
            or not name.endswith(".md")
            or ".." in PurePosixPath(name).parts
            or type(content) is not bytes
            or not 0 < len(content) <= 1024 * 1024
            for name, content in expected.items()
        )
        or sum(map(len, expected.values())) > 8 * 1024 * 1024
    ):
        raise RuntimeError("support instruction source inputs")
    with tarfile.open(source) as archive, ZipFile(wheel) as installed:
        members = archive.getmembers()
        roots = {PurePosixPath(member.name).parts[0] for member in members}
        if len(roots) != 1:
            raise RuntimeError("support instruction source archive")
        source_prefix = roots.pop() + f"/src/{PACKAGE}/data/support-agent-skills/"
        wheel_prefix = f"{PACKAGE}/data/support-agent-skills/"
        if any(
            member.filename.startswith(wheel_prefix + "skills/")
            and member.is_dir()
            and stat.S_IFMT(member.external_attr >> 16) not in {0, stat.S_IFDIR}
            for member in installed.infolist()
        ):
            raise RuntimeError("support instruction wheel directory")
        source_members = [
            member
            for member in members
            if member.name.startswith(source_prefix + "skills/") and not member.isdir()
        ]
        wheel_members = [
            member
            for member in installed.infolist()
            if member.filename.startswith(wheel_prefix + "skills/") and not member.is_dir()
        ]
        if (
            len(source_members) != len(expected)
            or len(wheel_members) != len(expected)
            or {member.name.removeprefix(source_prefix) for member in source_members}
            != set(expected)
            or {member.filename.removeprefix(wheel_prefix) for member in wheel_members}
            != set(expected)
        ):
            raise RuntimeError("support instruction archive inventory")
        for member in source_members:
            content = expected[member.name.removeprefix(source_prefix)]
            if not member.isfile() or member.mode & 0o111 or member.size != len(content):
                raise RuntimeError("support instruction source archive")
            stream = archive.extractfile(member)
            assert stream is not None
            with stream:
                if stream.read(len(content) + 1) != content:
                    raise RuntimeError("support instruction source archive")
        for member in wheel_members:
            content = expected[member.filename.removeprefix(wheel_prefix)]
            mode = member.external_attr >> 16
            if (
                stat.S_IFMT(mode) not in {0, stat.S_IFREG}
                or mode & 0o111
                or member.file_size != len(content)
                or installed.read(member) != content
            ):
                raise RuntimeError("support instruction wheel archive")
    return {
        name: {
            "source_sha256": hashlib.sha256(content).hexdigest(),
            "sdist_sha256": hashlib.sha256(content).hexdigest(),
            "wheel_sha256": hashlib.sha256(content).hexdigest(),
            "size": len(content),
        }
        for name, content in expected.items()
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--agent-runtime",
        action="store_true",
        help="Prove the locked agent-runtime extra using retained wheels and isolated imports.",
    )
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    source_catalogs = catalog_source_bytes(project)
    source_permissions = permission_source_bytes(project)
    source_instructions = support_instruction_source_bytes(project)
    descriptor = os.open(project / "uv.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 1024 * 1024:
            raise RuntimeError("runtime lock source")
        source_lock = stream.read(1024 * 1024 + 1)
        if not 0 < len(source_lock) <= 1024 * 1024:
            raise RuntimeError("runtime lock source")
    metadata = tomllib.loads((project / "pyproject.toml").read_text())
    env = os.environ.copy()
    evidence = None
    if args.agent_runtime:
        import agent_runtime_proof as proof

        sandbox = proof.sandbox_prefix()
        # No provider credentials, index credentials or inherited import settings
        # reach the build or consumer. Only the public package index is used.
        env = {
            key: os.environ[key]
            for key in ("PATH", "SYSTEMROOT", "TMPDIR", "LANG")
            if key in os.environ
        }
        env.update(
            PYTHONDONTWRITEBYTECODE="1",
            OPENAI_AGENTS_DISABLE_TRACING="1",
            UV_NO_CONFIG="1",
            UV_PYTHON_DOWNLOADS="never",
            UV_KEYRING_PROVIDER="disabled",
            UV_DEFAULT_INDEX="https://pypi.org/simple",
            PIP_CONFIG_FILE=os.devnull,
            PIP_INDEX_URL="https://pypi.org/simple",
            PIP_DISABLE_PIP_VERSION_CHECK="1",
        )
        evidence = Path(tempfile.mkdtemp(prefix="agent-runtime-proof-")).resolve()
        print(f"Agent runtime evidence: {evidence}", flush=True)
        for name in ("pyproject.toml", "uv.lock"):
            (evidence / name).write_bytes((project / name).read_bytes())
    # Keep index credentials in their intended environment; discard import/venv leakage.
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory(prefix="wheel-smoke-") as directory:
        temporary = Path(directory).resolve()
        dist = (evidence or temporary) / "dist"
        if args.agent_runtime:
            env["UV_CACHE_DIR"] = str(temporary / "uv-cache")
            env["PIP_CACHE_DIR"] = str(temporary / "pip-cache")
        # Default build creates an sdist, then a wheel in fresh extracted staging.
        run([sys.executable, "-m", "build", "--outdir", str(dist)], cwd=project, env=env)
        sources = list(dist.glob("*.tar.gz"))
        if len(sources) != 1:
            raise RuntimeError("Expected exactly one freshly built source distribution")
        verify_source_archive(sources[0], metadata["project"]["name"])
        wheels = list(dist.glob("*.whl"))
        if len(wheels) != 1:
            raise RuntimeError("Expected exactly one freshly built wheel")
        lock_identity = verify_lock_archives(sources[0], wheels[0], source_lock)
        schema_identity = verify_resource_schema_archives(sources[0], wheels[0], project)
        catalog_identity = verify_catalog_archives(sources[0], wheels[0], source_catalogs)
        permission_identity = verify_permission_archives(sources[0], wheels[0], source_permissions)
        instruction_identity = verify_support_instruction_archives(
            sources[0], wheels[0], source_instructions
        )
        print(json.dumps({"runtime_lock_archives": lock_identity}, sort_keys=True), flush=True)
        print(json.dumps({"resource_schema_archives": schema_identity}, sort_keys=True), flush=True)
        print(json.dumps({"catalog_source_archives": catalog_identity}, sort_keys=True), flush=True)
        print(
            json.dumps({"permission_source_archives": permission_identity}, sort_keys=True),
            flush=True,
        )
        print(
            json.dumps({"support_instruction_archives": instruction_identity}, sort_keys=True),
            flush=True,
        )
        if evidence is not None:
            (evidence / "runtime-lock-archives.json").write_text(
                json.dumps(lock_identity, sort_keys=True) + "\n"
            )
            (evidence / "resource-schema-archives.json").write_text(
                json.dumps(schema_identity, sort_keys=True) + "\n"
            )
            (evidence / "catalog-source-archives.json").write_text(
                json.dumps(catalog_identity, sort_keys=True) + "\n"
            )
            (evidence / "permission-source-archives.json").write_text(
                json.dumps(permission_identity, sort_keys=True) + "\n"
            )
            (evidence / "support-instruction-archives.json").write_text(
                json.dumps(instruction_identity, sort_keys=True) + "\n"
            )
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
        selected = {}
        retained = {}
        if args.agent_runtime:
            assert evidence is not None
            export = subprocess.run(
                [
                    "uv",
                    "export",
                    "--locked",
                    "--extra",
                    "agent-runtime",
                    "--no-default-groups",
                    "--no-emit-local",
                    "--no-header",
                    "--no-annotate",
                ],
                cwd=project,
                env=env,
                check=True,
                timeout=180,
                capture_output=True,
                text=True,
            ).stdout
            (evidence / "selected-requirements.txt").write_text(export)
            selected = proof.selected_requirements(export)
            wheel_rows = proof.selected_wheels((project / "uv.lock").read_bytes(), selected)
            retained = proof.retain_wheels(wheel_rows, evidence / "wheels")
            (evidence / "selected-wheels.json").write_text(
                json.dumps(wheel_rows, sort_keys=True, indent=2) + "\n"
            )
            run(
                ["uv", "venv", "--python", sys.executable, str(environment)], cwd=temporary, env=env
            )
            bootstrap = proof.environment_files(environment)
            (evidence / "environment-bootstrap.json").write_text(
                json.dumps(bootstrap, sort_keys=True, indent=2) + "\n"
            )
        run(
            [
                "uv",
                "sync",
                "--locked",
                "--no-install-project",
                "--no-default-groups",
                *(
                    [
                        "--extra",
                        "agent-runtime",
                        "--no-build",
                        "--link-mode",
                        "copy",
                        "--python",
                        sys.executable,
                    ]
                    if args.agent_runtime
                    else []
                ),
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
                str(wheels[0]),
            ],
            cwd=temporary,
            env=env,
        )
        payload = json.dumps(
            [PACKAGE, metadata["project"]["name"], wheel_metadata["Version"], RESOURCES]
        )
        expected_lock = temporary / "expected-runtime-lock"
        expected_lock.write_bytes(source_lock)
        lock_report = (evidence or temporary) / "runtime-lock-installed.json"
        run(
            [
                *(sandbox if args.agent_runtime else []),
                str(python),
                "-I",
                "-B",
                "-c",
                VERIFY_LOCK,
                json.dumps([PACKAGE, RUNTIME_LOCK, str(expected_lock), str(lock_report)]),
            ],
            cwd=temporary,
            env=env,
        )
        expected_catalogs = {}
        for name, content in source_catalogs.items():
            expected_file = temporary / "expected-catalogs" / name
            expected_file.parent.mkdir(parents=True, exist_ok=True)
            expected_file.write_bytes(content)
            expected_catalogs[name] = str(expected_file)
        run(
            [
                *(sandbox if args.agent_runtime else []),
                str(python),
                "-I",
                "-B",
                "-c",
                VERIFY_CATALOGS,
                json.dumps(
                    [
                        PACKAGE,
                        expected_catalogs,
                        str((evidence or temporary) / "catalog-source-installed.json"),
                    ]
                ),
            ],
            cwd=temporary,
            env=env,
        )
        expected_instructions = {}
        for name, content in source_instructions.items():
            expected_file = temporary / "expected-instructions" / name
            expected_file.parent.mkdir(parents=True, exist_ok=True)
            expected_file.write_bytes(content)
            expected_instructions[name] = str(expected_file)
        run(
            [
                *(sandbox if args.agent_runtime else []),
                str(python),
                "-I",
                "-B",
                "-c",
                VERIFY_SUPPORT_INSTRUCTIONS,
                json.dumps(
                    [
                        PACKAGE,
                        expected_instructions,
                        str((evidence or temporary) / "support-instruction-installed.json"),
                    ]
                ),
            ],
            cwd=temporary,
            env=env,
        )
        if not args.agent_runtime:
            run([str(python), "-I", "-c", VERIFY, payload], cwd=temporary, env=env)
        if args.agent_runtime:
            assert evidence is not None
            consumer = subprocess.run(
                [*sandbox, str(python), "-I", "-B", "-c", proof.CONSUMER + "\n" + VERIFY, payload],
                cwd=temporary,
                env=env,
                check=True,
                timeout=180,
                capture_output=True,
                text=True,
            )
            report = json.loads(consumer.stdout)
            (evidence / "consumer.json").write_text(consumer.stdout)
            app_name = proof.canonicalize_name(metadata["project"]["name"])
            retained[app_name] = wheels[0]
            expected = {name: version for name, (version, _) in selected.items()}
            expected[app_name] = wheel_metadata["Version"]
            wheel_hashes = {
                name: row["hash"].removeprefix("sha256:") for name, row in wheel_rows.items()
            }
            wheel_hashes[app_name] = proof.hashlib.sha256(wheels[0].read_bytes()).hexdigest()
            try:
                observation = proof.observe_installation(report, owned_prefix=environment)
                (evidence / "installed-files.json").write_text(
                    json.dumps(observation, sort_keys=True) + "\n"
                )
                result = proof.verify_installation(
                    report,
                    retained,
                    expected,
                    app_name,
                    wheel_hashes,
                    bootstrap,
                    owned_prefix=environment,
                )
            except Exception as error:
                failure = (
                    error.details
                    if isinstance(error, proof.InstallationMismatch)
                    else {
                        "check": str(error)
                        if re.fullmatch(r"agent_runtime_[a-z_]+", str(error))
                        else "verification_error",
                        "exception_type": type(error).__name__,
                    }
                )
                (evidence / "verification-failure.json").write_text(
                    json.dumps(failure, sort_keys=True, indent=2) + "\n"
                )
                raise
            result.update(
                lock_sha256=proof.hashlib.sha256((project / "uv.lock").read_bytes()).hexdigest(),
                extra="agent-runtime",
                default_groups=False,
                target={
                    key: report[key] for key in ("python", "implementation", "abi", "platform")
                },
                evidence_scope="local-installed-wheel-content; no C21 image or runtime qualification",
                consumer_os_network_profile=proof.NETWORK_PROFILE,
                consumer_os_network_denial_observed=report["os_network_denial_observed"],
            )
            (evidence / "result.json").write_text(
                json.dumps(result, sort_keys=True, indent=2) + "\n"
            )
        for script in metadata["project"].get("scripts", {}):
            command = binaries / (script + ".exe" if os.name == "nt" else script)
            run([str(command), "--help"], cwd=temporary, env=env)
        print("Installed-wheel smoke passed")


if __name__ == "__main__":
    main()
