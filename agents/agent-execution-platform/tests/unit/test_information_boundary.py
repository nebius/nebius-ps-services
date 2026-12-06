"""W-01-C8 independent oracle: synthetic input inspection, not publication proof.

Frozen API: ai_support.boundaries.check(request) returns exactly schema, ok,
findings. A finding has code and location only; never matched values. Requests
use schema aep/boundary-request-v1 and one operation below. Limits apply across
the complete scan, including expanded archive members and Git history.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import subprocess
import tarfile
import uuid
import zipfile
from pathlib import Path

import pytest

from ai_support.boundaries import check

PROJECT = Path(__file__).resolve().parents[2]
SCHEMA = "aep/boundary-request-v1"
CODES = {
    "BOUNDARY_REQUEST",
    "BOUNDARY_SECRET",
    "BOUNDARY_PRIVATE_IDENTIFIER",
    "BOUNDARY_UNINSPECTABLE",
    "BOUNDARY_UNSAFE_PATH",
    "BOUNDARY_LIMIT",
    "BOUNDARY_PRIVATE_PAYLOAD",
    "BOUNDARY_ENVIRONMENT",
    "BOUNDARY_MIRROR",
    "BOUNDARY_INVENTORY",
    "BOUNDARY_RIGHTS",
}


def request(operation, **values):
    return {"schema": SCHEMA, "operation": operation, **values}


def report(value, *, code=None, forbidden=()):
    result = check(value)
    assert set(result) == {"schema", "ok", "findings"}
    assert result["schema"] == "aep/boundary-report-v1"
    assert type(result["ok"]) is bool
    assert isinstance(result["findings"], list)
    assert result["ok"] == (not result["findings"])
    for finding in result["findings"]:
        assert set(finding) == {"code", "location"}
        assert finding["code"] in CODES
        assert isinstance(finding["location"], str) and finding["location"]
    encoded = json.dumps(result)
    assert all(item not in encoded for item in forbidden)
    if code is None:
        assert result["ok"]
    else:
        assert not result["ok"]
        assert code in {item["code"] for item in result["findings"]}
    return result


def scan(root, **values):
    return request("scan", root=str(root), mode="public", **values)


def tree(root):
    """Independent bytes/modes/link targets; no atime-dependent comparisons."""
    rows = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        info = path.lstat()
        if path.is_symlink():
            rows[relative] = ("link", os.readlink(path))
        elif path.is_file():
            rows[relative] = ("file", info.st_mode, hashlib.sha256(path.read_bytes()).hexdigest())
        else:
            rows[relative] = ("directory", info.st_mode)
    return rows


def git(root, *argv):
    return subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "user.name=Synthetic Fixture",
            "-c",
            "user.email=fixture@example.test",
            *argv,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def commit(root, message):
    git(root, "add", "-A")
    git(root, "commit", "-qm", message)


def environment():
    fields = {
        "environment": "dev",
        "project": "synthetic-project-dev",
        "cluster": "synthetic-cluster-dev",
        "secret_namespace": "synthetic-dev",
        "credential_references": ["secret:placeholder"],
        "state_destination": "synthetic-state-dev",
        "object_destination": "synthetic-objects-dev",
        "backup_destination": "synthetic-backup-dev",
    }
    return {
        "selected": "dev",
        "directory": "clusters/dev",
        "configured": True,
        "desired": copy.deepcopy(fields),
        "observed": copy.deepcopy(fields),
    }


def test_boundary_clean_public_and_customer_shaped_text(tmp_path):
    (tmp_path / "sample.txt").write_text(
        "Sample customer Example Ltd; demo@example.test; https://example.test/demo\n"
        "password = <secret-reference>\n"
    )
    before = tree(tmp_path)
    result = report(scan(tmp_path))
    assert result == check(scan(tmp_path))
    assert tree(tmp_path) == before


def test_boundary_private_settings_do_not_change_public_bytes(tmp_path):
    public, private = tmp_path / "public", tmp_path / "private"
    public.mkdir()
    private.mkdir()
    (public / "app.py").write_text("VALUE = 1\n")
    (private / "settings.json").write_text('{"replicas":1}')
    before = tree(public)
    report(scan(public))
    (private / "settings.json").write_text('{"replicas":2}')
    report(scan(public))
    assert tree(public) == before


def test_boundary_literal_secret_and_private_identifier_redacted(tmp_path):
    secret = uuid.uuid4().hex
    path = tmp_path / "settings.txt"
    path.write_text("api_key=" + secret + "\n")
    report(scan(tmp_path), code="BOUNDARY_SECRET", forbidden=(secret,))
    private_id = "registry-" + uuid.uuid4().hex
    path.write_text("https://example.test/images/" + private_id.removeprefix("registry-"))
    report(
        scan(tmp_path, private_identifiers=[private_id]),
        code="BOUNDARY_PRIVATE_IDENTIFIER",
        forbidden=(private_id, private_id.removeprefix("registry-")),
    )
    path.rename(tmp_path / private_id)
    report(
        scan(tmp_path, private_identifiers=[private_id]),
        code="BOUNDARY_PRIVATE_IDENTIFIER",
        forbidden=(private_id, private_id.removeprefix("registry-")),
    )


@pytest.mark.parametrize(
    "key",
    [
        "API-KEY",
        "access_token",
        "refresh-token",
        "token",
        "password",
        "passwd",
        "client_secret",
        "secret-key",
    ],
)
def test_boundary_shared_assignment_spellings_remain_content_free(tmp_path, key):
    marker = uuid.uuid4().hex
    (tmp_path / "settings.txt").write_text('"' + key + '": "' + marker + '"')
    report(scan(tmp_path), code="BOUNDARY_SECRET", forbidden=(marker,))


@pytest.mark.parametrize(
    "reference",
    [
        "<provided>",
        "${BOUND_VALUE}",
        "secret:bound",
        "secret://bound",
        "null",
        "None",
        "PLACEHOLDER",
    ],
)
def test_boundary_shared_reference_exceptions_preserved(tmp_path, reference):
    (tmp_path / "settings.txt").write_text('password="' + reference + '"')
    report(scan(tmp_path))


def test_boundary_private_key_and_protected_state_rejected(tmp_path):
    key = tmp_path / "material.txt"
    key.write_text("-----BEGIN " + "PRIVATE KEY-----\nsynthetic\n")
    report(scan(tmp_path), code="BOUNDARY_SECRET")
    key.unlink()
    (tmp_path / "terraform.tfstate").write_text('{"version":4,"resources":[]}')
    report(scan(tmp_path), code="BOUNDARY_PRIVATE_PAYLOAD")


def test_boundary_unknown_binary_and_missing_input_fail_closed(tmp_path):
    path = tmp_path / "unknown.bin"
    path.write_bytes(b"\x00\xff\x90\x00")
    report(scan(tmp_path), code="BOUNDARY_UNINSPECTABLE")
    report(scan(tmp_path / "absent"), code="BOUNDARY_UNINSPECTABLE")


def test_boundary_regular_file_and_private_git_custody(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"environment":"dev"}')
    report(scan(path))
    report(request("scan", root=str(tmp_path), mode="private-git"))
    infrastructure = tmp_path / "main.tf"
    infrastructure.write_text('terraform { required_version = ">= 1.0" }\n')
    report(request("scan", root=str(tmp_path), mode="private-git"))
    forbidden = tmp_path / "terraform.tfstate"
    forbidden.write_text('{"version":4}')
    report(request("scan", root=str(tmp_path), mode="private-git"), code="BOUNDARY_PRIVATE_PAYLOAD")
    forbidden.unlink()
    marker = uuid.uuid4().hex
    path.write_text("password=" + marker)
    report(
        request("scan", root=str(tmp_path), mode="private-git"),
        code="BOUNDARY_SECRET",
        forbidden=(marker,),
    )


def test_boundary_private_verification_mirror_exception_is_exact(tmp_path):
    mirror = tmp_path / ".ci"
    mirror.mkdir()
    tool = mirror / "check.py"
    tool.write_text("#!/usr/bin/env python3\nprint('synthetic verifier')\n")
    tool.chmod(0o755)
    value = request(
        "scan",
        root=str(tmp_path),
        mode="private-git",
        mirror_files={".ci/check.py": hashlib.sha256(tool.read_bytes()).hexdigest()},
    )
    report(value)
    report(
        {key: item for key, item in value.items() if key != "mirror_files"},
        code="BOUNDARY_PRIVATE_PAYLOAD",
    )
    tool.write_text("changed")
    report(value, code="BOUNDARY_MIRROR")
    tool.write_text("#!/usr/bin/env python3\nprint('synthetic verifier')\n")
    tool.rename(tmp_path / "private_product.py")
    report(value, code="BOUNDARY_PRIVATE_PAYLOAD")


def test_boundary_symlink_and_hardlink_rejected_without_target_read(tmp_path):
    outside, root = tmp_path / "outside", tmp_path / "selected"
    outside.mkdir()
    root.mkdir()
    target = outside / "payload.txt"
    target.write_text("synthetic")
    link = root / "link"
    link.symlink_to(target)
    report(scan(root), code="BOUNDARY_UNSAFE_PATH")
    link.unlink()
    os.link(target, link)
    report(scan(root), code="BOUNDARY_UNSAFE_PATH")
    assert target.read_text() == "synthetic"


def test_boundary_unsafe_request_and_budgets(tmp_path):
    (tmp_path / "one.txt").write_text("x" * 65)
    limits = {"max_bytes": 64, "max_members": 20, "max_depth": 4}
    report(scan(tmp_path, limits=limits), code="BOUNDARY_LIMIT")
    (tmp_path / "one.txt").write_text("ok")
    (tmp_path / "two.txt").write_text("ok")
    limits.update(max_bytes=1024, max_members=1)
    report(scan(tmp_path, limits=limits), code="BOUNDARY_LIMIT")
    for invalid in [True, 0, -1, "64"]:
        limits.update(max_bytes=invalid)
        report(scan(tmp_path, limits=limits), code="BOUNDARY_REQUEST")
    report({**scan(tmp_path), "unexpected": True}, code="BOUNDARY_REQUEST")
    report(request("unknown"), code="BOUNDARY_REQUEST")


def test_boundary_public_import_requires_explicit_review_when_declared(tmp_path):
    (tmp_path / "imported.py").write_text("VALUE = 1\n")
    report(scan(tmp_path, rights_review="pending"), code="BOUNDARY_RIGHTS")
    report(scan(tmp_path, rights_review="approved"))


def test_boundary_private_application_allowlist_and_executables(tmp_path):
    (tmp_path / "settings.json").write_text('{"environment":"dev"}')
    value = request(
        "scan",
        root=str(tmp_path),
        mode="private-application",
        application_allowlist=["settings.json"],
    )
    report(value)
    for name in ["extra.json", "main.tf", ".git/config", ".ci/check.py"]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
        report(value, code="BOUNDARY_PRIVATE_PAYLOAD")
        path.unlink()
        if path.parent != tmp_path:
            path.parent.rmdir()
    path = tmp_path / "settings.json"
    path.chmod(0o755)
    report(value, code="BOUNDARY_PRIVATE_PAYLOAD")
    path.chmod(0o644)
    path.write_text("#!/bin/sh\necho synthetic\n")
    report(value, code="BOUNDARY_PRIVATE_PAYLOAD")
    for path_value in ["../settings.json", "/settings.json", "sub/../../settings.json"]:
        report({**value, "application_allowlist": [path_value]}, code="BOUNDARY_REQUEST")


def test_boundary_zip_tar_content_and_no_extraction(tmp_path):
    root = tmp_path / "selected"
    root.mkdir()
    archive = root / "input.zip"
    with zipfile.ZipFile(archive, "w") as stream:
        stream.writestr("safe.txt", "synthetic fixture")
    before = tree(root)
    report(scan(root))
    assert tree(root) == before
    marker = uuid.uuid4().hex
    with zipfile.ZipFile(archive, "w") as stream:
        stream.writestr("secret.txt", "token=" + marker)
    report(scan(root), code="BOUNDARY_SECRET", forbidden=(marker,))
    archive.unlink()
    archive = root / "input.tar"
    with tarfile.open(archive, "w") as stream:
        content = ("token=" + marker).encode()
        entry = tarfile.TarInfo("secret.txt")
        entry.size = len(content)
        stream.addfile(entry, io.BytesIO(content))
    before = tree(root)
    report(scan(root), code="BOUNDARY_SECRET", forbidden=(marker,))
    assert tree(root) == before


def test_boundary_archive_traversal_links_and_special_members(tmp_path):
    archive = tmp_path / "input.zip"
    for name in ["../escape.txt", "/absolute.txt", "safe/../../escape.txt", "..\\escape.txt"]:
        with zipfile.ZipFile(archive, "w") as stream:
            stream.writestr(name, "synthetic")
        report(scan(tmp_path), code="BOUNDARY_UNSAFE_PATH")
    archive.unlink()
    archive = tmp_path / "input.tar"
    for kind in [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE]:
        with tarfile.open(archive, "w") as stream:
            entry = tarfile.TarInfo("unsafe")
            entry.type, entry.linkname = kind, "../outside"
            stream.addfile(entry)
        report(scan(tmp_path), code="BOUNDARY_UNSAFE_PATH")
    assert not (tmp_path.parent / "escape.txt").exists()


def test_boundary_nested_archive_expansion_limits_and_corruption(tmp_path):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as stream:
        stream.writestr("large.txt", b"x" * 100_000)
    archive = tmp_path / "input.zip"
    archive.write_bytes(payload.getvalue())
    report(
        scan(tmp_path, limits={"max_bytes": 4096, "max_members": 10, "max_depth": 4}),
        code="BOUNDARY_LIMIT",
    )
    nested = payload.getvalue()
    for _ in range(4):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as stream:
            stream.writestr("nested.zip", nested)
        nested = buffer.getvalue()
    archive.write_bytes(nested)
    report(
        scan(tmp_path, limits={"max_bytes": 1_000_000, "max_members": 40, "max_depth": 2}),
        code="BOUNDARY_LIMIT",
    )
    archive.write_bytes(b"PK\x03\x04truncated")
    report(scan(tmp_path), code="BOUNDARY_UNINSPECTABLE")


def test_boundary_git_deleted_and_merged_side_history(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    path = tmp_path / "file.txt"
    path.write_text("synthetic")
    commit(tmp_path, "initial")
    git(tmp_path, "checkout", "-qb", "side")
    marker = uuid.uuid4().hex
    path.write_text("password=" + marker)
    commit(tmp_path, "side change")
    path.write_text("clean again")
    commit(tmp_path, "remove unsafe content")
    git(tmp_path, "checkout", "-q", "main")
    (tmp_path / "other.txt").write_text("independent")
    commit(tmp_path, "main change")
    git(tmp_path, "merge", "--no-ff", "-qm", "merge side", "side")
    before = git(tmp_path, "rev-parse", "HEAD"), git(tmp_path, "status", "--porcelain")
    report(
        request("git", root=str(tmp_path), refs=["HEAD"]),
        code="BOUNDARY_SECRET",
        forbidden=(marker,),
    )
    assert before == (git(tmp_path, "rev-parse", "HEAD"), git(tmp_path, "status", "--porcelain"))
    report(request("git", root=str(tmp_path), refs=["--all"]), code="BOUNDARY_REQUEST")
    report(request("git", root=str(tmp_path), refs=["missing-ref"]), code="BOUNDARY_UNINSPECTABLE")


def test_boundary_git_commit_metadata_and_clean_history(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "safe.txt").write_text("synthetic")
    commit(tmp_path, "initial")
    report(request("git", root=str(tmp_path), refs=["HEAD"]))
    marker = uuid.uuid4().hex
    (tmp_path / "safe.txt").write_text("next")
    commit(tmp_path, "api_key=" + marker)
    report(
        request("git", root=str(tmp_path), refs=["HEAD"]),
        code="BOUNDARY_SECRET",
        forbidden=(marker,),
    )


def test_boundary_environment_exact_binding_and_unknown_prod(tmp_path):
    binding = environment()
    before = copy.deepcopy(binding)
    report(request("environment", binding=binding))
    assert binding == before
    for field in binding["desired"]:
        changed = copy.deepcopy(binding)
        changed["observed"][field] = (
            ["secret:other"] if field == "credential_references" else "other"
        )
        report(request("environment", binding=changed), code="BOUNDARY_ENVIRONMENT")
    for change in [
        {"selected": "prod", "directory": "clusters/prod", "configured": False},
        {"directory": "clusters/prod"},
        {"selected": "unknown"},
    ]:
        report(request("environment", binding={**binding, **change}), code="BOUNDARY_ENVIRONMENT")
    for field in ["credential_references", "backup_destination"]:
        changed = copy.deepcopy(binding)
        changed["observed"].pop(field)
        report(request("environment", binding=changed), code="BOUNDARY_ENVIRONMENT")
    changed = copy.deepcopy(binding)
    changed["desired"]["unknown_setting"] = True
    report(request("environment", binding=changed), code="BOUNDARY_ENVIRONMENT")


def test_boundary_mirror_exact_hash_and_complete_inventory(tmp_path):
    root = tmp_path / ".ci"
    root.mkdir()
    path = root / "check.py"
    path.write_text("print('synthetic verifier')\n")
    files = {"check.py": hashlib.sha256(path.read_bytes()).hexdigest()}
    report(request("mirror", root=str(root), files=files))
    path.write_text("changed")
    report(request("mirror", root=str(root), files=files), code="BOUNDARY_MIRROR")
    files["check.py"] = hashlib.sha256(path.read_bytes()).hexdigest()
    extra = root / "unlisted.py"
    extra.write_text("unreviewed")
    report(request("mirror", root=str(root), files=files), code="BOUNDARY_MIRROR")
    extra.unlink()
    path.unlink()
    report(request("mirror", root=str(root), files=files), code="BOUNDARY_MIRROR")
    report(
        request("mirror", root=str(root), files={"../escape": "0" * 64}), code="BOUNDARY_REQUEST"
    )


def test_boundary_inventory_classes_components_custody_and_gates():
    catalog = json.loads((PROJECT / "docs/contracts/information-boundaries.json").read_text())
    components = [row["component_id"] for row in catalog["component_coverage"]]
    # Independent gate catalog; deleting an inventory gate cannot redefine this universe.
    acceptance = json.loads((PROJECT / "docs/contracts/acceptance.json").read_text())

    def ids(value):
        if isinstance(value, dict):
            if "id" in value:
                yield value["id"]
            for child in value.values():
                yield from ids(child)
        elif isinstance(value, list):
            for child in value:
                yield from ids(child)

    gate_ids = sorted(set(ids(acceptance)))
    value = request("inventory", catalog=catalog, component_ids=components, acceptance_ids=gate_ids)
    report(value)
    for field in ["information_classes", "component_coverage", "boundaries"]:
        changed = copy.deepcopy(value)
        changed["catalog"][field].pop()
        report(changed, code="BOUNDARY_INVENTORY")
    for mutation in ["custody", "gate", "unknown_component", "duplicate", "unknown_field"]:
        changed = copy.deepcopy(value)
        rows = changed["catalog"]["information_classes"]
        row = next(item for item in rows if item["id"] == "credential_values")
        if mutation == "custody":
            row["allowed_locations"].append("public_git")
        elif mutation == "gate":
            next(item for item in rows if item["id"] == "configuration_drafts")[
                "acceptance_ids"
            ] = ["P-01"]
        elif mutation == "unknown_component":
            changed["catalog"]["component_coverage"][0]["component_id"] = "C-UNKNOWN"
        elif mutation == "duplicate":
            rows.append(copy.deepcopy(rows[0]))
        else:
            changed["catalog"]["unknown"] = True
        report(changed, code="BOUNDARY_INVENTORY")
