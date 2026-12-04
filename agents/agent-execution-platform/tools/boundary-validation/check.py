#!/usr/bin/env python3
"""Frozen W-01-C8 oracle over an exact private copy; no live publication claim."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
REQUIRED = frozenset(
    [
        "tests/integration/test_boundary_cli.py::test_boundary_cli_definite_value_denial_and_redaction",
        "tests/integration/test_boundary_cli.py::test_boundary_cli_help_and_public_scan",
        "tests/integration/test_boundary_cli.py::test_boundary_cli_invalid_missing_oversize_and_unsafe_requests",
        "tests/integration/test_boundary_cli.py::test_boundary_cli_mirror_exact_payload_and_mismatch",
        "tests/integration/test_boundary_cli.py::test_boundary_cli_special_input_and_symlink_ancestor_deny_promptly",
        "tests/integration/test_boundary_cli.py::test_boundary_cli_unknown_environment_never_falls_back",
        "tests/unit/test_information_boundary.py::test_boundary_archive_traversal_links_and_special_members",
        "tests/unit/test_information_boundary.py::test_boundary_clean_public_and_customer_shaped_text",
        "tests/unit/test_information_boundary.py::test_boundary_environment_exact_binding_and_unknown_prod",
        "tests/unit/test_information_boundary.py::test_boundary_git_commit_metadata_and_clean_history",
        "tests/unit/test_information_boundary.py::test_boundary_git_deleted_and_merged_side_history",
        "tests/unit/test_information_boundary.py::test_boundary_inventory_classes_components_custody_and_gates",
        "tests/unit/test_information_boundary.py::test_boundary_literal_secret_and_private_identifier_redacted",
        "tests/unit/test_information_boundary.py::test_boundary_mirror_exact_hash_and_complete_inventory",
        "tests/unit/test_information_boundary.py::test_boundary_nested_archive_expansion_limits_and_corruption",
        "tests/unit/test_information_boundary.py::test_boundary_private_application_allowlist_and_executables",
        "tests/unit/test_information_boundary.py::test_boundary_private_key_and_protected_state_rejected",
        "tests/unit/test_information_boundary.py::test_boundary_private_settings_do_not_change_public_bytes",
        "tests/unit/test_information_boundary.py::test_boundary_private_verification_mirror_exception_is_exact",
        "tests/unit/test_information_boundary.py::test_boundary_public_import_requires_explicit_review_when_declared",
        "tests/unit/test_information_boundary.py::test_boundary_regular_file_and_private_git_custody",
        "tests/unit/test_information_boundary.py::test_boundary_symlink_and_hardlink_rejected_without_target_read",
        "tests/unit/test_information_boundary.py::test_boundary_unknown_binary_and_missing_input_fail_closed",
        "tests/unit/test_information_boundary.py::test_boundary_unsafe_request_and_budgets",
        "tests/unit/test_information_boundary.py::test_boundary_zip_tar_content_and_no_extraction",
    ]
)
TEST_FILES = ["tests/unit/test_information_boundary.py", "tests/integration/test_boundary_cli.py"]
MAX_PROBLEMS = 100
ERROR_CATEGORIES = (
    "AssertionError",
    "ModuleNotFoundError",
    "ImportError",
    "SyntaxError",
    "ValueError",
    "TypeError",
    "OSError",
    "PermissionError",
    "TimeoutExpired",
    "RuntimeError",
    "KeyError",
    "FileNotFoundError",
)


def safe_problem(row):
    """Project fixed values only; test parameters and exception text stay private."""
    result = {}
    test = row.get("test")
    if isinstance(test, str):
        if test in REQUIRED:
            result["test"] = test
        else:
            result["test_sha256"] = hashlib.sha256(test.encode()).hexdigest()
    else:
        digest = row.get("test_sha256")
        if (
            isinstance(digest, str)
            and len(digest) == 64
            and all(value in "0123456789abcdef" for value in digest)
        ):
            result["test_sha256"] = digest
    for key, allowed in (
        ("phase", {"setup", "call", "teardown", "collection"}),
        ("outcome", {"passed", "failed", "skipped"}),
    ):
        if isinstance(row.get(key), str) and row[key] in allowed:
            result[key] = row[key]
    categories = row.get("categories", [])
    if isinstance(categories, list):
        result["categories"] = [value for value in ERROR_CATEGORIES if value in categories]
    if type(row.get("missing_boundary_module")) is bool:
        result["missing_boundary_module"] = row["missing_boundary_module"]
    return result


def safe_result(value):
    """Bound the retained summary independently of subprocess-controlled fields."""
    if not isinstance(value, dict):
        return {"status": "unstructured-report"}
    result = {}
    if value.get("status") in ("passed", "failed"):
        result["status"] = value["status"]
    for key in ("mandatory", "passed", "problem_count"):
        count = value.get(key)
        if type(count) is int and 0 <= count <= 1_000_000_000:
            result[key] = count
    missing = value.get("missing", [])
    if isinstance(missing, list):
        result["missing"] = sorted(test for test in REQUIRED if test in missing)
    problems = value.get("problems", [])
    if isinstance(problems, list):
        result["problems"] = [
            safe_problem(row) for row in problems[:MAX_PROBLEMS] if isinstance(row, dict)
        ]
        result["problems_omitted"] = max(len(problems), result.get("problem_count", 0)) - len(
            result["problems"]
        )
    return result


class Diagnostics:
    """Retain only protected bounded reports, separately from disposable snapshots."""

    def __init__(self):
        self.directory = Path(tempfile.mkdtemp(prefix="aep-boundary-diagnostics-"))
        self.directory.chmod(0o700)
        self.identity = None
        self.ordinal = 0

    def record(self, stage, exit_code, *, stdout=b"", stderr=b"", result=None, category=None):
        self.ordinal += 1
        record = {
            "schema": "aep/boundary-validation-stage-v1",
            "snapshot": self.identity,
            "ordinal": self.ordinal,
            "stage": stage,
            "exit_code": exit_code,
            "stdout_bytes": len(stdout),
            "stdout_sha256": hashlib.sha256(stdout).hexdigest(),
            "stderr_bytes": len(stderr),
            "stderr_sha256": hashlib.sha256(stderr).hexdigest(),
        }
        if result is not None:
            record["result"] = safe_result(result)
        if category is not None:
            record["category"] = category
        path = self.directory / f"stage-{self.ordinal:02d}.json"
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as report:
            json.dump(record, report, sort_keys=True)
            report.write("\n")
            report.flush()
            os.fsync(report.fileno())
        print(json.dumps({"stage": stage, "report": str(path)}), flush=True)


def foundation():
    path = PROJECT / "tools/foundation-validation/check.py"
    spec = importlib.util.spec_from_file_location("boundary_foundation_reader", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pytest_report():
    import pytest

    class Report:
        def __init__(self):
            self.items = []
            self.problems = []

        def pytest_runtest_logreport(self, report):
            if report.when == "call":
                self.items.append({"test": report.nodeid, "outcome": report.outcome})
            if report.outcome != "passed":
                self.problems.append(
                    {
                        "test": report.nodeid,
                        "phase": report.when,
                        "outcome": report.outcome,
                        "categories": [
                            value for value in ERROR_CATEGORIES if value in str(report.longrepr)
                        ],
                    }
                )

        def pytest_collectreport(self, report):
            if report.outcome != "passed":
                self.problems.append(
                    {
                        "test": report.nodeid,
                        "phase": "collection",
                        "outcome": report.outcome,
                        "missing_boundary_module": "No module named 'ai_support.boundaries'"
                        in str(report.longrepr),
                        "categories": [
                            value for value in ERROR_CATEGORIES if value in str(report.longrepr)
                        ],
                    }
                )

    observer = Report()
    tests = list(TEST_FILES)
    if (PROJECT / "tests/unit/boundaries").is_dir():
        tests.append("tests/unit/boundaries")
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        status = pytest.main(["-p", "no:cacheprovider", *tests], plugins=[observer])
    passed = {row["test"] for row in observer.items if row["outcome"] == "passed"}
    missing = sorted(REQUIRED - passed)
    valid = status == 0 and not missing and not observer.problems
    print(
        json.dumps(
            {
                "status": "passed" if valid else "failed",
                "mandatory": len(REQUIRED),
                "passed": len(passed),
                "missing": missing,
                "problem_count": len(observer.problems),
                "problems": [safe_problem(row) for row in observer.problems[:MAX_PROBLEMS]],
            }
        )
    )
    return 0 if valid else 1


def command(root, stage, argv, diagnostics, *, json_output=False):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["UV_PROJECT_ENVIRONMENT"] = str(root / ".venv")
    try:
        process = subprocess.run(argv, cwd=root, env=env, capture_output=True)
    except OSError:
        diagnostics.record(stage, None, category="process-launch-failed")
        raise
    result = None
    if json_output:
        try:
            result = json.loads(process.stdout)
        except (ValueError, UnicodeDecodeError):
            diagnostics.record(
                stage,
                process.returncode,
                stdout=process.stdout,
                stderr=process.stderr,
                category="unreadable-report",
            )
            raise SystemExit(1) from None
    diagnostics.record(
        stage,
        process.returncode,
        stdout=process.stdout,
        stderr=process.stderr,
        result=result,
        category="command-failed" if process.returncode else "command-passed",
    )
    if process.returncode:
        raise SystemExit(1)


def validate(root, diagnostics):
    uv = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
    command(
        root,
        "frozen-python-environment",
        ["uv", "sync", "--frozen", "--python", "3.12", "--group", "dev"],
        diagnostics,
    )
    command(
        root,
        "boundary-independent-oracle",
        [*uv, "python", "-B", str(root / "tools/boundary-validation/check.py"), "_pytest"],
        diagnostics,
        json_output=True,
    )
    checked = [*TEST_FILES, "tools/boundary-validation/check.py", "src/ai_support/boundaries"]
    if (root / "tests/unit/boundaries").is_dir():
        checked.append("tests/unit/boundaries")
    command(root, "boundary-ruff", [*uv, "ruff", "check", "--no-cache", *checked], diagnostics)
    command(
        root,
        "boundary-format",
        [*uv, "ruff", "format", "--check", "--no-cache", *checked],
        diagnostics,
    )


def snapshot(diagnostics):
    reader = foundation()
    root = Path(
        subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=PROJECT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    ).resolve()
    scope = PROJECT.relative_to(root)
    listed = reader.candidate_files(root, scope)
    manifest = []
    temporary = tempfile.TemporaryDirectory(prefix="aep-boundary-acceptance-")
    target = Path(temporary.name)
    target.chmod(0o700)
    try:
        for relative in listed:
            content, mode = reader.candidate_file(root, relative)
            destination = target / relative.relative_to(scope)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
            destination.chmod(mode)
            manifest.append(
                {
                    "path": relative.as_posix(),
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "mode": mode,
                }
            )
        if reader.candidate_files(root, scope) != listed:
            raise ValueError("Candidate inventory changed")
        for item, relative in zip(manifest, listed, strict=True):
            content, mode = reader.candidate_file(root, relative)
            if hashlib.sha256(content).hexdigest() != item["sha256"] or mode != item["mode"]:
                raise ValueError("Candidate content changed")
        diagnostics.identity = {
            "files": len(manifest),
            "source_manifest_sha256": hashlib.sha256(
                json.dumps(manifest, sort_keys=True).encode()
            ).hexdigest(),
            "lock_sha256": hashlib.sha256((target / "uv.lock").read_bytes()).hexdigest(),
            "instance_sha256": hashlib.sha256(os.fsencode(target)).hexdigest(),
        }
        diagnostics.record("boundary-candidate-frozen", 0, category="snapshot-frozen")
        validate(target, diagnostics)
    finally:
        try:
            temporary.cleanup()
            if target.exists():
                raise RuntimeError("Owned boundary snapshot cleanup incomplete")
        except (OSError, RuntimeError):
            diagnostics.record("boundary-snapshot-cleanup", 1, category="cleanup-failed")
            raise
        diagnostics.record("boundary-snapshot-cleanup", 0, category="cleanup-passed")


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "_pytest":
        return pytest_report()
    if len(sys.argv) != 2 or sys.argv[1] != "all":
        print("usage: check.py all", file=sys.stderr)
        return 2
    diagnostics = Diagnostics()
    try:
        snapshot(diagnostics)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        diagnostics.record("boundary-driver", 1, category="driver-failed")
        return 1
    diagnostics.record("boundary-conformance", 0, category="conformance-passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
