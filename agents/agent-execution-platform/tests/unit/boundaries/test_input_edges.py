"""Additional synthetic boundary cases, exercised by the frozen acceptance driver."""

from __future__ import annotations

import hashlib
import io
import json
import lzma
import os
import struct
import subprocess
import tarfile
import zipfile

import pytest

from ai_support.boundaries import check


def request(operation, **values):
    return {"schema": "aep/boundary-request-v1", "operation": operation, **values}


def scan(path, **values):
    return request("scan", root=str(path), mode="public", **values)


def denied(value, code, *private_values):
    report = check(value)
    assert report["ok"] is False
    assert report["findings"][0]["code"] == code
    assert all(value not in json.dumps(report) for value in private_values)


@pytest.mark.parametrize("value", [None, [], float("nan"), {"schema": "unknown"}])
def test_invalid_request_is_redacted(value):
    denied(value, "BOUNDARY_REQUEST")


def test_cycles_and_excessive_nesting_are_bounded():
    cycle = []
    cycle.append(cycle)
    denied(cycle, "BOUNDARY_REQUEST")
    nested = []
    for _ in range(40):
        nested = [nested]
    denied(nested, "BOUNDARY_REQUEST")


def test_allowlist_requires_all_selected_files(tmp_path):
    (tmp_path / "present.json").write_text("{}")
    denied(
        request(
            "scan",
            root=str(tmp_path),
            mode="private-application",
            application_allowlist=["present.json", "missing.json"],
        ),
        "BOUNDARY_PRIVATE_PAYLOAD",
    )


def test_expected_mirror_cannot_be_missing(tmp_path):
    denied(
        request(
            "scan",
            root=str(tmp_path),
            mode="private-git",
            mirror_files={".ci/check.py": hashlib.sha256(b"synthetic").hexdigest()},
        ),
        "BOUNDARY_MIRROR",
    )


@pytest.mark.parametrize("where", ["archive", "member"])
def test_zip_metadata_is_inspected_without_extraction(tmp_path, where):
    path = tmp_path / "input.zip"
    marker = "synthetic-private-metadata"
    with zipfile.ZipFile(path, "w") as archive:
        entry = zipfile.ZipInfo("safe.txt")
        if where == "archive":
            archive.comment = marker.encode()
        else:
            entry.comment = marker.encode()
        archive.writestr(entry, "safe")
    before = path.read_bytes()
    denied(scan(path, private_identifiers=[marker]), "BOUNDARY_PRIVATE_IDENTIFIER", marker)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_zip_duplicate_paths_are_denied(tmp_path):
    path = tmp_path / "input.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("safe.txt", "first")
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("safe.txt", "second")
    denied(scan(path), "BOUNDARY_UNSAFE_PATH")


def test_zip_unsupported_compression_and_symlink_are_denied(tmp_path):
    path = tmp_path / "input.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_LZMA) as archive:
        archive.writestr("safe.txt", "safe")
    denied(scan(path), "BOUNDARY_UNINSPECTABLE")
    with zipfile.ZipFile(path, "w") as archive:
        entry = zipfile.ZipInfo("unsafe")
        entry.create_system = 3
        entry.external_attr = 0o120777 << 16
        archive.writestr(entry, "../outside")
    denied(scan(path), "BOUNDARY_UNSAFE_PATH")


@pytest.mark.parametrize(
    "mode,suffix", [("w:gz", "tar.gz"), ("w:bz2", "tar.bz2"), ("w:xz", "tar.xz")]
)
def test_compressed_tar_is_read_only_and_bounded(tmp_path, mode, suffix):
    path = tmp_path / ("input." + suffix)
    with tarfile.open(path, mode) as archive:
        entry = tarfile.TarInfo("safe.txt")
        content = b"synthetic archive contents"
        entry.size = len(content)
        archive.addfile(entry, io.BytesIO(content))
    before = path.read_bytes()
    assert check(scan(path))["ok"]
    denied(
        scan(path, limits={"max_bytes": 1024, "max_members": 10, "max_depth": 4}),
        "BOUNDARY_LIMIT",
    )
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


def test_corrupt_xz_and_extra_stream_are_denied(tmp_path):
    path = tmp_path / "input.tar.xz"
    path.write_bytes(b"\xfd7zXZ\x00broken")
    denied(scan(path), "BOUNDARY_UNINSPECTABLE")
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w"):
        pass
    path.write_bytes(lzma.compress(buffer.getvalue()) + lzma.compress(b"uninspected"))
    denied(scan(path), "BOUNDARY_UNINSPECTABLE")


def test_forged_zip_member_count_is_denied_before_allocation(tmp_path):
    path = tmp_path / "input.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("safe.txt", "synthetic")
    payload = bytearray(path.read_bytes())
    end = payload.rfind(b"PK\x05\x06")
    struct.pack_into("<HH", payload, end + 8, 5000, 5000)
    path.write_bytes(payload)
    denied(scan(path), "BOUNDARY_LIMIT")


def test_mirror_rejects_symlink_and_undeclared_directory(tmp_path):
    root = tmp_path / "mirror"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.write_text("synthetic")
    (root / "check.py").symlink_to(outside)
    value = request(
        "mirror", root=str(root), files={"check.py": hashlib.sha256(b"synthetic").hexdigest()}
    )
    denied(value, "BOUNDARY_UNSAFE_PATH")
    (root / "check.py").unlink()
    (root / "empty").mkdir()
    denied(request("mirror", root=str(root), files={}), "BOUNDARY_MIRROR")


def test_git_external_metadata_is_rejected_without_reading_target(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
    metadata = root / ".git"
    external = tmp_path / "outside"
    external.write_text("synthetic")
    (metadata / "untrusted").symlink_to(external)
    denied(request("git", root=str(root), refs=["HEAD"]), "BOUNDARY_UNSAFE_PATH")
    assert external.read_text() == "synthetic"
    (metadata / "untrusted").unlink()
    (metadata / "shallow").write_text("0" * 40 + "\n")
    denied(request("git", root=str(root), refs=["HEAD"]), "BOUNDARY_UNINSPECTABLE")


def test_parent_link_is_rejected_for_mirror_root(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    (actual / "selected").mkdir()
    os.symlink(actual, tmp_path / "alias", target_is_directory=True)
    denied(
        request("mirror", root=str(tmp_path / "alias" / "selected"), files={}),
        "BOUNDARY_UNSAFE_PATH",
    )
