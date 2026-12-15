"""Ordinary application M70: fixed resource-control custody declarations."""

from psycopg import sql

from ai_support import resource_control_schema
from ai_support.domain_budgets.enrollment_forward import _binding

from .resource_control_predecessor_schema import (
    verify_migration_catalog,
    verify_predecessor_catalog,
)


def _require(value):
    if not value:
        raise ValueError("resource_control_migration")


def migrate_resource_control(connection, ledger, runtime):
    """Append M70 last; the caller retains its original outer transaction."""
    binding = _binding(connection, ledger, runtime, "application_db")
    connection.execute(sql.SQL("LOCK TABLE {} IN EXCLUSIVE MODE").format(ledger))
    select = sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    predecessor = [(version,) for version in range(1, 70)]
    current = [*predecessor, (70,)]
    versions = connection.execute(select).fetchall()
    _require(versions in (predecessor, current))
    connection.execute("SET LOCAL search_path=pg_catalog")
    if versions == current:
        verify_migration_catalog(connection, binding)
        return
    verify_predecessor_catalog(connection, binding)
    with connection.transaction():
        for statement in resource_control_schema.DDL:
            connection.execute(statement)
        verify_migration_catalog(connection, binding)
        _require(connection.execute(select).fetchall() == predecessor)
        _require(
            connection.execute(
                sql.SQL("INSERT INTO {}(version) VALUES (70)").format(ledger)
            ).rowcount
            == 1
        )
        _require(connection.execute(select).fetchall() == current)
