"""M47 empty installation, atomic rollback and least-privilege grants."""

import importlib

import pytest
from psycopg import sql
from tests.integration.backend.test_agent_drafts import fixture
from tests.integration.migration_support import migration_module

from ai_support.db import application_migrations
from ai_support.db.migration_inventory import application_inventory
from ai_support.resource_reservations.migration import TABLES, migrate_resource_reservations

pytestmark = pytest.mark.local_network


@pytest.mark.parametrize("fault", [False, True])
def test_m47_atomic_empty_migration_and_retry(monkeypatch, record_testsuite_property, fault):
    owner = importlib.import_module("ai_support.db.migrate")
    # Explicit target-table cohort: M1..M47 plus independent session activity M49.
    # It is not a historical complete release or current M61 schema acceptance.
    cohort = tuple(
        unit for unit in application_inventory() if unit.version <= 47 or unit.version == 49
    )
    monkeypatch.setattr(application_migrations, "application_inventory", lambda: cohort)
    # Current HTTPS setup keeps independent session-activity migration 49.
    # This trial qualifies the target-table predecessor, not an old release.
    monkeypatch.setattr(
        migration_module("migrate_resource_reservations"),
        "migrate_resource_reservations",
        lambda *_: None,
    )
    with fixture.DatabaseFixture() as database:
        record_testsuite_property("resource_fixture_directory", str(database.directory))
        record_testsuite_property("resource_database_container", database.container_id)
        for volume in database.volume_ids:
            record_testsuite_property("resource_database_volume", volume)
        before = database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        assert [row[0] for row in before[-2:]] == [46, 49]

        class Fault:
            def __init__(self, db):
                self.db = db

            def execute(self, statement, *args):
                text = (
                    statement.as_string(self.db)
                    if isinstance(statement, sql.Composable)
                    else statement
                )
                if 'INSERT INTO "aep"."application_migrations" (version) VALUES (47)' in text:
                    raise RuntimeError("Declared M47 ledger fault")
                return self.db.execute(statement, *args)

        if fault:
            monkeypatch.setattr(
                migration_module("migrate_resource_reservations"),
                "migrate_resource_reservations",
                lambda db, ledger, runtime: migrate_resource_reservations(
                    Fault(db), ledger, runtime
                ),
            )
            with pytest.raises(RuntimeError, match="Declared M47 ledger fault"):
                owner.migrate(database.migration_urls, database.bindings)
            assert (
                database.observe(
                    "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
                )
                == before
            )
            assert database.observe(
                "SELECT to_regclass('aep.resource_pools'),to_regprocedure('aep.resource_identity(text[])')"
            ) == [(None, None)]
        monkeypatch.setattr(
            migration_module("migrate_resource_reservations"),
            "migrate_resource_reservations",
            migrate_resource_reservations,
        )
        owner.migrate(database.migration_urls, database.bindings)
        installed = database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        assert [row for row in installed if row[0] != 47] == before
        assert sum(row[0] == 47 for row in installed) == 1
        runtime = database.bindings["application"]["runtime_role"]
        for name in TABLES:
            assert database.observe(f"SELECT count(*) FROM aep.{name}") == [(0,)]
            assert database.observe(
                "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=%s::regclass",
                ("aep." + name,),
            ) == [(True, True)]
            assert database.observe(
                "SELECT has_table_privilege(%s,%s,'DELETE'),has_table_privilege(%s,%s,'TRUNCATE')",
                (runtime, "aep." + name, runtime, "aep." + name),
            ) == [(False, False)]
        assert database.observe(
            "SELECT has_column_privilege(%s,'aep.resource_pools','pool_id','UPDATE'),has_column_privilege(%s,'aep.resource_pools','charged','UPDATE'),has_table_privilege(%s,'aep.resource_release_evidence','INSERT')",
            (runtime, runtime, runtime),
        ) == [(True, False, False)]
        definitions = database.observe(
            "SELECT proname,proconfig,has_function_privilege(%s,oid,'EXECUTE') FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname LIKE 'resource_%%' AND prosecdef",
            (runtime,),
        )
        assert len(definitions) == 5
        assert all(
            row[1] == ["search_path=pg_catalog, pg_temp"] and row[2] is False for row in definitions
        )
        owner.migrate(database.migration_urls, database.bindings)
        assert (
            database.observe(
                "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
            )
            == installed
        )
