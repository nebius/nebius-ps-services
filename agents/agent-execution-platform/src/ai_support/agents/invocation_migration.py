"""Ordinary application M68; exact M67 predecessor and fixed catalog replay."""

from psycopg import sql

from ai_support.domain_budgets.enrollment_forward import _binding
from ai_support.domain_budgets.enrollment_predecessor_schema import (
    verify_migration_catalog as verify_m67_catalog,
)

from .invocation_catalog import TABLES
from .invocation_predecessor_schema import verify_migration_catalog
from .invocation_schema import create_agent_invocation_schema


def _require(value):
    if not value:
        raise ValueError("agent_invocation_migration")


def migrate_agent_invocations(connection, ledger, runtime):
    """Append only after catalog verification; a failed attempt rolls back its DDL."""
    binding = _binding(connection, ledger, runtime, "application_db")
    connection.execute(sql.SQL("LOCK TABLE {} IN EXCLUSIVE MODE").format(ledger))
    select = sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    predecessor = [(version,) for version in range(1, 68)]
    current = [*predecessor, (68,)]
    versions = connection.execute(select).fetchall()
    _require(versions in (predecessor, current))
    connection.execute("SET LOCAL search_path=pg_catalog")
    if versions == current:
        verify_migration_catalog(connection, binding)
        return
    verify_m67_catalog(connection, binding)
    # A savepoint preserves the predecessor even if an enclosing caller catches
    # a Python catalog refusal and then commits its own transaction.
    with connection.transaction():
        create_agent_invocation_schema(connection, runtime)
        verify_migration_catalog(connection, binding)
        for name in TABLES:
            _require(
                connection.execute(
                    sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("aep", name))
                ).fetchone()
                == (0,)
            )
        _require(connection.execute(select).fetchall() == predecessor)
        _require(
            connection.execute(
                sql.SQL("INSERT INTO {}(version) VALUES (68)").format(ledger)
            ).rowcount
            == 1
        )
        _require(connection.execute(select).fetchall() == current)
