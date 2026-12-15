"""Exact unnumbered M70+C5 plus ordinary-source v3 catalogs.

The immutable M70 predecessor and source-declared v3 delta were fixed separately
before candidate DDL. This is component verification, not numbered installation
or original enrollment authorization. Historical M69 verifiers remain unchanged.
"""

import hashlib

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json
from ai_support.db.installation_schema import (
    CHECKSUMS,
    PROVENANCE,
    _application_authority,
    _columns,
    _guard,
    _public_excluded,
    _require,
    _runtime_metadata_reads,
    verify_seal,
)

from .enrollment_forward import _binding
from .enrollment_records import require
from .ordinary_source_schema import _catalog

PREDECESSOR_CATALOG_SHA256 = "c9a6bbb9483372568d1b7325941d029ee294bfcca7367ec6e0aa53c43fe6123c"
PREDECESSOR_INSTALLED_CATALOG_SHA256 = (
    "c5f9a065256b6cdf3bd3ba99f2a85f5ec184f82fce1a30cf69add95a95fd42ee"
)
EXPECTED_CATALOG_SHA256 = "1c2a8e373fa5ee5cb9214ae7a66a6977755ce9a7982c003d56227953c349b64e"
INSTALLED_CATALOG_SHA256 = "1eb55fecd6ce26e245100550dbe3cbd544bcfda59f905e3bb347994c07d09379"


def _checked_binding(connection, binding):
    require(
        type(binding) is dict and binding.get("database_name") == "application_db",
        "current_source_binding",
    )
    require(
        binding.get("migration_ledger") == "aep.application_migrations", "current_source_binding"
    )
    require(type(binding.get("runtime_role")) is str, "current_source_binding")
    ledger = sql.Identifier("aep", "application_migrations")
    observed = _binding(connection, ledger, binding["runtime_role"], "application_db")
    require(
        all(binding.get(key) == value for key, value in observed.items()), "current_source_binding"
    )
    require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        == [(version,) for version in range(1, 71)],
        "current_source_predecessor",
    )
    return ledger


def _verify_catalog(connection, binding, expected):
    require(
        expected
        in {
            PREDECESSOR_CATALOG_SHA256,
            PREDECESSOR_INSTALLED_CATALOG_SHA256,
            EXPECTED_CATALOG_SHA256,
            INSTALLED_CATALOG_SHA256,
        },
        "current_source_catalog_unfrozen",
    )
    _checked_binding(connection, binding)
    require(
        connection.info.transaction_status == TransactionStatus.INTRANS, "current_source_catalog"
    )
    require(
        connection.execute("SHOW search_path").fetchone() == ("pg_catalog",),
        "current_source_catalog",
    )
    _application_authority(connection, binding)
    require(
        hashlib.sha256(canonical_json(_catalog(connection, binding))).hexdigest() == expected,
        "current_source_catalog",
    )


def verify_ordinary_source_forward(connection, binding):
    """Verify the complete current component; no installation/original claim."""
    _verify_catalog(connection, binding, EXPECTED_CATALOG_SHA256)


def verify_current_schema(connection, binding, projection):
    """Preserved M70/20 originals plus the fixed unnumbered postcatalog."""
    owner, runtime = binding["owner_role"], binding["runtime_role"]
    origin = projection["origin"]
    _require(type(origin["target_version"]) is int and origin["target_version"] == 70)
    _require(
        type(origin["postconditions_version"]) is int and origin["postconditions_version"] == 20
    )
    _require(
        type(projection["units"]) is list
        and len(projection["units"]) == 70
        and all(type(unit["version"]) is int for unit in projection["units"])
        and [unit["version"] for unit in projection["units"]] == list(range(1, 71))
    )
    _application_authority(connection, binding)
    # Observation uses a fresh connection too; retain the Case verifier's fixed
    # catalog resolution without changing catalog contents or replaying DDL.
    connection.execute("SET LOCAL search_path=pg_catalog")
    _verify_catalog(connection, binding, INSTALLED_CATALOG_SHA256)
    ledger_name = binding["migration_ledger"].split(".")[-1]
    for name in (ledger_name, CHECKSUMS, PROVENANCE, "local_platforms", "local_journal_pins"):
        _require(
            connection.execute(
                "SELECT c.relkind,c.relpersistence FROM pg_class c JOIN pg_namespace n "
                "ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relname=%s",
                (name,),
            ).fetchone()
            == ("r", "p")
        )
    _require(
        _columns(connection, ledger_name)
        == [
            ("version", "int4", True),
            ("applied_at", "timestamptz", True),
        ]
    )
    _require(
        _columns(connection, CHECKSUMS)
        == [
            ("version", "int4", True),
            ("checksum", "text", True),
        ]
    )
    _require(
        connection.execute(
            "SELECT pg_get_constraintdef(oid,false),convalidated,conenforced FROM pg_constraint "
            "WHERE conrelid='aep.application_migration_checksums'::regclass "
            "AND conname='application_migration_checksums_version_check'"
        ).fetchall()
        == [("CHECK (((version >= 1) AND (version <= 70)))", True, True)]
    )
    _require(
        _columns(connection, PROVENANCE)
        == [
            ("singleton", "bool", True),
            ("origin", "jsonb", True),
        ]
    )
    _require(
        _columns(connection, "local_platforms")
        == [
            ("deployment_id", "text", True),
            ("environment_id", "text", True),
            ("recovery_generation", "text", True),
            ("completed_enrollment", "bool", True),
            ("epoch", "int8", True),
            ("sequence", "int8", True),
            ("head_sha256", "text", True),
            ("original_installation", "jsonb", False),
            ("mutation_seal", "jsonb", False),
        ]
    )
    _require(
        _columns(connection, "local_journal_pins")
        == [
            ("deployment_id", "text", True),
            ("environment_id", "text", True),
            ("recovery_generation", "text", True),
            ("record", "jsonb", True),
        ]
    )
    for name, columns in (
        (ledger_name, {"version"}),
        (CHECKSUMS, {"version", "checksum"}),
        (PROVENANCE, {"singleton", "origin"}),
    ):
        _runtime_metadata_reads(connection, runtime, name, columns)
        _public_excluded(connection, name)
    _require(
        connection.execute(
            "SELECT has_table_privilege(%s,'aep.local_platforms','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN'),"
            "has_column_privilege(%s,'aep.local_platforms','original_installation','SELECT'),"
            "has_column_privilege(%s,'aep.local_platforms','original_installation','SELECT WITH GRANT OPTION'),"
            "has_column_privilege(%s,'aep.local_platforms','original_installation','INSERT,UPDATE,REFERENCES')",
            (runtime, runtime, runtime, runtime),
        ).fetchone()
        == (False, True, False, False)
    )
    _public_excluded(connection, "local_platforms")
    ledger = sql.Identifier("aep", ledger_name)
    _require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        == [(unit["version"],) for unit in projection["units"]]
    )
    _require(
        connection.execute(
            "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
        ).fetchall()
        == [(unit["version"], unit["checksum"]) for unit in projection["units"]]
    )
    _require(
        connection.execute("SELECT singleton,origin FROM aep.application_schema_origin").fetchall()
        == [(True, projection["origin"])]
    )
    # tgtype bits: ROW=1, BEFORE=2, INSERT=4, DELETE=8, UPDATE=16, TRUNCATE=32.
    _guard(
        connection, "local_platforms", "original_installation", "local_original_guard", 31, owner
    )
    _guard(
        connection, "local_journal_pins", "original_installation", "local_original_guard", 7, owner
    )
    for name in (CHECKSUMS, PROVENANCE):
        _guard(connection, name, "immutable_schema_origin", "immutable_schema_origin", 62, owner)
    verify_seal(connection, owner, runtime)
