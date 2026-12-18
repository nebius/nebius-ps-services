"""Real M71/M3 SQL component effects with declared synthetic authentication seams.

The original-file refresh, authority, signed policy and import authentication below
are substituted fixtures. They do not qualify genuine enrollment or installed
originals. The actual owner task joining, transaction/connection, complete schema
verification, locks, census, participant, records and SQL persistence run unchanged.
Application verifier bindings explicitly select the complete test-only M71 snapshot;
this is historical component mechanics, not current M72 qualification.
"""

import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic
from types import SimpleNamespace

import psycopg
import pytest
from tests.fixtures import installation_schema_m71 as installation_schema
from tests.fixtures.current_source_registration import projection
from tests.fixtures.domain_enrollment import authority, command
from tests.fixtures.installation_schema_m71 import synthetic_projection
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase
from tests.unit.test_c10_tail_records import binding
from tests.unit.test_c10_tail_transitions import History

from ai_support.contracts import canonical_json
from ai_support.db import (
    domain_installation_originals,
    domain_installation_schema,
)
from ai_support.deployment_control import c10_source_guard as guard
from ai_support.deployment_control import domain_enrollment as owner_module
from ai_support.deployment_control import domain_enrollment_effects as effects
from ai_support.deployment_control import domain_enrollment_inventory as inventory
from ai_support.domain_budgets import c10_tail_storage as current
from ai_support.domain_budgets.c10_tail_records import C10Head, capacity_totals
from ai_support.domain_budgets.enrollment_records import (
    MAX_BYTES,
    MAX_ROWS,
    EnrollmentError,
    digest,
    encode,
)

pytestmark = pytest.mark.local_network
DOMAINS = ("application_db", "knowledge_db", "memory_db")
METADATA = ("domain_enrollment_head", "domain_enrollment_operations", "domain_enrollment_tail")


@contextmanager
def component_database(domain):
    selected = (
        projection() if domain == "application_db" else synthetic_projection({"domain": domain})
    )
    assert (selected["origin"]["target_version"], selected["origin"]["postconditions_version"]) == (
        (71, 21) if domain == "application_db" else (3, 2)
    )
    module = installation_schema if domain == "application_db" else domain_installation_schema
    with OwnedDatabase(migrate_schemas=False) as database:
        with database.connect(domain) as connection:
            module.create_schema(
                connection, database.bindings[domain.removesuffix("_db")], selected
            )
            module.verify_schema(
                connection, database.bindings[domain.removesuffix("_db")], selected
            )
        yield database, selected


def snapshot(database, domain):
    return tuple(
        database.observe("SELECT * FROM aep." + table + " ORDER BY 1", domain=domain)
        for table in METADATA
    )


@contextmanager
def component_owner(monkeypatch, database, selected, domain, directory):
    purpose = authority(domain)
    payload = {
        "binding": database.bindings[domain.removesuffix("_db")],
        "schema": selected,
        "origin": {"identity": purpose.record["identity"]},
    }
    retained = []
    lineage = SimpleNamespace(
        payload_raw=canonical_json(payload),
        end=monotonic() + 60,
        journal=SimpleNamespace(end=monotonic() + 60),
        before_effect=lambda: None,
        owners=SimpleNamespace(retain=retained.append),
        originals=SimpleNamespace(profile=SimpleNamespace(domain=domain)),
    )
    owner = owner_module._DomainEnrollmentOwner(
        lineage,
        None,
        directory,
        Event(),
        datetime.now(UTC) + timedelta(seconds=60),
        original_inputs=None,
        selection=None,
        review_inputs=None,
        verifier=None,
    )
    with psycopg.connect(database.migration_urls[domain], autocommit=True) as connection:
        owner._connection = owner._opened_connection = connection

        async def refresh():
            owner._local()

        owner._refresh = refresh

        def load(actual):
            actual._local()
            return SimpleNamespace(
                _owner=actual,
                record=authority(actual._lineage.originals.profile.domain),
                recheck=actual._local,
            )

        async def prepare(actual, bound):
            # Exact authenticated-original and policy verification seam only.
            assert (
                actual._opened_connection.info.transaction_status
                == psycopg.pq.TransactionStatus.IDLE
            )

            def recheck(selected_owner, selected_authority):
                assert selected_owner is actual and selected_authority is bound
                selected_owner._local()

            return SimpleNamespace(recheck=recheck)

        def capture(actual, bound):
            actual._local()
            assert actual._inventory_connection is actual._opened_connection
            if actual._lineage.originals.profile.domain == "application_db":
                # Application import authentication is an explicit fixture seam;
                # the separate 30-source census and retained-grant check are real.
                return SimpleNamespace(record={})
            tables, counts, total = inventory._read_nonapplication(
                actual._opened_connection, actual._local
            )
            source = digest(
                encode(
                    {"domain": domain, "authority_sha256": bound.record.digest, "tables": tables}
                )
            )
            return SimpleNamespace(
                record={
                    "row_counts": counts,
                    "source_bytes": total,
                    "completion_reserved_bytes": 0,
                    "source_sha256": source,
                }
            )

        monkeypatch.setattr(guard, "_original_owner", lambda actual: actual._local())
        monkeypatch.setattr(guard, "validate_payload", lambda value: value)
        if domain == "application_db":
            # Complete historical predicates, no skipped checks or stubs.
            monkeypatch.setattr(guard, "verify_schema", installation_schema.verify_schema)
            monkeypatch.setattr(owner_module, "verify_schema", installation_schema.verify_schema)
            monkeypatch.setattr(current, "verify_current_schema", installation_schema.verify_schema)
        monkeypatch.setattr(owner_module, "validate_payload", lambda value: value)
        monkeypatch.setattr(owner_module, "_pair", lambda *_: "present")
        monkeypatch.setattr(owner_module, "_require_unsealed", lambda *_: None)
        monkeypatch.setattr(domain_installation_originals, "observe_original", lambda *_: "present")
        monkeypatch.setattr(effects, "_load", load)
        monkeypatch.setattr(current, "_load", load)
        monkeypatch.setattr(effects, "_prepare", prepare)
        monkeypatch.setattr(effects, "_capture", capture)
        monkeypatch.setattr(effects, "_capture_nonapplication", capture)
        try:
            yield owner, purpose
        finally:
            assert not owner._busy and not owner._workers
            assert owner._current_source_connection is owner._current_source_lease is None
            assert owner._inventory_connection is owner._inventory_policy is None
            assert connection.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
            owner._active = False


@pytest.mark.parametrize("domain", DOMAINS)
def test_commit_observe_close_and_exact_replay_without_new_admission(monkeypatch, tmp_path, domain):
    with component_database(domain) as (database, selected):
        with component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose):
            request = command(purpose)
            receipt = asyncio.run(owner.execute(request.canonical_bytes))
            committed = snapshot(database, domain)
            assert tuple(map(len, committed)) == (1, 1, 1)
            readback = asyncio.run(owner.observe_command(request.canonical_bytes))
            assert readback.receipt_bytes == receipt and readback.command_sha256 == request.digest
            assert readback.qualified_for_runtime is False
            assert readback.authority_sha256 == purpose.digest and readback.tail_sequence == 1
            assert snapshot(database, domain) == committed

            def forbidden(*_):
                pytest.fail(
                    "metadata-only replay/close tried new policy, inventory or source admission"
                )

            monkeypatch.setattr(effects, "_prepare", forbidden)
            monkeypatch.setattr(effects, "_capture", forbidden)
            monkeypatch.setattr(effects, "_open_window", forbidden)
            monkeypatch.setattr(current, "_source_current", forbidden)
            monkeypatch.setattr(current, "_capture_current", forbidden)
            close = command(purpose, "close")
            closing = asyncio.run(owner.execute(close.canonical_bytes))
            closed = snapshot(database, domain)
            assert tuple(map(len, closed)) == (1, 2, 2)
            assert asyncio.run(owner.execute(request.canonical_bytes)) == receipt
            assert asyncio.run(owner.execute(close.canonical_bytes)) == closing
            assert snapshot(database, domain) == closed
        # A different owner recovers the exact prior receipt after a lost reply.
        with component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose):
            assert asyncio.run(owner.execute(command(purpose).canonical_bytes)) == receipt
            assert snapshot(database, domain) == closed


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("action", ("enroll", "close"))
@pytest.mark.parametrize("failed_write", (1, 2, 3))
def test_each_metadata_write_rolls_back_without_receipt(
    monkeypatch, tmp_path, domain, action, failed_write
):
    with component_database(domain) as (database, selected):
        with component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose):
            if action == "close":
                asyncio.run(owner.execute(command(purpose).canonical_bytes))
            before = snapshot(database, domain)
            original, writes = psycopg.Connection.execute, []

            def fail_after_write(connection, query, *args, **kwargs):
                result = original(connection, query, *args, **kwargs)
                if (
                    connection is owner._opened_connection
                    and isinstance(query, str)
                    and query.startswith(
                        ("INSERT INTO aep.domain_enrollment_", "UPDATE aep.domain_enrollment_")
                    )
                ):
                    writes.append(query.split("(")[0])
                    if len(writes) == failed_write:
                        raise RuntimeError("declared metadata fault")
                return result

            monkeypatch.setattr(psycopg.Connection, "execute", fail_after_write)
            with pytest.raises(EnrollmentError):
                asyncio.run(owner.execute(command(purpose, action).canonical_bytes))
            assert len(writes) == failed_write
        assert snapshot(database, domain) == before


@pytest.mark.parametrize("domain", DOMAINS)
@pytest.mark.parametrize("fault", ("command", "role", "catalog"))
def test_refusals_leave_exact_committed_bytes(monkeypatch, tmp_path, domain, fault):
    with component_database(domain) as (database, selected):
        with component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose):
            receipt = asyncio.run(owner.execute(command(purpose).canonical_bytes))
            assert receipt
        before = snapshot(database, domain)
        with component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose):
            request = (
                command(purpose, operation_id="different")
                if fault == "command"
                else command(purpose)
            )
            if fault == "role":
                with psycopg.connect(database.runtime_urls[domain], autocommit=True) as runtime:
                    original = owner._connection
                    owner._connection = owner._opened_connection = runtime
                    try:
                        with pytest.raises(EnrollmentError):
                            asyncio.run(owner.execute(request.canonical_bytes))
                    finally:
                        owner._connection = owner._opened_connection = original
            elif fault == "catalog":
                with database.connect(domain) as connection:
                    connection.execute(
                        "ALTER TABLE aep.domain_enrollment_tail NO FORCE ROW LEVEL SECURITY"
                    )
                with pytest.raises(EnrollmentError):
                    asyncio.run(owner.execute(request.canonical_bytes))
                with database.connect(domain) as connection:
                    connection.execute(
                        "ALTER TABLE aep.domain_enrollment_tail FORCE ROW LEVEL SECURITY"
                    )
            else:
                with pytest.raises(EnrollmentError):
                    asyncio.run(owner.execute(request.canonical_bytes))
        assert snapshot(database, domain) == before


@pytest.mark.parametrize("domain", DOMAINS)
def test_cancel_waits_for_original_sql_task_and_rolls_back(monkeypatch, tmp_path, domain):
    with component_database(domain) as (database, selected):
        with component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose):
            entered, release, joined = Event(), Event(), Event()
            original = psycopg.Connection.execute

            def barrier(connection, query, *args, **kwargs):
                result = original(connection, query, *args, **kwargs)
                if (
                    connection is owner._opened_connection
                    and isinstance(query, str)
                    and query.startswith("INSERT INTO aep.domain_enrollment_head")
                ):
                    entered.set()
                    try:
                        assert release.wait(4)
                    finally:
                        joined.set()
                return result

            monkeypatch.setattr(psycopg.Connection, "execute", barrier)

            async def run():
                task = asyncio.create_task(owner.execute(command(purpose).canonical_bytes))
                assert await asyncio.to_thread(entered.wait, 4)
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done() and owner._busy
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert joined.is_set() and not owner._busy and not owner._workers

            try:
                asyncio.run(run())
            finally:
                release.set()
        assert snapshot(database, domain) == ([], [], [])


@pytest.mark.parametrize(
    "first_id,second_id", (("first", "second"), ("second", "first"), ("same", "same"))
)
def test_concurrent_arrival_orders_serialize_one_original_effect(
    monkeypatch, tmp_path, first_id, second_id
):
    domain = "application_db"
    with component_database(domain) as (database, selected):
        with (
            component_owner(monkeypatch, database, selected, domain, tmp_path) as (first, purpose),
            component_owner(monkeypatch, database, selected, domain, tmp_path) as (second, _),
        ):
            entered, release = Event(), Event()
            original = psycopg.Connection.execute

            def barrier(connection, query, *args, **kwargs):
                result = original(connection, query, *args, **kwargs)
                if (
                    connection is first._opened_connection
                    and isinstance(query, str)
                    and query.startswith("INSERT INTO aep.domain_enrollment_head")
                ):
                    entered.set()
                    assert release.wait(4)
                return result

            monkeypatch.setattr(psycopg.Connection, "execute", barrier)

            async def run():
                leading = asyncio.create_task(
                    first.execute(command(purpose, operation_id=first_id).canonical_bytes)
                )
                assert await asyncio.to_thread(entered.wait, 4)
                trailing = asyncio.create_task(
                    second.execute(command(purpose, operation_id=second_id).canonical_bytes)
                )
                try:
                    await asyncio.sleep(0.1)
                    assert not leading.done() and not trailing.done()
                finally:
                    release.set()
                results = await asyncio.gather(leading, trailing, return_exceptions=True)
                assert isinstance(results[0], bytes)
                if first_id == second_id:
                    assert results[1] == results[0]
                else:
                    assert (
                        isinstance(results[1], EnrollmentError)
                        and str(results[1]) == "domain_enrollment_conflict"
                    )

            try:
                asyncio.run(run())
            finally:
                release.set()
        assert tuple(map(len, snapshot(database, domain))) == (1, 1, 1)


def test_late_schema_lock_refuses_without_partial_enrollment(monkeypatch, tmp_path):
    domain = "application_db"
    with component_database(domain) as (database, selected):
        with (
            component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose),
            database.connect() as blocking,
        ):
            installation_schema.lock_schema(blocking)
            started = monotonic()
            with pytest.raises(EnrollmentError):
                asyncio.run(owner.execute(command(purpose).canonical_bytes))
            assert 1.5 <= monotonic() - started < 10
        assert snapshot(database, domain) == ([], [], [])


def test_lost_postcommit_reply_is_recovered_by_new_owner(monkeypatch, tmp_path):
    domain = "application_db"
    with component_database(domain) as (database, selected):
        original, committed = effects._enroll, []

        def lose_reply(*args):
            committed.append(original(*args))
            raise RuntimeError("declared loss after actual commit and before receipt delivery")

        with component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose):
            monkeypatch.setattr(effects, "_enroll", lose_reply)
            with pytest.raises(EnrollmentError):
                asyncio.run(owner.execute(command(purpose).canonical_bytes))
        before = snapshot(database, domain)
        assert len(committed) == 1 and tuple(map(len, before)) == (1, 1, 1)
        with component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose):
            # The failing effect remains installed: exact replay must avoid it.
            assert asyncio.run(owner.execute(command(purpose).canonical_bytes)) == committed[0]
        assert snapshot(database, domain) == before


def test_reserved_close_at_both_maxima_keeps_synthetic_liabilities_without_source_scan(
    monkeypatch, tmp_path
):
    """Declared inert full-capacity metadata setup, never genuine source admission."""
    domain = "application_db"
    initial = History([binding()])
    rows, size = capacity_totals(initial.head)
    full = History(
        [binding()],
        source={"sha256": "f" * 64, "rows": 10 + MAX_ROWS - rows, "bytes": 1000 + MAX_BYTES - size},
    )
    assert capacity_totals(full.head) == (MAX_ROWS, MAX_BYTES)
    with (
        component_database(domain) as (database, selected),
        component_owner(monkeypatch, database, selected, domain, tmp_path) as (owner, purpose),
    ):
        with owner._current_source_transaction():
            connection = owner._opened_connection
            connection.execute(
                "INSERT INTO aep.domain_enrollment_head "
                "(singleton,record,source_rows,source_bytes,metadata_rows,metadata_bytes,reserved_rows,reserved_bytes) "
                "VALUES (true,%s,%s,%s,%s,%s,%s,%s)",
                (full.plan.head, *current._capacity(full.plan.head)),
            )
            connection.execute(
                "INSERT INTO aep.domain_enrollment_operations (action,operation_id,record) VALUES ('enroll','enroll-operation',%s)",
                (full.plan.operation_or_none,),
            )
            for sequence, raw in enumerate(full.tails, 1):
                connection.execute(
                    "INSERT INTO aep.domain_enrollment_tail(sequence,record) VALUES (%s,%s)",
                    (sequence, raw),
                )
        before = full.head

        def forbidden(*_):
            pytest.fail("reserved close attempted source census, grant adoption or admission")

        monkeypatch.setattr(effects, "_prepare", forbidden)
        monkeypatch.setattr(effects, "_capture", forbidden)
        monkeypatch.setattr(current, "_source_current", forbidden)
        monkeypatch.setattr(current, "_capture_current", forbidden)
        monkeypatch.setattr(current, "_grants", forbidden)
        receipt = asyncio.run(owner.execute(command(purpose, "close").canonical_bytes))
        assert receipt
        stored = snapshot(database, domain)
        head = C10Head(stored[0][0][1]).record
        assert head["state"] == "closed"
        assert (
            head["source_rows"] == before["source_rows"]
            and head["source_bytes"] == before["source_bytes"]
        )
        assert head["c10_grant_count"] == before["c10_grant_count"]
        for key, value in before["reserves"].items():
            if not key.startswith("close_"):
                assert head["reserves"][key] == value
        assert capacity_totals(head)[0] == MAX_ROWS and capacity_totals(head)[1] <= MAX_BYTES
