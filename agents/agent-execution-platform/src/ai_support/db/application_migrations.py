"""Application sequence shared by checked database workflow owners."""

from importlib import import_module
from importlib.resources import files

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.db.historical_migration_data import (
    HISTORICAL_PERMISSION_BYTES,
    HISTORICAL_PERMISSION_RESOURCE,
    verify_historical_permission_input,
)
from ai_support.db.migration_inventory import application_inventory


def _require(value):
    if not value:
        raise ValueError("Application migration prefix or binding rejected")


def migrate_application(connection, ledger, binding):
    """Context-free historical M1-M71 only; never dispatch Archive installation."""
    try:
        with files("ai_support").joinpath(HISTORICAL_PERMISSION_RESOURCE).open("rb") as stream:
            raw = stream.read(HISTORICAL_PERMISSION_BYTES + 1)
    except OSError:
        raise ValueError("historical_permission_input") from None
    verify_historical_permission_input(raw)
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _require(binding["database_name"] == "application_db")
    _require(ledger == sql.Identifier("aep", binding["migration_ledger"].split(".")[-1]))
    _require(
        connection.execute("SELECT current_user,session_user,current_database()").fetchone()
        == (binding["owner_role"], binding["migration_role"], "application_db")
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
        ).fetchone()
        == (binding["owner_role"],)
    )
    connection.execute("SET LOCAL search_path=pg_catalog")
    inventory = application_inventory()[:71]
    _require(len(inventory) == 71 and [unit.version for unit in inventory] == list(range(1, 72)))
    select = sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    versions = connection.execute(select).fetchall()
    expected = [(unit.version,) for unit in inventory]
    _require(len(versions) <= len(expected) and versions == expected[: len(versions)])
    for unit in inventory[len(versions) :]:
        module, function = unit.entrypoint.split(":")
        getattr(import_module(module), function)(connection, ledger, binding["runtime_role"])
        _require(connection.execute(select).fetchall() == expected[: unit.version])
    # This authority ceiling is independent of the current installation target.
    from ai_support.db.current_source_registration_schema import verify_migration_catalog

    verify_migration_catalog(connection, binding)
