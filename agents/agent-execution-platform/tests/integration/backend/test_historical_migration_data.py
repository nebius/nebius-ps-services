"""Source/installed ordinary M70/M71 mechanics; no current-original authority."""

import json

import pytest
from psycopg import sql
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase
from tests.integration.backend.test_resource_control_migration import original_database

from ai_support import human_access_catalog
from ai_support.db import current_source_registration as m71
from ai_support.db import current_source_registration_schema as schema71
from ai_support.db import resource_control_migration as m70
from ai_support.db import resource_control_predecessor_schema as schema70
from ai_support.db.application_migrations import migrate_application

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")


def versions(connection):
    return connection.execute(
        "SELECT version FROM aep.application_migrations ORDER BY version"
    ).fetchall()


def test_ordinary_fresh_m71_and_exact_replay_preserve_fixed_catalog():
    with OwnedDatabase() as database:
        binding = database.bindings["application"]
        with database.connect() as connection:
            connection.execute("SET LOCAL search_path=pg_catalog")
            assert versions(connection) == [(v,) for v in range(1, 72)]
            schema71.verify_migration_catalog(connection, binding)
            before = schema71._catalog(connection, binding)
            migrate_application(connection, LEDGER, binding)
            assert versions(connection) == [(v,) for v in range(1, 72)]
            assert schema71._catalog(connection, binding) == before


def test_current_only_catalog_change_cannot_change_historical_m39_or_m70_m71(tmp_path, monkeypatch):
    # Change only the current fixture resource before historical migrations run.
    current = json.loads(human_access_catalog.capture_current_catalog())
    current["fixture_only_current_revision"] = 2
    (tmp_path / "current-human-access.json").write_text(json.dumps(current))
    monkeypatch.setattr(human_access_catalog, "DATA", tmp_path)
    assert (
        json.loads(human_access_catalog.capture_current_catalog())["fixture_only_current_revision"]
        == 2
    )
    database = original_database(maximum=69)
    try:
        binding = database.bindings["application"]
        with database.connect() as connection:
            connection.execute("SET LOCAL search_path=pg_catalog")
            assert versions(connection) == [(v,) for v in range(1, 70)]
            schema70.verify_predecessor_catalog(connection, binding)
            m70.migrate_resource_control(connection, LEDGER, binding["runtime_role"])
            schema70.verify_migration_catalog(connection, binding)
            assert versions(connection) == [(v,) for v in range(1, 71)]
            m71.migrate_current_source(connection, LEDGER, binding["runtime_role"])
            schema71.verify_migration_catalog(connection, binding)
            before = schema71._catalog(connection, binding)
            migrate_application(connection, LEDGER, binding)
            assert schema71._catalog(connection, binding) == before
            assert versions(connection) == [(v,) for v in range(1, 72)]
    finally:
        database.close()
