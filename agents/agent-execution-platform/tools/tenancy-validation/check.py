#!/usr/bin/env python3
"""TEN-01 gate; retain complete domain/foundation checks and require actual tests."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "aep_domain_gate", PROJECT / "tools/domain-validation/check.py"
)
assert spec is not None and spec.loader is not None
domain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(domain)
foundation = domain.foundation
REQUIRED = {
    "test_tenancy_actual_nonowner_forced_rls",
    "test_tenancy_two_by_two_sql_read_write_denials",
    "test_tenancy_missing_context_denies_project_operations",
    "test_tenancy_pooled_retry_and_nested_rollback",
    "test_tenancy_composite_foreign_key_rejects_foreign_owner",
    "test_tenancy_session_rejects_malformed_project_and_keeps_governance_explicit",
    "test_tenancy_api_collections_and_stored_owner_routes",
    "test_tenancy_governance_metadata_never_inherits_content",
}


def pytest_report(arguments):
    import pytest

    class RequiredProof:
        def __init__(self):
            self.passed = set()
            self.diagnostics = []

        def pytest_runtest_makereport(self, item, call):
            # Fixed source identifiers only: never exception text, SQL, locals,
            # credentials, request data or exception-chain values.
            if (
                call.excinfo is None
                or not item.nodeid.startswith("tests/integration/test_tenancy_oracle.py::")
                or len(self.diagnostics) >= 32
            ):
                return
            frames = []
            for entry in call.excinfo.traceback:
                try:
                    relative = Path(str(entry.path)).resolve().relative_to(PROJECT)
                except ValueError:
                    continue
                frames.append({"file": str(relative), "line": entry.lineno + 1})
            self.diagnostics.append(
                {
                    "test": item.nodeid,
                    "phase": call.when,
                    "exception": call.excinfo.type.__name__,
                    "frames": frames[-8:],
                }
            )

        def pytest_runtest_logreport(self, report):
            prefix = "tests/integration/test_tenancy_oracle.py::"
            if (
                report.when == "call"
                and report.outcome == "passed"
                and report.nodeid.startswith(prefix)
            ):
                self.passed.add(report.nodeid.removeprefix(prefix))

    proof = RequiredProof()
    original_main = pytest.main

    def main(*args, plugins=None, **kwargs):
        return original_main(*args, plugins=[*(plugins or []), proof], **kwargs)

    pytest.main = main
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output):
            result = domain.pytest_report(arguments)
    finally:
        pytest.main = original_main
    report = json.loads(output.getvalue())
    report["TEN-01-diagnostics"] = proof.diagnostics
    missing = sorted(REQUIRED - proof.passed)
    report["TEN-01-missing-proof"] = missing
    if missing:
        result = 1
        report["status"] = "failed"
    print(json.dumps(report))
    return result


def main():
    if sys.argv[1:2] == ["_pytest"]:
        return pytest_report(sys.argv[2:])
    if sys.argv[1:] != ["all"]:
        raise SystemExit("usage: check.py all")
    original_run, original_validate = foundation.run, foundation.validate

    def run(root, name, command, **kwargs):
        if name == "backend-independent-oracle":
            command = [
                str(root / "tools/tenancy-validation/check.py")
                if value == str(root / "tools/domain-validation/check.py")
                else value
                for value in command
            ]
        return original_run(root, name, command, **kwargs)

    def validate(root, mode):
        original_validate(root, mode)
        python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
        foundation.run(
            root, "tenancy-driver-lint", [*python, "ruff", "check", "tools/tenancy-validation"]
        )
        foundation.run(
            root,
            "tenancy-driver-format",
            [*python, "ruff", "format", "--check", "tools/tenancy-validation"],
        )
        print(
            json.dumps(
                {
                    "stage": "TEN-01-local-runtime",
                    "status": "passed",
                    "qualification": "local nonowner SQL, transaction-pool retries and authenticated API isolation; no HA or production qualification",
                }
            )
        )

    foundation.run, foundation.validate = run, validate
    return domain.main()


if __name__ == "__main__":
    raise SystemExit(main())
