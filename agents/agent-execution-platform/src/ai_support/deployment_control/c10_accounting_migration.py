"""Ordinary application M69: original C10 visibility and guarded source writes."""

from psycopg import sql

from ai_support.domain_budgets.enrollment_forward import _binding

from .c10_accounting_predecessor_schema import (
    verify_migration_catalog,
    verify_predecessor_catalog,
)
from .c10_accounting_schema import create_c10_accounting_schema


def _require(value):
    if not value:
        raise ValueError("c10_accounting_migration")


def migrate_c10_accounting(connection, ledger, runtime):
    """Append after exact catalog validation; replay executes no schema DDL."""
    binding = _binding(connection, ledger, runtime, "application_db")
    connection.execute(sql.SQL("LOCK TABLE {} IN EXCLUSIVE MODE").format(ledger))
    select = sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    predecessor = [(version,) for version in range(1, 69)]
    current = [*predecessor, (69,)]
    versions = connection.execute(select).fetchall()
    _require(versions in (predecessor, current))
    connection.execute("SET LOCAL search_path=pg_catalog")
    if versions == current:
        verify_migration_catalog(connection, binding)
        return
    verify_predecessor_catalog(connection, binding)
    with connection.transaction():
        create_c10_accounting_schema(connection, binding)
        verify_migration_catalog(connection, binding)
        _require(connection.execute(select).fetchall() == predecessor)
        _require(
            connection.execute(
                sql.SQL("INSERT INTO {}(version) VALUES (69)").format(ledger)
            ).rowcount
            == 1
        )
        _require(connection.execute(select).fetchall() == current)
