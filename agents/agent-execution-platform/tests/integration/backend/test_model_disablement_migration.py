"""Populated M39 to M40 upgrade and atomic DDL rollback using the real owner."""

import importlib

import pytest
from psycopg import sql
from tests.integration.backend import test_model_qualification as operations
from tests.integration.backend import test_project_model_configurations as drafts
from tests.integration.migration_support import migration_module

from ai_support.model_configurations.disablement_migration import migrate_model_disablement

pytestmark = pytest.mark.local_network
protocol = drafts.protocol


@pytest.fixture
def database(monkeypatch):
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
    monkeypatch.setattr(
        migration_module("migrate_resource_reservations"),
        "migrate_resource_reservations",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_disablement"), "migrate_model_disablement", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_native_profile_disablement"),
        "migrate_native_profile_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_connection_disconnection"),
        "migrate_connection_disconnection",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_connection_disablement"),
        "migrate_model_connection_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_workspace_lifecycle"),
        "migrate_workspace_lifecycle",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_case_cancellation"), "migrate_case_cancellation", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_extension_uploads"), "migrate_extension_uploads", lambda *_: None
    )
    with drafts.fixture.DatabaseFixture() as database:
        yield database


def snapshot(database, protocol):
    result = {
        table: database.observe(
            "SELECT row_to_json(r) FROM aep."
            + table
            + " r WHERE tenant_id=%s ORDER BY row_to_json(r)::text",
            (protocol.tenant,),
        )
        for table in (
            "project_model_configurations",
            "project_model_revisions",
            "project_model_operations",
            "model_connections",
        )
    }
    result["ledger"] = database.observe(
        "SELECT version FROM aep.application_migrations ORDER BY version"
    )
    result["constraints"] = database.observe(
        "SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='aep.project_model_operations'::regclass ORDER BY conname"
    )
    return result


@pytest.mark.parametrize("fault", [False, True])
def test_populated_upgrade_preserves_exact_history_and_rolls_back_ddl(
    protocol, database, monkeypatch, fault
):
    owner = importlib.import_module("ai_support.db.migrate")
    record = drafts.create(protocol).json()
    for kind in ("validate", "probe"):
        assert operations.post(protocol, record, kind).status_code == 202
    before = snapshot(database, protocol)
    assert before["ledger"][-2:] == [(39,), (49,)]

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations"(version) VALUES(40)' in text:
                raise RuntimeError("Declared migration40 failure before ledger")
            return self.db.execute(statement, *args)

    if fault:
        monkeypatch.setattr(
            migration_module("migrate_model_disablement"),
            "migrate_model_disablement",
            lambda db, ledger, runtime: migrate_model_disablement(Fault(db), ledger, runtime),
        )
        with pytest.raises(RuntimeError, match="Declared migration40 failure"):
            owner.migrate(database.migration_urls, database.bindings)
        assert snapshot(database, protocol) == before
        assert database.observe("SELECT to_regclass('aep.project_model_disablement_audit')") == [
            (None,)
        ]
        assert database.observe("SELECT to_regprocedure('aep.complete_model_disablement()')") == [
            (None,)
        ]
    monkeypatch.setattr(
        migration_module("migrate_model_disablement"),
        "migrate_model_disablement",
        migrate_model_disablement,
    )
    owner.migrate(database.migration_urls, database.bindings)
    owner.migrate(database.migration_urls, database.bindings)
    after = snapshot(database, protocol)
    assert after["ledger"] == sorted([*before["ledger"], (40,)])
    assert {k: v for k, v in after.items() if k not in ("ledger", "constraints")} == {
        k: v for k, v in before.items() if k not in ("ledger", "constraints")
    }
    assert operations.post(protocol, record, "disable").status_code == 202
