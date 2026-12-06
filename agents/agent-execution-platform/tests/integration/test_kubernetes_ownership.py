"""Controlled HTTPS transport proof only; not a live Kubernetes ownership grant."""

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
from tests.unit.test_kubernetes_ownership import (
    api_objects,
    expectations,
    protected,
    response_object,
)

from ai_support.contracts import canonical_json
from ai_support.deployment_control.kubernetes_ownership import observe_kubernetes_ownership
from ai_support.deployment_control.ownership_inputs import OwnershipObservationError
from ai_support.login_credentials import KubernetesRuntime

pytestmark = pytest.mark.local_network


@contextlib.contextmanager
def owned_https(tmp_path):
    """One listener/thread and protected files, with unconditional owner cleanup."""
    folder = tmp_path / "owned-kubernetes-observer"
    folder.mkdir(mode=0o700)
    ca_path, key_path, token_path, expected_path = (
        folder / name for name in ("ca.pem", "server.key", "token", "expected.json")
    )
    server = thread = None
    try:
        ca, key = certificate_material()
        token = secrets.token_urlsafe(32)
        state = {"calls": [], "lease_reads": 0, "mode": "valid"}
        value = expectations(datetime.now(UTC))
        data = api_objects(value)
        protected(ca_path, ca)
        protected(key_path, key)
        protected(token_path, token.encode())
        protected(expected_path, canonical_json(value))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(ca_path, key_path)
        key_path.unlink()
        del key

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
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return
                state["lease_reads"] += int("/leases/" in path)
                raw = canonical_json(response_object(path, data, state["lease_reads"]))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                with contextlib.suppress(BrokenPipeError, ConnectionResetError, ssl.SSLError):
                    self.wfile.write(raw)

        server = HTTPServer(("127.0.0.1", 0), Handler)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        runtime = KubernetesRuntime(
            f"https://127.0.0.1:{server.server_address[1]}", "coordination", ca_path, token_path
        )
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        yield runtime, expected_path, state, ca
    finally:
        if server is not None:
            if thread is not None and thread.is_alive():
                server.shutdown()
            server.server_close()
        if thread is not None and thread.ident is not None:
            thread.join(timeout=3)
        for path in (key_path, ca_path, token_path, expected_path):
            path.unlink(missing_ok=True)
        folder.rmdir()
        assert thread is None or not thread.is_alive(), "owned TLS thread did not stop"
        assert server is None or server.fileno() == -1, "owned TLS listener remains"
        assert not folder.exists(), "owned TLS resources remain"


def test_actual_https_identity_observation_and_closed_transport(tmp_path, monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "absent-ca"))
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "forbidden-keylog"))
    with owned_https(tmp_path) as (runtime, expected_path, state, ca):
        result = asyncio.run(observe_kubernetes_ownership(runtime, expected_path))
        assert result.pod.uid == result.registration_instance_id == "pod-uid"
        assert result.holder_identity == "installer-holder"
        assert result.latest_renew_time > result.initial_renew_time
        assert result.declared_image != result.observed_image_id
        assert result.service_account_name == "lifecycle-reader"
        assert len(state["calls"]) == 11 and state["lease_reads"] == 3
        assert all(row["authenticated"] and row["current"] for row in state["calls"])
        assert result.elapsed_seconds >= 0.5

        # Untrusted CA fails during TLS before any authenticated HTTP is sent.
        count = len(state["calls"])
        runtime.ca_file.write_bytes(certificate_material()[0])
        with pytest.raises(OwnershipObservationError, match="^incomplete_read$"):
            asyncio.run(observe_kubernetes_ownership(runtime, expected_path))
        assert len(state["calls"]) == count
        runtime.ca_file.write_bytes(ca)
        state["mode"] = "redirect"
        with pytest.raises(OwnershipObservationError, match="^incomplete_read$"):
            asyncio.run(observe_kubernetes_ownership(runtime, expected_path))
        assert len(state["calls"]) == count + 1
        assert all(row["path"] != "/must-not-follow" for row in state["calls"])
    assert not (tmp_path / "forbidden-keylog").exists()
