"""Closed protected startup for the existing public API and its real lifespan."""

from __future__ import annotations

import asyncio
import ipaddress
import logging.config
import os
import signal
import stat
import sys
import tempfile
import threading
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

import uvicorn

from ai_support._protected_key import check_cancelled
from ai_support.api import Settings, create_app
from ai_support.contracts import strict_json
from ai_support.db.binding import validate_binding, validate_connection

_ERROR = "API startup rejected."
_SETTINGS_BYTES = 1024 * 1024


class _Formatter(logging.Formatter):
    def format(self, record):
        if (
            record.name == "uvicorn.error"
            and record.msg == "Cancel %s running task(s), timeout graceful shutdown exceeded"
        ):
            return "API shutdown deadline reached."
        return "API runtime error."


_LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"fixed": {"()": _Formatter}},
    "handlers": {
        "stderr": {
            "class": "logging.StreamHandler",
            "formatter": "fixed",
            "stream": "ext://sys.stderr",
        }
    },
    "root": {"level": "ERROR", "handlers": ["stderr"]},
    "loggers": {
        "uvicorn": {"handlers": [], "propagate": True, "level": "ERROR"},
        "uvicorn.error": {"handlers": [], "propagate": True, "level": "ERROR"},
        "uvicorn.access": {"handlers": [], "propagate": False},
    },
}


class StartupError(ValueError):
    """Fixed diagnostic; protected input contents never appear in errors."""


def _require(value):
    if not value:
        raise StartupError(_ERROR)


def _path(value):
    _require(type(value) is str and 0 < len(value) <= 4096 and "\0" not in value)
    _require(
        value.startswith("/") and all(part not in ("", ".", "..") for part in value.split("/")[1:])
    )
    return Path(value)


def _identity(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_uid,
        info.st_gid,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _protected(info, limit):
    _require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.geteuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077
        and 0 < info.st_size <= limit
    )


@dataclass(frozen=True, slots=True, repr=False)
class _Original:
    path: Path
    limit: int
    identity: tuple[int, ...]
    raw: bytes

    def recheck(self):
        _require(_read(str(self.path), self.limit) == self)


def _read(value, limit):
    """Open every path component without following links; bind bytes and identity."""
    path = _path(value)
    parent = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parts[1:-1]:
            next_parent = os.open(
                component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
            )
            os.close(parent)
            parent = next_parent
        initial = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        _protected(initial, limit)
        descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            before = os.fstat(descriptor)
            _protected(before, limit)
            _require(_identity(initial) == _identity(before))
            raw = bytearray()
            while len(raw) <= limit:
                chunk = os.read(descriptor, limit + 1 - len(raw))
                if not chunk:
                    break
                raw.extend(chunk)
            after = os.fstat(descriptor)
            bound = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            _protected(after, limit)
            _protected(bound, limit)
            _require(
                _identity(before) == _identity(after) == _identity(bound)
                and len(raw) == before.st_size
            )
            return _Original(path, limit, _identity(before), bytes(raw))
        finally:
            os.close(descriptor)
    finally:
        os.close(parent)


@dataclass(frozen=True, slots=True, repr=False)
class Startup:
    settings: dict
    host: str
    port: int
    certificate: bytes
    key: bytes
    originals: tuple[_Original, ...]

    def recheck(self):
        for original in self.originals:
            original.recheck()


def load_startup(path: str) -> Startup:
    """Load references only; no authenticated producer claim or alternate app."""
    try:
        originals = []

        def read(value, limit):
            original = _read(value, limit)
            originals.append(original)
            return original.raw

        value = strict_json(read(path, 8192), max_bytes=8192)
        _require(
            type(value) is dict
            and set(value)
            == {
                "schema_version",
                "settings_file",
                "runtime_connection_file",
                "session_secret_file",
                "listen",
                "tls",
            }
        )
        _require(type(value["schema_version"]) is int and value["schema_version"] == 1)
        listen, tls = value["listen"], value["tls"]
        _require(type(listen) is dict and set(listen) == {"host", "port"})
        _require(
            type(listen["host"]) is str
            and str(ipaddress.ip_address(listen["host"])) == listen["host"]
        )
        _require(type(listen["port"]) is int and 1 <= listen["port"] <= 65535)
        _require(type(tls) is dict and set(tls) == {"certificate_file", "key_file"})
        certificate = read(tls["certificate_file"], 65536)
        key = read(tls["key_file"], 16384)
        settings = strict_json(
            read(value["settings_file"], _SETTINGS_BYTES), max_bytes=_SETTINGS_BYTES
        )
        _require(
            type(settings) is dict
            and not {
                "database_urls",
                "session_secret",
                "model_qualification_relay",
            }
            & set(settings)
        )
        connection = read(value["runtime_connection_file"], 16384).decode("utf-8")
        secret = read(value["session_secret_file"], 32)
        _require(len(secret) == 32)
        settings = Settings.model_validate(
            {
                **settings,
                "database_urls": {"application_db": connection},
                "session_secret": secret,
            }
        ).model_dump()
        _require(settings["database_binding"].get("database_name") == "application_db")
        binding = validate_binding(settings["database_binding"])
        validate_connection(binding, connection, "runtime")
        # Original prerequisite owners still parse these inputs. Pin their custody
        # here too, so missing or changed references fail before the listener opens.
        runtime = settings["kubernetes_runtime"]
        read(runtime["ca_file"], 65536)
        read(runtime["token_file"], 16384)
        read(settings["recovery_generation_file"], 65536)
        result = Startup(
            settings,
            listen["host"],
            listen["port"],
            certificate,
            key,
            tuple(originals),
        )
        result.recheck()
        return result
    except (OSError, ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        raise StartupError(_ERROR) from None


class _Server(uvicorn.Server):
    def __init__(self, config, cancel_event):
        super().__init__(config)
        self.cancel_event = cancel_event
        self.servers = []
        self._startup_task = None
        self._shutdown_task = None

    async def serve(self, sockets=None):
        original = None
        try:
            await super().serve(sockets=sockets)
        except BaseException as exc:
            original = exc
        try:
            await self.shutdown(sockets=sockets)
        except BaseException as cleanup_error:
            if original is not None:
                raise original from cleanup_error
            raise
        if original is not None:
            raise original

    def handle_exit(self, _sig, _frame):
        # Repeated signals request the same joined shutdown; never skip lifespan.
        self.should_exit = True
        asyncio.get_running_loop().call_soon_threadsafe(self.cancel_event.set)

    async def startup(self, sockets=None):
        if self.cancel_event.is_set():
            self.should_exit = True
            return
        # create_server can be cancelled after binding but before returning its
        # listener. Keep that handoff alive until it records the owned listener.
        self._startup_task = asyncio.create_task(self._startup_owned(sockets))
        cancellation = None
        while not self._startup_task.done():
            try:
                await asyncio.shield(self._startup_task)
            except asyncio.CancelledError as exc:
                self.cancel_event.set()
                if cancellation is None:
                    cancellation = exc
        outcome = self._startup_task.result()
        if cancellation is not None:
            raise cancellation from outcome
        if outcome is not None:
            raise outcome
        if self.cancel_event.is_set():
            self.should_exit = True

    async def _startup_owned(self, sockets):
        try:
            check_cancelled(self.cancel_event)
            await super().startup(sockets=sockets)
        except BaseException as exc:
            # SystemExit must return to the serving owner rather than escape a
            # background task and stop the event loop before owned cleanup.
            return exc
        return None

    async def shutdown(self, sockets=None):
        if self._shutdown_task is None:
            self.cancel_event.set()
            self.should_exit = True
            self._shutdown_task = asyncio.create_task(self._shutdown_owned(sockets))
        cancellation = None
        while not self._shutdown_task.done():
            try:
                await asyncio.shield(self._shutdown_task)
            except asyncio.CancelledError as exc:
                if cancellation is None:
                    cancellation = exc
            except BaseException:
                break
        try:
            self._shutdown_task.result()
        except BaseException as cleanup_error:
            if cancellation is not None:
                raise cancellation from cleanup_error
            raise
        if cancellation is not None:
            raise cancellation

    async def _shutdown_owned(self, sockets):
        try:
            await super().shutdown(sockets=sockets)
        finally:
            # Uvicorn's deadline cancels requests but does not join finalizers.
            # Abort only this server's remaining transports (including peers that
            # never finish TLS close), then join before the real pool is closed.
            for connection in tuple(self.server_state.connections):
                connection.transport.abort()
            tasks = tuple(self.server_state.tasks)
            for task in tasks:
                if not task.done() and not task.cancelling():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for server in self.servers:
                server.close()
                await server.wait_closed()
            _require(
                not self.server_state.connections
                and all(task.done() for task in self.server_state.tasks)
            )


@contextmanager
def _tls_descriptors(startup):
    """Anonymous private copies bind OpenSSL to validated bytes, not input paths."""
    with ExitStack() as owned:
        paths = []
        for raw in (startup.certificate, startup.key):
            stream = owned.enter_context(tempfile.TemporaryFile(mode="w+b"))
            info = os.fstat(stream.fileno())
            _require(
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.geteuid()
                and info.st_nlink == 0
                and not info.st_mode & 0o077
            )
            stream.write(raw)
            stream.flush()
            stream.seek(0)
            _require(os.fstat(stream.fileno()).st_size == len(raw))
            paths.append("/dev/fd/" + str(stream.fileno()))
        yield paths


async def serve(path: str, *, cancel_event: threading.Event) -> None:
    check_cancelled(cancel_event)
    startup = load_startup(path)
    app = create_app(startup.settings, cancel_event=cancel_event)
    # Own the existing factory lifespan explicitly, including TLS/bind failures.
    # Uvicorn's lifespan is off to avoid invoking that same owner a second time.
    async with app.router.lifespan_context(app):
        with _tls_descriptors(startup) as (certificate, key):
            config = uvicorn.Config(
                app,
                host=startup.host,
                port=startup.port,
                ssl_certfile=certificate,
                ssl_keyfile=key,
                loop="asyncio",
                http="h11",
                ws="none",
                interface="asgi3",
                lifespan="off",
                proxy_headers=False,
                access_log=False,
                server_header=False,
                workers=1,
                limit_concurrency=32,
                backlog=32,
                timeout_keep_alive=5,
                timeout_graceful_shutdown=10,
                log_config=_LOGGING,
            )
            config.load()
        startup.recheck()
        check_cancelled(cancel_event)
        server = _Server(config, cancel_event)
        await server.serve()
        _require(server.started or cancel_event.is_set())


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--help"]:
        print("Usage: python -I -B -m ai_support.api --config /absolute/startup.json")
        return 0
    if len(args) != 2 or args[0] != "--config":
        print(_ERROR, file=sys.stderr)
        return 2
    cancel_event = threading.Event()
    previous = {}
    loop = None
    requested = False

    def stop(_number, _frame):
        nonlocal requested
        requested = True
        if loop is not None:
            loop.call_soon_threadsafe(cancel_event.set)

    async def run():
        nonlocal loop
        loop = asyncio.get_running_loop()
        try:
            if requested:
                cancel_event.set()
            await serve(args[1], cancel_event=cancel_event)
        finally:
            loop = None

    try:
        logging.config.dictConfig(_LOGGING)
        for number in (signal.SIGINT, signal.SIGTERM):
            previous[number] = signal.signal(number, stop)
        asyncio.run(run())
        return 0
    except (Exception, SystemExit):
        print(_ERROR, file=sys.stderr)
        return 1
    finally:
        cancel_event.set()
        for number, handler in previous.items():
            signal.signal(number, handler)
