"""M72 complete-catalog verification against the immutable M71 source digest.

Installed original authentication belongs to the installation owner. This module
checks its actual stored source/checksum binding, never caller-supplied authority.
"""

import hashlib
from importlib.resources import files

from psycopg import sql

from ai_support.cloud_workspaces.archive_lifecycle_schema import predecessor_projection
from ai_support.contracts import canonical_json, strict_json
from ai_support.db import current_source_registration_schema as predecessor
from ai_support.domain_budgets.enrollment_forward import _binding

ENTRYPOINT = "ai_support.cloud_workspaces.archive_lifecycle_migration:migrate_archive"
CORE_SOURCES = frozenset(
    {
        "ai_support/cloud_workspaces/archive_lifecycle_migration.py",
        "ai_support/cloud_workspaces/archive_lifecycle_schema.py",
        "ai_support/db/workspace_archive_registration_schema.py",
    }
)
PREDECESSOR_UNITS_SHA256 = "1fc90f9422a947c82eff5bd13951fd4bfed4c52d8816320a766708cd3d9b8cc9"
ARCHIVE_UNIT_SHA256 = "4c69b4b0bc484856ca52b98538533c4f1993c7079f5578e4405a5030b34d0981"


def _require(value):
    if not value:
        raise ValueError("workspace_archive_registration")


def _checked_binding(connection, binding, maximum):
    _require(type(binding) is dict and binding.get("database_name") == "application_db")
    _require(binding.get("migration_ledger") == "aep.application_migrations")
    ledger = sql.Identifier("aep", "application_migrations")
    observed = _binding(connection, ledger, binding["runtime_role"], "application_db")
    _require(all(binding.get(key) == value for key, value in observed.items()))
    _require(connection.execute("SHOW search_path").fetchone() == ("pg_catalog",))
    _require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        == [(version,) for version in range(1, maximum + 1)]
    )


def _digest(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def _fixed_inventory():
    """Authenticate only M1..72 metadata from the packaged inventory.

    Later inventory entries carry no authority here. These source-selected
    metadata digests exclude source byte hashes, avoiding a self-hash cycle;
    verify_installed_catalog still checks every actual packaged source byte.
    """
    value = strict_json(
        files("ai_support").joinpath("data/application-migrations.json").read_bytes(),
        max_bytes=64 * 1024,
    )
    _require(
        type(value) is dict
        and set(value) == {"format", "domain", "target_version", "units"}
        and value["format"] == "aep.application-migration-inventory.v1"
        and value["domain"] == "application_db"
        and type(value["target_version"]) is int
        and value["target_version"] >= 72
        and type(value["units"]) is list
        and len(value["units"]) == value["target_version"]
    )
    units = value["units"][:72]
    _require(
        all(
            type(unit) is dict and type(unit.get("version")) is int and unit["version"] == version
            for version, unit in enumerate(units, 1)
        )
    )
    _require(_digest(units[:71]) == PREDECESSOR_UNITS_SHA256)
    _require(_digest(units[71]) == ARCHIVE_UNIT_SHA256)
    return tuple(units)


def verify_predecessor_catalog(connection, binding):
    """Only ordinary M71, including all unknown-object refusal, is an upgrade input."""
    _checked_binding(connection, binding, 71)
    _require(
        _digest(predecessor._catalog(connection, binding)) == predecessor.ORDINARY_CATALOG_SHA256
    )


def _ordinary(connection, binding, maximum):
    _checked_binding(connection, binding, maximum)
    catalog = predecessor_projection(predecessor._catalog(connection, binding))
    _require(_digest(catalog) == predecessor.ORDINARY_CATALOG_SHA256)


def verify_component_catalog(connection, binding):
    """Authenticate the entire result before appending M72 to the ledger."""
    _ordinary(connection, binding, 71)


def verify_migration_catalog(connection, binding):
    """Replay is verification only, including installed source binding when present."""
    if connection.execute(
        "SELECT to_regclass('aep.application_migration_checksums')"
    ).fetchone() != (None,):
        verify_installed_catalog(connection, binding)
    else:
        _ordinary(connection, binding, 72)


def verify_installed_catalog(connection, binding):
    """Verify actual M72 source checksums before reversing the exact installed delta.

    The current installation owner must additionally authenticate its original
    provenance. Deliberately refuses until the registry adopts this exact unit.
    """
    _checked_binding(connection, binding, 72)
    units = _fixed_inventory()
    expected = []
    for unit in units:
        inputs = []
        for path in unit["source_paths"]:
            raw = files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
            inputs.append(
                {"path": path, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            )
        expected.append(
            (
                unit["version"],
                _digest(
                    {"version": unit["version"], "entrypoint": unit["entrypoint"], "inputs": inputs}
                ),
            )
        )
    _require(
        connection.execute(
            "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
        ).fetchall()
        == expected
    )
    origins = connection.execute(
        "SELECT singleton,origin FROM aep.application_schema_origin"
    ).fetchall()
    _require(len(origins) == 1 and origins[0][0] is True and type(origins[0][1]) is dict)
    origin = origins[0][1]
    _require(type(origin.get("target_version")) is int and origin["target_version"] == 72)
    _require(
        type(origin.get("postconditions_version")) is int and origin["postconditions_version"] == 22
    )
    catalog = predecessor_projection(predecessor._catalog(connection, binding))
    table = catalog["tables"]["aep.application_migration_checksums"]
    rows = []
    changed = False
    for row in table["constraints"]:
        if row[0] == "application_migration_checksums_version_check":
            _require(
                not changed and row[1:3] == ("c", "CHECK (((version >= 1) AND (version <= 72)))")
            )
            row = (*row[:2], "CHECK (((version >= 1) AND (version <= 71)))", *row[3:])
            changed = True
        rows.append(row)
    _require(changed)
    table["constraints"] = rows
    _require(_digest(catalog) == predecessor.INSTALLED_CATALOG_SHA256)
