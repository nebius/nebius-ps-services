"""Real bounded Secret adapter with a controlled HTTP transport; no cluster proof."""

import asyncio
import base64
import hmac
import json
import secrets

import httpx
import pytest
from tests.unit.test_login_credentials import custody as custody
from tests.unit.test_login_credentials import sut as sut

from ai_support.federation_drafts.credential_custody import (
    CustodyRejected,
    CustodyUncertain,
    FederationCredentialCustody,
)


def test_immutable_create_and_exact_get_share_existing_client(sut, custody):
    observations = []
    stored = {}

    def handle(request):
        observations.append((request.method, request.url.path))
        assert hmac.compare_digest(request.headers["authorization"], "Bearer " + custody.token)
        if request.method == "POST":
            stored.update(json.loads(request.content))
            assert stored["immutable"] is True and "stringData" not in stored
            assert set(stored["data"]) == {"client_secret"}
            if not hmac.compare_digest(
                base64.b64decode(stored["data"]["client_secret"]).decode(), custody.value
            ):
                pytest.fail("Custody received different bytes")
            stored["metadata"]["uid"] = "unique-object"
        return httpx.Response(201 if request.method == "POST" else 200, json=stored)

    async def trial():
        resolver = sut.KubernetesCredentialResolver(
            custody.config, transport=httpx.MockTransport(handle)
        )
        adapter = FederationCredentialCustody(resolver)
        operation = {
            "generation": 7,
            "context": {"nonce": secrets.token_hex(16), "custody": adapter.binding()},
        }
        try:
            for value in (custody.value, None):
                async with adapter.observe(operation, value) as observed:
                    location, material = observed
                    assert location.credential_generation == 7 and location.uid == "unique-object"
                    if not hmac.compare_digest(material.client_secret, custody.value):
                        pytest.fail("Custody returned different bytes")
                with pytest.raises(ValueError, match="released"):
                    _ = material.client_secret
        finally:
            await resolver.close()

    asyncio.run(trial())
    assert [method for method, _ in observations] == ["POST", "GET"]
    assert observations[1][1].startswith(observations[0][1] + "/aep-credential-")


@pytest.mark.parametrize(
    "status,expected",
    [
        (403, CustodyRejected),
        (409, CustodyUncertain),
        (500, CustodyUncertain),
        (302, CustodyUncertain),
    ],
)
def test_create_never_retries_a_refused_or_unknown_result(sut, custody, status, expected):
    calls = []

    def handle(request):
        calls.append(request.method)
        return httpx.Response(status, content=b"untrusted server detail")

    async def trial():
        resolver = sut.KubernetesCredentialResolver(
            custody.config, transport=httpx.MockTransport(handle)
        )
        adapter = FederationCredentialCustody(resolver)
        operation = {
            "generation": 1,
            "context": {"nonce": secrets.token_hex(16), "custody": adapter.binding()},
        }
        try:
            with pytest.raises(expected):
                async with adapter.observe(operation, custody.value):
                    pytest.fail("Rejected create yielded material")
        finally:
            await resolver.close()

    asyncio.run(trial())
    assert calls == ["POST"]


def test_missing_secret_remains_unknown_and_changed_custody_never_connects(sut, custody):
    calls = []

    def handle(request):
        calls.append(request.method)
        return httpx.Response(404)

    async def trial():
        resolver = sut.KubernetesCredentialResolver(
            custody.config, transport=httpx.MockTransport(handle)
        )
        adapter = FederationCredentialCustody(resolver)
        operation = {
            "generation": 1,
            "context": {"nonce": secrets.token_hex(16), "custody": adapter.binding()},
        }
        try:
            async with adapter.observe(operation) as observed:
                assert observed is None
            operation["context"]["custody"] = "0" * 64
            with pytest.raises(CustodyUncertain):
                async with adapter.observe(operation):
                    pytest.fail("Changed custody was used")
        finally:
            await resolver.close()

    asyncio.run(trial())
    assert calls == ["GET"]
