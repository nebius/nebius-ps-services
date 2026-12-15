"""Unnumbered seal registration transition in the caller's protected transaction."""

from psycopg import sql

from . import worker_loader_purpose_migration as predecessor
from . import worker_registration_purpose_migration as catalog
from . import worker_seal_purpose_schema as schema

PREDECESSOR_SHA256 = predecessor.LOADER_CATALOG_SHA256
# Independently qualified from the two source CHECK declarations on PostgreSQL 18.
SEAL_CATALOG_SHA256 = "fea4c8919135c22a4918c00428a7eea27dccd1f446fd868144655b49cb74b686"


def verify_case_worker_seal(connection, runtime):
    """Authenticate complete catalog, ownership, ACLs and deferred correspondence."""
    catalog._context(connection, runtime)
    catalog._require(catalog._fingerprint(connection, runtime) == SEAL_CATALOG_SHA256)


def migrate_case_worker_seal(connection, runtime):
    """Extend exactly two CHECKs after foundation and lifecycle serialization."""
    catalog._context(connection, runtime)
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
    )
    connection.execute(
        "LOCK TABLE aep.lifecycle_registrations, aep.case_worker_bindings, "
        "aep.lifecycle_operator_receipts IN ACCESS EXCLUSIVE MODE"
    )
    fingerprint = catalog._fingerprint(connection, runtime)
    if fingerprint == SEAL_CATALOG_SHA256:
        return
    catalog._require(fingerprint == PREDECESSOR_SHA256)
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
    verify_case_worker_seal(connection, runtime)
