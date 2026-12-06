"""Pure cleanup fault injection: no real process, signal, socket or fixture allocation."""

import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.integration.backend import test_case_intake as cases
from tests.integration.backend import test_credential_connections as observed

fixture = observed.fixture
pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def deny_real_resources(monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("Pure cleanup control attempted a real resource action")

    monkeypatch.setattr(fixture.subprocess, "Popen", forbidden)
    monkeypatch.setattr(fixture.socket, "socket", forbidden)
    monkeypatch.setattr(fixture.os, "kill", forbidden)
    monkeypatch.setattr(fixture.os, "killpg", forbidden)
    monkeypatch.setattr(fixture, "docker", forbidden)


def leaves(error):
    if isinstance(error, BaseExceptionGroup):
        return [leaf for nested in error.exceptions for leaf in leaves(nested)]
    return [error]


def protocol(monkeypatch, failures=None, *, term_timeout=False, group_alive=False):
    failures = {} if failures is None else failures
    calls, signals, waits = [], [], []

    class Closeable:
        def __init__(self, name):
            self.name = name

        def close(self):
            calls.append(self.name)
            if self.name in failures:
                raise failures[self.name]

    class Server:
        pid = 424242

        def poll(self):
            calls.append("server")
            if "poll" in failures:
                raise failures["poll"]
            return None

        def wait(self, timeout):
            waits.append(timeout)
            if "wait" + str(timeout) in failures:
                raise failures["wait" + str(timeout)]
            if term_timeout and timeout == 10:
                raise fixture.subprocess.TimeoutExpired("synthetic-api", timeout)

    def killpg(pid, number):
        assert pid == Server.pid
        signals.append(number)
        if number == 0:
            if "probe" in failures:
                raise failures["probe"]
            if not group_alive:
                raise ProcessLookupError
        elif number == fixture.signal.SIGTERM and "term" in failures:
            raise failures["term"]
        elif number == fixture.signal.SIGKILL and "kill" in failures:
            raise failures["kill"]
        elif "server" in failures:
            raise failures["server"]

    monkeypatch.setattr(fixture.os, "killpg", killpg)
    result = fixture.ProtocolFixture.__new__(fixture.ProtocolFixture)
    handles = {name: Closeable(name) for name in ("client", "listener", "custody")}
    handles["server"] = Server()
    for name, value in handles.items():
        setattr(result, name, value)
    return result, handles, calls, signals, waits


@pytest.mark.parametrize("phase", ["poll", "term", "wait10", "kill", "wait5", "probe", "cancel"])
def test_failed_api_shutdown_retains_custody_until_successful_retry(monkeypatch, phase):
    error = (
        KeyboardInterrupt("declared cancellation")
        if phase == "cancel"
        else OSError("declared shutdown failure")
    )
    failures = {"term" if phase == "cancel" else phase: error}
    result, handles, calls, _signals, _waits = protocol(
        monkeypatch, failures, term_timeout=phase in {"kill", "wait5"}
    )
    with pytest.raises(BaseException) as caught:
        result.close()
    assert leaves(caught.value) == [error]
    assert calls == ["client", "listener", "server"]
    assert result.client is None and result.listener is None
    assert result.server is handles["server"] and result.custody is handles["custody"]
    failures.clear()
    result.close()
    result.close()
    assert calls == ["client", "listener", "server", "server", "custody"]
    assert all(getattr(result, name) is None for name in handles)


@pytest.mark.parametrize("failed", ["client", "listener", "server", "custody"])
def test_protocol_close_preserves_independent_cleanup_and_dependency_order(monkeypatch, failed):
    error = OSError("declared " + failed + " cleanup failure")
    result, handles, calls, _signals, _waits = protocol(monkeypatch, {failed: error})
    with pytest.raises(BaseException) as caught:
        result.close()
    assert calls == (
        ["client", "listener", "server"]
        if failed == "server"
        else ["client", "listener", "server", "custody"]
    )
    assert leaves(caught.value) == [error]
    assert all(
        getattr(result, name)
        is (value if name == failed or (failed == "server" and name == "custody") else None)
        for name, value in handles.items()
    )


def test_protocol_close_preserves_all_failures_including_cancellation(monkeypatch):
    errors = {
        "client": KeyboardInterrupt("declared cancellation"),
        "listener": OSError("declared listener failure"),
        "server": RuntimeError("declared server failure"),
        "custody": ValueError("declared custody failure"),
    }
    result, handles, calls, _signals, _waits = protocol(monkeypatch, errors)
    with pytest.raises(BaseException) as caught:
        result.close()
    assert calls == ["client", "listener", "server"]
    assert leaves(caught.value) == [errors[name] for name in ("client", "listener", "server")]
    assert all(getattr(result, name) is handle for name, handle in handles.items())
    # The deferred custody failure is observed only after the API can stop safely.
    del errors["server"]
    with pytest.raises(BaseException) as retried:
        result.close()
    assert calls == ["client", "listener", "server", "client", "listener", "server", "custody"]
    assert leaves(retried.value) == list(errors.values())
    assert result.server is None
    assert all(getattr(result, name) is handles[name] for name in ("client", "listener", "custody"))


def test_protocol_close_retry_uses_retained_failed_handle_only(monkeypatch):
    errors = {"client": OSError("declared retryable close failure")}
    result, _handles, calls, _signals, _waits = protocol(monkeypatch, errors)
    with pytest.raises(BaseException) as caught:
        result.close()
    assert leaves(caught.value) == list(errors.values())
    assert calls == ["client", "listener", "server", "custody"]
    errors.clear()
    result.close()
    result.close()
    assert calls == ["client", "listener", "server", "custody", "client"]
    assert all(
        getattr(result, name) is None for name in ("client", "listener", "server", "custody")
    )


@pytest.mark.parametrize("term_timeout", [False, True])
def test_protocol_close_preserves_exact_bounded_process_group_shutdown(monkeypatch, term_timeout):
    result, _handles, calls, signals, waits = protocol(monkeypatch, term_timeout=term_timeout)
    result.close()
    assert calls == ["client", "listener", "server", "custody"]
    assert signals == (
        [fixture.signal.SIGTERM, fixture.signal.SIGKILL, 0]
        if term_timeout
        else [fixture.signal.SIGTERM, 0]
    )
    assert waits == ([10, 5] if term_timeout else [10])
    assert result.server is None


def test_unproven_process_group_quiescence_retains_server_and_custody(monkeypatch):
    result, handles, calls, _signals, _waits = protocol(monkeypatch, group_alive=True)
    with pytest.raises(BaseException) as caught:
        result.close()
    assert calls == ["client", "listener", "server"]
    assert len(leaves(caught.value)) == 1
    assert str(leaves(caught.value)[0]) == "Owned API process group did not become quiescent"
    assert result.server is handles["server"] and result.custody is handles["custody"]


def test_protocol_close_empty_owner_is_idempotent():
    result = fixture.ProtocolFixture.__new__(fixture.ProtocolFixture)
    result.client = result.listener = result.server = result.custody = None
    result.close()
    result.close()


def observation_owner(monkeypatch, kind, base_error=None):
    calls = []
    cls = observed.ObservedDatabase if kind == "database" else observed.ObservedProtocol
    base = fixture.DatabaseFixture if kind == "database" else fixture.ProtocolFixture
    result = cls.__new__(cls)
    result.directory = Path("/unallocated-foundation-cleanup-control")
    result.container_id, result.volume_ids = None, []
    result.server = result.custody = None

    def base_close(_self):
        calls.append("base-close")
        if base_error is not None:
            raise base_error

    monkeypatch.setattr(base, "close", base_close)
    return result, calls


@pytest.mark.parametrize("kind", ["database", "api"])
@pytest.mark.parametrize("phase", ["before", "after", "both"])
def test_observation_failure_never_skips_existing_cleanup(monkeypatch, kind, phase):
    result, calls = observation_owner(monkeypatch, kind)
    before = OSError("declared before-observation failure")
    after = OSError("declared after-observation failure")

    def observe(event, **_values):
        calls.append(event)
        if event.endswith("before-close") and phase in {"before", "both"}:
            raise before
        if event.endswith("absent") and phase in {"after", "both"}:
            raise after

    monkeypatch.setattr(observed, "observe_owned", observe)
    with pytest.raises(BaseException) as caught:
        result.close()
    assert calls == [kind + "-before-close", "base-close", kind + "-absent"]
    expected = [before, after] if phase == "both" else [before if phase == "before" else after]
    assert leaves(caught.value) == expected


@pytest.mark.parametrize("kind", ["database", "api"])
def test_observation_and_cleanup_failures_are_both_retained_without_false_absence(
    monkeypatch, kind
):
    before, cleanup = (
        OSError("declared observation failure"),
        ValueError("declared cleanup failure"),
    )
    result, calls = observation_owner(monkeypatch, kind, cleanup)

    def observe(event, **_values):
        calls.append(event)
        raise before

    monkeypatch.setattr(observed, "observe_owned", observe)
    with pytest.raises(BaseException) as caught:
        result.close()
    assert calls == [kind + "-before-close", "base-close"]
    assert leaves(caught.value) == [before, cleanup]


def test_denied_before_custody_allocation_preserves_original_error(monkeypatch):
    class AdmissionDenied(RuntimeError):
        pass

    denied = AdmissionDenied("declared allocation denial")
    result = observed.ObservedProtocol.__new__(observed.ObservedProtocol)
    result.directory = Path("/unallocated-foundation-cleanup-control")
    result.client = result.listener = result.server = result.custody = None
    custody = fixture.FixtureSecretCustody.__new__(fixture.FixtureSecretCustody)
    custody.server = custody.thread = custody._cleanup_outcome = None
    events = []

    def start():
        result.custody = custody
        raise denied

    monkeypatch.setattr(result, "_start", start)
    monkeypatch.setattr(observed, "observe_owned", lambda event, **_: events.append(event))
    with pytest.raises(AdmissionDenied) as caught:
        result.__enter__()
    assert caught.value is denied
    assert events == ["api-before-close", "api-absent"]
    assert custody.cleanup_observation() is None
    assert custody.server is None and custody.thread is None
    assert result.custody is None
    result.close()


@pytest.mark.parametrize(
    "outcome,server,thread,quiescent",
    [
        ({"quiescent": True}, None, None, True),
        ({"quiescent": False}, None, None, False),
        (None, object(), None, False),
        (None, None, object(), False),
    ],
)
def test_custody_observation_cannot_hide_unproven_cleanup(
    monkeypatch, outcome, server, thread, quiescent
):
    result, calls = observation_owner(monkeypatch, "api")
    custody = fixture.FixtureSecretCustody.__new__(fixture.FixtureSecretCustody)
    custody.server, custody.thread, custody._cleanup_outcome = server, thread, outcome
    result.custody = custody
    monkeypatch.setattr(observed, "observe_owned", lambda event, **_: calls.append(event))
    if quiescent:
        result.close()
        assert calls == ["api-before-close", "base-close", "api-absent"]
    else:
        with pytest.raises(BaseException) as caught:
            result.close()
        assert len(leaves(caught.value)) == 1
        assert isinstance(leaves(caught.value)[0], AssertionError)
        assert calls == ["api-before-close", "base-close"]


def custody_window_fixture(monkeypatch, *, shared):
    calls = []
    custody = fixture.FixtureSecretCustody.__new__(fixture.FixtureSecretCustody)
    custody._events_lock = threading.Lock()
    custody._events = [("GET", "declared-login-secret", 200)]
    read = custody.observations

    def observations():
        calls.append("snapshot")
        return read()

    custody.observations = observations
    database = SimpleNamespace()
    result = SimpleNamespace(
        custody=custody,
        tenant="declared-tenant",
        project="declared-project",
        person="declared-person",
        database=database,
        origin="https://fixture.invalid",
        context=object(),
        case_records={"audience": {"output_audience_id": "declared-audience"}},
    )

    @contextmanager
    def prepared(value):
        assert value is database
        calls.append("prepared-enter")
        try:
            yield result
        finally:
            calls.append("prepared-close")

    owner = cases.connections if shared else observed
    monkeypatch.setattr(owner, "prepared_connection_protocol", prepared)
    if shared:

        @contextmanager
        def connect():
            yield SimpleNamespace(execute=lambda *_: calls.append("identity-setup"))

        database.connect = connect
        monkeypatch.setattr(cases.connections, "scoped", lambda *_: None)
        monkeypatch.setattr(cases.prior, "prepare", lambda *_: calls.append("case-setup"))

        @contextmanager
        def client(**_):
            calls.append("reader-enter")
            try:
                yield object()
            finally:
                calls.append("reader-close")

        monkeypatch.setattr(cases.httpx, "Client", client)

        def login(**_):
            calls.append("login")
            custody._events.append(("GET", "declared-login-secret", 200))
            return (SimpleNamespace(status_code=303), None)

        result.login = login
    return database, result, calls


@pytest.mark.parametrize("extra_io", [False, True])
def test_ordinary_connection_window_still_rejects_custody_io(monkeypatch, extra_io):
    database, result, calls = custody_window_fixture(monkeypatch, shared=False)
    window = observed.protocol.__wrapped__(database)
    assert next(window) is result
    assert calls == ["prepared-enter", "snapshot"]
    if extra_io:
        result.custody._events.append(("GET", "declared-login-secret", 200))
    with pytest.raises(AssertionError if extra_io else StopIteration):
        next(window)
    assert calls == ["prepared-enter", "snapshot", "snapshot", "prepared-close"]


@pytest.mark.parametrize("ending", ["normal", "unexpected-io", "original-error"])
def test_shared_reader_window_follows_login_and_keeps_strict_cleanup(monkeypatch, ending):
    database, result, calls = custody_window_fixture(monkeypatch, shared=True)
    window = cases.shared_reader_protocol.__wrapped__(database)
    admitted, _reader, _person, audience = next(window)
    assert admitted is result and audience == "declared-audience"
    assert calls.index("login") < calls.index("snapshot")
    assert calls.count("snapshot") == 1
    assert len(result.custody._events) == 2
    if ending == "unexpected-io":
        result.custody._events.append(("GET", "declared-login-secret", 200))
        with pytest.raises(AssertionError):
            next(window)
    elif ending == "original-error":
        error = RuntimeError("declared original test failure")
        with pytest.raises(RuntimeError) as caught:
            window.throw(error)
        assert caught.value is error
    else:
        with pytest.raises(StopIteration):
            next(window)
    assert calls[-2:] == ["reader-close", "prepared-close"]
    assert len(result.custody._events) == (3 if ending == "unexpected-io" else 2)
