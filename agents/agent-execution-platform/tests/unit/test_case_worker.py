"""Pending worker decisions and bounded probes without network access."""

import asyncio
import builtins
import os
import time

import pytest

from ai_support import case_worker as worker


def response(path="/readyz", method="GET", query=b""):
    messages = []

    async def send(message):
        messages.append(message)

    async def receive():
        pytest.fail("Health app must not consume request content")

    asyncio.run(
        worker.application(
            {"type": "http", "path": path, "method": method, "query_string": query}, receive, send
        )
    )
    return messages


@pytest.mark.parametrize(
    "path,method,query,status,body",
    [
        ("/livez", "GET", b"", 200, b"alive\n"),
        ("/readyz", "GET", b"", 503, b"credential_pending\n"),
        ("/", "GET", b"", 404, b"not_found\n"),
        ("/livez/", "GET", b"", 404, b"not_found\n"),
        ("/livez", "GET", b"ready=true", 404, b"not_found\n"),
        ("/readyz", "POST", b"", 405, b"method_not_allowed\n"),
        ("/livez", "HEAD", b"", 405, b"method_not_allowed\n"),
    ],
)
def test_closed_health_surface(path, method, query, status, body):
    start, content = response(path, method, query)
    assert start["status"] == status
    assert content == {"type": "http.response.body", "body": body}
    headers = dict(start["headers"])
    assert headers[b"content-length"] == str(len(body)).encode()
    assert headers[b"cache-control"] == b"no-store"
    assert headers[b"connection"] == b"close"


def test_ready_never_reads_credential_files_or_environment(monkeypatch, tmp_path):
    certificate = tmp_path / "chain.pem"
    certificate.write_text("public certificate fixture")
    monkeypatch.setenv("AEP_WORKER_CERTIFICATE", str(certificate))
    monkeypatch.setenv("AEP_WORKER_READY", "true")
    before = certificate.read_bytes()

    def denied(*args, **kwargs):
        pytest.fail("Pending health must not read custody or Settings")

    with monkeypatch.context() as isolated:
        isolated.setattr(builtins, "open", denied)
        isolated.setattr(os, "open", denied)
        for _ in range(3):
            assert response()[0]["status"] == 503
    assert certificate.read_bytes() == before


@pytest.mark.parametrize("kind", ["websocket", "lifespan"])
def test_non_http_scope_is_refused(kind):
    with pytest.raises(RuntimeError, match="^Unsupported worker health scope$"):
        asyncio.run(worker.application({"type": kind}, None, None))


class Writer:
    def __init__(self):
        self.sent = []
        self.closed = False

    def write(self, value):
        self.sent.append(value)

    async def drain(self):
        pass

    def close(self):
        self.closed = True


def exchange(monkeypatch, raw, action="live", *, eof=True):
    writer = Writer()

    async def connect(host, port, **kwargs):
        assert (host, port, kwargs) == ("127.0.0.1", 8791, {"limit": 1024})
        reader = asyncio.StreamReader(limit=1024)
        reader.feed_data(raw)
        if eof:
            reader.feed_eof()
        return reader, writer

    monkeypatch.setattr(asyncio, "open_connection", connect)
    return writer, lambda: worker.main([action])


@pytest.mark.parametrize(
    "action,status,body,expected",
    [
        ("live", b"200 OK", b"alive\n", 0),
        ("live", b"200 OK", b"credential_pending\n", 1),
        ("live", b"503 Unavailable", b"alive\n", 1),
        ("ready", b"503 Unavailable", b"credential_pending\n", 1),
        ("ready", b"200 OK", b"alive\n", 1),
        ("ready", b"200 OK", b"ready\n", 1),
    ],
)
def test_probe_interprets_exact_response_and_never_admits_ready(
    monkeypatch, action, status, body, expected
):
    raw = (
        b"HTTP/1.1 "
        + status
        + b"\r\nContent-Length: "
        + str(len(body)).encode()
        + b"\r\n\r\n"
        + body
    )
    writer, invoke = exchange(monkeypatch, raw, action)
    assert invoke() == expected
    assert writer.closed
    path = b"/livez" if action == "live" else b"/readyz"
    assert writer.sent == [
        b"GET " + path + b" HTTP/1.1\r\nHost: 127.0.0.1:8791\r\nConnection: close\r\n\r\n"
    ]


@pytest.mark.parametrize(
    "raw",
    [
        b"HTTP/1.0 200 OK\r\nContent-Length: 6\r\n\r\nalive\n",
        b"HTTP/1.1 302 Redirect\r\nContent-Length: 6\r\n\r\nalive\n",
        b"HTTP/1.1 200 OK\r\n\r\nalive\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\ncontent-length: 6\r\n\r\nalive\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: +6\r\n\r\nalive\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 65\r\n\r\n" + b"x" * 65,
        b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\nTransfer-Encoding: chunked\r\n\r\nalive\n",
        b"HTTP/1.1 200 OK\r\nBad-Header\r\n\r\nalive\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nalive",
        b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nalive\nextra",
        b"HTTP/1.1 200 OK\r\nX: " + b"x" * 1024 + b"\r\n\r\n",
        b"unterminated",
    ],
)
def test_malformed_or_unbounded_probe_fails_closed_and_closes(monkeypatch, raw, capsys):
    writer, invoke = exchange(monkeypatch, raw)
    assert invoke() == 1
    assert writer.closed
    assert capsys.readouterr().err == "Worker health unavailable.\n"


def test_probe_total_deadline_covers_body_and_eof(monkeypatch):
    writer, invoke = exchange(
        monkeypatch, b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nalive\n", eof=False
    )
    start = time.monotonic()
    assert invoke() == 1
    assert 0.9 <= time.monotonic() - start < 3
    assert writer.closed


def test_connection_failure_is_safe(monkeypatch, capsys):
    async def refused(*args, **kwargs):
        raise OSError("private diagnostic should not escape")

    monkeypatch.setattr(asyncio, "open_connection", refused)
    assert worker.main(["live"]) == 1
    assert capsys.readouterr().err == "Worker health unavailable.\n"


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["start"],
        ["--help"],
        ["run", "--port", "8000"],
        ["live", "http://foreign.invalid"],
        ["ready", "run"],
    ],
)
def test_command_grammar_refuses_overrides_before_io(monkeypatch, args, capsys):
    monkeypatch.setattr(worker, "run", lambda: pytest.fail("Unexpected server"))
    monkeypatch.setattr(asyncio, "run", lambda *_: pytest.fail("Unexpected probe"))
    assert worker.main(args) == 1
    assert capsys.readouterr().err == "Worker command rejected.\n"


def test_run_uses_locked_single_process_configuration_despite_ambient_overrides(monkeypatch):
    import uvicorn

    monkeypatch.setenv("WEB_CONCURRENCY", "42")
    monkeypatch.setenv("UVICORN_HOST", "0.0.0.0")
    monkeypatch.setenv("UVICORN_PORT", "80")
    seen = []

    class Server:
        def __init__(self, config):
            seen.append(config)

        def run(self):
            pass

    monkeypatch.setattr(uvicorn, "Server", Server)
    assert worker.main(["run"]) == 0
    config = seen[0]
    assert config.app is worker.application
    assert (config.host, config.port, config.workers) == ("127.0.0.1", 8791, 1)
    assert config.timeout_graceful_shutdown == 5
    assert config.lifespan == "off" and config.ws == "none"
    assert config.proxy_headers is False and config.access_log is False
    assert config.reload is False


def test_run_failure_reports_no_exception_details(monkeypatch, capsys):
    def fail():
        raise OSError("sensitive environment detail")

    monkeypatch.setattr(worker, "run", fail)
    assert worker.main(["run"]) == 1
    assert capsys.readouterr().err == "Worker health unavailable.\n"


@pytest.mark.parametrize("fault", ["terminate", "kill", "wait"])
def test_native_fixture_retains_child_and_log_until_reaped(monkeypatch, tmp_path, fault):
    import importlib.util
    import subprocess
    import sys
    from pathlib import Path
    from types import SimpleNamespace

    path = Path(__file__).parents[1] / "integration/test_case_worker_process.py"
    spec = importlib.util.spec_from_file_location("pending_worker_fixture", path)
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    retained = []

    class Child:
        dead = False
        waits = 0

        def poll(self):
            return -9 if self.dead else None

        def terminate(self):
            if fault == "terminate":
                raise OSError("inert terminate failure")

        def kill(self):
            if fault == "kill":
                raise OSError("inert kill failure")
            if fault != "wait":
                self.dead = True

        def wait(self, timeout):
            self.waits += 1
            if not self.dead:
                raise subprocess.TimeoutExpired("inert", timeout)
            return -9

    child = Child()

    def popen(*args, **kwargs):
        retained.append(kwargs["stdout"])
        return child

    def pause(seconds):
        assert seconds == 1
        assert not retained[0].closed, "Live child lost its log custody"
        child.dead = True  # External exact-owner recovery, no product action.

    monkeypatch.setattr(
        native, "subprocess", SimpleNamespace(Popen=popen, TimeoutExpired=subprocess.TimeoutExpired)
    )
    monkeypatch.setattr(native, "time", SimpleNamespace(monotonic=time.monotonic, sleep=pause))
    monkeypatch.setattr(
        native, "case_worker", SimpleNamespace(__file__=str(Path(sys.prefix) / "fake.py"))
    )
    monkeypatch.setattr(native, "get", lambda path: (200, b"alive\n"))
    fixture = native.process.__wrapped__(tmp_path)
    next(fixture)
    with pytest.raises(RuntimeError, match="^Worker cleanup required recovery$"):
        fixture.close()
    assert child.poll() is not None, "Fixture unwound with an owned child still live"
    assert retained[0].closed


@pytest.mark.parametrize("already_exited", [False, True])
def test_native_fixture_normal_cleanup_needs_no_recovery(already_exited):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).parents[1] / "integration/test_case_worker_process.py"
    spec = importlib.util.spec_from_file_location("pending_worker_normal_fixture", path)
    native = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    calls = []

    class Child:
        dead = already_exited

        def poll(self):
            return 0 if self.dead else None

        def terminate(self):
            calls.append("terminate")

        def wait(self, timeout):
            calls.append(("wait", timeout))
            self.dead = True
            return 0

        def kill(self):
            pytest.fail("Normal cleanup must not force-stop")

    native.stop_worker(Child())
    assert calls == ([] if already_exited else ["terminate", ("wait", 7)])
