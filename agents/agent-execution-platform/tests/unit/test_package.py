import importlib.util
import io
import json
import stat
import sys
import tarfile
import tomllib
from importlib import metadata, resources
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

PROJECT = Path(__file__).resolve().parents[2]
CATALOG_SOURCES = (
    "agent-templates.json",
    "capabilities.json",
    "support-agent-skills/catalog.json",
)
SUPPORT_SKILLS = (
    "code-fix",
    "code-review",
    "compute-troubleshooting",
    "context-management",
    "diagnosis",
    "evidence-query",
    "general-troubleshooting",
    "gpu-performance-troubleshooting",
    "knowledge-research",
    "network-troubleshooting",
    "orchestration",
    "repo-map",
    "risk-review",
    "storage-troubleshooting",
    "test-strategy",
    "triage",
    "verification",
)
SUPPORT_REFERENCES = (
    ("compute-troubleshooting", "compute"),
    ("diagnosis", "kubernetes"),
    ("diagnosis", "workload"),
    ("general-troubleshooting", "general"),
    ("gpu-performance-troubleshooting", "gpu"),
    ("knowledge-research", "public-web"),
    ("network-troubleshooting", "network"),
    ("orchestration", "delegation"),
    ("storage-troubleshooting", "storage"),
)
SUPPORT_FILES = tuple(
    sorted(
        [f"skills/support-{name}/SKILL.md" for name in SUPPORT_SKILLS]
        + [
            f"skills/support-{name}/references/{reference}.md"
            for name, reference in SUPPORT_REFERENCES
        ]
    )
)


def test_backend_image_context_includes_the_declared_wheel_resources():
    metadata = tomllib.loads((PROJECT / "pyproject.toml").read_text())
    resources = metadata["tool"]["setuptools"]["package-data"]["ai_support"]
    rules = (PROJECT / "deploy/backend/Dockerfile.dockerignore").read_text().splitlines()
    assert set("!src/ai_support/" + pattern for pattern in resources) == {
        rule for rule in rules if rule.startswith("!src/ai_support/data/")
    }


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
    for name in (
        *("docs/contracts/support-agent-skills/" + path for path in SUPPORT_FILES),
        "tools/specialist-contracts/generate.py",
    ):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((PROJECT / name).read_bytes())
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
                if selected and change == "same-size":
                    actual = bytes([content[0] ^ 1]) + content[1:]
                if destination == "sdist":
                    member = tarfile.TarInfo("package/src/ai_support/data/" + name)
                    member.size = len(actual)
                    archive.addfile(member, io.BytesIO(actual))
                    if selected and change == "duplicate":
                        archive.addfile(member, io.BytesIO(actual))
                else:
                    member_name = "ai_support/data/" + name
                    if selected and change == "symlink":
                        link = ZipInfo(member_name)
                        link.external_attr = (stat.S_IFLNK | 0o777) << 16
                        installed.writestr(link, actual)
                    else:
                        installed.writestr(member_name, actual)
                    if selected and change == "duplicate":
                        with pytest.warns(UserWarning, match="Duplicate name"):
                            installed.writestr(member_name, actual)
    return source, wheel


RESOURCE_SCHEMA = "schemas/resource-control-v1.schema.json"


def test_resource_schema_archives_use_the_fixed_component(smoke, tmp_path):
    data = (PROJECT / "src/ai_support/data" / RESOURCE_SCHEMA).read_bytes()
    source, wheel = catalog_archives(tmp_path, {RESOURCE_SCHEMA: data})
    assert f"data/{RESOURCE_SCHEMA}" in smoke.RESOURCES
    assert data != (PROJECT / "docs/contracts/schemas/domain.schema.json").read_bytes()
    row = smoke.verify_resource_schema_archives(source, wheel, PROJECT)[RESOURCE_SCHEMA]
    assert row["size"] == 1_415_756
    assert row["sdist_sha256"] == row["wheel_sha256"] == row["source_sha256"]
    assert (
        row["source_sha256"] == "baa84bebc4f219859bd26b079c32e98ce00e7b5eabcc1fdfbb3f4b6bb28d54fa"
    )


@pytest.mark.parametrize("boundary", ["sdist", "wheel"])
@pytest.mark.parametrize("change", ["missing", "duplicate", "reformatted", "same-size"])
def test_resource_schema_archive_drift_fails(smoke, tmp_path, boundary, change):
    data = (PROJECT / "src/ai_support/data" / RESOURCE_SCHEMA).read_bytes()
    source, wheel = catalog_archives(
        tmp_path,
        {RESOURCE_SCHEMA: data},
        boundary=boundary,
        changed_name=RESOURCE_SCHEMA,
        change=change,
    )
    with pytest.raises(RuntimeError, match="catalog (source|wheel) archive"):
        smoke.verify_resource_schema_archives(source, wheel, PROJECT)


def test_resource_schema_rejects_wheel_link_with_matching_bytes(smoke, tmp_path):
    data = (PROJECT / "src/ai_support/data" / RESOURCE_SCHEMA).read_bytes()
    source, wheel = catalog_archives(
        tmp_path,
        {RESOURCE_SCHEMA: data},
        boundary="wheel",
        changed_name=RESOURCE_SCHEMA,
        change="symlink",
    )
    with pytest.raises(RuntimeError, match="catalog wheel archive"):
        smoke.verify_resource_schema_archives(source, wheel, PROJECT)


@pytest.mark.parametrize("mutation", ["truncate", "append", "substitute"])
def test_resource_schema_refuses_coordinated_source_and_archive_drift(smoke, tmp_path, mutation):
    asset = Path("src/ai_support/data") / RESOURCE_SCHEMA
    raw = (PROJECT / asset).read_bytes()
    changed = {"truncate": raw[:-1], "append": raw + b"!", "substitute": raw[:-1] + b"!"}[mutation]
    (tmp_path / asset).parent.mkdir(parents=True)
    (tmp_path / asset).write_bytes(changed)
    source, wheel = catalog_archives(tmp_path, {RESOURCE_SCHEMA: changed})
    with pytest.raises(RuntimeError, match="resource contract source"):
        smoke.verify_resource_schema_archives(source, wheel, tmp_path)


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


def test_distribution_support_instruction_inventory_and_bytes(generator):
    capabilities = json.loads((PROJECT / "docs/contracts/capabilities.json").read_bytes())
    catalog = json.loads(
        (PROJECT / "docs/contracts/support-agent-skills/catalog.json").read_bytes()
    )
    assert generator.support_instruction_paths(capabilities, catalog) == SUPPORT_FILES
    assert catalog["bundle_version"] == "0.4.1" and catalog["schema_version"] == 3
    delegation = "skills/support-orchestration/references/delegation.md"
    assert {
        row["role_id"] for row in catalog["roles"] if delegation in row["required_references"]
    } == {
        "general-troubleshooter",
        "compute-troubleshooter",
        "gpu-troubleshooter",
        "network-troubleshooter",
        "storage-troubleshooter",
        "kubernetes-troubleshooter",
        "workload-troubleshooter",
        "code-fixer",
    }
    base = Path(str(resources.files("ai_support").joinpath("data", "support-agent-skills")))
    actual = {
        str(path.relative_to(base)) for path in (base / "skills").rglob("*") if path.is_file()
    }
    assert actual == set(SUPPORT_FILES)
    for name in SUPPORT_FILES:
        path = base / name
        assert not path.is_symlink() and not path.stat().st_mode & 0o111
        assert (
            path.read_bytes()
            == (PROJECT / "docs/contracts/support-agent-skills" / name).read_bytes()
        )


@pytest.fixture
def support_declarations():
    return {
        "skills": [
            {
                "skill_id": name,
                "entrypoint": f"skills/{name}/SKILL.md",
                "depends_on_skill_ids": ["beta"] if name == "alpha" else [],
                "content_kind": "instruction_only",
            }
            for name in ("alpha", "beta", "gamma")
        ]
    }, {
        "roles": [
            {
                "role_id": "role",
                "required_skills": ["alpha"],
                "optional_skills": ["gamma"],
                "required_references": ["skills/gamma/references/source.md"],
            }
        ]
    }


def test_support_selection_uses_only_structured_mandatory_closure(generator, support_declarations):
    capabilities, catalog = support_declarations
    assert generator.support_instruction_paths(capabilities, catalog) == (
        "skills/alpha/SKILL.md",
        "skills/beta/SKILL.md",
        "skills/gamma/references/source.md",
    )


def test_support_selection_preserves_normalized_ascii_skill_identity(generator):
    identity = "Skill.Name_v2-0"
    path = f"skills/{identity}/SKILL.md"
    capabilities = {
        "skills": [
            {
                "skill_id": identity,
                "entrypoint": path,
                "depends_on_skill_ids": [],
                "content_kind": "instruction_only",
            }
        ]
    }
    catalog = {
        "roles": [{"role_id": "role", "required_skills": [identity], "required_references": []}]
    }
    assert generator.support_instruction_paths(capabilities, catalog) == (path,)


def test_support_selection_bounds_depth_through_previously_visited_dependencies(generator):
    rows = [
        {
            "skill_id": f"skill-{index:02}",
            "entrypoint": f"skills/skill-{index:02}/SKILL.md",
            "depends_on_skill_ids": [f"skill-{index - 1:02}"] if index else [],
            "content_kind": "instruction_only",
        }
        for index in range(34)
    ]
    role = {
        "role_id": "role",
        "required_skills": [row["skill_id"] for row in rows],
        "required_references": [],
    }
    with pytest.raises(ValueError, match="depth"):
        generator.support_instruction_paths({"skills": rows}, {"roles": [role]})


@pytest.mark.parametrize(
    "change", ["cycle", "unknown", "duplicate", "entrypoint", "executable", "unsafe-reference"]
)
def test_support_selection_refuses_invalid_declarations(generator, support_declarations, change):
    capabilities, catalog = support_declarations
    if change == "cycle":
        capabilities["skills"][1]["depends_on_skill_ids"] = ["alpha"]
    elif change == "unknown":
        capabilities["skills"][0]["depends_on_skill_ids"] = ["unknown"]
    elif change == "duplicate":
        capabilities["skills"].append(capabilities["skills"][0])
    elif change == "entrypoint":
        capabilities["skills"][0]["entrypoint"] = "skills/beta/SKILL.md"
    elif change == "executable":
        capabilities["skills"][0]["content_kind"] = "executable"
    else:
        catalog["roles"][0]["required_references"] = ["skills/alpha/../secret.md"]
    with pytest.raises(ValueError):
        generator.support_instruction_paths(capabilities, catalog)


@pytest.mark.parametrize("change", ["missing", "linked", "executable", "empty"])
def test_instruction_inputs_are_validated_before_projection(generator, catalog_project, change):
    path = catalog_project / "docs/contracts/support-agent-skills" / SUPPORT_FILES[-1]
    if change == "missing":
        path.unlink()
    elif change == "linked":
        path.unlink()
        path.symlink_to(catalog_project / "docs/contracts/agent-templates.json")
    elif change == "executable":
        path.chmod(0o755)
    else:
        path.write_bytes(b"")
    with pytest.raises((ValueError, FileNotFoundError)):
        generator.generate(catalog_project)
    assert not (catalog_project / "src").exists()


@pytest.mark.parametrize("change", ["missing", "extra", "reformatted"])
def test_instruction_check_detects_inventory_and_bytes_without_writes(
    generator, catalog_project, change
):
    generator.generate(catalog_project)
    base = catalog_project / "src/ai_support/data/support-agent-skills"
    path = base / SUPPORT_FILES[0]
    if change == "missing":
        path.unlink()
    elif change == "extra":
        (path.parent / "unexpected.txt").write_bytes(b"extra")
    else:
        path.write_bytes(path.read_bytes() + b"\n")
    before = {str(p): (p.read_bytes(), file_identity(p)) for p in base.rglob("*") if p.is_file()}
    assert generator.generate(catalog_project, check=True) == 1
    if change == "extra":
        with pytest.raises(ValueError, match="Unexpected support projection"):
            generator.generate(catalog_project)
    after = {str(p): (p.read_bytes(), file_identity(p)) for p in base.rglob("*") if p.is_file()}
    assert after == before


def support_archives(tmp_path, expected, boundary=None, change=None):
    source, wheel = tmp_path / "source.tar.gz", tmp_path / "application.whl"
    with tarfile.open(source, "w:gz") as archive, ZipFile(wheel, "w") as installed:
        for destination in ("sdist", "wheel"):
            values = dict(expected)
            if destination == boundary and change == "extra":
                values["skills/extra/undeclared.md"] = b"extra"
            for position, (name, content) in enumerate(values.items()):
                selected = destination == boundary and position == 0
                if selected and change == "missing":
                    continue
                actual = content + b"\n" if selected and change == "reformatted" else content
                count = 2 if selected and change == "duplicate" else 1
                for duplicate in range(count):
                    if destination == "sdist":
                        member = tarfile.TarInfo(
                            "package/src/ai_support/data/support-agent-skills/" + name
                        )
                        member.size = len(actual)
                        member.mode = 0o755 if selected and change == "executable" else 0o644
                        if selected and change == "linked":
                            member.type, member.linkname, member.size = (
                                tarfile.SYMTYPE,
                                "elsewhere",
                                0,
                            )
                        archive.addfile(member, io.BytesIO(actual))
                    else:
                        member = ZipInfo("ai_support/data/support-agent-skills/" + name)
                        mode = (
                            stat.S_IFLNK | 0o644
                            if selected and change == "linked"
                            else stat.S_IFREG
                            | (0o755 if selected and change == "executable" else 0o644)
                        )
                        member.external_attr = mode << 16
                        if duplicate:
                            with pytest.warns(UserWarning, match="Duplicate name"):
                                installed.writestr(member, actual)
                        else:
                            installed.writestr(member, actual)
    return source, wheel


def test_support_archive_rejects_link_disguised_as_wheel_directory(smoke, tmp_path):
    expected = {"skills/alpha/SKILL.md": b"# exact\n"}
    source, wheel = support_archives(tmp_path, expected)
    with ZipFile(wheel, "a") as archive:
        link = ZipInfo("ai_support/data/support-agent-skills/skills/alias/")
        link.external_attr = (stat.S_IFLNK | 0o755) << 16
        archive.writestr(link, b"elsewhere")
    with pytest.raises(RuntimeError, match="support instruction wheel directory"):
        smoke.verify_support_instruction_archives(source, wheel, expected)


def test_support_smoke_compares_source_sdist_and_wheel(smoke, generator, catalog_project):
    generator.generate(catalog_project)
    expected = smoke.support_instruction_source_bytes(catalog_project)
    assert set(expected) == set(SUPPORT_FILES)
    source, wheel = support_archives(catalog_project, expected)
    result = smoke.verify_support_instruction_archives(source, wheel, expected)
    assert set(result) == set(SUPPORT_FILES)
    assert all(
        row["source_sha256"] == row["sdist_sha256"] == row["wheel_sha256"]
        for row in result.values()
    )


@pytest.mark.parametrize("boundary", ["sdist", "wheel"])
@pytest.mark.parametrize(
    "change", ["missing", "extra", "duplicate", "reformatted", "linked", "executable"]
)
def test_support_archive_inventory_and_content_refusals(smoke, tmp_path, boundary, change):
    expected = {"skills/alpha/SKILL.md": b"# exact\r\n"}
    source, wheel = support_archives(tmp_path, expected, boundary, change)
    with pytest.raises(RuntimeError, match="support instruction"):
        smoke.verify_support_instruction_archives(source, wheel, expected)


@pytest.mark.parametrize(
    "change", [None, "missing", "extra", "reformatted", "linked", "executable"]
)
def test_installed_support_inventory_and_content_refusals(smoke, tmp_path, monkeypatch, change):
    prefix = tmp_path / "environment"
    base = prefix / "ai_support/data/support-agent-skills"
    path = base / "skills/alpha/SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"# exact\r\n")
    expected = tmp_path / "expected.md"
    expected.write_bytes(path.read_bytes())
    if change == "missing":
        path.unlink()
    elif change == "extra":
        (path.parent / "extra.txt").write_bytes(b"extra")
    elif change == "reformatted":
        path.write_bytes(b"# exact\n")
    elif change == "linked":
        path.unlink()
        path.symlink_to(expected)
    elif change == "executable":
        path.chmod(0o755)
    report = tmp_path / "installed.json"
    monkeypatch.setattr(resources, "files", lambda package: prefix / package)
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "consumer",
            json.dumps(["ai_support", {"skills/alpha/SKILL.md": str(expected)}, str(report)]),
        ],
    )
    if change is None:
        exec(smoke.VERIFY_SUPPORT_INSTRUCTIONS, {})
        assert set(json.loads(report.read_bytes())) == {"skills/alpha/SKILL.md"}
    else:
        with pytest.raises(AssertionError):
            exec(smoke.VERIFY_SUPPORT_INSTRUCTIONS, {})
        assert not report.exists()
