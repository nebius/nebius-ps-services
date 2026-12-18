"""Declared fresh M72 SQL mechanics; synthetic context is not signed installation.

This module is prepared separately from source-unit proof. Its TLS PostgreSQL
fixture setup and injected failures do not establish original producer authority.
"""

import copy
from contextlib import contextmanager

import pytest
from psycopg import sql
from tests.fixtures.installation_database import TLSDatabaseFixture, synthetic_payload
from tests.fixtures.installation_schema import synthetic_application_context

from ai_support.db.application_installation_migrations import migrate_fresh_application
from ai_support.db.installation_schema import (
    APPLICATION_RELATIONS,
    create_schema,
    lock_schema,
    verify_schema,
)

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")


class Boundary:
    """Passive statement classification; does not log SQL values or alter effects."""

    def __init__(self, connection, fail=None):
        self.connection, self.fail = connection, fail
        self.effects = []

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def execute(self, query, *args, **kwargs):
        text = query if isinstance(query, str) else query.as_string(self.connection)
        if not text.lstrip().upper().startswith(("SELECT", "SHOW", "SET LOCAL")):
            self.effects.append(text.split()[0])
        result = self.connection.execute(query, *args, **kwargs)
        # Each injection follows the actual product-owned statement, in its TX.
        needles = {
            "archive_ddl": "ADD COLUMN target_state",
            "archive_ledger": 'INSERT INTO "aep"."application_migrations" (version) VALUES (72)',
            "provenance": "INSERT INTO aep.application_schema_origin",
            "final_verifier": "SELECT singleton,origin FROM aep.application_schema_origin",
        }
        if self.fail in needles and needles[self.fail] in text:
            raise ValueError("declared_archive_installation_fault")
        return result

    @contextmanager
    def cursor(self, *args, **kwargs):
        with self.connection.cursor(*args, **kwargs) as cursor:
            outer = self

            class Cursor:
                def executemany(self, query, values):
                    result = cursor.executemany(query, values)
                    if outer.fail == "checksum" and query.startswith(
                        "INSERT INTO aep.application_migration_checksums"
                    ):
                        raise ValueError("declared_archive_installation_fault")
                    return result

                def __getattr__(self, name):
                    return getattr(cursor, name)

            yield Cursor()


@pytest.fixture
def fresh():
    with TLSDatabaseFixture(migrate_schemas=False) as database:
        payload = synthetic_payload(database)
        yield database, payload, synthetic_application_context(payload)


def test_fresh_72_complete_relations_provenance_and_internal_read_only_replay(fresh):
    database, payload, context = fresh
    with database.connect() as connection:
        lock_schema(connection)
        create_schema(connection, payload, context)
        verify_schema(connection, payload["binding"], payload["schema"])
    with database.connect() as connection:
        lock_schema(connection)
        assert connection.execute(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ).fetchall() == [(v,) for v in range(1, 73)]
        assert connection.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relkind IN ('r','p','v','m','f') ORDER BY c.relname"
        ).fetchall() == [(n,) for n in APPLICATION_RELATIONS]
        observed = Boundary(connection)
        migrate_fresh_application(observed, LEDGER, payload, context)
        assert observed.effects == []
    with database.connect() as connection, pytest.raises(ValueError):
        create_schema(connection, payload, context)


@pytest.mark.parametrize(
    "stage", ["archive_ddl", "archive_ledger", "checksum", "provenance", "final_verifier"]
)
def test_each_late_failure_rolls_back_the_entire_fresh_transaction(fresh, stage):
    database, payload, context = fresh
    with (
        pytest.raises(ValueError, match="declared_archive_installation_fault"),
        database.connect() as connection,
    ):
        lock_schema(connection)
        create_schema(Boundary(connection, stage), payload, context)
    with database.connect() as connection:
        assert connection.execute("SELECT to_regnamespace('aep')").fetchone() == (None,)


@pytest.mark.parametrize(
    "fault", ["unknown_relation", "function", "rls", "privilege", "checksum", "provenance"]
)
def test_installed_drift_refuses_current_observation(fresh, fault):
    database, payload, context = fresh
    with database.connect() as connection:
        lock_schema(connection)
        create_schema(connection, payload, context)
    with database.connect() as connection:
        if fault == "unknown_relation":
            connection.execute("CREATE TABLE aep.unknown_relation(id integer)")
        elif fault == "function":
            connection.execute(
                "CREATE FUNCTION aep.unknown_function() RETURNS integer LANGUAGE sql AS 'SELECT 1'"
            )
        elif fault == "rls":
            connection.execute("ALTER TABLE aep.workspace_suspensions NO FORCE ROW LEVEL SECURITY")
        elif fault == "privilege":
            connection.execute("GRANT SELECT ON aep.workspace_suspensions TO PUBLIC")
        elif fault == "checksum":
            connection.execute(
                "ALTER TABLE aep.application_migration_checksums DISABLE TRIGGER immutable_schema_origin"
            )
            connection.execute(
                "UPDATE aep.application_migration_checksums SET checksum=repeat('0',64) WHERE version=72"
            )
        else:
            connection.execute(
                "ALTER TABLE aep.application_schema_origin DISABLE TRIGGER immutable_schema_origin"
            )
            connection.execute(
                "UPDATE aep.application_schema_origin SET origin=jsonb_set(origin,'{wheel_sha256}',to_jsonb(repeat('0',64)))"
            )
    with database.connect() as connection, pytest.raises(ValueError):
        verify_schema(connection, payload["binding"], payload["schema"])


def test_partial_current_context_refuses_without_creating_schema(fresh):
    database, payload, context = fresh
    changed = copy.deepcopy(payload)
    changed["schema"]["units"].pop()
    with database.connect() as connection:
        with pytest.raises(ValueError):
            create_schema(connection, changed, context)
        assert connection.execute("SELECT to_regnamespace('aep')").fetchone() == (None,)
