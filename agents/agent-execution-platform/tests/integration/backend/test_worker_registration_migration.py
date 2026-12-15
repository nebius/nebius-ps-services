"""Ordinary M64-to-current SQL transition preserves the M65 boundary; controlled local fixtures."""

import importlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from psycopg import sql
from tests.fixtures.installation_database import TLSDatabaseFixture, synthetic_payload
from tests.fixtures.installation_schema_m71 import (
    create_schema,
    lock_schema,
    synthetic_projection,
    verify_application_catalog,
)
from tests.fixtures.installation_schema_m71 import verify_schema as verify_installation
from tests.fixtures.lifecycle_identity import Issuer
from tests.fixtures.worker_registration import evidence

from ai_support.contracts import canonical_json
from ai_support.db.application_migrations import migrate_application
from ai_support.db.migrate import migrate
from ai_support.db.migration_inventory import application_inventory
from ai_support.deployment_control import registry

pytestmark = pytest.mark.local_network
LEDGER = sql.Identifier("aep", "application_migrations")


@pytest.fixture(scope="module")
def predecessor():
    resource = TLSDatabaseFixture()
    evidence({"kind": "database_planned", "owner": resource.owner, "purpose": "M64 upgrade"})
    try:
        # Explicit historical fixture setup: execute the unchanged first 64
        # numbered entrypoints, then remove the setup adapter before any trial.
        def historical(connection, ledger, binding):
            for unit in application_inventory()[:64]:
                module, name = unit.entrypoint.split(":")
                getattr(importlib.import_module(module), name)(
                    connection, ledger, binding["runtime_role"]
                )
            assert connection.execute(
                sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
            ).fetchall() == [(n,) for n in range(1, 65)]

        with pytest.MonkeyPatch.context() as setup:
            setup.setattr(
                importlib.import_module("ai_support.db.migrate"), "migrate_application", historical
            )
            resource.__enter__()
        evidence(
            {
                "kind": "database",
                "owner": resource.owner,
                "container_id": resource.container_id,
                "volume_ids": resource.volume_ids,
                "directory": str(resource.directory),
                "predecessor": 64,
            }
        )
        issuer = Issuer(resource.directory)
        for revoked in (False, True):
            certificate = issuer.issue()
            value = dict(
                command_id=uuid.uuid4().hex,
                registration_id=uuid.uuid4().hex,
                expected_revision=0,
                deployment_id="predecessor",
                environment_id="fixture",
                service_role="lifecycle-jobs",
                instance_id="existing",
                expires_at=(datetime.now(UTC) + timedelta(minutes=5)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            )
            registry.operate(
                resource.bindings["application"],
                resource.migration_urls["application_db"],
                "register",
                canonical_json(value),
                certificate[2],
            )
            if revoked:
                request = {
                    name: value[name]
                    for name in ("registration_id", "deployment_id", "environment_id")
                }
                request.update(command_id=uuid.uuid4().hex, expected_revision=1)
                registry.operate(
                    resource.bindings["application"],
                    resource.migration_urls["application_db"],
                    "revoke",
                    canonical_json(request),
                )
        yield resource
    finally:
        resource.close()
        evidence(
            {
                "kind": "database_closed",
                "owner": resource.owner,
                "directory_absent": not resource.directory.exists(),
            }
        )


@pytest.fixture(scope="module")
def current(predecessor):
    resource = predecessor
    before = resource.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    originals = {
        table: resource.observe(
            "SELECT row_to_json(r) FROM aep." + table + " r ORDER BY registration_id"
        )
        for table in ("lifecycle_registrations", "lifecycle_operator_receipts")
    }
    assert [row[0] for row in before] == list(range(1, 65))
    # A genuine late failure must roll back the Case DDL and the entire suffix.
    with pytest.MonkeyPatch.context() as fault:

        def reject(*_):
            raise ValueError("declared M65 postcondition fault")

        fault.setattr(
            "ai_support.deployment_control.worker_registration_migration.verify_schema", reject
        )
        with pytest.raises(ValueError, match="declared M65 postcondition fault"):
            migrate(resource.migration_urls, resource.bindings)
    assert (
        resource.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        == before
    )
    assert resource.observe("SELECT to_regclass('aep.case_worker_bindings')") == [(None,)]
    migrate(resource.migration_urls, resource.bindings)
    after = resource.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    assert after[:64] == before and [row[0] for row in after[64:]] == [65, 66]
    assert resource.observe("SELECT count(*) FROM aep.case_worker_bindings") == [(0,)]
    for table, rows in originals.items():
        assert (
            resource.observe(
                "SELECT row_to_json(r) FROM aep." + table + " r ORDER BY registration_id"
            )
            == rows
        )
    yield resource


def test_populated_m64_forward_and_failed_transaction_are_exact(current):
    assert current.observe("SELECT max(version) FROM aep.application_migrations") == [(66,)]


def test_current_replay_is_read_only_and_never_dispatches_historical_ddl(current, monkeypatch):
    before = current.observe(
        "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
    )
    monkeypatch.setattr(
        "ai_support.db.application_migrations.import_module",
        lambda *_: pytest.fail("replay dispatched DDL"),
    )
    with current.connect() as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        lock_schema(connection)
        migrate_application(connection, LEDGER, current.bindings["application"])
    assert (
        current.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        )
        == before
    )


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM aep.application_migrations WHERE version=32",
        "INSERT INTO aep.application_migrations(version) VALUES(67)",
        "UPDATE aep.application_migrations SET version=0 WHERE version=1",
    ],
)
def test_actual_corrupt_ledger_refuses_before_any_dispatch(current, monkeypatch, statement):
    monkeypatch.setattr(
        "ai_support.db.application_migrations.import_module",
        lambda *_: pytest.fail("corrupt prefix dispatched"),
    )
    with current.connect() as connection:
        connection.execute(statement)
        with pytest.raises(ValueError, match="prefix or binding"):
            migrate_application(connection, LEDGER, current.bindings["application"])
        connection.rollback()


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE aep.case_worker_bindings ALTER COLUMN evidence_record DROP NOT NULL",
        "ALTER TABLE aep.case_worker_bindings DISABLE TRIGGER USER",
        "ALTER TABLE aep.case_worker_bindings RENAME COLUMN evidence_bytes TO wrong_bytes",
        "ALTER TABLE aep.case_worker_bindings ADD COLUMN unexpected text",
        "GRANT SELECT ON aep.case_worker_bindings TO PUBLIC",
        "ALTER TABLE aep.project_agent_default_heads DISABLE TRIGGER USER",
        "ALTER TABLE aep.duty_policy_heads DISABLE ROW LEVEL SECURITY",
    ],
)
def test_completed_replay_refuses_current_case_m63_and_m64_catalog_drift(current, statement):
    with current.connect() as connection:
        connection.execute(statement)
        with pytest.raises(ValueError):
            migrate_application(connection, LEDGER, current.bindings["application"])
        connection.rollback()
    with current.connect() as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        verify_application_catalog(connection, current.bindings["application"])


def test_historical_m71_installation_postconditions21_refuse_nullable_case_column():
    resource = TLSDatabaseFixture(migrate_schemas=False)
    evidence({"kind": "database_planned", "owner": resource.owner, "purpose": "Case M71/v21"})
    try:
        resource.__enter__()
        evidence(
            {
                "kind": "database",
                "owner": resource.owner,
                "container_id": resource.container_id,
                "volume_ids": resource.volume_ids,
                "directory": str(resource.directory),
            }
        )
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
                "ALTER TABLE aep.case_worker_bindings ALTER COLUMN evidence_record DROP NOT NULL"
            )
            with pytest.raises(ValueError, match="^current_source_registration_catalog$"):
                verify_installation(connection, payload["binding"], payload["schema"])
            connection.rollback()
    finally:
        resource.close()
        evidence(
            {
                "kind": "database_closed",
                "owner": resource.owner,
                "directory_absent": not resource.directory.exists(),
            }
        )
