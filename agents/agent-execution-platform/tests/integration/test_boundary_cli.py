"""W-01-C8 CLI oracle: actual subprocess, synthetic local inputs, no publication."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
SCHEMA = "aep/boundary-request-v1"


def invoke(*args, blocked_read_deadline=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT / "src")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-B", "-m", "ai_support.boundaries", *args],
        cwd=PROJECT,
        env=env,
        capture_output=True,
        text=True,
        timeout=blocked_read_deadline,
    )


def result(process, *, code=None, forbidden=()):
    assert process.returncode == (0 if code is None else 1)
    assert not process.stderr
    value = json.loads(process.stdout)
    assert set(value) == {"schema", "ok", "findings"}
    assert value["schema"] == "aep/boundary-report-v1"
    assert value["ok"] is (code is None)
    assert isinstance(value["findings"], list)
    if code is None:
        assert value["findings"] == []
    else:
        assert any(row["code"] == code for row in value["findings"])
    for row in value["findings"]:
        assert set(row) == {"code", "location"}
        assert isinstance(row["location"], str) and row["location"]
    assert all(marker not in process.stdout + process.stderr for marker in forbidden)
    return value


def save_request(path, **values):
    path.write_text(json.dumps({"schema": SCHEMA, **values}))
    return path


def test_boundary_cli_help_and_public_scan(tmp_path):
    help_result = invoke("--help")
    assert help_result.returncode == 0
    assert "--request" in help_result.stdout
    root = tmp_path / "public"
    root.mkdir()
    payload = root / "source.py"
    payload.write_text("VALUE = 1\n")
    request = save_request(
        tmp_path / "request.json", operation="scan", root=str(root), mode="public"
    )
    original = payload.read_bytes(), payload.stat().st_mode, request.read_bytes()
    result(invoke("--request", str(request)))
    assert original == (payload.read_bytes(), payload.stat().st_mode, request.read_bytes())


def test_boundary_cli_definite_value_denial_and_redaction(tmp_path):
    root = tmp_path / "public"
    root.mkdir()
    marker = uuid.uuid4().hex
    (root / "config.txt").write_text("api_key=" + marker)
    request = save_request(
        tmp_path / "request.json", operation="scan", root=str(root), mode="public"
    )
    result(invoke("--request", str(request)), code="BOUNDARY_SECRET", forbidden=(marker, str(root)))
    private_id = "project-" + uuid.uuid4().hex
    (root / "config.txt").write_text(private_id)
    save_request(
        request, operation="scan", root=str(root), mode="public", private_identifiers=[private_id]
    )
    result(
        invoke("--request", str(request)),
        code="BOUNDARY_PRIVATE_IDENTIFIER",
        forbidden=(private_id, str(root)),
    )


def test_boundary_cli_invalid_missing_oversize_and_unsafe_requests(tmp_path):
    request = tmp_path / "request.json"
    for content in ["{", "[]", '{"schema":"unknown"}', " " * (1024 * 1024 + 1)]:
        request.write_text(content)
        result(invoke("--request", str(request)), code="BOUNDARY_REQUEST")
    request.unlink()
    result(invoke("--request", str(request)), code="BOUNDARY_REQUEST")
    target = tmp_path / "target.json"
    save_request(target, operation="scan", root=str(tmp_path), mode="public")
    request.symlink_to(target)
    result(invoke("--request", str(request)), code="BOUNDARY_UNSAFE_PATH")
    request.unlink()
    os.mkfifo(request)
    # Predeclared negative control: opening this FIFO normally waits for a writer.
    result(invoke("--request", str(request), blocked_read_deadline=15), code="BOUNDARY_UNSAFE_PATH")
    assert request.is_fifo()


def test_boundary_cli_special_input_and_symlink_ancestor_deny_promptly(tmp_path):
    root = tmp_path / "selected"
    root.mkdir()
    os.mkfifo(root / "pipe")
    request = save_request(
        tmp_path / "request.json", operation="scan", root=str(root), mode="public"
    )
    # The scanner must reject special files without entering a blocking read.
    result(invoke("--request", str(request), blocked_read_deadline=15), code="BOUNDARY_UNSAFE_PATH")
    (root / "pipe").unlink()
    (root / "safe.txt").write_text("synthetic")
    link = tmp_path / "alias"
    link.symlink_to(root, target_is_directory=True)
    save_request(request, operation="scan", root=str(link / "safe.txt"), mode="public")
    result(invoke("--request", str(request)), code="BOUNDARY_UNSAFE_PATH")


def test_boundary_cli_mirror_exact_payload_and_mismatch(tmp_path):
    mirror = tmp_path / ".ci"
    mirror.mkdir()
    tool = mirror / "check.py"
    tool.write_text("print('synthetic verifier')\n")
    request = save_request(
        tmp_path / "request.json",
        operation="mirror",
        root=str(mirror),
        files={"check.py": hashlib.sha256(tool.read_bytes()).hexdigest()},
    )
    result(invoke("--request", str(request)))
    tool.write_text("print('changed')\n")
    result(invoke("--request", str(request)), code="BOUNDARY_MIRROR")


def test_boundary_cli_unknown_environment_never_falls_back(tmp_path):
    fields = {
        "environment": "dev",
        "project": "synthetic-dev",
        "cluster": "synthetic-dev",
        "secret_namespace": "synthetic-dev",
        "credential_references": ["secret:placeholder"],
        "state_destination": "synthetic-state",
        "object_destination": "synthetic-objects",
        "backup_destination": "synthetic-backup",
    }
    request = save_request(
        tmp_path / "request.json",
        operation="environment",
        binding={
            "selected": "dev",
            "directory": "clusters/dev",
            "configured": True,
            "desired": fields,
            "observed": fields,
        },
    )
    result(invoke("--request", str(request)))
    data = json.loads(request.read_text())
    data["binding"].update(selected="prod", directory="clusters/prod", configured=False)
    request.write_text(json.dumps(data))
    result(invoke("--request", str(request)), code="BOUNDARY_ENVIRONMENT")
