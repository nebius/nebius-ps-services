"""M69 catalog composition preserves every frozen M68 predicate."""

from ai_support.agents.invocation_predecessor_schema import (
    verify_migration_catalog as verify_m68_catalog,
)

from .c10_accounting_catalog import verify_predecessor, verify_schema


def verify_predecessor_catalog(connection, binding):
    """Require the exact original M68 catalog before the C10 declarations."""
    verify_m68_catalog(connection, binding)
    verify_predecessor(connection, binding)


def verify_migration_catalog(connection, binding):
    """Retain full M68 checks plus complete affected catalogs and M69 deltas."""
    verify_m68_catalog(connection, binding)
    verify_schema(connection, binding)
