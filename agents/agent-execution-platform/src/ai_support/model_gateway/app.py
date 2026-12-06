"""Fixed private ASGI routes for the existing protected control listener.

Mount only with deployment_control.transport.private_config and a protected
GatewayControl. This application is deliberately absent from the public API.
"""

from __future__ import annotations

import asyncio
import re

from ai_support.contracts import canonical_json
from ai_support.deployment_control.transport import peer_from_scope

from .catalog_contracts import MAX_CATALOG_COMMAND_BYTES, catalog_command
from .catalog_control import handle_catalog
from .contracts import MAX_COMMAND_BYTES, command, require
from .loads import handle_load
from .registry import GatewayControl

_ROOT = "/internal/v1/model-gateway"


async def _owned_call(function, *arguments):
    coroutine = asyncio.to_thread(function, *arguments)
    try:
        task = asyncio.create_task(coroutine)
    except BaseException:
        coroutine.close()
        raise
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            if not task.done():
                raise
            break
    if cancelled:
        # The checked SQL owner is bounded. Join it even if the request disconnects;
        # a lost response is reconciled by the exact saved command, never replayed.
        if not task.cancelled():
            task.exception()
        raise asyncio.CancelledError
    return task.result()


class GatewayApplication:
    def __init__(self, control):
        require(type(control) is GatewayControl)
        self._control = control

    async def __call__(self, scope, receive, send):
        status, payload = 403, b""
        try:
            require(scope.get("type") == "http" and scope.get("scheme") == "https")
            peer_from_scope(scope)  # No body, header, query or synthetic actor fallback.
            require(scope.get("method") == "POST" and not scope.get("query_string", b""))
            path = scope.get("path", "")
            require(type(path) is str and scope.get("raw_path") == path.encode("ascii"))
            load_id = None
            catalog = False
            if path == _ROOT + "/boot":
                action = "boot"
            elif path == _ROOT + "/loads/prepare":
                action = "prepare"
            elif path in {
                _ROOT + "/catalog/" + name
                for name in ("discover", "claim", "dispatch", "complete", "status")
            }:
                catalog, action = True, path.rsplit("/", 1)[1]
            else:
                match = re.fullmatch(
                    re.escape(_ROOT)
                    + r"/loads/([A-Za-z0-9][A-Za-z0-9_.:-]{0,127})/(acknowledge|status|inputs)",
                    path,
                )
                require(match is not None)
                load_id, action = match.groups()
            chunks = []
            size = 0
            async with asyncio.timeout(5):
                while True:
                    event = await receive()
                    if event.get("type") == "http.disconnect":
                        return
                    require(
                        event.get("type") == "http.request"
                        and type(event.get("body", b"")) is bytes
                    )
                    chunk = event.get("body", b"")
                    size += len(chunk)
                    require(size <= (MAX_CATALOG_COMMAND_BYTES if catalog else MAX_COMMAND_BYTES))
                    chunks.append(chunk)
                    if not event.get("more_body", False):
                        break
            raw = b"".join(chunks)
            parsed = (
                catalog_command(action, raw, self._control._domain.registry)
                if catalog
                else command(action, raw)
            )
            if load_id is not None:
                require(parsed.record["load_id"] == load_id)
            if catalog:
                result = await _owned_call(handle_catalog, self._control, action, scope, raw)
            elif action == "boot":
                result = await _owned_call(self._control.boot, scope, raw)
            else:
                result = await _owned_call(handle_load, self._control, action, scope, raw)
            payload = result if type(result) is bytes else canonical_json(result)
            require(len(payload) <= 32 * 1024 * 1024)
            status = 200
        except (ValueError, TypeError, KeyError, OverflowError, TimeoutError, UnicodeError):
            # Content-free refusal; no SQL/credential/original document reaches the wire.
            payload = b""
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": payload})
