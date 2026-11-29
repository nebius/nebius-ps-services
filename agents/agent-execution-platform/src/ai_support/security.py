"""Authenticated opaque envelopes and pinned public HTTPS issuer transport."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import secrets
import socket
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ai_support.issuer_resolver import ResolverPool
from ai_support.oidc_profile import OIDCProfile

ISSUER_TIMEOUT_SECONDS = 3.0
ISSUER_RESPONSE_BYTES = 256 * 1024


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def seal(key: bytes, purpose: str, value: Any) -> str:
    nonce = secrets.token_bytes(12)
    encrypted = AESGCM(key).encrypt(
        nonce, json.dumps(value, separators=(",", ":")).encode(), purpose.encode()
    )
    return base64.urlsafe_b64encode(nonce + encrypted).decode()


def unseal(key: bytes, purpose: str, value: str) -> Any:
    if len(value) > 16384:
        raise ValueError("Envelope exceeds limit")
    try:
        data = base64.b64decode(value, altchars=b"-_", validate=True)
        return json.loads(AESGCM(key).decrypt(data[:12], data[12:], purpose.encode()))
    except (ValueError, InvalidTag, UnicodeError) as exc:
        raise ValueError("Invalid envelope") from exc


def resolve_public(host: str) -> list[str]:
    addresses = []
    for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
        text = row[4][0]
        if not isinstance(text, str):
            raise ValueError("Resolver returned nontext address")
        addresses.append(text)
    return public_addresses(addresses)


def public_addresses(values: list[str]) -> list[str]:
    if not values or len(values) > 64:
        raise ValueError("Missing or excessive issuer addresses")
    result = []
    for value in values:
        if not isinstance(value, str) or "%" in value:
            raise ValueError("Invalid issuer address")
        address = ipaddress.ip_address(value)
        if (
            not address.is_global
            or address.is_multicast
            or address.is_unspecified
            or address.is_reserved
            or (isinstance(address, ipaddress.IPv6Address) and address.is_site_local)
            or getattr(address, "ipv4_mapped", None) is not None
        ):
            raise ValueError("Issuer address is not public")
        if str(address) not in result:
            result.append(str(address))
    return result


class IssuerHTTP:
    def __init__(self, transport: httpx.AsyncClient | None, resolver: Callable | None):
        self.transport = transport
        self.resolver = ResolverPool(resolver or resolve_public)

    def close(self) -> int:
        return self.resolver.close()

    async def request(self, method: str, *, profile: OIDCProfile, purpose: str, **kwargs) -> dict:
        # Endpoint identity and transport controls are owned here, before DNS.
        if not isinstance(profile, OIDCProfile) or purpose not in ("discovery", "token", "jwks"):
            raise ValueError("Unapproved issuer request")
        expected_method = "POST" if purpose == "token" else "GET"
        allowed_options = {"data", "auth"} if purpose == "token" else set()
        if method != expected_method or set(kwargs) - allowed_options:
            raise ValueError("Unapproved issuer request controls")
        url = profile.endpoint(purpose)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + ISSUER_TIMEOUT_SECONDS

        def remaining() -> float:
            seconds = deadline - loop.time()
            if seconds <= 0:
                raise httpx.TimeoutException("Issuer request deadline exceeded")
            return seconds

        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
        ):
            raise ValueError("Issuer requires public HTTPS")

        async def read(client, target, **options):
            # Override client defaults for injected clients as well as production.
            options["follow_redirects"] = False
            options["timeout"] = remaining()
            async with client.stream(method, target, **options) as response:
                remaining()
                if response.status_code != 200:
                    raise ValueError("Issuer request rejected")
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    remaining()
                    if len(chunk) > ISSUER_RESPONSE_BYTES - len(content):
                        raise ValueError("Issuer response exceeds limit")
                    content.extend(chunk)
                remaining()
                value = json.loads(content)
                remaining()
                if not isinstance(value, dict):
                    raise ValueError("Issuer returned invalid object")
            remaining()
            return value

        try:
            async with asyncio.timeout_at(deadline):
                remaining()
                addresses = public_addresses(await self.resolver.resolve(parsed.hostname))
                remaining()
                if self.transport is not None:
                    result = await read(self.transport, url, **kwargs)
                else:
                    # New transport per vetted destination retains original TLS
                    # authority; no proxy environment or redirected destinations.
                    original = httpx.URL(url)
                    pinned = original.copy_with(host=addresses[0])
                    headers = {"Host": original.netloc.decode()}
                    async with httpx.AsyncClient(
                        follow_redirects=False,
                        trust_env=False,
                        timeout=remaining(),
                        limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
                    ) as client:
                        result = await read(
                            client,
                            pinned,
                            headers=headers,
                            extensions={"sni_hostname": parsed.hostname},
                            **kwargs,
                        )
                remaining()
                return result
        except TimeoutError:
            raise httpx.TimeoutException("Issuer request deadline exceeded") from None
