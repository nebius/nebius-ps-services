"""M71/v21 SQL mechanics with explicit synthetic provenance and original-owner seams.

Source checksums and all database verification are real. Release identifiers and
Python original authentication are synthetic; this fixture grants no genuine
enrollment, issuer, or installed-package qualification.
"""

import hashlib
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from threading import Event
from time import monotonic
from types import SimpleNamespace

import psycopg
from tests.fixtures import installation_schema_m71 as installation_schema
from tests.fixtures.installation_schema_m71 import synthetic_projection
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.contracts import canonical_json
from ai_support.db.migration_inventory import application_inventory
from ai_support.deployment_control import c10_source_guard as guard


def projection():
    """Freeze the full current source-backed checksum set before database setup."""
    result = synthetic_projection({})
    assert (result["origin"]["target_version"], result["origin"]["postconditions_version"]) == (
        71,
        21,
    )
    units = application_inventory()[:71]
    assert [unit.version for unit in units] == list(range(1, 72))
    originals, rows = {}, []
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
def current_database():
    selected = projection()
    with OwnedDatabase(migrate_schemas=False) as database:
        with database.connect() as connection:
            installation_schema.lock_schema(connection)
            installation_schema.create_schema(
                connection, database.bindings["application"], selected
            )
            installation_schema.verify_schema(
                connection, database.bindings["application"], selected
            )
        yield database, selected


def mechanics_owner(monkeypatch, database, connection, selected):
    """Synthetic auth plus the complete historical M71 verifier; no predicate stub."""
    payload = {
        "binding": database.bindings["application"],
        "schema": selected,
        "origin": {"identity": {"deployment_id": "deployment", "environment_id": "environment"}},
    }
    owner = SimpleNamespace(
        _opened_connection=connection,
        _current_source_connection=connection,
        _current_source_lease=None,
        _cancel=Event(),
        _stop=Event(),
        _end=monotonic() + 60,
        _expires=datetime.now(UTC) + timedelta(seconds=60),
        _lineage=SimpleNamespace(
            payload_raw=canonical_json(payload),
            originals=SimpleNamespace(profile=SimpleNamespace(domain="application_db")),
        ),
    )

    def local():
        if owner._cancel.is_set() or owner._stop.is_set():
            raise RuntimeError("cancelled fixture")
        assert monotonic() < owner._end and datetime.now(UTC) < owner._expires

    owner._local = local
    monkeypatch.setattr(guard, "_original_owner", lambda actual: actual._local())
    monkeypatch.setattr(guard, "validate_payload", lambda value: value)
    # Explicit historical component selection; never current M72 qualification.
    monkeypatch.setattr(guard, "verify_schema", installation_schema.verify_schema)
    return owner


@contextmanager
def source_lease(monkeypatch, database, selected):
    with psycopg.connect(database.migration_urls["application_db"]) as connection:
        try:
            connection.execute("SELECT 1")
            owner = mechanics_owner(monkeypatch, database, connection, selected)
            yield connection, owner, guard._enter_current(owner)
        finally:
            if not connection.closed:
                connection.rollback()
