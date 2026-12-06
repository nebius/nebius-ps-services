"""Single-attempt immutable Secret custody through the existing login HTTP client."""

import asyncio
import base64
import hashlib
from contextlib import asynccontextmanager

import httpx

from ai_support.contracts import canonical_json, strict_json
from ai_support.login_credentials import (
    LoginContractError,
    SecretLocation,
    _parse_material,
    _service_account_token,
)


class CustodyRejected(ValueError):
    """The API definitively refused this create; never includes response content."""


class CustodyUncertain(ValueError):
    """No authoritative create outcome or usable exact-object observation."""


class FederationCredentialCustody:
    """Borrow the resolver's deployment trust, token reader, client and lifetime."""

    def __init__(self, resolver):
        self.resolver = resolver

    def binding(self):
        config = self.resolver._config
        return hashlib.sha256(canonical_json([config.api_origin, config.namespace])).hexdigest()

    @asynccontextmanager
    async def observe(self, operation, material=None):
        """POST once when material is supplied; otherwise perform one bounded GET."""
        resolver = self.resolver
        name = "aep-credential-" + operation["context"]["nonce"]
        try:
            if resolver._closed or self.binding() != operation["context"]["custody"]:
                raise CustodyUncertain("Credential custody is unavailable")
            config = resolver._config
            url = config.api_origin + "/api/v1/namespaces/" + config.namespace + "/secrets"
            document = None
            if material is not None:
                document = {
                    "apiVersion": "v1",
                    "kind": "Secret",
                    "type": "Opaque",
                    "immutable": True,
                    "metadata": {"namespace": config.namespace, "name": name},
                    "data": {"client_secret": base64.b64encode(material.encode()).decode("ascii")},
                }
            else:
                url += "/" + name
            async with asyncio.timeout(3.0):
                token = _service_account_token(config.token_file)
                async with resolver._client.stream(
                    "POST" if material is not None else "GET",
                    url,
                    json=document,
                    headers={"Authorization": "Bearer " + token, "Accept-Encoding": "identity"},
                ) as response:
                    if material is None and response.status_code == 404:
                        observed = None
                    else:
                        if material is not None and response.status_code in (
                            400,
                            401,
                            403,
                            404,
                            405,
                            413,
                            415,
                            422,
                        ):
                            raise CustodyRejected("Credential creation was refused")
                        if response.status_code != (201 if material is not None else 200):
                            raise CustodyUncertain("Credential outcome is unknown")
                        if response.headers.get("content-encoding", "identity") != "identity":
                            raise CustodyUncertain("Credential response was rejected")
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            if len(content) + len(chunk) > 65_536:
                                raise CustodyUncertain("Credential response exceeds limit")
                            content.extend(chunk)
                        value = strict_json(bytes(content))
                        location = SecretLocation(
                            config.namespace,
                            name,
                            value["metadata"]["uid"],
                            operation["generation"],
                            {"client_secret": "client_secret"},
                        )
                        borrowed = _parse_material(bytes(content), location)
                        observed = (location, borrowed)
        except (httpx.HTTPError, TimeoutError, LoginContractError, KeyError, TypeError):
            raise CustodyUncertain("Credential custody is unavailable") from None
        except ValueError as exc:
            if isinstance(exc, (CustodyRejected, CustodyUncertain)):
                raise
            raise CustodyUncertain("Credential response was rejected") from None
        try:
            yield observed
        finally:
            if observed is not None:
                observed[1]._release()
