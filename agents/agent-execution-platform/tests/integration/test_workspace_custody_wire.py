"""Actual pinned SDK requests against a controlled loopback wire peer.

This verifies client behavior, not provider conditional-create qualification.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import secrets
import ssl
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from ai_support.cloud_workspaces.custody import ObjectStoreBinding, S3Custody
from ai_support.cloud_workspaces.upload_types import WriteIntent
from ai_support.upload_spool import VerifiedSpool

pytestmark = pytest.mark.local_network


class Peer:
    def __init__(self):
        self.requests = []
        self.payload = b"hello workspace\n"
        self.metadata = {}
        self.version = "immutable-test-version"
        self.mode = "normal"
        self.delete = False
        self.intent = WriteIntent(
            storage_binding_id="local",
            object_id=secrets.token_hex(16),
            operation_id=secrets.token_hex(16),
            intent_digest="c" * 64,
            expected_sha256=hashlib.sha256(self.payload).hexdigest(),
            expected_bytes=len(self.payload),
            media_type="text/plain",
        )

    def handle(self, request):
        target = urlsplit(request.path)
        query = parse_qs(target.query, keep_blank_values=True)
        self.requests.append((request.command, target.path, query, dict(request.headers)))
        if self.mode.startswith("oversized"):
            request.send_response(503 if "error" in self.mode else 200)
            if "chunked" in self.mode:
                request.send_header("Transfer-Encoding", "chunked")
            else:
                request.send_header("Content-Length", str(2 * 1024 * 1024))
            request.end_headers()
            try:
                for _ in range(256):
                    chunk = b"x" * 8192
                    request.wfile.write(
                        (b"2000\r\n" + chunk + b"\r\n") if "chunked" in self.mode else chunk
                    )
                if "chunked" in self.mode:
                    request.wfile.write(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if self.mode == "slow":
            time.sleep(2)
            return
        if self.mode in {"redirect", "region", "retry", "denied"}:
            status = {"redirect": 307, "region": 301, "retry": 503, "denied": 403}[self.mode]
            request.send_response(status)
            request.send_header("Location", "http://127.0.0.1:1/leak")
            request.send_header("x-amz-bucket-region", "other-region")
            request.send_header("Content-Length", "0")
            request.end_headers()
            return
        if request.command == "PUT":
            self.payload = request.rfile.read(int(request.headers["Content-Length"]))
            self.metadata = {
                k.lower(): v
                for k, v in request.headers.items()
                if k.lower().startswith("x-amz-meta-")
            }
            if self.mode == "lost":
                request.close_connection = True
                return
            request.send_response(200)
            request.send_header(
                "x-amz-version-id", "null" if self.mode == "null-version" else self.version
            )
            request.send_header("Content-Length", "0")
            request.end_headers()
            return
        if request.command == "DELETE":
            self.delete = True
            request.send_response(204)
            request.send_header("Content-Length", "0")
            request.end_headers()
            return
        if "versions" in query:
            key = "unit/objects/" + self.intent.object_id
            entry = f"<Version><Key>{key}</Key><VersionId>{self.version}</VersionId><IsLatest>true</IsLatest><Size>{len(self.payload)}</Size></Version>"
            marker = (
                f"<DeleteMarker><Key>{key}</Key><VersionId>deleted</VersionId></DeleteMarker>"
                if self.mode == "delete-marker"
                else ""
            )
            xml = f'<ListVersionsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>{"true" if self.mode == "truncated" else "false"}</IsTruncated>{entry * (2 if self.mode == "multiple" else 1)}{marker}</ListVersionsResult>'.encode()
            request.send_response(200)
            request.send_header("Content-Length", str(len(xml)))
            request.end_headers()
            request.wfile.write(xml)
            return
        if self.delete:
            request.send_response(404)
            request.send_header("Content-Length", "0")
            request.end_headers()
            return
        payload = b"X" * len(self.payload) if self.mode == "tamper" else self.payload
        request.send_response(200)
        request.send_header("Content-Length", str(len(payload)))
        request.send_header("Content-Type", "text/plain")
        request.send_header(
            "x-amz-version-id",
            "wrong"
            if self.mode == "wrong-get-version" and request.command == "GET"
            else self.version,
        )
        for key, value in self.metadata.items():
            request.send_header(
                key,
                "d" * 64 if self.mode == "metadata" and key == "x-amz-meta-aep-intent" else value,
            )
        request.end_headers()
        if request.command != "HEAD":
            request.wfile.write(payload)


@contextmanager
def serving_peer(context=None):
    state = Peer()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_PUT(self):
            state.handle(self)

        do_GET = do_HEAD = do_DELETE = do_PUT

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if context is not None:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state.binding = ObjectStoreBinding(
        storage_binding_id="local",
        endpoint_url=f"{'https' if context else 'http'}://127.0.0.1:{server.server_port}",
        region="local-region",
        bucket="unit-bucket",
        namespace="unit",
        access_key_id=secrets.token_hex(16),
        secret_access_key=secrets.token_hex(32),
    )
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        assert not thread.is_alive()


@pytest.fixture
def peer():
    with serving_peer() as state:
        yield state


def deadline(seconds=15):
    return datetime.now(UTC) + timedelta(seconds=seconds)


@contextmanager
def source(tmp_path, peer):
    path = tmp_path / "source"
    path.write_bytes(peer.payload)
    path.chmod(0o600)
    fd = os.open(path, os.O_RDONLY)
    try:
        yield VerifiedSpool(
            fd=fd, bytes=len(peer.payload), sha256=hashlib.sha256(peer.payload).hexdigest()
        )
    finally:
        os.close(fd)


@contextmanager
def destination(tmp_path):
    fd = os.open(tmp_path / secrets.token_hex(8), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    try:
        yield fd
    finally:
        os.close(fd)


def put(tmp_path, peer, adapter):
    with source(tmp_path, peer) as spool:
        os.lseek(spool.fd, 3, os.SEEK_SET)
        result = adapter.put_once(peer.intent, spool, deadline())
        assert os.lseek(spool.fd, 0, os.SEEK_CUR) == 3
        return result


def test_sdk_one_send_exact_version_read_and_delete(peer, tmp_path):
    adapter = S3Custody(peer.binding)
    created = put(tmp_path, peer, adapter)
    assert created.state == "candidate" and created.local_quiescent and created.dispatched is True
    request = peer.requests[0]
    assert request[:3] == ("PUT", "/unit-bucket/unit/objects/" + peer.intent.object_id, {})
    headers = {k.lower(): v for k, v in request[3].items()}
    assert headers["if-none-match"] == "*"
    assert headers["content-length"] == str(peer.intent.expected_bytes)
    assert headers["x-amz-checksum-sha256"]
    with destination(tmp_path) as fd:
        result = adapter.recover(peer.intent, fd, deadline())
        assert result.state == "verified" and result.local_quiescent
        assert os.pread(fd, 100, 0) == peer.payload
    assert peer.requests[2][2] == {
        "versions": [""],
        "prefix": ["unit/objects/" + peer.intent.object_id],
        "max-keys": ["2"],
        "encoding-type": ["url"],
    }
    assert peer.requests[3][2] == {"versionId": [peer.version]}
    with destination(tmp_path) as fd:
        assert adapter.read_verified(result.custody, fd, deadline()).state == "verified"
    deleted = adapter.delete_exact(result.custody.version, deadline())
    assert deleted.state == "absent" and deleted.local_quiescent
    assert peer.requests[-2][2] == peer.requests[-1][2] == {"versionId": [peer.version]}
    assert adapter.close()


@pytest.mark.parametrize("mode", ["redirect", "region", "retry", "denied", "null-version"])
def test_sdk_refuses_redirect_retry_and_unknown_version(peer, tmp_path, mode):
    peer.mode = mode
    result = put(tmp_path, peer, S3Custody(peer.binding))
    assert result.state == "unknown" and result.dispatched is None and result.local_quiescent
    assert len(peer.requests) == 1


def test_lost_put_response_recovery_never_resends(peer, tmp_path):
    adapter = S3Custody(peer.binding)
    peer.mode = "lost"
    result = put(tmp_path, peer, adapter)
    assert result.state == "unknown" and result.local_quiescent
    peer.mode = "normal"
    with destination(tmp_path) as fd:
        recovered = adapter.recover(peer.intent, fd, deadline())
    assert recovered.state == "verified" and recovered.local_quiescent
    assert len([r for r in peer.requests if r[0] == "PUT"]) == 1
    # local_quiescent does not assert the lost remote writer has stopped.
    assert not hasattr(recovered, "writer_quiescent")


@pytest.mark.parametrize(
    "mode,state",
    [
        ("multiple", "ambiguous"),
        ("truncated", "ambiguous"),
        ("delete-marker", "ambiguous"),
        ("tamper", "mismatch"),
        ("wrong-get-version", "mismatch"),
        ("metadata", "mismatch"),
    ],
)
def test_recovery_requires_independent_exact_version_content(peer, tmp_path, mode, state):
    adapter = S3Custody(peer.binding)
    assert put(tmp_path, peer, adapter).state == "candidate"
    peer.mode = mode
    with destination(tmp_path) as fd:
        result = adapter.recover(peer.intent, fd, deadline())
    assert result.state == state and result.custody is None and result.local_quiescent
    assert len([r for r in peer.requests if r[0] == "PUT"]) == 1


def test_deadline_reaps_actual_child_without_retry(peer, tmp_path):
    peer.mode = "slow"
    adapter = S3Custody(peer.binding)
    started = time.monotonic()
    with source(tmp_path, peer) as spool:
        result = adapter.put_once(peer.intent, spool, deadline(0.7))
    assert time.monotonic() - started < 1.7
    assert result.state == "unknown" and result.local_quiescent
    assert len(peer.requests) == 1 and adapter.close()


def test_ambient_credentials_endpoints_proxy_and_config_are_ignored(peer, tmp_path, monkeypatch):
    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "AWS_ENDPOINT_URL",
        "AWS_ENDPOINT_URL_S3",
    ):
        monkeypatch.setenv(key, "http://127.0.0.1:1")
    for key in ("AWS_PROFILE", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "AWS_CA_BUNDLE"):
        monkeypatch.setenv(key, "/does/not/exist")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "ambient-denied")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "ambient-denied")
    assert put(tmp_path, peer, S3Custody(peer.binding)).state == "candidate"
    headers = {k.lower(): v for k, v in peer.requests[0][3].items()}
    assert "Credential=" + peer.binding.access_key_id + "/" in headers["authorization"]
    assert "ambient-denied" not in headers["authorization"]


def test_writable_source_and_wrong_checksum_fail_before_network(peer, tmp_path):
    adapter = S3Custody(peer.binding)
    with destination(tmp_path) as fd:
        result = adapter.put_once(
            peer.intent,
            VerifiedSpool(
                fd=fd, bytes=peer.intent.expected_bytes, sha256=peer.intent.expected_sha256
            ),
            deadline(),
        )
        assert result.state == "rejected" and result.dispatched is False
    with source(tmp_path, peer) as spool:
        result = adapter.put_once(
            replace(peer.intent, expected_sha256="a" * 64),
            replace(spool, sha256="a" * 64),
            deadline(),
        )
        assert result.dispatched is False
    assert peer.requests == []


def test_child_wall_timer_does_not_depend_on_parent_cancellation(peer, tmp_path):
    peer.mode = "slow"
    with source(tmp_path, peer) as spool:
        request = {
            "operation": "put",
            "binding": asdict(peer.binding),
            "deadline": deadline(0.7).isoformat(),
            "intent": asdict(peer.intent),
            "fd": spool.fd,
            "spool": asdict(spool),
            "version": None,
        }
        child = subprocess.Popen(
            [sys.executable, "-I", "-B", "-m", "ai_support.cloud_workspaces.custody"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=(spool.fd,),
            env={"PATH": os.defpath},
        )
        try:
            started = time.monotonic()
            output, errors = child.communicate(json.dumps(request).encode(), timeout=3)
            assert child.returncode == -14  # Kernel SIGALRM, not the parent timer.
            assert time.monotonic() - started < 1.7
            assert output == errors == b"" and len(peer.requests) == 1
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=3)


@pytest.mark.parametrize(
    "mode", ["oversized", "oversized-chunked", "oversized-error", "oversized-error-chunked"]
)
def test_actual_sdk_rejects_oversized_metadata_and_errors_without_retry(peer, tmp_path, mode):
    peer.mode = mode
    result = put(tmp_path, peer, S3Custody(peer.binding))
    assert result.state == "unknown" and result.local_quiescent
    assert len(peer.requests) == 1


def test_tls_requires_approved_ca_and_checks_endpoint_identity(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "custody_certificates", Path(__file__).parents[1] / "fixtures/oidc_profile.py"
    )
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    fixture.make_certificates(tmp_path)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(tmp_path / "api.pem", tmp_path / "api-key.pem")
    with serving_peer(context) as state:
        denied = put(tmp_path, state, S3Custody(state.binding))
        assert denied.state == "unknown" and denied.local_quiescent and state.requests == []
        accepted = put(
            tmp_path, state, S3Custody(replace(state.binding, ca_bundle=str(tmp_path / "ca.pem")))
        )
        assert accepted.state == "candidate" and len(state.requests) == 1
    wrong = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    wrong.minimum_version = ssl.TLSVersion.TLSv1_2
    wrong.load_cert_chain(tmp_path / "wrong.pem", tmp_path / "wrong-key.pem")
    with serving_peer(wrong) as state:
        denied = put(
            tmp_path, state, S3Custody(replace(state.binding, ca_bundle=str(tmp_path / "ca.pem")))
        )
        assert denied.state == "unknown" and denied.local_quiescent and state.requests == []
