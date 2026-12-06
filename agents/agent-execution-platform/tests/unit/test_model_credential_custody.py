"""Actual bounded model custody adapter over controlled HTTP; no cluster qualification."""

import asyncio
import base64
import hmac
import json
import pickle
import secrets

import httpx
import pytest
from tests.unit.test_login_credentials import custody as custody
from tests.unit.test_login_credentials import sut as sut

from ai_support.model_connections.credential_custody import (
    CustodyRejected,
    CustodyUncertain,
    ModelCredentialCustody,
    parse_material,
    validate_material,
)


class RawBody(httpx.AsyncByteStream):
    def __init__(self, value):
        self.content = json.dumps(value).encode()

    async def __aiter__(self):
        for offset in range(0, len(self.content), 8192):
            yield self.content[offset : offset + 8192]


def document(value, *, name="aep-model-credential-" + "0" * 32, namespace="model-test"):
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "Opaque",
        "immutable": True,
        "metadata": {"namespace": namespace, "name": name, "uid": "exact-object"},
        "data": {"api_key": base64.b64encode(value.encode()).decode()},
    }


def test_full_unicode_material_bound_is_not_login_limit():
    value = "🌱" * 65_536
    validate_material(value)
    data = json.dumps(document(value)).encode()
    identity, material = parse_material(data, "model-test", "aep-model-credential-" + "0" * 32, 1)
    assert hmac.compare_digest(material.api_key.encode(), value.encode())
    assert identity["data_keys"] == {"api_key": "api_key"}
    assert value not in repr(material)
    with pytest.raises(TypeError):
        pickle.dumps(material)
    material.release()
    with pytest.raises(ValueError, match="released"):
        _ = material.api_key


@pytest.mark.parametrize("value", ["", "x" * 65_537, "🌱" * 65_537, "\ud800", None, 12])
def test_invalid_material_refused(value):
    with pytest.raises(ValueError):
        validate_material(value)


@pytest.mark.parametrize(
    "case",
    [
        "name",
        "namespace",
        "uid",
        "mutable",
        "type",
        "other_key",
        "extra_key",
        "stringdata",
        "base64",
        "non_utf8",
        "duplicate",
        "oversized",
    ],
)
def test_malformed_or_nonmatching_object_refused(case):
    obj = document(secrets.token_urlsafe(32))
    if case in ("name", "namespace"):
        obj["metadata"][case] = "wrong"
    elif case == "uid":
        obj["metadata"]["uid"] = ""
    elif case == "mutable":
        obj["immutable"] = False
    elif case == "type":
        obj["type"] = "kubernetes.io/tls"
    elif case == "other_key":
        obj["data"] = {"client_secret": obj["data"]["api_key"]}
    elif case == "extra_key":
        obj["data"]["other"] = obj["data"]["api_key"]
    elif case == "stringdata":
        obj["stringData"] = {}
    elif case == "base64":
        obj["data"]["api_key"] = "%"
    elif case == "non_utf8":
        obj["data"]["api_key"] = base64.b64encode(b"\xff").decode()
    data = json.dumps(obj).encode()
    if case == "duplicate":
        data = data[:-1] + b',"immutable":true}'
    elif case == "oversized":
        data += b" " * 524_288
    with pytest.raises(CustodyUncertain, match="rejected"):
        parse_material(data, "model-test", "aep-model-credential-" + "0" * 32, 1)


def test_one_immutable_post_and_exact_get_use_existing_transport(sut, custody):
    calls, stored = [], {}

    async def handle(request):
        calls.append((request.method, request.url.path))
        assert hmac.compare_digest(request.headers["authorization"], "Bearer " + custody.token)
        if request.method == "POST":
            stored.update(json.loads(request.content))
            stored["metadata"]["uid"] = "exact-object"
            assert set(stored["data"]) == {"api_key"} and stored["immutable"] is True
        return httpx.Response(201 if request.method == "POST" else 200, stream=RawBody(stored))

    async def trial():
        resolver = sut.KubernetesCredentialResolver(
            custody.config, transport=httpx.MockTransport(handle)
        )
        adapter = ModelCredentialCustody(resolver)
        operation = {
            "generation": 1,
            "context": {"nonce": secrets.token_hex(16), "custody": adapter.binding()},
        }
        try:
            for value in (custody.value, None):
                async with adapter.observe(operation, value) as observed:
                    actual, material = observed
                    assert actual["uid"] == "exact-object"
                    assert hmac.compare_digest(material.api_key, custody.value)
                with pytest.raises(ValueError, match="released"):
                    _ = material.api_key
        finally:
            await resolver.close()

    asyncio.run(trial())
    assert [row[0] for row in calls] == ["POST", "GET"]
    assert calls[1][1].startswith(calls[0][1] + "/aep-model-credential-")


@pytest.mark.parametrize(
    "status,expected",
    [
        (403, CustodyRejected),
        (409, CustodyUncertain),
        (500, CustodyUncertain),
        (302, CustodyUncertain),
    ],
)
def test_one_send_for_refused_unknown_and_redirect(sut, custody, status, expected):
    calls = []

    def handle(request):
        calls.append(request.method)
        return httpx.Response(status, content=b"untrusted detail")

    async def trial():
        resolver = sut.KubernetesCredentialResolver(
            custody.config, transport=httpx.MockTransport(handle)
        )
        adapter = ModelCredentialCustody(resolver)
        operation = {
            "generation": 1,
            "context": {"nonce": secrets.token_hex(16), "custody": adapter.binding()},
        }
        try:
            with pytest.raises(expected):
                async with adapter.observe(operation, custody.value):
                    pytest.fail("Rejected send yielded material")
        finally:
            await resolver.close()

    asyncio.run(trial())
    assert calls == ["POST"]
