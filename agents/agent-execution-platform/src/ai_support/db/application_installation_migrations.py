"""Fixed fresh M72 bridge; context is checked data, never dispatch authority."""

import hashlib
from importlib.resources import files

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.cloud_workspaces.archive_lifecycle_migration import migrate_archive
from ai_support.contracts import canonical_json
from ai_support.db.application_installation_context import _ApplicationInstallationContext
from ai_support.db.application_migrations import migrate_application
from ai_support.db.migration_inventory import application_inventory
from ai_support.db.workspace_archive_registration_schema import _fixed_inventory


def _require(condition):
    if not condition:
        raise ValueError("application_installation_migrations")


def _validate_inputs(payload, application_context):
    """Authenticate exact current data and packaged unit bytes before any DDL."""
    _require(type(application_context) is _ApplicationInstallationContext)
    application_context.values(payload)
    projection = payload["schema"]
    origin = projection["origin"]
    _require(type(origin["target_version"]) is int and origin["target_version"] == 72)
    _require(
        type(origin["postconditions_version"]) is int and origin["postconditions_version"] == 22
    )
    units = _fixed_inventory()
    current = application_inventory()
    _require(len(current) == 72)
    _require(
        tuple(
            {
                "version": unit.version,
                "entrypoint": unit.entrypoint,
                "source_paths": list(unit.source_paths),
            }
            for unit in current
        )
        == units
    )
    expected = []
    for unit in units:
        inputs = []
        for path in unit["source_paths"]:
            raw = files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
            inputs.append(
                {"path": path, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            )
        checksum = hashlib.sha256(
            canonical_json(
                {"version": unit["version"], "entrypoint": unit["entrypoint"], "inputs": inputs}
            )
        ).hexdigest()
        expected.append({"version": unit["version"], "checksum": checksum})
    _require(projection["units"] == expected)


def migrate_fresh_application(connection, ledger, payload, application_context):
    """Only empty fresh input or exact installed replay; never a partial upgrade."""
    _validate_inputs(payload, application_context)
    binding = payload["binding"]
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _require(binding["database_name"] == "application_db")
    _require(ledger == sql.Identifier("aep", "application_migrations"))
    _require(binding["migration_ledger"] == "aep.application_migrations")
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
    select = sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    versions = connection.execute(select).fetchall()
    if versions == [(version,) for version in range(1, 73)]:
        from ai_support.db.installation_schema import verify_schema

        verify_schema(connection, binding, payload["schema"])
        return
    _require(versions == [])
    migrate_application(connection, ledger, binding)
    _require(connection.execute(select).fetchall() == [(version,) for version in range(1, 72)])
    # The historical dispatcher has verified the complete ordinary M71 catalog.
    # Archive owns its fixed locks, post-wait predecessor checks and M72 catalog.
    migrate_archive(connection, ledger, binding["runtime_role"])
    _require(connection.execute(select).fetchall() == [(version,) for version in range(1, 73)])
