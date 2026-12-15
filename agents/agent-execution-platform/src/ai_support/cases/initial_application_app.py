"""Private mandatory-mTLS initial-Case endpoint with joined request custody."""

from __future__ import annotations

import asyncio
import re
import secrets

from ai_support.contracts import canonical_json
from ai_support.deployment_control.transport import peer_from_scope, private_config

from .initial_application import (
    REQUEST_BYTES,
    InitialApplicationError,
    InitialCaseApplication,
    _cancel,
    _drain,
)

BODY_SECONDS = 5.0
REQUEST_SECONDS = 12.0
PATH = re.compile(r"/internal/v1/cases/([A-Za-z0-9._~-]{1,512})/initial-create/commit")
PROBLEMS = {
    400: "invalid_input",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "invalid_input",
    500: "internal_error",
    503: "dependency_unavailable",
}


async def _response(send, status, body=None):
    correlation = secrets.token_hex(16)
    if body is None:
        code = PROBLEMS[status]
        body = canonical_json(
            {
                "type": "urn:agent-execution-platform:problem:" + code,
                "title": code.replace("_", " ").capitalize(),
                "status": status,
                "code": code,
                "correlation_id": correlation,
            }
        )
        media = b"application/problem+json"
    else:
        media = b"application/json"
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", media),
                (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store"),
                (b"x-correlation-id", correlation.encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _headers(scope):
    result = {}
    for pair in scope.get("headers", []):
        if (
            type(pair) not in (tuple, list)
            or len(pair) != 2
            or type(pair[0]) is not bytes
            or type(pair[1]) is not bytes
        ):
            raise InitialApplicationError(400)
        name, value = pair[0].lower(), pair[1]
        if name in result or any(byte < 32 or byte == 127 for byte in name + value):
            raise InitialApplicationError(400)
        result[name] = value
    if any(
        name in result
        for name in (
            b"authorization",
            b"cookie",
            b"forwarded",
            b"x-client-cert",
            b"x-ssl-client-cert",
            b"x-peer-certificate",
        )
    ) or any(
        name.startswith((b"x-forwarded-", b"x-peer-", b"x-client-certificate", b"ssl-client-"))
        for name in result
    ):
        raise InitialApplicationError(403)
    if set(result) - {
        b"host",
        b"content-type",
        b"content-length",
        b"content-encoding",
        b"connection",
        b"accept",
        b"accept-encoding",
        b"user-agent",
    }:
        # A closed transport header set also refuses alternate proxy certificate
        # conventions. No header is ever a source of peer identity.
        raise InitialApplicationError(400)
    if result.get(b"content-type") != b"application/json" or result.get(
        b"content-encoding"
    ) not in (None, b"identity"):
        raise InitialApplicationError(415)
    length = result.get(b"content-length")
    if (
        length is None
        or not re.fullmatch(b"0|[1-9][0-9]{0,9}", length)
        or b"transfer-encoding" in result
    ):
        raise InitialApplicationError(400)
    if int(length) > REQUEST_BYTES:
        raise InitialApplicationError(413)
    return int(length)


async def _body(receive, length):
    raw = bytearray()
    async with asyncio.timeout(BODY_SECONDS):
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                raise asyncio.CancelledError
            if message.get("type") != "http.request" or type(message.get("body", b"")) is not bytes:
                raise InitialApplicationError(400)
            chunk = message.get("body", b"")
            if len(raw) + len(chunk) > REQUEST_BYTES:
                raise InitialApplicationError(413)
            raw.extend(chunk)
            if len(raw) > length or type(message.get("more_body", False)) is not bool:
                raise InitialApplicationError(400)
            if not message.get("more_body", False):
                if len(raw) != length:
                    raise InitialApplicationError(400)
                return bytes(raw)


class InitialCaseASGIApplication:
    """Protected startup creates the concrete owner; no control callbacks accepted."""

    def __init__(
        self, *, bindings_file, service_binding_file, connection_file, deployment_id, environment_id
    ):
        self._owner = InitialCaseApplication(
            bindings_file=bindings_file,
            service_binding_file=service_binding_file,
            connection_file=connection_file,
            deployment_id=deployment_id,
            environment_id=environment_id,
        )

    async def open(self):
        await self._owner.open()

    async def close(self):
        await self._owner.close()

    def private_config(self, *, host, port, certificate_file, key_file, ca_file):
        return private_config(
            self,
            host=host,
            port=port,
            certificate_file=certificate_file,
            key_file=key_file,
            ca_file=ca_file,
        )

    async def __call__(self, scope, receive, send):
        owner = disconnected = None
        try:
            if scope.get("type") != "http" or scope.get("scheme") != "https":
                raise InitialApplicationError(401)
            try:
                peer_from_scope(scope)
            except (ValueError, TypeError):
                raise InitialApplicationError(401) from None
            path = scope.get("path")
            if (
                type(path) is not str
                or not PATH.fullmatch(path)
                or scope.get("raw_path") != path.encode("ascii")
                or scope.get("query_string", b"")
            ):
                raise InitialApplicationError(404)
            if scope.get("method") != "POST":
                raise InitialApplicationError(405)
            length = _headers(scope)
            raw = await _body(receive, length)
            case_id = PATH.fullmatch(path).group(1)
            owner = asyncio.create_task(
                self._owner.commit(scope=scope, case_id=case_id, request_bytes=raw)
            )
            disconnected = asyncio.create_task(receive())
            done, _ = await asyncio.wait(
                {owner, disconnected}, timeout=REQUEST_SECONDS, return_when=asyncio.FIRST_COMPLETED
            )
            if disconnected in done:
                _cancel(owner)
                await _drain(owner)
                return
            if owner not in done:
                _cancel(owner)
                await _drain(owner)
                raise InitialApplicationError(503)
            return await _response(send, 200, owner.result())
        except asyncio.CancelledError:
            if owner is not None:
                _cancel(owner)
                await _drain(owner)
            raise
        except InitialApplicationError as error:
            return await _response(send, error.status)
        except TimeoutError:
            return await _response(send, 400)
        except Exception:
            return await _response(send, 500)
        finally:
            for task in (owner, disconnected):
                if task is not None:
                    _cancel(task)
                    await _drain(task)
