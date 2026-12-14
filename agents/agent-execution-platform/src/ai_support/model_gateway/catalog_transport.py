"""Fixed bounded catalog observation; the protected claim owner supplies authority.

This private leaf performs no admission, custody lookup, promotion or inference.
It consumes a transient material handle and returns only sanitized observations.
"""

from __future__ import annotations

import asyncio
import re
import ssl
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import h11

from ai_support.contracts import strict_json
from ai_support.model_connections.credential_custody import ModelMaterial

HEADER_BYTES = 16_384
BODY_BYTES = 2_097_152
MODEL_COUNT = 1_000
_MODEL_ID = re.compile(r"[A-Za-z0-9_./:+-]{1,256}\Z", re.ASCII)
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]+=*\Z", re.ASCII)


def _endpoint(value):
    try:
        if (
            type(value) is not str
            or not 1 <= len(value) <= 2048
            or any(ord(char) <= 32 or ord(char) >= 127 or char in "\\%?#" for char in value)
        ):
            raise ValueError
        parsed = urlsplit(value)
        if (
            not value.startswith("https://")
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path != "/v1/models"
            or parsed.query
            or parsed.fragment
            or parsed.port is not None
            and not 1 <= parsed.port <= 65535
        ):
            raise ValueError
        host = parsed.hostname
        authority = f"[{host}]" if ":" in host else host
        if parsed.port is not None:
            authority += f":{parsed.port}"
        if parsed.netloc != authority:
            raise ValueError
        return parsed
    except (TypeError, ValueError, UnicodeError):
        raise ValueError("Invalid catalog destination") from None


@dataclass(frozen=True, repr=False)
class CatalogTransportPolicy:
    """Detached protected inputs, not a grant or evidence of configuration review."""

    endpoint: str
    provider_project_id: str
    ca_pem: bytes
    deadline_seconds: int
    max_response_bytes: int
    max_models: int

    def __post_init__(self):
        _endpoint(self.endpoint)
        if type(self.provider_project_id) is not str or not re.fullmatch(
            r"[A-Za-z0-9._:-]{1,512}", self.provider_project_id, re.ASCII
        ):
            raise ValueError("Invalid catalog provider project")
        for value, ceiling in (
            (self.deadline_seconds, 30),
            (self.max_response_bytes, BODY_BYTES),
            (self.max_models, MODEL_COUNT),
        ):
            if type(value) is not int or not 1 <= value <= ceiling:
                raise ValueError("Invalid catalog limits")
        if type(self.ca_pem) is not bytes or not 0 < len(self.ca_pem) <= 1_048_576:
            raise ValueError("Invalid catalog trust")
        _tls(self.ca_pem)


def _tls(raw):
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_verify_locations(cadata=raw.decode("ascii"))
        if context.cert_store_stats()["x509_ca"] < 1 or context.keylog_filename is not None:
            raise ValueError
        return context
    except (ValueError, OSError, UnicodeError):
        raise ValueError("Invalid catalog trust") from None


@dataclass(frozen=True)
class CatalogObservation:
    outcome: str
    attempted_sends: int
    http_status: int | None
    model_ids: tuple[str, ...] = ()

    def record(self):
        return {
            "outcome": self.outcome,
            "attempted_sends": self.attempted_sends,
            "http_status": self.http_status,
            "model_ids": list(self.model_ids),
            "credential_access": "unverified",
            "identity_and_billing": "unverified",
            "runtime_qualification": "required",
            "credential_promotion": "not_performed",
        }


def _models(raw, material, limit):
    # A malicious response must not turn the supplied key into public metadata.
    if material.encode("ascii") in raw:
        raise ValueError
    value = strict_json(raw, max_bytes=BODY_BYTES)
    if type(value) is not dict or value.get("object") != "list" or set(value) != {"object", "data"}:
        raise ValueError
    rows = value["data"]
    if type(rows) is not list or len(rows) > limit:
        raise ValueError
    models = set()
    for row in rows:
        if (
            type(row) is not dict
            or row.get("object") != "model"
            or type(row.get("id")) is not str
            or not _MODEL_ID.fullmatch(row["id"])
            or material in row["id"]
            or row["id"] in models
        ):
            raise ValueError
        # Other provider metadata is deliberately neither trusted nor retained.
        models.add(row["id"])
    return tuple(sorted(models))


async def _response(reader, protocol, max_bytes):
    response, body = None, bytearray()
    while True:
        event = protocol.next_event()
        if event is h11.NEED_DATA:
            protocol.receive_data(await reader.read(4096))
        elif isinstance(event, h11.Response):
            if response is not None:
                raise ValueError
            response = event
            headers = list(event.headers)
            if sum(len(k) + len(v) + 4 for k, v in headers) > HEADER_BYTES:
                raise ValueError
            names = [name for name, _ in headers]
            if len(set(names)) != len(names):
                raise ValueError
            fields = dict(headers)
            if (
                fields.get(b"content-encoding", b"identity") != b"identity"
                or fields.get(b"content-type", b"").split(b";", 1)[0].strip() != b"application/json"
                or b"content-length" in fields
                and int(fields[b"content-length"]) > max_bytes
            ):
                raise ValueError
        elif isinstance(event, h11.Data):
            if response is None or len(body) + len(event.data) > max_bytes:
                raise ValueError
            body.extend(event.data)
        elif isinstance(event, h11.EndOfMessage):
            if response is None or event.headers:
                raise ValueError
            return response.status_code, bytes(body)
        else:
            # Informational responses, upgrades and premature EOF are not this profile.
            raise ValueError


async def _close(writer):
    if writer is None:
        return
    writer.close()
    try:
        async with asyncio.timeout(1):
            await writer.wait_closed()
    except (OSError, TimeoutError):
        writer.transport.abort()


async def _finish_close(writer):
    """Retain the actual bounded close across repeated caller cancellation."""
    task = asyncio.create_task(_close(writer))
    interrupted = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            interrupted = True
    task.result()
    if interrupted:
        raise asyncio.CancelledError


async def observe_catalog(policy: CatalogTransportPolicy, material: ModelMaterial):
    """Consume material for one request. Caller must hold a committed one-send claim.

    Cancellation propagates after local transport cleanup. Neither socket close
    nor a returned observation proves remote quiescence or authorization.
    """
    writer, key, request = None, None, None
    sent, status = 0, None
    loop, deadline = asyncio.get_running_loop(), None
    try:
        if type(policy) is not CatalogTransportPolicy or type(material) is not ModelMaterial:
            raise ValueError
        deadline = loop.time() + policy.deadline_seconds
        target = _endpoint(policy.endpoint)
        key = material.api_key
        if not _BEARER.fullmatch(key):
            raise ValueError
        context = _tls(policy.ca_pem)
        protocol = h11.Connection(h11.CLIENT, max_incomplete_event_size=HEADER_BYTES)
        request = protocol.send(
            h11.Request(
                method=b"GET",
                target=(
                    "/v1/models?" + urlencode({"ai_project_id": policy.provider_project_id})
                ).encode("ascii"),
                headers=[
                    (b"host", target.netloc.encode("ascii")),
                    (b"authorization", b"Bearer " + key.encode("ascii")),
                    (b"accept", b"application/json"),
                    (b"accept-encoding", b"identity"),
                    (b"connection", b"close"),
                ],
            )
        ) + protocol.send(h11.EndOfMessage())
        async with asyncio.timeout_at(deadline):
            reader, writer = await asyncio.open_connection(
                target.hostname,
                target.port or 443,
                ssl=context,
                server_hostname=target.hostname,
                ssl_handshake_timeout=policy.deadline_seconds,
                ssl_shutdown_timeout=1,
                limit=HEADER_BYTES,
            )
            sent = 1  # A partial write has an uncertain outcome.
            writer.write(request)
            request = None
            await writer.drain()
            status, raw = await _response(reader, protocol, policy.max_response_bytes)
            if status != 200:
                result = CatalogObservation("http_rejected", sent, status)
            else:
                ids = _models(raw, key, policy.max_models)
                result = CatalogObservation("observed", sent, status, ids)
    except (ValueError, TypeError, OSError, TimeoutError, RecursionError, h11.ProtocolError):
        result = CatalogObservation("unknown" if sent else "not_sent", sent, status)
    finally:
        key, request = None, None
        if type(material) is ModelMaterial:
            material.release()
        await _finish_close(writer)
    # Async deadlines cannot interrupt synchronous parsing. Cleanup also counts
    # against the original observation deadline; it never renews that allowance.
    if deadline is not None and loop.time() >= deadline:
        return CatalogObservation("unknown" if sent else "not_sent", sent, status)
    return result
