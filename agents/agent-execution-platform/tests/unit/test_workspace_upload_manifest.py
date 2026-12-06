"""Manifest/source equality, canonical path rejection and snapshot pagination."""

import copy
import hashlib
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from ai_support.cloud_workspaces.upload_manifest import FilePage, checked_manifest, logical_path
from ai_support.contracts import canonical_json, strict_json


def sample():
    entry = {
        "logical_path": "notes/readme.md",
        "file_id": "file",
        "artifact_id": "artifact",
        "sha256": "a" * 64,
        "bytes": 12,
        "classification": "evidence",
        "lineage_id": "lineage",
    }
    return {
        "schema_version": 1,
        "entries": [entry],
        "total_bytes": 12,
        "path_policy": "nfc-posix-relative-no-links-v1",
    }, {"file": copy.deepcopy(entry)}


def test_manifest_exact_bytes_and_detached_inputs():
    manifest, trusted = sample()
    before = copy.deepcopy((manifest, trusted))
    content, sha = checked_manifest(manifest, trusted)
    assert content == canonical_json(manifest)
    assert sha == hashlib.sha256(content).hexdigest()
    assert (manifest, trusted) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("artifact_id", "other"),
        ("sha256", "b" * 64),
        ("bytes", True),
        ("bytes", 12.0),
        ("bytes", 13),
        ("classification", "public"),
        ("lineage_id", "other"),
    ],
)
def test_manifest_cannot_substitute_source_evidence(field, value):
    manifest, trusted = sample()
    manifest["entries"][0][field] = value
    with pytest.raises(HTTPException) as error:
        checked_manifest(manifest, trusted)
    assert error.value.status_code == 422


@pytest.mark.parametrize(
    "path",
    [
        "/root",
        "../x",
        "a/../b",
        "a//b",
        "a\\b",
        "C:/a",
        "CON",
        "aux.txt",
        "a/COM1.log",
        "a.",
        "a ",
        "x\x00y",
        "x\x7fy",
        "e\u0301.txt",
        "a/",
        "./x",
    ],
)
def test_unsafe_or_noncanonical_path_is_rejected(path):
    with pytest.raises(HTTPException):
        logical_path(path)


@pytest.mark.parametrize(
    "path", ["notes/readme.md", "évidence.txt", ".config/readme", "console.txt"]
)
def test_safe_paths_are_preserved(path):
    assert logical_path(path) == path


@pytest.mark.parametrize("path", ["notes/README.md", "notes"])
def test_casefold_collisions_and_regular_file_parent_are_rejected(path):
    manifest, trusted = sample()
    manifest["entries"].append({**manifest["entries"][0], "logical_path": path})
    manifest["total_bytes"] *= 2
    with pytest.raises(HTTPException):
        checked_manifest(manifest, trusted)


def test_total_and_exact_version_integer_are_checked():
    for change in ({"total_bytes": 13}, {"total_bytes": 12.0}, {"schema_version": True}):
        manifest, trusted = sample()
        manifest.update(change)
        with pytest.raises(HTTPException):
            checked_manifest(manifest, trusted)


def request(**query):
    return Request({"type": "http", "query_string": urlencode(query).encode()})


def session():
    return {
        "tenant_id": "tenant",
        "principal_id": "person",
        "authorization_revision": 1,
        "governance_permissions": [],
        "project_permissions": {
            "application_project_id": "project",
            "authorization_revision": 2,
            "permissions": ["project.workspaces.read"],
        },
    }


def test_cursor_carries_original_revision_when_current_head_changes():
    secret = b"x" * 32
    first = FilePage(request(limit=1), secret, session(), ["project"], "workspace", "a" * 32)
    response = first.response([{"file_id": "a"}, {"file_id": "b"}])
    second = FilePage(
        request(cursor=response["next_cursor"]),
        secret,
        session(),
        ["project"],
        "workspace",
        "b" * 32,
    )
    assert second.revision == "a" * 32 and second.after == 1
    assert second.response([{"file_id": "a"}, {"file_id": "b"}]) == {
        "items": [{"file_id": "b"}],
        "next_cursor": None,
    }


@pytest.mark.parametrize("changed", ["workspace", "principal", "authorization", "tamper"])
def test_cursor_cannot_cross_scope_or_authority(changed):
    secret = b"x" * 32
    current = session()
    cursor = FilePage(
        request(limit=1), secret, current, ["project"], "workspace", "a" * 32
    ).response([{}, {}])["next_cursor"]
    workspace = "other" if changed == "workspace" else "workspace"
    if changed == "principal":
        current["principal_id"] = "other"
    if changed == "authorization":
        current["authorization_revision"] += 1
    if changed == "tamper":
        cursor = "!" + cursor[1:]
    with pytest.raises(HTTPException):
        FilePage(request(cursor=cursor), secret, current, ["project"], workspace, "a" * 32)


def test_json_size_override_does_not_widen_default_or_structure_limits():
    content = canonical_json({"text": "x" * (1024 * 1024)})
    with pytest.raises(ValueError):
        strict_json(content)
    assert strict_json(content, max_bytes=4 * 1024 * 1024)["text"].startswith("x")
    with pytest.raises(ValueError):
        strict_json(b"[" * 34 + b"0" + b"]" * 34, max_bytes=4 * 1024 * 1024)
    with pytest.raises(ValueError):
        strict_json(b"{}", max_bytes=True)
