"""Closed startup inputs and original-custody controls."""

import asyncio
import hashlib
import json
import logging
import os
import signal
import ssl
import subprocess
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.fixtures.foundation import DatabaseFixture
from tests.unit.test_configuration_review_reader import certificate_material

from ai_support import api_startup as startup

ROOT = Path(__file__).resolve().parents[2]


def protected(path, value):
    path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
    path.chmod(0o600)
    return str(path)


def startup_files(directory, *, binding=None, connection=None, port=8443):
    directory = directory.resolve()
    certificate, key = certificate_material()
    binding = binding or DatabaseFixture().domain_binding("application_db", "api_fixture")
    config = {
        "schema_version": 1,
        "settings_file": str(directory / "settings.json"),
        "runtime_connection_file": protected(
            directory / "runtime",
            (connection or "dbname=application_db user=api_fixture_runtime").encode(),
        ),
        "session_secret_file": protected(directory / "session", os.urandom(32)),
        "listen": {"host": "127.0.0.1", "port": port},
        "tls": {
            "certificate_file": protected(directory / "certificate.pem", certificate),
            "key_file": protected(directory / "key.pem", key),
        },
    }
    settings = {
        "deployment_id": "api-startup-fixture",
        "public_origin": f"https://127.0.0.1:{port}",
        "contracts_dir": str(ROOT / "docs/contracts"),
        "database_binding": binding,
        "kubernetes_runtime": {
            "api_origin": "https://127.0.0.1:1",
            "namespace": "fixture",
            "ca_file": protected(directory / "kube-ca.pem", certificate),
            "token_file": protected(directory / "token", os.urandom(32).hex().encode()),
        },
        "recovery_generation_file": protected(
            directory / "recovery.json", {"recovery_generation": "fixture-generation"}
        ),
    }
    protected(directory / "settings.json", settings)
    return Path(protected(directory / "startup.json", config)), config, settings


@pytest.fixture
def originals(tmp_path):
    return startup_files(tmp_path)


def test_original_runtime_inputs_and_identity(originals):
    path, config, _ = originals
    loaded = startup.load_startup(str(path))
    assert loaded.settings["session_secret"] == Path(config["session_secret_file"]).read_bytes()
    assert loaded.settings["model_qualification_relay"] is None
    assert (loaded.host, loaded.port) == ("127.0.0.1", 8443)
    assert len(loaded.originals) == 9
    assert "session_secret" not in repr(loaded)
    loaded.recheck()


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "extra",
        "inline",
        "app",
        "command",
        "middleware",
        "uvicorn",
        "bool-version",
        "float-version",
        "hostname",
        "zero-port",
        "bool-port",
        "float-port",
        "tls-extra",
        "relative",
        "dotdot",
        "duplicate",
    ],
)
def test_closed_startup_shape(originals, fault):
    path, config, _ = originals
    if fault == "missing":
        del config["tls"]
    elif fault in {"extra", "inline", "app", "command", "middleware", "uvicorn"}:
        config[fault] = "sentinel"
    elif fault.endswith("version"):
        config["schema_version"] = True if fault == "bool-version" else 1.0
    elif fault == "hostname":
        config["listen"]["host"] = "localhost"
    elif fault.endswith("port"):
        config["listen"]["port"] = {"zero-port": 0, "bool-port": True, "float-port": 8443.0}[fault]
    elif fault == "tls-extra":
        config["tls"]["extra"] = "sentinel"
    elif fault == "relative":
        config["settings_file"] = "settings.json"
    elif fault == "dotdot":
        config["settings_file"] = str(path.parent / ".." / path.parent.name / "settings.json")
    protected(path, config)
    if fault == "duplicate":
        path.write_bytes(
            path.read_bytes().replace(
                b'"schema_version": 1', b'"schema_version": 1, "schema_version": 1'
            )
        )
    with pytest.raises(startup.StartupError, match="^API startup rejected[.]$"):
        startup.load_startup(str(path))


@pytest.mark.parametrize(
    "field", ["database_urls", "session_secret", "model_qualification_relay", "arbitrary"]
)
def test_no_inline_or_relay_settings(originals, field):
    path, config, settings = originals
    settings[field] = None
    protected(Path(config["settings_file"]), settings)
    with pytest.raises(startup.StartupError):
        startup.load_startup(str(path))


@pytest.mark.parametrize(
    "connection",
    [
        "dbname=application_db user=api_fixture_migration",
        "dbname=other user=api_fixture_runtime",
        "service=sentinel",
        "dbname=application_db user=api_fixture_runtime options=-csearch_path=public",
    ],
)
def test_runtime_connection_only(originals, connection):
    path, config, _ = originals
    protected(Path(config["runtime_connection_file"]), connection.encode())
    with pytest.raises(startup.StartupError):
        startup.load_startup(str(path))


@pytest.mark.parametrize(
    "fault", ["missing", "permissions", "symlink", "hardlink", "fifo", "oversize", "empty"]
)
def test_protected_file_controls(originals, fault):
    path, config, _ = originals
    secret = Path(config["session_secret_file"])
    if fault == "permissions":
        secret.chmod(0o640)
    elif fault in {"missing", "symlink", "fifo"}:
        secret.unlink()
        if fault == "symlink":
            secret.symlink_to(config["runtime_connection_file"])
        elif fault == "fifo":
            os.mkfifo(secret, 0o600)
    elif fault == "hardlink":
        os.link(secret, secret.with_name("linked"))
    else:
        secret.write_bytes(b"x" * 33 if fault == "oversize" else b"")
    with pytest.raises(startup.StartupError):
        startup.load_startup(str(path))


def test_symlink_ancestor_rejected(originals):
    path, _, _ = originals
    link = path.parent / "linked-parent"
    link.symlink_to(path.parent, target_is_directory=True)
    with pytest.raises(startup.StartupError):
        startup.load_startup(str(link / path.name))


def test_same_bytes_replacement_is_drift(originals):
    path, config, _ = originals
    loaded = startup.load_startup(str(path))
    target = Path(config["session_secret_file"])
    replacement = target.with_name("replacement")
    protected(replacement, target.read_bytes())
    replacement.replace(target)
    with pytest.raises(startup.StartupError):
        loaded.recheck()


def test_read_time_mutation_refused(originals, monkeypatch):
    path, config, _ = originals
    target = Path(config["session_secret_file"])
    inode, original = target.stat().st_ino, os.read

    def mutate(descriptor, size):
        value = original(descriptor, size)
        if os.fstat(descriptor).st_ino == inode:
            target.write_bytes(b"x" * 32)
        return value

    monkeypatch.setattr(os, "read", mutate)
    with pytest.raises(startup.StartupError):
        startup.load_startup(str(path))


@pytest.mark.parametrize("stage", ["factory", "lifespan", "tls", "drift", "server"])
def test_initialization_failures_join_lifespan_before_listen(originals, monkeypatch, stage):
    path, config, _ = originals
    events = []

    @asynccontextmanager
    async def lifespan(_app):
        events.append("open")
        try:
            if stage == "lifespan":
                raise RuntimeError("sentinel")
            yield
        finally:
            events.append("close")

    def factory(_settings, *, cancel_event):
        assert isinstance(cancel_event, threading.Event)
        if stage == "factory":
            raise RuntimeError("sentinel")
        return SimpleNamespace(router=SimpleNamespace(lifespan_context=lifespan))

    class Config:
        def __init__(self, _app, **kwargs):
            assert kwargs["lifespan"] == "off" and kwargs["workers"] == 1
            assert kwargs["proxy_headers"] is False

        def load(self):
            if stage == "tls":
                raise ValueError("sentinel")
            if stage == "drift":
                Path(config["session_secret_file"]).write_bytes(b"x" * 32)

    class Server:
        def __init__(self, _config, _cancel_event):
            pass

        async def serve(self):
            events.append("listen")
            raise RuntimeError("sentinel")

    monkeypatch.setattr(startup, "create_app", factory)
    monkeypatch.setattr(startup.uvicorn, "Config", Config)
    monkeypatch.setattr(startup, "_Server", Server)
    with pytest.raises((RuntimeError, ValueError)):
        asyncio.run(startup.serve(str(path), cancel_event=threading.Event()))
    assert events == (
        []
        if stage == "factory"
        else ["open", "listen", "close"]
        if stage == "server"
        else ["open", "close"]
    )


def test_signals_are_idempotent_and_prelisten_cancellation(monkeypatch):
    async def forbidden(*_args, **_kwargs):
        pytest.fail("cancelled startup attempted to listen")

    monkeypatch.setattr(startup.uvicorn.Server, "startup", forbidden)

    async def scenario():
        event = threading.Event()
        server = startup._Server(startup.uvicorn.Config(lambda *_: None), event)
        for number in [signal.SIGINT, signal.SIGINT, signal.SIGTERM]:
            server.handle_exit(number, None)
        await asyncio.sleep(0)
        assert event.is_set() and server.should_exit and not server.force_exit
        await server.startup()

    asyncio.run(scenario())


def test_runtime_formatter_discards_exception_details():
    try:
        raise ValueError("sentinel")
    except ValueError:
        record = logging.LogRecord(
            "sentinel", logging.ERROR, "sentinel", 1, "sentinel", (), sys.exc_info()
        )
    assert startup._Formatter().format(record) == "API runtime error."


def test_server_joins_cancelled_requests_before_lifespan_close(monkeypatch):
    async def scenario():
        cleaned = asyncio.Event()

        async def request():
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                cleaned.set()

        task = asyncio.create_task(request())
        await asyncio.sleep(0)
        server = startup._Server(startup.uvicorn.Config(lambda *_: None), threading.Event())
        server.servers = []
        server.server_state.tasks.add(task)

        async def shutdown(_server, sockets=None):
            task.cancel()

        monkeypatch.setattr(startup.uvicorn.Server, "shutdown", shutdown)
        try:
            await server.shutdown()
            assert cleaned.is_set(), "Lifespan would close before request cleanup joined"
        finally:
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_deadline_diagnostic_uses_only_fixed_category():
    record = logging.LogRecord(
        "uvicorn.error",
        logging.ERROR,
        "sentinel",
        1,
        "Cancel %s running task(s), timeout graceful shutdown exceeded",
        ("sentinel",),
        None,
    )
    assert startup._Formatter().format(record) == "API shutdown deadline reached."


def test_actual_module_rejects_missing_config(tmp_path):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "ai_support.api", "--config", str(tmp_path / "missing.json")],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        cwd=tmp_path,
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 1
    assert result.stdout == b""
    assert result.stderr == b"API startup rejected.\n"


@pytest.mark.parametrize(
    "exit_kind",
    ["normal", "error", "cancel", "repeated-cancel", "cleanup-error", "error+cleanup-error"],
)
def test_every_serving_exit_joins_before_lifespan(originals, monkeypatch, exit_kind):
    path, _, _ = originals

    async def scenario():
        entered, finish, finalizing, release = (asyncio.Event() for _ in range(4))
        events, servers, workers = [], [], []

        @asynccontextmanager
        async def lifespan(_app):
            events.append("lifespan-open")
            try:
                yield
            finally:
                events.append("lifespan-close")

        class Listener:
            def close(self):
                events.append("listener-close")

            async def wait_closed(self):
                events.append("listener-joined")

        async def request():
            try:
                await asyncio.Event().wait()
            finally:
                finalizing.set()
                await release.wait()
                events.append("request-joined")

        async def begin(server, sockets=None):
            servers.append(server)
            server.servers = [Listener()]
            server.started = True
            worker = asyncio.create_task(request())
            workers.append(worker)
            server.server_state.tasks.add(worker)
            await asyncio.sleep(0)

        async def loop(_server):
            entered.set()
            await finish.wait()
            if exit_kind in {"error", "error+cleanup-error"}:
                raise RuntimeError("original main-loop failure")

        async def shutdown(_server, sockets=None):
            events.append("shutdown")
            workers[0].cancel()
            await asyncio.sleep(0)
            if "cleanup-error" in exit_kind:
                raise RuntimeError("cleanup failed")

        monkeypatch.setattr(
            startup,
            "create_app",
            lambda *_args, **_kwargs: SimpleNamespace(
                router=SimpleNamespace(lifespan_context=lifespan)
            ),
        )
        monkeypatch.setattr(startup.uvicorn.Server, "startup", begin)
        monkeypatch.setattr(startup.uvicorn.Server, "main_loop", loop)
        monkeypatch.setattr(startup.uvicorn.Server, "shutdown", shutdown)
        task = asyncio.create_task(startup.serve(str(path), cancel_event=threading.Event()))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            if "cancel" in exit_kind:
                task.cancel("original cancellation")
            else:
                finish.set()
            for _ in range(30):
                await asyncio.sleep(0)
            assert "lifespan-close" not in events
            assert finalizing.is_set()
            if exit_kind == "repeated-cancel":
                for _ in range(3):
                    task.cancel("later cancellation")
                    await asyncio.sleep(0)
                assert not task.done() and "lifespan-close" not in events
            release.set()
            if "cancel" in exit_kind:
                with pytest.raises(asyncio.CancelledError, match="original cancellation"):
                    await task
            elif exit_kind in {"error", "error+cleanup-error"}:
                with pytest.raises(RuntimeError, match="original main-loop failure"):
                    await task
            elif exit_kind == "cleanup-error":
                with pytest.raises(RuntimeError, match="cleanup failed"):
                    await task
            else:
                await task
            assert events.count("shutdown") == 1
            assert events.index("request-joined") < events.index("lifespan-close")
            assert events.index("listener-joined") < events.index("lifespan-close")
            assert all(worker.done() for worker in workers)
            assert not servers[0].server_state.connections
        finally:
            release.set()
            if not task.done():
                task.cancel()
            for worker in workers:
                if not worker.done() and not finalizing.is_set():
                    worker.cancel()
            await asyncio.gather(task, *workers, return_exceptions=True)

    asyncio.run(scenario())


def test_tls_parent_swap_restore_cannot_replace_validated_identity(originals, monkeypatch):
    path, config, _ = originals
    tls = path.parent / "tls"
    tls.mkdir()
    for field in ("certificate_file", "key_file"):
        config["tls"][field] = protected(tls / field, Path(config["tls"][field]).read_bytes())
    protected(path, config)
    expected = hashlib.sha256(Path(config["tls"]["certificate_file"]).read_bytes()).hexdigest()
    replacement = path.parent / "replacement-tls"
    replacement.mkdir()
    certificate, key = certificate_material()
    protected(replacement / "certificate_file", certificate)
    protected(replacement / "key_file", key)
    backup = path.parent / "original-tls"
    load, chain = startup.uvicorn.Config.load, ssl.SSLContext.load_cert_chain
    loaded = []

    def observe(context, certfile, keyfile=None, password=None):
        # pread observes without advancing a duplicated /dev/fd stream offset.
        with open(certfile, "rb") as observed:
            loaded.append(hashlib.sha256(os.pread(observed.fileno(), 65537, 0)).hexdigest())
        return chain(context, certfile, keyfile, password)

    def swap(configuration):
        tls.rename(backup)
        replacement.rename(tls)
        try:
            load(configuration)
        finally:
            tls.rename(replacement)
            backup.rename(tls)

    @asynccontextmanager
    async def lifespan(_app):
        yield

    class Server:
        started = True

        def __init__(self, *_args):
            pass

        async def serve(self):
            pass

    monkeypatch.setattr(
        startup,
        "create_app",
        lambda *_args, **_kwargs: SimpleNamespace(
            router=SimpleNamespace(lifespan_context=lifespan)
        ),
    )
    monkeypatch.setattr(startup, "_Server", Server)
    monkeypatch.setattr(startup.uvicorn.Config, "load", swap)
    monkeypatch.setattr(ssl.SSLContext, "load_cert_chain", observe)
    asyncio.run(startup.serve(str(path), cancel_event=threading.Event()))
    assert loaded == [expected], "SSL loaded substituted bytes despite original recheck passing"


@pytest.mark.parametrize("failure", [False, True])
def test_anonymous_tls_descriptors_close_after_ssl_load(originals, monkeypatch, failure):
    path, config, _ = originals
    if failure:
        protected(Path(config["tls"]["key_file"]), b"invalid fixture key")
    temporary = startup.tempfile.TemporaryFile
    streams = []

    def observe(*args, **kwargs):
        stream = temporary(*args, **kwargs)
        streams.append(stream)
        info = os.fstat(stream.fileno())
        assert info.st_nlink == 0 and info.st_uid == os.geteuid() and not info.st_mode & 0o077
        return stream

    @asynccontextmanager
    async def lifespan(_app):
        yield

    class Server:
        started = True

        def __init__(self, *_args):
            pass

        async def serve(self):
            assert all(stream.closed for stream in streams)

    monkeypatch.setattr(startup.tempfile, "TemporaryFile", observe)
    monkeypatch.setattr(
        startup,
        "create_app",
        lambda *_args, **_kwargs: SimpleNamespace(
            router=SimpleNamespace(lifespan_context=lifespan)
        ),
    )
    monkeypatch.setattr(startup, "_Server", Server)
    if failure:
        with pytest.raises(ssl.SSLError):
            asyncio.run(startup.serve(str(path), cancel_event=threading.Event()))
    else:
        asyncio.run(startup.serve(str(path), cancel_event=threading.Event()))
    assert len(streams) == 2 and all(stream.closed for stream in streams)


def test_signal_request_does_not_acquire_event_lock(tmp_path):
    code = """
import asyncio, signal, threading
from ai_support import api_startup as s
async def scenario():
    event = threading.Event()
    server = s._Server(s.uvicorn.Config(lambda *_: None), event)
    with event._cond:
        server.handle_exit(signal.SIGINT, None)
    await asyncio.sleep(0)
    assert event.is_set()
asyncio.run(scenario())
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", code],
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        cwd=tmp_path,
        capture_output=True,
        timeout=4,
    )
    assert result.returncode == 0 and result.stdout == b"" and result.stderr == b""


def test_startup_cancellation_retains_listener_handoff(monkeypatch):
    async def scenario():
        entered, release = asyncio.Event(), asyncio.Event()
        retained = []

        async def begin(server, sockets=None):
            entered.set()
            await release.wait()
            server.servers = ["owned-listener"]
            retained.append("listener-recorded")

        monkeypatch.setattr(startup.uvicorn.Server, "startup", begin)
        server = startup._Server(startup.uvicorn.Config(lambda *_: None), threading.Event())
        task = asyncio.create_task(server.startup())
        try:
            await entered.wait()
            task.cancel("startup cancellation")
            for _ in range(3):
                await asyncio.sleep(0)
            assert not task.done(), "Cancelled bind discarded its pending listener handoff"
            release.set()
            with pytest.raises(asyncio.CancelledError, match="startup cancellation"):
                await task
            assert retained == ["listener-recorded"] and server.servers == ["owned-listener"]
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())
