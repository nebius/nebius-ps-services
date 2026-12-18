"""ASGI and owner-join mechanics with explicit doubles; actual TLS is separate."""

import asyncio

import pytest

from ai_support.cases import message_application_app as endpoint
from ai_support.cases import private_application as mounted
from ai_support.cases.command_control import CaseCommandControl
from ai_support.contracts import canonical_json


def scope(raw, **changes):
    path = "/internal/v1/cases/case-one/messages/commit"
    return {
        "type": "http",
        "scheme": "https",
        "method": "POST",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(raw)).encode()),
        ],
        **changes,
    }


async def invoke(app, request_scope, raw):
    sent = []
    initial = True

    async def receive():
        nonlocal initial
        if initial:
            initial = False
            return {"type": "http.request", "body": raw}
        await asyncio.Event().wait()

    async def send(value):
        sent.append(value)

    await app(request_scope, receive, send)
    return sent


def application():
    # This bypass is a declared unit double, never a startup or authority proof.
    owner = object.__new__(CaseCommandControl)
    calls = []

    async def commit(**values):
        calls.append(values)
        return b'{"unit":"receipt"}'

    owner.commit = commit
    return endpoint.MessageCaseASGIApplication(owner), calls


def test_forged_plain_scope_cannot_reach_command_owner():
    app, calls = application()
    raw = b"{}"
    request_scope = scope(raw, peer={"fingerprint": "forged"})
    result = asyncio.run(invoke(app, request_scope, raw))
    assert result[0]["status"] == 401 and calls == []


@pytest.mark.parametrize(
    "change,status",
    [
        ("initial_path", 404),
        ("query", 404),
        ("raw_path", 404),
        ("method", 405),
        ("large", 413),
        ("duplicate_header", 400),
        ("proxy_peer", 403),
        ("media", 415),
    ],
)
def test_closed_message_route_and_body_before_owner(monkeypatch, change, status):
    # Only parser mechanics get a peer double; native tests own peer proof.
    monkeypatch.setattr(endpoint, "peer_from_scope", lambda _: object())
    app, calls = application()
    raw = b"{}"
    request_scope = scope(raw)
    if change == "initial_path":
        request_scope["path"] = request_scope["path"].replace("messages", "initial-create")
        request_scope["raw_path"] = request_scope["path"].encode()
    elif change == "query":
        request_scope["query_string"] = b"purpose=initial"
    elif change == "raw_path":
        request_scope["raw_path"] = b"/encoded"
    elif change == "method":
        request_scope["method"] = "GET"
    elif change == "large":
        raw = b"x" * 4097
        request_scope = scope(raw)
    elif change == "duplicate_header":
        request_scope["headers"].append((b"content-type", b"application/json"))
    elif change == "proxy_peer":
        request_scope["headers"].append((b"x-peer-certificate", b"forged"))
    elif change == "media":
        request_scope["headers"][0] = (b"content-type", b"text/plain")
    result = asyncio.run(invoke(app, request_scope, raw))
    assert result[0]["status"] == status and calls == []


def test_exact_route_passes_unchanged_bytes_to_shared_owner(monkeypatch):
    monkeypatch.setattr(endpoint, "peer_from_scope", lambda _: object())
    app, calls = application()
    raw = canonical_json({"unit": "bounded payload"})
    request_scope = scope(raw)
    result = asyncio.run(invoke(app, request_scope, raw))
    assert result[0]["status"] == 200
    assert calls == [{"scope": request_scope, "case_id": "case-one", "request_bytes": raw}]


def test_private_mount_selects_only_exact_message_route():
    app = object.__new__(mounted.PrivateCaseASGIApplication)
    app._closing = False
    calls = []

    async def initial(*_args):
        calls.append("initial")

    async def message(*_args):
        calls.append("message")

    async def loader(*_args):
        calls.append("loader")

    app._initial, app._message = initial, message
    app._loader = loader
    for path in [
        "/internal/v1/cases/c/messages/commit",
        "/internal/v1/cases/c/initial-create/commit",
        "/internal/v1/cases/c/messages/commit/extra",
        "/internal/v1/cases/c/commands/load",
        "/internal/v1/cases/c/commands/load/extra",
    ]:
        asyncio.run(app({"path": path}, None, None))
    assert calls == ["message", "initial", "initial", "loader", "initial"]


@pytest.mark.parametrize("status", [403, 503])
def test_loader_preserves_shared_pool_refusal_status(monkeypatch, status):
    from ai_support.cases import command_loader_app as loader
    from ai_support.cases.message_application_records import MessageApplicationError

    owner = object.__new__(CaseCommandControl)

    async def refused(**_values):
        raise MessageApplicationError(status)

    owner.load_commands = refused
    monkeypatch.setattr(loader, "peer_from_scope", lambda _: object())
    path = "/internal/v1/cases/case-one/commands/load"
    result = asyncio.run(
        invoke(
            loader.CommandLoaderASGIApplication(owner),
            scope(b"{}", path=path, raw_path=path.encode()),
            b"{}",
        )
    )
    assert result[0]["status"] == status


def test_shutdown_joins_both_owners_despite_failure_and_repeated_cancellation():
    async def run():
        app = object.__new__(mounted.PrivateCaseASGIApplication)
        app._opened, app._closing, app._shutdown = True, False, None
        entered = [asyncio.Event(), asyncio.Event()]
        release = asyncio.Event()
        joined = []

        class Owner:
            def __init__(self, index):
                self.index = index

            async def close(self):
                entered[self.index].set()
                await release.wait()
                joined.append(self.index)
                if self.index == 0:
                    raise ValueError("unit cleanup failure")

        app._initial, app._command_control = Owner(0), Owner(1)
        task = asyncio.create_task(app.close())
        await asyncio.gather(*(event.wait() for event in entered))
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done() and app._closing
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert sorted(joined) == [0, 1] and app._shutdown.done()
        with pytest.raises(ValueError):
            await app.close()

    asyncio.run(run())


@pytest.mark.parametrize("boundary", ["disconnect", "request_deadline", "caller_cancellation"])
def test_message_handler_joins_owned_task_at_each_cancellation_boundary(monkeypatch, boundary):
    monkeypatch.setattr(endpoint, "peer_from_scope", lambda _: object())
    if boundary == "request_deadline":
        monkeypatch.setattr(endpoint, "REQUEST_SECONDS", 0.02)

    async def run():
        previous = set(asyncio.all_tasks())
        owner = object.__new__(CaseCommandControl)
        entered, cleanup_entered, cleanup_release, joined = (asyncio.Event() for _ in range(4))
        if boundary != "caller_cancellation":
            cleanup_release.set()

        async def commit(**_kwargs):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleanup_entered.set()
                await cleanup_release.wait()
                joined.set()

        owner.commit = commit
        app = endpoint.MessageCaseASGIApplication(owner)
        initial = True
        sent = []

        async def receive():
            nonlocal initial
            if initial:
                initial = False
                return {"type": "http.request", "body": b"{}"}
            if boundary == "disconnect":
                await entered.wait()
                return {"type": "http.disconnect"}
            await asyncio.Event().wait()

        async def send(value):
            sent.append(value)

        task = asyncio.create_task(app(scope(b"{}"), receive, send))
        await entered.wait()
        if boundary == "caller_cancellation":
            task.cancel()
            await cleanup_entered.wait()
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done() and not joined.is_set()
            cleanup_release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            await asyncio.wait_for(task, 1)
        assert joined.is_set()
        if boundary == "request_deadline":
            assert sent[0]["status"] == 503
        else:
            assert sent == []
        await asyncio.sleep(0)
        assert not [job for job in asyncio.all_tasks() - previous if not job.done()]

    asyncio.run(run())


def test_partial_body_timeout_never_dispatches_owner(monkeypatch):
    from ai_support.cases import initial_application_app

    monkeypatch.setattr(endpoint, "peer_from_scope", lambda _: object())
    monkeypatch.setattr(initial_application_app, "BODY_SECONDS", 0.01)
    app, calls = application()

    async def run():
        sent = []

        async def receive():
            await asyncio.Event().wait()

        async def send(value):
            sent.append(value)

        await app(scope(b"{}"), receive, send)
        assert sent[0]["status"] == 400 and calls == []

    asyncio.run(run())
