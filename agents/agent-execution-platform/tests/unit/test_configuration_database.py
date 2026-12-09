"""Ownership and failure mechanics only; real original/SQL proof is separate."""

import asyncio
import pickle
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic
from types import SimpleNamespace

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control import configuration_database as product
from ai_support.deployment_control.chart_preview import _write
from ai_support.deployment_control.installation_database_custody import (
    InstallationDatabaseCleanupPending,
)


class Borrow:
    def __init__(self):
        self.exits = []
        self.failure = None

    async def __aexit__(self, *arguments):
        self.exits.append(arguments)
        if self.failure is not None:
            raise self.failure
        return False


class Connection:
    def __init__(self):
        self.closed, self.closes = False, 0
        self.events = []
        self.pgconn = SimpleNamespace(ssl_in_use=True)

    def close(self):
        self.closes += 1
        self.closed = True

    @contextmanager
    def transaction(self):
        self.events.append("begin")
        try:
            yield
        except BaseException:
            self.events.append("rollback")
            raise
        else:
            self.events.append("commit")

    @contextmanager
    def cursor(self, *, row_factory):
        assert row_factory is product.dict_row
        yield self


@pytest.fixture
def session(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    retained = []

    async def cleanup():
        return True

    async def threaded(operation):
        return operation()

    async def refresh():
        pass

    lineage = SimpleNamespace(
        end=monotonic() + 100,
        journal=SimpleNamespace(end=monotonic() + 100, threaded=threaded),
        before_effect=lambda: None,
        readback=refresh,
        completed=lambda: None,
        originals=SimpleNamespace(ca=b"unit-ca-only", password=b"unit-only-password"),
        payload_raw=canonical_json(
            {
                "binding": {"migration_role": "unit_migration", "database_name": "unit_db"},
                "target": {"hostname": "unit.example.invalid", "port": 5432},
                "schema": {},
                "origin": {
                    "identity": {"deployment_id": "deployment", "environment_id": "test"},
                    "operation_id": "unit-operation",
                },
            }
        ),
        owners=SimpleNamespace(retain=retained.append, close=cleanup),
    )
    borrow = Borrow()
    owner = product._ConfigurationDatabase(
        lineage, borrow, tmp_path, Event(), datetime.now(UTC) + timedelta(seconds=90)
    )
    connection = Connection()
    owner._connection = owner._opened_connection = connection
    monkeypatch.setattr(product, "validate_payload", lambda value: value)
    for name in (
        "_bounds",
        "_owner",
        "lock_schema",
        "verify_schema",
        "lock_platform",
        "_require_unsealed",
    ):
        monkeypatch.setattr(product, name, lambda *args, name=name: connection.events.append(name))
    monkeypatch.setattr(
        product, "_pair", lambda *args: connection.events.append("pair") or "present"
    )
    return owner, lineage, borrow, connection


def test_budget_observation_uses_the_original_transaction_and_derived_scope(session, monkeypatch):
    from ai_support.deployment_control import configuration_accounting as accounting

    owner, lineage, _, connection = session
    expected = accounting.ConfigurationBudgetObservation(b"{}")
    refreshed = []

    async def refresh():
        refreshed.append(True)

    lineage.readback = refresh

    def capture(actual, deployment, check):
        assert actual is connection and deployment == "deployment" and refreshed == [True]
        assert connection.events[-1] == "_require_unsealed"
        check()
        return expected

    monkeypatch.setattr(accounting, "_capture", capture)

    async def run():
        assert await owner.observe_budget_accounting() is expected
        assert connection.events[-1] == "commit"
        assert await owner.close()

    asyncio.run(run())


@pytest.mark.parametrize("phase", ["_owner", "verify_schema", "_pair", "_require_unsealed"])
def test_budget_capture_never_bypasses_original_transaction_gates(session, monkeypatch, phase):
    from ai_support.deployment_control import configuration_accounting as accounting

    owner, _, _, connection = session

    def refuse(*args):
        raise ValueError("declared original refusal")

    def unexpected(*args):
        pytest.fail("Accounting capture ran before original admission")

    monkeypatch.setattr(product, phase, refuse)
    monkeypatch.setattr(accounting, "_capture", unexpected)

    async def run():
        with pytest.raises(product.ConfigurationDatabaseError):
            await owner.observe_budget_accounting()
        assert await owner.close()

    asyncio.run(run())
    assert connection.events[-1] == "rollback"


def test_same_connection_lock_order_and_diagnostic_only(session):
    owner, _, borrow, connection = session

    async def run():
        for _ in range(2):
            result = await owner.observe()
            assert result.state == "present" and result.operation_id == "unit-operation"
        assert await owner.close()
        with pytest.raises(product.ConfigurationDatabaseError):
            await owner.observe()

    asyncio.run(run())
    assert (
        connection.events
        == [
            "begin",
            "_bounds",
            "_owner",
            "lock_schema",
            "verify_schema",
            "lock_platform",
            "pair",
            "_require_unsealed",
            "commit",
        ]
        * 2
    )
    assert connection.closed and connection.closes == 1 and len(borrow.exits) == 1
    assert repr(owner) == "<PrivateConfigurationDatabase redacted>"
    assert not hasattr(owner, "connection") and not hasattr(owner, "execute")
    with pytest.raises(TypeError):
        pickle.dumps(owner)


@pytest.mark.parametrize(
    "phase",
    ["_owner", "lock_schema", "verify_schema", "lock_platform", "_pair", "_require_unsealed"],
)
def test_sql_failure_rolls_back_closes_and_hides_driver_details(session, monkeypatch, phase):
    owner, _, borrow, connection = session

    def fail(*_):
        raise product.psycopg.OperationalError("private-driver-diagnostic")

    monkeypatch.setattr(product, phase, fail)

    async def run():
        with pytest.raises(product.ConfigurationDatabaseError) as caught:
            await owner.observe()
        assert str(caught.value) == "configuration_database_unresolved"
        assert await owner.close()

    asyncio.run(run())
    assert connection.events[-1] == "rollback"
    assert connection.closed and len(borrow.exits) == 1


@pytest.mark.parametrize("fault", ["cancel", "wall", "monotonic", "custody", "replacement"])
def test_current_gates_precede_sql_and_close_only_actual_connection(session, fault):
    owner, lineage, borrow, connection = session
    foreign = Connection()
    if fault == "cancel":
        owner._cancel.set()
    elif fault == "wall":
        owner._expires = datetime.now(UTC) - timedelta(seconds=1)
    elif fault == "monotonic":
        owner._end = monotonic() - 1
    elif fault == "replacement":
        owner._connection = foreign
    else:

        def refuse():
            raise ValueError("changed-original")

        lineage.before_effect = refuse

    async def run():
        with pytest.raises((product.ConfigurationDatabaseError, asyncio.CancelledError)):
            await owner.observe()
        assert await owner.close()

    asyncio.run(run())
    assert not connection.events and connection.closed and not foreign.closed
    assert len(borrow.exits) == 1


def test_expiry_after_lock_rolls_back_before_success(session, monkeypatch):
    owner, _, _, connection = session
    monkeypatch.setattr(product, "lock_platform", lambda *_: setattr(owner, "_end", 0))

    async def run():
        with pytest.raises(product.ConfigurationDatabaseError):
            await owner.observe()
        assert await owner.close()

    asyncio.run(run())
    assert "pair" not in connection.events and connection.events[-1] == "rollback"


def test_concurrent_observation_rejected_without_second_refresh(session):
    owner, lineage, _, connection = session

    async def run():
        entered, release = asyncio.Event(), asyncio.Event()

        async def refresh():
            entered.set()
            await release.wait()

        lineage.readback = refresh
        first = asyncio.create_task(owner.observe())
        await entered.wait()
        with pytest.raises(product.ConfigurationDatabaseError):
            await owner.observe()
        release.set()
        assert (await first).state == "present"
        assert await owner.close()

    asyncio.run(run())
    assert connection.events.count("begin") == 1


def test_cancelled_cleanup_retains_worker_connection_and_borrow_until_joined(session):
    owner, _, borrow, connection = session

    async def run():
        release = asyncio.Event()
        worker = asyncio.create_task(release.wait())
        owner._workers.add(worker)
        worker.add_done_callback(owner._workers.discard)
        close = asyncio.create_task(owner.close())
        await asyncio.sleep(0)
        close.cancel()
        assert await close is False
        assert not borrow.exits and not connection.closed
        cleanup = owner._cleanup_task
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await owner.close()
        assert owner._cleanup_task is cleanup and cleanup.done()
        assert await owner.close()

    asyncio.run(run())
    assert connection.closed and connection.closes == 1 and len(borrow.exits) == 1


def test_concurrent_close_joins_one_connection_close_and_one_custody_exit(session):
    owner, _, borrow, connection = session

    async def run():
        assert await asyncio.gather(owner.close(), owner.close()) == [True, True]

    asyncio.run(run())
    assert connection.closes == len(borrow.exits) == 1


def test_connection_cleanup_failure_preserves_custody_and_retries_only_cleanup(session):
    owner, _, borrow, connection = session
    actual = connection.close

    def fail():
        raise OSError("close not confirmed")

    connection.close = fail

    async def run():
        assert await owner.close() is False
        assert not borrow.exits and not connection.closed
        connection.close = actual
        assert await owner.close()

    asyncio.run(run())
    assert connection.closed and len(borrow.exits) == 1


def test_nested_pending_retries_concrete_owner_without_second_generator_exit(session):
    owner, _, borrow, connection = session
    results = iter([False, True])
    calls = []

    async def close():
        calls.append("close")
        return next(results)

    borrow.failure = InstallationDatabaseCleanupPending(SimpleNamespace(close=close))

    async def run():
        assert await owner.close() is False
        assert connection.closed and len(borrow.exits) == 1
        assert await owner.close()

    asyncio.run(run())
    assert calls == ["close", "close"] and len(borrow.exits) == 1


def test_changed_owned_ca_is_retained_with_custody_until_exact_bytes_restored(session):
    owner, lineage, borrow, connection = session
    owner._directory.mkdir(mode=0o700)
    owner._directory_identity = owner._identity(owner._directory, directory=True)
    path = _write(owner._directory, "ca.pem", lineage.originals.ca)
    owner._ca_identity = owner._identity(path)
    owner._ca_complete = True
    path.chmod(0o600)
    path.write_bytes(b"changed-unit-ca")
    path.chmod(0o400)

    async def run():
        assert await owner.close() is False
        assert connection.closed and not borrow.exits and path.exists()
        path.chmod(0o600)
        path.write_bytes(lineage.originals.ca)
        path.chmod(0o400)
        assert await owner.close()

    asyncio.run(run())
    assert not owner._directory.exists() and len(borrow.exits) == 1


def test_factory_preserves_consumer_exception_and_passes_it_to_single_exit(session, monkeypatch):
    owner, lineage, borrow, connection = session

    async def enter():
        return lineage

    async def opened(self):
        pass

    borrow.__aenter__ = enter
    monkeypatch.setattr(product, "_borrow_original_custody", lambda **_: borrow)
    monkeypatch.setattr(product, "_ConfigurationDatabase", lambda *args: owner)
    owner._open = lambda: opened(owner)
    failure = RuntimeError("consumer failure")

    async def run():
        with pytest.raises(RuntimeError) as caught:
            async with product.original_configuration_database(
                environment_root=None,
                private_directory=None,
                runtime=None,
                witness=None,
                original_inputs=None,
                selection=None,
                review_inputs=None,
                verifier=None,
                cancel_event=owner._cancel,
                expires_at=owner._expires,
            ):
                raise failure
        assert caught.value is failure

    asyncio.run(run())
    assert connection.closed and len(borrow.exits) == 1 and borrow.exits[0][1] is failure


def test_partial_ca_write_failure_removes_exact_created_inode(session, monkeypatch):
    owner, _, borrow, connection = session

    def fail(_):
        raise OSError("injected sync failure")

    monkeypatch.setattr(product.os, "fsync", fail)

    async def run():
        with pytest.raises(OSError):
            await owner._run(owner._open, connected=False)
        assert owner._ca_identity is not None and not owner._ca_complete
        assert await owner.close()

    asyncio.run(run())
    assert not owner._directory.exists() and connection.closed and len(borrow.exits) == 1


def test_cleanup_cancellation_preserves_preexisting_consumer_failure(session):
    owner, _, borrow, _ = session
    failure = RuntimeError("original consumer failure")
    owner._exit_arguments = (RuntimeError, failure, None)

    async def run():
        release = asyncio.Event()
        worker = asyncio.create_task(release.wait())
        owner._workers.add(worker)
        worker.add_done_callback(owner._workers.discard)
        close = asyncio.create_task(owner.close())
        await asyncio.sleep(0)
        close.cancel()
        assert await close is False
        release.set()
        assert await owner.close()

    asyncio.run(run())
    assert len(borrow.exits) == 1 and borrow.exits[0][1] is failure


@pytest.mark.parametrize("fault", [None, "implementation", "libpq", "tls", "cancel-after-connect"])
def test_captured_transport_and_post_connect_failures_close_actual_connection(
    session, monkeypatch, fault
):
    owner, _, borrow, connection = session
    owner._connection = owner._opened_connection = None
    captured = []

    def connect(**arguments):
        captured.append(arguments)
        if fault == "cancel-after-connect":
            owner._cancel.set()
        return connection

    monkeypatch.setattr(product.psycopg, "connect", connect)
    if fault == "implementation":
        monkeypatch.setattr(product.pq, "__impl__", "python")
    if fault == "libpq":
        monkeypatch.setattr(product.pq, "version", lambda: 170000)
    if fault == "tls":
        connection.pgconn.ssl_in_use = False

    async def run():
        if fault is None:
            await owner._run(owner._open, connected=False)
        else:
            with pytest.raises((ValueError, RuntimeError, asyncio.CancelledError)):
                await owner._run(owner._open, connected=False)
        assert await owner.close()

    asyncio.run(run())
    if fault in {"implementation", "libpq"}:
        assert not captured and not connection.closed
    else:
        assert len(captured) == 1 and connection.closed
        arguments = captured[0]
        assert arguments["host"] == "unit.example.invalid" and arguments["port"] == 5432
        assert arguments["user"] == "unit_migration" and arguments["dbname"] == "unit_db"
        assert arguments["sslmode"] == "verify-full"
        assert arguments["require_auth"] == "scram-sha-256"
        assert arguments["channel_binding"] == "require"
        assert arguments["sslcertmode"] == "disable" and arguments["gssencmode"] == "disable"
        assert arguments["sslnegotiation"] == "postgres" and arguments["connect_timeout"] == 5
        assert arguments["target_session_attrs"] == "read-write" and arguments["autocommit"]
        assert arguments["options"] == "-c search_path="
    assert not owner._directory.exists() and len(borrow.exits) == 1


def test_real_run_thread_cancellation_joins_then_rolls_back(session, monkeypatch):
    owner, _, borrow, connection = session
    entered, release = Event(), Event()

    def lock(*_):
        entered.set()
        assert release.wait(5)

    monkeypatch.setattr(product, "lock_platform", lock)

    async def run():
        action = asyncio.create_task(owner.observe())
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            action.cancel()
            await asyncio.sleep(0.05)
            assert not action.done() and owner._workers
            assert not connection.closed and not borrow.exits
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await action
            assert connection.events[-1] == "rollback" and not owner._workers
            assert await owner.close()
        finally:
            release.set()
            await asyncio.gather(action, return_exceptions=True)

    asyncio.run(run())
    assert connection.closed and len(borrow.exits) == 1
