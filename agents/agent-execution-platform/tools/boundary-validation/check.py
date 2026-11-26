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
                    {"test": report.nodeid, "phase": report.when, "outcome": report.outcome}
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
                "problems": observer.problems,
            }
        )
    )
    return 0 if valid else 1


def command(root, stage, argv, *, json_output=False):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["UV_PROJECT_ENVIRONMENT"] = str(root / ".venv")
    process = subprocess.run(argv, cwd=root, env=env, capture_output=True)
    record = {"stage": stage, "exit_code": process.returncode}
    if json_output:
        try:
            record["result"] = json.loads(process.stdout)
        except (ValueError, UnicodeDecodeError):
            record["result"] = {"status": "unreadable-report"}
            print(json.dumps(record), flush=True)
            raise SystemExit(1) from None
    print(json.dumps(record), flush=True)
    if process.returncode:
        raise SystemExit(1)


def validate(root):
    uv = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
    command(
        root,
        "frozen-python-environment",
        ["uv", "sync", "--frozen", "--python", "3.12", "--group", "dev"],
    )
    command(
        root,
        "boundary-independent-oracle",
        [*uv, "python", "-B", str(root / "tools/boundary-validation/check.py"), "_pytest"],
        json_output=True,
    )
    checked = [*TEST_FILES, "tools/boundary-validation/check.py", "src/ai_support/boundaries"]
    if (root / "tests/unit/boundaries").is_dir():
        checked.append("tests/unit/boundaries")
    command(root, "boundary-ruff", [*uv, "ruff", "check", "--no-cache", *checked])
    command(root, "boundary-format", [*uv, "ruff", "format", "--check", "--no-cache", *checked])


def snapshot():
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
        print(
            json.dumps(
                {
                    "stage": "boundary-candidate-frozen",
                    "files": len(manifest),
                    "source_manifest_sha256": hashlib.sha256(
                        json.dumps(manifest, sort_keys=True).encode()
                    ).hexdigest(),
                    "lock_sha256": hashlib.sha256((target / "uv.lock").read_bytes()).hexdigest(),
                    "qualification": "Synthetic local W-01-C8 tooling only; no runtime, compiler, publication or deployment qualification.",
                }
            ),
            flush=True,
        )
        validate(target)
    finally:
        temporary.cleanup()
        if target.exists():
            raise RuntimeError("Owned boundary snapshot cleanup incomplete")
        print(json.dumps({"stage": "boundary-snapshot-cleanup", "status": "passed"}), flush=True)


def main():
    if len(sys.argv) == 2 and sys.argv[1] == "_pytest":
        return pytest_report()
    if len(sys.argv) != 2 or sys.argv[1] != "all":
        print("usage: check.py all", file=sys.stderr)
        return 2
    try:
        snapshot()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(
            json.dumps(
                {
                    "stage": "boundary-driver",
                    "status": "failed",
                    "error_class": type(error).__name__,
                }
            )
        )
        return 1
    print(json.dumps({"stage": "boundary-conformance", "status": "passed"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
