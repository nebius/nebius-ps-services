"""M43 validates hidden project predecessors and restores forced-RLS on rollback."""

import importlib

import pytest
from psycopg import sql
from tests.integration.backend import test_model_connection_disablement as disablement
from tests.integration.migration_support import migration_module

from ai_support.model_connections.disablement_migration import migrate_model_connection_disablement

pytestmark = pytest.mark.local_network
protocol = disablement.protocol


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
    with disablement.drafts.fixture.DatabaseFixture() as result:
        yield result


def snapshot(database):
    return {
        "heads": database.observe(
            "SELECT row_to_json(r) FROM aep.model_connections r ORDER BY row_to_json(r)::text"
        ),
        "revisions": database.observe(
            "SELECT row_to_json(r) FROM aep.model_connection_revisions r ORDER BY row_to_json(r)::text"
        ),
        "credentials": database.observe(
            "SELECT row_to_json(r) FROM aep.model_credentials r ORDER BY row_to_json(r)::text"
        ),
        "ledger": database.observe(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ),
        "rls": database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.model_connections'::regclass"
        ),
    }


@pytest.mark.parametrize("fault", [False, True])
def test_populated_upgrade_and_ddl_failure_preserve_history(protocol, database, monkeypatch, fault):
    owner = importlib.import_module("ai_support.db.migrate")
    record = disablement.create(protocol)
    before = snapshot(database)
    assert before["ledger"][-2:] == [(42,), (49,)]

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations"(version) VALUES(43)' in text:
                raise RuntimeError("Declared migration43 fault")
            return self.db.execute(statement, *args)

    if fault:
        monkeypatch.setattr(
            migration_module("migrate_model_connection_disablement"),
            "migrate_model_connection_disablement",
            lambda db, ledger, runtime: migrate_model_connection_disablement(
                Fault(db), ledger, runtime
            ),
        )
        with pytest.raises(RuntimeError, match="Declared migration43 fault"):
            owner.migrate(database.migration_urls, database.bindings)
        assert snapshot(database) == before
        assert database.observe(
            "SELECT to_regclass('aep.project_model_connection_disablements')"
        ) == [(None,)]
    monkeypatch.setattr(
        migration_module("migrate_model_connection_disablement"),
        "migrate_model_connection_disablement",
        migrate_model_connection_disablement,
    )
    owner.migrate(database.migration_urls, database.bindings)
    owner.migrate(database.migration_urls, database.bindings)
    after = snapshot(database)
    assert after["ledger"] == sorted([*before["ledger"], (43,)])
    assert {k: v for k, v in after.items() if k != "ledger"} == {
        k: v for k, v in before.items() if k != "ledger"
    }
    assert disablement.disable(protocol, record).status_code == 202


@pytest.mark.parametrize(
    "statement",
    [
        "state='active',active_revision=revision",
        "credential_generation=1",
        "state='reconciliation_required'",
    ],
)
def test_hidden_unsupported_predecessor_rolls_back_entire_upgrade(
    protocol, database, monkeypatch, statement
):
    owner = importlib.import_module("ai_support.db.migrate")
    disablement.create(protocol)
    with database.connect() as db:
        disablement.scoped(db, protocol)
        db.execute(
            "UPDATE aep.model_connections SET " + statement + " WHERE application_project_id=%s",
            (protocol.project,),
        )
    before = snapshot(database)
    monkeypatch.setattr(
        migration_module("migrate_model_connection_disablement"),
        "migrate_model_connection_disablement",
        migrate_model_connection_disablement,
    )
    with pytest.raises(ValueError, match="not a proven never-active draft"):
        owner.migrate(database.migration_urls, database.bindings)
    assert snapshot(database) == before
    assert database.observe("SELECT to_regclass('aep.project_model_connection_disablements')") == [
        (None,)
    ]
