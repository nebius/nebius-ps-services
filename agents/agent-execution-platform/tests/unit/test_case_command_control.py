"""Explicit SQL/pool doubles test custody, never startup or database authority."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.pq import TransactionStatus
from tests.unit.test_case_message_application_sql import wire_samples

from ai_support.cases import command_control as service
from ai_support.cases.message_application_records import MessageApplicationError
from ai_support.contracts import ContractRegistry, canonical_json


class Cursor:
    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row


class Connection:
    def __init__(self, row, phase=None):
        self.row, self.phase = row, phase
        self.info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        self.closed = self.committed = False
        self.calls = []
        self.rollbacks = 0
        self.reached, self.release = asyncio.Event(), asyncio.Event()

    async def execute(self, query, parameters=None):
        self.calls.append((query, parameters))
        if query.startswith("SELECT session_user"):
            return Cursor(
                (
                    "unit_command_control",
                    "unit_command_control",
                    "application_db",
                    True,
                    *([False] * 6),
                )
            )
        if query.startswith("SELECT EXISTS"):
            return Cursor((*([False] * 7), True))
        if query in {service.SQL, service.loader.SQL}:
            if self.phase == "sql":
                self.reached.set()
                await self.release.wait()
            return Cursor(self.row)
        if query == "COMMIT":
            self.committed = True
            if self.phase == "lost_ack":
                raise psycopg.OperationalError("synthetic lost acknowledgement")
            if self.phase == "commit":
                self.reached.set()
                await self.release.wait()
        return Cursor(None)

    async def rollback(self):
        self.rollbacks += 1

    async def close(self):
        self.closed = True


class Pool:
    def __init__(self, connection, phase=None):
        self.connection, self.phase = connection, phase
        self.gets, self.returns = 0, []
        self.reached, self.release = asyncio.Event(), asyncio.Event()

    async def getconn(self, *, timeout):
        assert timeout == 2
        self.gets += 1
        if self.phase == "checkout":
            self.reached.set()
            await self.release.wait()
        return self.connection

    async def putconn(self, connection):
        self.returns.append(connection)
        if self.phase == "return":
            self.reached.set()
            await self.release.wait()


def owner_for(monkeypatch, *, row=None, phase=None):
    sample = wire_samples()
    raw = canonical_json(sample["request"])
    wire = canonical_json(sample["receipt"])
    connection = Connection((wire,) if row is None else row, phase)
    pool = Pool(connection, phase)
    owner = object.__new__(service.CaseCommandControl)
    owner._role = "unit_command_control"
    owner._registry = ContractRegistry()
    owner._pool = pool
    owner._active = set()
    owner._opened, owner._closing = True, False
    owner._startup_pins = {}
    peer = SimpleNamespace(
        fingerprint="a" * 64,
        not_before=datetime.now(UTC) - timedelta(hours=1),
        not_after=datetime.now(UTC) + timedelta(hours=1),
    )
    monkeypatch.setattr(service, "peer_from_scope", lambda _: peer)
    arguments = {"scope": {}, "case_id": sample["receipt"]["case_id"], "request_bytes": raw}
    return owner, connection, pool, arguments, wire, peer


def test_fixed_sql_same_connection_limits_receipt_and_actual_peer_arguments(monkeypatch):
    async def run():
        owner, connection, pool, arguments, wire, peer = owner_for(monkeypatch)
        assert await owner.commit(**arguments) == wire
        queries = [query for query, _ in connection.calls]
        assert queries[:5] == list(service.PROLOGUE)
        assert queries[-2:] == [service.SQL, "COMMIT"]
        assert connection.calls[-2][1] == (
            arguments["case_id"],
            arguments["request_bytes"],
            peer.fingerprint,
            peer.not_before,
            peer.not_after,
        )
        assert pool.gets == 1 and pool.returns == [connection]
        assert connection.committed and not connection.closed and not connection.rollbacks
        assert not owner._active

    asyncio.run(run())


@pytest.mark.parametrize(
    "change",
    ["sequence", "command", "case", "workflow", "status", "noncanonical", "malformed", "shape"],
)
def test_wrong_or_noncanonical_receipt_rolls_back_without_commit(monkeypatch, change):
    value = wire_samples()["receipt"]
    if change == "sequence":
        value["sequence"] += 1
    elif change in {"command", "case", "workflow"}:
        value[
            {"command": "command_id", "case": "case_id", "workflow": "workflow_binding_id"}[change]
        ] = "wrong"
    elif change == "status":
        value["status"] = "received"
    raw = canonical_json(value)
    if change == "noncanonical":
        raw += b" "
    elif change == "malformed":
        raw = b"{"
    row = (raw, b"extra") if change == "shape" else (raw,)

    async def run():
        owner, connection, pool, arguments, _, _ = owner_for(monkeypatch, row=row)
        with pytest.raises(MessageApplicationError) as error:
            await owner.commit(**arguments)
        assert error.value.status == 500
        assert connection.rollbacks == 1 and not connection.committed
        assert pool.gets == 1 and pool.returns == [connection]
        assert not owner._active

    asyncio.run(run())


def test_unknown_commit_discards_without_rollback_or_automatic_retry(monkeypatch):
    async def run():
        owner, connection, pool, arguments, _, _ = owner_for(monkeypatch, phase="lost_ack")
        with pytest.raises(MessageApplicationError) as error:
            await owner.commit(**arguments)
        assert error.value.status == 503
        assert connection.committed and connection.closed and not connection.rollbacks
        assert pool.gets == 1 and pool.returns == [connection]
        assert [query for query, _ in connection.calls].count(service.SQL) == 1
        assert not owner._active

    asyncio.run(run())


@pytest.mark.parametrize("phase", ["checkout", "sql", "commit", "return"])
def test_repeated_cancellation_retains_and_joins_exact_request_custody(monkeypatch, phase):
    async def run():
        previous = set(asyncio.all_tasks())
        owner, connection, pool, arguments, _, _ = owner_for(monkeypatch, phase=phase)
        reached = pool.reached if phase in {"checkout", "return"} else connection.reached
        task = asyncio.create_task(owner.commit(**arguments))
        await asyncio.wait_for(reached.wait(), 1)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        if phase == "return":
            assert owner._active and not task.done()
            assert pool.returns == [connection]
            pool.release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not owner._active
        assert pool.gets == 1
        assert pool.returns == ([] if phase == "checkout" else [connection])
        assert connection.closed == (phase == "commit")
        assert connection.rollbacks == (phase == "sql")
        await asyncio.sleep(0)
        assert not [job for job in asyncio.all_tasks() - previous if not job.done()]

    asyncio.run(run())


def loader_owner(monkeypatch, phase=None):
    from tests.unit.test_case_command_loader import sample

    request, response = sample()
    wire = canonical_json(response)
    owner, connection, pool, arguments, _, peer = owner_for(monkeypatch, row=(wire,), phase=phase)
    arguments.update(case_id=response["case_id"], request_bytes=canonical_json(request))
    return owner, connection, pool, arguments, wire, peer


def test_loader_uses_same_pool_fixed_query_actual_peer_and_joined_return(monkeypatch):
    async def run():
        owner, connection, pool, arguments, wire, peer = loader_owner(monkeypatch)
        assert await owner.load_commands(**arguments) == wire
        assert [query for query, _ in connection.calls][-2:] == [service.loader.SQL, "COMMIT"]
        assert connection.calls[-2][1] == (
            arguments["case_id"],
            arguments["request_bytes"],
            peer.fingerprint,
            peer.not_before,
            peer.not_after,
        )
        assert pool.gets == 1 and pool.returns == [connection] and not owner._active

    asyncio.run(run())


@pytest.mark.parametrize("phase", ["checkout", "sql", "commit", "return"])
def test_loader_cancellation_joins_exact_shared_pool_lease(monkeypatch, phase):
    async def run():
        before = set(asyncio.all_tasks())
        owner, connection, pool, arguments, _, _ = loader_owner(monkeypatch, phase)
        task = asyncio.create_task(owner.load_commands(**arguments))
        reached = pool.reached if phase in {"checkout", "return"} else connection.reached
        await asyncio.wait_for(reached.wait(), 1)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        if phase == "return":
            assert owner._active and not task.done()
            pool.release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert pool.returns == ([] if phase == "checkout" else [connection])
        assert not owner._active
        assert connection.closed == (phase == "commit")
        await asyncio.sleep(0)
        assert not [job for job in asyncio.all_tasks() - before if not job.done()]

    asyncio.run(run())


def test_loader_invalid_disclosure_rolls_back_without_retry(monkeypatch):
    async def run():
        owner, connection, pool, arguments, _, _ = loader_owner(monkeypatch)
        connection.row = (b'{"secret":"unexpected"}',)
        with pytest.raises(MessageApplicationError) as error:
            await owner.load_commands(**arguments)
        assert error.value.status == 500
        assert connection.rollbacks == 1 and not connection.committed
        assert pool.returns == [connection] and pool.gets == 1 and not owner._active

    asyncio.run(run())
