"""M49 to M50 SQL history and an independent authenticated upgrade through M71."""

import pytest
from psycopg import errors
from tests.fixtures.authoring_migration import historical_draft, read_setup, write_setup
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend.test_agent_tool_setup import draft, put, value
from tests.integration.backend.test_agent_tool_setup import protocol as protocol
from tests.integration.backend.test_c10_accounting_migration import versions
from tests.integration.backend.test_resource_control_migration import original_database
from tests.integration.backend.test_workspace_lifecycle_migration import migrate_component
from tests.integration.migration_support import migration_function

pytestmark = pytest.mark.local_network


@pytest.fixture
def database():
    result = original_database(maximum=49)
    try:
        yield result
    finally:
        result.close()


@pytest.fixture
def history(database):
    with historical_draft(database) as result:
        yield result


@pytest.mark.parametrize("fault", [False, True])
def test_m50_original_upgrade_and_late_failure_preserve_history(database, history, fault):
    prefix = versions(database)
    assert [v for v, _ in prefix] == list(range(1, 50))
    assert database.observe("SELECT to_regclass('aep.agent_tool_setup')") == [(None,)]
    before = database.observe(
        "SELECT to_jsonb(d) FROM aep.agent_definitions d ORDER BY to_jsonb(d)::text"
    )
    assert len(before) == 1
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
            with pytest.raises(errors.RaiseException, match="declared migration failure"):
                migrate_component(database, migration_function("migrate_agent_tool_setup"))
            assert database.observe("SELECT to_regclass('aep.agent_tool_setup')") == [(None,)]
            assert versions(database) == prefix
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
    migrate_component(database, migration_function("migrate_agent_tool_setup"))
    after = versions(database)
    assert after[:-1] == prefix and after[-1][0] == 50
    assert database.observe("SELECT count(*) FROM aep.agent_tool_setup") == [(0,)]
    assert (
        database.observe(
            "SELECT to_jsonb(d) FROM aep.agent_definitions d ORDER BY to_jsonb(d)::text"
        )
        == before
    )
    record = write_setup(history)
    saved = database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s")
    migrate_component(database, migration_function("migrate_agent_tool_setup"))
    assert versions(database) == after
    assert read_setup(history) == record
    advance_to_current(database, 50)
    assert database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s") == saved
    assert read_setup(history) == record


class TestAuthenticatedUpgrade:
    @pytest.fixture
    def database(self):
        # M66 supports the current login and original, pre-enrollment writes.
        result = original_database(maximum=66)
        try:
            yield result
        finally:
            result.close()

    def test_saved_context_survives_current_upgrade(self, protocol):
        location, agent = draft(protocol)
        response = put(protocol, location, value(agent))
        assert response.status_code == 200
        saved = response.json()
        assert saved["setup_revision"] == 1
        before = protocol.database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s")
        assert len(before) == 1
        advance_to_current(protocol.database, 66)
        assert protocol.database.observe("SELECT to_jsonb(s) FROM aep.agent_tool_setup s") == before
        recovered = protocol.client.get(location + "/tool-setup")
        assert recovered.status_code == 200
        assert recovered.json() == saved
