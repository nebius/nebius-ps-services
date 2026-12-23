"""Closed unnumbered loader declaration; no installation or authority claim."""

import ast
import inspect
from types import SimpleNamespace

import pytest
from psycopg.pq import TransactionStatus

from ai_support.deployment_control import worker_loader_purpose_migration as migration
from ai_support.deployment_control import worker_loader_purpose_schema as schema
from ai_support.deployment_control import worker_registration_purpose_migration as predecessor
from ai_support.deployment_control import worker_registration_purpose_schema as previous_schema


@pytest.mark.parametrize("runtime", [None, True, 1, "", "A", "x;DROP", "a" * 64])
@pytest.mark.parametrize(
    "entry", [migration.migrate_case_worker_loader, migration.verify_case_worker_loader]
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
    "entry", [migration.migrate_case_worker_loader, migration.verify_case_worker_loader]
)
def test_requires_the_callers_active_transaction(state, entry):
    connection = SimpleNamespace(info=SimpleNamespace(transaction_status=state))
    with pytest.raises(ValueError, match="purpose schema rejected"):
        entry(connection, "runtime")


def test_exact_predecessor_and_retained_initial_message_expressions():
    assert migration.PREDECESSOR_SHA256 == predecessor.PURPOSE_CATALOG_SHA256
    assert {name for name, _ in schema.CONSTRAINTS} == {
        "case_worker_binding_enrollment",
        "case_worker_binding_evidence",
    }
    for name, old in previous_schema.CONSTRAINTS:
        retained = old[len("CHECK (") : -len(" IS TRUE)")]
        current = dict(schema.CONSTRAINTS)[name]
        assert current.count(retained) == 1
        assert current.endswith(" IS TRUE)")
        assert "load_case_commands" in current
        assert "seal_case_generation" not in current
        assert "prepare_jira_effect" not in current


def test_new_closure_only_extends_frozen_declaration_owners():
    # The existing predecessor's complete recursive closure is independently
    # covered by test_worker_registration_purpose_schema. These are its only
    # additional import edges, including nested function imports.
    for module, expected in [
        (schema, {"worker_registration_purpose_schema"}),
        (migration, {"worker_loader_purpose_schema", "worker_registration_purpose_migration"}),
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
