"""Unnumbered loader transition, caller-owned transaction and ordinary registration."""

from psycopg import sql

from . import worker_loader_purpose_schema as schema
from . import worker_registration_purpose_migration as predecessor

PREDECESSOR_SHA256 = predecessor.PURPOSE_CATALOG_SHA256
# Fixed by independent source-declaration qualification on PostgreSQL 18.
LOADER_CATALOG_SHA256 = "12efd43a97cd61974b3e8df0060aae6361f7356377c1ad657a32aa4808ec8c58"


def verify_case_worker_loader(connection, runtime):
    """Authenticate the entire protected catalog without reinterpreting records."""
    predecessor._context(connection, runtime)
    predecessor._require(predecessor._fingerprint(connection, runtime) == LOADER_CATALOG_SHA256)


def migrate_case_worker_loader(connection, runtime):
    """Preserve foundation/lifecycle order and atomically change exactly two CHECKs."""
    predecessor._context(connection, runtime)
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
    )
    connection.execute(
        "LOCK TABLE aep.lifecycle_registrations, aep.case_worker_bindings, "
        "aep.lifecycle_operator_receipts IN ACCESS EXCLUSIVE MODE"
    )
    fingerprint = predecessor._fingerprint(connection, runtime)
    if fingerprint == LOADER_CATALOG_SHA256:
        return
    predecessor._require(fingerprint == PREDECESSOR_SHA256)
    clauses = []
    for name, definition in schema.CONSTRAINTS:
        clauses.extend(
            (
                sql.SQL("DROP CONSTRAINT {}").format(sql.Identifier(name)),
                sql.SQL("ADD CONSTRAINT {} ").format(sql.Identifier(name)) + sql.SQL(definition),
            )
        )
    connection.execute(
        sql.SQL("ALTER TABLE aep.case_worker_bindings ") + sql.SQL(", ").join(clauses)
    )
    verify_case_worker_loader(connection, runtime)
