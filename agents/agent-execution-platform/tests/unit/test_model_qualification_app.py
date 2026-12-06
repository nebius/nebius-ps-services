"""ASGI seam controls with a declared fake control, never protected authority proof."""

import asyncio
import sys
import threading
import types
from datetime import UTC, datetime

import pytest
from tests.unit.test_model_qualification_relay import operation, selector

from ai_support.contracts import canonical_json
from ai_support.deployment_control import qualification_app as app
from ai_support.deployment_control import transport
from ai_support.deployment_control.inputs import Leaf


@pytest.fixture
def control_type(monkeypatch):
    # The independent concrete owner is under separate implementation. This
    # fixed module replacement tests the consumer seam, not its SQL/role checks.
    module = types.ModuleType("ai_support.deployment_control.configuration_model_control")

    class Control:
        def __init__(self):
            self.calls = []
            self.mode = "immediate"
            self.entered = asyncio.Event()
            self.cancel_seen = asyncio.Event()
            self.release_cleanup = asyncio.Event()
            self.exited = False
            self.task_cancelled = False

        async def execute(self, scope, raw, cancelled):
            self.calls.append((scope, raw, cancelled))
            assert type(cancelled) is threading.Event
            self.entered.set()
            try:
                if self.mode == "hold":
                    while not cancelled.is_set():
                        await asyncio.sleep(0)
                    self.cancel_seen.set()
                    await self.release_cleanup.wait()
                if self.mode == "error":
                    raise ValueError("protected diagnostic sentinel")
                return operation(operation_id="wrong") if self.mode == "invalid" else operation()
            except asyncio.CancelledError:
                self.task_cancelled = True
                raise
            finally:
                self.exited = True

    module.ModelQualificationControl = Control
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return Control


def scope(*, verified=True, **changes):
    value = {
        "type": "http",
        "scheme": "https",
        "method": "POST",
        "path": app.EXECUTE_PATH,
        "raw_path": app.EXECUTE_PATH.encode(),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        **changes,
    }
    if verified:
        # Transport token is fixture-only; no handshake is claimed by unit tests.
        value[transport._SCOPE_KEY] = transport._Peer(
            Leaf("a" * 64, datetime(2026, 1, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
            transport._PROVENANCE,
        )
    return value


async def invoke(control, request_scope=None, messages=None):
    queue = asyncio.Queue()
    for message in (
        messages
        if messages is not None
        else [{"type": "http.request", "body": canonical_json(selector())}]
    ):
        queue.put_nowait(message)
    sent = []

    async def send(message):
        sent.append(message)

    await app.QualificationApplication(control)(request_scope or scope(), queue.get, send)
    return sent


def test_concrete_control_only(control_type):
    class Subclass(control_type):
        pass

    for control in (None, object(), lambda: None, Subclass()):
        with pytest.raises(ValueError, match="Protected model qualification owner required"):
            app.QualificationApplication(control)


def test_exact_original_selector_and_scope_reach_owner_once(control_type):
    control = control_type()
    raw = b' {"operation_id":"op", "tenant_id":"tenant", "application_project_id":"project"} '
    original_scope = scope()
    sent = asyncio.run(invoke(control, original_scope, [{"type": "http.request", "body": raw}]))
    assert len(control.calls) == 1 and control.calls[0][0] is original_scope
    assert control.calls[0][1] == raw
    assert sent[0]["status"] == 200 and sent[1]["body"] == operation()
    assert (b"cache-control", b"no-store") in sent[0]["headers"]
    assert control.exited and not control.task_cancelled


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"path": "/elsewhere"}, 404),
        ({"raw_path": b"/internal/v1/model-qualification/%65xecute"}, 404),
        ({"query_string": b"success=true"}, 404),
        ({"scheme": "http"}, 404),
        ({"method": "GET"}, 405),
    ],
)
def test_only_fixed_private_post_is_routed(control_type, changes, status):
    control = control_type()
    sent = asyncio.run(invoke(control, scope(**changes)))
    assert sent[0]["status"] == status and control.calls == []


@pytest.mark.parametrize("forgery", [{}, {"client_cert": "fake"}, {"lifecycle_peer": object()}])
def test_public_fields_and_certificate_headers_do_not_supply_peer(control_type, forgery):
    control = control_type()
    value = scope(verified=False, **forgery)
    value["headers"].append((b"x-client-certificate", b"fake"))
    sent = asyncio.run(invoke(control, value))
    assert sent[0]["status"] == 403 and control.calls == []


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [(b"content-type", b"text/plain")],
        [(b"content-type", b"application/json")] * 2,
        [(b"content-type", b"application/json"), (b"content-encoding", b"gzip")],
    ],
)
def test_ambiguous_encoding_rejected_before_owner(control_type, headers):
    control = control_type()
    sent = asyncio.run(invoke(control, scope(headers=headers)))
    assert sent[0]["status"] == 400 and control.calls == []


@pytest.mark.parametrize(
    "messages",
    [
        [{"type": "http.request", "body": b"x" * 8193}],
        [
            {"type": "http.request", "body": b" " * 4096, "more_body": True},
            {"type": "http.request", "body": b" " * 4097},
        ],
        [{"type": "http.request", "body": b"{}"}],
        [{"type": "http.request", "body": canonical_json({**selector(), "success": True})}],
        [{"type": "http.request", "body": "text"}],
        [{"type": "http.disconnect"}],
    ],
)
def test_bounded_closed_body_before_dispatch(control_type, messages):
    control = control_type()
    sent = asyncio.run(invoke(control, messages=messages))
    assert sent[0]["status"] == 400 and control.calls == []


def test_body_deadline_does_not_start_owner(control_type, monkeypatch):
    monkeypatch.setattr(app, "BODY_SECONDS", 0.001)
    control = control_type()
    sent = asyncio.run(invoke(control, messages=[]))
    assert sent[0]["status"] == 400 and control.calls == []


@pytest.mark.parametrize("mode", ["error", "invalid"])
def test_refusal_and_invalid_metadata_are_fixed_unavailable(control_type, mode):
    control = control_type()
    control.mode = mode
    sent = asyncio.run(invoke(control))
    assert sent[0]["status"] == 503 and sent[1]["body"] == b""
    assert control.exited and len(control.calls) == 1


@pytest.mark.parametrize(
    "cause", ["timeout", "disconnect", "cancel", "cancel_during_timeout_cleanup"]
)
def test_owner_cleanup_is_joined_before_request_finishes(control_type, monkeypatch, cause):
    monkeypatch.setattr(app, "REQUEST_SECONDS", 0.01)

    async def exercise():
        control = control_type()
        control.mode = "hold"
        queue = asyncio.Queue()
        queue.put_nowait({"type": "http.request", "body": canonical_json(selector())})
        sent = []

        async def send(message):
            assert control.exited
            sent.append(message)

        request = asyncio.create_task(
            app.QualificationApplication(control)(scope(), queue.get, send)
        )
        await control.entered.wait()
        if cause == "disconnect":
            queue.put_nowait({"type": "http.disconnect"})
        elif cause == "cancel":
            request.cancel()
        await asyncio.wait_for(control.cancel_seen.wait(), 1)
        assert not request.done() and not control.exited and not control.task_cancelled
        if cause in {"cancel", "cancel_during_timeout_cleanup"}:
            request.cancel()
            await asyncio.sleep(0)
            assert not request.done() and not control.task_cancelled
        control.release_cleanup.set()
        if cause in {"cancel", "cancel_during_timeout_cleanup"}:
            with pytest.raises(asyncio.CancelledError):
                await request
        else:
            await request
        assert control.exited and not control.task_cancelled and len(control.calls) == 1
        assert sent == [] if cause != "timeout" else sent[0]["status"] == 503
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(exercise())


def test_observer_task_creation_failure_retains_started_owner(control_type, monkeypatch):
    native_create_task = asyncio.create_task
    creations = 0

    def fail_second(coroutine):
        nonlocal creations
        creations += 1
        if creations == 2:
            raise RuntimeError("fixture task creation failure")
        return native_create_task(coroutine)

    monkeypatch.setattr(app.asyncio, "create_task", fail_second)

    async def exercise():
        control = control_type()
        control.mode = "hold"
        task = native_create_task(invoke(control))
        await control.cancel_seen.wait()
        assert not task.done() and not control.exited
        control.release_cleanup.set()
        sent = await task
        assert sent[0]["status"] == 503 and control.exited and not control.task_cancelled
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(exercise())
