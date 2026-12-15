"""M47 empty installation, atomic rollback, least privilege and ordinary upgrade."""

import pytest
from psycopg import sql
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend.test_c10_accounting_migration import versions
from tests.integration.backend.test_resource_control_migration import original_database
from tests.integration.backend.test_workspace_lifecycle_migration import migrate_component

from ai_support.resource_reservations.migration import TABLES, migrate_resource_reservations

pytestmark = pytest.mark.local_network


@pytest.fixture
def database(record_testsuite_property):
    result = original_database(maximum=46)
    try:
        record_testsuite_property("resource_fixture_directory", str(result.directory))
        record_testsuite_property("resource_database_container", result.container_id)
        for volume in result.volume_ids:
            record_testsuite_property("resource_database_volume", volume)
        yield result
    finally:
        result.close()


@pytest.mark.parametrize("fault", [False, True])
def test_m47_atomic_empty_migration_and_retry(database, fault):
    before = versions(database)
    assert [version for version, _ in before] == list(range(1, 47))

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations" (version) VALUES (47)' in text:
                raise RuntimeError("Declared M47 ledger fault")
            return self.db.execute(statement, *args)

    if fault:
        with pytest.raises(RuntimeError, match="Declared M47 ledger fault"):
            migrate_component(database, migrate_resource_reservations, Fault)
        assert versions(database) == before
        assert database.observe(
            "SELECT to_regclass('aep.resource_pools'),to_regprocedure('aep.resource_identity(text[])')"
        ) == [(None, None)]
    migrate_component(database, migrate_resource_reservations)
    installed = versions(database)
    assert installed[:-1] == before and installed[-1][0] == 47
    runtime = database.bindings["application"]["runtime_role"]
    for name in TABLES:
        assert database.observe(f"SELECT count(*) FROM aep.{name}") == [(0,)]
        assert database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=%s::regclass",
            ("aep." + name,),
        ) == [(True, True)]
        assert database.observe(
            "SELECT has_table_privilege(%s,%s,'DELETE'),has_table_privilege(%s,%s,'TRUNCATE')",
            (runtime, "aep." + name, runtime, "aep." + name),
        ) == [(False, False)]
    assert database.observe(
        "SELECT has_column_privilege(%s,'aep.resource_pools','pool_id','UPDATE'),has_column_privilege(%s,'aep.resource_pools','charged','UPDATE'),has_table_privilege(%s,'aep.resource_release_evidence','INSERT')",
        (runtime, runtime, runtime),
    ) == [(True, False, False)]
    definitions = database.observe(
        "SELECT proname,proconfig,has_function_privilege(%s,oid,'EXECUTE') FROM pg_proc WHERE pronamespace='aep'::regnamespace AND proname LIKE 'resource_%%' AND prosecdef",
        (runtime,),
    )
    assert len(definitions) == 5
    assert all(
        row[1] == ["search_path=pg_catalog, pg_temp"] and row[2] is False for row in definitions
    )
    migrate_component(database, migrate_resource_reservations)
    assert versions(database) == installed
    advance_to_current(database, 47)
    for name in TABLES:
        assert database.observe(f"SELECT count(*) FROM aep.{name}") == [(0,)]
