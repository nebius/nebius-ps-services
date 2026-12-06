"""Fixed private qualification endpoint; its actual owner outlives request cancellation."""

from __future__ import annotations

import asyncio
import threading
from contextlib import suppress

from ai_support.model_configurations.qualification_relay import (
    EXECUTE_PATH,
    REQUEST_SECONDS,
    SELECTOR_BYTES,
    decode_selector,
    validate_operation,
)

from .transport import peer_from_scope

BODY_SECONDS = 5.0


def _checked_control(control):
    # The protected composition is a required concrete owner, never a callback
    # or a public-API stand-in. Startup mounting belongs to the protected app.
    from .configuration_model_control import ModelQualificationControl

    if type(control) is not ModelQualificationControl:
        raise ValueError("Protected model qualification owner required")
    return control


async def _body(receive):
    raw = bytearray()
    async with asyncio.timeout(BODY_SECONDS):
        while True:
            message = await receive()
            if message.get("type") != "http.request" or type(message.get("body", b"")) is not bytes:
                raise ValueError("Invalid qualification request")
            chunk = message.get("body", b"")
            if len(raw) + len(chunk) > SELECTOR_BYTES:
                raise ValueError("Invalid qualification request")
            raw.extend(chunk)
            if not message.get("more_body", False):
                return bytes(raw)


async def _disconnected(receive):
    # Once the entire bounded request has arrived, any subsequent message or
    # receive failure closes this handoff; no additional request input is used.
    await receive()


async def _join_owner(task, cancelled):
    interrupted = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled.set()
            interrupted = True
        except Exception:
            break
    if interrupted:
        raise asyncio.CancelledError
    return task.result()


async def _response(send, status, body=b""):
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"cache-control", b"no-store"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class QualificationApplication:
    """Mount only behind transport.private_config in the protected application."""

    __slots__ = ("_control",)

    def __init__(self, control):
        self._control = _checked_control(control)

    async def __call__(self, scope, receive, send):
        if (
            scope.get("type") != "http"
            or scope.get("scheme") != "https"
            or scope.get("path") != EXECUTE_PATH
            or scope.get("raw_path", EXECUTE_PATH.encode()) != EXECUTE_PATH.encode()
            or scope.get("query_string", b"") != b""
        ):
            return await _response(send, 404)
        if scope.get("method") != "POST":
            return await _response(send, 405)
        try:
            peer_from_scope(scope)
        except ValueError:
            return await _response(send, 403)
        try:
            headers = scope.get("headers", [])
            content_types = [value for name, value in headers if name.lower() == b"content-type"]
            encodings = [value for name, value in headers if name.lower() == b"content-encoding"]
            if content_types != [b"application/json"] or encodings not in ([], [b"identity"]):
                raise ValueError("Invalid qualification request")
            raw = await _body(receive)
            selector = decode_selector(raw)
        except (ValueError, TypeError, TimeoutError):
            return await _response(send, 400)

        cancelled = threading.Event()
        execution = _checked_control(self._control).execute(scope, raw, cancelled)
        try:
            owner = asyncio.create_task(execution)
        except BaseException:
            execution.close()
            raise
        disconnected = None
        try:
            observation = _disconnected(receive)
            try:
                disconnected = asyncio.create_task(observation)
            except BaseException:
                observation.close()
                raise
            done, _ = await asyncio.wait(
                {owner, disconnected}, timeout=REQUEST_SECONDS, return_when=asyncio.FIRST_COMPLETED
            )
            if owner not in done or disconnected in done:
                cancelled.set()
                await _join_owner(owner, cancelled)
                if disconnected in done:
                    return
                return await _response(send, 503)
            result = validate_operation(owner.result(), selector)
            return await _response(send, 200, result)
        except asyncio.CancelledError:
            cancelled.set()
            with suppress(Exception, asyncio.CancelledError):
                await _join_owner(owner, cancelled)
            raise
        except Exception:
            cancelled.set()
            if not owner.done():
                with suppress(Exception, asyncio.CancelledError):
                    await _join_owner(owner, cancelled)
            return await _response(send, 503)
        finally:
            cancelled.set()
            try:
                if not owner.done():
                    with suppress(Exception, asyncio.CancelledError):
                        await _join_owner(owner, cancelled)
            finally:
                if disconnected is not None:
                    disconnected.cancel()
                    while not disconnected.done():
                        with suppress(Exception, asyncio.CancelledError):
                            await asyncio.shield(disconnected)
                    if not disconnected.cancelled():
                        disconnected.exception()
