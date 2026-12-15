"""Knowledge/Memory sequence shared by checked database workflow owners."""

from importlib import import_module

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.db.migration_inventory import domain_inventory


def _require(value):
    if not value:
        raise ValueError("Domain migration prefix or binding rejected")


def migrate_domain(connection, ledger, binding):
    """Apply only the missing suffix, then verify the fixed current catalog."""
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _require(binding["database_name"] in ("knowledge_db", "memory_db"))
    _require(ledger == sql.Identifier("aep", binding["migration_ledger"].split(".")[-1]))
    _require(
        connection.execute("SELECT current_user,session_user,current_database()").fetchone()
        == (binding["owner_role"], binding["migration_role"], binding["database_name"])
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
        ).fetchone()
        == (binding["owner_role"],)
    )
    connection.execute("SET LOCAL search_path=pg_catalog")
    inventory = domain_inventory(binding["database_name"])
    select = sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    versions = connection.execute(select).fetchall()
    expected = [(unit.version,) for unit in inventory]
    _require(len(versions) <= len(expected) and versions == expected[: len(versions)])
    for unit in inventory[len(versions) :]:
        module, function = unit.entrypoint.split(":")
        getattr(import_module(module), function)(connection, ledger, binding["runtime_role"])
        _require(connection.execute(select).fetchall() == expected[: unit.version])
    from ai_support.domain_budgets.enrollment_predecessor_schema import verify_migration_catalog

    verify_migration_catalog(connection, binding)
