import importlib.util
import io
import json
import sys
import tarfile
from importlib import metadata, resources
from pathlib import Path
from zipfile import ZipFile

import pytest

PROJECT = Path(__file__).resolve().parents[2]
CATALOG_SOURCES = (
    "agent-templates.json",
    "capabilities.json",
    "support-agent-skills/catalog.json",
)


def file_identity(path):
    value = path.stat()
    return tuple(
        getattr(value, key)
        for key in ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
    )


def load_module(name, relative):
    spec = importlib.util.spec_from_file_location(name, PROJECT / relative)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def generator():
    return load_module("package_catalog_generator", "tools/specialist-contracts/generate.py")


@pytest.fixture
def smoke():
    return load_module("package_catalog_smoke", "scripts/smoke-wheel.py")


@pytest.fixture
def catalog_project(tmp_path):
    for name in CATALOG_SOURCES:
        target = tmp_path / "docs/contracts" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((PROJECT / "docs/contracts" / name).read_bytes())
    return tmp_path


def test_distribution():
    assert metadata.version("agent-execution-platform")


@pytest.mark.parametrize(
    "schema",
    [
        "capabilities.schema.json",
        "domain.schema.json",
        "role-catalog.schema.json",
        "model-credential-approvals.schema.json",
        "model-catalog-approvals.schema.json",
    ],
)
def test_distribution_schema_matches_contract(schema):
    packaged = resources.files("ai_support").joinpath("data", "schemas", schema).read_bytes()
    contract = Path(__file__).resolve().parents[2] / "docs/contracts/schemas" / schema
    assert packaged == contract.read_bytes()


@pytest.mark.parametrize("name", CATALOG_SOURCES)
def test_distribution_catalog_matches_contract(name):
    packaged = resources.files("ai_support").joinpath("data", *name.split("/")).read_bytes()
    assert packaged == (PROJECT / "docs/contracts" / name).read_bytes()


def test_catalog_generator_creates_nested_exact_copies_without_rewriting_current(
    generator, catalog_project
):
    assert generator.generate(catalog_project) == 0
    outputs = [catalog_project / "src/ai_support/data" / name for name in CATALOG_SOURCES]
    before = [file_identity(path) for path in outputs]
    assert generator.generate(catalog_project, check=True) == 0
    assert generator.generate(catalog_project) == 0
    for name, path, initial in zip(CATALOG_SOURCES, outputs, before, strict=True):
        assert path.read_bytes() == (catalog_project / "docs/contracts" / name).read_bytes()
        assert file_identity(path) == initial


def test_catalog_generator_check_does_not_create_outputs(generator, catalog_project):
    assert generator.generate(catalog_project, check=True) == 1
    assert not (catalog_project / "src").exists()


@pytest.mark.parametrize("name", CATALOG_SOURCES)
def test_catalog_generator_check_rejects_reformatted_bytes_without_writes(
    generator, catalog_project, name
):
    assert generator.generate(catalog_project) == 0
    output = catalog_project / "src/ai_support/data" / name
    altered = output.read_bytes() + b"\n"
    output.write_bytes(altered)
    before = file_identity(output)
    assert generator.generate(catalog_project, check=True) == 1
    assert output.read_bytes() == altered and file_identity(output) == before


@pytest.mark.parametrize("name", CATALOG_SOURCES)
@pytest.mark.parametrize(
    "change", ["invalid-json", "invalid-schema-version", "invalid-list", "invalid-row"]
)
def test_catalog_generator_validates_all_sources_before_effects(
    generator, catalog_project, name, change
):
    path = catalog_project / "docs/contracts" / name
    catalog = json.loads(path.read_bytes())
    if change == "invalid-json":
        content = b"{"
    else:
        if change == "invalid-schema-version":
            catalog["schema_version"] = True
        elif change == "invalid-list":
            catalog[generator.SOURCES[name][0]] = {}
        else:
            catalog[generator.SOURCES[name][0]] = ["not an object"]
        content = json.dumps(catalog).encode()
    path.write_bytes(content)
    with pytest.raises(ValueError):
        generator.generate(catalog_project)
    assert not (catalog_project / "src").exists()


def catalog_archives(tmp_path, expected, *, boundary=None, changed_name=None, change=None):
    source = tmp_path / "source.tar.gz"
    wheel = tmp_path / "application.whl"
    with tarfile.open(source, "w:gz") as archive, ZipFile(wheel, "w") as installed:
        for name, content in expected.items():
            for destination in ("sdist", "wheel"):
                selected = destination == boundary and name == changed_name
                if selected and change == "missing":
                    continue
                actual = content + b"\n" if selected and change == "reformatted" else content
                if destination == "sdist":
                    member = tarfile.TarInfo("package/src/ai_support/data/" + name)
                    member.size = len(actual)
                    archive.addfile(member, io.BytesIO(actual))
                    if selected and change == "duplicate":
                        archive.addfile(member, io.BytesIO(actual))
                else:
                    member_name = "ai_support/data/" + name
                    installed.writestr(member_name, actual)
                    if selected and change == "duplicate":
                        with pytest.warns(UserWarning, match="Duplicate name"):
                            installed.writestr(member_name, actual)
    return source, wheel


def test_catalog_smoke_compares_source_sdist_and_wheel_bytes(smoke, generator, catalog_project):
    generator.generate(catalog_project)
    expected = smoke.catalog_source_bytes(catalog_project)
    source, wheel = catalog_archives(catalog_project, expected)
    result = smoke.verify_catalog_archives(source, wheel, expected)
    assert set(result) == set(CATALOG_SOURCES)
    for name, row in result.items():
        assert row["source_sha256"] == row["sdist_sha256"] == row["wheel_sha256"]
        assert row["size"] == len(expected[name])


@pytest.mark.parametrize("name", CATALOG_SOURCES)
@pytest.mark.parametrize("boundary", ["sdist", "wheel"])
@pytest.mark.parametrize("change", ["missing", "reformatted", "duplicate"])
def test_catalog_smoke_refuses_archive_resource_changes(smoke, tmp_path, name, boundary, change):
    expected = {name: (PROJECT / "docs/contracts" / name).read_bytes() for name in CATALOG_SOURCES}
    source, wheel = catalog_archives(
        tmp_path, expected, boundary=boundary, changed_name=name, change=change
    )
    with pytest.raises(RuntimeError, match="catalog (source|wheel) archive"):
        smoke.verify_catalog_archives(source, wheel, expected)


@pytest.mark.parametrize("name", CATALOG_SOURCES)
@pytest.mark.parametrize("change", ["missing", "reformatted"])
def test_catalog_smoke_refuses_stale_source_projection(
    smoke, generator, catalog_project, name, change
):
    generator.generate(catalog_project)
    output = catalog_project / "src/ai_support/data" / name
    if change == "missing":
        output.unlink()
    else:
        output.write_bytes(output.read_bytes() + b"\n")
    with pytest.raises((FileNotFoundError, RuntimeError)):
        smoke.catalog_source_bytes(catalog_project)


@pytest.mark.parametrize("change", [None, "missing", "reformatted"])
def test_installed_catalog_smoke_requires_exact_resource_bytes(
    smoke, tmp_path, monkeypatch, change
):
    prefix = tmp_path / "environment"
    package = prefix / "ai_support"
    expected_files = {}
    for name in CATALOG_SOURCES:
        content = (PROJECT / "docs/contracts" / name).read_bytes()
        output = package / "data" / name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(content)
        expected_file = tmp_path / "expected" / name
        expected_file.parent.mkdir(parents=True, exist_ok=True)
        expected_file.write_bytes(content)
        expected_files[name] = str(expected_file)
    if change == "missing":
        output.unlink()
    elif change == "reformatted":
        output.write_bytes(content + b"\n")
    report = tmp_path / "installed-catalogs.json"
    monkeypatch.setattr(resources, "files", lambda package: prefix / package)
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(
        sys, "argv", ["consumer", json.dumps(["ai_support", expected_files, str(report)])]
    )
    if change is None:
        exec(smoke.VERIFY_CATALOGS, {})
        assert set(json.loads(report.read_bytes())) == set(CATALOG_SOURCES)
    else:
        with pytest.raises((AssertionError, FileNotFoundError)):
            exec(smoke.VERIFY_CATALOGS, {})
        assert not report.exists()
