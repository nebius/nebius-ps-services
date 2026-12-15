"""Declared disposable composition only; no funding or original-authority proof."""

import hashlib
import json
from copy import deepcopy

import pytest
from psycopg import sql
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase, binding

from ai_support.cloud_workspaces.archive_lifecycle_migration import migrate_archive
from ai_support.contracts import canonical_json
from ai_support.db.current_source_registration_schema import ORDINARY_CATALOG_SHA256, _catalog
from ai_support.deployment_control import allocation_current_custody_schema as gate
from ai_support.deployment_control import budget_allocation_schema as publication
from ai_support.domain_budgets import custody_close_schema as custody
from ai_support.domain_budgets.custody_close_migration import migrate_custody_close
from ai_support.domain_budgets.funding_predecessor_catalog import project_to_m71
from ai_support.domain_budgets.funding_predecessor_schema import verify_funding_predecessor_catalog
from ai_support.domain_budgets.model_call_migration import migrate_application_model_calls

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase() as actual:
        with actual.connect() as connection:
            selected = binding(actual, "application_db")
            ledger = sql.Identifier("aep", "application_migrations")
            connection.execute("SET LOCAL search_path=pg_catalog")
            connection.execute("SET LOCAL lock_timeout='2s'")
            connection.execute("SET LOCAL statement_timeout='5s'")
            migrate_archive(connection, ledger, selected["runtime_role"])
            migrate_application_model_calls(connection, ledger, selected["runtime_role"])
            # Explicit fixture composition, not an ordinary custody migration.
            publication.create_schema(connection, selected)
            publication.verify_schema(connection, selected)
            gate.create_schema(connection, selected)
            gate.verify_schema(connection, selected)
            custody.create_schema(connection, selected)
        yield actual


class ReadOnlyCommands:
    def __init__(self, connection):
        self.connection = connection
        self.info = connection.info
        self.commands = []

    def execute(self, query, parameters=None):
        text = query.as_string(self.connection) if isinstance(query, sql.Composable) else query
        self.commands.append(text)
        assert text.lstrip().upper().startswith(("SELECT ", "SHOW "))
        assert not any(
            token in text.upper()
            for token in (
                "FOR UPDATE",
                "FOR SHARE",
                "FOR KEY SHARE",
                "FOR NO KEY UPDATE",
                "SET_CONFIG(",
                "PG_ADVISORY",
            )
        )
        return self.connection.execute(query, parameters)


def prepare(connection):
    connection.execute("SET LOCAL search_path=pg_catalog")
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")


def row_digests(connection, catalog):
    return {
        name: connection.execute(
            sql.SQL(
                "SELECT count(*),md5(coalesce(string_agg(to_jsonb(t)::text,',' ORDER BY to_jsonb(t)::text),'')) FROM {} t"
            ).format(sql.Identifier("aep", name))
        ).fetchone()
        for name, kind, *_ in catalog["relations"]
        if kind == "r"
    }


def test_success_is_complete_detached_read_only_observation(database):
    selected = binding(database, "application_db")
    with database.connect() as connection:
        prepare(connection)
        connection.execute("SET TRANSACTION READ ONLY")
        identity = connection.execute("SELECT pg_backend_pid(),pg_current_xact_id()").fetchone()
        before = _catalog(connection, selected)
        rows = row_digests(connection, before)
        ledger = connection.execute(
            "SELECT * FROM aep.application_migrations ORDER BY version"
        ).fetchall()
        capture = ReadOnlyCommands(connection)
        assert verify_funding_predecessor_catalog(capture, selected) is None
        assert capture.commands
        assert (
            connection.execute(
                "SELECT pg_backend_pid(),pg_current_xact_id_if_assigned()"
            ).fetchone()
            == identity
        )
        assert _catalog(connection, selected) == before
        assert row_digests(connection, before) == rows
        assert (
            connection.execute(
                "SELECT * FROM aep.application_migrations ORDER BY version"
            ).fetchall()
            == ledger
        )
        saved = deepcopy(before)
        projected = project_to_m71(before)
        assert hashlib.sha256(canonical_json(projected)).hexdigest() == ORDINARY_CATALOG_SHA256
        assert before == saved and projected is not before
        projected["tables"].clear()
        assert before == saved
        connection.rollback()


DRIFT = (
    "DROP TRIGGER current_custody_complete ON aep.domain_enrollment_tail",
    "DROP TRIGGER current_custody ON aep.domain_enrollment_head",
    "ALTER TABLE aep.domain_current_binding ALTER COLUMN original DROP NOT NULL",
    "ALTER TABLE aep.domain_current_denial DROP CONSTRAINT domain_current_denial_pkey",
    "ALTER TABLE aep.domain_current_denial NO FORCE ROW LEVEL SECURITY",
    "DROP POLICY original_owner ON aep.domain_current_denial",
    "GRANT SELECT ON aep.domain_current_denial TO PUBLIC",
    "GRANT SELECT (record) ON aep.domain_current_denial TO PUBLIC",
    "ALTER FUNCTION aep.domain_current_guard() SECURITY DEFINER",
    "ALTER FUNCTION aep.domain_current_guard() SET search_path=public",
    "CREATE OR REPLACE FUNCTION aep.domain_current_ack(raw bytea) RETURNS bytea LANGUAGE sql AS 'SELECT $1'",
    "CREATE FUNCTION aep.domain_current_guard(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1'",
    "CREATE TABLE aep.domain_current_unselected(value integer)",
    "CREATE TYPE aep.domain_current_unselected AS ENUM ('x')",
    "CREATE TYPE aep.unrelated_composite AS (value integer)",
    "CREATE SEQUENCE aep.unrelated_sequence",
    "CREATE TABLE public.external_trigger_target(value integer)",
    "CREATE TABLE public.incoming_reference(value boolean REFERENCES aep.domain_current_denial(singleton))",
    "CREATE TABLE aep.incoming_reference(value boolean REFERENCES aep.domain_current_denial(singleton))",
    "ALTER TABLE aep.allocation_current_heads DROP CONSTRAINT allocation_current_heads_authority_fk",
    "DROP TRIGGER custody_consistency ON aep.allocation_current_records",
    "ALTER TABLE aep.budget_allocation_heads ALTER COLUMN revision DROP NOT NULL",
    "ALTER TABLE aep.budget_allocation_operations DROP CONSTRAINT budget_allocation_operations_authority_fk",
    "DROP TRIGGER allocation_guard ON aep.budget_allocation_heads",
    "ALTER INDEX aep.budget_allocation_heads_pk SET (fillfactor=70)",
    "ALTER TABLE aep.budget_projects DROP CONSTRAINT budget_projects_model_calls",
    "ALTER TABLE aep.workspace_suspensions DROP CONSTRAINT workspace_suspension_target_state",
    "ALTER TABLE aep.domain_enrollment_head NO FORCE ROW LEVEL SECURITY",
    "CREATE TABLE aep.application_migration_checksums(value integer)",
    "CREATE TABLE aep.domain_migration_checksums(value integer)",
)


@pytest.mark.parametrize("statement", DRIFT)
def test_full_catalog_refuses_declared_or_unknown_drift(database, statement):
    with database.connect() as connection:
        prepare(connection)
        connection.execute(statement)
        if statement == "CREATE TABLE public.external_trigger_target(value integer)":
            connection.execute(
                "CREATE TRIGGER external_custody BEFORE INSERT ON public.external_trigger_target FOR EACH ROW EXECUTE FUNCTION aep.domain_current_guard()"
            )
        with pytest.raises(ValueError):
            verify_funding_predecessor_catalog(
                ReadOnlyCommands(connection), binding(database, "application_db")
            )
        connection.rollback()


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM aep.application_migrations WHERE version=72",
        "INSERT INTO aep.application_migrations(version) VALUES(74)",
    ],
)
def test_exact_ordinary_ledger_required(database, statement):
    with database.connect() as connection:
        prepare(connection)
        connection.execute(statement)
        with pytest.raises(ValueError, match="funding_predecessor_catalog"):
            verify_funding_predecessor_catalog(
                ReadOnlyCommands(connection), binding(database, "application_db")
            )
        connection.rollback()


@pytest.mark.parametrize(
    "field,value",
    [
        ("database_name", "knowledge_db"),
        ("migration_ledger", "aep.knowledge_migrations"),
        ("owner_role", "unbound_owner"),
        ("migration_role", "unbound_migration"),
        ("runtime_role", "unbound_runtime"),
    ],
)
def test_actual_binding_cannot_be_asserted_by_caller(database, field, value):
    with database.connect() as connection:
        prepare(connection)
        selected = {**binding(database, "application_db"), field: value}
        with pytest.raises(ValueError):
            verify_funding_predecessor_catalog(ReadOnlyCommands(connection), selected)
        connection.rollback()


def test_runtime_and_idle_connection_refused(database):
    with database.connect(runtime=True) as connection:
        prepare(connection)
        with pytest.raises(ValueError):
            verify_funding_predecessor_catalog(
                ReadOnlyCommands(connection), binding(database, "application_db")
            )
        connection.rollback()
        capture = ReadOnlyCommands(connection)
        with pytest.raises(ValueError):
            verify_funding_predecessor_catalog(capture, binding(database, "application_db"))
        assert capture.commands == []


def test_historical_m71_custody_migrator_still_refuses_m73(database):
    with database.connect() as connection:
        prepare(connection)
        selected = binding(database, "application_db")
        before = _catalog(connection, selected)
        with pytest.raises(ValueError, match="domain_current_predecessor"):
            migrate_custody_close(connection, selected)
        assert _catalog(connection, selected) == before
        connection.rollback()


@pytest.mark.parametrize("as_lists", [False, True])
def test_public_projection_accepts_exact_tuple_and_list_observations(database, as_lists):
    with database.connect() as connection:
        prepare(connection)
        observed = _catalog(connection, binding(database, "application_db"))
        if as_lists:
            observed = json.loads(canonical_json(observed))
        original = deepcopy(observed)
        result = project_to_m71(observed)
        assert hashlib.sha256(canonical_json(result)).hexdigest() == ORDINARY_CATALOG_SHA256
        assert observed == original
        connection.rollback()


@pytest.mark.parametrize(
    "table,column,replacement",
    [
        ("aep.budget_allocations", "model_calls_limit", 0),
        ("aep.workspace_suspensions", "target_state", 1),
    ],
)
def test_public_projection_refuses_removed_boolean_integer_substitution(
    database, table, column, replacement
):
    with database.connect() as connection:
        prepare(connection)
        observed = json.loads(
            canonical_json(_catalog(connection, binding(database, "application_db")))
        )
        row = next(row for row in observed["tables"][table]["columns"] if row[0] == column)
        assert type(row[2]) is bool
        row[2] = replacement
        original = deepcopy(observed)
        with pytest.raises(ValueError, match="funding_predecessor_catalog"):
            project_to_m71(observed)
        assert observed == original
        connection.rollback()
