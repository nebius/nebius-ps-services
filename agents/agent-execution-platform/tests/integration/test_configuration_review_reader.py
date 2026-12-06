"""Owned HTTPS fixtures qualify transport boundaries, never a provider offering."""

import asyncio
import contextlib
import json
import os
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
from tests.unit.test_configuration_review import change
from tests.unit.test_configuration_review_reader import api_data, arguments, certificate_material

from ai_support import configuration_review as policy
from ai_support.configuration_review_reader import read_configuration_review
from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network


@contextlib.contextmanager
def fixture(tmp_path, provider="gitlab", mode="valid"):
    """One server/thread; credentials and key bytes never leave protected runtime memory/files."""
    folder = tmp_path / "owned-tls"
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
    data, calls, stop = api_data(provider), [], threading.Event()
    args = arguments(ca, provider)
    expected_header = (
        ("PRIVATE-TOKEN", args["reader_credential"].decode())
        if provider == "gitlab"
        else ("Authorization", "Bearer " + args["reader_credential"].decode())
    )

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *ignored):
            pass

        def do_GET(self):
            parsed = urlsplit(self.path)
            calls.append(
                {
                    "method": "GET",
                    "path": parsed.path,
                    "authenticated": self.headers.get(expected_header[0]) == expected_header[1],
                    "version": self.headers.get("X-GitHub-Api-Version"),
                }
            )
            try:
                if mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/must-not-follow")
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    return
                self.send_response(500 if mode == "error" else 200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Connection", "close")
                if mode == "compressed":
                    self.send_header("Content-Encoding", "gzip")
                if mode in {"trickle", "oversized", "error"}:
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    if mode == "trickle":
                        for _ in range(100):
                            if stop.wait(0.1):
                                break
                            self.wfile.write(b"1\r\n \r\n")
                            self.wfile.flush()
                    else:
                        for _ in range(32):
                            if stop.is_set():
                                break
                            self.wfile.write(b"10000\r\n" + b" " * 65536 + b"\r\n")
                            self.wfile.flush()
                    return
                content = canonical_json(data[parsed.path])
                query = parse_qs(parsed.query)
                if "page" in query and provider == "gitlab":
                    self.send_header("X-Page", query["page"][0])
                    self.send_header("X-Per-Page", "100")
                    self.send_header("X-Next-Page", "")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
                pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
    endpoint = f"https://127.0.0.1:{server.server_address[1]}" + (
        "/api/v4" if provider == "gitlab" else ""
    )
    change(args, "raw_service_binding", lambda value: value.update(endpoint=endpoint))
    thread.start()
    try:
        yield args, calls
    finally:
        stop.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        assert not thread.is_alive(), "owned TLS thread did not stop"
        assert server.fileno() == -1 and not folder.exists(), "owned TLS resources remain"


@pytest.mark.parametrize("provider", ["gitlab", "github"])
def test_actual_https_two_passes_explicit_trust_and_no_ambient_proxy(
    tmp_path, monkeypatch, provider
):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "absent-ca"))
    monkeypatch.setenv("SSLKEYLOGFILE", str(tmp_path / "forbidden-keylog"))
    with fixture(tmp_path, provider) as (args, calls):
        result = asyncio.run(read_configuration_review(**args))
        assert len(calls) == (16 if provider == "gitlab" else 18)
        assert all(row["authenticated"] for row in calls)
        assert all(row["method"] == "GET" for row in calls)
        if provider == "github":
            assert {row["version"] for row in calls} == {"2026-03-10"}
        assert args["reader_credential"] not in result.observation_bytes
        assert result.qualified_for_runtime is False
        assert json.loads(result.policy_bytes)["policy"]["provider"] == provider
    assert not (tmp_path / "forbidden-keylog").exists()


@pytest.mark.parametrize("case", ["untrusted", "hostname"])
def test_actual_https_trust_failure_sends_no_authorized_http(tmp_path, case):
    with fixture(tmp_path) as (args, calls):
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
            asyncio.run(read_configuration_review(**args))
        assert calls == []


@pytest.mark.parametrize("mode", ["redirect", "error", "compressed", "oversized", "trickle"])
def test_actual_https_bounded_failures_never_retry(tmp_path, mode):
    with fixture(tmp_path, mode=mode) as (args, calls):
        change(args, "raw_repository_binding", lambda value: value.update(max_operation_seconds=1))
        started = time.monotonic()
        with pytest.raises(policy.ReviewError) as failure:
            asyncio.run(read_configuration_review(**args))
        elapsed = time.monotonic() - started
        assert len(calls) == 1
        assert elapsed < 3
        assert str(failure.value) == (
            "deadline_exceeded"
            if mode == "trickle"
            else "input_limit_exceeded"
            if mode == "oversized"
            else "incomplete_read"
        )
