"""Controlled API semantics and real TLS only; no supplied-cluster qualification."""

import asyncio
import contextlib
import hmac
import os
import secrets
import ssl
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_deployment_coordination import Server, intent
from tests.unit.test_kubernetes_ownership import protected

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import coordination as component
from ai_support.login_credentials import KubernetesRuntime

pytestmark = pytest.mark.local_network


@contextlib.contextmanager
def owned_https(tmp_path, record_property):
    """Existing one-listener/thread fixture shape, now with conditional write replies."""
    folder = tmp_path / "owned-coordination"
    folder.mkdir(mode=0o700)
    ca_path, key_path, token_path, intent_path = (
        folder / n for n in ("ca.pem", "server.key", "token", "intent.json")
    )
    server = thread = None
    try:
        ca, key = certificate_material()
        token = secrets.token_urlsafe(32)
        protected(ca_path, ca)
        protected(key_path, key)
        protected(token_path, token.encode())
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(ca_path, key_path)
        key_path.unlink()
        del key
        model = Server()
        observations = []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *ignored):
                pass

            def respond(self):
                authenticated = hmac.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + token
                )
                observations.append(
                    {"method": self.command, "path": self.path, "authenticated": authenticated}
                )
                length = int(self.headers.get("Content-Length", "0"))
                assert 0 <= length <= 16384 and authenticated
                if self.command != "GET":
                    assert self.headers["Content-Type"] == "application/json"
                request = httpx.Request(
                    self.command,
                    "https://fixture.invalid" + self.path,
                    content=self.rfile.read(length),
                )
                response = model.handle(request)
                raw = response.content
                self.send_response(response.status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                with contextlib.suppress(BrokenPipeError, ConnectionResetError, ssl.SSLError):
                    self.wfile.write(raw)

            do_GET = respond
            do_POST = respond
            do_PUT = respond

        class BoundedServer(HTTPServer):
            def get_request(self):
                connection, address = super().get_request()
                connection.settimeout(2)
                try:
                    return context.wrap_socket(connection, server_side=True), address
                except BaseException:
                    connection.close()
                    raise

        server = BoundedServer(("127.0.0.1", 0), Handler)
        runtime = KubernetesRuntime(
            f"https://127.0.0.1:{server.server_address[1]}", "control", ca_path, token_path
        )
        protected(intent_path, canonical_json(intent(runtime, datetime.now(UTC))))
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        yield runtime, intent_path, model, observations, ca
    finally:
        errors = []
        steps = []
        if server is not None:
            if thread is not None and thread.is_alive():
                steps.append(server.shutdown)
            steps.append(server.server_close)
        if thread is not None and thread.ident is not None:
            steps.append(lambda: thread.join(timeout=3))
        for path in (key_path, ca_path, token_path, intent_path):
            steps.append(lambda p=path: p.unlink(missing_ok=True))
        steps.append(folder.rmdir)
        for step in steps:
            try:
                step()
            except BaseException as error:
                errors.append(error)
        assert thread is None or not thread.is_alive()
        assert server is None or server.fileno() == -1
        assert not folder.exists()
        record_property("owner_pid", os.getpid())
        record_property("listener_port", server.server_address[1] if server else 0)
        record_property("protected_folder", str(folder))
        record_property("cleanup_complete", True)
        if errors:
            raise BaseExceptionGroup("controlled_https_cleanup", errors)


def test_actual_tls_prepare_pin_submit_and_retained_uncertainty(
    tmp_path, monkeypatch, record_property
):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "forbidden-keylog"))
    with owned_https(tmp_path, record_property) as (runtime, path, model, observations, ca):

        async def run():
            async with component.coordination(runtime, path) as owner:
                initial = await owner.acquire()
                result = await owner.submit()
                assert result.state == "submitted" and result.receipt.uid == initial.receipt.uid
                assert result.qualified_for_runtime is False
                count = len(model.requests)
                with pytest.raises(component.CoordinationError, match="reconciliation_required"):
                    await owner.release()
                assert all(m == "GET" for m, _, _ in model.requests[count:])
            async with component.coordination(runtime, path) as next_owner:
                count = len(model.requests)
                with pytest.raises(component.CoordinationError, match="reconciliation_required"):
                    await next_owner.acquire()
                assert all(m == "GET" for m, _, _ in model.requests[count:])

        asyncio.run(run())
        assert all(r["authenticated"] and "?" not in r["path"] for r in observations)
        assert {r["method"] for r in observations} == {"GET", "POST", "PUT"}
        lease = next(v for v in model.objects.values() if v["kind"] == "Lease")
        receipt = next(v for v in model.objects.values() if v["kind"] == "ConfigMap")
        assert receipt["data"]["state"] == "submitted" and lease["spec"]["holderIdentity"]
        assert (
            lease["metadata"]["annotations"][component._PREFIX + "attempt-receipt-uid"]
            == receipt["metadata"]["uid"]
        )
        assert receipt["data"]["lease_uid"] == lease["metadata"]["uid"]
    assert not (tmp_path / "forbidden-keylog").exists()


def test_actual_tls_ca_redirect_and_foreign_namespace_refusals(tmp_path, record_property):
    with owned_https(tmp_path, record_property) as (runtime, path, model, observations, ca):
        original_intent = path.read_bytes()
        runtime.ca_file.write_bytes(certificate_material()[0])
        changed = strict_json(original_intent)
        changed["ca_sha256"] = component._digest(runtime.ca_file.read_bytes())
        path.write_bytes(canonical_json(changed))

        async def attempt():
            async with component.coordination(runtime, path) as owner:
                await owner.acquire()

        with pytest.raises(component.CoordinationError):
            asyncio.run(attempt())
        assert not observations
        runtime.ca_file.write_bytes(ca)
        path.write_bytes(original_intent)
        model.before = lambda request: httpx.Response(
            302, json={"kind": "Status"}, headers={"Location": "/must-not-follow"}
        )
        with pytest.raises(component.CoordinationError):
            asyncio.run(attempt())
        assert len(observations) == 1 and observations[-1]["method"] == "GET"
        model.before = lambda request: httpx.Response(
            200,
            json={
                "apiVersion": "v1",
                "kind": "Namespace",
                "metadata": {
                    "name": "control",
                    "uid": "foreign",
                    "resourceVersion": "1",
                    "annotations": {},
                },
            },
        )
        with pytest.raises(component.CoordinationError):
            asyncio.run(attempt())
        assert len(observations) == 2 and all(
            r["method"] == "GET" and r["path"] == "/api/v1/namespaces/control" for r in observations
        )
