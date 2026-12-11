"""Declared real TLS wire trial; no issuer, custody, activation or provider proof."""

import asyncio
import hmac
import json
import secrets
import ssl
import time
from contextlib import asynccontextmanager
from dataclasses import replace

import pytest
from tests.fixtures.lifecycle_identity import Issuer
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material

from ai_support.model_connections.credential_custody import ModelMaterial
from ai_support.model_gateway import catalog_transport
from ai_support.model_gateway.catalog_transport import (
    BODY_BYTES,
    HEADER_BYTES,
    MODEL_COUNT,
    CatalogTransportPolicy,
    observe_catalog,
)

pytestmark = pytest.mark.local_network


def catalog(*models):
    return json.dumps(
        {"object": "list", "data": [{"id": model, "object": "model"} for model in models]}
    ).encode()


def response(body, status=200, extra=b"", length=None):
    size = len(body) if length is None else length
    return (
        f"HTTP/1.1 {status} Fixture\r\nContent-Type: application/json\r\nContent-Length: {size}\r\n".encode()
        + extra
        + b"Connection: close\r\n\r\n"
        + body
    )


@asynccontextmanager
async def target(directory, key, raw, *, expired=False, pause=False):
    issuer = Issuer(directory)
    certificate, private_key, _, _ = issuer.issue(server=True, expired=expired)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, private_key)
    calls, tasks, writers, errors = [], set(), set(), []
    received = asyncio.Event()

    async def handle(reader, writer):
        tasks.add(asyncio.current_task())
        writers.add(writer)
        try:
            async with asyncio.timeout(3):
                head = await reader.readuntil(b"\r\n\r\n")
                lines = head.decode("ascii").split("\r\n")
                headers = dict(line.split(": ", 1) for line in lines[1:] if line)
                headers = {name.lower(): value for name, value in headers.items()}
                if not hmac.compare_digest(headers["authorization"], "Bearer " + key):
                    raise ValueError("Fixture authentication mismatch")
                assert lines[0] == "GET /v1/models?ai_project_id=aiproject-fixture HTTP/1.1"
                assert headers["accept-encoding"] == "identity"
                assert headers.get("content-length", "0") == "0"
                calls.append(("GET", "/v1/models", True))
                received.set()
                if not pause:
                    writer.write(raw)
                    await writer.drain()
                await reader.read()
        except (ConnectionError, ssl.SSLError, asyncio.IncompleteReadError):
            pass
        except Exception as exc:
            errors.append(type(exc).__name__)
        finally:
            writer.close()
            try:
                async with asyncio.timeout(1):
                    await writer.wait_closed()
            except (ConnectionError, ssl.SSLError, TimeoutError):
                writer.transport.abort()
            writers.discard(writer)

    server = await asyncio.start_server(
        handle, "127.0.0.1", 0, ssl=context, ssl_handshake_timeout=1, ssl_shutdown_timeout=1
    )
    address = server.sockets[0].getsockname()
    policy = CatalogTransportPolicy(
        endpoint=f"https://localhost:{address[1]}/v1/models",
        provider_project_id="aiproject-fixture",
        ca_pem=issuer.path.read_bytes(),
        deadline_seconds=2,
        max_response_bytes=BODY_BYTES,
        max_models=MODEL_COUNT,
    )
    try:
        yield policy, calls, received
    finally:
        server.close()
        await server.wait_closed()
        for writer in tuple(writers):
            writer.close()
        if tasks:
            done, pending = await asyncio.wait(tasks, timeout=4)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            assert not pending and all(task.done() for task in done)
        assert not server.is_serving() and not writers and not errors


def released(handle):
    with pytest.raises(ValueError, match="released"):
        _ = handle.api_key


def test_exact_scoped_get_releases_material_and_returns_only_observation(
    tmp_path, monkeypatch, caplog
):
    key = secrets.token_urlsafe(32)
    keylog = tmp_path / "ambient-keylog"
    monkeypatch.setenv("SSLKEYLOGFILE", str(keylog))
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "missing"))

    async def run():
        async with target(
            tmp_path, key, response(catalog("provider/model-b", "provider/model-a"))
        ) as (policy, calls, _):
            handle = ModelMaterial(key)
            result = await observe_catalog(policy, handle)
            released(handle)
            assert calls == [("GET", "/v1/models", True)]
            assert result.record() == {
                "outcome": "observed",
                "attempted_sends": 1,
                "http_status": 200,
                "model_ids": ["provider/model-a", "provider/model-b"],
                "credential_access": "unverified",
                "identity_and_billing": "unverified",
                "runtime_qualification": "required",
                "credential_promotion": "not_performed",
            }
            assert key not in repr(result) and key not in json.dumps(result.record())

    asyncio.run(run())
    assert not keylog.exists() and key not in caplog.text


@pytest.mark.parametrize(
    "case",
    [
        "duplicate-id",
        "duplicate-json",
        "bad-model",
        "escaped-key",
        "echoed-key",
        "wrong-shape",
        "unknown-root",
        "body-limit",
        "header-limit",
        "redirect",
        "unauthorized",
        "compressed",
        "truncated",
        "information",
        "lost-reply",
    ],
)
def test_rejected_or_ambiguous_reply_never_retries_or_exposes_provider_text(tmp_path, case):
    key = secrets.token_urlsafe(32)
    raw = response(catalog("provider/model"))
    expected = "unknown"
    if case == "duplicate-id":
        raw = response(catalog("provider/model", "provider/model"))
    elif case == "duplicate-json":
        raw = response(b'{"object":"list","data":[],"data":[]}')
    elif case == "bad-model":
        raw = response(catalog("model\nname"))
    elif case == "escaped-key":
        encoded = "".join(f"\\u{ord(char):04x}" for char in key)
        raw = response(
            b'{"object":"list","data":[{"object":"model","id":"' + encoded.encode() + b'"}]}'
        )
    elif case == "echoed-key":
        raw = response(catalog(key))
    elif case == "wrong-shape":
        raw = response(b'{"object":"list","data":{}}')
    elif case == "unknown-root":
        raw = response(b'{"object":"list","data":[],"url":"untrusted"}')
    elif case == "body-limit":
        raw = response(b" " * (BODY_BYTES + 1))
    elif case == "header-limit":
        raw = response(catalog(), extra=b"X-Provider: " + b"x" * HEADER_BYTES + b"\r\n")
    elif case == "redirect":
        raw = response(catalog(key), status=302, extra=b"Location: https://localhost/elsewhere\r\n")
        expected = "http_rejected"
    elif case == "unauthorized":
        raw = response(catalog(key), status=401)
        expected = "http_rejected"
    elif case == "compressed":
        raw = response(catalog(), extra=b"Content-Encoding: gzip\r\n")
    elif case == "truncated":
        raw = response(b"{", length=100)
    elif case == "information":
        raw = b"HTTP/1.1 100 Continue\r\n\r\n" + raw

    async def run():
        async with target(tmp_path, key, raw, pause=case == "lost-reply") as (policy, calls, _):
            handle = ModelMaterial(key)
            result = await observe_catalog(replace(policy, deadline_seconds=1), handle)
            released(handle)
            assert result.outcome == expected and result.attempted_sends == 1
            assert result.model_ids == () and key not in repr(result)
            assert len(calls) == 1

    asyncio.run(run())


@pytest.mark.parametrize("case", ["expired", "untrusted", "hostname", "invalid-bearer"])
def test_refusal_before_provider_send(tmp_path, case):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog()), expired=case == "expired") as (
            policy,
            calls,
            _,
        ):
            if case == "untrusted":
                policy = replace(policy, ca_pem=Issuer(tmp_path).path.read_bytes())
            elif case == "hostname":
                policy = replace(policy, endpoint=policy.endpoint.replace("localhost", "127.0.0.1"))
            handle = ModelMaterial(key + ("\r\nInjected: yes" if case == "invalid-bearer" else ""))
            result = await observe_catalog(policy, handle)
            released(handle)
            assert result.outcome == "not_sent" and result.attempted_sends == 0
            assert calls == []

    asyncio.run(run())


def test_cancellation_closes_exact_sender_and_releases_material(tmp_path):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, b"", pause=True) as (policy, calls, received):
            handle = ModelMaterial(key)
            task = asyncio.create_task(observe_catalog(policy, handle))
            try:
                async with asyncio.timeout(2):
                    await received.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                released(handle)
                assert len(calls) == 1 and task.done()
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run())


@pytest.mark.parametrize("at_limit", [True, False])
def test_complete_count_bound_is_enforced(tmp_path, at_limit):
    key = secrets.token_urlsafe(32)
    count = MODEL_COUNT if at_limit else MODEL_COUNT + 1

    async def run():
        async with target(
            tmp_path, key, response(catalog(*(f"provider/model-{i}" for i in range(count))))
        ) as (policy, calls, _):
            result = await observe_catalog(policy, ModelMaterial(key))
            assert result.outcome == ("observed" if at_limit else "unknown")
            assert len(result.model_ids) == (MODEL_COUNT if at_limit else 0)
            assert len(calls) == 1

    asyncio.run(run())


def test_elapsed_deadline_during_parsing_cannot_return_observed(tmp_path, monkeypatch):
    key = secrets.token_urlsafe(32)
    original = catalog_transport._models

    def delayed(*args):
        result = original(*args)
        time.sleep(1.05)  # Declared synchronous parsing delay; no product repair.
        return result

    monkeypatch.setattr(catalog_transport, "_models", delayed)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            result = await observe_catalog(replace(policy, deadline_seconds=1), ModelMaterial(key))
            assert result.outcome == "unknown" and result.model_ids == ()
            assert len(calls) == 1

    asyncio.run(run())


def test_cancellation_during_cleanup_joins_actual_close(tmp_path, monkeypatch):
    key = secrets.token_urlsafe(32)

    async def run():
        async with target(tmp_path, key, response(catalog("provider/model"))) as (policy, calls, _):
            entered, release = asyncio.Event(), asyncio.Event()
            original = catalog_transport._close

            async def gated(writer):
                entered.set()
                await release.wait()
                return await original(writer)

            monkeypatch.setattr(catalog_transport, "_close", gated)
            handle = ModelMaterial(key)
            task = asyncio.create_task(observe_catalog(policy, handle))
            try:
                async with asyncio.timeout(2):
                    await entered.wait()
                task.cancel()
                await asyncio.sleep(0)
                await asyncio.sleep(0)
                assert not task.done(), "Cancellation abandoned the owned close"
                task.cancel()  # Repeated cancellation must not detach cleanup either.
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await task
                released(handle)
                assert len(calls) == 1
            finally:
                release.set()
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run())
