"""Explicit forward-fixture SQL mechanics, never signed enrollment or current authority."""

import asyncio
import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from queue import Queue
from threading import Event

import pytest
from psycopg import Error
from tests.fixtures.domain_enrollment import authority, command, synthetic_transition
from tests.fixtures.foundation import DatabaseFixture, protected_file
from tests.fixtures.installation_database import original_database_fixture
from tests.integration.test_installation_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_installation_database import objects as objects
from tests.integration.test_installation_database import package_resources as package_resources
from tests.integration.test_installation_database import verifier as verifier

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.domain_enrollment import original_domain_enrollment
from ai_support.deployment_control.domain_enrollment_authority import (
    FILES,
    EnrollmentAuthorityRecord,
    _load,
)
from ai_support.deployment_control.installation_database import initialize_original_database
from ai_support.deployment_control.registry import _bounds
from ai_support.domain_budgets.enrollment import _read
from ai_support.domain_budgets.enrollment_guard import _enter
from ai_support.domain_budgets.enrollment_migration import (
    CONSTRAINTS,
    TABLES,
    install_forward_fixture,
)
from ai_support.domain_budgets.enrollment_predecessor_schema import _verify_budgets
from ai_support.domain_budgets.enrollment_records import (
    CLOSE_BYTES,
    HEAD_BYTES,
    MAX_BYTES,
    MAX_ROWS,
    RECORD_BYTES,
    Capacity,
    EnrollmentError,
)
from ai_support.domain_budgets.enrollment_schema import verify_forward_catalog

pytestmark = pytest.mark.local_network


def test_independent_source_catalog_reference(record_property):
    """Declare and freeze reference DDL before any separate transition trial.

    This case is setup/catalog derivation, not product transition qualification.
    It never reads a target trial to obtain expected results.
    """
    destination = os.environ.get("AEP_ENROLLMENT_REFERENCE_OUTPUT")
    if destination is None:
        pytest.skip("Explicit independent source-reference output required")
    path = Path(destination)
    assert not path.exists()
    with DatabaseFixture() as database:
        record_property("enrollment_reference_container", database.container_id)
        record_property("enrollment_reference_volumes", json.dumps(database.volume_ids))
        record_property("enrollment_reference_directory", str(database.directory))
        domain = "knowledge_db"
        binding = database.bindings["knowledge"]
        ledger = binding["migration_ledger"]
        before = database.observe(
            f"SELECT version,applied_at FROM {ledger} ORDER BY version", domain=domain
        )
        with database.connect(domain) as connection:
            install_forward_fixture(connection, binding)
        expected = {}
        for name in TABLES:
            rows = database.observe(
                "SELECT conname,pg_get_constraintdef(oid,false),convalidated,conenforced,condeferrable,condeferred "
                "FROM pg_constraint WHERE conrelid=to_regclass(%s) AND contype<>'n' ORDER BY conname",
                ("aep." + name,),
                domain=domain,
            )
            assert {row[0] for row in rows} == set(CONSTRAINTS[name])
            expected[name] = rows
        assert (
            database.observe(
                f"SELECT version,applied_at FROM {ledger} ORDER BY version", domain=domain
            )
            == before
        )
        path.write_text(
            json.dumps(
                {"classification": "independent_source_ddl_reference", "constraints": expected},
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )


@pytest.fixture(scope="module")
def target_database(record_testsuite_property):
    with DatabaseFixture() as database:
        record_testsuite_property("enrollment_target_container", database.container_id)
        record_testsuite_property("enrollment_target_volumes", json.dumps(database.volume_ids))
        record_testsuite_property("enrollment_target_directory", str(database.directory))
        for domain in ("application_db", "knowledge_db", "memory_db"):
            binding = database.bindings[domain.removesuffix("_db")]
            with database.connect(domain) as connection:
                install_forward_fixture(connection, binding)
        yield database


def snapshot(database, domain):
    return {
        name: database.observe(
            f"SELECT to_jsonb(t) FROM aep.{name} t ORDER BY to_jsonb(t)::text", domain=domain
        )
        for name in TABLES
    }


def guard_orders(database, domain, purpose):
    """Both declared arrivals serialize on the guard before any source/head lock."""
    for first, second in (("writer", "closer"), ("closer", "writer")):
        entered, release, attempted = Event(), Event(), Event()
        backend, order = Queue(), Queue()

        def held(label=first, recorder=order, marker=entered, unblock=release):
            with database.connect(domain) as connection:
                _bounds(connection)
                _enter(connection, domain, purpose.record["identity"])
                recorder.put(label)
                marker.set()
                assert unblock.wait(3)

        def waiting(label=second, recorder=order, marker=entered, starting=attempted, pids=backend):
            assert marker.wait(3)
            with database.connect(domain) as connection:
                _bounds(connection)
                pids.put(connection.info.backend_pid)
                starting.set()
                _enter(connection, domain, purpose.record["identity"])
                recorder.put(label)

        with ThreadPoolExecutor(max_workers=2) as pool:
            one, two = pool.submit(held), pool.submit(waiting)
            try:
                assert attempted.wait(3)
                pid = backend.get(timeout=1)
                end = time.monotonic() + 1
                while not database.observe(
                    "SELECT cardinality(pg_blocking_pids(%s))", (pid,), domain=domain
                )[0][0]:
                    assert time.monotonic() < end
                    time.sleep(0.01)
                assert order.get(timeout=1) == first and order.empty()
            finally:
                release.set()
            one.result(timeout=5)
            two.result(timeout=5)
            assert order.get(timeout=1) == second and order.empty()


@pytest.mark.parametrize("domain", ("application_db", "knowledge_db", "memory_db"))
def test_forward_fixture_terminal_cas_replay_guards_and_catalog(target_database, domain):
    database = target_database
    binding = database.bindings[domain.removesuffix("_db")]
    purpose = authority(domain)
    original_ledger = database.observe(
        f"SELECT version,applied_at FROM {binding['migration_ledger']} ORDER BY version",
        domain=domain,
    )
    with database.connect(domain) as connection:
        verify_forward_catalog(connection, binding)
        _verify_budgets(
            connection,
            binding["owner_role"],
            binding["runtime_role"],
            allocation_migration_role=binding["migration_role"],
        )
    # Declared catalog-corruption controls roll back independently; none is a
    # repair or baseline for subsequent expected catalog checks.
    for mutation in (
        "ALTER TABLE aep.domain_enrollment_head NO FORCE ROW LEVEL SECURITY",
        "ALTER FUNCTION aep.enrollment_assert_guard() SECURITY DEFINER",
        "ALTER TABLE aep.domain_enrollment_operations DISABLE TRIGGER immutable",
        "ALTER TABLE aep.domain_enrollment_head DROP CONSTRAINT domain_enrollment_head_bytes",
        "ALTER TABLE aep.domain_enrollment_head ADD COLUMN unexpected text",
        "CREATE FUNCTION aep.enrollment_assert_guard(text) RETURNS void LANGUAGE plpgsql AS $$ BEGIN RETURN; END $$",
        f"GRANT INSERT ON aep.domain_enrollment_head TO {binding['runtime_role']}",
    ):
        with (
            pytest.raises(EnrollmentError, match="domain_enrollment_catalog"),
            database.connect(domain) as connection,
        ):
            connection.execute(mutation)
            verify_forward_catalog(connection, binding)
        with database.connect(domain) as connection:
            verify_forward_catalog(connection, binding)
    guard_orders(database, domain, purpose)
    before = snapshot(database, domain)
    with (
        pytest.raises(EnrollmentError, match="domain_enrollment_guard_order"),
        database.connect(domain) as connection,
    ):
        connection.execute("SELECT tenant_id FROM aep.budget_allocations FOR UPDATE")
        _enter(connection, domain, purpose.record["identity"])
    for statement in (
        "SELECT aep.enrollment_assert_guard()",
        "SELECT aep.budget_reserve('{}'::jsonb)",
        "UPDATE aep.budget_allocations SET closed=true WHERE false",
    ):
        with (
            pytest.raises(Error, match="domain_enrollment_guard_missing"),
            database.connect(domain) as connection,
        ):
            connection.execute(statement)
    with (
        pytest.raises(Error, match="domain_enrollment_source_owner_unavailable"),
        database.connect(domain) as connection,
    ):
        _bounds(connection)
        _enter(connection, domain, purpose.record["identity"])
        connection.execute("UPDATE aep.budget_allocations SET closed=true WHERE false")
    assert snapshot(database, domain) == before
    # Injected conservative liabilities prove storage mechanics only. They are
    # deliberately never passed through the genuine original-owned adapter.
    capacity = Capacity(MAX_ROWS - 5, MAX_BYTES - HEAD_BYTES - 2 * RECORD_BYTES - CLOSE_BYTES)
    with (
        pytest.raises(RuntimeError, match="declared rollback"),
        database.connect(domain) as connection,
    ):
        synthetic_transition(connection, purpose, command(purpose), initial_capacity=capacity)
        raise RuntimeError("declared rollback")
    assert snapshot(database, domain) == before
    with database.connect(domain) as connection:
        enrolled = synthetic_transition(
            connection, purpose, command(purpose), initial_capacity=capacity
        )
    assert enrolled.capacity.rows == MAX_ROWS and enrolled.capacity.bytes == MAX_BYTES
    enrolled_snapshot = snapshot(database, domain)
    with database.connect(domain) as connection:
        replay = synthetic_transition(connection, purpose, command(purpose))
    assert replay.replay and replay.receipt == enrolled.receipt
    assert snapshot(database, domain) == enrolled_snapshot
    for changes in ({"operation_id": "new-alias"}, {"expected_revision": 2}, {"expected_fence": 2}):
        request = (
            command(purpose, **changes)
            if "operation_id" in changes
            else command(purpose, "close", **changes)
        )
        with pytest.raises(EnrollmentError), database.connect(domain) as connection:
            synthetic_transition(connection, purpose, request)
        assert snapshot(database, domain) == enrolled_snapshot
    # Commit the actual transition, then discard the application-level reply.
    with database.connect(domain) as connection:
        closed = synthetic_transition(connection, purpose, command(purpose, "close"))
    terminal = snapshot(database, domain)
    for request, receipt in (
        (command(purpose), enrolled.receipt),
        (command(purpose, "close"), closed.receipt),
    ):
        with database.connect(domain) as connection:
            replay = synthetic_transition(connection, purpose, request)
        assert replay.replay and replay.receipt == receipt
        assert snapshot(database, domain) == terminal
    # Explicit negative data-corruption trial. Restore catalog before readback so
    # the denial proves the row-key/immutable-byte join, not a disabled trigger.
    with (
        pytest.raises(EnrollmentError, match="domain_enrollment_history"),
        database.connect(domain) as connection,
    ):
        _bounds(connection)
        _enter(connection, domain, purpose.record["identity"])
        connection.execute("ALTER TABLE aep.domain_enrollment_operations DISABLE TRIGGER immutable")
        connection.execute(
            "UPDATE aep.domain_enrollment_operations SET operation_id='corrupt-key' WHERE action='enroll'"
        )
        connection.execute("ALTER TABLE aep.domain_enrollment_operations ENABLE TRIGGER immutable")
        _read(connection)
    assert snapshot(database, domain) == terminal
    for name in TABLES:
        for action in (f"DELETE FROM aep.{name}", f"TRUNCATE aep.{name}"):
            with pytest.raises(Error), database.connect(domain) as connection:
                _bounds(connection)
                _enter(connection, domain, purpose.record["identity"])
                connection.execute(action)
            assert snapshot(database, domain) == terminal
        with pytest.raises(Error), database.connect(domain, runtime=True) as connection:
            connection.execute("SELECT set_config('aep.tenant_id','deployment',true)")
            connection.execute(f"SELECT * FROM aep.{name}")
    with database.connect(domain) as connection:
        verify_forward_catalog(connection, binding)
    assert (
        database.observe(
            f"SELECT version,applied_at FROM {binding['migration_ledger']} ORDER BY version",
            domain=domain,
        )
        == original_ledger
    )


def historical_original_rows(trial, domain):
    """Observe each genuine original at its fixed domain-owned tables."""
    if domain == "application_db":
        return trial.rows()
    assert domain in ("knowledge_db", "memory_db")
    return {
        name: trial.database.observe(
            f"SELECT row_to_json(t)::text FROM aep.{name} t ORDER BY row_to_json(t)::text",
            domain=domain,
        )
        for name in ("domain_installation_originals", "domain_schema_origin")
    }


@pytest.mark.parametrize("domain", ("application_db", "knowledge_db", "memory_db"))
def test_genuine_historical_custody_never_authorizes_forward_fixture(
    tmp_path,
    monkeypatch,
    record_property,
    package_resources,
    objects,
    verifier,
    domain,
):
    """Actual signed M66/M2 originals, exact complete pin join, forward effect refusal."""
    archive = os.environ.get("AEP_TEST_MIGRATION_WHEEL")
    if archive is None:
        pytest.skip("Explicit approved ordinary M66 wheel required")
    wheel = Path(archive).read_bytes()
    record_property("enrollment_genuine_archive_sha256", hashlib.sha256(wheel).hexdigest())
    with original_database_fixture(
        tmp_path,
        objects,
        monkeypatch,
        record_property,
        verifier,
        application_wheel=wheel,
        domain=domain,
    ) as trial:
        record_property("enrollment_genuine_container", trial.database.container_id)
        record_property("enrollment_genuine_volumes", json.dumps(trial.database.volume_ids))
        record_property("enrollment_genuine_directory", str(trial.database.directory))
        root = trial.provision()

        async def run():
            creation = trial.arguments(root)
            try:
                result = await initialize_original_database(**creation)
                assert result.state == "present"
            finally:
                assert creation["witness"].close()
            before = historical_original_rows(trial, domain)
            values = trial.arguments(root, expires_at=datetime.now(UTC) + timedelta(seconds=410))
            owner = None
            try:
                async with original_domain_enrollment(**values) as owner:
                    observation = await owner.observe()
                    assert observation.domain == domain
                    assert (
                        observation.forward_authorized is False
                        and observation.qualified_for_runtime is False
                    )
                    assert owner._opened_connection.pgconn.ssl_in_use
                    payload = strict_json(owner._lineage.payload_raw)
                    initial = owner._lineage.originals.journal.installation
                    value = authority(domain).record | {
                        "identity": payload["origin"]["identity"],
                        "installation_operation_id": initial.value["intent"]["operation_id"],
                        "original_authority_sha256": hashlib.sha256(initial.raw).hexdigest(),
                        "database_origin_sha256": hashlib.sha256(
                            canonical_json(payload["origin"])
                        ).hexdigest(),
                        "schema_origin_sha256": hashlib.sha256(
                            canonical_json(payload["schema"]["origin"])
                        ).hexdigest(),
                        "binding_sha256": hashlib.sha256(
                            canonical_json(payload["binding"])
                        ).hexdigest(),
                        "journal_pin_sha256": hashlib.sha256(
                            canonical_json(payload["pin_record"]["pin"])
                        ).hexdigest(),
                    }
                    # Explicit custodian-input negative; this file is not a product result.
                    purpose_file = root / FILES[domain]
                    protected_file(purpose_file, canonical_json(value))
                    with pytest.raises(EnrollmentError, match="domain_enrollment_scope"):
                        _load(owner)
                    value["journal_pin_sha256"] = hashlib.sha256(
                        canonical_json(payload["pin_record"])
                    ).hexdigest()
                    purpose_file.write_bytes(canonical_json(value))
                    captured = _load(owner)
                    purpose = EnrollmentAuthorityRecord(canonical_json(value))
                    assert captured.record.canonical_bytes == purpose.canonical_bytes
                    with pytest.raises(
                        EnrollmentError, match="domain_enrollment_forward_authority_unavailable"
                    ):
                        await owner.execute(command(purpose).canonical_bytes)
                assert owner._opened_connection.closed and owner._cleanup_task.done()
                assert not owner._directory.exists() and not owner._workers
            finally:
                assert values["witness"].close()
            assert historical_original_rows(trial, domain) == before
            assert trial.database.observe(
                "SELECT to_regclass('aep.domain_enrollment_head')", domain=domain
            ) == [(None,)]

        asyncio.run(run())
