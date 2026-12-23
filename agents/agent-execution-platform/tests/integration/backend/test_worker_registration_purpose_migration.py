"""Unnumbered SQL mechanics only; message tuples are explicit fixture setup.

The separate message credential producer, ordinary numbered installation and
live message dispatch are not exercised or authorized by these controls.
"""

import asyncio
import copy
import hashlib
import json
import tempfile
import threading
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.fixtures.worker_registration import ControlledWorker, database, evidence
from tests.unit.test_worker_registration_records import fixture

from ai_support.contracts import canonical_json
from ai_support.deployment_control import worker_registration_migration as initial
from ai_support.deployment_control import worker_registration_purpose_migration as migration
from ai_support.deployment_control import worker_registration_purpose_schema as schema

pytestmark = pytest.mark.local_network
TABLES = ("lifecycle_registrations", "case_worker_bindings", "lifecycle_operator_receipts")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def tuples(purpose=schema.MESSAGE):
    """Detached, deliberately non-authorizing SQL fixture, not a registrar."""
    raw, _, proof, receipt = fixture()
    enrollment = json.loads(raw)
    enrollment.update(
        operation=purpose, registration_id=uuid.uuid4().hex, command_id=uuid.uuid4().hex
    )
    raw = canonical_json(enrollment)
    response = proof["install_response"]
    response.update(registration_id=enrollment["registration_id"], enrollment_digest=digest(raw))
    for name in ("worker_before", "worker_after"):
        proof[name]["registration_id"] = enrollment["registration_id"]
    proof["enrollment_sha256"] = digest(raw)
    intent = {
        "schema_version": 1,
        "operation": "install",
        "registration_id": enrollment["registration_id"],
        "pod_uid": enrollment["pod"]["uid"],
        "enrollment_digest": digest(raw),
        "issuer_trust_digest": proof["issuer_trust_digest"],
        "expires_at": enrollment["expires_at"],
        "csr_sha256": proof["csr_sha256"],
        "certificate_chain_digest": proof["certificate_chain_digest"],
    }
    if purpose != schema.INITIAL:
        response["credential_purpose"] = purpose
        intent["credential_purpose"] = purpose
    response["request_digest"] = digest(canonical_json(intent))
    receipt.update(
        command_id=enrollment["command_id"],
        registration_id=enrollment["registration_id"],
        enrollment_sha256=digest(raw),
        evidence_sha256=digest(canonical_json(proof)),
    )
    return enrollment, proof, receipt


def insert(connection, values):
    enrollment, proof, receipt = values
    raw, proof_raw = canonical_json(enrollment), canonical_json(proof)
    # Each tuple is one registry/binding/receipt unit, matching the deferred
    # historical FK/consistency contract before its explicit final check.
    connection.execute("SET CONSTRAINTS ALL DEFERRED")
    connection.execute("SELECT set_config('aep.tenant_id','tenant-one',true)")
    connection.execute("SELECT set_config('aep.project_id','project-one',true)")
    connection.execute(
        "INSERT INTO aep.lifecycle_registrations VALUES "
        "(%s,%s,%s,%s,'asa-case-worker',%s,1,'2026-12-04T00:00:00Z',"
        "'2026-12-04T00:03:00Z','2026-12-04T00:00:05Z',%s,NULL)",
        (
            enrollment["registration_id"],
            proof["certificate_sha256"],
            enrollment["deployment_id"],
            enrollment["environment_id"],
            enrollment["pod"]["uid"],
            enrollment["expires_at"],
        ),
    )
    connection.execute(
        "INSERT INTO aep.case_worker_bindings VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            enrollment["registration_id"],
            enrollment["tenant_id"],
            enrollment["application_project_id"],
            Jsonb(enrollment),
            raw,
            digest(raw),
            Jsonb(proof),
            proof_raw,
            digest(proof_raw),
        ),
    )
    connection.execute(
        "INSERT INTO aep.lifecycle_operator_receipts VALUES (%s,%s,%s,%s,%s)",
        (
            receipt["command_id"],
            receipt["request_sha256"],
            enrollment["registration_id"],
            receipt["migration_role"],
            Jsonb(receipt),
        ),
    )
    connection.execute("SET CONSTRAINTS ALL IMMEDIATE")


def context(connection):
    connection.execute("SET LOCAL search_path=pg_catalog")


def runtime(resource):
    return resource.bindings["application"]["runtime_role"]


def rows(connection):
    return {
        table: connection.execute(
            sql.SQL("SELECT * FROM {} ORDER BY registration_id").format(
                sql.Identifier("aep", table)
            )
        ).fetchall()
        for table in TABLES
    }


def apply_declaration(connection):
    """Independent source-catalog qualification setup, never admission logic."""
    for name, definition in schema.CONSTRAINTS:
        connection.execute(
            sql.SQL("ALTER TABLE aep.case_worker_bindings DROP CONSTRAINT {}").format(
                sql.Identifier(name)
            )
        )
        connection.execute(
            sql.SQL("ALTER TABLE aep.case_worker_bindings ADD CONSTRAINT {} ").format(
                sql.Identifier(name)
            )
            + sql.SQL(definition)
        )


def test_source_catalog_is_fixed(database):
    # This target qualifies the source-defined expected catalog independently of
    # migrate_case_worker_purposes. Admission never reads an expected value here.
    with database.connect() as connection:
        context(connection)
        before = initial._catalog(connection, runtime(database), worker=True)
        assert digest(canonical_json(before)) == migration.PREDECESSOR_SHA256
        apply_declaration(connection)
        after = initial._catalog(connection, runtime(database), worker=True)
        fingerprint = digest(canonical_json(after))
        evidence({"kind": "source_catalog_qualification", "sha256": fingerprint})
        changed = copy.deepcopy(after)
        changed["aep.case_worker_bindings"]["constraints"] = before["aep.case_worker_bindings"][
            "constraints"
        ]
        assert changed == before
        old = {r[0]: r for r in before["aep.case_worker_bindings"]["constraints"]}
        new = {r[0]: r for r in after["aep.case_worker_bindings"]["constraints"]}
        assert {name for name in old if old[name] != new[name]} == {
            n for n, _ in schema.CONSTRAINTS
        }
        connection.rollback()
        assert fingerprint == migration.PURPOSE_CATALOG_SHA256


def test_message_fixture_after_upgrade(database):
    with database.connect() as connection:
        context(connection)
        migration.migrate_case_worker_purposes(connection, runtime(database))
        insert(connection, tuples())
        connection.rollback()


@pytest.mark.parametrize("purpose", [schema.INITIAL, schema.MESSAGE])
def test_retained_rows_exact_replay_and_read_only_verification(database, purpose):
    with database.connect() as connection:
        context(connection)
        insert(connection, tuples(schema.INITIAL))
        before = rows(connection)
        ledger = connection.execute(
            "SELECT * FROM aep.application_migrations ORDER BY version"
        ).fetchall()
        migration.migrate_case_worker_purposes(connection, runtime(database))
        assert rows(connection) == before
        insert(connection, tuples(purpose))
        upgraded = initial._catalog(connection, runtime(database), worker=True)
        migration.migrate_case_worker_purposes(connection, runtime(database))
        assert initial._catalog(connection, runtime(database), worker=True) == upgraded
        assert (
            connection.execute(
                "SELECT * FROM aep.application_migrations ORDER BY version"
            ).fetchall()
            == ledger
        )
        connection.rollback()


@pytest.mark.parametrize("name", [n for n, _ in schema.CONSTRAINTS])
@pytest.mark.parametrize("damage", ["missing", "unvalidated", "substituted", "partial"])
def test_exact_predecessor_refuses_and_preserves_damage(database, name, damage):
    with database.connect() as connection:
        context(connection)
        connection.execute(
            sql.SQL("ALTER TABLE aep.case_worker_bindings DROP CONSTRAINT {}").format(
                sql.Identifier(name)
            )
        )
        if damage != "missing":
            old = dict(initial.schema.TABLE_CONSTRAINTS)[name]
            definition = {
                "unvalidated": old + " NOT VALID",
                "substituted": "CHECK (true)",
                "partial": dict(schema.CONSTRAINTS)[name],
            }[damage]
            connection.execute(
                sql.SQL("ALTER TABLE aep.case_worker_bindings ADD CONSTRAINT {} ").format(
                    sql.Identifier(name)
                )
                + sql.SQL(definition)
            )
        before = initial._catalog(connection, runtime(database), worker=True)
        with pytest.raises(ValueError, match="purpose schema rejected"):
            migration.migrate_case_worker_purposes(connection, runtime(database))
        assert initial._catalog(connection, runtime(database), worker=True) == before
        connection.rollback()


@pytest.mark.parametrize(
    "path,value",
    [
        (("operation",), "prepare_jira_effect"),
        (("operation",), "commit_initial_create"),
        (("operation",), None),
        (("expected_revision",), 1),
        (("service_role",), "lifecycle-jobs"),
    ],
)
def test_cross_purpose_enrollment_refuses(database, path, value):
    values = tuples()
    values[0][path[0]] = value
    # Recompute all outer bytes/digests to isolate the declaration checks.
    values[1]["enrollment_sha256"] = digest(canonical_json(values[0]))
    values[1]["install_response"]["enrollment_digest"] = values[1]["enrollment_sha256"]
    with database.connect() as connection:
        context(connection)
        migration.migrate_case_worker_purposes(connection, runtime(database))
        with pytest.raises(psycopg.errors.CheckViolation):
            insert(connection, values)
        connection.rollback()


@pytest.mark.parametrize(
    "path,value",
    [
        (("install_response", "credential_purpose"), schema.INITIAL),
        (("install_response", "credential_purpose"), "prepare_jira_effect"),
        (("install_response", "credential_purpose"), None),
        (("install_response", "request_digest"), "0" * 64),
        (("install_response", "enrollment_digest"), "0" * 64),
        (("install_response", "csr_sha256"), "0" * 64),
        (("issuer_trust_digest",), "0" * 64),
        (("worker_before", "tenant_id"), "other"),
        (("worker_after", "deployment_generation"), 2),
    ],
)
def test_message_evidence_and_digest_substitution_refuses(database, path, value):
    values = tuples()
    target = values[1]
    for name in path[:-1]:
        target = target[name]
    target[path[-1]] = value
    with database.connect() as connection:
        context(connection)
        migration.migrate_case_worker_purposes(connection, runtime(database))
        with pytest.raises(psycopg.errors.CheckViolation):
            insert(connection, values)
        connection.rollback()


@pytest.mark.parametrize("extra", [False, True])
def test_initial_and_message_responses_are_closed(database, extra):
    values = tuples(schema.INITIAL if extra else schema.MESSAGE)
    if extra:
        values[1]["install_response"]["credential_purpose"] = schema.INITIAL
    else:
        values[1]["install_response"].pop("credential_purpose")
    with database.connect() as connection:
        context(connection)
        migration.migrate_case_worker_purposes(connection, runtime(database))
        with pytest.raises(psycopg.errors.CheckViolation):
            insert(connection, values)
        connection.rollback()


def test_postcondition_fault_rolls_back_every_change(database, monkeypatch):
    before = database.observe(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='aep.case_worker_bindings'::regclass ORDER BY conname"
    )

    def reject(*_):
        raise ValueError("declared postcondition fault")

    monkeypatch.setattr(migration, "verify_case_worker_purposes", reject)
    with (
        pytest.raises(ValueError, match="declared postcondition fault"),
        database.connect() as connection,
    ):
        context(connection)
        insert(connection, tuples(schema.INITIAL))
        migration.migrate_case_worker_purposes(connection, runtime(database))
    assert (
        database.observe(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='aep.case_worker_bindings'::regclass ORDER BY conname"
        )
        == before
    )
    with database.connect() as connection:
        context(connection)
        initial.verify_schema(connection, runtime(database))


@pytest.mark.parametrize(
    "statement",
    [
        "GRANT INSERT ON aep.case_worker_bindings TO PUBLIC",
        "ALTER TABLE aep.case_worker_bindings DISABLE TRIGGER USER",
        "ALTER TABLE aep.case_worker_bindings ALTER COLUMN evidence_bytes DROP NOT NULL",
        "ALTER TABLE aep.case_worker_bindings ADD COLUMN unexpected text",
        "GRANT EXECUTE ON FUNCTION aep.require_case_worker_binding() TO PUBLIC",
        "ALTER TABLE aep.lifecycle_registrations DISABLE TRIGGER USER",
    ],
)
@pytest.mark.parametrize("successor", [False, True])
def test_full_catalog_drift_refuses_on_both_sides(database, statement, successor):
    with database.connect() as connection:
        context(connection)
        if successor:
            migration.migrate_case_worker_purposes(connection, runtime(database))
        connection.execute(statement)
        with pytest.raises(ValueError, match="purpose schema rejected"):
            migration.migrate_case_worker_purposes(connection, runtime(database))
        with pytest.raises(ValueError, match="purpose schema rejected"):
            migration.verify_case_worker_purposes(connection, runtime(database))
        connection.rollback()


@pytest.mark.parametrize("mismatch", ["deployment", "environment", "pod", "expiry", "certificate"])
def test_deferred_original_joins_still_reject(database, mismatch):
    with database.connect() as connection:
        context(connection)
        migration.migrate_case_worker_purposes(connection, runtime(database))

        # Independently replace only the registry INSERT parameters, leaving
        # enrollment/evidence bytes and their hashes internally consistent.
        class Substitute:
            def execute(self, statement, parameters=None):
                if isinstance(statement, str) and statement.startswith(
                    "INSERT INTO aep.lifecycle_registrations"
                ):
                    parameters = list(parameters)
                    index, value = {
                        "deployment": (2, "other"),
                        "environment": (3, "other"),
                        "pod": (4, "other"),
                        "expiry": (5, "2026-12-04T00:02:01Z"),
                        "certificate": (1, "0" * 64),
                    }[mismatch]
                    parameters[index] = value
                return connection.execute(statement, parameters)

        with pytest.raises(
            psycopg.errors.CheckViolation, match="Worker registration binding mismatch"
        ):
            insert(Substitute(), tuples())
        connection.rollback()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE aep.case_worker_bindings SET evidence_sha256=evidence_sha256",
        "DELETE FROM aep.case_worker_bindings",
        "TRUNCATE aep.case_worker_bindings",
        "UPDATE aep.lifecycle_operator_receipts SET receipt=receipt",
        "DELETE FROM aep.lifecycle_operator_receipts",
    ],
)
def test_immutable_rows_and_receipts_preserved(database, statement):
    with database.connect() as connection:
        context(connection)
        migration.migrate_case_worker_purposes(connection, runtime(database))
        insert(connection, tuples())
        with pytest.raises(psycopg.Error):
            connection.execute(statement)
        connection.rollback()


def test_revocation_and_deferred_join_preserved(database):
    with database.connect() as connection:
        context(connection)
        migration.migrate_case_worker_purposes(connection, runtime(database))
        values = tuples()
        insert(connection, values)
        before = connection.execute("SELECT * FROM aep.case_worker_bindings").fetchall()
        connection.execute(
            "UPDATE aep.lifecycle_registrations SET revision=2,revoked_at=now() WHERE registration_id=%s",
            (values[0]["registration_id"],),
        )
        assert connection.execute("SELECT * FROM aep.case_worker_bindings").fetchall() == before
        with pytest.raises(psycopg.Error):
            connection.execute(
                "UPDATE aep.lifecycle_registrations SET revision=1,revoked_at=NULL WHERE registration_id=%s",
                (values[0]["registration_id"],),
            )
        connection.rollback()


@pytest.fixture(scope="module")
def upgraded_database():
    # Separate owner from the predecessor/candidate-qualification fixture.
    generator = database.__wrapped__()
    resource = next(generator)
    try:
        with resource.connect() as connection:
            context(connection)
            migration.migrate_case_worker_purposes(connection, runtime(resource))
        yield resource
    finally:
        generator.close()


def test_runtime_cannot_write_or_migrate(upgraded_database):
    with upgraded_database.connect(runtime=True) as connection:
        context(connection)
        assert connection.execute("SELECT count(*) FROM aep.case_worker_bindings").fetchone() == (
            0,
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("INSERT INTO aep.case_worker_bindings DEFAULT VALUES")
        connection.rollback()
    with upgraded_database.connect(runtime=True) as connection:
        context(connection)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            migration.migrate_case_worker_purposes(connection, runtime(upgraded_database))


def test_verifier_accepts_read_only_transaction(upgraded_database):
    with upgraded_database.connect() as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        context(connection)
        migration.verify_case_worker_purposes(connection, runtime(upgraded_database))


def test_current_initial_registrar_and_replay_unchanged(upgraded_database):
    async def run(protocol):
        async with protocol.running():
            await protocol.prepare()
            first = await protocol.register()
            replay = await protocol.register()
            assert replay == first and protocol.counts() == (1, 1, 1)
        return protocol.closed

    with tempfile.TemporaryDirectory(prefix="aep-case-purpose-initial-") as temporary:
        path = Path(temporary)
        path.chmod(0o700)
        evidence({"kind": "protocol", "directory": str(path)})
        protocol = ControlledWorker(path, upgraded_database)
        try:
            assert asyncio.run(run(protocol))
        finally:
            assert protocol.server is None or protocol.closed
    evidence({"kind": "protocol_closed", "directory": str(path), "absent": not path.exists()})


def test_foundation_precedes_lifecycle_and_concurrent_registration(database):
    # Separate transaction keeps the migration waiting on foundation while a
    # legitimate initial fixture insert commits. Observation never grants locks
    # or performs the product transition for the migration thread.
    pid_ready, completed = threading.Event(), threading.Event()
    result = {}

    def upgrade():
        try:
            with database.connect() as connection:
                context(connection)
                result["pid"] = connection.info.backend_pid
                pid_ready.set()
                migration.migrate_case_worker_purposes(connection, runtime(database))
                # Preserve the shared predecessor fixture for independent tests.
                migration.verify_case_worker_purposes(connection, runtime(database))
                connection.rollback()
        except Exception as exc:
            result["error"] = exc
        finally:
            completed.set()

    worker = threading.Thread(target=upgrade, name="case-purpose-migration")
    try:
        with database.connect() as blocker:
            context(blocker)
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
            )
            worker.start()
            assert pid_ready.wait(2)
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                locks = database.observe(
                    "SELECT locktype,relation::regclass::text,granted FROM pg_locks WHERE pid=%s",
                    (result["pid"],),
                )
                if any(kind == "advisory" and not granted for kind, _, granted in locks):
                    break
                assert not completed.wait(0.01)
            else:
                pytest.fail("foundation wait was not observed")
            assert not any(table in {"aep." + name for name in TABLES} for _, table, _ in locks)
            with database.connect() as writer:
                context(writer)
                insert(writer, tuples(schema.INITIAL))
        assert completed.wait(5)
    finally:
        if worker.ident is not None:
            worker.join(timeout=7)
        assert not worker.is_alive()
    assert "error" not in result, repr(result.get("error"))
    evidence({"kind": "migration_thread_joined", "joined": True})
