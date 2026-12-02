#!/usr/bin/env python3
"""Frozen PW-01 acceptance: isolated pure tests, no provider qualification."""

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
ORACLES = [
    "tests/unit/test_public_web_admission_oracle.py",
    "tests/unit/test_objective_admission_oracle.py",
    "tests/unit/test_model_policy_oracle.py",
    "tests/unit/test_configuration_admission_oracle.py",
    "tests/unit/test_foundation_contract.py",
]
MODULE = "src/ai_support/public_web_admission.py"
SUPPLEMENTAL = "tests/unit/public_web_admission"
DRIVER = "tools/public-web-validation/check.py"
spec = importlib.util.spec_from_file_location(
    "aep_public_web_snapshot", PROJECT / "tools/foundation-validation/check.py"
)
assert spec is not None and spec.loader is not None
foundation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(foundation)


def pytest_report(arguments):
    import pytest

    class Report:
        def __init__(self):
            self.collected = []
            self.passed = set()
            self.problems = []

        def pytest_collection_finish(self, session):
            self.collected = [item.nodeid for item in session.items]

        def pytest_collectreport(self, report):
            if report.outcome != "passed":
                text = str(report.longrepr)
                self.problems.append(
                    {
                        "test": report.nodeid,
                        "phase": "collection",
                        "outcome": report.outcome,
                        "missing_product_module": (
                            "public_web_admission"
                            if "cannot import name 'public_web_admission' from 'ai_support'" in text
                            or "No module named 'ai_support.public_web_admission'" in text
                            else None
                        ),
                    }
                )

        def pytest_deselected(self, items):
            self.problems.extend({"test": item.nodeid, "phase": "deselected"} for item in items)

        def pytest_runtest_logreport(self, report):
            if (
                report.when == "call"
                and report.outcome == "passed"
                and not hasattr(report, "wasxfail")
            ):
                self.passed.add(report.nodeid)
            if report.outcome != "passed" or hasattr(report, "wasxfail"):
                self.problems.append(
                    {
                        "test": report.nodeid,
                        "phase": report.when,
                        "outcome": report.outcome,
                        "line": report.location[1],
                        "xfail": hasattr(report, "wasxfail"),
                    }
                )

    report = Report()
    with (
        open(os.devnull, "w") as sink,
        contextlib.redirect_stdout(sink),
        contextlib.redirect_stderr(sink),
    ):
        result = pytest.main(arguments, plugins=[report])
    missing = [
        path
        for path in ORACLES
        if not any(node.startswith(path + "::") for node in report.collected)
    ]
    valid = (
        result == 0
        and bool(report.collected)
        and len(report.collected) == len(set(report.collected))
        and set(report.collected) == report.passed
        and not report.problems
        and not missing
    )
    print(
        json.dumps(
            {
                "status": "passed" if valid else "failed",
                "pytest_exit_code": int(result),
                "collected": len(report.collected),
                "passed": len(report.passed),
                "problems": report.problems,
                "missing_oracles": missing,
            }
        )
    )
    return 0 if valid else 1


def run_stage(root, name, command, *, report=None):
    result = subprocess.run(command, cwd=root, capture_output=True, check=False)
    record = {
        "stage": name,
        "exit_code": result.returncode,
        "stdout_bytes": len(result.stdout),
        "stderr_bytes": len(result.stderr),
        "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
        "stderr_sha256": hashlib.sha256(result.stderr).hexdigest(),
    }
    if report is not None:
        try:
            decoded = json.loads(result.stdout)
            if report == "pytest":
                record["result"] = decoded
            elif report == "ruff":
                record["diagnostics"] = [
                    {
                        "file": Path(row["filename"]).relative_to(root).as_posix(),
                        "code": row["code"],
                        "location": row["location"],
                    }
                    for row in decoded
                ]
        except (ValueError, TypeError, KeyError):
            record["report_error"] = "invalid-safe-report"
            record["exit_code"] = result.returncode or 1
    print(json.dumps(record), flush=True)
    if record["exit_code"]:
        raise SystemExit(record["exit_code"])


def validate(root):
    python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
    paths = ORACLES.copy()
    if (root / SUPPLEMENTAL).exists():
        paths.append(SUPPLEMENTAL)
    run_stage(
        root,
        "public-web-oracles",
        [*python, "python", "-B", DRIVER, "_pytest", "-q", "-p", "no:cacheprovider", *paths],
        report="pytest",
    )
    checked = [DRIVER, MODULE, *paths]
    run_stage(
        root,
        "public-web-lint",
        [*python, "ruff", "check", "--no-cache", "--output-format", "json", *checked],
        report="ruff",
    )
    run_stage(
        root, "public-web-format", [*python, "ruff", "format", "--check", "--no-cache", *checked]
    )
    print(
        json.dumps(
            {
                "stage": "public-web-admission",
                "status": "passed",
                "qualification": "Pure PW-01 and delivered admission/schema regressions only; provider, grants, budgets, network and runtime not qualified.",
            }
        ),
        flush=True,
    )


def clean_snapshot():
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
    listed = foundation.candidate_files(root, scope)
    temporary = tempfile.TemporaryDirectory(prefix="aep-public-web-acceptance-")
    target = Path(temporary.name)
    target.chmod(0o700)
    manifest = []
    try:
        for relative in listed:
            content, mode = foundation.candidate_file(root, relative)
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

        def unchanged():
            if foundation.candidate_files(root, scope) != listed:
                raise ValueError("Candidate file membership changed")
            for entry, relative in zip(manifest, listed, strict=True):
                content, mode = foundation.candidate_file(root, relative)
                if hashlib.sha256(content).hexdigest() != entry["sha256"] or mode != entry["mode"]:
                    raise ValueError("Candidate content changed")

        unchanged()
        print(
            json.dumps(
                {
                    "stage": "candidate-frozen-before-trial",
                    "files": len(manifest),
                    "source_manifest_sha256": hashlib.sha256(
                        json.dumps(manifest, sort_keys=True).encode()
                    ).hexdigest(),
                }
            ),
            flush=True,
        )
        try:
            validate(target)
        finally:
            unchanged()
    finally:
        temporary.cleanup()
        if target.exists():
            raise RuntimeError("Owned acceptance snapshot cleanup was not verified")
        print(json.dumps({"stage": "candidate-snapshot-cleanup", "status": "passed"}), flush=True)


def main():
    if sys.argv[1:2] == ["_pytest"]:
        return pytest_report(sys.argv[2:])
    if sys.argv[1:] != ["all"]:
        raise SystemExit("usage: check.py all")
    clean_snapshot()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
