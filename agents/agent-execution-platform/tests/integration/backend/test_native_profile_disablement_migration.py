"""M40 predecessor validation and transactional M41 upgrade using the real owner."""

import importlib

import pytest
from psycopg import sql
from tests.integration.backend import test_native_profiles as profiles
from tests.integration.migration_support import migration_module

from ai_support.native_profiles.disablement_migration import migrate_native_profile_disablement

pytestmark = pytest.mark.local_network
connection_protocol = profiles.connection_protocol
protocol = profiles.protocol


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
    with profiles.connections.ObservedDatabase() as result:
        yield result


def snapshot(database, protocol):
    result = {
        table: database.observe(
            "SELECT row_to_json(r) FROM aep."
            + table
            + " r WHERE tenant_id=%s ORDER BY row_to_json(r)::text",
            (protocol.tenant,),
        )
        for table in (
            "native_profile_heads",
            "native_profile_revisions",
            "credential_connections",
            "access_audit",
            "access_outbox",
            "idempotency_requests",
        )
    }
    result["ledger"] = database.observe(
        "SELECT version FROM aep.application_migrations ORDER BY version"
    )
    result["rls"] = database.observe(
        "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class "
        "WHERE oid IN ('aep.native_profile_heads'::regclass,'aep.native_profile_revisions'::regclass) ORDER BY relname"
    )
    result["triggers"] = database.observe(
        "SELECT tgname,pg_get_triggerdef(oid) FROM pg_trigger WHERE NOT tgisinternal "
        "AND tgrelid IN ('aep.native_profile_heads'::regclass,'aep.native_profile_revisions'::regclass) ORDER BY tgname"
    )
    return result


@pytest.mark.parametrize("fault", [False, True])
def test_populated_upgrade_and_ddl_rollback(protocol, database, monkeypatch, fault):
    owner = importlib.import_module("ai_support.db.migrate")
    created = profiles.create(protocol)
    assert created.status_code == 201
    record = created.json()
    assert profiles.reserve(protocol, record).status_code == 201
    before = snapshot(database, protocol)
    assert before["ledger"][-2:] == [(40,), (49,)]

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations"(version) VALUES(41)' in text:
                raise RuntimeError("Declared migration41 failure before ledger")
            return self.db.execute(statement, *args)

    if fault:
        monkeypatch.setattr(
            migration_module("migrate_native_profile_disablement"),
            "migrate_native_profile_disablement",
            lambda db, ledger, runtime: migrate_native_profile_disablement(
                Fault(db), ledger, runtime
            ),
        )
        with pytest.raises(RuntimeError, match="Declared migration41 failure"):
            owner.migrate(database.migration_urls, database.bindings)
        assert snapshot(database, protocol) == before
        assert database.observe("SELECT to_regclass('aep.native_profile_disablements')") == [
            (None,)
        ]
        assert database.observe(
            "SELECT to_regprocedure('aep.check_native_disablement_outbox()')"
        ) == [(None,)]
    monkeypatch.setattr(
        migration_module("migrate_native_profile_disablement"),
        "migrate_native_profile_disablement",
        migrate_native_profile_disablement,
    )
    owner.migrate(database.migration_urls, database.bindings)
    owner.migrate(database.migration_urls, database.bindings)
    after = snapshot(database, protocol)
    assert after["ledger"] == sorted([*before["ledger"], (41,)])
    assert {k: v for k, v in after.items() if k not in ("ledger", "triggers")} == {
        k: v for k, v in before.items() if k not in ("ledger", "triggers")
    }
    response = protocol.client.post(
        protocol.base + "/" + record["profile_id"] + "/disable",
        json={"expected_revision": record["revision"]},
        headers=protocol.headers(protocol.session),
    )
    assert response.status_code == 202
    with database.connect(runtime=True) as db:
        profiles.scoped(db, protocol, project="foreign-project")
        assert db.execute("SELECT count(*) FROM aep.native_profile_disablements").fetchone() == (0,)
    assert database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.native_profile_disablements'::regclass"
    ) == [(True, True)]


@pytest.mark.parametrize(
    "field,value",
    [
        ("state", '"active"'),
        ("qualification_evidence_ref", '"unknown-evidence"'),
        ("configuration_review_evidence_ref", '"unknown-review"'),
    ],
)
def test_unscoped_migration_rejects_hidden_noninert_predecessor(
    protocol, database, monkeypatch, field, value
):
    owner = importlib.import_module("ai_support.db.migrate")
    assert profiles.create(protocol).status_code == 201
    # Declared predecessor corruption, completed before the migration trial.
    with database.connect() as db:
        profiles.scoped(db, protocol)
        db.execute(
            "ALTER TABLE aep.native_profile_revisions DISABLE TRIGGER native_profile_revision_guard"
        )
        db.execute(
            "UPDATE aep.native_profile_revisions SET record=jsonb_set(record,%s,%s::jsonb)",
            ([field], value),
        )
        db.execute(
            "ALTER TABLE aep.native_profile_revisions ENABLE TRIGGER native_profile_revision_guard"
        )
    before = snapshot(database, protocol)
    monkeypatch.setattr(
        migration_module("migrate_native_profile_disablement"),
        "migrate_native_profile_disablement",
        migrate_native_profile_disablement,
    )
    with pytest.raises(ValueError, match="not a proven inert draft"):
        owner.migrate(database.migration_urls, database.bindings)
    assert snapshot(database, protocol) == before
    assert database.observe("SELECT to_regclass('aep.native_profile_disablements')") == [(None,)]
