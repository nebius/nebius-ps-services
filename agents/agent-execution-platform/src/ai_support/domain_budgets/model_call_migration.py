"""Unregistered amount successors: conditional Application73, Knowledge/Memory4."""

from psycopg import sql

from .enrollment_forward import _binding
from .model_call_schema import (
    COLUMNS,
    CONSTRAINTS,
    VERSIONS,
    verify_component_catalog,
    verify_migration_catalog,
    verify_predecessor_catalog,
)
from .model_call_transitions import FUNCTIONS


def _install_amount_delta(connection):
    """Fixed DDL only. The migration caller authenticates and locks its catalog."""
    for table, columns in COLUMNS.items():
        for column in columns:
            connection.execute(
                sql.SQL("ALTER TABLE aep.{} ADD COLUMN {} bigint").format(
                    sql.Identifier(table), sql.Identifier(column)
                )
            )
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} ADD CONSTRAINT {} {}").format(
                sql.Identifier(table),
                sql.Identifier(table + "_model_calls"),
                sql.SQL(CONSTRAINTS[table]),
            )
        )
    for name, (arguments, result, language, volatility, definer, body) in FUNCTIONS.items():
        # CREATE OR REPLACE retains ownership and ACLs; the complete verifier
        # authenticates those unchanged properties before and after this DDL.
        connection.execute(
            sql.SQL(
                "CREATE OR REPLACE FUNCTION aep.{}({}) RETURNS {} LANGUAGE {} {} SECURITY {} SET search_path=pg_catalog,pg_temp AS {}"
            ).format(
                sql.Identifier(name),
                sql.SQL(arguments),
                sql.SQL(result),
                sql.SQL(language),
                sql.SQL(volatility),
                sql.SQL("DEFINER" if definer else "INVOKER"),
                sql.Literal(body),
            )
        )


def _migrate(connection, ledger, runtime, domain):
    binding = _binding(connection, ledger, runtime, domain)
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
    )
    connection.execute("SET LOCAL search_path=pg_catalog")
    version = VERSIONS[domain]
    select = sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    if connection.execute(select).fetchall() == [(n,) for n in range(1, version + 1)]:
        verify_migration_catalog(connection, binding)
        return
    verify_predecessor_catalog(connection, binding)
    for table in (
        "budget_allocations",
        "budget_envelopes",
        "budget_intents",
        "budget_operations",
        "budget_projects",
        "budget_requests",
    ):
        connection.execute(
            sql.SQL("LOCK TABLE aep.{} IN ACCESS EXCLUSIVE MODE").format(sql.Identifier(table))
        )
    verify_predecessor_catalog(connection, binding)
    _install_amount_delta(connection)
    verify_component_catalog(connection, binding)
    if (
        connection.execute(
            sql.SQL("INSERT INTO {} (version) VALUES (%s)").format(ledger), (version,)
        ).rowcount
        != 1
    ):
        raise ValueError("domain_model_call_ledger")
    verify_migration_catalog(connection, binding)


def migrate_application_model_calls(connection, ledger, runtime):
    _migrate(connection, ledger, runtime, "application_db")


def migrate_knowledge_model_calls(connection, ledger, runtime):
    _migrate(connection, ledger, runtime, "knowledge_db")


def migrate_memory_model_calls(connection, ledger, runtime):
    _migrate(connection, ledger, runtime, "memory_db")
