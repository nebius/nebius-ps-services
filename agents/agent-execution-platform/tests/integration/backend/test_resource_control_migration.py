"""Historical M70 mechanics and the M71 handoff; no resource producer qualification."""

import importlib
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
import pytest
from psycopg import sql
from tests.integration.backend import test_model_qualification as operations
from tests.integration.backend import test_project_model_configurations as drafts
from tests.integration.backend.test_c10_accounting_migration import retained, versions
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support import resource_control_schema as schema
from ai_support.db import resource_control_migration as migration
from ai_support.db.migrate import migrate
from ai_support.db.migration_inventory import application_inventory
from ai_support.db.resource_control_predecessor_schema import (
    _objects,
    verify_migration_catalog,
    verify_predecessor_catalog,
)

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")


def historical_m69(connection, ledger, binding, *, maximum=69):
    """Pretrial setup invokes only original registered units through M69."""
    for unit in application_inventory()[:maximum]:
        module, name = unit.entrypoint.split(":")
        getattr(importlib.import_module(module), name)(connection, ledger, binding["runtime_role"])
    if maximum == 69:
        verify_predecessor_catalog(connection, binding)


def original_database(*, maximum=69):
    database = OwnedDatabase()
    try:
        with patch(
            "ai_support.db.migrate.migrate_application",
            lambda connection, ledger, binding: historical_m69(
                connection, ledger, binding, maximum=maximum
            ),
        ):
            database.__enter__()
    except BaseException:
        database.close()
        raise
    return database


@pytest.fixture(scope="module")
def m70():
    """Exercise M70 drift and replay on the original prefix, before M71."""
    database = original_database(maximum=70)
    try:
        yield database
    finally:
        database.close()


@pytest.fixture(scope="module")
def predecessor():
    database = original_database()
    try:
        yield database
    finally:
        database.close()


def execute(database, connection):
    migration.migrate_resource_control(
        connection, LEDGER, database.bindings["application"]["runtime_role"]
    )


def test_fresh_ordinary_m70_catalog_with_independent_oracles(m70):
    assert [row[0] for row in versions(m70)] == list(range(1, 71))
    selected = m70.bindings["application"]
    assert m70.observe(
        "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,r.rolname "
        "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "JOIN pg_roles r ON r.oid=c.relowner WHERE n.nspname='aep' "
        "AND c.relkind='r' AND left(c.relname,17)='resource_control_' ORDER BY c.relname"
    ) == [(name, True, True, selected["owner_role"]) for name in sorted(schema.TABLES)]
    assert m70.observe(
        "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
        "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' "
        "AND left(c.relname,17)='resource_control_' AND NOT t.tgisinternal"
    ) == [(37,)]
    assert m70.observe(
        "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
        "WHERE n.nspname='aep' AND left(p.proname,17)='resource_control_'"
    ) == [(5,)]
    with m70.connect() as connection:
        verify_migration_catalog(connection, selected)
    for domain in ("knowledge_db", "memory_db"):
        assert m70.observe(
            "SELECT max(version) FROM aep." + domain.removesuffix("_db") + "_migrations",
            domain=domain,
        ) == [(3,)]


@pytest.fixture
def pre_enrollment_api(monkeypatch):
    """Expose the actual live child at ordinary pytest fixture boundaries."""
    database = original_database(maximum=66)
    protocol = None
    try:
        protocol = drafts.protocol.__wrapped__(database, monkeypatch, SimpleNamespace(param=True))
        yield database, protocol, next(protocol)
    finally:
        try:
            if protocol is not None:
                protocol.close()
        finally:
            database.close()


def test_populated_m69_upgrade_and_verify_only_replay(pre_enrollment_api, monkeypatch):
    database, protocol, trial = pre_enrollment_api
    # Real product HTTP requests create a retained M47 operation before the
    # migration trial. Identity/approval provisioning belongs to the fixture.
    try:
        candidate = operations.candidate(trial)
        result = operations.post(trial, candidate, "validate")
        assert result.status_code == 202 and result.json()["state"] == "succeeded", (
            result.status_code,
            result.json().get("code"),
        )
    finally:
        protocol.close()
    assert database.observe("SELECT count(*) FROM aep.project_model_operations")[0][0] > 0
    # Complete the genuine pre-enrollment row fixture through original M69.
    with database.connect() as connection:
        for unit in application_inventory()[66:69]:
            module, name = unit.entrypoint.split(":")
            getattr(importlib.import_module(module), name)(
                connection, LEDGER, database.bindings["application"]["runtime_role"]
            )
        verify_predecessor_catalog(connection, database.bindings["application"])
    before, rows = versions(database), retained(database)
    assert [row[0] for row in before] == list(range(1, 70))
    # Exercise the numbered M70 owner directly. The ordinary dispatcher
    # advances to M71 and must never stand in for an M70 replay.
    with database.connect() as connection:
        execute(database, connection)
    after = versions(database)
    assert after[:-1] == before and after[-1][0] == 70
    assert retained(database) == rows
    with monkeypatch.context() as replay:
        replay.setattr(schema, "DDL", (sql.SQL("SELECT 1/0"),))
        with database.connect() as connection:
            execute(database, connection)
    assert versions(database) == after and retained(database) == rows

    migrate(database.migration_urls, database.bindings)
    advanced = versions(database)
    assert advanced[:-1] == after and advanced[-1][0] == 71
    assert retained(database) == rows
    with (
        pytest.raises(ValueError, match="^resource_control_migration$"),
        database.connect() as connection,
    ):
        execute(database, connection)
    migrate(database.migration_urls, database.bindings)
    assert versions(database) == advanced and retained(database) == rows


@pytest.mark.parametrize("fault", ["ddl", "catalog", "ledger", "outer"])
def test_failure_rolls_back_c5_but_preserves_caller_work_and_retry(predecessor, monkeypatch, fault):
    database = predecessor
    before, rows = versions(database), retained(database)
    actual = migration.verify_migration_catalog

    def reject(connection, binding):
        actual(connection, binding)
        raise RuntimeError("declared catalog refusal")

    class LedgerFault:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, statement, *args, **kwargs):
            text = (
                statement.as_string(self.connection)
                if isinstance(statement, sql.Composable)
                else statement
            )
            if text.startswith("INSERT INTO") and "application_migrations" in text:
                raise RuntimeError("declared ledger refusal")
            return self.connection.execute(statement, *args, **kwargs)

    with database.connect() as connection:
        try:
            connection.execute("CREATE TEMP TABLE caller_work(value integer)")
            connection.execute("INSERT INTO caller_work VALUES (1)")
            with monkeypatch.context() as injected:
                if fault == "catalog":
                    injected.setattr(migration, "verify_migration_catalog", reject)
                elif fault == "ddl":
                    injected.setattr(schema, "DDL", (*schema.DDL[:3], sql.SQL("SELECT 1/0")))
                with pytest.raises((RuntimeError, psycopg.Error)):
                    if fault == "outer":
                        with connection.transaction():
                            execute(database, connection)
                            raise RuntimeError("declared caller rollback")
                    else:
                        execute(
                            database, LedgerFault(connection) if fault == "ledger" else connection
                        )
            assert connection.execute("SELECT value FROM caller_work").fetchall() == [(1,)]
            assert connection.execute(
                "SELECT version FROM aep.application_migrations ORDER BY version"
            ).fetchall() == [(n,) for n in range(1, 70)]
            assert _objects(connection) == ([], [], [])
            execute(database, connection)
            verify_migration_catalog(connection, database.bindings["application"])
            assert connection.execute(
                "SELECT max(version) FROM aep.application_migrations"
            ).fetchone() == (70,)
        finally:
            connection.rollback()
    assert versions(database) == before and retained(database) == rows


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE aep.resource_control_collision(id integer)",
        "CREATE VIEW aep.resource_control_collision AS SELECT 1 AS id",
        "CREATE SEQUENCE aep.resource_control_collision",
        "CREATE TYPE aep.resource_control_collision AS ENUM ('x')",
        "CREATE FUNCTION aep.resource_control_collision() RETURNS integer LANGUAGE sql AS 'SELECT 1'",
    ],
)
def test_partial_or_colliding_reserved_objects_refuse_before_ddl(
    predecessor, monkeypatch, statement
):
    monkeypatch.setattr(schema, "DDL", (sql.SQL("SELECT 1/0"),))
    before = versions(predecessor)
    with pytest.raises(ValueError), predecessor.connect() as connection:
        connection.execute(statement)
        execute(predecessor, connection)
    assert versions(predecessor) == before


@pytest.mark.parametrize("fault", ["missing", "ahead", "wrong_ledger", "runtime", "wrong_domain"])
def test_wrong_prefix_or_authority_refuses_before_ddl(m70, monkeypatch, fault):
    monkeypatch.setattr(schema, "DDL", (sql.SQL("SELECT 1/0"),))
    domain = "knowledge_db" if fault == "wrong_domain" else "application_db"
    before = versions(m70)
    with (
        pytest.raises((ValueError, psycopg.Error)),
        m70.connect(domain, runtime=fault == "runtime") as connection,
    ):
        if fault == "missing":
            connection.execute("DELETE FROM aep.application_migrations WHERE version=69")
        elif fault == "ahead":
            connection.execute("INSERT INTO aep.application_migrations(version) VALUES (71)")
        migration.migrate_resource_control(
            connection,
            sql.Identifier("aep", "domain_enrollment_head") if fault == "wrong_ledger" else LEDGER,
            m70.bindings[domain.removesuffix("_db")]["runtime_role"],
        )
    assert versions(m70) == before


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.resource_control_requests NO FORCE ROW LEVEL SECURITY",
        "ALTER TABLE aep.resource_control_requests DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.resource_control_requests ADD COLUMN surprise text",
        "CREATE POLICY surprise ON aep.resource_control_requests USING(true)",
        "GRANT SELECT ON aep.resource_control_requests TO PUBLIC",
        "CREATE INDEX surprise ON aep.resource_control_requests(request_id)",
        "CREATE TYPE aep.resource_control_extra AS ENUM('x')",
        "CREATE FUNCTION aep.resource_control_extra() RETURNS integer LANGUAGE sql AS 'SELECT 1'",
        "ALTER TABLE aep.project_model_operations DISABLE TRIGGER enrollment_guard",
    ],
)
def test_current_catalog_drift_refuses_replay(m70, statement):
    before = versions(m70)
    with m70.connect() as connection:
        try:
            connection.execute(statement)
            with pytest.raises(ValueError):
                execute(m70, connection)
        finally:
            connection.rollback()
    assert versions(m70) == before


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.resource_control_requests DROP CONSTRAINT resource_control_requests_root_fkey",
        "ALTER TABLE aep.resource_control_requests ALTER CONSTRAINT resource_control_requests_root_fkey DEFERRABLE INITIALLY DEFERRED",
        "ALTER TABLE aep.resource_control_requests ALTER COLUMN request_bytes DROP NOT NULL",
        "ALTER TABLE aep.resource_control_requests DISABLE TRIGGER USER",
        "ALTER POLICY scoped ON aep.resource_control_requests USING(true)",
        "ALTER FUNCTION aep.resource_control_json(bytea) SECURITY DEFINER",
        "ALTER FUNCTION aep.resource_control_json(bytea) SET search_path=public",
        "CREATE OR REPLACE FUNCTION aep.resource_control_json(bytea) RETURNS jsonb LANGUAGE sql IMMUTABLE AS 'SELECT NULL::jsonb'",
        "GRANT EXECUTE ON FUNCTION aep.resource_control_json(bytea) TO PUBLIC",
    ],
)
def test_exact_c5_declarations_refuse_mutation_on_replay(m70, statement):
    before = versions(m70)
    with m70.connect() as connection:
        try:
            connection.execute(statement)
            with pytest.raises(ValueError):
                execute(m70, connection)
        finally:
            connection.rollback()
    assert versions(m70) == before


@pytest.mark.parametrize(
    "grant",
    [
        "GRANT SELECT ON aep.resource_control_requests TO {}",
        "GRANT SELECT(request_bytes) ON aep.resource_control_requests TO {}",
        "GRANT EXECUTE ON FUNCTION aep.resource_control_json(bytea) TO {}",
    ],
)
def test_runtime_receives_no_new_c5_authority(m70, grant):
    with m70.connect() as connection:
        try:
            connection.execute(
                sql.SQL(grant).format(sql.Identifier(m70.bindings["application"]["runtime_role"]))
            )
            with pytest.raises(ValueError):
                execute(m70, connection)
        finally:
            connection.rollback()


def test_predecessor_m69_drift_refuses_before_any_c5_ddl(predecessor, monkeypatch):
    monkeypatch.setattr(schema, "DDL", (sql.SQL("SELECT 1/0"),))
    before = versions(predecessor)
    with predecessor.connect() as connection:
        try:
            connection.execute(
                "ALTER TABLE aep.project_model_operations DISABLE TRIGGER enrollment_guard"
            )
            with pytest.raises(ValueError):
                execute(predecessor, connection)
            assert _objects(connection) == ([], [], [])
        finally:
            connection.rollback()
    assert versions(predecessor) == before
