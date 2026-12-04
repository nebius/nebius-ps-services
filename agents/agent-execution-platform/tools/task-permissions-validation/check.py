#!/usr/bin/env python3
"""W-01-C7 owner composing all foundation/domain checks and exact new proof."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "aep_permission_domain_gate", PROJECT / "tools/domain-validation/check.py"
)
assert spec is not None and spec.loader is not None
domain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(domain)
REQUIRED = {
    "test_authenticated_full_and_approval_only_projections",
    "test_full_reader_zero_challenges_and_approver_not_found",
    "test_each_purpose_has_its_own_current_challenge_and_command",
    "test_deny_is_a_received_command_not_an_applied_decision",
    "test_approval_purposes_do_not_confer_other_authority",
    "test_current_denial_or_malformed_authority_never_grants",
    "test_portal_role_and_session_revocation_are_rechecked",
    "test_exact_request_schema_headers_and_versions_deny_before_mutation",
    "test_committed_duplicate_precedes_closed_stream_but_not_current_access",
    "test_concurrent_distinct_purposes_have_one_ordered_committed_stream",
    "test_handoff_failure_rolls_back_all_admission_outputs",
    "test_current_binding_substitution_never_admits",
    "test_expired_challenge_cannot_be_used",
    "test_runtime_rls_and_immutable_evidence",
    "test_cross_tenant_authenticated_principal_cannot_discover",
}


def pytest_report(arguments):
    import pytest

    class Proof:
        def __init__(self):
            self.passed = set()
            self.pure = set()

        def pytest_runtest_logreport(self, report):
            if report.when != "call" or report.outcome != "passed":
                return
            prefix = "tests/integration/test_task_permissions_oracle.py::"
            if report.nodeid.startswith(prefix):
                self.passed.add(report.nodeid.removeprefix(prefix).split("[", 1)[0])
            prefix = "tests/unit/test_task_permissions_oracle.py::"
            if report.nodeid.startswith(prefix):
                self.pure.add(report.nodeid.removeprefix(prefix).split("[", 1)[0])

    proof = Proof()
    original = pytest.main

    def main(*args, plugins=None, **kwargs):
        return original(*args, plugins=[*(plugins or []), proof], **kwargs)

    pytest.main = main
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output):
            result = domain.pytest_report(arguments)
    finally:
        pytest.main = original
    report = json.loads(output.getvalue())
    missing = sorted(REQUIRED - proof.passed)
    report["W-01-C7-missing-proof"] = missing
    report["W-01-C7-pure-groups"] = len(proof.pure)
    if missing or len(proof.pure) < 10:
        result = 1
        report["status"] = "failed"
    print(json.dumps(report))
    return result


def main():
    if sys.argv[1:2] == ["_pytest"]:
        return pytest_report(sys.argv[2:])
    if sys.argv[1:] != ["all"]:
        raise SystemExit("usage: check.py all")
    original_run, original_validate = domain.foundation.run, domain.foundation.validate

    def run(root, name, command, **kwargs):
        if name == "backend-independent-oracle":
            prior = {
                str(root / "tools/foundation-validation/check.py"),
                str(root / "tools/domain-validation/check.py"),
            }
            command = [
                str(root / "tools/task-permissions-validation/check.py")
                if value in prior
                else value
                for value in command
            ]
        return original_run(root, name, command, **kwargs)

    def validate(root, mode):
        original_validate(root, mode)
        python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
        run(
            root,
            "permission-driver-lint",
            [*python, "ruff", "check", "tools/task-permissions-validation"],
        )
        run(
            root,
            "permission-driver-format",
            [*python, "ruff", "format", "--check", "tools/task-permissions-validation"],
        )
        print(
            json.dumps(
                {
                    "stage": "W-01-C7",
                    "status": "passed",
                    "qualification": "Authenticated local API/PostgreSQL admission only; no Temporal application, provider grant, runner or cleanup qualification.",
                }
            )
        )

    domain.foundation.run, domain.foundation.validate = run, validate
    return domain.main()


if __name__ == "__main__":
    raise SystemExit(main())
