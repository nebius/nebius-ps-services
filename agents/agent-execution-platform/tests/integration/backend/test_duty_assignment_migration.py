"""Declared populated M65-to-M66 transition on task-owned PostgreSQL and HTTPS."""

import importlib

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.duty_assignments import post, protocol
from tests.fixtures.duty_policy import DutyDatabase, authority
from tests.fixtures.installation_database import TLSDatabaseFixture, synthetic_payload
from tests.fixtures.installation_schema_m71 import (
    create_schema,
    lock_schema,
    synthetic_projection,
    verify_application_catalog,
)
from tests.fixtures.installation_schema_m71 import verify_schema as verify_installation

from ai_support.agents.duty_assignment_records import read_current_duty_assignment
from ai_support.agents.duty_assignment_schema import verify_schema
from ai_support.contracts import strict_json
from ai_support.db.application_migrations import migrate_application
from ai_support.db.migrate import migrate
from ai_support.db.migration_inventory import application_inventory

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")


def retained(resource):
    return {
        name: resource.observe("SELECT row_to_json(r)::text FROM aep." + name + " r ORDER BY 1")
        for name in (
            "agent_definitions",
            "agent_definition_heads",
            "duty_policy_originals",
            "duty_policy_heads",
            "case_worker_bindings",
            "principals",
            "sessions",
        )
    }


@pytest.fixture(scope="module")
def current():
    resource = DutyDatabase()
    try:
        # Explicit historical setup only; restore the real dispatcher before
        # either product upgrade trial. No current ledger values are fabricated.
        def historical(connection, ledger, binding):
            for unit in application_inventory()[:65]:
                module, name = unit.entrypoint.split(":")
                getattr(importlib.import_module(module), name)(
                    connection, ledger, binding["runtime_role"]
                )
            assert connection.execute(
                sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
            ).fetchall() == [(n,) for n in range(1, 66)]

        with pytest.MonkeyPatch.context() as setup:
            setup.setattr(
                importlib.import_module("ai_support.db.migrate"), "migrate_application", historical
            )
            resource.__enter__()
        resource.observe_custody("populated-predecessor-setup", version=65)
        with protocol(resource) as trial:
            originals = retained(resource)
            assert len(originals["agent_definitions"]) == 3
            assert len(originals["duty_policy_originals"]) == 1
            before = resource.observe(
                "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
            )
            # Declared late product fault, after the suffix and fixed catalog.
            with pytest.MonkeyPatch.context() as fault:

                def reject(connection, binding):
                    verify_application_catalog(connection, binding)
                    assert connection.execute(
                        "SELECT max(version) FROM aep.application_migrations"
                    ).fetchone() == (66,)
                    raise ValueError("declared M66 late postcondition fault")

                fault.setattr(
                    "ai_support.db.installation_schema.verify_application_catalog", reject
                )
                with pytest.raises(ValueError, match="declared M66 late postcondition fault"):
                    migrate(resource.migration_urls, resource.bindings)
            assert (
                resource.observe(
                    "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
                )
                == before
            )
            assert resource.observe(
                "SELECT to_regclass('aep.duty_assignment_originals'),to_regclass('aep.duty_assignment_heads')"
            ) == [(None, None)]
            assert retained(resource) == originals
            resource.observe_custody("late-fault-rolled-back", ledger=65, assignments_absent=True)
            migrate(resource.migration_urls, resource.bindings)
            after = resource.observe(
                "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
            )
            assert after[:65] == before and [row[0] for row in after[65:]] == [66]
            assert retained(resource) == originals
            assert resource.observe(
                "SELECT (SELECT count(*) FROM aep.duty_assignment_originals),(SELECT count(*) FROM aep.duty_assignment_heads)"
            ) == [(0, 0)]
            resource.observe_custody(
                "ordinary-upgrade",
                ledger=66,
                previous_originals_unchanged=True,
                assignments_empty=True,
            )
            response = post(trial)
            assert response.status_code == 200, response.text
            trial.assignment = response.json()
            with authority(trial) as admitted:
                facts = read_current_duty_assignment(admitted, trial.root["agent_definition_id"])
                assert (
                    strict_json(facts.original_bytes) == trial.assignment
                    and facts.recheck() is facts
                )
            resource.observe_custody(
                "actual-assignment-and-reader", assignment_revision=1, activation=False
            )
            yield trial
    finally:
        resource.close()
        assert (
            resource.container_id is None and not resource.volume_ids and resource.temporary is None
        )


def test_populated_upgrade_preserves_originals_and_publishes_only_via_https(current):
    assert current.assignment["state"] == "assigned_intent"
    assert current.database.observe("SELECT max(version) FROM aep.application_migrations") == [
        (66,)
    ]
    assert (
        current.database.observe("SELECT active_revision FROM aep.agent_definition_heads")
        == [(None,)] * 3
    )


def test_replay_after_assignment_is_read_only_without_any_historical_ddl(current, monkeypatch):
    resource = current.database
    before = resource.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    originals = resource.observe(
        "SELECT original_bytes,original_sha256 FROM aep.duty_assignment_originals"
    )
    monkeypatch.setattr(
        "ai_support.db.application_migrations.import_module", lambda *_: pytest.fail("replayed DDL")
    )
    with resource.connect() as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        lock_schema(connection)
        migrate_application(connection, LEDGER, resource.bindings["application"])
    assert (
        resource.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        == before
    )
    assert (
        resource.observe("SELECT original_bytes,original_sha256 FROM aep.duty_assignment_originals")
        == originals
    )


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM aep.application_migrations WHERE version=32",
        "INSERT INTO aep.application_migrations(version) VALUES(67)",
        "UPDATE aep.application_migrations SET version=0 WHERE version=1",
    ],
)
def test_corrupt_actual_prefix_fails_before_dispatch(current, monkeypatch, statement):
    monkeypatch.setattr(
        "ai_support.db.application_migrations.import_module",
        lambda *_: pytest.fail("corrupt prefix dispatched"),
    )
    with current.database.connect() as connection:
        connection.execute(statement)
        with pytest.raises(ValueError, match="prefix or binding"):
            migrate_application(connection, LEDGER, current.database.bindings["application"])
        connection.rollback()


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.duty_assignment_originals ALTER COLUMN original_bytes DROP NOT NULL",
        "ALTER TABLE aep.duty_assignment_heads ALTER COLUMN assignment_revision TYPE integer",
        "ALTER TABLE aep.duty_assignment_heads ADD COLUMN unexpected text",
        "ALTER TABLE aep.duty_assignment_originals DROP CONSTRAINT duty_assignment_original_canonical",
        "ALTER TABLE aep.duty_assignment_originals DROP CONSTRAINT duty_assignment_original_canonical, ADD CONSTRAINT duty_assignment_original_canonical CHECK(true)",
        "ALTER TABLE aep.duty_assignment_heads DROP CONSTRAINT duty_assignment_heads_pkey",
        "CREATE INDEX unexpected_assignment ON aep.duty_assignment_originals(assignment_id)",
        "ALTER TABLE aep.duty_assignment_originals DISABLE TRIGGER duty_assignment_original_immutable",
        "ALTER TABLE aep.duty_assignment_heads ENABLE REPLICA TRIGGER duty_assignment_head_monotonic",
        "ALTER TABLE aep.duty_assignment_originals DISABLE TRIGGER duty_assignment_original_final_head",
        "DROP TRIGGER duty_assignment_head_final_original ON aep.duty_assignment_heads",
        "ALTER TABLE aep.duty_assignment_originals DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.duty_assignment_heads NO FORCE ROW LEVEL SECURITY",
        "ALTER POLICY scoped ON aep.duty_assignment_heads USING(true)",
        "CREATE POLICY extra ON aep.duty_assignment_originals USING(true)",
        "ALTER FUNCTION aep.duty_assignment_original_guard() SECURITY DEFINER",
        "ALTER FUNCTION aep.duty_assignment_head_guard() SET search_path=public",
        "ALTER FUNCTION aep.duty_assignment_final_guard() PARALLEL SAFE",
        "CREATE OR REPLACE FUNCTION aep.duty_assignment_final_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$BEGIN RETURN NEW; END$$",
        "GRANT EXECUTE ON FUNCTION aep.duty_assignment_original_guard() TO PUBLIC",
        "GRANT SELECT ON aep.duty_assignment_heads TO PUBLIC",
        "GRANT UPDATE(assignment_id) ON aep.duty_assignment_originals TO PUBLIC",
        "ALTER TABLE aep.project_agent_default_heads DISABLE TRIGGER USER",
        "ALTER TABLE aep.duty_policy_heads DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE aep.case_worker_bindings ALTER COLUMN evidence_record DROP NOT NULL",
    ],
)
def test_fixed_current_catalog_refuses_drift_without_repair(current, statement):
    resource = current.database
    with resource.connect() as connection:
        connection.execute(statement)
        with pytest.raises(ValueError):
            migrate_application(connection, LEDGER, resource.bindings["application"])
        connection.rollback()
    with resource.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        verify_application_catalog(connection, resource.bindings["application"])


def test_assignment_foreign_key_and_owner_metadata_are_fixed(current):
    resource = current.database
    for fault in ("foreign_key", "owner"):
        # Ownership drift needs the declared disposable fixture administrator.
        # It stays uncommitted and is observed as the genuine schema owner.
        selected = (
            psycopg.connect(resource.admin_url, dbname="application_db")
            if fault == "owner"
            else resource.connect()
        )
        with selected as connection:
            if fault == "foreign_key":
                name = connection.execute(
                    "SELECT conname FROM pg_constraint WHERE conrelid='aep.duty_assignment_heads'::regclass AND contype='f'"
                ).fetchone()[0]
                connection.execute(
                    sql.SQL("ALTER TABLE aep.duty_assignment_heads DROP CONSTRAINT {}").format(
                        sql.Identifier(name)
                    )
                )
            else:
                connection.execute(
                    sql.SQL("ALTER FUNCTION aep.duty_assignment_final_guard() OWNER TO {}").format(
                        sql.Identifier(resource.bindings["application"]["migration_role"])
                    )
                )
                connection.execute(
                    sql.SQL("SET LOCAL ROLE {}").format(
                        sql.Identifier(resource.bindings["application"]["owner_role"])
                    )
                )
            connection.execute("SET LOCAL search_path=pg_catalog")
            with pytest.raises(ValueError, match="duty_assignment_schema"):
                verify_schema(connection, resource.bindings["application"]["runtime_role"])
            connection.rollback()


def test_historical_m71_installation_postconditions21_reject_weakened_assignment_catalog():
    with TLSDatabaseFixture(migrate_schemas=False) as resource:
        payload = synthetic_payload(resource)
        payload["schema"] = synthetic_projection(payload["origin"])
        assert payload["schema"]["origin"]["target_version"] == 71
        assert payload["schema"]["origin"]["postconditions_version"] == 21
        assert len(payload["schema"]["units"]) == 71
        with resource.connect() as connection:
            lock_schema(connection)
            create_schema(connection, payload["binding"], payload["schema"])
            verify_installation(connection, payload["binding"], payload["schema"])
            connection.execute(
                "ALTER TABLE aep.duty_assignment_originals ALTER COLUMN original_bytes DROP NOT NULL"
            )
            with pytest.raises(ValueError, match="^current_source_registration_catalog$"):
                verify_installation(connection, payload["binding"], payload["schema"])
            connection.rollback()
