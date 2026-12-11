"""Actual TLS API with explicitly declared installation fault boundaries.

The callback may instrument an owner, but never creates installation rows or
validation results. Database URL override is only for the owned TLS wire proxy.
"""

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
from ai_support.extensions import installation_runtime


@contextmanager
def installation_http(protocol, monkeypatch, *, configure=lambda _owner: None, database_url=None):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    origin = "https://127.0.0.1:" + str(listener.getsockname()[1])
    settings = json.loads((protocol.directory / "server.json").read_text())["settings"]
    settings["session_secret"] = base64.b64decode(settings["session_secret"])
    settings["public_origin"] = origin
    if database_url is not None:
        settings["database_urls"]["application_db"] = database_url
    original, captured = installation_runtime.ExtensionInstallations, []

    def create(*args, **kwargs):
        owner = original(*args, **kwargs)
        captured.append(owner)
        configure(owner)
        return owner

    server = thread = None
    try:
        with monkeypatch.context() as patch:
            patch.setattr(installation_runtime, "ExtensionInstallations", create)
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
                raise RuntimeError("Installation fault API did not start")
            time.sleep(0.01)
        with httpx.Client(
            base_url=origin,
            verify=protocol.context,
            cookies=protocol.client.cookies,
            timeout=30,
            trust_env=False,
        ) as client:
            yield SimpleNamespace(
                client=client,
                base=protocol.base,
                session=protocol.session,
                tenant=protocol.tenant,
                project=protocol.project,
                owner=captured[0],
                headers=lambda session, key=None: {
                    **protocol.headers(session, key=key),
                    "Origin": origin,
                },
            )
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None and thread.ident is not None:
            thread.join(timeout=15)
            assert not thread.is_alive(), "Installation fault API did not stop"
        listener.close()


def installation_rows(database, protocol, statement, parameters=()):
    """Independent read observation, never product transition setup."""
    with database.connect() as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (protocol.project,))
        return db.execute(statement, parameters).fetchall()


@contextmanager
def blocked_object_get(binding):
    """Owned local HTTP relay pauses the actual SDK child's GET response.

    Headers are forwarded transiently and never logged or persisted. Only the
    selected synthetic local object server is allowed; no provider traffic.
    """
    import http.client
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urlsplit

    target = urlsplit(binding.endpoint_url)
    assert target.scheme == "http" and target.hostname in {"127.0.0.1", "localhost"}
    entered, finish = threading.Event(), threading.Event()

    class Relay(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            entered.set()
            if not finish.wait(20):
                self.send_error(504)
                return
            upstream = http.client.HTTPConnection(target.hostname, target.port, timeout=10)
            try:
                upstream.request("GET", self.path, headers=dict(self.headers))
                response = upstream.getresponse()
                self.send_response(response.status)
                for name, value in response.getheaders():
                    if name.lower() not in {"connection", "transfer-encoding"}:
                        self.send_header(name, value)
                self.end_headers()
                while data := response.read(65536):
                    self.wfile.write(data)
            finally:
                upstream.close()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    server.daemon_threads = False
    thread = threading.Thread(target=server.serve_forever, daemon=False)
    thread.start()
    try:
        yield SimpleNamespace(
            entered=entered, finish=finish, endpoint="http://127.0.0.1:" + str(server.server_port)
        )
    finally:
        finish.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        assert not thread.is_alive()
