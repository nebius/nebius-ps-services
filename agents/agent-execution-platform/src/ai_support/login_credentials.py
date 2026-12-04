"""Resolve a pinned Kubernetes credential for one bounded borrowed context.

Deployment owns the API endpoint and file references. Connection admission owns
the tenant/provider/profile relationship; this leaf checks the supplied binding.
Releasing Python references is not a claim of secret-memory zeroization.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import os
import re
import ssl
import stat
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Never, SupportsIndex
from urllib.parse import urlsplit

import httpx

from ai_support.contracts import ContractRegistry, strict_json
from ai_support.oidc_profile import OIDCProfile

_RESPONSE_LIMIT = 65_536
_MATERIAL_LIMIT = 4_096
_TOKEN_LIMIT = 16_384
_OPERATION_SECONDS = 3.0
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_DATA_KEY = re.compile(r"[A-Za-z0-9._-]{1,253}")


class LoginContractError(ValueError):
    """A static, nonsecret credential refusal."""


def _text(value: object, *, maximum: int = 512) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > maximum
        or any(ord(char) < 32 or ord(char) == 127 for char in value)
    ):
        raise LoginContractError("Invalid credential binding")
    return value


def _generation(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise LoginContractError("Invalid credential generation")
    return value


def _namespace(value: object) -> str:
    name = _text(value, maximum=63)
    if _DNS_LABEL.fullmatch(name) is None:
        raise LoginContractError("Invalid credential namespace")
    return name


@dataclass(frozen=True, slots=True)
class KubernetesRuntime:
    """Deployment-owned references, never credential values."""

    api_origin: str
    namespace: str
    ca_file: Path | str
    token_file: Path | str

    def __post_init__(self) -> None:
        origin = _text(self.api_origin, maximum=2048)
        try:
            parsed = urlsplit(origin)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path not in ("", "/")
                or parsed.query
                or parsed.fragment
                or "?" in origin
                or "#" in origin
                or "\\" in origin
                or any(char.isspace() for char in origin)
                or parsed.netloc.endswith(":")
                or (parsed.port is not None and parsed.port < 1)
            ):
                raise ValueError
            ca_file, token_file = Path(self.ca_file), Path(self.token_file)
            if not ca_file.is_absolute() or not token_file.is_absolute():
                raise ValueError
        except (TypeError, ValueError):
            raise LoginContractError("Invalid credential runtime") from None
        object.__setattr__(self, "api_origin", origin.rstrip("/"))
        object.__setattr__(self, "namespace", _namespace(self.namespace))
        object.__setattr__(self, "ca_file", ca_file)
        object.__setattr__(self, "token_file", token_file)


@dataclass(frozen=True, slots=True)
class SecretLocation:
    """Immutable physical Secret identity and logical-to-physical key mapping."""

    namespace: str
    name: str
    uid: str
    credential_generation: int
    data_keys: Mapping[str, str]

    def __post_init__(self) -> None:
        _namespace(self.namespace)
        name = _text(self.name, maximum=253)
        if any(_DNS_LABEL.fullmatch(label) is None for label in name.split(".")):
            raise LoginContractError("Invalid credential Secret name")
        _text(self.uid)
        _generation(self.credential_generation)
        if not isinstance(self.data_keys, Mapping) or set(self.data_keys) != {"client_secret"}:
            raise LoginContractError("Invalid credential key mapping")
        key = self.data_keys["client_secret"]
        if not isinstance(key, str) or _DATA_KEY.fullmatch(key) is None:
            raise LoginContractError("Invalid credential key mapping")
        object.__setattr__(self, "data_keys", MappingProxyType({"client_secret": key}))


@dataclass(frozen=True, slots=True)
class CredentialBinding:
    """Detached safe metadata; an absent location grants no credential access."""

    tenant_id: str
    identity_provider_id: str
    metadata: Mapping[str, object]
    secret: SecretLocation | None

    def __post_init__(self) -> None:
        _text(self.tenant_id)
        _text(self.identity_provider_id)
        if not isinstance(self.metadata, Mapping):
            raise LoginContractError("Invalid credential metadata")
        value = dict(self.metadata)
        _generation(value.get("credential_generation"))
        try:
            ContractRegistry().validate("FederationCredentialMetadata", value)
        except (TypeError, ValueError, UnicodeError):
            raise LoginContractError("Invalid credential metadata") from None
        if self.secret is not None and not isinstance(self.secret, SecretLocation):
            raise LoginContractError("Invalid credential location")
        object.__setattr__(self, "metadata", MappingProxyType(value))


class ClientSecretMaterial:
    """A nonserializable, redacted handle invalidated on context exit."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value: str | None = value

    @property
    def client_secret(self) -> str:
        if self._value is None:
            raise LoginContractError("Credential material has been released")
        return self._value

    def _release(self) -> None:
        self._value = None

    def __repr__(self) -> str:
        return "<ClientSecretMaterial redacted>"

    def __reduce_ex__(self, protocol: SupportsIndex) -> Never:
        raise TypeError("Credential material cannot be serialized")


def _ready_location(
    binding: CredentialBinding, profile: OIDCProfile, now: datetime, namespace: str
) -> SecretLocation:
    if (
        not isinstance(binding, CredentialBinding)
        or not isinstance(profile, OIDCProfile)
        or profile.data["client_auth_method"] != "client_secret_basic"
        or profile.data["client_assertion_algorithm"] is not None
        or profile.data["id_token_algorithms"] != ("RS256",)
        or not isinstance(now, datetime)
        or now.tzinfo is None
        or now.utcoffset() is None
    ):
        raise LoginContractError("Credential profile or time is not admitted")
    location = binding.secret
    metadata = binding.metadata
    if (
        location is None
        or location.namespace != namespace
        or location.credential_generation != metadata["credential_generation"]
        or metadata["status"] != "verified"
        or metadata["method"] != "client_secret"
        or metadata["expires_at_source"] != "administrator"
        or metadata["certificate_sha256"] is not None
    ):
        raise LoginContractError("Credential is not ready")
    expiry_value = metadata["expires_at"]
    try:
        if not isinstance(expiry_value, str):
            raise ValueError
        expiry = datetime.fromisoformat(expiry_value)
        if expiry.tzinfo is None or expiry.utcoffset() is None or expiry <= now:
            raise ValueError
    except ValueError:
        raise LoginContractError("Credential expiry is not admitted") from None
    return location


def _service_account_token(path: Path | str) -> str:
    # Open the deployment reference afresh, supporting projected-token rotation.
    # The opened descriptor, rather than a second path read, owns these bytes.
    try:
        with Path(path).open("rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid not in (0, os.geteuid())
                or info.st_mode & 0o022
                or info.st_size > _TOKEN_LIMIT
            ):
                raise ValueError
            raw = stream.read(_TOKEN_LIMIT + 1)
        if len(raw) > _TOKEN_LIMIT:
            raise ValueError
        token = raw.decode("ascii").strip()
        if not token or any(ord(char) <= 32 or ord(char) >= 127 for char in token):
            raise ValueError
        return token
    except (OSError, ValueError, UnicodeError):
        raise LoginContractError("Credential service account is unavailable") from None


def _parse_material(content: bytes, location: SecretLocation) -> ClientSecretMaterial:
    try:
        document = strict_json(content)
        if (
            not isinstance(document, dict)
            or document.get("apiVersion") != "v1"
            or document.get("kind") != "Secret"
            or document.get("type") != "Opaque"
            or document.get("immutable") is not True
            or "stringData" in document
        ):
            raise ValueError
        metadata, data = document.get("metadata"), document.get("data")
        if not isinstance(metadata, dict) or any(
            metadata.get(key) != expected
            for key, expected in (
                ("namespace", location.namespace),
                ("name", location.name),
                ("uid", location.uid),
            )
        ):
            raise ValueError
        key = location.data_keys["client_secret"]
        if not isinstance(data, dict) or set(data) != {key}:
            raise ValueError
        encoded = data[key]
        if not isinstance(encoded, str):
            raise ValueError
        decoded = base64.b64decode(encoded, validate=True)
        if not decoded or len(decoded) > _MATERIAL_LIMIT:
            raise ValueError
        return ClientSecretMaterial(decoded.decode("utf-8", errors="strict"))
    except (TypeError, ValueError, UnicodeError, binascii.Error, RecursionError):
        raise LoginContractError("Credential Secret response was rejected") from None


class KubernetesCredentialResolver:
    """One deployment-bound HTTP client, with no credential-value cache."""

    def __init__(
        self, config: KubernetesRuntime, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        if not isinstance(config, KubernetesRuntime):
            raise LoginContractError("Invalid credential runtime")
        try:
            context = ssl.create_default_context(cafile=config.ca_file)
        except (OSError, ValueError):
            raise LoginContractError("Credential trust configuration is unavailable") from None
        self._config = config
        self._client = httpx.AsyncClient(
            verify=context,
            transport=transport,
            timeout=httpx.Timeout(_OPERATION_SECONDS),
            follow_redirects=False,
            trust_env=False,
        )
        self._closed = False

    async def _resolve(self, location: SecretLocation) -> ClientSecretMaterial:
        try:
            async with asyncio.timeout(_OPERATION_SECONDS):
                token = _service_account_token(self._config.token_file)
                url = (
                    self._config.api_origin
                    + "/api/v1/namespaces/"
                    + location.namespace
                    + "/secrets/"
                    + location.name
                )
                async with self._client.stream(
                    "GET",
                    url,
                    headers={"Authorization": "Bearer " + token, "Accept-Encoding": "identity"},
                ) as response:
                    if response.status_code != 200:
                        raise LoginContractError("Credential Secret lookup was refused")
                    if response.headers.get("content-encoding", "identity") != "identity":
                        raise LoginContractError("Credential Secret encoding was refused")
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(content) + len(chunk) > _RESPONSE_LIMIT:
                            raise LoginContractError("Credential Secret response exceeds limit")
                        content.extend(chunk)
                    return _parse_material(bytes(content), location)
        except (httpx.HTTPError, TimeoutError):
            raise LoginContractError("Credential Secret lookup is unavailable") from None

    @asynccontextmanager
    async def borrow(
        self, binding: CredentialBinding, *, profile: OIDCProfile, now: datetime
    ) -> AsyncIterator[ClientSecretMaterial]:
        if self._closed:
            raise LoginContractError("Credential resolver is closed")
        location = _ready_location(binding, profile, now, self._config.namespace)
        material = await self._resolve(location)
        try:
            yield material
        finally:
            material._release()

    async def close(self) -> None:
        if not self._closed:
            self._closed = True
            await self._client.aclose()
