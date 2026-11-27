#!/usr/bin/env python3
"""Frozen pure-predicate acceptance runner; no external runtime qualification."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
ORACLES = {
    "objective": "tests/unit/test_objective_admission_oracle.py",
    "model": "tests/unit/test_model_policy_oracle.py",
    "configuration": "tests/unit/test_configuration_admission_oracle.py",
}
MODULES = {
    "objective": "src/ai_support/objective_admission.py",
    "model": "src/ai_support/model_policy.py",
    "configuration": "src/ai_support/configuration_admission.py",
}
SUPPLEMENTAL = {
    "objective": "tests/unit/admission_objective",
    "model": "tests/unit/admission_model",
    "configuration": "tests/unit/admission_configuration",
}
spec = importlib.util.spec_from_file_location(
    "aep_frozen_snapshot", PROJECT / "tools/foundation-validation/check.py"
)
assert spec is not None and spec.loader is not None
foundation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(foundation)


def pytest_report(groups, arguments):
    """Require every collected case, each selected oracle, and all teardown."""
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
                missing = re.search(
                    r"ImportError: cannot import name '(objective_admission|model_policy|configuration_admission)' from 'ai_support'",
                    str(report.longrepr),
                )
                self.problems.append(
                    {
                        "test": report.nodeid,
                        "phase": "collection",
                        "missing_product_module": missing.group(1) if missing else None,
                    }
                )

        def pytest_deselected(self, items):
            self.problems.extend({"test": item.nodeid, "phase": "deselected"} for item in items)

        def pytest_runtest_logreport(self, report):
            if report.when == "call" and report.outcome == "passed":
                self.passed.add(report.nodeid)
            if report.outcome != "passed":
                self.problems.append(
                    {
                        "test": report.nodeid,
                        "phase": report.when,
                        "outcome": report.outcome,
                        "line": report.location[1],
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
        ORACLES[group]
        for group in groups
        if not any(node.startswith(ORACLES[group] + "::") for node in report.collected)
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
                "collected": len(report.collected),
                "passed": len(report.passed),
                "problems": report.problems,
                "missing_oracles": missing,
            }
        )
    )
    return 0 if valid else 1


def validate(root, groups):
    python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
    paths = [ORACLES[group] for group in groups]
    paths.append("tests/unit/test_foundation_contract.py")
    paths.extend(SUPPLEMENTAL[group] for group in groups if (root / SUPPLEMENTAL[group]).exists())
    foundation.run(
        root,
        "pure-admission-oracles",
        [
            *python,
            "python",
            "-B",
            "tools/admission-validation/check.py",
            "_pytest",
            ",".join(groups),
            "-q",
            *paths,
        ],
        json_output=True,
    )
    checked = ["tools/admission-validation", *paths, *(MODULES[group] for group in groups)]
    foundation.run(root, "pure-admission-lint", [*python, "ruff", "check", *checked])
    foundation.run(root, "pure-admission-format", [*python, "ruff", "format", "--check", *checked])
    print(
        json.dumps(
            {
                "stage": "pure-admission",
                "status": "passed",
                "groups": groups,
                "qualification": "Pure predicates and delivered registry regressions only; no signature, provider, database, Temporal or activation runtime proof.",
            }
        )
    )


def clean_snapshot(groups):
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
    temporary = tempfile.TemporaryDirectory(prefix="aep-admission-acceptance-")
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
        if foundation.candidate_files(root, scope) != listed:
            raise ValueError("Candidate file set changed during snapshot")
        for entry, relative in zip(manifest, listed, strict=True):
            content, mode = foundation.candidate_file(root, relative)
            if hashlib.sha256(content).hexdigest() != entry["sha256"] or mode != entry["mode"]:
                raise ValueError("Candidate content changed during snapshot")
        print(
            json.dumps(
                {
                    "stage": "candidate-frozen-before-trial",
                    "files": len(manifest),
                    "source_manifest_sha256": hashlib.sha256(
                        json.dumps(manifest, sort_keys=True).encode()
                    ).hexdigest(),
                    "qualification": "Scoped pure admission predicates only.",
                }
            ),
            flush=True,
        )
        validate(target, groups)
    finally:
        temporary.cleanup()
        if target.exists():
            raise RuntimeError("Owned acceptance snapshot cleanup was not verified")
        print(json.dumps({"stage": "candidate-snapshot-cleanup", "status": "passed"}), flush=True)


def main():
    if sys.argv[1:2] == ["_pytest"]:
        groups = sys.argv[2].split(",")
        if not groups or any(group not in ORACLES for group in groups):
            raise SystemExit("Unknown oracle group")
        return pytest_report(groups, sys.argv[3:])
    if len(sys.argv) != 2 or sys.argv[1] not in {*ORACLES, "all"}:
        raise SystemExit("usage: check.py objective|model|configuration|all")
    groups = list(ORACLES) if sys.argv[1] == "all" else [sys.argv[1]]
    clean_snapshot(groups)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
