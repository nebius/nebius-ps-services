#!/usr/bin/env python3
"""TEN-02 gate; compose the complete TEN-01/domain/foundation checks."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "aep_tenancy_gate", PROJECT / "tools/tenancy-validation/check.py"
)
assert spec is not None and spec.loader is not None
tenancy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tenancy)
foundation = tenancy.foundation
REQUIRED = {
    "test_project_access_bootstrap_atomic_and_retry_never_reseeds",
    "test_project_access_bootstrap_rollback_on_second_grant",
    "test_project_access_owned_group_mutations_and_revision_replay",
    "test_project_access_concurrent_last_administrator_removals[membership]",
    "test_project_access_concurrent_last_administrator_removals[assignment]",
    "test_project_access_concurrent_last_administrator_removals[group]",
    "test_project_access_current_authorization_precedes_committed_retry",
    "test_project_access_suspended_principal_is_not_a_usable_last_admin",
    "test_project_access_owner_and_role_scopes_are_independent",
    "test_project_access_pending_candidate_projection_and_assignment",
    "test_project_access_strict_commands_and_required_authority",
    "test_project_access_candidate_search_is_actually_bounded",
    "test_project_access_suspended_metadata_and_admin_do_not_grant_content",
    "test_project_access_durable_atomic_audit_outbox_and_revocation",
    "test_project_access_outbox_failure_rolls_back_authorization",
    "test_project_access_journals_have_real_tenant_isolation",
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
                or not item.nodeid.startswith("tests/integration/test_project_access_oracle.py::")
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
            prefix = "tests/integration/test_project_access_oracle.py::"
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
            result = tenancy.pytest_report(arguments)
    finally:
        pytest.main = original_main
    report = json.loads(output.getvalue())
    report["TEN-02-diagnostics"] = proof.diagnostics
    missing = sorted(REQUIRED - proof.passed)
    report["TEN-02-missing-proof"] = missing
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
                str(root / "tools/project-access-validation/check.py")
                if value == str(root / "tools/tenancy-validation/check.py")
                else value
                for value in command
            ]
        return original_run(root, name, command, **kwargs)

    def validate(root, mode):
        original_validate(root, mode)
        python = ["uv", "run", "--frozen", "--python", "3.12", "--group", "dev"]
        foundation.run(
            root,
            "project-access-driver-lint",
            [*python, "ruff", "check", "tools/project-access-validation"],
        )
        foundation.run(
            root,
            "project-access-driver-format",
            [*python, "ruff", "format", "--check", "tools/project-access-validation"],
        )
        print(
            json.dumps(
                {
                    "stage": "TEN-02-local-runtime",
                    "status": "passed",
                    "qualification": "local project access, atomic bootstrap, revision and last-administrator checks; no namespace-controller, HA or production qualification",
                }
            )
        )

    foundation.run, foundation.validate = run, validate
    return tenancy.main()


if __name__ == "__main__":
    raise SystemExit(main())
