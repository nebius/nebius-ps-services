"""Unnumbered local enforcement; historical executable/catalog bytes are untouched."""

from ai_support.db.domain_current_custody_schema import verify_catalog, verify_predecessor

from .custody_close_schema import ENROLLMENT_TABLES, TABLES, create_schema
from .enrollment_records import require


def migrate_custody_close(connection, binding):
    connection.execute("SET LOCAL search_path=pg_catalog")
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
    )
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.domain.enrollment.v1',0))"
    )
    for table in ENROLLMENT_TABLES:
        # Fixed source-owned relation identifiers, never caller relation input.
        connection.execute("LOCK TABLE aep." + table + " IN ACCESS EXCLUSIVE MODE")
    present = [
        connection.execute("SELECT to_regclass(%s)", ("aep." + name,)).fetchone()[0] is not None
        for name in TABLES
    ]
    if any(present):
        require(all(present), "domain_current_partial_catalog")
        verify_catalog(connection, binding)
        return
    verify_predecessor(connection, binding)
    create_schema(connection, binding)
    verify_catalog(connection, binding)
