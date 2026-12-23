"""Exact current M70+C5 source SQL mechanics; no signed/enrollment qualification."""

import copy

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.current_source_schema import current, predecessor
from tests.fixtures.domain_enrollment import authority, command, synthetic_transition
from tests.integration.backend.test_ordinary_source_forward import function_bodies, m69_database

from ai_support import resource_control_schema
from ai_support.db import installation_schema
from ai_support.domain_budgets import current_source_migration as migration
from ai_support.domain_budgets import current_source_schema as schema
from ai_support.domain_budgets.ordinary_source_migration import _NAMES

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module", params=[False, True], ids=["ordinary", "fixture-originals"])
def database(request):
    with predecessor(installed=request.param) as resource:
        yield resource


@pytest.fixture(scope="module")
def original_database():
    with predecessor(installed=True) as resource:
        yield resource


def retained(connection, projection):
    ledger = connection.execute(
        "SELECT * FROM aep.application_migrations ORDER BY version"
    ).fetchall()
    if projection is None:
        return ledger, None, None
    return (
        ledger,
        connection.execute(
            "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
        ).fetchall(),
        connection.execute("SELECT singleton,origin FROM aep.application_schema_origin").fetchall(),
    )


def verify(connection, binding, projection):
    if projection is None:
        schema.verify_ordinary_source_forward(connection, binding)
    else:
        schema.verify_current_schema(connection, binding, projection)


def test_exact_current_forward_replay_preserves_all_originals_and_c5(database, monkeypatch):
    resource, projection = database
    binding = resource.bindings["application"]
    with resource.connect() as connection:
        try:
            original = retained(connection, projection)
            assert [row[0] for row in original[0]] == list(range(1, 71))
            if projection is not None:
                assert original[1] == [
                    (row["version"], row["checksum"]) for row in projection["units"]
                ]
                assert original[2] == [(True, projection["origin"])]
            old_functions = function_bodies(connection)
            migration.apply_ordinary_source_forward(
                connection, binding, installation_projection=projection
            )
            verify(connection, binding, projection)
            new_functions = function_bodies(connection)
            assert {key: new_functions[key] for key in old_functions} == old_functions
            monkeypatch.setattr(
                migration, "_install", lambda *_: pytest.fail("replay executed DDL")
            )
            migration.apply_ordinary_source_forward(
                connection, binding, installation_projection=projection
            )
            assert retained(connection, projection) == original
            assert function_bodies(connection) == new_functions
            assert len(_NAMES) == 30
            assert not any(name.startswith("aep.resource_control_") for name in _NAMES)
            for table in resource_control_schema.TABLES:
                assert connection.execute(
                    "SELECT has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')",
                    (binding["runtime_role"], "aep." + table),
                ).fetchone() == (False,)
        finally:
            connection.rollback()


@pytest.mark.parametrize("phase", ["predecessor", "forwarded"])
@pytest.mark.parametrize(
    "fault",
    [
        "c5_rls",
        "c5_body",
        "c5_acl",
        "c5_trigger",
        "extra_relation",
        "extra_function",
        "source_policy",
        "partial_guard",
    ],
)
def test_complete_catalog_rejects_partial_or_altered_c5_without_repair(database, phase, fault):
    resource, projection = database
    binding = resource.bindings["application"]
    with resource.connect() as connection:
        try:
            if phase == "forwarded":
                migration.apply_ordinary_source_forward(
                    connection, binding, installation_projection=projection
                )
            if fault == "c5_rls":
                connection.execute(
                    "ALTER TABLE aep.resource_control_roots NO FORCE ROW LEVEL SECURITY"
                )
            elif fault == "c5_body":
                connection.execute(
                    "CREATE OR REPLACE FUNCTION aep.resource_control_json(bytea) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$SELECT '{}'::jsonb$$"
                )
            elif fault == "c5_acl":
                connection.execute(
                    sql.SQL("GRANT SELECT ON aep.resource_control_roots TO {}").format(
                        sql.Identifier(binding["runtime_role"])
                    )
                )
            elif fault == "c5_trigger":
                connection.execute(
                    "ALTER TABLE aep.resource_control_roots DISABLE TRIGGER resource_control_validate"
                )
            elif fault == "extra_relation":
                connection.execute(
                    "CREATE TABLE aep.undeclared_current_source (unexpected integer)"
                )
            elif fault == "extra_function":
                connection.execute(
                    "CREATE FUNCTION aep.undeclared_current_source() RETURNS integer LANGUAGE sql AS $$SELECT 1$$"
                )
            elif fault == "source_policy":
                if phase == "forwarded":
                    connection.execute(
                        "DROP POLICY ordinary_source_select ON aep.project_model_configurations"
                    )
                else:
                    connection.execute(
                        "CREATE POLICY undeclared_current_source ON aep.project_model_configurations USING (true)"
                    )
            elif phase == "predecessor":
                connection.execute(
                    "CREATE FUNCTION aep.ordinary_source_head_guard() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN RETURN NEW; END$$"
                )
            else:
                connection.execute(
                    "DROP TRIGGER ordinary_source_insert ON aep.domain_enrollment_tail"
                )
            before = retained(connection, projection), function_bodies(connection)
            with pytest.raises(ValueError):
                migration.apply_ordinary_source_forward(
                    connection, binding, installation_projection=projection
                )
            assert (retained(connection, projection), function_bodies(connection)) == before
        finally:
            connection.rollback()


@pytest.mark.parametrize("version", [69, 71])
def test_partial_or_ahead_ledger_refuses_before_candidate_ddl(database, version):
    resource, projection = database
    with resource.connect() as connection:
        try:
            if version == 69:
                connection.execute("DELETE FROM aep.application_migrations WHERE version=70")
            else:
                connection.execute("INSERT INTO aep.application_migrations(version) VALUES (71)")
            original = retained(connection, projection)
            with pytest.raises(ValueError, match="current_source_predecessor"):
                migration.apply_ordinary_source_forward(
                    connection, resource.bindings["application"], installation_projection=projection
                )
            assert retained(connection, projection) == original
            assert connection.execute(
                "SELECT to_regprocedure('aep.ordinary_source_head_guard()')"
            ).fetchone() == (None,)
        finally:
            connection.rollback()


def test_actual_m69_catalog_cannot_enter_current_component():
    with m69_database() as resource, resource.connect() as connection:
        with pytest.raises(ValueError, match="current_source_predecessor"):
            migration.apply_ordinary_source_forward(connection, resource.bindings["application"])
        assert connection.execute(
            "SELECT to_regclass('aep.resource_control_roots')"
        ).fetchone() == (None,)


@pytest.mark.parametrize("table", ["head", "operations", "tail"])
def test_nonempty_predecessor_metadata_refuses_without_conversion(database, table):
    resource, projection = database
    with resource.connect() as connection:
        try:
            # Explicit fixture setup only; no authentic enrollment is claimed.
            if table == "head":
                synthetic_transition(connection, authority(), command(authority()))
            elif table == "operations":
                connection.execute(
                    "INSERT INTO aep.domain_enrollment_operations VALUES ('enroll','fixture-operation',%s)",
                    (b"{}",),
                )
            else:
                connection.execute("INSERT INTO aep.domain_enrollment_tail VALUES (1,%s)", (b"{}",))
            before = retained(connection, projection)
            with pytest.raises(ValueError, match="current_source_nonempty"):
                migration.apply_ordinary_source_forward(
                    connection, resource.bindings["application"], installation_projection=projection
                )
            assert retained(connection, projection) == before
            assert (
                connection.execute(
                    sql.SQL("SELECT count(*) FROM aep.{}").format(
                        sql.Identifier("domain_enrollment_" + table)
                    )
                ).fetchone()[0]
                > 0
            )
            assert connection.execute(
                "SELECT to_regprocedure('aep.ordinary_source_head_guard()')"
            ).fetchone() == (None,)
        finally:
            connection.rollback()


@pytest.mark.parametrize("fault", ["ddl", "postcondition"])
def test_failed_forward_preserves_caller_work_and_all_originals(database, monkeypatch, fault):
    resource, projection = database
    with resource.connect() as connection:
        try:
            connection.execute("CREATE TEMP TABLE caller_marker (value integer)")
            connection.execute("INSERT INTO caller_marker VALUES (42)")
            original = retained(connection, projection), function_bodies(connection)
            if fault == "ddl":
                actual = migration._install

                def fail(*args):
                    actual(*args)
                    raise RuntimeError("declared candidate DDL failure")

                monkeypatch.setattr(migration, "_install", fail)
            else:
                name = (
                    "verify_current_schema"
                    if projection is not None
                    else "verify_ordinary_source_forward"
                )
                actual = getattr(migration, name)

                def fail(*args):
                    actual(*args)
                    raise RuntimeError("declared candidate final verification failure")

                monkeypatch.setattr(migration, name, fail)
            with pytest.raises(RuntimeError, match="declared candidate"):
                migration.apply_ordinary_source_forward(
                    connection, resource.bindings["application"], installation_projection=projection
                )
            assert connection.execute("SELECT value FROM pg_temp.caller_marker").fetchall() == [
                (42,)
            ]
            assert (retained(connection, projection), function_bodies(connection)) == original
            schema._verify_catalog(
                connection,
                resource.bindings["application"],
                schema.PREDECESSOR_INSTALLED_CATALOG_SHA256
                if projection is not None
                else schema.PREDECESSOR_CATALOG_SHA256,
            )
        finally:
            connection.rollback()


def test_wrong_role_is_active_and_cannot_reach_candidate_ddl(database):
    resource, projection = database
    with resource.connect(runtime=True) as connection:
        connection.execute("SELECT 1")
        binding = resource.bindings["application"]
        assert connection.info.transaction_status == psycopg.pq.TransactionStatus.INTRANS
        assert connection.execute("SELECT current_user,session_user").fetchone() == (
            binding["runtime_role"],
            binding["runtime_role"],
        )
        with pytest.raises(ValueError, match="domain_enrollment_forward"):
            migration.apply_ordinary_source_forward(
                connection, binding, installation_projection=projection
            )


@pytest.mark.parametrize("phase", ["predecessor", "forwarded"])
@pytest.mark.parametrize("fault", ["version", "checksum", "origin"])
def test_complete_expected_originals_refuse_changes(original_database, phase, fault):
    resource, projection = original_database
    changed = copy.deepcopy(projection)
    if fault == "version":
        changed["origin"]["target_version"], changed["origin"]["postconditions_version"] = 69, 19
    elif fault == "checksum":
        changed["units"][-1]["checksum"] = "0" * 64
    else:
        changed["origin"]["wheel_sha256"] = "0" * 64
    with resource.connect() as connection:
        try:
            binding = resource.bindings["application"]
            if phase == "forwarded":
                migration.apply_ordinary_source_forward(
                    connection, binding, installation_projection=projection
                )
            before = retained(connection, projection), function_bodies(connection)
            with pytest.raises(ValueError):
                migration.apply_ordinary_source_forward(
                    connection, binding, installation_projection=changed
                )
            assert (retained(connection, projection), function_bodies(connection)) == before
        finally:
            connection.rollback()


def test_installed_component_is_not_unchanged_signed_m70(original_database):
    resource, projection = original_database
    with resource.connect() as connection:
        try:
            binding = resource.bindings["application"]
            migration.apply_ordinary_source_forward(
                connection, binding, installation_projection=projection
            )
            schema.verify_current_schema(connection, binding, projection)
            with pytest.raises(ValueError):
                installation_schema.verify_schema(connection, binding, projection)
        finally:
            connection.rollback()


@pytest.mark.parametrize("phase", ["predecessor", "forwarded"])
@pytest.mark.parametrize("fault", ["checksum", "origin", "constraint"])
def test_actual_stored_originals_and_version_constraint_refuse_drift(
    original_database, phase, fault
):
    resource, projection = original_database
    with resource.connect() as connection:
        try:
            binding = resource.bindings["application"]
            if phase == "forwarded":
                migration.apply_ordinary_source_forward(
                    connection, binding, installation_projection=projection
                )
            if fault == "constraint":
                connection.execute(
                    "ALTER TABLE aep.application_migration_checksums DROP CONSTRAINT application_migration_checksums_version_check"
                )
                connection.execute(
                    "ALTER TABLE aep.application_migration_checksums ADD CONSTRAINT application_migration_checksums_version_check CHECK(version BETWEEN 1 AND 71)"
                )
            else:
                # Declared negative-fixture corruption only. Restore the exact
                # guard before invoking the product so row identity is tested.
                table = (
                    "application_migration_checksums"
                    if fault == "checksum"
                    else "application_schema_origin"
                )
                connection.execute(
                    sql.SQL("ALTER TABLE aep.{} DISABLE TRIGGER immutable_schema_origin").format(
                        sql.Identifier(table)
                    )
                )
                if fault == "checksum":
                    connection.execute(
                        "UPDATE aep.application_migration_checksums SET checksum=%s WHERE version=70",
                        ("0" * 64,),
                    )
                else:
                    connection.execute(
                        "UPDATE aep.application_schema_origin SET origin=jsonb_set(origin,'{wheel_sha256}',to_jsonb(%s::text))",
                        ("0" * 64,),
                    )
                connection.execute(
                    sql.SQL("ALTER TABLE aep.{} ENABLE TRIGGER immutable_schema_origin").format(
                        sql.Identifier(table)
                    )
                )
                connection.execute("SET LOCAL search_path=pg_catalog")
                schema._verify_catalog(
                    connection,
                    binding,
                    schema.INSTALLED_CATALOG_SHA256
                    if phase == "forwarded"
                    else schema.PREDECESSOR_INSTALLED_CATALOG_SHA256,
                )
            before = retained(connection, projection), function_bodies(connection)
            with pytest.raises(ValueError):
                migration.apply_ordinary_source_forward(
                    connection, binding, installation_projection=projection
                )
            assert (retained(connection, projection), function_bodies(connection)) == before
        finally:
            connection.rollback()


@pytest.mark.parametrize("installed", [False, True])
def test_declared_component_fixture_uses_the_actual_current_owner(installed):
    with current(installed=installed) as (resource, projection), resource.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        verify(connection, resource.bindings["application"], projection)
        assert connection.execute(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ).fetchall() == [(n,) for n in range(1, 71)]
