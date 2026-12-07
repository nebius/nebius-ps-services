"""M51 empty upgrade and rollback preserve original M50 authoring history."""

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
def database(monkeypatch, record_testsuite_property):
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
            migration_module("migrate_task_graphs"), "migrate_task_graphs", lambda *_: None
        )
        result = ObservedDatabase().__enter__()
    record_testsuite_property("graph_fixture_directory", str(result.directory))
    record_testsuite_property("graph_database_container", result.container_id)
    for volume in result.volume_ids:
        record_testsuite_property("graph_database_volume", volume)
    try:
        yield result
    finally:
        result.close()


@pytest.mark.parametrize("fault", [False, True])
def test_m51_original_upgrade_and_retry(protocol, fault):
    location, agent = draft(protocol)
    assert put(protocol, location, value(agent)).status_code == 200
    database = protocol.database
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(50,)]
    before = database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s")
    assert len(before) == 1
    if fault:
        with database.connect() as db:
            db.execute(
                "CREATE FUNCTION aep.reject_graph_version() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.version=51 THEN RAISE EXCEPTION 'declared migration failure'; END IF; RETURN NEW; END $$"
            )
            db.execute(
                "CREATE TRIGGER reject_graph_version BEFORE INSERT ON aep.application_migrations FOR EACH ROW EXECUTE FUNCTION aep.reject_graph_version()"
            )
        try:
            with pytest.raises(errors.RaiseException):
                owner.migrate(database.migration_urls, database.bindings)
            assert database.observe("SELECT max(version) FROM aep.application_migrations") == [
                (50,)
            ]
            assert database.observe(
                "SELECT to_regclass('aep.task_graph_contexts'),to_regclass('aep.task_graph_revisions'),to_regprocedure('aep.task_graph_append()')"
            ) == [(None, None, None)]
            assert database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s") == before
        finally:
            with database.connect() as db:
                db.execute("DROP TRIGGER reject_graph_version ON aep.application_migrations")
                db.execute("DROP FUNCTION aep.reject_graph_version()")
    owner.migrate(database.migration_urls, database.bindings)
    assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(51,)]
    runtime = database.bindings["application"]["runtime_role"]
    for table in ("task_graph_contexts", "task_graph_revisions"):
        assert database.observe(f"SELECT count(*) FROM aep.{table}") == [(0,)]
        assert database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=%s::regclass",
            ("aep." + table,),
        ) == [(True, True)]
        assert database.observe(
            "SELECT has_table_privilege(%s,%s,'UPDATE'),has_table_privilege(%s,%s,'DELETE'),has_table_privilege(%s,%s,'TRUNCATE')",
            (runtime, "aep." + table) * 3,
        ) == [(False, False, False)]
    functions = database.observe(
        "SELECT proname,proconfig,has_function_privilege(%s,oid,'EXECUTE') FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname LIKE 'task_graph_%%'",
        (runtime,),
    )
    assert len(functions) == 4
    assert all(
        row[1] == ["search_path=pg_catalog, pg_temp"] and row[2] is False for row in functions
    )
    assert database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s") == before
    owner.migrate(database.migration_urls, database.bindings)
    assert database.observe("SELECT count(*) FROM aep.application_migrations WHERE version=51") == [
        (1,)
    ]
    assert database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s") == before
    assert protocol.client.get(location + "/tool-setup").json()["setup_revision"] == 1
