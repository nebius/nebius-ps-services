"""Explicit M69/v3 SQL mechanics; synthetic provenance is not installed proof."""

import importlib
from contextlib import contextmanager
from unittest.mock import patch

import psycopg
import pytest
from psycopg import sql
from tests.fixtures import installation_schema_m69 as historical
from tests.fixtures.domain_enrollment import authority, command, synthetic_transition
from tests.fixtures.installation_schema import synthetic_projection
from tests.integration.backend.test_domain_enrollment_forward import (
    OwnedDatabase,
    prepare_predecessor,
)

from ai_support.deployment_control.c10_accounting_predecessor_schema import verify_migration_catalog
from ai_support.domain_budgets import ordinary_source_migration as migration
from ai_support.domain_budgets import ordinary_source_schema as schema

pytestmark = pytest.mark.local_network


def exact_m69(connection, ledger, binding):
    versions = connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall()
    assert versions == [(i,) for i in range(1, len(versions) + 1)] and len(versions) <= 69
    for unit in historical.historical_inventory()[len(versions) :]:
        module, name = unit.entrypoint.split(":")
        getattr(importlib.import_module(module), name)(connection, ledger, binding["runtime_role"])
    verify_migration_catalog(connection, binding)
    assert connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall() == [(i,) for i in range(1, 70)]


def finish_m69(database):
    with database.connect() as connection:
        selected = database.bindings["application"]
        exact_m69(connection, sql.Identifier(*selected["migration_ledger"].split(".")), selected)


@contextmanager
def m69_database():
    with OwnedDatabase(migrate_schemas=False) as database:
        prepare_predecessor(database, "application_db")
        finish_m69(database)
        yield database


@pytest.fixture(scope="module")
def database():
    with m69_database() as database:
        yield database


def test_exact_forward_replay_preserves_ledger_and_old_functions(database, monkeypatch):
    with database.connect() as connection:
        try:
            selected = database.bindings["application"]
            ledger = connection.execute(
                "SELECT * FROM aep.application_migrations ORDER BY version"
            ).fetchall()
            original = connection.execute(
                "SELECT prosrc FROM pg_proc WHERE oid='aep.enrollment_source_guard()'::regprocedure"
            ).fetchone()
            migration.apply_ordinary_source_forward(connection, selected)
            schema.verify_ordinary_source_forward(connection, selected)
            monkeypatch.setattr(
                migration, "_install", lambda *_: pytest.fail("replay executed DDL")
            )
            migration.apply_ordinary_source_forward(connection, selected)
            assert (
                connection.execute(
                    "SELECT * FROM aep.application_migrations ORDER BY version"
                ).fetchall()
                == ledger
            )
            assert (
                connection.execute(
                    "SELECT prosrc FROM pg_proc WHERE oid='aep.enrollment_source_guard()'::regprocedure"
                ).fetchone()
                == original
            )
            assert connection.execute(
                "SELECT to_regprocedure('aep.c10_tail_head_guard()')"
            ).fetchone() == (None,)
        finally:
            connection.rollback()


@pytest.fixture(scope="module")
def installed_m69():
    # Freeze all source-backed rows before the first database effect. The release
    # and wheel identifiers remain synthetic; this is historical SQL mechanics.
    projection = historical.historical_projection()
    with OwnedDatabase(migrate_schemas=False) as database:
        selected = database.bindings["application"]
        with database.connect() as connection:
            historical.lock_schema(connection)
            with patch.object(historical, "migrate_application", exact_m69):
                historical.create_schema(connection, selected, projection)
            historical.verify_schema(connection, selected, projection)
        yield database, projection


def installed_records(connection):
    return (
        connection.execute("SELECT * FROM aep.application_migrations ORDER BY version").fetchall(),
        connection.execute(
            "SELECT version,checksum FROM aep.application_migration_checksums ORDER BY version"
        ).fetchall(),
        connection.execute("SELECT singleton,origin FROM aep.application_schema_origin").fetchall(),
    )


def function_bodies(connection):
    return dict(
        connection.execute(
            "SELECT p.oid::regprocedure::text,p.prosrc FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='aep' ORDER BY 1"
        ).fetchall()
    )


def apply_historical_installed_forward(connection, selected, projection):
    # Only the declared predecessor seam is historical. The production forward
    # and its complete fixed postforward catalog verifier are unchanged.
    with patch.object(migration, "verify_installed_predecessor", historical.verify_schema):
        migration.apply_ordinary_source_forward(
            connection, selected, installation_projection=projection
        )


def test_installed_source_schema_checks_exact_provenance_and_fails_drift(installed_m69):
    database, projection = installed_m69
    selected = database.bindings["application"]
    assert (
        projection["origin"]["target_version"],
        projection["origin"]["postconditions_version"],
    ) == (69, 19)
    with database.connect() as connection:
        try:
            original = installed_records(connection)
            assert [row[0] for row in original[0]] == list(range(1, 70))
            assert original[1] == [
                (unit["version"], unit["checksum"]) for unit in projection["units"]
            ]
            assert original[2] == [(True, projection["origin"])]
            original_bodies = function_bodies(connection)
            apply_historical_installed_forward(connection, selected, projection)
            schema.verify_current_schema(connection, selected, projection)
            forwarded_bodies = function_bodies(connection)
            assert {key: forwarded_bodies[key] for key in original_bodies} == original_bodies
            with patch.object(migration, "_install", side_effect=AssertionError("replay DDL")):
                apply_historical_installed_forward(connection, selected, projection)
            assert installed_records(connection) == original
            assert function_bodies(connection) == forwarded_bodies
            changed = {**projection, "origin": {**projection["origin"], "wheel_sha256": "0" * 64}}
            with pytest.raises(ValueError):
                schema.verify_current_schema(connection, selected, changed)
            with pytest.raises(ValueError):
                schema.verify_ordinary_source_forward(connection, selected)
        finally:
            connection.rollback()


@pytest.mark.parametrize("fault", ["latest_projection", "checksum", "origin"])
def test_historical_expected_provenance_is_exact(installed_m69, fault):
    database, projection = installed_m69
    changed = historical.historical_projection()
    if fault == "latest_projection":
        changed = synthetic_projection({})
        assert (
            changed["origin"]["target_version"],
            changed["origin"]["postconditions_version"],
        ) == (71, 21)
    elif fault == "checksum":
        changed["units"][0]["checksum"] = "0" * 64
    else:
        changed["origin"]["wheel_sha256"] = "0" * 64
    with database.connect() as connection:
        try:
            selected = database.bindings["application"]
            before = installed_records(connection)
            with pytest.raises(ValueError):
                historical.verify_schema(connection, selected, changed)
            with pytest.raises(ValueError):
                apply_historical_installed_forward(connection, selected, changed)
            historical.verify_schema(connection, selected, projection)
            assert installed_records(connection) == before
        finally:
            connection.rollback()


@pytest.mark.parametrize(
    "fault",
    ["ledger70", "checksum", "origin", "relaxed_constraint", "runtime_grant", "catalog"],
)
def test_historical_stored_provenance_and_catalog_drift_refuse(installed_m69, fault):
    database, projection = installed_m69
    with database.connect() as connection:
        try:
            selected = database.bindings["application"]
            if fault == "ledger70":
                connection.execute("INSERT INTO aep.application_migrations(version) VALUES (70)")
            elif fault in {"checksum", "origin"}:
                # Deliberate verifier-negative corruption; restore the guard so
                # refusal tests the retained row, not merely a disabled trigger.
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
                        "UPDATE aep.application_migration_checksums SET checksum=%s WHERE version=1",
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
            elif fault == "relaxed_constraint":
                connection.execute(
                    "ALTER TABLE aep.application_migration_checksums DROP CONSTRAINT application_migration_checksums_version_check"
                )
                connection.execute(
                    "ALTER TABLE aep.application_migration_checksums ADD CONSTRAINT application_migration_checksums_version_check CHECK(version BETWEEN 1 AND 70)"
                )
            elif fault == "runtime_grant":
                connection.execute(
                    sql.SQL("GRANT SELECT ON aep.application_schema_origin TO {}").format(
                        sql.Identifier(selected["runtime_role"])
                    )
                )
            else:
                connection.execute(
                    "ALTER TABLE aep.project_model_qualifications NO FORCE ROW LEVEL SECURITY"
                )
            changed = installed_records(connection)
            with pytest.raises(ValueError):
                historical.verify_schema(connection, selected, projection)
            with pytest.raises(ValueError):
                apply_historical_installed_forward(connection, selected, projection)
            assert installed_records(connection) == changed
        finally:
            connection.rollback()
    with database.connect() as clean:
        historical.lock_schema(clean)
        historical.verify_schema(clean, selected, projection)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE aep.application_migration_checksums SET checksum=checksum",
        "UPDATE aep.application_schema_origin SET origin=origin",
        "INSERT INTO aep.application_migration_checksums VALUES (70,repeat('0',64))",
    ],
)
def test_historical_provenance_guards_refuse_writes(installed_m69, statement):
    database, projection = installed_m69
    with database.connect() as connection:
        before = installed_records(connection)
        with (
            pytest.raises(psycopg.errors.RaiseException, match="Immutable schema provenance"),
            connection.transaction(),
        ):
            connection.execute(statement)
        historical.verify_schema(connection, database.bindings["application"], projection)
        assert installed_records(connection) == before


def test_historical_checksum_constraint_and_runtime_authority_remain_closed(installed_m69):
    database, projection = installed_m69
    with database.connect() as connection:
        # Separately expose the fixed <=69 constraint behind the immutable guard.
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            connection.execute(
                "ALTER TABLE aep.application_migration_checksums DISABLE TRIGGER immutable_schema_origin"
            )
            connection.execute(
                "INSERT INTO aep.application_migration_checksums VALUES (70,repeat('0',64))"
            )
        historical.verify_schema(connection, database.bindings["application"], projection)
    with database.connect(runtime=True) as connection, connection.transaction():
        selected = database.bindings["application"]
        assert connection.execute(
            "SELECT current_user,session_user,current_database()"
        ).fetchone() == (
            selected["runtime_role"],
            selected["runtime_role"],
            selected["database_name"],
        )
        assert connection.info.transaction_status == psycopg.pq.TransactionStatus.INTRANS
        observed = []
        execute = type(connection).execute

        def observe_identity(current, statement, *args, **kwargs):
            if current is connection and isinstance(statement, str):
                observed.append(statement)
            return execute(current, statement, *args, **kwargs)

        # Observe real SQL without substituting its result. Each refusal must
        # reach its role-identity boundary, rather than the earlier IDLE guard.
        with patch.object(type(connection), "execute", observe_identity):
            with pytest.raises(ValueError):
                historical.verify_schema(connection, selected, projection)
            assert observed == ["SELECT current_user,session_user,current_database()"]
            observed.clear()
            with pytest.raises(ValueError):
                apply_historical_installed_forward(connection, selected, projection)
            assert observed == ["SELECT current_database(),current_user,session_user"]


def test_historical_creator_refuses_latest_projection_without_partial_schema():
    latest = synthetic_projection({})
    assert (latest["origin"]["target_version"], latest["origin"]["postconditions_version"]) == (
        71,
        21,
    )
    historical.historical_inventory()
    with OwnedDatabase(migrate_schemas=False) as database, database.connect() as connection:
        with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
            historical.lock_schema(connection)
            with patch.object(historical, "migrate_application", exact_m69):
                historical.create_schema(connection, database.bindings["application"], latest)
        assert connection.execute("SELECT to_regnamespace('aep')").fetchone() == (None,)


def test_nonempty_old_metadata_refuses_without_conversion(database):
    with database.connect() as connection:
        try:
            original = synthetic_transition(connection, authority(), command(authority()))
            with pytest.raises(ValueError, match="ordinary_source_nonempty"):
                migration.apply_ordinary_source_forward(
                    connection, database.bindings["application"]
                )
            assert connection.execute(
                "SELECT record FROM aep.domain_enrollment_head"
            ).fetchone() == (original.head,)
            assert connection.execute(
                "SELECT to_regprocedure('aep.ordinary_source_head_guard()')"
            ).fetchone() == (None,)
        finally:
            connection.rollback()


def test_late_catalog_failure_rolls_back_the_whole_forward(database, monkeypatch):
    with database.connect() as connection:
        selected = database.bindings["application"]
        actual = schema.verify_ordinary_source_forward

        def fail(*args):
            actual(*args)
            raise RuntimeError("declared final catalog failure")

        with monkeypatch.context() as fault:
            fault.setattr(schema, "verify_ordinary_source_forward", fail)
            with pytest.raises(RuntimeError, match="declared final"):
                migration.apply_ordinary_source_forward(connection, selected)
        verify_migration_catalog(connection, selected)
        assert connection.execute(
            "SELECT to_regprocedure('aep.ordinary_source_guard()')"
        ).fetchone() == (None,)


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.project_model_qualifications NO FORCE ROW LEVEL SECURITY",
        "ALTER TABLE aep.idempotency_requests ADD COLUMN unexpected text",
        "ALTER TABLE aep.domain_enrollment_tail DISABLE TRIGGER ordinary_source_insert",
        "ALTER FUNCTION aep.ordinary_source_guard() SECURITY DEFINER",
        "ALTER FUNCTION aep.ordinary_source_assert_guard(jsonb) SET search_path=public",
        "DROP POLICY ordinary_source_select ON aep.project_model_configurations",
        "CREATE TABLE aep.unregistered_source (unexpected integer)",
        "DROP TRIGGER enrollment_guard ON aep.project_model_operations",
    ],
)
def test_complete_catalog_rejects_changes_without_repair(database, statement):
    with database.connect() as connection:
        try:
            selected = database.bindings["application"]
            migration.apply_ordinary_source_forward(connection, selected)
            connection.execute(statement)
            with pytest.raises(ValueError, match="ordinary_source_catalog"):
                schema.verify_ordinary_source_forward(connection, selected)
            with pytest.raises(ValueError):
                migration.apply_ordinary_source_forward(connection, selected)
        finally:
            connection.rollback()


def test_runtime_has_no_new_functions_policies_or_metadata_privileges():
    with m69_database() as database:
        selected = database.bindings["application"]
        with database.connect() as connection:
            migration.apply_ordinary_source_forward(connection, selected)
            for name, (arguments, _, _) in migration.FUNCTIONS.items():
                signature = name + ("(jsonb)" if arguments else "()")
                assert connection.execute(
                    "SELECT has_function_privilege(%s,%s,'EXECUTE')",
                    (selected["runtime_role"], "aep." + signature),
                ).fetchone() == (False,)
            for name in (
                "domain_enrollment_head",
                "domain_enrollment_operations",
                "domain_enrollment_tail",
            ):
                assert connection.execute(
                    "SELECT has_table_privilege(%s,%s,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN')",
                    (selected["runtime_role"], "aep." + name),
                ).fetchone() == (False,)
        with database.connect(runtime=True) as runtime:
            assert runtime.execute("SELECT current_user,session_user").fetchone() == (
                selected["runtime_role"],
                selected["runtime_role"],
            )
            with pytest.raises(psycopg.Error), runtime.transaction():
                runtime.execute("UPDATE aep.idempotency_requests SET status=status WHERE false")
