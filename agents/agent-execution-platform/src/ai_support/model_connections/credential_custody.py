"""Model-owned Secret shape over the deployment's existing Kubernetes client."""

import asyncio
import base64
import hashlib
import re
from contextlib import asynccontextmanager

import httpx

from ai_support.contracts import canonical_json, strict_json
from ai_support.login_credentials import LoginContractError, _service_account_token

MATERIAL_BYTES = 262_144
RESPONSE_BYTES = 524_288


class CustodyRejected(ValueError):
    """Authoritative no-create rejection; response content is never included."""


class CustodyUncertain(ValueError):
    """No authoritative result or usable exact-object observation."""


def validate_material(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 65_536:
        raise ValueError("Invalid model credential material")
    try:
        if len(value.encode("utf-8")) > MATERIAL_BYTES:
            raise ValueError("Invalid model credential material")
    except UnicodeError:
        raise ValueError("Invalid model credential material") from None


class ModelMaterial:
    """Transient redacted material; releasing references is not memory erasure."""

    __slots__ = ("_value",)

    def __init__(self, value):
        validate_material(value)
        self._value = value

    @property
    def api_key(self):
        if self._value is None:
            raise ValueError("Model credential material was released")
        return self._value

    def release(self):
        self._value = None

    def __repr__(self):
        return "<ModelMaterial redacted>"

    def __reduce_ex__(self, _protocol):
        raise TypeError("Model credential material cannot be serialized")


def parse_material(content, namespace, name, generation):
    """Check exact identity and immutable single-key model material."""
    try:
        if len(content) > RESPONSE_BYTES:
            raise ValueError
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
        if (
            not isinstance(metadata, dict)
            or metadata.get("namespace") != namespace
            or metadata.get("name") != name
            or not isinstance(metadata.get("uid"), str)
            or not 1 <= len(metadata["uid"]) <= 512
            or any(ord(c) < 32 or ord(c) == 127 for c in metadata["uid"])
            or not isinstance(data, dict)
            or set(data) != {"api_key"}
            or not isinstance(data["api_key"], str)
        ):
            raise ValueError
        value = base64.b64decode(data["api_key"], validate=True).decode("utf-8", errors="strict")
        material = ModelMaterial(value)
        location = {
            "namespace": namespace,
            "name": name,
            "uid": metadata["uid"],
            "credential_generation": generation,
            "data_keys": {"api_key": "api_key"},
        }
        return location, material
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise CustodyUncertain("Model credential response was rejected") from None


class ModelCredentialCustody:
    def __init__(self, resolver):
        self.resolver = resolver

    def binding(self):
        config = self.resolver._config
        return hashlib.sha256(
            canonical_json(
                [
                    "model-credential-v1",
                    config.api_origin,
                    config.namespace,
                    str(config.ca_file),
                    str(config.token_file),
                ]
            )
        ).hexdigest()

    @asynccontextmanager
    async def observe(self, operation, material=None):
        resolver, observed = self.resolver, None
        try:
            context = operation["context"]
            nonce = context["nonce"]
            generation = operation["generation"]
            if (
                resolver._closed
                or self.binding() != context["custody"]
                or not isinstance(nonce, str)
                or re.fullmatch(r"[a-f0-9]{32}", nonce) is None
                or type(generation) is not int
                or not 1 <= generation <= 2**53 - 1
            ):
                raise CustodyUncertain("Model credential custody is unavailable")
            config = resolver._config
            name = "aep-model-credential-" + nonce
            url = config.api_origin + "/api/v1/namespaces/" + config.namespace + "/secrets"
            document = None
            if material is not None:
                validate_material(material)
                document = {
                    "apiVersion": "v1",
                    "kind": "Secret",
                    "type": "Opaque",
                    "immutable": True,
                    "metadata": {"namespace": config.namespace, "name": name},
                    "data": {"api_key": base64.b64encode(material.encode("utf-8")).decode("ascii")},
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
                            raise CustodyRejected("Model credential creation was refused")
                        if response.status_code != (201 if material is not None else 200):
                            raise CustodyUncertain("Model credential outcome is unknown")
                        if response.headers.get("content-encoding", "identity") != "identity":
                            raise CustodyUncertain("Model credential response was rejected")
                        content = bytearray()
                        async for chunk in response.aiter_raw():
                            if len(content) + len(chunk) > RESPONSE_BYTES:
                                raise CustodyUncertain("Model credential response exceeds limit")
                            content.extend(chunk)
                        observed = parse_material(
                            bytes(content), config.namespace, name, generation
                        )
        except (httpx.HTTPError, TimeoutError, LoginContractError, KeyError, TypeError):
            raise CustodyUncertain("Model credential custody is unavailable") from None
        except ValueError as exc:
            if isinstance(exc, (CustodyRejected, CustodyUncertain)):
                raise
            raise CustodyUncertain("Model credential response was rejected") from None
        finally:
            material, document = None, None
        try:
            yield observed
        finally:
            if observed is not None:
                observed[1].release()
