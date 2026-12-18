"""Pinned TLS forwarding to real local MinIO, with declared wire faults only.

MinIO verifies each original signed request and owns conditional writes/version
history. This fixture never signs a product request or supplies a product result.
Fault tests may retain, delay or discard exact backend responses explicitly.
Neither local MinIO nor this fixture qualifies a cloud recovery store.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import socket
import ssl
import subprocess
import threading
import uuid
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from tests.integration.backend.test_credential_connections import observe_owned
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support.local_operators.journal_storage import JournalStorage


@contextmanager
def observe_processes(monkeypatch):
    """Observe exact owned child identities without changing launch or responses."""
    original, children, lock = subprocess.Popen, [], threading.Lock()

    def launch(*args, **kwargs):
        child = original(*args, **kwargs)
        with lock:
            children.append(child)
        observe_owned("installation-child-created", pid=child.pid)
        return child

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "Popen", launch)
        try:
            yield
        finally:
            failed = False
            for child in children:
                if child.poll() is None:
                    # Cleanup failure is a failed trial, never a passing proof.
                    failed = True
                    child.terminate()
                    try:
                        child.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=3)
                try:
                    os.kill(child.pid, 0)
                except ProcessLookupError:
                    pass
                else:
                    failed = True
                    continue
                observe_owned("installation-child-absent", pid=child.pid)
            assert not failed, "Installation owner left a live child"


@dataclass(frozen=True)
class Request:
    method: str
    key: str
    version_id: str | None
    phase: str | None
    if_match: str | None
    create: bool
    query: tuple[tuple[str, tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class Reply:
    status: int
    headers: tuple[tuple[str, str], ...]
    raw: bytes


class WitnessPeer:
    """One finite TLS proxy; admin readback goes directly to actual MinIO."""

    def __init__(self, objects, directory):
        binding, self.observer, _image_id = objects
        self.directory = directory
        self.server = self.thread = None
        self.events, self.errors = [], []
        self.lock = threading.Lock()
        self.before_request = self.after_response = None
        self.release = threading.Event()
        self.backend = urlsplit(binding.endpoint_url)
        assert self.backend.scheme == "http" and self.backend.hostname == "127.0.0.1"
        certificate, private_key = certificate_material()
        ca = directory / "ca.pem"
        key = directory / "key.pem"
        for path, raw in ((ca, certificate), (key, private_key)):
            path.write_bytes(raw)
            path.chmod(0o600)
        self.ca = certificate
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def exchange(self):
                self.connection.settimeout(8)
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query, keep_blank_values=True)
                length = int(self.headers.get("Content-Length", "0"))
                assert 0 <= length <= 16384
                raw = self.rfile.read(length)
                assert len(raw) == length
                phase = json.loads(raw).get("phase") if raw else None
                request = Request(
                    self.command,
                    parsed.path.removeprefix("/" + binding.bucket + "/"),
                    query.get("versionId", [None])[0],
                    phase,
                    self.headers.get("If-Match"),
                    self.headers.get("If-None-Match") == "*",
                    tuple(sorted((name, tuple(values)) for name, values in query.items())),
                )
                reply = outer.before_request(request) if outer.before_request else None
                if reply is False:
                    self.drop()
                    return
                if reply is None:
                    upstream = http.client.HTTPConnection(
                        outer.backend.hostname, outer.backend.port, timeout=8
                    )
                    try:
                        # Keep the signed Host and every original request header.
                        upstream.putrequest(
                            self.command, self.path, skip_host=True, skip_accept_encoding=True
                        )
                        for name, value in self.headers.items():
                            upstream.putheader(name, value)
                        upstream.endheaders(raw)
                        received = upstream.getresponse()
                        body = received.read(32769)
                        assert len(body) <= 32768
                        reply = Reply(received.status, tuple(received.getheaders()), body)
                    finally:
                        upstream.close()
                with outer.lock:
                    outer.events.append((request, reply.status))
                if outer.after_response is not None:
                    selected = outer.after_response(request, reply)
                    if selected is False:
                        self.drop()
                        return
                    if selected is not None:
                        reply = selected
                self.close_connection = True
                self.send_response_only(reply.status)
                for name, value in reply.headers:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(reply.raw)

            def drop(self):
                self.close_connection = True
                with suppress(OSError):
                    self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()

            def handle_request(self):
                try:
                    self.exchange()
                except (ConnectionError, BrokenPipeError, ssl.SSLError):
                    pass
                except Exception as error:
                    outer.errors.append(type(error).__name__)
                    self.drop()

            do_GET = handle_request
            do_PUT = handle_request

        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            self.server.daemon_threads = False
            self.server.block_on_close = True
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(ca, key)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
            self.binding = replace(
                binding,
                endpoint_url="https://127.0.0.1:" + str(self.server.server_port),
                namespace="installation_" + uuid.uuid4().hex,
            )
            self.location = {
                "storage_binding_id": self.binding.storage_binding_id,
                "endpoint_url": self.binding.endpoint_url,
                "region": self.binding.region,
                "bucket": self.binding.bucket,
                "namespace": self.binding.namespace,
                "ca_sha256": hashlib.sha256(certificate).hexdigest(),
            }
            # Explicit original fixture setup check, before any reservation call.
            assert self.observer.get_bucket_versioning(Bucket=binding.bucket)["Status"] == "Enabled"
            self.thread = threading.Thread(
                target=self.server.serve_forever, kwargs={"poll_interval": 0.05}
            )
            self.thread.start()
            observe_owned(
                "installation-proxy-created",
                port=self.server.server_port,
                thread=self.thread.ident,
                directory=str(directory),
            )
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def close(self):
        self.release.set()
        if self.server is not None:
            if self.thread is not None and self.thread.is_alive():
                self.server.shutdown()
            self.server.server_close()
            assert self.server.socket.fileno() == -1
        if self.thread is not None:
            self.thread.join(10)
            assert not self.thread.is_alive()
            observe_owned("installation-proxy-absent", thread=self.thread.ident)
        assert not self.errors, "Installation proxy failed outside the declared fault"

    def owner(self):
        from ai_support.deployment_control.installation_witness import InstallationWitness

        storage = JournalStorage(self.binding, self.ca, self.location["ca_sha256"])
        return InstallationWitness(storage)

    def object_key(self, key):
        return self.binding.namespace + "/installation_reservations/" + key

    def versions(self, key):
        """Independent exact-version enumeration/readback, never product input."""
        object_key = self.object_key(key)
        listing = self.observer.list_object_versions(Bucket=self.binding.bucket, Prefix=object_key)
        assert not listing.get("IsTruncated") and not listing.get("DeleteMarkers")
        result = []
        for item in listing.get("Versions", []):
            assert item["Key"] == object_key
            version_id = item["VersionId"]
            assert version_id and version_id != "null"
            reply = self.observer.get_object(
                Bucket=self.binding.bucket, Key=object_key, VersionId=version_id
            )
            try:
                raw = reply["Body"].read(16385)
                assert 0 < len(raw) <= 16384 and not reply["Body"].read(1)
            finally:
                reply["Body"].close()
            result.append((version_id, json.loads(raw), reply["ETag"], raw))
        assert len({row[0] for row in result}) == len(result)
        return result
