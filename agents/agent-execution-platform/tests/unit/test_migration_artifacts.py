"""Adversarial archive/sidecar checks; these wheels are explicitly synthetic."""

import hashlib
import io
import stat
import zipfile

import pytest
from tests.fixtures.migration_wheel import DIST, package_files, wheel

from ai_support.contracts import canonical_json, strict_json
from ai_support.migration_artifacts import (
    inspect_migration_wheel,
    produce_migration_artifact,
    validate_migration_artifact,
)


@pytest.mark.parametrize(
    "relative", ["skills/support-example/SKILL.md", "skills/support-example/references/readme.md"]
)
def test_packaged_support_markdown_is_retained_in_exact_sidecar(relative):
    contents = package_files()
    path = "ai_support/data/support-agent-skills/" + relative
    contents[path] = b"# Public support instruction\n"
    raw = wheel(contents)
    manifest = produce_migration_artifact(raw, "wheel:aep-python")
    captured = validate_migration_artifact(manifest, raw, "wheel:aep-python")
    assert dict(captured.files) == contents
    assert manifest == produce_migration_artifact(raw, "wheel:aep-python")
    assert {
        "path": path,
        "bytes": len(contents[path]),
        "sha256": hashlib.sha256(contents[path]).hexdigest(),
    } in strict_json(manifest)["files"]


@pytest.mark.parametrize(
    "relative",
    [
        "README.md",
        "data/README.md",
        "data/support-agent-skills-other/skills/x/SKILL.md",
        "data/support-agent-skills/skills/SKILL.md",
        "data/support-agent-skills/skills/.hidden/SKILL.md",
        "data/support-agent-skills/skills/trailing./SKILL.md",
        "data/support-agent-skills/skills/x/trailing./note.md",
        "data/support-agent-skills/skills/x/SKILL.MD",
    ],
)
def test_markdown_outside_exact_instruction_path_grammar_is_rejected(relative):
    contents = package_files()
    contents["ai_support/" + relative] = b"# Unqualified\n"
    with pytest.raises(ValueError):
        inspect_migration_wheel(wheel(contents))


@pytest.mark.parametrize("fault", ["empty", "file", "count", "total", "executable", "untyped"])
def test_instruction_members_preserve_resource_bounds_and_nonexecution(fault):
    contents = package_files()
    path = "ai_support/data/support-agent-skills/skills/example/SKILL.md"
    if fault in {"executable", "untyped"}:
        info = zipfile.ZipInfo(path)
        info.external_attr = ((stat.S_IFREG | 0o755) if fault == "executable" else 0o644) << 16
        raw = wheel(contents, extra=[(info, b"instruction")])
    else:
        count = 65 if fault == "count" else 9 if fault == "total" else 1
        content = (
            b""
            if fault == "empty"
            else b"x" * (1024**2 + 1)
            if fault == "file"
            else b"x" * 1024**2
            if fault == "total"
            else b"x"
        )
        contents.update({path.replace("SKILL", f"file-{i}"): content for i in range(count)})
        raw = wheel(contents)
    with pytest.raises(ValueError, match="^migration_wheel_instruction_member$"):
        inspect_migration_wheel(raw)


def test_instruction_byte_tampering_still_requires_complete_record_hashes():
    path = "ai_support/data/support-agent-skills/skills/example/SKILL.md"
    contents = package_files() | {path: b"original"}
    target = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(wheel(contents))) as source,
        zipfile.ZipFile(target, "w") as changed,
    ):
        for entry in source.infolist():
            changed.writestr(entry, b"tampered" if entry.filename == path else source.read(entry))
    with pytest.raises(ValueError, match="^migration_wheel_record$"):
        inspect_migration_wheel(target.getvalue())


def test_exact_complete_package_join_and_deterministic_sidecar():
    raw = wheel()
    first = produce_migration_artifact(raw, "wheel:aep-python")
    assert first == produce_migration_artifact(raw, "wheel:aep-python")
    manifest = strict_json(first)
    assert manifest["wheel"] == {
        "artifact_id": "wheel:aep-python",
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    assert [row["path"] for row in manifest["files"]] == sorted(package_files())
    assert len(manifest["units"]) == 62
    assert manifest["postconditions_version"] == 12
    assert (
        dict(validate_migration_artifact(first, raw, "wheel:aep-python").files) == package_files()
    )


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "selector",
        "wheel",
        "lock",
        "member",
        "missing",
        "unit",
        "checksum",
        "encoding",
        "old_postconditions",
    ],
)
def test_sidecar_tamper_is_rejected(fault):
    raw = wheel()
    value = strict_json(produce_migration_artifact(raw, "wheel:aep-python"))
    if fault == "extra":
        value["command"] = "arbitrary"
    elif fault == "selector":
        value["wheel"]["artifact_id"] = "wheel:another"
    elif fault == "wheel":
        value["wheel"]["sha256"] = "0" * 64
    elif fault == "lock":
        value["runtime_lock_sha256"] = "0" * 64
    elif fault == "member":
        value["files"][0]["bytes"] += 1
    elif fault == "missing":
        value["files"].pop()
    elif fault == "unit":
        value["units"][0]["entrypoint"] = "os:system"
    elif fault == "checksum":
        value["units"][0]["checksum"] = "0" * 64
    elif fault == "old_postconditions":
        value["postconditions_version"] = 2
    encoded = canonical_json(value) + (b"\n" if fault == "encoding" else b"")
    with pytest.raises(ValueError, match="migration_manifest_join"):
        validate_migration_artifact(encoded, raw, "wheel:aep-python")


@pytest.mark.parametrize(
    "path",
    [
        "../outside.py",
        "/absolute.py",
        "ai_support/../escape.py",
        "ai_support/./alias.py",
        "ai_support//empty.py",
        "ai_support/back\\slash.py",
        "ai_support/native.so",
        "ai_support/bytecode.pyc",
        "ai_support/load.pth",
        "other/code.py",
        "agent_execution_platform-0.0.1.data/purelib/ai_support/x.py",
        "ai_support/naïve.py",
    ],
)
def test_unsafe_paths_and_installation_layouts(path):
    contents = package_files()
    contents[path] = b"unsafe"
    with pytest.raises(ValueError):
        inspect_migration_wheel(wheel(contents))


@pytest.mark.parametrize("fault", ["duplicate", "case", "symlink", "fifo", "directory", "prefix"])
def test_ambiguous_or_nonregular_members(fault):
    path = (
        "ai_support/__init__.py"
        if fault == "duplicate"
        else "ai_support/__INIT__.py"
        if fault == "case"
        else "ai_support/extra.py"
    )
    info = zipfile.ZipInfo(path)
    info.external_attr = (
        (stat.S_IFLNK if fault == "symlink" else stat.S_IFIFO if fault == "fifo" else stat.S_IFREG)
        | 0o644
    ) << 16
    contents = package_files()
    if fault == "directory":
        info.filename += "/"
    if fault == "prefix":
        contents["ai_support/db"] = b"file shadows directory"
    with (
        pytest.warns(UserWarning)
        if fault == "duplicate"
        else __import__("contextlib").nullcontext()
    ):
        raw = wheel(contents, extra=[(info, b"unsafe")])
    with pytest.raises(ValueError):
        inspect_migration_wheel(raw)


@pytest.mark.parametrize(
    "fault", ["lock", "inventory", "source", "init", "purelib", "native_tag", "record"]
)
def test_missing_closure_and_unsupported_metadata(fault):
    contents = package_files()
    if fault in {"lock", "inventory", "source", "init"}:
        target = {
            "lock": "ai_support/data/agent-runtime.uv.lock",
            "inventory": "ai_support/data/application-migrations.json",
            "source": "ai_support/db/foundation_migration.py",
            "init": "ai_support/__init__.py",
        }[fault]
        contents.pop(target)
    raw = wheel(
        contents,
        purelib="false" if fault == "purelib" else "true",
        tag="cp313-cp313-macosx_11_0_arm64" if fault == "native_tag" else "py3-none-any",
    )
    if fault == "record":
        info = zipfile.ZipInfo(DIST + "/unrecorded")
        raw = wheel(contents, extra=[(info, b"unrecorded")])
    with pytest.raises(ValueError):
        produce_migration_artifact(raw, "wheel:aep-python")


def test_human_m62_checksum_binds_exact_single_source_without_rewriting_predecessors():
    contents = package_files()
    first = strict_json(produce_migration_artifact(wheel(contents), "wheel:aep-python"))
    path = "ai_support/db/human_leases_migration.py"
    assert first["target_version"] == 62 and first["postconditions_version"] == 12
    assert first["units"][-1]["source_paths"] == [path]
    changed = {**contents, path: contents[path] + b"\n# changed source witness\n"}
    second = strict_json(produce_migration_artifact(wheel(changed), "wheel:aep-python"))
    assert first["units"][:-1] == second["units"][:-1]
    assert first["units"][-1]["checksum"] != second["units"][-1]["checksum"]
    del contents[path]
    with pytest.raises(ValueError, match="^migration_wheel_closure$"):
        produce_migration_artifact(wheel(contents), "wheel:aep-python")
