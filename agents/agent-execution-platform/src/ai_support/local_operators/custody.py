"""Local MFA custody borrowing the existing deployment-bound Kubernetes client."""

import asyncio
import base64
import hashlib
import re
from contextlib import asynccontextmanager

import httpx

from ai_support.contracts import canonical_json, strict_json
from ai_support.login_credentials import _service_account_token

from .inputs import FACTOR_BYTES, LocalOperatorError, require, text

_CUSTODY_IO_TIMEOUT = "aep.custody_io_timeout"


class CustodyUnknown(LocalOperatorError):
    """No usable exact-object observation; this never permits another create."""


class Material:
    __slots__ = ("_raw", "uid")

    def __init__(self, raw, uid):
        self._raw = raw
        self.uid = uid

    def reveal(self):
        require(self._raw is not None)
        return self._raw

    def release(self):
        self._raw = None

    def __repr__(self):
        return "<LocalOperatorMaterial redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Local operator material cannot be serialized")


class LocalCustody:
    def __init__(self, resolver):
        self.resolver = resolver

    @property
    def namespace(self):
        return self.resolver._config.namespace

    def binding(self):
        config = self.resolver._config
        return hashlib.sha256(canonical_json([config.api_origin, config.namespace])).hexdigest()

    @asynccontextmanager
    async def observe(self, name, key, *, expected_uid=None, create=None):
        """One bounded GET or POST. The durable owner alone authorizes a POST."""
        require(
            type(name) is str
            and len(name) <= 253
            and all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                for part in name.split(".")
            )
        )
        require(type(key) is str and re.fullmatch(r"[A-Za-z0-9._-]{1,253}", key))
        require(create is None or (type(create) is bytes and 0 < len(create) <= FACTOR_BYTES))
        if expected_uid is not None:
            text(expected_uid)
        material = None
        try:
            resolver = self.resolver
            require(not resolver._closed)
            config = resolver._config
            url = config.api_origin + "/api/v1/namespaces/" + config.namespace + "/secrets"
            document = None
            if create is None:
                url += "/" + name
            else:
                document = {
                    "apiVersion": "v1",
                    "kind": "Secret",
                    "type": "Opaque",
                    "immutable": True,
                    "metadata": {"namespace": config.namespace, "name": name},
                    "data": {key: base64.b64encode(create).decode("ascii")},
                }
            async with asyncio.timeout(3) as budget:
                token = _service_account_token(config.token_file)
                async with resolver._client.stream(
                    "GET" if create is None else "POST",
                    url,
                    json=document,
                    headers={"Authorization": "Bearer " + token, "Accept-Encoding": "identity"},
                    extensions={_CUSTODY_IO_TIMEOUT: budget},
                ) as response:
                    require(response.status_code == (200 if create is None else 201))
                    require(response.headers.get("content-encoding", "identity") == "identity")
                    raw = bytearray()
                    async for chunk in response.aiter_bytes():
                        require(len(raw) + len(chunk) <= 65_536)
                        raw.extend(chunk)
                    value = strict_json(bytes(raw), max_bytes=65_536)
                    require(
                        value["apiVersion"] == "v1"
                        and value["kind"] == "Secret"
                        and value["type"] == "Opaque"
                        and value["immutable"] is True
                        and "stringData" not in value
                        and set(value["data"]) == {key}
                        and value["metadata"]["namespace"] == config.namespace
                        and value["metadata"]["name"] == name
                        and value["metadata"].get("deletionTimestamp") is None
                    )
                    uid = text(value["metadata"]["uid"])
                    require(expected_uid is None or uid == expected_uid)
                    encoded = value["data"][key]
                    require(type(encoded) is str and len(encoded) <= ((FACTOR_BYTES + 2) // 3) * 4)
                    decoded = base64.b64decode(encoded, validate=True)
                    require(
                        0 < len(decoded) <= FACTOR_BYTES
                        and base64.b64encode(decoded).decode("ascii") == encoded
                    )
                    material = Material(decoded, uid)
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, UnicodeError):
            raise CustodyUnknown("Local operator custody is unresolved") from None
        try:
            yield material
        finally:
            if material is not None:
                material.release()
