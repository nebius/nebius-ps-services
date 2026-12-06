"""Real isolated-module worker process; requires an installed or explicitly staged package."""

import http.client
import os
import signal
import socket
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

import pytest

from ai_support import case_worker

pytestmark = pytest.mark.local_network


def command(action):
    return [sys.executable, "-I", "-B", "-m", "ai_support.case_worker", action]


def get(path):
    connection = http.client.HTTPConnection("127.0.0.1", 8791, timeout=1)
    try:
        connection.request("GET", path)
        reply = connection.getresponse()
        return reply.status, reply.read(65)
    finally:
        connection.close()


def stop_worker(child):
    failure = None
    try:
        if child.poll() is None:
            try:
                child.terminate()
                child.wait(timeout=7)
            except BaseException as error:
                failure = error
                with suppress(BaseException):
                    child.kill()
                    child.wait(timeout=2)
    finally:
        # Cleanup errors or cancellation cannot discard a live handle/log.
        # The external exact owner may recover it; monitoring remains active.
        while True:
            try:
                if child.poll() is not None:
                    break
            except BaseException:
                pass
            with suppress(BaseException):
                time.sleep(1)
    if failure is not None:
        raise RuntimeError("Worker cleanup required recovery") from failure


@pytest.fixture
def process(tmp_path):
    # -I must resolve the same real package inside this private interpreter,
    # not a test-time PYTHONPATH or checkout fallback.
    assert Path(case_worker.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
    environment = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path),
        "PYTHONDONTWRITEBYTECODE": "1",
        "AEP_WORKER_READY": "true",
        "UVICORN_HOST": "0.0.0.0",
        "UVICORN_PORT": "8000",
        "WEB_CONCURRENCY": "4",
    }
    certificate = tmp_path / "chain.pem"
    certificate.write_bytes(b"public certificate fixture\n")
    environment["AEP_WORKER_CERTIFICATE"] = str(certificate)
    with (tmp_path / "worker.log").open("wb") as log:
        child = subprocess.Popen(
            command("run"), cwd=tmp_path, env=environment, stdout=log, stderr=log
        )
        try:
            deadline = time.monotonic() + 10
            while True:
                assert child.poll() is None, "Worker exited before local liveness"
                try:
                    if get("/livez") == (200, b"alive\n"):
                        break
                except (OSError, http.client.HTTPException):
                    pass
                assert time.monotonic() < deadline, "Worker liveness deadline"
                time.sleep(0.02)
            assert child.poll() is None
            yield child, environment, tmp_path
        finally:
            stop_worker(child)
            with socket.socket() as remaining:
                remaining.settimeout(1)
                assert remaining.connect_ex(("127.0.0.1", 8791)) != 0, "Worker listener remains"


def test_actual_module_health_and_fixed_probe_actions(process):
    child, environment, directory = process
    assert get("/livez") == (200, b"alive\n")
    assert get("/readyz") == (503, b"credential_pending\n")
    assert get("/unknown") == (404, b"not_found\n")
    for action, expected in (("live", 0), ("ready", 1)):
        probe = subprocess.run(
            command(action), cwd=directory, env=environment, capture_output=True, timeout=3
        )
        assert probe.returncode == expected
        assert probe.stdout == probe.stderr == b""
    assert child.poll() is None


def test_actual_process_ignores_ambient_certificate_and_readiness_overrides(process):
    child, environment, directory = process
    certificate = directory / "chain.pem"
    before = certificate.read_bytes()
    for _ in range(3):
        assert get("/readyz") == (503, b"credential_pending\n")
    rejected = subprocess.run(
        [*command("run"), "--port", "8000"],
        cwd=directory,
        env=environment,
        capture_output=True,
        timeout=3,
    )
    assert rejected.returncode == 1 and rejected.stdout == b""
    assert rejected.stderr == b"Worker command rejected.\n"
    assert certificate.read_bytes() == before
    assert child.poll() is None


def test_actual_process_sigterm_closes_incomplete_connection_within_grace(process):
    child, _, _ = process
    with socket.create_connection(("127.0.0.1", 8791), timeout=1) as connection:
        connection.sendall(b"GET /livez HTTP/1.1\r\n")
        started = time.monotonic()
        child.send_signal(signal.SIGTERM)
        assert child.wait(timeout=7) in (-signal.SIGTERM, 128 + signal.SIGTERM)
        assert time.monotonic() - started < 7
        # An incomplete request may close with FIN or RST.
        with suppress(ConnectionResetError):
            assert connection.recv(1) == b""
