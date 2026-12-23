"""Real PostgreSQL M71/M72 mechanics; no installed or enrollment authority claim."""

import copy
import hashlib

import pytest
from psycopg import sql
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.cloud_workspaces.archive_lifecycle_migration import TABLES, migrate_archive
from ai_support.cloud_workspaces.archive_lifecycle_schema import predecessor_projection
from ai_support.contracts import canonical_json
from ai_support.db import current_source_registration_schema as historical
from ai_support.db import workspace_archive_registration_schema as schema

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")


@pytest.fixture(scope="module")
def predecessor():
    with OwnedDatabase() as database:
        yield database


@pytest.fixture(scope="module")
def current():
    with OwnedDatabase() as database:
        with database.connect() as connection:
            migrate_archive(connection, LEDGER, database.bindings["application"]["runtime_role"])
        yield database


def snapshot(connection, database):
    connection.execute("SET LOCAL search_path=pg_catalog")
    return {
        "catalog": historical._catalog(connection, database.bindings["application"]),
        "ledger": connection.execute(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        ).fetchall(),
        "rows": {
            table: connection.execute(
                sql.SQL("SELECT count(*) FROM aep.{}").format(sql.Identifier(table))
            ).fetchone()
            for table in TABLES
        },
    }


def test_real_m71_refuses_archive_and_delta_is_complete(predecessor):
    with predecessor.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        schema.verify_predecessor_catalog(connection, predecessor.bindings["application"])
        assert connection.execute(
            "SELECT count(*) FROM pg_attribute WHERE attrelid='aep.workspace_suspensions'::regclass AND attname='target_state'"
        ).fetchone() == (0,)
        with pytest.raises((ValueError, KeyError)):
            schema.verify_component_catalog(connection, predecessor.bindings["application"])


def test_complete_m72_catalog_reversal_and_replay_never_write(current):
    class NoWrites:
        def __init__(self, connection):
            self.connection = connection
            self.info = connection.info

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.connection)
                if isinstance(statement, sql.Composable)
                else statement
            )
            assert text.lstrip().split()[0].upper() in {"SELECT", "SHOW", "SET"}
            return self.connection.execute(statement, *args)

    with current.connect() as connection:
        before = snapshot(connection, current)
        catalog = copy.deepcopy(before["catalog"])
        projected = predecessor_projection(catalog)
        assert catalog == before["catalog"]
        assert (
            hashlib.sha256(canonical_json(projected)).hexdigest()
            == historical.ORDINARY_CATALOG_SHA256
        )
        migrate_archive(
            NoWrites(connection), LEDGER, current.bindings["application"]["runtime_role"]
        )
        assert snapshot(connection, current) == before


@pytest.mark.parametrize(
    "boundary",
    [
        "NO FORCE ROW",
        "ADD COLUMN",
        "DISABLE TRIGGER",
        "SET target_state=",
        "ENABLE TRIGGER",
        "SET NOT NULL",
        "CREATE OR REPLACE",
        "FORCE ROW LEVEL",
        "VALUES (72)",
    ],
)
def test_each_forward_boundary_rolls_back(predecessor, boundary):
    class Fault:
        def __init__(self, connection):
            self.connection = connection
            self.info = connection.info

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.connection)
                if isinstance(statement, sql.Composable)
                else statement
            )
            result = self.connection.execute(statement, *args)
            if boundary in text:
                raise RuntimeError("declared Archive boundary fault")
            return result

    with predecessor.connect() as connection:
        before = snapshot(connection, predecessor)
    with pytest.raises(RuntimeError, match="declared Archive"), predecessor.connect() as connection:
        migrate_archive(
            Fault(connection), LEDGER, predecessor.bindings["application"]["runtime_role"]
        )
    with predecessor.connect() as connection:
        assert snapshot(connection, predecessor) == before
        schema.verify_predecessor_catalog(connection, predecessor.bindings["application"])


@pytest.mark.parametrize("index", range(39))
def test_each_of_39_retained_triggers_is_authenticated(current, index):
    with current.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        rows = connection.execute(
            "SELECT c.relname,t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s) AND NOT t.tgisinternal ORDER BY 1,2",
            (list(TABLES),),
        ).fetchall()
        assert len(rows) == 39
        table, trigger = rows[index]
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} DISABLE TRIGGER {}").format(
                sql.Identifier(table), sql.Identifier(trigger)
            )
        )
        with pytest.raises(ValueError):
            schema.verify_migration_catalog(connection, current.bindings["application"])
        connection.rollback()


@pytest.mark.parametrize("table", TABLES)
def test_each_of_14_retained_relations_is_authenticated(current, table):
    assert len(TABLES) == 14
    with current.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
        with pytest.raises(ValueError):
            schema.verify_migration_catalog(connection, current.bindings["application"])
        connection.rollback()


@pytest.mark.parametrize(
    "mutation",
    [
        "CREATE TABLE aep.unknown_archive_object(value text)",
        "ALTER TABLE aep.workspace_suspensions ADD COLUMN unknown text",
        "ALTER TABLE aep.workspace_suspensions ALTER COLUMN target_state SET DEFAULT 'archived'",
        "ALTER TABLE aep.workspace_suspensions DROP CONSTRAINT workspace_suspension_target_state",
        "ALTER FUNCTION aep.workspace_only_head() SECURITY DEFINER",
        "GRANT UPDATE ON aep.workspace_suspensions TO PUBLIC",
        "CREATE TRIGGER unknown_archive_trigger BEFORE INSERT ON aep.workspace_suspensions FOR EACH ROW EXECUTE FUNCTION aep.check_workspace_suspension()",
        "INSERT INTO aep.application_migrations(version) VALUES(999)",
    ],
)
def test_unknown_or_changed_metadata_is_not_normalized(current, mutation):
    with current.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        connection.execute(mutation)
        with pytest.raises(ValueError):
            schema.verify_migration_catalog(connection, current.bindings["application"])
        connection.rollback()


def test_installed_source_gate_refuses_unadopted_registry(current):
    with current.connect() as connection:
        before = snapshot(connection, current)
        with pytest.raises(ValueError, match="workspace_archive_registration"):
            schema._fixed_inventory()
        with pytest.raises(ValueError, match="workspace_archive_registration"):
            schema.verify_installed_catalog(connection, current.bindings["application"])
        assert snapshot(connection, current) == before
