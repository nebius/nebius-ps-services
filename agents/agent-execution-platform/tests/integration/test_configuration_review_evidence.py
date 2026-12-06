"""Actual loopback HTTPS raw-blob boundaries; no provider or import qualification."""

import asyncio
import contextlib
import json
import os
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

import pytest
from tests.unit.test_configuration_review import change
from tests.unit.test_configuration_review_evidence import fixture_data
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support import configuration_review as policy
from ai_support.configuration_review_evidence import read_configuration_review_evidence
from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network


@contextlib.contextmanager
def fixture(tmp_path, mode="valid"):
    """Own one TLS listener/thread, with no request/header/body logging."""
    folder = tmp_path / "owned-merged-review-tls"
    folder.mkdir(mode=0o700)
    ca, key = certificate_material()
    paths = [folder / "certificate.pem", folder / "private.pem"]
    try:
        for path, content in zip(paths, (ca, key), strict=True):
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*paths)
    finally:
        for path in paths:
            path.unlink(missing_ok=True)
        folder.rmdir()
    del key
    args, data, files = fixture_data(ca)
    expected = "Bearer " + args["reader_credential"].decode()
    calls, stop = [], threading.Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *ignored):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            raw_blob = "/git/blobs/" in path
            calls.append(
                {
                    "raw_blob": raw_blob,
                    "authenticated": self.headers.get("Authorization") == expected,
                    "version": self.headers.get("X-GitHub-Api-Version"),
                    "raw_accept": self.headers.get("Accept") == "application/vnd.github.raw+json",
                }
            )
            value = data[path]
            raw = value if type(value) is bytes else canonical_json(value)
            try:
                if raw_blob and mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/must-not-follow")
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Connection", "close")
                if raw_blob and mode == "compressed":
                    self.send_header("Content-Encoding", "gzip")
                if raw_blob and mode in {"oversized", "slow"}:
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    for _ in range(100 if mode == "slow" else 18):
                        if stop.wait(0.1 if mode == "slow" else 0):
                            break
                        chunk = b" " if mode == "slow" else b" " * 65536
                        self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                        self.wfile.flush()
                    return
                self.send_header(
                    "Content-Length", str(len(raw) + (1 if raw_blob and mode == "truncated" else 0))
                )
                self.end_headers()
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
                pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    endpoint = f"https://127.0.0.1:{server.server_address[1]}"
    change(args, "raw_service_binding", lambda value: value.update(endpoint=endpoint))
    thread.start()
    try:
        yield args, calls, files
    finally:
        stop.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        assert not thread.is_alive(), "owned TLS thread did not stop"
        assert server.fileno() == -1 and not folder.exists(), "owned TLS resources remain"


def test_actual_https_raw_source_approvals_and_independent_hashes(tmp_path, monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "absent-ca"))
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "forbidden-keylog"))
    with fixture(tmp_path) as (args, calls, files):
        result = asyncio.run(read_configuration_review_evidence(**args))
        evidence = json.loads(result.evidence_bytes)
        assert len(calls) == 42 and sum(row["raw_blob"] for row in calls) == 8
        assert all(row["authenticated"] for row in calls)
        assert all(row["raw_accept"] == row["raw_blob"] for row in calls)
        assert {row["version"] for row in calls} == {"2026-03-10"}
        assert result.evidence_digest == policy.digest(result.evidence_bytes)
        assert result.counted_approvals == (("10", "111"),)
        assert not result.qualified_for_runtime
        assert args["reader_credential"] not in result.evidence_bytes
        assert [row["sha256"] for row in evidence["snapshots"][0]["head_source"]["blobs"]] == [
            policy.digest(raw) for _, raw in files
        ]
    assert not (tmp_path / "forbidden-keylog").exists()


@pytest.mark.parametrize("case", ["untrusted", "hostname"])
def test_actual_tls_refusal_sends_no_authenticated_http(tmp_path, case):
    with fixture(tmp_path) as (args, calls, _):
        if case == "untrusted":
            args["tls_ca_pem"] = certificate_material()[0]
            args["expected_tls_ca_sha256"] = policy.digest(args["tls_ca_pem"])
        else:
            change(
                args,
                "raw_service_binding",
                lambda value: value.update(
                    endpoint=value["endpoint"].replace("127.0.0.1", "localhost")
                ),
            )
        with pytest.raises(policy.ReviewError, match="^incomplete_read$"):
            asyncio.run(read_configuration_review_evidence(**args))
        assert not calls


@pytest.mark.parametrize("mode", ["redirect", "compressed", "truncated", "oversized", "slow"])
def test_actual_raw_stream_failures_are_bounded_and_not_retried(tmp_path, mode):
    with fixture(tmp_path, mode) as (args, calls, _):
        change(args, "raw_repository_binding", lambda value: value.update(max_operation_seconds=1))
        started = time.monotonic()
        with pytest.raises(policy.ReviewError) as failure:
            asyncio.run(read_configuration_review_evidence(**args))
        assert time.monotonic() - started < 3
        assert sum(row["raw_blob"] for row in calls) == 1
        assert str(failure.value) == (
            "deadline_exceeded"
            if mode == "slow"
            else "input_limit_exceeded"
            if mode == "oversized"
            else "incomplete_read"
        )
