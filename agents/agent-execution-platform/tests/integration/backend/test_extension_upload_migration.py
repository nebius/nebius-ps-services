"""M46 atomic installation, retry and least-privilege accounting boundaries."""

import importlib

import pytest
from psycopg import sql
from tests.integration.backend.test_agent_drafts import fixture
from tests.integration.migration_support import migration_module

from ai_support.extensions.upload_migration import migrate_extension_uploads

pytestmark = pytest.mark.local_network


@pytest.fixture
def database(monkeypatch, record_testsuite_property):
    monkeypatch.setattr(
        migration_module("migrate_agent_tool_setup"), "migrate_agent_tool_setup", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_task_graphs"), "migrate_task_graphs", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_model_catalog_checks"),
        "migrate_model_catalog_checks",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_original_database"), "migrate_original_database", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_retained_workspace_lifecycle"),
        "migrate_retained_workspace_lifecycle",
        lambda *_: None,
    )
    # Current HTTPS setup keeps independent session-activity migration 49.
    # This trial qualifies the target-table predecessor, not an old release.
    # M54 installation and M55 qualification consume M46 tables and have their
    # own migration trials; neither can run while this fixture omits those tables.
    monkeypatch.setattr(
        migration_module("migrate_extension_installations"),
        "migrate_extension_installations",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_extension_qualification"),
        "migrate_extension_qualification",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_extension_uploads"), "migrate_extension_uploads", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_resource_reservations"),
        "migrate_resource_reservations",
        lambda *_: None,
    )
    with fixture.DatabaseFixture() as result:
        record_testsuite_property("extension_fixture_directory", str(result.directory))
        record_testsuite_property("extension_database_container", result.container_id)
        for volume in result.volume_ids:
            record_testsuite_property("extension_database_volume", volume)
        yield result


@pytest.mark.parametrize("fault", [False, True])
def test_m46_atomic_migration_and_idempotent_retry(database, monkeypatch, fault):
    owner = importlib.import_module("ai_support.db.migrate")
    before = database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert [row[0] for row in before[-2:]] == [45, 49]
    assert database.observe("SELECT to_regclass('aep.extension_uploads')") == [(None,)]

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations" (version) VALUES (46)' in text:
                raise RuntimeError("Declared M46 ledger fault")
            return self.db.execute(statement, *args)

    if fault:
        monkeypatch.setattr(
            migration_module("migrate_extension_uploads"),
            "migrate_extension_uploads",
            lambda db, ledger, runtime: migrate_extension_uploads(Fault(db), ledger, runtime),
        )
        with pytest.raises(RuntimeError, match="Declared M46 ledger fault"):
            owner.migrate(database.migration_urls, database.bindings)
        assert (
            database.observe(
                "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
            )
            == before
        )
        assert database.observe(
            "SELECT to_regclass('aep.extension_uploads'),to_regprocedure('aep.extension_quarantine_account()')"
        ) == [(None, None)]
    monkeypatch.setattr(
        migration_module("migrate_extension_uploads"),
        "migrate_extension_uploads",
        migrate_extension_uploads,
    )
    owner.migrate(database.migration_urls, database.bindings)
    installed = database.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert [row for row in installed if row[0] != 46] == before
    assert sum(row[0] == 46 for row in installed) == 1
    tables = database.observe(
        "SELECT oid,relname,relrowsecurity,relforcerowsecurity FROM pg_class "
        "WHERE relnamespace='aep'::regnamespace AND relname IN "
        "('extension_quarantine_pool','extension_uploads','extension_upload_attempts') ORDER BY relname"
    )
    assert len(tables) == 3 and all(row[2:] == (True, True) for row in tables)
    runtime = database.bindings["application"]["runtime_role"]
    assert database.observe(
        "SELECT has_column_privilege(%s,'aep.extension_quarantine_pool','singleton','UPDATE'), "
        "has_column_privilege(%s,'aep.extension_quarantine_pool','bytes','UPDATE'), "
        "has_column_privilege(%s,'aep.extension_quarantine_pool','configuration','UPDATE')",
        (runtime, runtime, runtime),
    ) == [(True, False, False)]
    owner.migrate(database.migration_urls, database.bindings)
    assert (
        database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        == installed
    )
