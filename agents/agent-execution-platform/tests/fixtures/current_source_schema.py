"""Explicit unnumbered M70 source-component fixtures, never original authority."""

import hashlib
from contextlib import contextmanager
from importlib.resources import files

from tests.fixtures import installation_schema_m71 as installation_schema
from tests.fixtures.installation_schema_m71 import synthetic_projection
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.contracts import canonical_json
from ai_support.db.migration_inventory import application_inventory
from ai_support.domain_budgets import current_source_migration, current_source_schema


def projection():
    """Complete current fixture origin and real source-closure unit checksums."""
    result = synthetic_projection({})
    assert (result["origin"]["target_version"], result["origin"]["postconditions_version"]) == (
        70,
        20,
    )
    units = application_inventory()
    assert [unit.version for unit in units] == list(range(1, 71))
    originals = {}
    rows = []
    for unit in units:
        for path in unit.source_paths:
            if path not in originals:
                raw = files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
                originals[path] = {
                    "path": path,
                    "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                }
        document = {
            "version": unit.version,
            "entrypoint": unit.entrypoint,
            "inputs": [originals[path] for path in unit.source_paths],
        }
        rows.append(
            {
                "version": unit.version,
                "checksum": hashlib.sha256(canonical_json(document)).hexdigest(),
            }
        )
    result["units"] = rows
    result["origin"]["migration_manifest_sha256"] = hashlib.sha256(
        canonical_json({"fixture_sources": originals, "units": rows})
    ).hexdigest()
    return result


@contextmanager
def predecessor(*, installed=False):
    original = projection() if installed else None
    with OwnedDatabase(migrate_schemas=not installed) as database:
        if installed:
            with database.connect() as connection:
                installation_schema.lock_schema(connection)
                installation_schema.create_schema(
                    connection, database.bindings["application"], original
                )
                installation_schema.verify_schema(
                    connection, database.bindings["application"], original
                )
        yield database, original


@contextmanager
def current(*, installed=False):
    """Fixture setup is separate from current reader/issuer qualification."""
    with predecessor(installed=installed) as (database, original):
        with database.connect() as connection:
            binding = database.bindings["application"]
            current_source_migration.apply_ordinary_source_forward(
                connection, binding, installation_projection=original
            )
            if original is None:
                current_source_schema.verify_ordinary_source_forward(connection, binding)
            else:
                current_source_schema.verify_current_schema(connection, binding, original)
        yield database, original
