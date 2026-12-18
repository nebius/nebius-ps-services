"""Bounds and immutable declaration closure of the unnumbered SQL component."""

import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from ai_support.deployment_control import worker_registration_purpose_migration as migration
from ai_support.deployment_control import worker_registration_purpose_schema as schema


def declaration_closure():
    root = Path(__file__).resolve().parents[2] / "src"
    pending = {"ai_support", "ai_support.deployment_control", migration.__name__, schema.__name__}
    seen = set()
    while pending:
        module = pending.pop()
        if module in seen:
            continue
        source = root.joinpath(*module.split(".")).with_suffix(".py")
        if not source.exists():
            source = root.joinpath(*module.split("."), "__init__.py")
        assert source.is_file(), module
        seen.add(module)
        # ast.walk includes imports inside every function and class, not just
        # the currently exercised call path or already imported modules.
        for node in ast.walk(ast.parse(source.read_bytes())):
            if isinstance(node, ast.Import):
                candidates = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    base = importlib.util.resolve_name(
                        "." * node.level + base, module.rpartition(".")[0]
                    )
                candidates = [base]
                candidates += [base + "." + item.name for item in node.names]
            else:
                continue
            for candidate in candidates:
                if candidate.startswith("ai_support.") and (
                    root.joinpath(*candidate.split(".")).with_suffix(".py").is_file()
                    or root.joinpath(*candidate.split("."), "__init__.py").is_file()
                ):
                    pending.add(candidate)
    return seen


def test_complete_all_function_closure_has_only_frozen_declarations():
    assert declaration_closure() == {
        "ai_support",
        "ai_support.contracts",
        "ai_support.deployment_control",
        "ai_support.deployment_control.inputs",
        "ai_support.deployment_control.ownership_inputs",
        "ai_support.deployment_control.transport",
        "ai_support.deployment_control.worker_inputs",
        "ai_support.deployment_control.worker_purposes",
        "ai_support.deployment_control.worker_credential_contract",
        "ai_support.deployment_control.worker_registration_records",
        "ai_support.deployment_control.worker_registration_schema",
        "ai_support.deployment_control.worker_registration_migration",
        "ai_support.deployment_control.worker_registration_purpose_schema",
        "ai_support.deployment_control.worker_registration_purpose_migration",
    }


@pytest.mark.parametrize("runtime", [None, True, 1, "", "A", "x;DROP", "a" * 64])
@pytest.mark.parametrize(
    "entry", [migration.migrate_case_worker_purposes, migration.verify_case_worker_purposes]
)
def test_invalid_runtime_refuses_before_database_access(runtime, entry):
    class NoIO:
        def __getattr__(self, _):
            pytest.fail("invalid runtime reached the database")

    with pytest.raises(ValueError, match="purpose schema rejected"):
        entry(NoIO(), runtime)


@pytest.mark.parametrize(
    "state", [TransactionStatus.IDLE, TransactionStatus.INERROR, TransactionStatus.UNKNOWN]
)
@pytest.mark.parametrize(
    "entry", [migration.migrate_case_worker_purposes, migration.verify_case_worker_purposes]
)
def test_only_callers_active_transaction_is_admitted(state, entry):
    connection = SimpleNamespace(info=SimpleNamespace(transaction_status=state))
    with pytest.raises(ValueError, match="purpose schema rejected"):
        entry(connection, "runtime")


def test_initial_declaration_is_retained_without_mutating_historical_lists():
    from ai_support.deployment_control import worker_registration_schema as initial

    old = dict(initial.TABLE_CONSTRAINTS)
    assert (
        old["case_worker_binding_enrollment"]
        == "CHECK (" + initial._all(*initial._enrollment) + " IS TRUE)"
    )
    assert (
        old["case_worker_binding_evidence"]
        == "CHECK (" + initial._all(*initial._evidence) + " IS TRUE)"
    )
    assert (
        initial._all(*initial._enrollment)
        in dict(schema.CONSTRAINTS)["case_worker_binding_enrollment"]
    )
    assert all("credential_purpose" not in clause for clause in initial._evidence)
    assert {name for name, _ in schema.CONSTRAINTS} == {
        "case_worker_binding_enrollment",
        "case_worker_binding_evidence",
    }
