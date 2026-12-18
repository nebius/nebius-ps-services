"""Real canonical process, HTTPS and database lifespan; login success is not claimed."""

import asyncio
import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest
from psycopg.conninfo import make_conninfo
from tests.fixtures.foundation import DatabaseFixture, docker
from tests.unit.test_api_startup import ROOT, protected, startup_files

from ai_support import api_startup as startup

pytestmark = pytest.mark.local_network


def evidence(name, value):
    destination = os.environ.get("AEP_API_STARTUP_EVIDENCE")
    if destination:
        (Path(destination) / (name + ".json")).write_text(json.dumps(value, indent=2) + "\n")


@pytest.fixture(scope="module")
def database():
    fixture = DatabaseFixture()
    identity = {"owner": fixture.owner}
    try:
        fixture.__enter__()
        identity.update(container=fixture.container_id, volumes=list(fixture.volume_ids))
        evidence("database-allocated", identity)
        yield fixture
    finally:
        fixture.close()
        remaining = docker(
            "container",
            "ls",
            "--all",
            "--filter",
            "label=aep.foundation.owner=" + fixture.owner,
            "--format",
            "{{.ID}}",
        ).stdout.strip()
        assert not remaining
        assert all(
            not docker(
                "volume", "ls", "--filter", "name=^" + volume + "$", "--format", "{{.Name}}"
            ).stdout.strip()
            for volume in identity.get("volumes", [])
        )
        evidence("database-cleanup", {**identity, "independently_absent": True})


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def prepare(tmp_path, database, port):
    application_name = "api-startup-" + uuid.uuid4().hex
    connection = make_conninfo(
        database.runtime_urls["application_db"], application_name=application_name
    )
    path, config, settings = startup_files(
        tmp_path, binding=database.bindings["application"], connection=connection, port=port
    )
    if contracts := os.environ.get("AEP_API_STARTUP_CONTRACTS"):
        settings["contracts_dir"] = contracts
        protected(Path(config["settings_file"]), settings)
    return path, config, application_name


def launch(path):
    python = os.environ.get("AEP_API_STARTUP_PYTHON", sys.executable)
    command = [python]
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
    if os.environ.get("AEP_API_STARTUP_PYTHON"):
        command.append("-I")
    else:
        env["PYTHONPATH"] = str(ROOT / "src")
    command.extend(["-B", "-m", "ai_support.api", "--config", str(path)])
    return subprocess.Popen(
        command, cwd=path.parent, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )


def runtime_connections(database, application_name):
    return database.observe(
        "SELECT usename, datname FROM pg_stat_activity WHERE application_name=%s",
        (application_name,),
    )


def joined(process):
    if process.poll() is None:
        process.send_signal(signal.SIGTERM)
    try:
        return process.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate(timeout=5)
        pytest.fail("Owned API failed bounded graceful shutdown")


def assert_absent(port, database, application_name):
    assert runtime_connections(database, application_name) == []
    with socket.socket() as probe:
        probe.settimeout(1)
        assert probe.connect_ex(("127.0.0.1", port)) != 0


@pytest.mark.parametrize("shutdown", ["term", "interrupt", "repeated"])
def test_real_https_runtime_identity_and_joined_shutdown(tmp_path, database, shutdown):
    port = unused_port()
    path, config, application_name = prepare(tmp_path, database, port)
    context = ssl.create_default_context(cafile=config["tls"]["certificate_file"])
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    process = launch(path)
    completed = False
    try:
        with httpx.Client(
            base_url=f"https://127.0.0.1:{port}", verify=context, trust_env=False, timeout=2
        ) as client:
            deadline = time.monotonic() + 20
            while True:
                assert process.poll() is None, "Canonical API exited before HTTPS readiness"
                try:
                    response = client.get("/v1/session")
                    break
                except httpx.TransportError:
                    assert time.monotonic() < deadline, "Canonical API did not become ready"
                    time.sleep(0.05)
            assert response.status_code == 401
            assert response.json()["code"] == "unauthenticated"
            assert "server" not in response.headers
            # A real route refusal is an independent negative check, not login proof.
            login = client.get(
                "/auth/login", params={"tenant": "absent", "connection_id": "absent"}
            )
            assert login.status_code == 400
            assert not client.cookies
            connections = runtime_connections(database, application_name)
            assert connections and all(
                row == (database.bindings["application"]["runtime_role"], "application_db")
                for row in connections
            )
            # Disconnect an incomplete real HTTPS body; then retain another active
            # connection during shutdown to exercise server-owned connection cleanup.
            with context.wrap_socket(
                socket.create_connection(("127.0.0.1", port)), server_hostname="127.0.0.1"
            ) as disconnected:
                disconnected.sendall(
                    b"POST /auth/logout HTTP/1.1\r\nHost: localhost\r\nContent-Length: 100\r\n\r\nx"
                )
            with context.wrap_socket(
                socket.create_connection(("127.0.0.1", port)), server_hostname="127.0.0.1"
            ) as active:
                active.settimeout(15)
                active.sendall(b"GET /v1/session HTTP/1.1\r\nHost: localhost\r\n")
                shutdown_started = time.monotonic()
                process.send_signal(signal.SIGTERM if shutdown == "term" else signal.SIGINT)
                if shutdown == "repeated":
                    process.send_signal(signal.SIGINT)
                    process.send_signal(signal.SIGTERM)
                stdout, stderr = joined(process)
                assert active.recv(4096) == b""
                shutdown_seconds = time.monotonic() - shutdown_started
                assert shutdown_seconds < 15
            assert process.returncode == 0
            assert stdout == b""
            assert stderr == b"API shutdown deadline reached.\n"
            completed = True
    finally:
        stdout, stderr = joined(process)
        evidence(
            "process-" + shutdown,
            {
                "pid": process.pid,
                "returncode": process.returncode,
                "stdout_bytes": len(stdout),
                "stderr": stderr.decode(),
                "completed": completed,
                "shutdown_seconds": shutdown_seconds if completed else None,
                "installed": bool(os.environ.get("AEP_API_STARTUP_PYTHON")),
            },
        )
        assert_absent(port, database, application_name)


@pytest.mark.parametrize("failure", ["tls", "occupied-port"])
def test_real_initialization_failure_closes_runtime_pool(tmp_path, database, failure):
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        port = occupied.getsockname()[1] if failure == "occupied-port" else unused_port()
        path, config, application_name = prepare(tmp_path, database, port)
        if failure == "tls":
            protected(Path(config["tls"]["key_file"]), b"invalid fixture key")
        process = launch(path)
        try:
            stdout, stderr = process.communicate(timeout=20)
            assert process.returncode == 1
            assert stdout == b""
            assert stderr in (
                b"API startup rejected.\n",
                b"API runtime error.\nAPI startup rejected.\n",
            )
        finally:
            joined(process)
            assert runtime_connections(database, application_name) == []
        # The failing API does not close the independently owned listener.
        assert occupied.fileno() >= 0
    assert_absent(port, database, application_name)


@pytest.mark.parametrize("exit_kind", ["cancel", "repeated-cancel", "main-loop-error"])
def test_real_server_fault_exit_joins_before_pool_close(tmp_path, database, monkeypatch, exit_kind):
    """Declared source fault injection; no login or canonical installed credit."""
    if os.environ.get("AEP_API_STARTUP_PYTHON"):
        pytest.skip("Fault injection is a separate source lifecycle check")
    port = unused_port()
    path, config, application_name = prepare(tmp_path, database, port)
    context = ssl.create_default_context(cafile=config["tls"]["certificate_file"])
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    original_loop = startup._Server.main_loop

    async def scenario():
        entered, fail = asyncio.Event(), asyncio.Event()
        servers = []

        async def observed_loop(server):
            servers.append(server)
            entered.set()
            if exit_kind == "main-loop-error":
                await fail.wait()
                raise RuntimeError("declared main-loop failure")
            await original_loop(server)

        monkeypatch.setattr(startup._Server, "main_loop", observed_loop)
        task = asyncio.create_task(startup.serve(str(path), cancel_event=threading.Event()))
        try:
            await asyncio.wait_for(entered.wait(), 15)
            async with httpx.AsyncClient(verify=context, trust_env=False, timeout=3) as client:
                response = await client.get(f"https://127.0.0.1:{port}/v1/session")
                assert response.status_code == 401
            assert runtime_connections(database, application_name)
            if exit_kind == "main-loop-error":
                fail.set()
                expected = RuntimeError
            else:
                task.cancel("declared cancellation")
                expected = asyncio.CancelledError
                if exit_kind == "repeated-cancel":
                    for _ in range(3):
                        await asyncio.sleep(0)
                        task.cancel("repeated cancellation")
            with pytest.raises(expected, match="declared"):
                async with asyncio.timeout(15):
                    await task
            (server,) = servers
            assert server._shutdown_task.done()
            assert not server.server_state.connections
            assert all(request.done() for request in server.server_state.tasks)
            assert all(not listener.is_serving() for listener in server.servers)
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    try:
        asyncio.run(scenario())
    finally:
        assert_absent(port, database, application_name)
