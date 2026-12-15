"""Actual ordinary M3 catalog transitions; no installed or current funding claim."""

from copy import deepcopy

import pytest
from psycopg import Error, sql
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.db.current_source_registration_schema import _catalog
from ai_support.domain_budgets import model_call_migration as migration
from ai_support.domain_budgets import model_call_schema as schema
from ai_support.domain_budgets.enrollment_guard import LOCK_NAME

pytestmark = pytest.mark.local_network
DOMAINS = ("knowledge_db", "memory_db")


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase() as result:
        yield result


def binding(database, domain):
    return database.bindings[domain.removesuffix("_db")]


def ledger(database, domain):
    return sql.Identifier(*binding(database, domain)["migration_ledger"].split("."))


def runner(domain):
    return getattr(migration, "migrate_" + domain.removesuffix("_db") + "_model_calls")


class ObserveCommands:
    def __init__(self, connection, *, fail_append=False):
        self.connection = connection
        self.info = connection.info
        self.commands = []
        self.fail_append = fail_append

    def execute(self, query, parameters=None):
        text = query.as_string(self.connection) if isinstance(query, sql.Composable) else query
        self.commands.append(text)
        if self.fail_append and text.startswith("INSERT INTO") and parameters == (4,):
            raise RuntimeError("declared pre-append rollback")
        return self.connection.execute(query, parameters)


@pytest.mark.parametrize("domain", DOMAINS)
def test_m3_to_m4_exact_delta_replay_and_guard_refusal(database, domain):
    selected = binding(database, domain)
    with database.connect(domain) as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        schema.verify_predecessor_catalog(connection, selected)
        before = _catalog(connection, selected)
        runner(domain)(connection, ledger(database, domain), selected["runtime_role"])
        current = _catalog(connection, selected)
        saved = deepcopy(current)
        assert schema.predecessor_projection(current) == before
        assert current == saved
        capture = ObserveCommands(connection)
        runner(domain)(capture, ledger(database, domain), selected["runtime_role"])
        assert all(
            not text.startswith(
                ("CREATE", "ALTER", "INSERT", "UPDATE", "DELETE", "GRANT", "REVOKE")
            )
            for text in capture.commands
        )
        assert connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger(database, domain))
        ).fetchall() == [(1,), (2,), (3,), (4,)]
        with pytest.raises(ValueError, match="installed_registration_unavailable"):
            schema.verify_installed_catalog(connection, selected)
        # No authority is created by schema migration, even with the old guard
        # lock held. Preserve the live source-owner refusal as an actual oracle.
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (LOCK_NAME,))
        with (
            pytest.raises(Error, match="domain_enrollment_source_owner_unavailable"),
            connection.transaction(),
        ):
            connection.execute("INSERT INTO aep.budget_allocations DEFAULT VALUES")
        connection.rollback()


@pytest.mark.parametrize("domain", DOMAINS)
def test_failure_before_ledger_append_rolls_back_all_ddl(database, domain):
    selected = binding(database, domain)
    with database.connect(domain) as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        before = _catalog(connection, selected)
    with pytest.raises(RuntimeError, match="pre-append"), database.connect(domain) as connection:
        runner(domain)(
            ObserveCommands(connection, fail_append=True),
            ledger(database, domain),
            selected["runtime_role"],
        )
    with database.connect(domain) as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        schema.verify_predecessor_catalog(connection, selected)
        assert _catalog(connection, selected) == before


def test_m71_is_not_the_conditional_archive_predecessor(database):
    domain = "application_db"
    selected = binding(database, domain)
    with database.connect(domain) as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        before = _catalog(connection, selected)
        capture = ObserveCommands(connection)
        with pytest.raises(ValueError, match="domain_model_call_catalog"):
            runner(domain)(capture, ledger(database, domain), selected["runtime_role"])
        assert not any(
            text.startswith(("CREATE", "ALTER", "INSERT", "UPDATE", "DELETE"))
            for text in capture.commands
        )
        assert _catalog(connection, selected) == before
        assert connection.execute(
            "SELECT max(version) FROM aep.application_migrations"
        ).fetchone() == (71,)


DRIFT = (
    "CREATE TABLE aep.unselected (value integer)",
    "CREATE TYPE aep.unselected AS ENUM ('x')",
    "CREATE FUNCTION aep.unselected() RETURNS boolean LANGUAGE sql AS 'SELECT true'",
    "CREATE RULE suppress_insert AS ON INSERT TO aep.budget_projects DO INSTEAD NOTHING",
    "CREATE TRIGGER unexpected BEFORE INSERT ON aep.budget_projects FOR EACH ROW EXECUTE FUNCTION aep.budget_partition()",
    "ALTER TABLE aep.budget_projects DROP CONSTRAINT budget_projects_tokens",
    "ALTER TABLE aep.budget_projects DISABLE ROW LEVEL SECURITY",
    "ALTER TABLE aep.budget_projects NO FORCE ROW LEVEL SECURITY",
    "GRANT INSERT ON aep.budget_projects TO PUBLIC",
    "ALTER FUNCTION aep.budget_reserve(jsonb) SECURITY INVOKER",
)


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("statement", DRIFT)
def test_predecessor_and_successor_refuse_complete_catalog_drift(database, domain, statement):
    selected = binding(database, domain)
    with database.connect(domain) as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        before = _catalog(connection, selected)
        with connection.transaction(force_rollback=True):
            connection.execute(statement)
            capture = ObserveCommands(connection)
            with pytest.raises(ValueError):
                runner(domain)(capture, ledger(database, domain), selected["runtime_role"])
            assert not any(
                text.startswith(("CREATE", "ALTER", "INSERT")) for text in capture.commands
            )
        assert _catalog(connection, selected) == before
        runner(domain)(connection, ledger(database, domain), selected["runtime_role"])
        with connection.transaction(force_rollback=True):
            connection.execute(statement)
            with pytest.raises(ValueError):
                schema.verify_migration_catalog(connection, selected)
        connection.rollback()


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize(
    "table,column",
    [(table, column) for table, columns in schema.COLUMNS.items() for column in columns],
)
@pytest.mark.parametrize("change", ["SET DEFAULT 0", "SET NOT NULL", "TYPE integer"])
def test_all_seven_nullable_no_default_bigint_fields_are_exact(
    database, domain, table, column, change
):
    selected = binding(database, domain)
    with database.connect(domain) as connection:
        runner(domain)(connection, ledger(database, domain), selected["runtime_role"])
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} ALTER COLUMN {} {}").format(
                sql.Identifier(table), sql.Identifier(column), sql.SQL(change)
            )
        )
        with pytest.raises(ValueError):
            schema.verify_migration_catalog(connection, selected)
        connection.rollback()
