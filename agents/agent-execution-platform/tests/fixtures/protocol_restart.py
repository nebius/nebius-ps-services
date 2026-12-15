"""Restart one owned fixture process on its original TLS listener and database."""

import json
import os
import signal
import socket
import subprocess
import time
from urllib.parse import urlsplit

import httpx


def restart_and_get(protocol, fixture, location, *, observe=None):
    """Retain all settings and the verified product import mode across restart."""
    primary = protocol.directory / "product-module-origins.json"
    original = primary.read_bytes()
    cookies = protocol.client.cookies
    protocol.client.close()
    protocol.client = None
    old_pid = protocol.server.pid
    if observe is not None:
        observe("restart-old-api", pid=old_pid, directory=str(protocol.directory))
    os.killpg(protocol.server.pid, signal.SIGTERM)
    assert protocol.server.wait(timeout=10) in (0, -signal.SIGTERM)
    protocol.server = None
    if observe is not None:
        observe("restarted-api-old-absent", pid=old_pid)
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", urlsplit(protocol.origin).port))
        listener.listen()
        path = protocol.directory / "restart.json"
        config = json.loads((protocol.directory / "server.json").read_text())
        config["listener_fd"] = listener.fileno()
        fixture.protected_file(path, json.dumps(config).encode())
        command, environment = fixture.protocol_process(path)
        protocol.server = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(listener.fileno(),),
            start_new_session=True,
            env=environment,
        )
    if observe is not None:
        observe("restarted-api", pid=protocol.server.pid, directory=str(protocol.directory))
    protocol.client = httpx.Client(
        base_url=protocol.origin,
        verify=protocol.context,
        cookies=cookies,
        trust_env=False,
        timeout=10,
    )
    deadline = time.monotonic() + 10
    while True:
        assert protocol.server.poll() is None
        try:
            response = protocol.client.get(location)
            break
        except httpx.TransportError:
            assert time.monotonic() < deadline
            time.sleep(0.01)
    first = json.loads(original)
    restarted = json.loads(
        (protocol.directory / (path.name + ".observations") / primary.name).read_bytes()
    )
    assert primary.read_bytes() == original
    assert first["mode"] == restarted["mode"]
    assert first["python_prefix"] == restarted["python_prefix"]
    assert first["modules"]["ai_support.api"] == restarted["modules"]["ai_support.api"]
    return response
