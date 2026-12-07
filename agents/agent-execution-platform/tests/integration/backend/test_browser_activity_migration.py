"""Actual predecessor upgrade, transactional failure and forced-RLS privileges."""

import importlib

import pytest
from psycopg import errors
from tests.integration.backend.test_browser_idle import observations, scoped
from tests.integration.backend.test_browser_idle import protocol as protocol
from tests.integration.backend.test_credential_connections import (
    ObservedDatabase,
    ObservedProtocol,
    observe_owned,
)
from tests.integration.backend.test_credential_connections import database as database
from tests.integration.migration_support import migration_module

pytestmark = pytest.mark.local_network
owner = importlib.import_module("ai_support.db.migrate")


@pytest.fixture
def predecessor(monkeypatch):
    # Preserve the exact M48 -> M49 upgrade trial as later migrations arrive.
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
    with monkeypatch.context() as patch:
        patch.setattr(
            migration_module("migrate_session_activity"),
            "migrate_session_activity",
            lambda *_: None,
        )
        db = ObservedDatabase().__enter__()
    try:
        with ObservedProtocol(db) as value:
            observe_owned("api-started", pid=value.server.pid, directory=str(value.directory))
            with db.connect() as connection:
                scoped(connection, value)
                connection.execute(
                    "INSERT INTO aep.sessions(tenant_id,session_hash,principal_id,identity_provider_id,"
                    "provider_revision,expires_at,validated_at) VALUES (%s,'historical-session',%s,%s,1,"
                    "clock_timestamp()+interval '1 hour',clock_timestamp()-interval '10 minutes')",
                    (value.tenant, value.person, value.provider),
                )
            yield value
    finally:
        db.close()


def upgrade(database):
    owner.migrate(database.migration_urls, database.bindings)


def historical(protocol):
    return protocol.database.observe(
        "SELECT to_jsonb(s) FROM aep.sessions s WHERE tenant_id=%s ORDER BY session_hash",
        (protocol.tenant,),
    )


def test_upgrade_preserves_history_without_manufacturing_idle_evidence(predecessor):
    database = predecessor.database
    before = historical(predecessor)
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(48,)]
    upgrade(database)
    assert historical(predecessor) == before
    assert database.observe("SELECT count(*) FROM aep.session_activity") == [(0,)]
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(49,)]
    # The original login producer, not upgrade or an observer, creates activity.
    assert predecessor.login()[0].status_code == 303
    assert predecessor.client.get("/v1/session").status_code == 200
    assert len(observations(predecessor)) == 1
    after = historical(predecessor), observations(predecessor)
    upgrade(database)
    assert (historical(predecessor), observations(predecessor)) == after


def test_late_migration_failure_rolls_back_table_policy_grants_and_ledger(predecessor):
    database = predecessor.database
    before = historical(predecessor)
    with database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_activity_version() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN IF NEW.version=49 THEN RAISE EXCEPTION 'declared migration failure'; END IF; "
            "RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_activity_version BEFORE INSERT ON aep.application_migrations "
            "FOR EACH ROW EXECUTE FUNCTION aep.reject_activity_version()"
        )
    with pytest.raises(errors.RaiseException):
        upgrade(database)
    assert historical(predecessor) == before
    assert database.observe("SELECT to_regclass('aep.session_activity')") == [(None,)]
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(48,)]
    with database.connect() as db:
        db.execute("DROP TRIGGER reject_activity_version ON aep.application_migrations")
        db.execute("DROP FUNCTION aep.reject_activity_version()")
    # New trial from independently verified original predecessor state.
    upgrade(database)
    assert historical(predecessor) == before
    assert database.observe("SELECT count(*) FROM aep.session_activity") == [(0,)]


def test_activity_rows_force_tenant_isolation_and_narrow_runtime_writes(protocol):
    database = protocol.database
    expected_owner = database.bindings["application"]["owner_role"]
    assert database.observe(
        "SELECT pg_get_userbyid(relowner),relrowsecurity,relforcerowsecurity FROM pg_class "
        "WHERE oid='aep.session_activity'::regclass"
    ) == [(expected_owner, True, True)]
    with database.connect(runtime=True) as db:
        scoped(db, protocol)
        assert db.execute("SELECT count(*) FROM aep.session_activity").fetchone() == (1,)
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.other_tenant,))
        assert db.execute("SELECT count(*) FROM aep.session_activity").fetchone() == (0,)
        assert (
            db.execute("UPDATE aep.session_activity SET idle_expires_at=clock_timestamp()").rowcount
            == 0
        )
    for query, error in [
        ("DELETE FROM aep.session_activity", errors.InsufficientPrivilege),
        ("UPDATE aep.session_activity SET session_hash='substitute'", errors.InsufficientPrivilege),
        ("UPDATE aep.session_activity SET idle_expires_at='infinity'", errors.CheckViolation),
    ]:
        with pytest.raises(error), database.connect(runtime=True) as db:
            scoped(db, protocol)
            db.execute(query)
    with pytest.raises(errors.ForeignKeyViolation), database.connect(runtime=True) as db:
        scoped(db, protocol)
        db.execute(
            "INSERT INTO aep.session_activity VALUES (%s,'unknown',clock_timestamp())",
            (protocol.tenant,),
        )


def test_login_session_and_activity_commit_atomically(protocol):
    database = protocol.database
    before = historical(protocol), observations(protocol)
    with database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_activity_insert() RETURNS trigger LANGUAGE plpgsql AS $$ "
            "BEGIN RAISE EXCEPTION 'declared activity failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_activity_insert BEFORE INSERT ON aep.session_activity "
            "FOR EACH ROW EXECUTE FUNCTION aep.reject_activity_insert()"
        )
    try:
        assert protocol.login()[0].status_code == 500
        assert (historical(protocol), observations(protocol)) == before
    finally:
        with database.connect() as db:
            db.execute("DROP TRIGGER reject_activity_insert ON aep.session_activity")
            db.execute("DROP FUNCTION aep.reject_activity_insert()")
