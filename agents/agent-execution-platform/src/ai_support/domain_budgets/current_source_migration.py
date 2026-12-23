"""Unnumbered exact-M70 source preparation; no runtime issuer or ledger append."""

from psycopg import sql

from ai_support.db.installation_schema import lock_schema, verify_schema
from ai_support.db.resource_control_predecessor_schema import verify_migration_catalog

from .current_source_schema import (
    PREDECESSOR_CATALOG_SHA256,
    PREDECESSOR_INSTALLED_CATALOG_SHA256,
    _checked_binding,
    _verify_catalog,
    verify_current_schema,
    verify_ordinary_source_forward,
)
from .enrollment_records import require
from .ordinary_source_migration import _install


def apply_ordinary_source_forward(connection, binding, *, installation_projection=None):
    """Apply the fixed v3 delta under the caller's transaction, or verify replay."""
    ledger = _checked_binding(connection, binding)
    lock_schema(connection)
    connection.execute(sql.SQL("LOCK TABLE {} IN EXCLUSIVE MODE").format(ledger))
    connection.execute("SET LOCAL search_path=pg_catalog")

    def verify():
        if installation_projection is None:
            verify_ordinary_source_forward(connection, binding)
        else:
            verify_current_schema(connection, binding, installation_projection)

    if connection.execute(
        "SELECT to_regprocedure('aep.ordinary_source_head_guard()')"
    ).fetchone() != (None,):
        verify()
        return

    if installation_projection is None:
        _verify_catalog(connection, binding, PREDECESSOR_CATALOG_SHA256)
        verify_migration_catalog(connection, binding)
    else:
        _verify_catalog(connection, binding, PREDECESSOR_INSTALLED_CATALOG_SHA256)
        verify_schema(connection, binding, installation_projection)

    with connection.transaction():
        connection.execute(
            "LOCK TABLE aep.domain_enrollment_head,aep.domain_enrollment_operations,"
            "aep.domain_enrollment_tail IN ACCESS EXCLUSIVE MODE"
        )
        for name in (
            "domain_enrollment_head",
            "domain_enrollment_operations",
            "domain_enrollment_tail",
        ):
            require(
                connection.execute(
                    sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("aep", name))
                ).fetchone()
                == (0,),
                "current_source_nonempty",
            )
        _install(connection, binding)
        verify()
