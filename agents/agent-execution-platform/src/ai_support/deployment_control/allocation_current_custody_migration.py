"""Unnumbered allocation metadata contribution; no ledger or historic edits."""

import psycopg
from psycopg.pq import TransactionStatus

from .allocation_current_custody_records import require as _require
from .allocation_current_custody_schema import (
    COLUMNS,
    PREFIX,
    _identities,
    create_schema,
    verify_schema,
)


def migrate_allocation_current_custody(connection, binding):
    _require(type(connection) is psycopg.Connection and not connection.closed)
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _identities(connection, binding)
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
    )
    present = [
        connection.execute("SELECT to_regclass(%s)", ("aep." + PREFIX + name,)).fetchone()[0]
        is not None
        for name in COLUMNS
    ]
    if any(present):
        _require(all(present), "allocation_current_catalog")
        verify_schema(connection, binding)
        return
    create_schema(connection, binding)
    verify_schema(connection, binding)
