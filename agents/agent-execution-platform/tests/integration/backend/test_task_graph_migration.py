"""M51 empty upgrade and rollback preserve original M50 authoring history."""

import pytest
from psycopg import errors
from tests.fixtures.authoring_migration import historical_draft, read_setup, write_setup
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend.test_c10_accounting_migration import versions
from tests.integration.backend.test_resource_control_migration import original_database
from tests.integration.backend.test_workspace_lifecycle_migration import migrate_component
from tests.integration.migration_support import migration_function

pytestmark = pytest.mark.local_network


@pytest.fixture
def database(record_testsuite_property):
    result = original_database(maximum=50)
    try:
        record_testsuite_property("graph_fixture_directory", str(result.directory))
        record_testsuite_property("graph_database_container", result.container_id)
        for volume in result.volume_ids:
            record_testsuite_property("graph_database_volume", volume)
        yield result
    finally:
        result.close()


def migrate_graphs(database):
    migrate_component(database, migration_function("migrate_task_graphs"))


@pytest.fixture
def history(database):
    with historical_draft(database) as result:
        yield result


@pytest.mark.parametrize("fault", [False, True])
def test_m51_original_upgrade_and_retry(database, history, fault):
    saved = write_setup(history)
    prefix = versions(database)
    assert [v for v, _ in prefix] == list(range(1, 51))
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
            with pytest.raises(errors.RaiseException, match="declared migration failure"):
                migrate_graphs(database)
            assert versions(database) == prefix
            assert database.observe(
                "SELECT to_regclass('aep.task_graph_contexts'),to_regclass('aep.task_graph_revisions'),to_regprocedure('aep.task_graph_append()')"
            ) == [(None, None, None)]
            assert database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s") == before
        finally:
            with database.connect() as db:
                db.execute("DROP TRIGGER reject_graph_version ON aep.application_migrations")
                db.execute("DROP FUNCTION aep.reject_graph_version()")
    migrate_graphs(database)
    after = versions(database)
    assert after[:-1] == prefix and after[-1][0] == 51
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
    migrate_graphs(database)
    assert versions(database) == after
    advance_to_current(database, 51)
    assert database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s") == before
    assert read_setup(history) == saved
