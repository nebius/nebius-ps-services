"""Frozen M68 catalog composition, independent of mutable installation dispatch.

The M67 application predicates permit the two new relations and the additional
authored-head trigger. They remain byte-identical; the invocation contribution
checks its complete catalog separately. No historical origin is synthesized.
"""

from ai_support.domain_budgets.enrollment_predecessor_schema import (
    verify_migration_catalog as verify_m67_catalog,
)

from .invocation_catalog import verify_schema as verify_invocation_catalog


def verify_migration_catalog(connection, binding):
    """Verify actual application authority, all M67 predicates and the M68 delta."""
    if binding["database_name"] != "application_db":
        raise ValueError("agent_invocation_catalog")
    verify_m67_catalog(connection, binding)
    verify_invocation_catalog(connection, binding["runtime_role"])
