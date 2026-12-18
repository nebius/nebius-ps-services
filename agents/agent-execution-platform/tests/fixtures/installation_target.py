"""Synthetic existing namespaces served by an owned, token-enforcing TLS peer.

This is a native HTTP/TLS observation fixture, not a Kubernetes cluster, an
independent original-binding authority, or an installation permission. Faults
are declared before the product call; no product transport or clock is replaced.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import hmac
import json
import os
import secrets
import ssl
import tempfile
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from tests.unit.test_configuration_review_reader import certificate_material

from ai_support.login_credentials import KubernetesRuntime

SYSTEM_PATH = "/api/v1/namespaces/kube-system"
CONTROL_PATH = "/api/v1/namespaces/aep-control"
PATHS = [SYSTEM_PATH, CONTROL_PATH, SYSTEM_PATH, CONTROL_PATH]
RESPONSE_LIMIT = 1024 * 1024


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def protected(path, raw):
    with path.open("wb") as stream:
        path.chmod(0o600)
        stream.write(raw)


def utc_seconds(value):
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


class _Server(HTTPServer):
    """Track actual accepted sockets, including rejected TLS handshakes."""

    def __init__(self, context, handler):
        self.context = context
        self.accepted = []
        self.handler_errors = 0
        super().__init__(("127.0.0.1", 0), handler)

    def get_request(self):
        raw, address = super().get_request()
        self.accepted.append(raw)
        raw.settimeout(2)
        try:
            wrapped = self.context.wrap_socket(raw, server_side=True)
        except BaseException:
            raw.close()
            raise
        self.accepted.append(wrapped)
        return wrapped, address

    def handle_error(self, request, client_address):
        # No exception repr or request/header echo may reach test logs.
        self.handler_errors += 1


class TargetPeer:
    def __init__(self, directory, record_property):
        self.directory = directory
        self.record_property = record_property
        self.calls = []
        self.redirect_calls = []
        self.servers = []
        self.threads = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.peer_closed = threading.Event()
        self.fault = "none"
        self.fault_call = 1
        self.status = 200
        self.rotation = False
        self.replace_ca = False
        self._token = secrets.token_urlsafe(32)
        self.ca_file = directory / "ca.pem"
        self.token_file = directory / "token"
        self.expected_file = directory / "expected.json"
        key_file = directory / "server.key"
        ca, key = certificate_material()
        self.ca_sha256 = hashlib.sha256(ca).hexdigest()
        protected(self.ca_file, ca)
        protected(key_file, key)
        protected(self.token_file, self._token.encode())
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(self.ca_file, key_file)
        key_file.unlink()
        del key, ca
        self.api_origin = self._start(redirect=False)
        self.runtime = KubernetesRuntime(
            self.api_origin, "aep-control", self.ca_file, self.token_file
        )
        self.expected = {
            "schema_version": 1,
            "api_origin": self.api_origin,
            "ca_sha256": self.ca_sha256,
            "deployment_id": "installation-target-native",
            "environment_id": "synthetic-existing-target",
            "expires_at": utc_seconds(datetime.now(UTC) + timedelta(seconds=45)),
            "cluster_namespace": {
                "name": "kube-system",
                "uid": "11111111-1111-4111-8111-111111111111",
            },
            "control_namespace": {
                "name": "aep-control",
                "uid": "22222222-2222-4222-8222-222222222222",
            },
        }
        self.objects = {
            path: {
                "apiVersion": "v1",
                "kind": "Namespace",
                "metadata": {**self.expected[field], "resourceVersion": version},
            }
            for path, field, version in (
                (SYSTEM_PATH, "cluster_namespace", "opaque-system:rev-A"),
                (CONTROL_PATH, "control_namespace", "opaque-control:rev-B"),
            )
        }
        self.write_expectations()

    def write_expectations(self):
        protected(self.expected_file, encode(self.expected))

    def serve_extension(self, handler):
        """Additional fixture protocols may share this exact authenticated origin."""
        return False

    def redirect_to_other_origin(self, status):
        self.status = status
        self.redirect_origin = self._start(redirect=True)

    def _start(self, *, redirect):
        peer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *ignored):
                pass

            def do_GET(self):
                self.respond()

            # Record forbidden methods as evidence instead of letting the base
            # handler hide an unexpected product mutation behind a generic501.
            do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_GET

            def respond(self):
                parsed = urlsplit(self.path)
                authenticated = hmac.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + peer._token
                )
                calls = peer.redirect_calls if redirect else peer.calls
                calls.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "authenticated": authenticated,
                        "current": not parsed.query,
                    }
                )
                if not authenticated:
                    self.send(401, b"{}")
                    return
                if not redirect and peer.serve_extension(self):
                    return
                if self.command != "GET" or self.path not in peer.objects:
                    self.send(405, b"{}")
                    return
                if redirect:
                    self.send(200, b"{}")
                    return
                count = len(calls)
                if peer.status != 200:
                    self.send(peer.status, b"{}", redirect=peer.status in {302, 307})
                    return
                if count == 1 and peer.rotation:
                    peer._token = secrets.token_urlsafe(32)
                    protected(peer.token_file, peer._token.encode())
                if count == 1 and peer.replace_ca:
                    protected(peer.ca_file, certificate_material()[0])
                value = copy.deepcopy(peer.objects[self.path])
                fault = peer.fault if count == peer.fault_call else "none"
                metadata = value["metadata"]
                if fault == "foreign-name":
                    metadata["name"] = "foreign-namespace"
                elif fault == "foreign-uid":
                    metadata["uid"] = "33333333-3333-4333-8333-333333333333"
                elif fault == "deleting":
                    metadata["deletionTimestamp"] = utc_seconds(datetime.now(UTC))
                elif fault == "changed-version":
                    metadata["resourceVersion"] += ":changed"
                elif fault == "wrong-kind":
                    value["kind"] = "Secret"
                elif fault == "wrong-api":
                    value["apiVersion"] = "v2"
                elif fault == "invalid-version":
                    metadata["resourceVersion"] = 42
                raw = encode(value)
                if fault == "malformed":
                    raw = b'{"metadata":'
                elif fault == "duplicate":
                    raw = raw[:-1] + b',"kind":"Namespace"}'
                elif fault == "oversized-stream":
                    raw = b" " * (RESPONSE_LIMIT + 1)
                if fault == "blocked-body":
                    self.headers_for(200, len(raw))
                    peer.entered.set()
                    # Read only to independently observe the product client
                    # closing its connection. Fixture cleanup releases this wait
                    # separately and cannot satisfy the peer_closed assertion.
                    deadline = monotonic() + 9
                    self.connection.settimeout(0.05)
                    while not peer.release.is_set() and monotonic() < deadline:
                        try:
                            data = self.connection.recv(1)
                        except (TimeoutError, ssl.SSLWantReadError):
                            continue
                        except (ConnectionResetError, ssl.SSLError):
                            peer.peer_closed.set()
                            return
                        if not data:
                            peer.peer_closed.set()
                            return
                    self.write(raw)
                    return
                if fault == "oversized-declared":
                    self.headers_for(200, RESPONSE_LIMIT + 1)
                    return
                if fault == "truncated":
                    self.headers_for(200, len(raw) + 5)
                    self.write(raw)
                    return
                self.send(
                    200,
                    raw,
                    content_type="text/plain"
                    if fault == "wrong-content-type"
                    else "application/json",
                    omit_length=fault == "oversized-stream",
                )

            def headers_for(
                self, status, length, *, content_type="application/json", redirect=False
            ):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                if length is not None:
                    self.send_header("Content-Length", str(length))
                if redirect:
                    self.send_header("Location", peer.redirect_origin + "/must-not-follow")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True

            def write(self, raw):
                with contextlib.suppress(BrokenPipeError, ConnectionResetError, ssl.SSLError):
                    self.wfile.write(raw)
                    self.wfile.flush()

            def send(
                self,
                status,
                raw,
                *,
                content_type="application/json",
                redirect=False,
                omit_length=False,
            ):
                self.headers_for(
                    status,
                    None if omit_length else len(raw),
                    content_type=content_type,
                    redirect=redirect,
                )
                self.write(raw)

        server = _Server(self.context, Handler)
        self.servers.append(server)
        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.02},
            name="installation-target-tls-" + str(server.server_port),
        )
        self.threads.append(thread)
        thread.start()
        self.record_property(
            "installation_target_listener_created",
            json.dumps(
                {
                    "directory": str(self.directory),
                    "process_id": os.getpid(),
                    "port": server.server_port,
                    "thread_ident": thread.ident,
                    "thread_name": thread.name,
                    "redirect_sink": redirect,
                },
                sort_keys=True,
            ),
        )
        return f"https://127.0.0.1:{server.server_port}"

    def close(self):
        self.release.set()
        observations = []
        for server, thread in zip(self.servers, self.threads, strict=True):
            if thread.is_alive():
                # The handler's release check and bounded handshake/read are the
                # owner path; no process-wide or unrelated socket cleanup.
                server.shutdown()
            server.server_close()
            if thread.ident is not None:
                thread.join(timeout=3)
            observation = {
                "port": server.server_port,
                "process_id": os.getpid(),
                "thread_ident": thread.ident,
                "thread_alive": thread.is_alive(),
                "listener_fileno": server.fileno(),
                "accepted_socket_count": len(server.accepted),
                "accepted_sockets_closed": all(stream.fileno() == -1 for stream in server.accepted),
                "handler_errors": server.handler_errors,
            }
            observations.append(observation)
            self.record_property(
                "installation_target_listener_closed",
                json.dumps(observation, sort_keys=True),
            )
        self._token = ""
        # Finish every listener's owner cleanup before any assertion can raise.
        for observation in observations:
            assert not observation["thread_alive"], "owned TLS thread remains"
            assert observation["listener_fileno"] == -1, "owned TLS listener remains"
            assert observation["accepted_sockets_closed"], "owned TLS socket remains"
            assert observation["handler_errors"] == 0, "owned TLS handler failed"


@contextlib.contextmanager
def target_peer(tmp_path, record_property):
    peer = None
    directory = None
    try:
        with tempfile.TemporaryDirectory(prefix="installation-target-", dir=tmp_path) as value:
            directory = Path(value)
            directory.chmod(0o700)
            try:
                # Allocate first so even constructor failure has an exact cleanup
                # owner for any listener/thread already created.
                peer = TargetPeer.__new__(TargetPeer)
                peer.__init__(directory, record_property)
                yield peer
            finally:
                if peer is not None and hasattr(peer, "release"):
                    peer.close()
    finally:
        if directory is not None:
            assert not directory.exists(), "owned credential directory remains"
            record_property("installation_target_directory_absent", str(directory))


async def wait_event(event, *, seconds=2):
    """Poll without introducing an executor thread or an unbounded wait."""
    import asyncio

    deadline = monotonic() + seconds
    while not event.is_set():
        if monotonic() >= deadline:
            raise AssertionError("owned TLS event was not observed")
        await asyncio.sleep(0.01)
