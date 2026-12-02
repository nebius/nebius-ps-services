"""Immutable approved OIDC capabilities; validation performs no network work."""

from __future__ import annotations

import hashlib
import ipaddress
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_ENDPOINT_FIELDS = {
    "authorization": "authorization_endpoint",
    "token": "token_endpoint",
    "jwks": "jwks_uri",
}
_RELATIONSHIPS = ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri")
_CAPABILITIES = {
    "response_types_supported": "code",
    "response_modes_supported": "query",
    "grant_types_supported": "authorization_code",
    "token_endpoint_auth_methods_supported": "client_secret_basic",
    "id_token_signing_alg_values_supported": "RS256",
    "code_challenge_methods_supported": "S256",
}


def _validate_url(value: str, *, issuer: bool = False) -> None:
    # urlsplit strips some controls and does not validate a URL. Check the
    # original bytes, and never rebuild an approved endpoint from parsed parts.
    if any(ord(char) <= 32 or ord(char) == 127 for char in value) or any(
        char in value for char in ("\\", "#")
    ):
        raise ValueError("Invalid OIDC endpoint")
    try:
        parts = urlsplit(value)
        host = parts.hostname
        port = parts.port
        if (
            parts.scheme != "https"
            or not host
            or parts.username is not None
            or parts.password is not None
            or parts.netloc.endswith(":")
            or (port is not None and port < 1)
            or (issuer and "?" in value)
        ):
            raise ValueError("Invalid OIDC endpoint")
        if "%" in host:
            raise ValueError("Invalid OIDC endpoint")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            labels = host.rstrip(".").split(".")
            if (
                len(host.rstrip(".")) > 253
                or all(char in "0123456789." for char in host)
                or any(
                    re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) is None
                    for label in labels
                )
            ):
                raise ValueError("Invalid OIDC endpoint") from None
        else:
            if (
                not address.is_global
                or address.is_multicast
                or address.is_reserved
                or (isinstance(address, ipaddress.IPv6Address) and address.is_site_local)
            ):
                raise ValueError("Non-public OIDC endpoint")
    except ValueError:
        raise ValueError("Invalid OIDC endpoint") from None


def _require_capability(document: Mapping[str, Any], field: str, required: str) -> None:
    values = document.get(field)
    if (
        not isinstance(values, list)
        or any(not isinstance(value, str) or not value for value in values)
        or required not in values
    ):
        raise ValueError("Unsupported OIDC metadata capability")


@dataclass(frozen=True, slots=True, init=False)
class OIDCProfile:
    """One detached profile whose identity is the complete canonical document.

    The constructor and factory share validation; callers cannot construct an
    unchecked profile by supplying data and a separately chosen digest. DNS,
    TLS, connection pinning and runtime qualification belong to the transport.
    """

    data: Mapping[str, Any]
    digest: str

    def __init__(self, value: object) -> None:
        if not isinstance(value, Mapping):
            raise ValueError("OIDC profile must be an object")
        candidate = dict(value)
        ContractRegistry().validate("OIDCProviderProfile", candidate)
        content = canonical_json(candidate)
        candidate = strict_json(content)
        if (
            candidate["client_auth_method"] != "client_secret_basic"
            or candidate["client_assertion_algorithm"] is not None
            or candidate["id_token_algorithms"] != ["RS256"]
            or candidate["authorization_response_iss_supported"] is not True
            or candidate["pkce_s256"] is not True
            or candidate["auth_time_max_age"] is not True
        ):
            raise ValueError("Unqualified OIDC profile capability")
        for field in _RELATIONSHIPS:
            _validate_url(candidate[field], issuer=field == "issuer")
        candidate["id_token_algorithms"] = tuple(candidate["id_token_algorithms"])
        object.__setattr__(self, "data", MappingProxyType(candidate))
        object.__setattr__(self, "digest", hashlib.sha256(content).hexdigest())

    @classmethod
    def from_mapping(cls, value: object) -> OIDCProfile:
        return cls(value)

    def endpoint(self, purpose: str) -> str:
        if not isinstance(purpose, str):
            raise ValueError("Unknown OIDC endpoint purpose")
        if purpose == "discovery":
            return self.data["issuer"].rstrip("/") + "/.well-known/openid-configuration"
        if purpose not in _ENDPOINT_FIELDS:
            raise ValueError("Unknown OIDC endpoint purpose")
        return self.data[_ENDPOINT_FIELDS[purpose]]

    def require_endpoint(self, purpose: str, url: str) -> None:
        if self.endpoint(purpose) != url:
            raise ValueError("OIDC endpoint differs from approved purpose")

    def verify_metadata(self, document: object) -> None:
        if not isinstance(document, Mapping):
            raise ValueError("OIDC metadata must be an object")
        content = canonical_json(dict(document))
        if hashlib.sha256(content).hexdigest() != self.data["metadata_digest"]:
            raise ValueError("OIDC metadata differs from approved digest")
        metadata = strict_json(content)
        if any(metadata.get(field) != self.data[field] for field in _RELATIONSHIPS):
            raise ValueError("OIDC metadata differs from approved endpoints")
        for field, required in _CAPABILITIES.items():
            _require_capability(metadata, field, required)
        if metadata.get("authorization_response_iss_parameter_supported") is not True:
            raise ValueError("Unsupported OIDC issuer response capability")
        # max_age is enforced in the login flow. There is no discovery flag for
        # it; an omitted optional claims catalog does not deny that capability.
        if "claims_supported" in metadata:
            _require_capability(metadata, "claims_supported", "auth_time")
