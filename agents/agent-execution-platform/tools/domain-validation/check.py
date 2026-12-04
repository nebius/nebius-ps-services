#!/usr/bin/env python3
"""Parent-owned M-19 gate composing the complete frozen foundation oracle."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "aep_foundation_gate", PROJECT / "tools/foundation-validation/check.py"
)
assert spec is not None and spec.loader is not None
foundation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(foundation)
REQUIRED = {
    "test_product_entrypoints",
    "test_nine_identities_are_independently_scoped",
    "test_actual_cross_domain_connect_and_role_denials",
    "test_migration_replay_separate_ledgers_and_no_runtime_migration",
    "test_preflight_rejects_unsafe_bindings_and_replay_does_not_replace_credentials",
    "test_separate_bounded_transaction_pools_and_identity_reset",
    "test_object_namespaces_are_enforced_by_real_s3_policy",
    "test_shared_physical_limits_are_observed_and_not_independent_recovery",
    "test_application_rejects_custody_of_other_domain_credentials",
}


def pytest_report(arguments):
    import pytest

    class RequiredProof:
        def __init__(self):
            self.passed = set()

        def pytest_runtest_logreport(self, report):
            prefix = "tests/integration/test_domain_storage_oracle.py::"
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
            result = foundation.pytest_report(arguments)
    finally:
        pytest.main = original_main
    report = json.loads(output.getvalue())
    missing = sorted(REQUIRED - proof.passed)
    report["M-19-missing-proof"] = missing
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
    # Keep the original snapshot, locks, full foundation checks and reporter.
    # One run of the full backend suite must include every M-19 oracle by name.
    original_validate, original_run = foundation.validate, foundation.run

    def run(root, name, command, **kwargs):
        if name == "backend-independent-oracle":
            command = [
                str(root / "tools/domain-validation/check.py")
                if value == str(root / "tools/foundation-validation/check.py")
                else value
                for value in command
            ]
        return original_run(root, name, command, **kwargs)

    def validate(root, mode):
        original_validate(root, mode)
        python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
        foundation.run(
            root, "domain-driver-lint", [*python, "ruff", "check", "tools/domain-validation"]
        )
        foundation.run(
            root,
            "domain-driver-format",
            [*python, "ruff", "format", "--check", "tools/domain-validation"],
        )
        print(
            json.dumps(
                {
                    "stage": "M-19-local-runtime",
                    "status": "passed",
                    "qualification": "local SQL, PgBouncer and S3 authorization; no HA or physical-restore qualification",
                }
            )
        )

    foundation.run, foundation.validate = run, validate
    foundation.clean_snapshot()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
