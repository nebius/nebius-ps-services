"""Prepared controlled HTTPS trial; no live Kubernetes or registered worker grant."""

import asyncio
import contextlib
import hmac
import secrets
import ssl
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

import pytest
from tests.unit.test_configuration_review_reader import certificate_material
from tests.unit.test_kubernetes_ownership import protected
from tests.unit.test_kubernetes_worker_ownership import api_objects, expectations, response_object

from ai_support.contracts import canonical_json
from ai_support.deployment_control.kubernetes_worker_ownership import (
    observe_kubernetes_worker_ownership,
)
from ai_support.deployment_control.ownership_inputs import OwnershipObservationError
from ai_support.login_credentials import KubernetesRuntime

pytestmark = pytest.mark.local_network


@contextlib.contextmanager
def owned_https(tmp_path):
    """One listener/thread; preserve protected custody until positive shutdown."""
    folder = tmp_path / "owned-worker-observer"
    folder.mkdir(mode=0o700)
    paths = {name: folder / name for name in ("ca.pem", "server.key", "token", "expected.json")}
    server = thread = None
    try:
        ca, key = certificate_material()
        token = secrets.token_urlsafe(32)
        expected = expectations(datetime.now(UTC))
        data = api_objects(expected)
        for name, raw in {
            "ca.pem": ca,
            "server.key": key,
            "token": token.encode(),
            "expected.json": canonical_json(expected),
        }.items():
            protected(paths[name], raw)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(paths["ca.pem"], paths["server.key"])
        paths["server.key"].unlink()
        del key
        state = {"calls": [], "mode": "valid"}

        class Server(HTTPServer):
            def get_request(self):
                connection, address = super().get_request()
                connection.settimeout(1)
                try:
                    return context.wrap_socket(connection, server_side=True), address
                except BaseException:
                    connection.close()
                    raise

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *ignored):
                pass

            def do_GET(self):
                path = urlsplit(self.path).path
                state["calls"].append(
                    {
                        "path": path,
                        "authenticated": hmac.compare_digest(
                            self.headers.get("Authorization", ""), "Bearer " + token
                        ),
                        "current": not urlsplit(self.path).query,
                    }
                )
                if state["mode"] == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/must-not-follow")
                    self.send_header("Content-Length", "0")
                else:
                    value = response_object(path, data)
                    if state["mode"] == "replacement" and "/pods/" in path:
                        value["metadata"]["uid"] = "replacement"
                    raw = canonical_json(value)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header(
                        "Content-Length",
                        str(1024 * 1024 + 1 if state["mode"] == "oversize" else len(raw)),
                    )
                self.send_header("Connection", "close")
                self.end_headers()
                if state["mode"] not in {"redirect", "oversize"}:
                    with contextlib.suppress(BrokenPipeError, ConnectionResetError, ssl.SSLError):
                        self.wfile.write(raw)

        server = Server(("127.0.0.1", 0), Handler)
        runtime = KubernetesRuntime(
            f"https://127.0.0.1:{server.server_address[1]}",
            "control",
            paths["ca.pem"],
            paths["token"],
        )
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        yield runtime, paths["expected.json"], state, ca
    finally:
        errors = []
        if server is not None:
            try:
                if thread is not None and thread.is_alive():
                    server.shutdown()
            except BaseException as error:
                errors.append(error)
            try:
                server.server_close()
            except BaseException as error:
                errors.append(error)
        if thread is not None and thread.ident is not None:
            thread.join(timeout=3)
        # A failed stop retains custody for the enclosing native owner.
        if (thread is not None and thread.is_alive()) or (
            server is not None and server.fileno() != -1
        ):
            raise RuntimeError("Owned HTTPS resources remain; custody retained")
        for path in paths.values():
            path.unlink(missing_ok=True)
        folder.rmdir()
        if errors:
            raise RuntimeError("Owned HTTPS cleanup reported a failure") from None
        assert not folder.exists()


def test_actual_https_continuing_worker_observation_and_transport_refusals(tmp_path, monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "absent-ca"))
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "forbidden-keylog"))
    with owned_https(tmp_path) as (runtime, path, state, ca):
        result = asyncio.run(observe_kubernetes_worker_ownership(runtime, path))
        assert result.pod.uid == result.registration_instance_id == "pod-uid"
        assert result.deployment.uid == "deployment-uid"
        assert result.replica_set.uid == "replica-set-uid"
        assert result.service_account_name == "case-worker"
        assert result.declared_image != result.observed_image_id
        assert len(state["calls"]) == 8
        assert all(row["authenticated"] and row["current"] for row in state["calls"])
        count = len(state["calls"])
        runtime.ca_file.write_bytes(certificate_material()[0])
        with pytest.raises(OwnershipObservationError, match="^incomplete_read$"):
            asyncio.run(observe_kubernetes_worker_ownership(runtime, path))
        assert len(state["calls"]) == count
        runtime.ca_file.write_bytes(ca)
        for mode, code in (
            ("redirect", "incomplete_read"),
            ("oversize", "observation_limit"),
            ("replacement", "binding_changed"),
        ):
            state["mode"] = mode
            with pytest.raises(OwnershipObservationError, match="^" + code + "$"):
                asyncio.run(observe_kubernetes_worker_ownership(runtime, path))
        assert len(state["calls"]) == count + 1 + 1 + 4
        assert all(row["path"] != "/must-not-follow" for row in state["calls"])
    assert not (tmp_path / "forbidden-keylog").exists()
