"""Unnumbered two-purpose transition over the exact immutable M65 footprint.

Callers own the checked migration connection and transaction. No ledger,
installation profile, current parser or registration controller is imported.
"""

import hashlib
import re

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json

from . import worker_registration_migration as initial
from . import worker_registration_purpose_schema as schema

PREDECESSOR_SHA256 = initial.WORKER_CATALOG_SHA256
# Qualified independently from the source declarations on PostgreSQL 18. This
# expected value is never learned from the database being admitted.
PURPOSE_CATALOG_SHA256 = "347c5e36e899c0abf6d192d40201a717844ed39cc7d7a0e366937f3f48c7fe20"


def _require(value):
    if not value:
        raise ValueError("Case-worker purpose schema rejected")


def _context(connection, runtime):
    _require(type(runtime) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", runtime))
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _require(connection.execute("SHOW search_path").fetchone() == ("pg_catalog",))


def _fingerprint(connection, runtime):
    return hashlib.sha256(
        canonical_json(initial._catalog(connection, runtime, worker=True))
    ).hexdigest()


def verify_case_worker_purposes(connection, runtime):
    """Read-only exact full-catalog check; no row reinterpretation or authority."""
    _context(connection, runtime)
    _require(_fingerprint(connection, runtime) == PURPOSE_CATALOG_SHA256)


def migrate_case_worker_purposes(connection, runtime):
    """Serialize foundation before lifecycle; caller commits or rolls back."""
    _context(connection, runtime)
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
    )
    connection.execute(
        "LOCK TABLE aep.lifecycle_registrations, aep.case_worker_bindings, "
        "aep.lifecycle_operator_receipts IN ACCESS EXCLUSIVE MODE"
    )
    fingerprint = _fingerprint(connection, runtime)
    if fingerprint == PURPOSE_CATALOG_SHA256:
        return
    _require(fingerprint == PREDECESSOR_SHA256)
    # One ALTER statement changes exactly two validated constraints. No other
    # table, row, function, trigger, ACL or historical migration is rewritten.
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
    verify_case_worker_purposes(connection, runtime)
