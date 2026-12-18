"""Synthetic publisher mechanics only. No database, authentic custody or writes."""

import asyncio
import os
import pickle
from contextlib import asynccontextmanager, contextmanager
from dataclasses import replace
from threading import Event, current_thread
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from tests.unit.test_application_funding import command, purpose, wire
from tests.unit.test_budget_allocation_publication import publish, registered, revoke
from tests.unit.test_budget_allocation_publisher_authority import bound as bound
from tests.unit.test_budget_allocation_publisher_authority import load
from tests.unit.test_configuration_database import session as session

from ai_support.contracts import strict_json
from ai_support.deployment_control import allocation_current_custody_authority as joint_loader
from ai_support.deployment_control import allocation_enrollment as enrollment
from ai_support.deployment_control import allocation_publisher_source as source
from ai_support.deployment_control import application_funding_authority as original
from ai_support.deployment_control import budget_allocation_current as retained
from ai_support.deployment_control import budget_allocation_publication as publication
from ai_support.deployment_control import configuration_database as database
from ai_support.deployment_control import installation_database_io as dbio


def admit(owner):
    database._ASA_OWNERS[owner] = database._AsaProvenance(
        owner._lineage, os.getpid(), current_thread(), asyncio.get_running_loop()
    )


def test_detached_objects_cannot_get_transaction_custody(session):
    owner, _, _, connection = session

    async def run():
        admit(owner)
        with pytest.raises(ValueError):
            source._prepare(
                owner, wire(command()), funding_original=object(), joint_original=object()
            )
        with pytest.raises(ValueError):
            enrollment._require_allocation_preparation(owner)
        assert await owner.close()

    asyncio.run(run())
    assert connection.events == []


@pytest.mark.parametrize("lease", [None, object(), {}, (), b"yes"])
def test_no_caller_lease_or_status(lease):
    for entry in (publication._start_attempt, publication._reconcile_current):
        with pytest.raises(ValueError):
            entry(lease, wire(command()))
    with pytest.raises(ValueError), source._transaction(lease):
        pytest.fail("detached handle")


@pytest.fixture
def rig(session, monkeypatch, tmp_path):
    owner, lineage, _, conn = session
    plan = publish(registered().snapshot)
    snapshot = revoke(plan.snapshot).snapshot
    raw, receipt = plan.snapshot.operations[-1]
    events = conn.events
    inputs = [
        enrollment.DomainEnrollmentInputs(tmp_path, None, None, None, None, None, object())
        for _ in range(3)
    ]
    children = tmp_path / "preparation"
    children.mkdir(mode=0o700)
    binding = dict(database_name="application_db", owner_role="owner", migration_role="migration")
    payload = strict_json(lineage.payload_raw)
    payload["binding"] = binding
    payload["origin"]["identity"]["recovery_generation"] = "original"
    lineage.payload_raw = wire(payload)
    data = SimpleNamespace(
        owner=owner,
        conn=conn,
        command=raw,
        receipt=receipt,
        snapshot=snapshot,
        inputs=inputs,
        children=children,
        events=events,
        status=None,
        held=True,
        preheld=0,
        gate=b"denied",
        shares=len(source._NAMES),
        backend=19,
        xid=341,
        closed=[],
        status_reads=[],
        locks=[],
        identity_reads=0,
    )
    from tests.unit.test_allocation_enrollment import mechanics, run

    synthetic = mechanics()
    assert run(synthetic).complete
    observations = asyncio.run(synthetic._acknowledgments(strict_json(synthetic.confirmed)))
    assembly = SimpleNamespace(
        intent=synthetic.intent,
        intent_digest=synthetic.intent_digest,
        _policies=AsyncMock(),
        _head=AsyncMock(
            return_value=({"revision": 8, "acknowledgments": {"all": 1}}, b"ref", None)
        ),
        confirmed=b"complete",
        _acknowledgments=AsyncMock(return_value=observations),
        _still_current=AsyncMock(),
        run=AsyncMock(side_effect=AssertionError),
    )
    joint = SimpleNamespace(
        publisher=SimpleNamespace(raw=snapshot.purpose, value=strict_json(snapshot.purpose)),
        raw=b"joint",
        _local=lambda: owner._local(),
        recheck=lambda: owner._local(),
        assembly=assembly,
    )
    data.joint = joint

    @asynccontextmanager
    async def child(**kwargs):
        assert kwargs["cancel_event"] is owner._cancel and kwargs["expires_at"] is owner._expires
        try:
            yield object()
        finally:
            data.closed.append(kwargs["domain"])

    monkeypatch.setattr(enrollment, "original_domain_enrollment", child)
    monkeypatch.setattr(joint_loader, "_load", lambda owner, domains: joint)
    data.funding = SimpleNamespace(raw=b"funding")
    monkeypatch.setattr(source.funding, "_load", lambda owner: data.funding)

    def check(original, state):
        if original is not data.funding:
            source._require(False, "budget_allocation_original_unavailable")
        state.check()

    monkeypatch.setattr(source.funding, "_check", check)
    monkeypatch.setattr(source, "psycopg", SimpleNamespace(Connection=type(conn)))
    conn.autocommit = True
    conn.info = SimpleNamespace(transaction_status=source.TransactionStatus.IDLE)
    transaction = conn.transaction

    @contextmanager
    def outer():
        data.xid += 1
        with transaction():
            conn.info.transaction_status = source.TransactionStatus.INTRANS
            try:
                yield
            finally:
                conn.info.transaction_status = source.TransactionStatus.IDLE

    conn.transaction = outer

    def execute(sql, args=()):
        def row(*values):
            return SimpleNamespace(fetchone=lambda: values)

        if sql.startswith("SELECT count(*)"):
            return row(data.preheld)
        if sql.startswith("SELECT count(DISTINCT"):
            return row(data.shares)
        if sql == source.HELD_SQL:
            return row(data.held)
        if sql.startswith("SELECT pg_advisory_xact_lock"):
            events.append(args[0])
            return row(None)
        if sql.startswith("LOCK TABLE "):
            data.locks.append(sql)
            if len(data.locks) == 1:
                events.append("sources")
            return row(None)
        if sql == source._IDENTITY_SQL:
            data.identity_reads += 1
            return row(data.backend, "application_db", 42, str(data.xid), "owner", "migration")
        if sql.startswith("SELECT pg_catalog.pg_current_xact_id()"):
            return row(str(data.xid))
        if sql.startswith("SELECT pg_catalog.pg_xact_status"):
            data.status_reads.append(args)
            return row(data.status)
        pytest.fail("unexpected statement")

    conn.execute = execute
    for name in (
        "_bounds",
        "_owner",
        "lock_schema",
        "verify_schema",
        "verify_gate",
        "lock_gate",
        "lock_platform",
        "_require_unsealed",
    ):
        monkeypatch.setattr(source, name, lambda *args, name=name: events.append(name))
    monkeypatch.setattr(source, "_pair", lambda *args: "present")
    for module in (source, dbio):
        monkeypatch.setattr(module, "validate_payload", lambda x: x)
    monkeypatch.setattr(
        source, "read_snapshot", lambda *args: SimpleNamespace(authority=joint.raw, head=data.gate)
    )

    def historical(connection, actual, deployment):
        assert connection is conn and actual == binding and deployment == "deployment"
        events.append("retained")
        return publication.validate_snapshot(data.snapshot) if data.snapshot else None

    monkeypatch.setattr(retained, "_read_snapshot", historical)
    return data


def context(data):
    return enrollment._original_allocation_preparation(
        data.owner, *data.inputs, private_directory=data.children
    )


async def read(data):
    return await source._read_original_receipt(data.owner, data.command)


async def exercise(data, operation=read):
    admit(data.owner)
    try:
        async with context(data):
            return await operation(data)
    finally:
        assert await data.owner.close()
        assert data.owner not in enrollment._PREPARATIONS
        assert not source._WORKERS and not source._LEASES and not publication._ATTEMPTS
        data.joint.assembly.run.assert_not_awaited()


def test_one_outer_transaction_returns_unchanged_historical_bytes(rig):
    assert asyncio.run(exercise(rig)) == rig.receipt
    events = rig.events
    assert events == [
        "begin",
        "_bounds",
        "_owner",
        "lock_schema",
        "verify_schema",
        "verify_gate",
        "aep.budget.allocation:deployment",
        "lock_gate",
        '["aep.lifecycle","deployment","test"]',
        "aep.domain.enrollment.v1",
        "sources",
        "lock_platform",
        "_require_unsealed",
        "retained",
        "commit",
    ]
    assert rig.locks == [f"LOCK TABLE {name} IN SHARE MODE" for name in source._NAMES]
    assert rig.closed == list(reversed(enrollment.DOMAINS))
    assert not rig.status_reads


@pytest.mark.parametrize(
    "fault",
    [
        "preheld",
        "lost",
        "shares",
        "nested",
        "foreign",
        "incomplete",
        "alias",
        "overlap",
        "cas",
        "missing",
    ],
)
def test_refuse_without_publishing_or_retry(rig, fault):
    if fault == "alias":
        rig.inputs[1] = rig.inputs[0]
    if fault == "incomplete":
        rig.joint.assembly._head.return_value = ({"revision": 7}, None, None)
    if fault == "preheld":
        rig.preheld = 1
    if fault == "lost":
        rig.held = False
    if fault == "shares":
        rig.shares -= 1
    if fault == "nested":
        rig.conn.info.transaction_status = source.TransactionStatus.INTRANS
    if fault == "missing":
        rig.snapshot = None
    if fault == "cas":
        rig.command = wire(strict_json(rig.command) | {"expected_fence": 5})
    if fault == "foreign":
        rig.command = wire(command())

    async def fail(data):
        if fault == "overlap":
            async with context(data):
                pytest.fail("reentrant")
        return await read(data)

    with pytest.raises(ValueError):
        asyncio.run(exercise(rig, fail))
    assert rig.events.count("begin") <= 1 and "commit" not in rig.events
    if fault in ("alias", "incomplete", "nested", "foreign", "overlap"):
        assert "begin" not in rig.events


@pytest.mark.parametrize(
    "outcome",
    [
        "committed",
        "aborted",
        "in progress",
        None,
        "receipt",
        "same-xid",
        "changed-command",
        "backend",
        "unjoined",
        "replaced-funding",
        "replaced-ack",
        "replaced-assembly",
    ],
)
def test_capture_then_reconcile_in_new_transaction_once(rig, monkeypatch, outcome):
    # Exercise capture at the pre-effect boundary without ever inserting a row.
    reconcile = publication._reconcile_current
    attempts = []

    def capture(lease, raw):
        if attempts:
            return reconcile(lease, raw)
        for handle in (lease, lease.prepared):
            with pytest.raises(TypeError):
                pickle.dumps(handle)
        with pytest.raises(ValueError):
            source._assert_current(replace(lease))
        with pytest.raises(ValueError), source._transaction(replace(lease.prepared)):
            pytest.fail("copied preparation")
        attempts.append(publication._start_attempt(lease, raw))
        with pytest.raises(ValueError):
            publication._start_attempt(lease, raw)
        return lease

    monkeypatch.setattr(publication, "_reconcile_current", capture)

    async def pair(data):
        lease = await read(data)
        with pytest.raises(ValueError):
            source._assert_current(lease)
        assert len(attempts) == 1 and attempts[0].worker.future.done() and attempts[0].task.done()
        assert attempts[0].identity[3] == "342"
        with pytest.raises(TypeError):
            pickle.dumps(attempts[0])
        if outcome == "receipt":
            return await read(data)
        if outcome in ("replaced-ack", "replaced-assembly"):
            if outcome == "replaced-ack":
                originals = data.joint.assembly._acknowledgments.return_value
                originals["application_db"] = (b"other", originals["application_db"][1])
            else:
                data.joint.assembly.confirmed = b"other"
            with pytest.raises(ValueError, match="budget_allocation_recovery"):
                await read(data)
            assert "retained" not in data.events
            return
        if outcome == "replaced-funding":
            data.funding = SimpleNamespace(raw=data.funding.raw)
            with pytest.raises(ValueError, match="budget_allocation_original_unavailable"):
                await read(data)
            assert "retained" not in data.events
            return
        data.status = outcome
        data.snapshot = registered().snapshot
        if outcome == "same-xid":
            data.xid -= 1
        if outcome == "backend":
            data.backend += 1
        if outcome == "changed-command":
            data.command = wire(strict_json(data.command) | {"expected_fence": 8})
        if outcome == "unjoined":
            attempts[0].worker.future = asyncio.get_running_loop().create_future()
        reason = (
            "budget_allocation_incomplete"
            if outcome in ("committed", "aborted")
            else "budget_allocation_recovery"
        )
        with pytest.raises(ValueError, match=reason):
            await read(data)
        assert not data.owner._active

    result = asyncio.run(exercise(rig, pair))
    assert rig.events.count("begin") == 2
    assert len(attempts) == 1
    if outcome == "receipt":
        assert result == rig.receipt and rig.events.count("commit") == 2
    else:
        assert rig.events[-1] == "rollback"
    if outcome in ("committed", "aborted", "in progress", None):
        assert rig.status_reads == [("342",)]
    else:
        assert not rig.status_reads


@pytest.mark.parametrize(
    "fault", ["backend", "xid", "gate", "deadline", "connection", "cancel", "lost-guard", "shares"]
)
def test_lost_custody_rolls_back_before_return(rig, monkeypatch, fault):
    original = retained._read_snapshot

    def change(*args):
        before = original(*args)
        if fault == "backend":
            rig.backend += 1
        elif fault == "xid":
            rig.xid += 1
        elif fault == "gate":
            rig.gate = b"foreign"
        elif fault == "deadline":
            rig.owner._end -= 1
        elif fault == "connection":
            rig.owner._connection = object()
        elif fault == "cancel":
            rig.owner._stop.set()
        elif fault == "lost-guard":
            rig.held = False
        elif fault == "shares":
            rig.shares -= 1
        return before

    monkeypatch.setattr(retained, "_read_snapshot", change)
    with pytest.raises((ValueError, asyncio.CancelledError)):
        asyncio.run(exercise(rig))
    assert rig.events.count("begin") == 1 and rig.events[-1] == "rollback"


def test_context_invalidates_then_joins_worker_before_children_close(rig, monkeypatch):
    started, release, finished = Event(), Event(), Event()
    original = retained._read_snapshot

    def delayed(*args):
        started.set()
        try:
            assert release.wait(3)
            return original(*args)
        finally:
            finished.set()

    monkeypatch.setattr(retained, "_read_snapshot", delayed)

    async def run():
        admit(rig.owner)

        async def release_after_invalidation():
            while enrollment._PREPARATIONS.get(rig.owner) is not None:
                await asyncio.sleep(0)
            assert not rig.closed
            release.set()

        try:
            async with context(rig):
                task = asyncio.create_task(read(rig))
                assert await asyncio.to_thread(started.wait, 2)
                waiter = asyncio.create_task(release_after_invalidation())
            await waiter
            assert finished.is_set() and len(rig.closed) == 3
            with pytest.raises(ValueError):
                await task
            assert not source._LEASES and not source._WORKERS
        finally:
            release.set()
            assert await rig.owner.close()

    asyncio.run(run())
    assert rig.events[-1] == "rollback"


@pytest.mark.parametrize(
    "fault",
    ["ok", "replaced", "changed", "detached", "binding", "mode", "policy", "purpose", "generation"],
)
def test_read_only_external_purpose_binding(bound, monkeypatch, fault):
    owner, publisher_file = bound
    monkeypatch.setattr(original, "validate_payload", lambda x: x)

    async def check():
        publisher = load(owner)
        joint = SimpleNamespace(
            publisher=publisher, _local=publisher._local, recheck=publisher.recheck
        )
        state = enrollment._Preparation(
            owner,
            database._ASA_OWNERS[owner],
            joint,
            owner._opened_connection,
            owner._cancel,
            owner._stop,
            owner._end,
            owner._expires,
        )
        monkeypatch.setitem(enrollment._PREPARATIONS, owner, state)
        path = publisher_file.with_name("application-domain-funding-authority.json")
        value = publisher.value
        value.update(
            {
                k: purpose()[k]
                for k in ("format", "profile", "purpose", "operation_id", "authority_id")
            }
        )
        if fault == "binding":
            value["binding_sha256"] = "d" * 64
        if fault == "policy":
            value["global_policy_sha256"] = "6" * 64
        if fault == "purpose":
            value = publisher.value
        if fault == "generation":
            value["identity"]["recovery_generation"] = "other"
        path.write_bytes(wire(value))
        path.chmod(0o644 if fault == "mode" else 0o600)
        if fault in ("binding", "policy", "mode", "purpose", "generation"):
            with pytest.raises(ValueError):
                original._load(owner)
            return
        captured = original._load(owner)
        assert captured.raw == path.read_bytes()
        with pytest.raises(TypeError):
            pickle.dumps(captured)
        if fault == "ok":
            original._check(captured, state)
            return
        if fault == "detached":
            captured = replace(captured)
        if fault == "replaced":
            path.rename(path.with_suffix(".prior"))
            path.write_bytes(captured.raw)
            path.chmod(0o600)
        if fault == "changed":
            path.write_bytes(wire(value | {"authority_id": "changed"}))
        with pytest.raises(ValueError):
            original._check(captured, state)

    asyncio.run(check())


def test_pending_cleanup_is_retained_and_no_owner_is_reopened(rig, monkeypatch):
    from ai_support.deployment_control.installation_database_custody import (
        InstallationDatabaseCleanupPending,
    )

    children = []
    pending = object()

    @asynccontextmanager
    async def child(**kwargs):
        children.append(kwargs["domain"])
        try:
            yield object()
        finally:
            if kwargs["domain"] == enrollment.DOMAINS[1]:
                raise InstallationDatabaseCleanupPending(pending)

    monkeypatch.setattr(enrollment, "original_domain_enrollment", child)
    with pytest.raises(InstallationDatabaseCleanupPending) as caught:
        asyncio.run(exercise(rig))
    assert caught.value.owner is pending
    assert children == list(enrollment.DOMAINS)
    assert rig.owner not in enrollment._PREPARATIONS
