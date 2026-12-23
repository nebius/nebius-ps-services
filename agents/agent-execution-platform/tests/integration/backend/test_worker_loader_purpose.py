"""Local loader preparation and SQL mechanics, not installed or cluster authority.

The existing fixture provisions M66 through product migration owners, then adds
the accepted two-purpose contributor. Detached tuples are only SQL negatives;
positive credential registration uses the actual protected registrar/CSR owner.
"""

import asyncio
import copy
import hashlib
import json
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.worker_registration import ControlledWorker, evidence
from tests.fixtures.worker_registration import database as historical_database
from tests.integration import test_worker_message_registration as message_controls
from tests.integration import test_worker_registration as initial_controls
from tests.integration.backend import test_worker_registration_purpose_migration as controls

from ai_support.contracts import canonical_json
from ai_support.deployment_control import worker_loader_purpose_migration as migration
from ai_support.deployment_control import worker_loader_purpose_schema as schema
from ai_support.deployment_control import worker_registration_migration as original
from ai_support.deployment_control import worker_registration_purpose_migration as predecessor

pytestmark = pytest.mark.local_network


class ObservedWorker(ControlledWorker):
    """Observe the fixture's exact sockets without changing product behavior."""

    @asynccontextmanager
    async def running(self):
        ports = []
        try:
            async with super().running():
                ports = [sock.getsockname()[1] for sock in self.server.sockets]
                evidence({"kind": "loader_listener", "ports": ports})
                yield self
        finally:
            evidence({"kind": "loader_listener_closed", "ports": ports, "closed": self.closed})


@pytest.fixture(scope="module")
def database():
    generator = historical_database.__wrapped__()
    resource = next(generator)
    try:
        with resource.connect() as connection:
            controls.context(connection)
            predecessor.migrate_case_worker_purposes(connection, controls.runtime(resource))
        evidence({"kind": "loader_predecessor_setup", "ordinary_installation": False})
        yield resource
    finally:
        generator.close()


def test_source_catalog_is_independently_qualified(database):
    with database.connect() as connection:
        controls.context(connection)
        before = original._catalog(connection, controls.runtime(database), worker=True)
        assert controls.digest(canonical_json(before)) == migration.PREDECESSOR_SHA256
        # Separate declaration fixture, deliberately not migrate_case_worker_loader.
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
        after = original._catalog(connection, controls.runtime(database), worker=True)
        fingerprint = controls.digest(canonical_json(after))
        evidence({"kind": "loader_source_catalog", "sha256": fingerprint})
        retained = copy.deepcopy(after)
        retained["aep.case_worker_bindings"]["constraints"] = before["aep.case_worker_bindings"][
            "constraints"
        ]
        assert retained == before
        old = {row[0]: row for row in before["aep.case_worker_bindings"]["constraints"]}
        new = {row[0]: row for row in after["aep.case_worker_bindings"]["constraints"]}
        assert {name for name in old if old[name] != new[name]} == {
            name for name, _ in schema.CONSTRAINTS
        }
        connection.rollback()
        assert fingerprint == migration.LOADER_CATALOG_SHA256


def test_preserves_both_retained_purposes_and_exact_migration_replay(database):
    with database.connect() as connection:
        controls.context(connection)
        for purpose in (controls.schema.INITIAL, controls.schema.MESSAGE):
            controls.insert(connection, controls.tuples(purpose))
        before = controls.rows(connection)
        ledger = connection.execute(
            "SELECT * FROM aep.application_migrations ORDER BY version"
        ).fetchall()
        migration.migrate_case_worker_loader(connection, controls.runtime(database))
        assert controls.rows(connection) == before
        controls.insert(connection, controls.tuples(schema.LOADER))
        after = controls.rows(connection)
        migration.migrate_case_worker_loader(connection, controls.runtime(database))
        migration.verify_case_worker_loader(connection, controls.runtime(database))
        assert controls.rows(connection) == after
        assert (
            connection.execute(
                "SELECT * FROM aep.application_migrations ORDER BY version"
            ).fetchall()
            == ledger
        )
        connection.rollback()


@pytest.fixture
def retained_database():
    generator = database.__wrapped__()
    resource = next(generator)
    try:
        yield resource
    finally:
        generator.close()


def test_transition_preserves_actual_initial_and_message_registration_bytes(retained_database):
    database = retained_database

    async def enroll(purpose):
        with tempfile.TemporaryDirectory(prefix="aep-loader-retained-") as temporary:
            directory = Path(temporary)
            directory.chmod(0o700)
            protocol = ObservedWorker(directory, database, {"operation": purpose})
            if purpose == controls.schema.MESSAGE:
                protocol.private = directory / "private-commit-case-message"
            evidence({"kind": "protocol", "directory": str(directory)})
            try:
                async with protocol.running():
                    await protocol.prepare()
                    receipt = await protocol.register()
                    assert await protocol.register() == receipt
                    assert protocol.counts() == (1, 1, 1)
            finally:
                assert protocol.server is None or protocol.closed
        evidence(
            {
                "kind": "protocol_closed",
                "directory": str(directory),
                "absent": not directory.exists(),
            }
        )

    for purpose in (controls.schema.INITIAL, controls.schema.MESSAGE):
        asyncio.run(enroll(purpose))
    with database.connect() as connection:
        controls.context(connection)
        before = controls.rows(connection)
        migration.migrate_case_worker_loader(connection, controls.runtime(database))
        assert controls.rows(connection) == before
        migration.migrate_case_worker_loader(connection, controls.runtime(database))
        assert controls.rows(connection) == before
        connection.rollback()


@pytest.mark.parametrize("name", [name for name, _ in schema.CONSTRAINTS])
@pytest.mark.parametrize("damage", ["missing", "unvalidated", "partial", "historical"])
def test_authenticates_exact_two_purpose_predecessor(database, name, damage):
    with database.connect() as connection:
        controls.context(connection)
        connection.execute(
            sql.SQL("ALTER TABLE aep.case_worker_bindings DROP CONSTRAINT {}").format(
                sql.Identifier(name)
            )
        )
        if damage != "missing":
            definition = {
                "unvalidated": dict(controls.schema.CONSTRAINTS)[name] + " NOT VALID",
                "partial": dict(schema.CONSTRAINTS)[name],
                "historical": dict(original.schema.TABLE_CONSTRAINTS)[name],
            }[damage]
            connection.execute(
                sql.SQL("ALTER TABLE aep.case_worker_bindings ADD CONSTRAINT {} ").format(
                    sql.Identifier(name)
                )
                + sql.SQL(definition)
            )
        before = original._catalog(connection, controls.runtime(database), worker=True)
        with pytest.raises(ValueError, match="purpose schema rejected"):
            migration.migrate_case_worker_loader(connection, controls.runtime(database))
        assert original._catalog(connection, controls.runtime(database), worker=True) == before
        connection.rollback()


@pytest.mark.parametrize(
    "fault",
    [
        "purpose",
        "missing",
        "extra",
        "digest",
        "issuer",
        "csr",
        "worker",
        "audience",
        "role",
        "seal",
        "jira",
    ],
)
def test_direct_sql_rejects_crossed_loader_identity_and_recomputed_digests(database, fault):
    enrollment, proof, receipt = values = controls.tuples(schema.LOADER)
    response = proof["install_response"]
    if fault == "purpose":
        response["credential_purpose"] = controls.schema.MESSAGE
    elif fault == "missing":
        response.pop("credential_purpose")
    elif fault == "extra":
        response["extra"] = True
    elif fault == "issuer":
        proof["issuer_trust_digest"] = "0" * 64
    elif fault == "csr":
        response["csr_sha256"] = "0" * 64
    elif fault == "worker":
        proof["worker_after"]["pod"]["uid"] = "other"
    elif fault == "audience":
        enrollment["audience"] = "foreign"
    elif fault == "role":
        enrollment["service_role"] = "lifecycle-jobs"
    elif fault in {"seal", "jira"}:
        enrollment["operation"] = (
            "seal_case_generation" if fault == "seal" else "prepare_jira_effect"
        )
        response["credential_purpose"] = enrollment["operation"]
    # Recompute outer joins and, for wrong-purpose attacks, the request digest.
    proof["enrollment_sha256"] = response["enrollment_digest"] = controls.digest(
        canonical_json(enrollment)
    )
    if fault in {"purpose", "seal", "jira", "audience", "role"}:
        intent = {
            name: response[name]
            for name in (
                "schema_version",
                "operation",
                "registration_id",
                "pod_uid",
                "enrollment_digest",
                "expires_at",
                "csr_sha256",
                "certificate_chain_digest",
                "credential_purpose",
            )
        }
        intent["issuer_trust_digest"] = proof["issuer_trust_digest"]
        response["request_digest"] = controls.digest(canonical_json(intent))
    elif fault == "digest":
        response["request_digest"] = "0" * 64
    receipt["enrollment_sha256"] = proof["enrollment_sha256"]
    receipt["evidence_sha256"] = controls.digest(canonical_json(proof))
    with database.connect() as connection:
        controls.context(connection)
        migration.migrate_case_worker_loader(connection, controls.runtime(database))
        with pytest.raises(psycopg.errors.CheckViolation):
            controls.insert(connection, values)
        connection.rollback()


@pytest.mark.parametrize("successor", [False, True])
@pytest.mark.parametrize("damage", ["acl", "column", "trigger", "function"])
def test_full_catalog_drift_refuses_without_repair(database, successor, damage):
    with database.connect() as connection:
        controls.context(connection)
        if successor:
            migration.migrate_case_worker_loader(connection, controls.runtime(database))
        if damage == "acl":
            connection.execute(
                sql.SQL("REVOKE SELECT ON aep.case_worker_bindings FROM {}").format(
                    sql.Identifier(controls.runtime(database))
                )
            )
        else:
            connection.execute(
                {
                    "column": "ALTER TABLE aep.case_worker_bindings ADD COLUMN unexpected text",
                    "trigger": "ALTER TABLE aep.case_worker_bindings DISABLE TRIGGER USER",
                    "function": "ALTER FUNCTION aep.require_case_worker_binding() STABLE",
                }[damage]
            )
        before = original._catalog(connection, controls.runtime(database), worker=True)
        with pytest.raises(ValueError, match="purpose schema rejected"):
            migration.migrate_case_worker_loader(connection, controls.runtime(database))
        with pytest.raises(ValueError, match="purpose schema rejected"):
            migration.verify_case_worker_loader(connection, controls.runtime(database))
        assert original._catalog(connection, controls.runtime(database), worker=True) == before
        connection.rollback()


def test_failed_postcondition_rolls_back_both_constraints(database, monkeypatch):
    with database.connect() as connection:
        controls.context(connection)
        before = original._catalog(connection, controls.runtime(database), worker=True)

    def reject(*_):
        raise ValueError("declared loader postcondition fault")

    monkeypatch.setattr(migration, "verify_case_worker_loader", reject)
    with pytest.raises(ValueError, match="declared loader"), database.connect() as connection:
        controls.context(connection)
        migration.migrate_case_worker_loader(connection, controls.runtime(database))
    with database.connect() as connection:
        controls.context(connection)
        assert original._catalog(connection, controls.runtime(database), worker=True) == before


@pytest.mark.parametrize("mismatch", ["deployment", "environment", "pod", "expiry", "certificate"])
def test_loader_keeps_deferred_registration_joins(database, mismatch):
    with database.connect() as connection:
        controls.context(connection)
        migration.migrate_case_worker_loader(connection, controls.runtime(database))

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
            controls.insert(Substitute(), controls.tuples(schema.LOADER))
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
def test_loader_rows_and_receipts_remain_immutable(database, statement):
    with database.connect() as connection:
        controls.context(connection)
        migration.migrate_case_worker_loader(connection, controls.runtime(database))
        controls.insert(connection, controls.tuples(schema.LOADER))
        with pytest.raises(psycopg.Error):
            connection.execute(statement)
        connection.rollback()


@pytest.fixture(scope="module")
def upgraded_database():
    # Separate ownership keeps predecessor controls independent of test order.
    generator = database.__wrapped__()
    resource = next(generator)
    try:
        with resource.connect() as connection:
            controls.context(connection)
            migration.migrate_case_worker_loader(connection, controls.runtime(resource))
        yield resource
    finally:
        generator.close()


def test_runtime_remains_select_only_and_verifier_is_read_only(upgraded_database):
    with upgraded_database.connect(runtime=True) as connection:
        controls.context(connection)
        connection.execute("SELECT count(*) FROM aep.case_worker_bindings").fetchone()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("INSERT INTO aep.case_worker_bindings DEFAULT VALUES")
    with upgraded_database.connect() as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        controls.context(connection)
        migration.verify_case_worker_loader(connection, controls.runtime(upgraded_database))


@pytest.fixture
def protocol(upgraded_database):
    with tempfile.TemporaryDirectory(prefix="aep-case-loader-") as temporary:
        directory = Path(temporary)
        directory.chmod(0o700)
        value = ObservedWorker(directory, upgraded_database, {"operation": schema.LOADER})
        value.private = directory / "private-load-case-commands"
        evidence({"kind": "protocol", "directory": str(directory)})
        try:
            yield value
        finally:
            assert value.server is None or value.closed
    evidence(
        {"kind": "protocol_closed", "directory": str(directory), "absent": not directory.exists()}
    )


def test_actual_loader_prepare_install_and_exact_replay(protocol):
    async def run():
        async with protocol.running():
            prepared = await protocol.prepare()
            assert prepared["credential_purpose"] == schema.LOADER
            receipt = await protocol.register()
            before = list(protocol.exec_operations)
            files = {
                str(p.relative_to(protocol.private)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in protocol.private.rglob("*")
                if p.is_file()
            }
            assert await protocol.register() == receipt
            assert protocol.exec_operations == before
            assert files == {
                str(p.relative_to(protocol.private)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in protocol.private.rglob("*")
                if p.is_file()
            }
            assert protocol.counts() == (1, 1, 1)
            response = json.loads((protocol.private / "installed/response.json").read_bytes())
            assert response["credential_purpose"] == schema.LOADER
            assert response["certificate_sha256"] == receipt["certificate_sha256"]

    asyncio.run(run())


def test_actual_loader_peer_is_refused_by_initial_only_reader(protocol):
    message_controls.test_actual_message_peer_cannot_use_initial_current_worker_reader(protocol)


def test_concurrent_loader_enrollment_commits_one_original_tuple(protocol):
    message_controls.test_concurrent_message_retry_commits_one_original_tuple(protocol)


def test_cancelled_loader_install_joins_without_registering(protocol):
    message_controls.test_cancelled_message_install_joins_without_registering(protocol)


@pytest.mark.parametrize("expiry", ["lease", "protected"])
@pytest.mark.parametrize("release", ["before_expiry", "after_expiry"])
def test_loader_final_guard_wait_rechecks_independent_expiry(protocol, expiry, release):
    initial_controls.test_final_guard_wait_rechecks_independent_deadlines(protocol, expiry, release)


def test_initial_registrar_and_replay_remain_unchanged(upgraded_database):
    controls.test_current_initial_registrar_and_replay_unchanged(upgraded_database)
