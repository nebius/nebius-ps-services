"""Exact M49 predecessor upgrade; no fabricated authoring records or partial DDL."""

import importlib

import pytest
from psycopg import errors
from tests.integration.backend.test_agent_tool_setup import draft, put, value
from tests.integration.backend.test_agent_tool_setup import protocol as protocol
from tests.integration.backend.test_credential_connections import ObservedDatabase
from tests.integration.migration_support import migration_module

pytestmark = pytest.mark.local_network
owner = importlib.import_module("ai_support.db.migrate")


@pytest.fixture
def database(monkeypatch):
    # Keep the exact M49 -> M50 trial after the predecessor is installed.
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
            migration_module("migrate_agent_tool_setup"),
            "migrate_agent_tool_setup",
            lambda *_: None,
        )
        result = ObservedDatabase().__enter__()
    try:
        yield result
    finally:
        result.close()


@pytest.mark.parametrize("fault", [False, True])
def test_m50_original_upgrade_and_late_failure_preserve_history(protocol, fault):
    location, agent = draft(protocol)
    database = protocol.database
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(49,)]
    assert database.observe("SELECT to_regclass('aep.agent_tool_setup')") == [(None,)]
    before = database.observe(
        "SELECT to_jsonb(d) FROM aep.agent_definitions d ORDER BY to_jsonb(d)::text"
    )
    if fault:
        with database.connect() as db:
            db.execute(
                "CREATE FUNCTION aep.reject_setup_version() RETURNS trigger LANGUAGE plpgsql AS $$ "
                "BEGIN IF NEW.version=50 THEN RAISE EXCEPTION 'declared migration failure'; "
                "END IF; RETURN NEW; END $$"
            )
            db.execute(
                "CREATE TRIGGER reject_setup_version BEFORE INSERT ON aep.application_migrations "
                "FOR EACH ROW EXECUTE FUNCTION aep.reject_setup_version()"
            )
        try:
            with pytest.raises(errors.RaiseException):
                owner.migrate(database.migration_urls, database.bindings)
            assert database.observe("SELECT to_regclass('aep.agent_tool_setup')") == [(None,)]
            assert database.observe("SELECT max(version) FROM aep.application_migrations") == [
                (49,)
            ]
            assert (
                database.observe(
                    "SELECT to_jsonb(d) FROM aep.agent_definitions d ORDER BY to_jsonb(d)::text"
                )
                == before
            )
        finally:
            with database.connect() as db:
                db.execute("DROP TRIGGER reject_setup_version ON aep.application_migrations")
                db.execute("DROP FUNCTION aep.reject_setup_version()")
    # New trial starts from the independently observed unchanged predecessor.
    owner.migrate(database.migration_urls, database.bindings)
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(50,)]
    assert database.observe("SELECT count(*) FROM aep.agent_tool_setup") == [(0,)]
    assert (
        database.observe(
            "SELECT to_jsonb(d) FROM aep.agent_definitions d ORDER BY to_jsonb(d)::text"
        )
        == before
    )
    assert put(protocol, location, value(agent)).status_code == 200
    saved = database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s")
    owner.migrate(database.migration_urls, database.bindings)
    assert database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s") == saved
    assert protocol.client.get(location + "/tool-setup").json()["setup_revision"] == 1
