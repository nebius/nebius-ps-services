"""The ``nebius_vpngw.nebius`` subpackage: SDK shadowing, layering, and bootstrap order."""

from __future__ import annotations

import ast
import importlib
import re
from collections.abc import Iterator
from pathlib import Path

import nebius_vpngw
from nebius_vpngw import handoff_bootstrap

PACKAGE_ROOT = Path(nebius_vpngw.__file__).resolve().parent
SERVICE_ROOT = PACKAGE_ROOT.parent.parent
NEBIUS_DIR = PACKAGE_ROOT / "nebius"
FORBIDDEN_LAYERS = ("deploy", "agent", "cli")


def _inside_source_tree(module: object) -> bool:
    file = getattr(module, "__file__", None)
    return file is not None and Path(file).resolve().is_relative_to(PACKAGE_ROOT)


def test_subpackage_name_does_not_shadow_the_nebius_sdk() -> None:
    for name in (
        "nebius_vpngw.nebius",
        "nebius_vpngw.nebius.policy",
        "nebius_vpngw.nebius.errors",
        "nebius_vpngw.nebius.pagination",
        "nebius_vpngw.nebius.compute",
        "nebius_vpngw.nebius.vpc",
    ):
        importlib.import_module(name)

    vpc_v1 = importlib.import_module("nebius.api.nebius.vpc.v1")
    sdk = importlib.import_module("nebius.sdk")

    assert not _inside_source_tree(vpc_v1)
    assert not _inside_source_tree(sdk)
    assert vpc_v1.__name__ == "nebius.api.nebius.vpc.v1"
    assert sdk.__name__ == "nebius.sdk"


def _absolute_imports(path: Path, package: str) -> list[tuple[str, tuple[str, ...]]]:
    """(absolute module, imported names) for every import in one source file.

    ``package`` is the dotted package the file lives in, used to resolve
    relative imports. Derived from the AST; nothing is executed.
    """

    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[str, tuple[str, ...]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend((alias.name, ()) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names = tuple(alias.name for alias in node.names)
            if node.level == 0:
                found.append((node.module or "", names))
                continue
            base = package.split(".")
            base = base[: len(base) - (node.level - 1)]
            module = ".".join([*base, *([node.module] if node.module else [])])
            found.append((module, names))
    return found


def _package_of(relative: str) -> str:
    parts = Path(relative).with_suffix("").parts[:-1]
    return ".".join(("nebius_vpngw", *parts))


def _adapter_imports(root: Path) -> Iterator[tuple[str, str, tuple[str, ...]]]:
    """Resolve relative imports in the containing package, including nested __init__.py."""
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        for module, names in _absolute_imports(path, _package_of(f"nebius/{relative}")):
            yield relative, module, names


def test_nebius_subpackage_modules_exist() -> None:
    assert {path.relative_to(NEBIUS_DIR).as_posix() for path in NEBIUS_DIR.rglob("*.py")} >= {
        "__init__.py",
        "policy.py",
        "errors.py",
        "pagination.py",
        "compute.py",
        "vpc.py",
        "quotas.py",
    }


def test_nebius_subpackage_never_imports_upper_layers() -> None:
    offenders: list[str] = []
    for relative, module, names in _adapter_imports(NEBIUS_DIR):
        candidates = [module, *(f"{module}.{name}" for name in names)]
        for candidate in candidates:
            for layer in FORBIDDEN_LAYERS:
                forbidden = f"nebius_vpngw.{layer}"
                if candidate == forbidden or candidate.startswith(forbidden + "."):
                    offenders.append(f"{relative}: {candidate}")
    assert offenders == []


def test_nebius_subpackage_imports_only_siblings_from_vpngw() -> None:
    offenders: list[str] = []
    for relative, module, _names in _adapter_imports(NEBIUS_DIR):
        if not (module == "nebius_vpngw" or module.startswith("nebius_vpngw.")):
            continue
        if module == "nebius_vpngw.nebius" or module.startswith("nebius_vpngw.nebius."):
            continue
        offenders.append(f"{relative}: {module}")
    assert offenders == []


def test_layering_audit_detects_relative_and_absolute_upper_layer_imports(tmp_path: Path) -> None:
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from ..deploy import vm_manager\n"
        "from ..agent.main import x\n"
        "import nebius_vpngw.cli\n"
        "from nebius_vpngw.deploy.route_manager import RouteManager\n"
        "from .policy import ReadPolicy\n",
        encoding="utf-8",
    )

    found = _absolute_imports(sample, "nebius_vpngw.nebius")

    assert ("nebius_vpngw.deploy", ("vm_manager",)) in found
    assert ("nebius_vpngw.agent.main", ("x",)) in found
    assert ("nebius_vpngw.cli", ()) in found
    assert ("nebius_vpngw.deploy.route_manager", ("RouteManager",)) in found
    assert ("nebius_vpngw.nebius.policy", ("ReadPolicy",)) in found


def _bootstrap_relative_paths() -> list[str]:
    return [relative for _name, relative in handoff_bootstrap.SOURCES]


def _nebius_modules_imported_by(relative: str) -> set[str]:
    """Relative paths ``nebius/<x>.py`` that the source file imports from the subpackage."""

    path = PACKAGE_ROOT / relative
    needed: set[str] = set()
    for module, names in _absolute_imports(path, _package_of(relative)):
        if module == "nebius_vpngw.nebius":
            needed.update(f"nebius/{name}.py" for name in names)
        elif module.startswith("nebius_vpngw.nebius."):
            needed.add(module.removeprefix("nebius_vpngw.").replace(".", "/") + ".py")
    return needed


def test_bootstrap_sources_load_nebius_modules_before_their_importers() -> None:
    paths = _bootstrap_relative_paths()
    problems: list[str] = []
    for index, relative in enumerate(paths):
        for needed in sorted(_nebius_modules_imported_by(relative)):
            if relative == needed:
                continue
            if needed not in paths[:index]:
                problems.append(f"{relative} imports {needed}, not earlier in SOURCES")
    assert problems == []


def test_bootstrap_sources_include_at_least_one_nebius_importer() -> None:
    importers = [
        relative
        for relative in _bootstrap_relative_paths()
        if _nebius_modules_imported_by(relative)
    ]
    assert importers, "the ordering audit would pass vacuously"


# --- shadowing guard: the package directory must never become a import root ----
#
# ``nebius_vpngw/nebius/`` would shadow the Nebius SDK's top-level ``nebius``
# package for any process whose cwd or ``sys.path`` is ``src/nebius_vpngw``.

_WORKING_DIRECTORY = re.compile(r"^\s*WorkingDirectory\s*=\s*(?P<path>\S+)", re.MULTILINE)
_PACKAGE_PATH = re.compile(r"(^|/)nebius_vpngw(/|$)")
_SYS_PATH_USE = re.compile(r"sys\.path[^\n]*nebius_vpngw|PYTHONPATH[^\n]*nebius_vpngw")


def _working_directories_in_package(text: str) -> list[str]:
    found = []
    for match in _WORKING_DIRECTORY.finditer(text):
        path = match.group("path").lstrip("-+!:").rstrip("/")
        if _PACKAGE_PATH.search(path):
            found.append(path)
    return found


def _path_insertions_of_package(text: str) -> list[str]:
    return [match.group(0) for match in _SYS_PATH_USE.finditer(text)]


def test_no_systemd_unit_runs_from_inside_the_package_directory() -> None:
    units = sorted((PACKAGE_ROOT / "systemd").iterdir())
    assert units, "the audit would pass vacuously"
    offenders = {
        unit.name: _working_directories_in_package(unit.read_text(encoding="utf-8"))
        for unit in units
        if unit.is_file()
    }
    assert {name: found for name, found in offenders.items() if found} == {}


def test_no_misc_script_puts_the_package_directory_on_sys_path() -> None:
    scripts = sorted(
        path for path in (SERVICE_ROOT / "misc").iterdir() if path.suffix in {".py", ".sh"}
    )
    assert scripts, "the audit would pass vacuously"
    offenders = {
        script.name: _path_insertions_of_package(script.read_text(encoding="utf-8"))
        for script in scripts
    }
    assert {name: found for name, found in offenders.items() if found} == {}


def test_shadowing_audit_detects_package_directory_roots() -> None:
    assert _working_directories_in_package(
        "[Service]\nWorkingDirectory=/opt/venv/lib/python3/site-packages/nebius_vpngw\n"
    )
    assert _working_directories_in_package("WorkingDirectory=-/srv/src/nebius_vpngw/\n")
    assert not _working_directories_in_package("WorkingDirectory=/var/lib/nebius-vpngw\n")
    assert not _working_directories_in_package("WorkingDirectory=/srv/src/nebius_vpngw_tools\n")
    assert _path_insertions_of_package('sys.path.insert(0, "src/nebius_vpngw")')
    assert _path_insertions_of_package("PYTHONPATH=/srv/src/nebius_vpngw python x.py")
    assert not _path_insertions_of_package('sys.path.insert(0, "src")')


_SDK_LIFETIME_CALLS = frozenset(
    {
        "_sdk",
        "build_credentials_file_sdk",
        "build_operator_sdk_client",
        "build_route_read_sdk",
        "close_sdk",
        "close_sdk_quietly",
        "optional_sdk_closer",
    }
)


def _called_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    aliases = {
        alias.asname: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.asname
    }
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                names.add(aliases.get(func.id, func.id))
            elif isinstance(func, ast.Attribute):
                names.add(func.attr)
    return names


def _sdk_importers(root: Path) -> set[str]:
    return {
        relative
        for relative, module, names in _adapter_imports(root)
        if module == "nebius.sdk" or (module == "nebius" and "sdk" in names)
    }


def _sdk_owners(root: Path) -> set[str]:
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if path != root / "sdk.py" and _called_names(path) & _SDK_LIFETIME_CALLS
    }


def test_only_the_sdk_module_constructs_the_public_sdk() -> None:
    assert _sdk_importers(NEBIUS_DIR) == {"sdk.py"}


def test_inside_the_package_only_the_client_owns_sdk_lifetimes() -> None:
    assert _sdk_owners(NEBIUS_DIR) == {"client.py"}


def test_nested_modules_cannot_inherit_root_sdk_exceptions(tmp_path: Path) -> None:
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "sdk.py").write_text(
        "from nebius.sdk import SDK\nbuild_operator_sdk_client()\n", encoding="utf-8"
    )
    (nested / "client.py").write_text(
        "from ..sdk import close_sdk as release\nrelease(handle)\n", encoding="utf-8"
    )
    (nested / "__init__.py").write_text(
        "from ...deploy import vm_manager\nfrom ..policy import ReadPolicy\n", encoding="utf-8"
    )

    assert _sdk_importers(tmp_path) == {"nested/sdk.py"}
    assert _sdk_owners(tmp_path) == {"nested/sdk.py", "nested/client.py"}
    imports = set(_adapter_imports(tmp_path))
    assert ("nested/__init__.py", "nebius_vpngw.deploy", ("vm_manager",)) in imports
    assert ("nested/__init__.py", "nebius_vpngw.nebius.policy", ("ReadPolicy",)) in imports


# Calling forms the typed client replaced. Inside ``nebius/`` none may be defined,
# assigned or imported; elsewhere none may be imported or used as an attribute.
_RETIRED_CALLING_FORMS = frozenset(
    {
        "ClientServices",
        "accepted_operation",
        "authorized_key_service",
        "bind_service",
        "for_bound_request",
        "iam_services",
        "observed_outcome",
        "operation_done",
        "operation_success",
        "originating_endpoint",
        "poll_listed_operation",
        "read_instance",
        "read_instance_by_name",
        "submit_on",
        "wait_for_completion",
    }
)
# Legal names elsewhere; inside the package a mutation descriptor exposes only the
# typed ``accept`` forms, and ``submit`` exists only on ``OperationServices``.
_PACKAGE_ONLY_RETIRED = {"bind": None, "submit": "nebius/services.py"}


def test_retired_calling_forms_are_gone_from_the_package_and_its_importers() -> None:
    found: list[str] = []
    for path in sorted(PACKAGE_ROOT.rglob("*.py")):
        relative = path.relative_to(PACKAGE_ROOT).as_posix()
        inside = relative.startswith("nebius/")
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            names: set[str] = set()
            if isinstance(node, ast.FunctionDef) and inside:
                names = {node.name}
                if _PACKAGE_ONLY_RETIRED.get(node.name, relative) != relative:
                    found.append(f"{relative}:{node.name}")
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and inside:
                names = {node.id}
            elif isinstance(node, ast.alias):
                names = {node.asname or node.name, node.name} if inside else {node.name}
            elif isinstance(node, ast.Attribute):
                names = {node.attr} & {"bind_service", "submit_on"}
            found.extend(f"{relative}:{name}" for name in sorted(names & _RETIRED_CALLING_FORMS))
    assert not found, found


def test_borrowed_capabilities_have_no_lifecycle_or_raw_transport():
    services = importlib.import_module("nebius_vpngw.nebius.services")
    client = importlib.import_module("nebius_vpngw.nebius.client")
    assert not hasattr(services.CloudServices, "over")
    assert not hasattr(client.NebiusClient, "sdk")
    assert not hasattr(client.NebiusClient, "cloud")
    assert "sdk_factory" not in client.CredentialsFile.__dataclass_fields__
    assert not hasattr(services.CloudServices, "close")
    for name in ("compute", "vpc", "iam", "operations"):
        for owner in (services.CloudServices, client.NebiusClient):
            capability = getattr(owner, name)
            assert isinstance(capability, property)
            assert capability.fset is None


def test_only_the_adapter_knows_the_proxy_status_signature() -> None:
    offenders = []
    for path in PACKAGE_ROOT.rglob("*.py"):
        if path.is_relative_to(NEBIUS_DIR):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if "header with status: 52" in node.value:
                    offenders.append(path.relative_to(PACKAGE_ROOT))
    assert offenders == []
