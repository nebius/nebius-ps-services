"""Protected runtime child and owned cleanup models; originals use integration."""

import asyncio
import os
import threading
from time import monotonic
from types import SimpleNamespace

import pytest
from tests.unit.test_installation_database_io import Process
from tests.unit.test_installation_database_io import payload as payload

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.runtime_authentication import _AuthenticationOwner
from ai_support.local_operators import runtime_transaction_io as transport
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.runtime_transaction_child import connection_parameters

DATA = {"browser_hmac": "a" * 64, "purpose": "login", "prior_session_hmac": None}
REPLY = {
    "challenge_id": "challenge",
    "expires_at": "2030-01-01T00:00:00+00:00",
    "stage": "password_required",
}


def test_runtime_authentication_connection_has_fixed_role_and_transport(payload, tmp_path):
    values = connection_parameters(payload, b"unit-password", tmp_path / "ca.pem")
    assert values["user"] == payload["binding"]["runtime_role"]
    assert values["user"] != payload["binding"]["migration_role"]
    assert values["application_name"] == "aep-runtime-authentication"
    assert values["host"] == payload["target"]["hostname"]
    assert values["dbname"] == payload["binding"]["database_name"]
    assert values["sslmode"] == "verify-full" and values["sslcertmode"] == "disable"
    assert values["require_auth"] == "scram-sha-256" and values["channel_binding"] == "require"
    assert values["gssencmode"] == "disable"


@pytest.mark.parametrize("end", [None, "soon", True, float("nan"), float("inf"), -1])
def test_invalid_deadline_refuses_without_launch(payload, tmp_path, monkeypatch, end):
    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid runtime deadline launched a child")

    monkeypatch.setattr(transport.subprocess, "Popen", forbidden)
    owner = transport.RuntimeAuthenticationChildOwner(tmp_path)
    result = owner.run(
        payload, "challenge", DATA, b"unit-password", b"unit-ca", end, threading.Event()
    )
    assert result == transport.RuntimeAuthenticationObservation("unresolved", True)
    assert not owner._pending and not owner._lock.locked()
    assert owner.close() and not list(tmp_path.iterdir())


@pytest.mark.parametrize("cutoff", [None, "cancel", "deadline"])
def test_fixed_protected_child_withholds_success_after_late_cutoff(
    payload, tmp_path, monkeypatch, cutoff
):
    clock, cancel = [monotonic()], threading.Event()
    end = clock[0] + 10

    def launch(argv, **kwargs):
        assert argv[1:5] == [
            "-I",
            "-B",
            "-m",
            "ai_support.local_operators.runtime_transaction_child",
        ]
        assert "PGPASSWORD" not in kwargs["env"] and "PYTHONPATH" not in kwargs["env"]
        request, credential, reply = kwargs["pass_fds"]
        assert len({request, credential, reply}) == 3
        assert strict_json(os.read(request, 100_000))["action"] == "challenge"
        assert os.read(credential, 4097) == b"unit-password"
        assert os.fstat(reply).st_mode & 0o077 == 0
        os.write(reply, canonical_json(REPLY))
        return Process()

    monkeypatch.setattr(transport.subprocess, "Popen", launch)
    monkeypatch.setattr(transport.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        transport.RuntimeAuthenticationChildOwner,
        "_receive",
        staticmethod(
            lambda *_: {"state": "completed", "implementation": "binary", "libpq_version": 180006}
        ),
    )
    original_reap = transport.RuntimeAuthenticationChildOwner._reap

    def reap(owner, attempt):
        quiet = original_reap(attempt)
        if cutoff == "cancel":
            cancel.set()
        elif cutoff == "deadline":
            clock[0] = end
        return quiet

    monkeypatch.setattr(transport.RuntimeAuthenticationChildOwner, "_reap", reap)
    owner = transport.RuntimeAuthenticationChildOwner(tmp_path)
    result = owner.run(payload, "challenge", DATA, b"unit-password", b"unit-ca", end, cancel)
    expected = (
        transport.RuntimeAuthenticationObservation("unresolved", True)
        if cutoff
        else transport.RuntimeAuthenticationObservation("completed", True, REPLY)
    )
    assert result == expected
    assert owner.close() and not list(tmp_path.iterdir())


def test_completed_cleanup_preserves_simultaneous_cancellation(monkeypatch):
    finished = []
    owner = _AuthenticationOwner.__new__(_AuthenticationOwner)
    owner.active, owner.stop = True, threading.Event()
    owner._sql_close = owner._argon_close = None
    owner.sql = SimpleNamespace(close=lambda: finished.append("sql") or True)
    owner.argon = SimpleNamespace(close=lambda: finished.append("argon"))

    async def http_close():
        finished.append("http")
        return True

    owner.http = SimpleNamespace(close=http_close)
    actual_wait = asyncio.wait_for
    interrupted = False

    async def completion_cancel(awaitable, timeout):
        nonlocal interrupted
        result = await actual_wait(awaitable, timeout)
        if not interrupted:
            interrupted = True
            asyncio.current_task().cancel()
            await asyncio.sleep(0)
        return result

    monkeypatch.setattr(asyncio, "wait_for", completion_cancel)

    async def execute():
        with pytest.raises(asyncio.CancelledError):
            await owner.close()
        assert finished == ["sql", "argon", "http"]
        assert owner._sql_close.done() and owner._argon_close.done()
        assert not owner.active and owner.stop.is_set()

    asyncio.run(execute())


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_runtime_factor_transport_cannot_create_or_replace_secrets(method):
    owner = _AuthenticationOwner.__new__(_AuthenticationOwner)
    with pytest.raises(LocalOperatorError):
        asyncio.run(owner.request_gate(SimpleNamespace(method=method)))
