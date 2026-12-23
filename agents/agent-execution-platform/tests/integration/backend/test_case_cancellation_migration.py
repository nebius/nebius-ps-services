"""M45 upgrades Case-owned fences only and rolls back unknown predecessors."""

import importlib

import pytest
from psycopg import sql
from tests.integration.backend import test_case_cancellation as cancellation
from tests.integration.migration_support import migration_module

from ai_support.cases.cancellation_migration import migrate_case_cancellation

pytestmark = pytest.mark.local_network
connection_protocol = cancellation.connection_protocol
protocol = cancellation.protocol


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
        migration_module("migrate_case_cancellation"), "migrate_case_cancellation", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_extension_uploads"), "migrate_extension_uploads", lambda *_: None
    )
    with cancellation.intake.connections.fixture.DatabaseFixture() as result:
        yield result


def snapshot(database):
    return {
        "fences": database.observe(
            "SELECT to_jsonb(f) FROM aep.case_fences f ORDER BY to_jsonb(f)::text"
        ),
        "ledger": database.observe(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ),
        "rls": database.observe(
            "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid IN ('aep.case_fences'::regclass,'aep.case_intakes'::regclass) ORDER BY relname"
        ),
    }


@pytest.mark.parametrize("fault", [False, True])
def test_known_case_upgrade_and_ddl_rollback_preserve_unrelated_fences(
    protocol, database, monkeypatch, fault
):
    initial = cancellation.intake.create(protocol).json()
    with database.connect() as db:
        cancellation.intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.case_fences SET record=record-ARRAY['cancel_requested','cancellation_generation','effect_admission_generation'] WHERE case_id=%s",
            (initial["case_id"],),
        )
        db.execute(
            "INSERT INTO aep.case_fences(tenant_id,application_project_id,case_id,record) VALUES(%s,%s,'approval-owned','{\"unrelated_owner\":true}')",
            (protocol.tenant, protocol.project),
        )
    before = snapshot(database)
    assert before["ledger"][-2:] == [(44,), (49,)]
    owner = importlib.import_module("ai_support.db.migrate")

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations"(version) VALUES(45)' in text:
                raise RuntimeError("Declared migration45 fault")
            return self.db.execute(statement, *args)

    if fault:
        monkeypatch.setattr(
            migration_module("migrate_case_cancellation"),
            "migrate_case_cancellation",
            lambda db, ledger, runtime: migrate_case_cancellation(Fault(db), ledger, runtime),
        )
        with pytest.raises(RuntimeError, match="Declared migration45 fault"):
            owner.migrate(database.migration_urls, database.bindings)
        assert snapshot(database) == before
        assert database.observe("SELECT to_regclass('aep.case_cancellations')") == [(None,)]
    monkeypatch.setattr(
        migration_module("migrate_case_cancellation"),
        "migrate_case_cancellation",
        migrate_case_cancellation,
    )
    owner.migrate(database.migration_urls, database.bindings)
    owner.migrate(database.migration_urls, database.bindings)
    after = snapshot(database)
    assert after["ledger"] == sorted([*before["ledger"], (45,)])
    assert after["rls"] == before["rls"]
    for row in after["fences"]:
        record = row[0]
        original = next(
            old[0] for old in before["fences"] if old[0]["case_id"] == record["case_id"]
        )
        if record["case_id"] == initial["case_id"]:
            assert record == {
                **original,
                "record": {
                    **original["record"],
                    "cancel_requested": False,
                    "cancellation_generation": 0,
                    "effect_admission_generation": 0,
                },
            }
        else:
            assert record == original
    assert cancellation.cancel(protocol, initial["case_id"]).status_code == 202


def test_unknown_hidden_case_fence_rolls_back_before_new_authority(protocol, database, monkeypatch):
    initial = cancellation.intake.create(protocol).json()
    with database.connect() as db:
        cancellation.intake.connections.scoped(db, protocol)
        db.execute(
            "UPDATE aep.case_fences SET record=record||'{\"unrecognized\":true}' WHERE case_id=%s",
            (initial["case_id"],),
        )
    before = snapshot(database)
    owner = importlib.import_module("ai_support.db.migrate")
    monkeypatch.setattr(
        migration_module("migrate_case_cancellation"),
        "migrate_case_cancellation",
        migrate_case_cancellation,
    )
    with pytest.raises(ValueError, match="Unrecognized Case cancellation predecessor"):
        owner.migrate(database.migration_urls, database.bindings)
    assert snapshot(database) == before
    assert database.observe("SELECT to_regclass('aep.case_cancellations')") == [(None,)]
