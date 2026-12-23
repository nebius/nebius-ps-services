"""Fail before effects on unsupported migration history or caller role syntax."""

from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.agents import duty_policy_migration as migration
from ai_support.agents.duty_policy_catalog import verify_schema


class NoSQL:
    def execute(self, *_):
        pytest.fail("invalid input reached SQL")


@pytest.mark.parametrize("runtime", [None, True, 4, "", "Runtime", "x" * 64, "runtime;other"])
def test_bad_runtime_role_refuses_before_catalog_observation(runtime):
    with pytest.raises(ValueError, match="^duty_policy_schema$"):
        verify_schema(NoSQL(), runtime)


@pytest.mark.parametrize("state", [TransactionStatus.IDLE, TransactionStatus.INERROR])
def test_m64_requires_an_enclosing_healthy_transaction(state):
    connection = NoSQL()
    connection.info = SimpleNamespace(transaction_status=state)
    with pytest.raises(ValueError, match="^duty_policy_migration$"):
        migration.migrate_duty_policy(
            connection, sql.Identifier("aep", "application_migrations"), "runtime"
        )


@pytest.mark.parametrize(
    "versions",
    [[], list(range(1, 63)), [*range(1, 63), 64], [*range(1, 64), 63], list(range(1, 66))],
)
def test_m64_rejects_missing_skipped_duplicate_and_future_ledger_before_ddl(versions, monkeypatch):
    class Connection:
        info = SimpleNamespace(transaction_status=TransactionStatus.INTRANS)

        def execute(self, query):
            assert (
                query.as_string()
                == 'SELECT version FROM "aep"."application_migrations" ORDER BY version'
            )
            return SimpleNamespace(fetchall=lambda: [(value,) for value in versions])

    monkeypatch.setattr(
        migration, "create_duty_policy_schema", lambda *_: pytest.fail("bad ledger reached DDL")
    )
    with pytest.raises(ValueError, match="^duty_policy_migration$"):
        migration.migrate_duty_policy(
            Connection(), sql.Identifier("aep", "application_migrations"), "runtime"
        )
