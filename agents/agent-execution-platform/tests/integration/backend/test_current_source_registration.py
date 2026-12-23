"""Historical M71 and current catalog mechanics; fixtures confer no authority."""

import copy
from unittest.mock import patch

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.fixtures import installation_schema_m71 as installation_schema
from tests.fixtures.domain_enrollment import authority, command, synthetic_transition
from tests.fixtures.installation_schema_m71 import synthetic_projection
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase
from tests.integration.backend.test_resource_control_migration import (
    historical_m69,
    original_database,
)

from ai_support.db import current_source_registration as migration
from ai_support.db import current_source_registration_schema as numbered
from ai_support.db.application_migrations import migrate_application
from ai_support.deployment_control.installation_domain_profiles import DomainProfile
from ai_support.domain_budgets import current_source_schema as component
from ai_support.domain_budgets.current_source_migration import apply_ordinary_source_forward

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")
# Accepted delta: 8 function/ACL statements + 25 replaced and 30 new guards +
# 47 owner policies + 4 metadata guards. The only subsequent write appends 71.
DDL_WRITES = 114


class RuntimeDatabase(OwnedDatabase):
    def __init__(self, runtime, **kwargs):
        super().__init__(**kwargs)
        self.selected_runtime = runtime

    def domain_binding(self, domain, prefix):
        binding = super().domain_binding(domain, prefix)
        if domain == "application_db":
            binding["runtime_role"] = self.selected_runtime
        return binding


@pytest.fixture(scope="module", params=["application_runtime", "tenant_runtime_02"])
def runtime_predecessor(request):
    database = RuntimeDatabase(request.param)
    try:
        # Fixture setup uses only unchanged registered historical units, never
        # current creation followed by ledger truncation or a verifier bypass.
        with patch(
            "ai_support.db.migrate.migrate_application",
            lambda connection, ledger, binding: historical_m69(
                connection, ledger, binding, maximum=70
            ),
        ):
            database.__enter__()
        yield database
    finally:
        database.close()


@pytest.fixture(scope="module", params=["application_runtime", "tenant_runtime_02"])
def runtime_installed(request):
    projection = synthetic_projection({})
    with RuntimeDatabase(request.param, migrate_schemas=False) as database:
        with database.connect() as connection:
            installation_schema.lock_schema(connection)
            installation_schema.create_schema(
                connection, database.bindings["application"], projection
            )
        yield database, projection


@pytest.fixture(scope="module")
def predecessor():
    database = original_database(maximum=70)
    try:
        yield database
    finally:
        database.close()


@pytest.fixture(scope="module")
def fresh():
    with OwnedDatabase() as database:
        yield database


@pytest.fixture(scope="module")
def installed():
    projection = synthetic_projection({})
    with OwnedDatabase(migrate_schemas=False) as database:
        with database.connect() as connection:
            installation_schema.lock_schema(connection)
            installation_schema.create_schema(
                connection, database.bindings["application"], projection
            )
        yield database, projection


@pytest.fixture(scope="module")
def reader_database():
    from tests.fixtures.current_source_registration import current_database

    with current_database() as selected:
        yield selected


def test_current_reader_captures_all_30_sources_without_changing_originals(
    reader_database, monkeypatch
):
    from tests.fixtures.current_source_registration import source_lease
    from tests.integration.backend.test_ordinary_source_forward import installed_records

    from ai_support.deployment_control import c10_source_footprint as footprint
    from ai_support.deployment_control import c10_source_guard as guard

    database, selected = reader_database
    with database.connect() as connection:
        before = installed_records(connection)
    with source_lease(monkeypatch, database, selected) as (connection, owner, lease):
        captured = footprint._capture_current(owner, lease)
        assert len(captured.row_counts) == 30
        assert tuple(name for name, _ in captured.row_counts) == footprint._NAMES
        assert dict(captured.row_counts) == {
            name: connection.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
            for name in footprint._NAMES
        }
        assert installed_records(connection) == before
        assert connection.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
        guard._assert_current(owner, lease)
    with database.connect() as connection:
        assert installed_records(connection) == before


@pytest.mark.parametrize("relation_index", range(34))
def test_current_reader_fresh_entry_precedes_schema_lock(
    reader_database, monkeypatch, relation_index
):
    from tests.fixtures.current_source_registration import mechanics_owner

    from ai_support.deployment_control import c10_source_guard as guard
    from ai_support.domain_budgets.enrollment_guard import HELD_SQL

    database, selected = reader_database
    relation = (*guard._NAMES, *guard._LATER)[relation_index]
    with psycopg.connect(database.migration_urls["application_db"]) as connection:
        connection.execute(
            sql.SQL("SET LOCAL ROLE {}").format(
                sql.Identifier(database.bindings["application"]["owner_role"])
            )
        )
        connection.execute(f"LOCK TABLE {relation} IN ACCESS SHARE MODE")
        owner = mechanics_owner(monkeypatch, database, connection, selected)
        with pytest.raises(ValueError, match="guard_order"):
            guard._enter_current(owner)
        assert owner._current_source_lease is None
        assert connection.execute(HELD_SQL, ("aep.foundation.migration",)).fetchone() == (False,)


@pytest.mark.parametrize("fault", ["m69", "m70", "postconditions", "checksum", "origin"])
def test_current_reader_refuses_stale_originals_without_source_locks(
    reader_database, monkeypatch, fault
):
    from tests.fixtures.current_source_registration import mechanics_owner

    from ai_support.deployment_control import c10_source_guard as guard

    database, selected = reader_database
    changed = copy.deepcopy(selected)
    if fault in ("m69", "m70"):
        version = 69 if fault == "m69" else 70
        changed["origin"].update(target_version=version, postconditions_version=version - 50)
        changed["units"] = changed["units"][:version]
    elif fault == "postconditions":
        changed["origin"]["postconditions_version"] = 20
    elif fault == "checksum":
        changed["units"][-1]["checksum"] = "0" * 64
    else:
        changed["origin"]["wheel_sha256"] = "0" * 64
    with psycopg.connect(database.migration_urls["application_db"]) as connection:
        connection.execute("SELECT 1")
        owner = mechanics_owner(monkeypatch, database, connection, changed)
        with pytest.raises(ValueError, match="unresolved"):
            guard._enter_current(owner)
        assert owner._current_source_lease is None
        assert connection.execute(
            "SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='relation' AND mode='ShareLock'"
        ).fetchone() == (0,)
        assert connection.execute(
            "SELECT origin FROM aep.application_schema_origin"
        ).fetchone() == (selected["origin"],)


def test_current_reader_savepoint_loss_never_reacquires_guards(reader_database, monkeypatch):
    from tests.fixtures.current_source_registration import source_lease

    from ai_support.deployment_control import c10_source_guard as guard
    from ai_support.domain_budgets.enrollment_guard import HELD_SQL

    database, selected = reader_database
    original_lock = guard.lock_schema

    def checkpoint(connection):
        connection.execute("SAVEPOINT before_current_sources")
        original_lock(connection)

    monkeypatch.setattr(guard, "lock_schema", checkpoint)
    with source_lease(monkeypatch, database, selected) as (connection, owner, lease):
        connection.execute("ROLLBACK TO SAVEPOINT before_current_sources")
        with pytest.raises(ValueError, match="guard_missing"):
            guard._assert_current(owner, lease)
        assert connection.execute(HELD_SQL, (guard.LOCK_NAME,)).fetchone() == (False,)
        assert connection.execute(
            "SELECT count(*) FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='relation' AND mode='ShareLock'"
        ).fetchone() == (0,)


def test_current_schema_does_not_authenticate_a_supplied_owner(reader_database):
    from types import SimpleNamespace

    from ai_support.deployment_control import c10_source_guard as guard

    database, _ = reader_database
    with psycopg.connect(database.migration_urls["application_db"]) as connection:
        owner = SimpleNamespace(
            _opened_connection=connection, _current_source_connection=connection
        )
        with pytest.raises(ValueError, match="owner_unavailable"):
            guard._enter_current(owner)


def apply(database, connection):
    migration.migrate_current_source(
        connection, LEDGER, database.bindings["application"]["runtime_role"]
    )


def versions(connection):
    return connection.execute(
        "SELECT * FROM aep.application_migrations ORDER BY version"
    ).fetchall()


class WriteBoundary:
    def __init__(self, connection, fail_after=None):
        self.connection = connection
        self.fail_after = fail_after
        self.writes = []

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def execute(self, statement, *args, **kwargs):
        result = self.connection.execute(statement, *args, **kwargs)
        text = (
            statement.as_string(self.connection)
            if isinstance(statement, sql.Composable)
            else statement
        )
        if text.lstrip().split(None, 1)[0] in {
            "CREATE",
            "DROP",
            "ALTER",
            "GRANT",
            "REVOKE",
            "INSERT",
            "UPDATE",
            "DELETE",
            "TRUNCATE",
        }:
            self.writes.append(text)
            if len(self.writes) == self.fail_after:
                raise RuntimeError("declared registration write boundary")
        return result


def test_exact_m70_suffix_appends_last_and_replays_without_write(predecessor):
    with predecessor.connect() as connection:
        try:
            before = versions(connection)
            assert [r[0] for r in before] == list(range(1, 71))
            observed = WriteBoundary(connection)
            apply(predecessor, observed)
            assert len(observed.writes) == DDL_WRITES + 1
            assert observed.writes[-1].startswith('INSERT INTO "aep"."application_migrations"')
            after = versions(connection)
            assert after[:70] == before and [r[0] for r in after] == list(range(1, 72))
            observed.writes.clear()
            apply(predecessor, observed)
            assert observed.writes == [] and versions(connection) == after
            numbered.verify_migration_catalog(connection, predecessor.bindings["application"])
        finally:
            connection.rollback()


def test_current_fresh_dispatch_matches_profile_and_other_domains_unchanged(fresh):
    profile = DomainProfile("application_db", "application", "schema:aep-schema", 71, 21)
    with fresh.connect() as connection:
        assert [r[0] for r in versions(connection)] == list(range(1, profile.target_version + 1))
        connection.execute("SET LOCAL search_path=pg_catalog")
        installation_schema.verify_application_catalog(connection, fresh.bindings["application"])
    for domain in ("knowledge_db", "memory_db"):
        with fresh.connect(domain) as connection:
            ledger = fresh.bindings[domain.removesuffix("_db")]["migration_ledger"]
            assert connection.execute(
                sql.SQL("SELECT version FROM {} ORDER BY version").format(
                    sql.Identifier(*ledger.split("."))
                )
            ).fetchall() == [(1,), (2,), (3,)]


@pytest.mark.parametrize("after", range(1, DDL_WRITES + 2))
def test_failure_after_each_write_preserves_caller_and_exact_predecessor(predecessor, after):
    with predecessor.connect() as connection:
        try:
            connection.execute("CREATE TEMP TABLE caller_marker (value integer)")
            connection.execute("INSERT INTO caller_marker VALUES (42)")
            before = versions(connection)
            observed = WriteBoundary(connection, after)
            with pytest.raises(RuntimeError, match="declared registration write boundary"):
                apply(predecessor, observed)
            assert len(observed.writes) == after
            assert connection.execute("SELECT value FROM pg_temp.caller_marker").fetchall() == [
                (42,)
            ]
            assert versions(connection) == before
            component._verify_catalog(
                connection,
                predecessor.bindings["application"],
                component.PREDECESSOR_CATALOG_SHA256,
            )
        finally:
            connection.rollback()


def test_final_numbered_verification_failure_rolls_back_all_changes(predecessor, monkeypatch):
    actual = migration.verify_migration_catalog

    def fail(*args):
        actual(*args)
        raise RuntimeError("declared final verification failure")

    monkeypatch.setattr(migration, "verify_migration_catalog", fail)
    with predecessor.connect() as connection:
        try:
            before = versions(connection)
            with pytest.raises(RuntimeError, match="declared final"):
                apply(predecessor, connection)
            assert versions(connection) == before
            component._verify_catalog(
                connection,
                predecessor.bindings["application"],
                component.PREDECESSOR_CATALOG_SHA256,
            )
        finally:
            connection.rollback()


@pytest.mark.parametrize(
    "fault", ["behind", "ahead", "gap", "c5_body", "c5_acl", "partial", "foreign_origin"]
)
def test_nonexact_predecessor_refuses_without_repair(predecessor, fault):
    with predecessor.connect() as connection:
        try:
            if fault == "behind":
                connection.execute("DELETE FROM aep.application_migrations WHERE version=70")
            elif fault == "ahead":
                connection.execute("INSERT INTO aep.application_migrations(version) VALUES (72)")
            elif fault == "gap":
                connection.execute("DELETE FROM aep.application_migrations WHERE version=69")
            elif fault == "c5_body":
                connection.execute(
                    "CREATE OR REPLACE FUNCTION aep.resource_control_json(bytea) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$SELECT '{}'::jsonb$$"
                )
            elif fault == "c5_acl":
                connection.execute(
                    sql.SQL("GRANT SELECT ON aep.resource_control_roots TO {}").format(
                        sql.Identifier(predecessor.bindings["application"]["runtime_role"])
                    )
                )
            elif fault == "partial":
                connection.execute(
                    "CREATE FUNCTION aep.ordinary_source_head_guard() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN RETURN NEW; END$$"
                )
            else:
                # Negative foreign-original marker only, not authenticated M70.
                connection.execute(
                    "CREATE TABLE aep.application_schema_origin(singleton boolean PRIMARY KEY, origin jsonb)"
                )
                connection.execute(
                    "INSERT INTO aep.application_schema_origin VALUES(true,%s)",
                    (Jsonb({"target_version": 70, "postconditions_version": 20}),),
                )
            before = versions(connection)
            observed = WriteBoundary(connection)
            with pytest.raises(ValueError):
                apply(predecessor, observed)
            assert observed.writes == [] and versions(connection) == before
            if fault == "foreign_origin":
                assert connection.execute(
                    "SELECT origin FROM aep.application_schema_origin"
                ).fetchall() == [({"target_version": 70, "postconditions_version": 20},)]
        finally:
            connection.rollback()


@pytest.mark.parametrize("table", ["head", "operations", "tail"])
def test_populated_initial_metadata_is_not_converted(predecessor, table):
    with predecessor.connect() as connection:
        try:
            if table == "head":
                synthetic_transition(connection, authority(), command(authority()))
            elif table == "operations":
                connection.execute(
                    "INSERT INTO aep.domain_enrollment_operations VALUES ('enroll','fixture-operation',%s)",
                    (b"{}",),
                )
            else:
                connection.execute("INSERT INTO aep.domain_enrollment_tail VALUES (1,%s)", (b"{}",))
            before = versions(connection)
            with pytest.raises(ValueError, match="current_source_nonempty"):
                apply(predecessor, connection)
            assert versions(connection) == before
            assert connection.execute(
                sql.SQL("SELECT count(*) FROM aep.{}").format(
                    sql.Identifier("domain_enrollment_" + table)
                )
            ).fetchone() == (1,)
        finally:
            connection.rollback()


def test_real_runtime_role_cannot_enter_migration(predecessor):
    with predecessor.connect(runtime=True) as connection:
        connection.execute("SELECT 1")
        with pytest.raises(ValueError, match="domain_enrollment_forward"):
            apply(predecessor, connection)


def test_current_fixture_originals_match_profile_and_are_immutable(installed):
    database, projection = installed
    profile = DomainProfile("application_db", "application", "schema:aep-schema", 71, 21)
    with database.connect() as connection:
        installation_schema.verify_schema(connection, database.bindings["application"], projection)
        assert (
            projection["origin"]["target_version"] == profile.target_version
            and projection["origin"]["postconditions_version"] == profile.postconditions_version
        )
        assert connection.execute(
            "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
        ).fetchall() == [(u["version"], u["checksum"]) for u in projection["units"]]
        with (
            pytest.raises(psycopg.Error, match="Immutable schema provenance"),
            connection.transaction(),
        ):
            connection.execute("UPDATE aep.application_schema_origin SET origin='{}'")
        before = versions(connection)
        observed = WriteBoundary(connection)
        migrate_application(observed, LEDGER, database.bindings["application"])
        installation_schema.verify_schema(observed, database.bindings["application"], projection)
        assert observed.writes == [] and versions(connection) == before


@pytest.mark.parametrize("fault", ["target", "postconditions", "checksum", "origin", "constraint"])
def test_stale_or_altered_originals_refuse_without_mutation(installed, fault):
    database, projection = installed
    expected = copy.deepcopy(projection)
    with database.connect() as connection:
        try:
            if fault == "target":
                expected["origin"]["target_version"] = 70
            elif fault == "postconditions":
                expected["origin"]["postconditions_version"] = 20
            elif fault == "checksum":
                expected["units"][-1]["checksum"] = "0" * 64
            elif fault == "origin":
                expected["origin"]["wheel_sha256"] = "0" * 64
            else:
                connection.execute(
                    "ALTER TABLE aep.application_migration_checksums DROP CONSTRAINT application_migration_checksums_version_check"
                )
                connection.execute(
                    "ALTER TABLE aep.application_migration_checksums ADD CONSTRAINT application_migration_checksums_version_check CHECK(version BETWEEN 1 AND 70) NOT VALID"
                )
            before = (
                connection.execute("SELECT origin FROM aep.application_schema_origin").fetchall(),
                connection.execute(
                    "SELECT * FROM aep.application_migration_checksums ORDER BY version"
                ).fetchall(),
            )
            with pytest.raises(ValueError):
                installation_schema.verify_schema(
                    connection, database.bindings["application"], expected
                )
            assert (
                connection.execute("SELECT origin FROM aep.application_schema_origin").fetchall(),
                connection.execute(
                    "SELECT * FROM aep.application_migration_checksums ORDER BY version"
                ).fetchall(),
            ) == before
        finally:
            connection.rollback()


def test_alternate_runtime_suffix_and_component_preserve_exact_role_binding(runtime_predecessor):
    database = runtime_predecessor
    selected = database.bindings["application"]
    with database.connect() as connection:
        try:
            before = versions(connection)
            assert [row[0] for row in before] == list(range(1, 71))
            apply_ordinary_source_forward(connection, selected)
            component.verify_ordinary_source_forward(connection, selected)
            assert versions(connection) == before
        finally:
            connection.rollback()
    with database.connect() as connection:
        try:
            observed = WriteBoundary(connection)
            apply(database, observed)
            assert len(observed.writes) == DDL_WRITES + 1
            numbered.verify_migration_catalog(connection, selected)
            after = versions(connection)
            observed.writes.clear()
            apply(database, observed)
            assert observed.writes == [] and versions(connection) == after
            assert connection.execute(
                "SELECT encode(tgargs,'hex') FROM pg_trigger WHERE "
                "tgrelid='aep.local_attempts'::regclass AND tgname='runtime_guard'"
            ).fetchone() == ((selected["runtime_role"].encode() + b"\0").hex(),)
        finally:
            connection.rollback()


def test_alternate_runtime_fresh_originals_and_replay(runtime_installed):
    database, projection = runtime_installed
    with database.connect() as connection:
        installation_schema.verify_schema(connection, database.bindings["application"], projection)
        before = versions(connection)
        observed = WriteBoundary(connection)
        migrate_application(observed, LEDGER, database.bindings["application"])
        installation_schema.verify_schema(observed, database.bindings["application"], projection)
        assert observed.writes == [] and versions(connection) == before


@pytest.mark.parametrize("fault", ["role", "arity", "function"])
def test_runtime_trigger_substitution_refuses_before_registration(runtime_predecessor, fault):
    database = runtime_predecessor
    runtime = database.bindings["application"]["runtime_role"]
    with database.connect() as connection:
        try:
            function = "local_auth_journal_guard" if fault == "function" else "local_auth_guard"
            args = (
                sql.SQL("")
                if fault == "arity"
                else sql.Literal("other_runtime" if fault == "role" else runtime)
            )
            connection.execute("DROP TRIGGER runtime_guard ON aep.local_attempts")
            connection.execute(
                sql.SQL(
                    "CREATE TRIGGER runtime_guard BEFORE INSERT OR UPDATE ON aep.local_attempts "
                    "FOR EACH ROW EXECUTE FUNCTION aep.{}({})"
                ).format(sql.Identifier(function), args)
            )
            query = "SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE tgrelid='aep.local_attempts'::regclass AND tgname='runtime_guard'"
            before = connection.execute(query).fetchone(), versions(connection)
            observed = WriteBoundary(connection)
            with pytest.raises(ValueError, match="source_catalog_trigger_role"):
                apply(database, observed)
            assert observed.writes == []
            assert (connection.execute(query).fetchone(), versions(connection)) == before
        finally:
            connection.rollback()
