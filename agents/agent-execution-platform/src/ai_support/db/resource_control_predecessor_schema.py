"""M70 catalog composition retains every exact original M69 predicate."""

from ai_support import resource_control_schema as resource
from ai_support.deployment_control.c10_accounting_predecessor_schema import (
    verify_migration_catalog as verify_m69_catalog,
)

_PREFIX = "resource_control_"


def _require(value):
    if not value:
        raise ValueError("resource_control_predecessor")


def _objects(connection):
    """Reserved C5 names include all relation kinds, function overloads and types."""
    relations = connection.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='aep' AND left(c.relname,%s)=%s ORDER BY c.relname",
        (len(_PREFIX), _PREFIX),
    ).fetchall()
    functions = connection.execute(
        "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
        "WHERE n.nspname='aep' AND left(p.proname,%s)=%s ORDER BY p.proname",
        (len(_PREFIX), _PREFIX),
    ).fetchall()
    types = connection.execute(
        "SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace "
        "WHERE n.nspname='aep' AND (left(t.typname,%s)=%s OR left(t.typname,%s)=%s) "
        "ORDER BY t.typname",
        (len(_PREFIX), _PREFIX, len(_PREFIX) + 1, "_" + _PREFIX),
    ).fetchall()
    return relations, functions, types


def verify_predecessor_catalog(connection, binding):
    """Require exact M69 catalogs and no partial or colliding C5 declarations."""
    verify_m69_catalog(connection, binding)
    _require(_objects(connection) == ([], [], []))


def verify_migration_catalog(connection, binding):
    """Verify unchanged M69 and the complete fixed C5 catalog without DDL."""
    verify_m69_catalog(connection, binding)
    resource.verify_schema(connection, binding["owner_role"], binding["runtime_role"])
    indexes = {
        name
        for constraints in resource.CONSTRAINTS.values()
        for name, definition in constraints.items()
        if definition.startswith(("PRIMARY KEY", "UNIQUE"))
    }
    _require(
        _objects(connection)
        == (
            [(name,) for name in sorted(set(resource.TABLES) | indexes)],
            [(name,) for name in sorted(resource.FUNCTIONS)],
            [(name,) for name in sorted({*resource.TABLES, *("_" + t for t in resource.TABLES)})],
        )
    )
