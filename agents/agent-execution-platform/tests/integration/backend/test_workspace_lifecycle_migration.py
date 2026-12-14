"""M44 upgrade rejects unknown lifecycle predecessors and rolls back all DDL."""

import importlib

import pytest
from psycopg import sql
from tests.integration.backend import test_workspace_lifecycle as lifecycle
from tests.integration.migration_support import migration_module

from ai_support.cloud_workspaces.lifecycle_migration import migrate_workspace_lifecycle

pytestmark = pytest.mark.local_network
workspace_protocol = lifecycle.workspace_protocol
protocol = lifecycle.protocol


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
    with lifecycle.workspace_tests.fixture.DatabaseFixture() as result:
        yield result


def snapshot(database):
    return {
        "heads": database.observe(
            "SELECT row_to_json(r) FROM aep.cloud_workspaces r ORDER BY row_to_json(r)::text"
        ),
        "selection": database.observe(
            "SELECT row_to_json(r) FROM aep.workspace_capability_selections r ORDER BY row_to_json(r)::text"
        ),
        "ledger": database.observe(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ),
        "rls": database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.cloud_workspaces'::regclass"
        ),
    }


@pytest.mark.parametrize("fault", [False, True])
def test_populated_upgrade_preserves_metadata_and_failed_ddl_rolls_back(
    protocol, database, monkeypatch, fault
):
    lifecycle.create(protocol)
    owner = importlib.import_module("ai_support.db.migrate")
    before = snapshot(database)
    assert before["ledger"][-2:] == [(43,), (49,)]

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations"(version) VALUES(44)' in text:
                raise RuntimeError("Declared migration44 fault")
            return self.db.execute(statement, *args)

    if fault:
        monkeypatch.setattr(
            migration_module("migrate_workspace_lifecycle"),
            "migrate_workspace_lifecycle",
            lambda db, ledger, runtime: migrate_workspace_lifecycle(Fault(db), ledger, runtime),
        )
        with pytest.raises(RuntimeError, match="Declared migration44 fault"):
            owner.migrate(database.migration_urls, database.bindings)
        assert snapshot(database) == before
        assert database.observe("SELECT to_regclass('aep.workspace_suspensions')") == [(None,)]
    monkeypatch.setattr(
        migration_module("migrate_workspace_lifecycle"),
        "migrate_workspace_lifecycle",
        migrate_workspace_lifecycle,
    )
    owner.migrate(database.migration_urls, database.bindings)
    owner.migrate(database.migration_urls, database.bindings)
    after = snapshot(database)
    assert after["ledger"] == sorted([*before["ledger"], (44,)])
    assert {key: value for key, value in after.items() if key != "ledger"} == {
        key: value for key, value in before.items() if key != "ledger"
    }


def test_unrecognized_predecessor_fails_closed_in_other_tenant(protocol, database, monkeypatch):
    lifecycle.create(protocol)
    with database.connect() as db:
        lifecycle.runtime_scope(db, protocol)
        db.execute("ALTER TABLE aep.cloud_workspaces DISABLE TRIGGER workspace_only_head")
        db.execute(
            "UPDATE aep.cloud_workspaces SET record=jsonb_set(record,'{state}','\"archived\"'::jsonb) WHERE tenant_id=%s",
            (protocol.tenant,),
        )
        db.execute("ALTER TABLE aep.cloud_workspaces ENABLE TRIGGER workspace_only_head")
    before = snapshot(database)
    owner = importlib.import_module("ai_support.db.migrate")
    monkeypatch.setattr(
        migration_module("migrate_workspace_lifecycle"),
        "migrate_workspace_lifecycle",
        migrate_workspace_lifecycle,
    )
    with pytest.raises(ValueError, match="unrecognized lifecycle"):
        owner.migrate(database.migration_urls, database.bindings)
    assert snapshot(database) == before
    assert database.observe("SELECT to_regclass('aep.workspace_suspensions')") == [(None,)]
