"""Owned TLS API for explicitly declared extension adapter/clock fault trials."""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import httpx
import uvicorn

from ai_support.api import create_app
from ai_support.extensions import upload_runtime


@contextmanager
def controlled_http(protocol, monkeypatch, storage):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    origin = "https://127.0.0.1:" + str(listener.getsockname()[1])
    settings = json.loads((protocol.directory / "server.json").read_text())["settings"]
    settings["session_secret"] = base64.b64decode(settings["session_secret"])
    settings["public_origin"] = origin
    original = upload_runtime.configure

    def configure(value, domain, public_origin):
        runtime = original(value, domain, public_origin)
        runtime.storage.close()
        runtime.storage = storage
        return runtime

    server = thread = None
    try:
        with monkeypatch.context() as patch:
            patch.setattr(upload_runtime, "configure", configure)
            app = create_app(settings, cancel_event=threading.Event())
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                access_log=False,
                log_config=None,
                log_level="critical",
                ssl_certfile=str(protocol.directory / "tls.pem"),
                ssl_keyfile=str(protocol.directory / "tls-key.pem"),
            )
        )
        thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=False)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            if not thread.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError("Controlled extension API did not start")
            time.sleep(0.01)
        with httpx.Client(
            base_url=origin,
            verify=protocol.context,
            cookies=protocol.client.cookies,
            timeout=15,
            trust_env=False,
        ) as client:
            yield SimpleNamespace(
                client=client,
                base=protocol.base,
                session=protocol.session,
                tenant=protocol.tenant,
                project=protocol.project,
                headers=lambda session, key=None: {
                    **protocol.headers(session, key=key),
                    "Origin": origin,
                },
            )
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None and thread.ident is not None:
            thread.join(timeout=10)
            assert not thread.is_alive(), "Controlled extension API did not stop"
        listener.close()
        storage.close()
