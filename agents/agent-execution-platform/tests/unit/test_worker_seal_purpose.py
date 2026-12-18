"""Seal declaration and admission boundaries; no installation or authority proof."""

import ast
import inspect
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from ai_support.deployment_control import worker_loader_purpose_migration as predecessor
from ai_support.deployment_control import worker_loader_purpose_schema as previous_schema
from ai_support.deployment_control import worker_seal_purpose_migration as migration
from ai_support.deployment_control import worker_seal_purpose_schema as schema


@pytest.mark.parametrize("runtime", [None, True, 1, "", "A", "x;DROP", "a" * 64])
@pytest.mark.parametrize(
    "entry", [migration.migrate_case_worker_seal, migration.verify_case_worker_seal]
)
def test_invalid_runtime_refuses_before_any_database_access(runtime, entry):
    class NoIO:
        def __getattr__(self, _):
            pytest.fail("invalid runtime reached database")

    with pytest.raises(ValueError, match="purpose schema rejected"):
        entry(NoIO(), runtime)


@pytest.mark.parametrize(
    "state", [TransactionStatus.IDLE, TransactionStatus.INERROR, TransactionStatus.UNKNOWN]
)
@pytest.mark.parametrize(
    "entry", [migration.migrate_case_worker_seal, migration.verify_case_worker_seal]
)
def test_requires_the_callers_active_transaction(state, entry):
    connection = SimpleNamespace(info=SimpleNamespace(transaction_status=state))
    with pytest.raises(ValueError, match="purpose schema rejected"):
        entry(connection, "runtime")


def test_exact_predecessor_and_all_three_retained_expressions():
    assert migration.PREDECESSOR_SHA256 == predecessor.LOADER_CATALOG_SHA256
    assert migration.PREDECESSOR_SHA256 == (
        "12efd43a97cd61974b3e8df0060aae6361f7356377c1ad657a32aa4808ec8c58"
    )
    assert {name for name, _ in schema.CONSTRAINTS} == {
        "case_worker_binding_enrollment",
        "case_worker_binding_evidence",
    }
    for name, old in previous_schema.CONSTRAINTS:
        retained = old[len("CHECK (") : -len(" IS TRUE)")]
        current = dict(schema.CONSTRAINTS)[name]
        assert current.count(retained) == 1
        assert current.endswith(" IS TRUE)")
        for purpose in (
            "commit_initial_create",
            "commit_case_message",
            "load_case_commands",
            "seal_case_generation",
        ):
            assert purpose in current
        assert "prepare_jira_effect" not in current


def test_new_closure_only_extends_frozen_declaration_owners():
    for module, expected in [
        (schema, {"worker_loader_purpose_schema", "worker_registration_purpose_schema"}),
        (
            migration,
            {
                "worker_loader_purpose_migration",
                "worker_registration_purpose_migration",
                "worker_seal_purpose_schema",
            },
        ),
    ]:
        tree = ast.parse(inspect.getsource(module))
        relative = {
            item.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.level
            for item in node.names
        }
        assert relative == expected
        assert not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"eval", "exec", "__import__"}
            for node in ast.walk(tree)
        )
