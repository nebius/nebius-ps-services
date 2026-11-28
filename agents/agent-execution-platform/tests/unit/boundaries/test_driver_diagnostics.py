"""Protected driver evidence retains outcomes without copying matched values."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def driver(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[3] / "tools/boundary-validation/check.py"
    spec = importlib.util.spec_from_file_location("boundary_diagnostic_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.tempfile, "tempdir", str(tmp_path))
    return module


def records(diagnostics):
    return [json.loads(path.read_text()) for path in sorted(diagnostics.directory.iterdir())]


def test_failed_stage_retains_protected_redacted_evidence(driver, monkeypatch, tmp_path, capsys):
    marker = "synthetic-sensitive-parameter"
    node = f"tests/unit/boundaries/test_example.py::test_example[{marker}]"
    payload = {
        "status": "failed",
        "mandatory": len(driver.REQUIRED),
        "passed": 0,
        "missing": [next(iter(driver.REQUIRED)), marker],
        "problems": [
            {
                "test": node,
                "phase": "call",
                "outcome": "failed",
                "categories": ["AssertionError", marker],
                "longrepr": marker,
            }
        ],
        "raw": marker,
    }
    stdout, stderr = json.dumps(payload).encode(), marker.encode()
    monkeypatch.setattr(
        driver.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 1, stdout, stderr),
    )
    diagnostics = driver.Diagnostics()
    diagnostics.identity = {"source_manifest_sha256": "a" * 64}
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    with pytest.raises(SystemExit) as stopped:
        driver.command(
            snapshot, "boundary-independent-oracle", ["unused"], diagnostics, json_output=True
        )
    assert stopped.value.code == 1
    snapshot.rmdir()
    report = records(diagnostics)[0]
    assert report["snapshot"] == diagnostics.identity
    assert report["ordinal"] == 1
    assert report["exit_code"] == 1
    for name, raw in (("stdout", stdout), ("stderr", stderr)):
        assert report[f"{name}_bytes"] == len(raw)
        assert report[f"{name}_sha256"] == hashlib.sha256(raw).hexdigest()
    assert report["result"]["problems"] == [
        {
            "test_sha256": hashlib.sha256(node.encode()).hexdigest(),
            "phase": "call",
            "outcome": "failed",
            "categories": ["AssertionError"],
        }
    ]
    reference = json.loads(capsys.readouterr().out)
    assert set(reference) == {"stage", "report"}
    report_path = Path(reference["report"])
    assert report_path.is_file()
    assert marker not in report_path.read_text()
    assert stat.S_IMODE(report_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(diagnostics.directory.stat().st_mode) == 0o700


def test_unreadable_report_retains_actual_exit_and_hashes(driver, monkeypatch, tmp_path):
    stdout, stderr = b"synthetic-invalid-json", b"synthetic-private-error"
    monkeypatch.setattr(
        driver.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, stdout, stderr),
    )
    diagnostics = driver.Diagnostics()
    with pytest.raises(SystemExit) as stopped:
        driver.command(
            tmp_path, "boundary-independent-oracle", ["unused"], diagnostics, json_output=True
        )
    assert stopped.value.code == 1
    report = records(diagnostics)[0]
    assert report["exit_code"] == 0
    assert report["category"] == "unreadable-report"
    assert report["stdout_sha256"] == hashlib.sha256(stdout).hexdigest()
    assert stdout.decode() not in json.dumps(report)
    assert stderr.decode() not in json.dumps(report)


def test_launch_failure_does_not_copy_exception_text(driver, monkeypatch, tmp_path):
    def unavailable(*args, **kwargs):
        raise OSError("synthetic-private-exception")

    monkeypatch.setattr(driver.subprocess, "run", unavailable)
    diagnostics = driver.Diagnostics()
    with pytest.raises(OSError):
        driver.command(tmp_path, "frozen-python-environment", ["unused"], diagnostics)
    report = records(diagnostics)[0]
    assert report["exit_code"] is None
    assert report["category"] == "process-launch-failed"
    assert "synthetic-private-exception" not in json.dumps(report)


def test_summary_is_bounded_and_projects_only_typed_values(driver):
    marker = "synthetic-private-matched-value"
    value = {
        "status": [marker],
        "mandatory": True,
        "passed": 10**100,
        "missing": [marker],
        "problems": [
            {"test": marker, "phase": [marker], "outcome": {"raw": marker}, "categories": marker}
        ]
        * (driver.MAX_PROBLEMS + 8),
    }
    projected = driver.safe_result(value)
    assert len(projected["problems"]) == driver.MAX_PROBLEMS
    assert projected["problems_omitted"] == 8
    assert projected["missing"] == []
    assert "mandatory" not in projected
    assert "passed" not in projected
    assert marker not in json.dumps(projected)
    assert len(json.dumps(projected)) < 64 * 1024


def test_snapshot_cleanup_preserves_stage_identity_and_reports(driver, monkeypatch, tmp_path):
    project = tmp_path / "source"
    project.mkdir()
    monkeypatch.setattr(driver, "PROJECT", project)
    monkeypatch.setattr(
        driver.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout=str(project)),
    )
    monkeypatch.setattr(
        driver,
        "foundation",
        lambda: SimpleNamespace(
            candidate_files=lambda *args: [Path("uv.lock")],
            candidate_file=lambda *args: (b"synthetic-lock", 0o600),
        ),
    )
    snapshots = []

    def rejected(root, diagnostics):
        snapshots.append(root)
        diagnostics.record("boundary-independent-oracle", 1, category="command-failed")
        raise SystemExit(1)

    monkeypatch.setattr(driver, "validate", rejected)
    diagnostics = driver.Diagnostics()
    with pytest.raises(SystemExit) as stopped:
        driver.snapshot(diagnostics)
    assert stopped.value.code == 1
    assert len(snapshots) == 1 and not snapshots[0].exists()
    reports = records(diagnostics)
    assert [item["ordinal"] for item in reports] == [1, 2, 3]
    assert [item["stage"] for item in reports] == [
        "boundary-candidate-frozen",
        "boundary-independent-oracle",
        "boundary-snapshot-cleanup",
    ]
    assert reports[-1]["category"] == "cleanup-passed"
    assert all(item["snapshot"] == reports[0]["snapshot"] for item in reports)
    manifest = [
        {"path": "uv.lock", "sha256": hashlib.sha256(b"synthetic-lock").hexdigest(), "mode": 0o600}
    ]
    assert (
        reports[0]["snapshot"]["source_manifest_sha256"]
        == hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    )
