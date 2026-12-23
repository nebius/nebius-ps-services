"""Fixed M72 metadata controls; fake packaged data is not installed proof."""

import ast
import copy
import hashlib
import json
from importlib.resources import files

import pytest

from ai_support.contracts import canonical_json
from ai_support.db import workspace_archive_registration_schema as schema


def closure():
    root = files("ai_support").parent

    def source(module):
        path = root.joinpath(*module.split("."))
        return (
            path.with_suffix(".py") if path.with_suffix(".py").is_file() else path / "__init__.py"
        )

    seen = set()
    pending = ["ai_support.cloud_workspaces.archive_lifecycle_migration"]

    def add(module):
        if module.startswith("ai_support") and source(module).is_file() and module not in seen:
            pending.append(module)

    while pending:
        module = pending.pop()
        if module in seen:
            continue
        seen.add(module)
        path = source(module)
        pieces = module.split(".")
        for index in range(1, len(pieces)):
            add(".".join(pieces[:index]))
        package = pieces if path.name == "__init__.py" else pieces[:-1]
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                name = (
                    ".".join(
                        package[: len(package) - node.level + 1]
                        + (node.module.split(".") if node.module else [])
                    )
                    if node.level
                    else node.module or ""
                )
                add(name)
                for alias in node.names:
                    add(name + "." + alias.name)
    return sorted(source(module).relative_to(root).as_posix() for module in seen)


def document():
    value = json.loads(
        files("ai_support").joinpath("data/application-migrations.json").read_bytes()
    )
    assert value["target_version"] == 72
    assert value["units"][71] == {
        "version": 72,
        "entrypoint": schema.ENTRYPOINT,
        "source_paths": closure(),
    }
    return value


def packaged(monkeypatch, raw, altered_source=None):
    package = files("ai_support")

    class Resource:
        def __init__(self, name):
            self.name = name

        def read_bytes(self):
            if self.name == "data/application-migrations.json":
                return raw
            result = package.joinpath(self.name).read_bytes()
            return (
                result + b"\n# changed packaged source\n" if self.name == altered_source else result
            )

    class Package:
        def joinpath(self, name):
            return Resource(name)

    monkeypatch.setattr(
        schema, "files", lambda anchor: Package() if anchor == "ai_support" else None
    )


def test_m72_finite_closure_does_not_import_mutable_current_owners():
    paths = set(closure())
    assert paths >= schema.CORE_SOURCES
    assert not paths & {
        "ai_support/db/migration_inventory.py",
        "ai_support/deployment_control/installation_domain_profiles.py",
    }


def test_fixed_metadata_digests_bind_complete_source_selected_prefix():
    value = document()
    assert (
        hashlib.sha256(canonical_json(value["units"][:71])).hexdigest()
        == schema.PREDECESSOR_UNITS_SHA256
    )
    assert (
        hashlib.sha256(canonical_json(value["units"][71])).hexdigest() == schema.ARCHIVE_UNIT_SHA256
    )


@pytest.mark.parametrize("target", [72, 73, 75])
def test_exact_prefix_accepts_later_envelope_without_future_authority(monkeypatch, target):
    value = document()
    value["target_version"] = target
    value["units"].extend({"future_data_only": number} for number in range(72, target))
    packaged(monkeypatch, canonical_json(value))
    units = schema._fixed_inventory()
    assert units == tuple(value["units"][:72])
    assert len(units) == 72


@pytest.mark.parametrize("index", [0, 70, 71])
@pytest.mark.parametrize(
    "mutation",
    ["version", "version_float", "entrypoint", "missing", "extra", "reorder", "duplicate", "path"],
)
def test_any_authenticated_unit_metadata_change_refuses(monkeypatch, index, mutation):
    value = document()
    unit = value["units"][index]
    if mutation == "version":
        unit["version"] = True
    elif mutation == "version_float":
        unit["version"] = float(unit["version"])
    elif mutation == "entrypoint":
        unit["entrypoint"] += "_other"
    elif mutation == "missing":
        del unit["entrypoint"]
    elif mutation == "extra":
        unit["extra"] = None
    elif mutation == "reorder":
        value["units"][index], value["units"][1] = value["units"][1], value["units"][index]
    elif mutation == "duplicate":
        unit["source_paths"].append(unit["source_paths"][0])
    else:
        unit["source_paths"][0] = "ai_support/../outside.py"
    packaged(monkeypatch, json.dumps(value).encode())
    with pytest.raises(ValueError, match="workspace_archive_registration"):
        schema._fixed_inventory()


@pytest.mark.parametrize(
    "mutation",
    [
        "format",
        "domain",
        "target_bool",
        "target_float",
        "target_small",
        "count",
        "units_type",
        "missing",
        "extra",
        "reordered_paths",
        "missing_path",
        "extra_path",
    ],
)
def test_closed_envelope_and_m72_source_metadata_refuse(monkeypatch, mutation):
    value = document()
    if mutation in {"format", "domain"}:
        value[mutation] = "other"
    elif mutation.startswith("target_"):
        value["target_version"] = {"target_bool": True, "target_float": 72.0, "target_small": 71}[
            mutation
        ]
    elif mutation == "count":
        value["units"].append(copy.deepcopy(value["units"][-1]))
    elif mutation == "units_type":
        value["units"] = {}
    elif mutation == "missing":
        del value["format"]
    elif mutation == "extra":
        value["extra"] = None
    elif mutation == "reordered_paths":
        value["units"][-1]["source_paths"].reverse()
    elif mutation == "missing_path":
        value["units"][-1]["source_paths"].pop()
    else:
        value["units"][-1]["source_paths"].append("ai_support/extra.py")
    packaged(monkeypatch, json.dumps(value).encode())
    with pytest.raises(ValueError):
        schema._fixed_inventory()


@pytest.mark.parametrize(
    "raw", [b"", b"null", b"{}", b"{", b'{"units":[],"units":[]}', b" " * 65537]
)
def test_malformed_duplicate_or_oversize_packaged_bytes_refuse(monkeypatch, raw):
    packaged(monkeypatch, raw)
    with pytest.raises(ValueError):
        schema._fixed_inventory()


@pytest.mark.parametrize(
    "altered", ["none", "source", "checksums", "target", "postconditions", "singleton"]
)
def test_actual_packaged_source_bytes_are_checked_before_catalog(monkeypatch, altered):
    value = document()
    expected = []
    for unit in value["units"]:
        inputs = []
        for path in unit["source_paths"]:
            raw = files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
            inputs.append(
                {"path": path, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            )
        checksum = hashlib.sha256(
            canonical_json(
                {"version": unit["version"], "entrypoint": unit["entrypoint"], "inputs": inputs}
            )
        ).hexdigest()
        expected.append((unit["version"], checksum))
    packaged(
        monkeypatch,
        canonical_json(value),
        "db/workspace_archive_registration_schema.py" if altered == "source" else None,
    )
    monkeypatch.setattr(schema, "_checked_binding", lambda *_: None)

    class CatalogReached(Exception):
        pass

    def catalog(*_):
        raise CatalogReached

    class Cursor:
        def __init__(self, rows):
            self.rows = rows

        def fetchall(self):
            return self.rows

    class Connection:
        def execute(self, statement):
            if "checksums" in statement:
                return Cursor(
                    expected[:-1] + [(72, "0" * 64)] if altered == "checksums" else expected
                )
            assert statement == "SELECT singleton,origin FROM aep.application_schema_origin"
            return Cursor(
                [
                    (
                        altered != "singleton",
                        {
                            "target_version": 73 if altered == "target" else 72,
                            "postconditions_version": True if altered == "postconditions" else 22,
                        },
                    )
                ]
            )

    monkeypatch.setattr(schema.predecessor, "_catalog", catalog)
    with pytest.raises(CatalogReached if altered == "none" else ValueError):
        schema.verify_installed_catalog(Connection(), {})
