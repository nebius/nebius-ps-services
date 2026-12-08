"""Adversarial archive/sidecar checks; these wheels are explicitly synthetic."""

import hashlib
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
    assert len(manifest["units"]) == 54
    assert manifest["postconditions_version"] == 4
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
