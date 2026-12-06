"""Continuing Case-worker prerequisite: alive, credential-pending, never polling."""

from __future__ import annotations

import asyncio
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from uvicorn._types import ASGIReceiveCallable, ASGISendCallable, Scope

HOST = "127.0.0.1"
PORT = 8791
PROBE_SECONDS = 1.0
SHUTDOWN_SECONDS = 5
_MAX_HEADERS = 1024
_MAX_BODY = 64
_LIVE = b"alive\n"
_PENDING = b"credential_pending\n"


async def application(scope: Scope, receive: ASGIReceiveCallable, send: ASGISendCallable) -> None:
    """Serve fixed health responses without reading configuration or credentials."""
    if scope["type"] != "http":
        raise RuntimeError("Unsupported worker health scope")
    if scope["method"] != "GET":
        status, body = 405, b"method_not_allowed\n"
    elif scope.get("query_string", b"") or scope["path"] not in {"/livez", "/readyz"}:
        status, body = 404, b"not_found\n"
    elif scope["path"] == "/livez":
        status, body = 200, _LIVE
    else:
        status, body = 503, _PENDING
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"text/plain; charset=utf-8"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


async def _response(action: str) -> tuple[int, bytes]:
    reader, writer = await asyncio.open_connection(HOST, PORT, limit=_MAX_HEADERS)
    try:
        path = "/livez" if action == "live" else "/readyz"
        writer.write(
            f"GET {path} HTTP/1.1\r\nHost: {HOST}:{PORT}\r\nConnection: close\r\n\r\n".encode(
                "ascii"
            )
        )
        await writer.drain()
        raw = await reader.readuntil(b"\r\n\r\n")
        if len(raw) > _MAX_HEADERS:
            raise ValueError("Worker probe headers")
        lines = raw[:-4].split(b"\r\n")
        version, status, _reason = lines[0].split(b" ", 2)
        if version != b"HTTP/1.1" or status not in {b"200", b"503"}:
            raise ValueError("Worker probe status")
        headers = {}
        for line in lines[1:]:
            name, value = line.split(b":", 1)
            name = name.lower()
            if name in headers:
                raise ValueError("Worker probe duplicate header")
            headers[name] = value.strip()
        if b"transfer-encoding" in headers:
            raise ValueError("Worker probe framing")
        size = headers.get(b"content-length", b"")
        if not size.isdigit() or not 0 < int(size) <= _MAX_BODY:
            raise ValueError("Worker probe body")
        body = await reader.readexactly(int(size))
        if await reader.read(1):
            raise ValueError("Worker probe trailing body")
        return int(status), body
    finally:
        writer.close()


async def _probe(action: str) -> bool:
    status, body = await asyncio.wait_for(_response(action), timeout=PROBE_SECONDS)
    # This process has no admitted state. Even a foreign 200 response cannot
    # turn its readiness probe into an authorization or readiness success.
    return action == "live" and status == 200 and body == _LIVE


def run() -> None:
    """Run one loopback process with a finite graceful-shutdown deadline."""
    import uvicorn

    config = uvicorn.Config(
        application,
        host=HOST,
        port=PORT,
        workers=1,
        loop="asyncio",
        http="h11",
        ws="none",
        lifespan="off",
        interface="asgi3",
        proxy_headers=False,
        access_log=False,
        log_config=None,
        log_level="critical",
        server_header=False,
        date_header=False,
        timeout_keep_alive=1,
        timeout_graceful_shutdown=SHUTDOWN_SECONDS,
        limit_concurrency=16,
        backlog=16,
        h11_max_incomplete_event_size=2048,
    )
    uvicorn.Server(config).run()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in {"run", "live", "ready"}:
        print("Worker command rejected.", file=sys.stderr)
        return 1
    try:
        if args[0] == "run":
            run()
            return 0
        return 0 if asyncio.run(_probe(args[0])) else 1
    except (
        OSError,
        ValueError,
        RuntimeError,
        asyncio.IncompleteReadError,
        asyncio.LimitOverrunError,
    ):
        print("Worker health unavailable.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
