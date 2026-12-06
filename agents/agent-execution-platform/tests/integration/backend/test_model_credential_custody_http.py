"""Bounded real TLS socket custody; no Kubernetes or model-provider qualification."""

import asyncio
import base64
import hmac
import json
import secrets
import ssl
from pathlib import Path

import pytest
from tests.integration.backend.test_model_connection_drafts import database as database
from tests.integration.backend.test_model_connection_drafts import protocol as protocol

from ai_support.login_credentials import KubernetesCredentialResolver, KubernetesRuntime
from ai_support.model_connections.credential_custody import (
    CustodyUncertain,
    ModelCredentialCustody,
)

pytestmark = pytest.mark.local_network


def test_real_tls_custody_preserves_full_unicode_and_bounds_response(protocol):
    """Declared TLS/identity fixture; product owns transport, parsing and release."""
    settings = json.loads((protocol.directory / "server.json").read_text())["settings"]
    token_file = Path(settings["kubernetes_runtime"]["token_file"])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(protocol.directory / "tls.pem", protocol.directory / "tls-key.pem")

    async def trial():
        calls, objects, tasks, writers, failures = [], {}, set(), set(), []
        oversized = False

        async def handle(reader, writer):
            tasks.add(asyncio.current_task())
            writers.add(writer)
            try:
                async with asyncio.timeout(3):
                    head = await reader.readuntil(b"\r\n\r\n")
                    lines = head.decode("ascii").split("\r\n")
                    method, path, _ = lines[0].split(" ")
                    headers = dict(line.split(": ", 1) for line in lines[1:] if line)
                    folded = {key.lower(): value for key, value in headers.items()}
                    if not hmac.compare_digest(
                        folded["authorization"].encode(), b"Bearer " + token_file.read_bytes()
                    ):
                        raise ValueError("Fixture refused authorization")
                    length = int(folded.get("content-length", "0"))
                    if not 0 <= length <= 1024 * 1024:
                        raise ValueError("Fixture refused request size")
                    raw = await reader.readexactly(length)
                    calls.append((method, path))
                    if method == "POST":
                        obj = json.loads(raw)
                        assert obj["immutable"] is True and set(obj["data"]) == {"api_key"}
                        obj["metadata"]["uid"] = secrets.token_hex(16)
                        objects[path + "/" + obj["metadata"]["name"]] = obj
                        status = "201 Created"
                    else:
                        assert method == "GET"
                        obj, status = objects[path], "200 OK"
                    body = json.dumps(obj).encode() + (b" " * 524_288 if oversized else b"")
                    writer.write(
                        (
                            f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
                        ).encode()
                    )
                    writer.write(body)
                    await writer.drain()
            except (ConnectionError, ssl.SSLError):
                # The bounded reader may close a rejected response early.
                pass
            except Exception as exc:
                failures.append(type(exc).__name__)
            finally:
                writer.close()
                try:
                    async with asyncio.timeout(3):
                        await writer.wait_closed()
                except (TimeoutError, ConnectionError, ssl.SSLError):
                    pass
                writers.discard(writer)

        server = await asyncio.start_server(
            handle, "127.0.0.1", 0, ssl=context, ssl_handshake_timeout=2, ssl_shutdown_timeout=2
        )
        port = server.sockets[0].getsockname()[1]
        config = KubernetesRuntime(
            api_origin=f"https://127.0.0.1:{port}",
            namespace="model-fixture",
            ca_file=protocol.directory / "tls.pem",
            token_file=token_file,
        )
        resolver = KubernetesCredentialResolver(config)
        custody = ModelCredentialCustody(resolver)
        operation = {
            "generation": 1,
            "context": {"nonce": secrets.token_hex(16), "custody": custody.binding()},
        }
        value = "🌱" * 65_536
        try:
            for material in (value, None):
                async with custody.observe(operation, material) as observed:
                    actual, handle_value = observed
                    assert actual["data_keys"] == {"api_key": "api_key"}
                    assert hmac.compare_digest(handle_value.api_key.encode(), value.encode())
                with pytest.raises(ValueError, match="released"):
                    _ = handle_value.api_key
            oversized = True
            with pytest.raises(CustodyUncertain):
                async with custody.observe(operation):
                    pytest.fail("Oversized custody response admitted")
            assert [method for method, _ in calls] == ["POST", "GET", "GET"]
            assert calls[1][1] == calls[2][1]
            assert len(objects) == 1
            # No secret material is copied to files or observations.
            obj = next(iter(objects.values()))
            assert hmac.compare_digest(base64.b64decode(obj["data"]["api_key"]), value.encode())
        finally:
            await resolver.close()
            server.close()
            await server.wait_closed()
            for writer in tuple(writers):
                writer.close()
            done, pending = await asyncio.wait(tasks, timeout=4)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            assert not pending and not writers and all(task.done() for task in done)
        assert failures == []

    asyncio.run(trial())
