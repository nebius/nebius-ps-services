"""One private mTLS handoff of an already admitted model-probe operation."""

from __future__ import annotations

import asyncio
import os
import re
import ssl
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control.inputs import leaf, protected_read

EXECUTE_PATH = "/internal/v1/model-qualification/execute"
SELECTOR_BYTES = 8192
OPERATION_BYTES = 65536
REQUEST_SECONDS = 30.0
_SELECTORS = frozenset({"tenant_id", "application_project_id", "operation_id"})


class QualificationRelayError(ValueError):
    """The handoff is unavailable or uncertain; no operation state is inferred."""

    def __init__(self):
        super().__init__("Model qualification handoff unavailable")


def decode_selector(raw: bytes) -> dict[str, str]:
    try:
        if type(raw) is not bytes:
            raise ValueError
        value = strict_json(raw, max_bytes=SELECTOR_BYTES)
        if type(value) is not dict or set(value) != _SELECTORS:
            raise ValueError
        for identity in value.values():
            if (
                type(identity) is not str
                or not 1 <= len(identity) <= 512
                or any(ord(char) < 32 or ord(char) == 127 for char in identity)
            ):
                raise ValueError
        return value
    except (ValueError, TypeError, UnicodeError):
        raise QualificationRelayError() from None


def encode_selector(*, tenant_id, application_project_id, operation_id) -> bytes:
    try:
        raw = canonical_json(
            {
                "tenant_id": tenant_id,
                "application_project_id": application_project_id,
                "operation_id": operation_id,
            }
        )
        decode_selector(raw)
        return raw
    except (ValueError, TypeError, UnicodeError):
        raise QualificationRelayError() from None


def validate_operation(raw: bytes, selector: dict[str, str]) -> bytes:
    """Validate metadata correlation; this does not authenticate or construct Q."""
    try:
        if type(raw) is not bytes:
            raise ValueError
        value = strict_json(raw, max_bytes=OPERATION_BYTES)
        ContractRegistry().validate("ProjectModelOperation", value)
        if (
            value["kind"] != "probe"
            or any(value[name] != selector[name] for name in _SELECTORS)
            or canonical_json(value) != raw
        ):
            raise ValueError
        return raw
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise QualificationRelayError() from None


def _origin(value):
    try:
        if (
            type(value) is not str
            or not 1 <= len(value) <= 2048
            or any(ord(char) <= 32 or ord(char) >= 127 or char == "\\" for char in value)
        ):
            raise ValueError
        parsed = urlsplit(value)
        if (
            not value.startswith("https://")
            or parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
            or "?" in value
            or "#" in value
            or (parsed.port is not None and not 1 <= parsed.port <= 65535)
        ):
            raise ValueError
        return value
    except (ValueError, TypeError):
        raise QualificationRelayError() from None


def _tls(certificate_file, key_file, ca_file):
    try:
        certificate = protected_read(certificate_file, 65536)
        key = protected_read(key_file, 65536)
        ca = protected_read(ca_file, 65536)
        leaf(certificate, pem=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_verify_locations(cadata=ca.decode("ascii"))
        # OpenSSL accepts file paths. Load only the exact protected bytes already
        # read, avoiding a second read of mutable installation paths.
        with tempfile.TemporaryDirectory(prefix="aep-model-relay-") as directory:
            paths = []
            for name, raw in (("client.pem", certificate), ("client.key", key)):
                path = Path(directory) / name
                descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(raw)
                paths.append(path)
            context.load_cert_chain(*paths)
        if context.cert_store_stats()["x509_ca"] < 1 or context.keylog_filename is not None:
            raise ValueError
        return context
    except (OSError, ValueError, TypeError, UnicodeError):
        raise QualificationRelayError() from None


class QualificationRelay:
    """Installed transport identity, not provider authority or operation completion."""

    __slots__ = ("_origin", "_context")

    def __init__(self, *, origin, certificate_file, key_file, ca_file):
        self._origin = _origin(origin)
        self._context = _tls(certificate_file, key_file, ca_file)

    def __repr__(self):
        return "<QualificationRelay private transport>"

    async def execute(self, *, tenant_id, application_project_id, operation_id) -> bytes:
        raw = encode_selector(
            tenant_id=tenant_id,
            application_project_id=application_project_id,
            operation_id=operation_id,
        )
        selector = decode_selector(raw)
        try:
            transport = httpx.AsyncHTTPTransport(verify=self._context, trust_env=False, retries=0)
            async with (
                asyncio.timeout(REQUEST_SECONDS),
                httpx.AsyncClient(
                    transport=transport, trust_env=False, follow_redirects=False
                ) as client,
                client.stream(
                    "POST",
                    self._origin + EXECUTE_PATH,
                    content=raw,
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                        "Accept-Encoding": "identity",
                    },
                    timeout=REQUEST_SECONDS,
                ) as response,
            ):
                if (
                    response.status_code != 200
                    or response.headers.get("Content-Type", "") != "application/json"
                    or response.headers.get("Content-Encoding", "identity") != "identity"
                ):
                    raise QualificationRelayError()
                length = response.headers.get("Content-Length")
                if length is not None and (
                    re.fullmatch(r"[0-9]{1,8}", length) is None or int(length) > OPERATION_BYTES
                ):
                    raise QualificationRelayError()
                body = bytearray()
                async for chunk in response.aiter_raw(chunk_size=8192):
                    if len(body) + len(chunk) > OPERATION_BYTES:
                        raise QualificationRelayError()
                    body.extend(chunk)
                if length is not None and len(body) != int(length):
                    raise QualificationRelayError()
                return validate_operation(bytes(body), selector)
        except (httpx.HTTPError, TimeoutError, OSError, ValueError):
            raise QualificationRelayError() from None
