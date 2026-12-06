"""Real TLS fixture qualification for later browser staging; no browser is launched."""

import asyncio
import base64
import copy
import functools
import hmac
import json
import secrets
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from tests.integration.backend.test_model_connection_drafts import database as database
from tests.integration.backend.test_model_connection_drafts import fixture

from ai_support.login_credentials import KubernetesCredentialResolver, KubernetesRuntime
from ai_support.model_connections.credential_custody import (
    CustodyRejected,
    CustodyUncertain,
    ModelCredentialCustody,
)

pytestmark = pytest.mark.local_network


@pytest.fixture
def native(request, database, monkeypatch):
    options = dict(getattr(request, "param", {"model_staging": True}))
    seed_reserved = options.pop("seed_reserved", False)
    constructor = functools.partial(fixture.FixtureSecretCustody, **options)

    def create(*args, **kwargs):
        result = constructor(*args, **kwargs)
        if seed_reserved:
            result.add_secret("aep-model-credential-" + "0" * 32, secrets.token_urlsafe(32))
        return result

    monkeypatch.setattr(fixture, "FixtureSecretCustody", create)
    with fixture.ProtocolFixture(database) as protocol:
        assert protocol.login()[0].status_code == 303
        custody = protocol.custody
        config = KubernetesRuntime(**custody.runtime_settings()["kubernetes_runtime"])
        assert custody.model_metadata() == ()
        # The fixture's existing seed/login path remains usable with either mode.
        assert custody.observations() == (
            ("GET", "/api/v1/namespaces/oidc-fixture/secrets/client", 200),
        )
        yield SimpleNamespace(protocol=protocol, custody=custody, config=config)
    assert custody.cleanup_observation()["quiescent"] is True


def operation(adapter):
    return {
        "generation": 1,
        "context": {"nonce": secrets.token_hex(16), "custody": adapter.binding()},
    }


def test_product_client_real_tls_post_get_metadata_and_unchanged_login(native):
    value = "🌱" * 65_536

    async def run():
        resolver = KubernetesCredentialResolver(native.config)
        adapter = ModelCredentialCustody(resolver)
        attempt = operation(adapter)
        try:
            for material in (value, None):
                async with adapter.observe(attempt, material) as observed:
                    location, handle = observed
                    assert hmac.compare_digest(handle.api_key.encode(), value.encode())
                    assert location["data_keys"] == {"api_key": "api_key"}
                with pytest.raises(ValueError, match="released"):
                    _ = handle.api_key
            with pytest.raises(CustodyUncertain):
                async with adapter.observe(attempt, value):
                    pytest.fail("Duplicate fixture create was accepted")
            return location
        finally:
            await resolver.close()

    location = asyncio.run(run())
    metadata = native.custody.model_metadata()
    assert len(metadata) == 1 and metadata[0]["uid"] == location["uid"]
    metadata[0]["uid"] = "changed-observation"
    assert native.custody.model_metadata()[0]["uid"] == location["uid"]
    files = [p for p in native.custody.redaction_files() if p.name.endswith(".model-material")]
    assert len(files) == 1 and files[0].stat().st_mode & 0o777 == 0o600
    assert hmac.compare_digest(files[0].read_bytes(), value.encode())
    assert [row[0::2] for row in native.custody.observations()] == [
        ("GET", 200),
        ("POST", 201),
        ("GET", 200),
        ("POST", 409),
    ]
    assert native.protocol.database.observe(
        "SELECT count(*) FROM aep.model_credentials WHERE tenant_id=%s", (native.protocol.tenant,)
    ) == [(0,)]


@pytest.mark.parametrize(
    "native", [{"model_staging": True, "drop_first_model_response": True}], indirect=True
)
def test_declared_lost_reply_creates_once_then_exact_get_recovers(native):
    value = secrets.token_urlsafe(32)

    async def run():
        resolver = KubernetesCredentialResolver(native.config)
        adapter = ModelCredentialCustody(resolver)
        attempt = operation(adapter)
        try:
            with pytest.raises(CustodyUncertain):
                async with adapter.observe(attempt, value):
                    pytest.fail("Lost response unexpectedly yielded material")
            assert len(native.custody.model_metadata()) == 1
            async with adapter.observe(attempt) as observed:
                location, handle = observed
                assert hmac.compare_digest(handle.api_key, value)
                assert location["uid"] == native.custody.model_metadata()[0]["uid"]
        finally:
            await resolver.close()

    asyncio.run(run())
    assert [row[0::2] for row in native.custody.observations()] == [
        ("GET", 200),
        ("POST", None),
        ("GET", 200),
    ]
    assert native.protocol.database.observe(
        "SELECT count(*) FROM aep.model_credentials WHERE tenant_id=%s", (native.protocol.tenant,)
    ) == [(0,)]


@pytest.mark.parametrize("native", [{}], indirect=True)
def test_default_login_fixture_rejects_model_creation(native):
    async def run():
        resolver = KubernetesCredentialResolver(native.config)
        adapter = ModelCredentialCustody(resolver)
        try:
            with pytest.raises(CustodyRejected):
                async with adapter.observe(operation(adapter), secrets.token_urlsafe(32)):
                    pytest.fail("Default fixture accepted a model Secret")
        finally:
            await resolver.close()

    asyncio.run(run())
    assert native.custody.model_metadata() == ()
    assert [row[0::2] for row in native.custody.observations()] == [("GET", 200), ("POST", 405)]


@pytest.mark.parametrize(
    "case",
    ["authorization", "duplicate", "shape", "namespace", "material", "size", "method", "unknown"],
)
def test_fixture_rejects_unapproved_shape_and_scope_without_material(native, case):
    token = Path(native.config.token_file).read_text()
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    obj = {
        "apiVersion": "v1",
        "kind": "Secret",
        "type": "Opaque",
        "immutable": True,
        "metadata": {
            "namespace": native.config.namespace,
            "name": "aep-model-credential-" + secrets.token_hex(16),
        },
        "data": {"api_key": base64.b64encode(secrets.token_urlsafe(32).encode()).decode()},
    }
    obj = copy.deepcopy(obj)
    method = "POST"
    path = "/api/v1/namespaces/" + native.config.namespace + "/secrets"
    expected = 422
    if case == "authorization":
        headers["Authorization"] = "Bearer invalid"
        expected = 403
    elif case == "shape":
        obj["stringData"] = {}
    elif case == "namespace":
        obj["metadata"]["namespace"] = "other"
    elif case == "material":
        obj["data"]["api_key"] = base64.b64encode(b"x" * 65_537).decode()
    elif case == "size":
        expected = 413
    elif case == "method":
        method = "DELETE"
        expected = 405
    elif case == "unknown":
        method = "GET"
        path += "/" + obj["metadata"]["name"]
        expected = 404
    body = json.dumps(obj).encode()
    if case == "duplicate":
        body = body[:-1] + b',"immutable":true}'
    if case == "size":
        body = b" " * (1024 * 1024 + 1)
    with httpx.Client(verify=native.protocol.context, trust_env=False, timeout=3) as client:
        result = client.request(
            method, native.config.api_origin + path, headers=headers, content=body
        )
        assert result.status_code == expected
    assert native.custody.model_metadata() == ()
    assert not any(p.name.endswith(".model-material") for p in native.custody.redaction_files())


@pytest.mark.parametrize(
    "options",
    [
        {"model_staging": "yes"},
        {"model_staging": 1},
        {"drop_first_model_response": True},
        {"model_staging": True, "drop_first_model_response": 1},
    ],
)
def test_fixture_mode_is_explicit_before_start(tmp_path, options):
    with pytest.raises(ValueError, match="fixture mode"):
        fixture.FixtureSecretCustody(
            tmp_path / "custody",
            ca_file=tmp_path / "ca",
            cert_file=tmp_path / "cert",
            key_file=tmp_path / "key",
            **options,
        )
    assert not (tmp_path / "custody").exists()


def test_concurrent_same_name_creates_exactly_one_native_object(native):
    async def run():
        resolver = KubernetesCredentialResolver(native.config)
        adapter = ModelCredentialCustody(resolver)
        attempt = operation(adapter)
        value = secrets.token_urlsafe(32)

        async def send():
            try:
                async with adapter.observe(attempt, value) as observed:
                    assert hmac.compare_digest(observed[1].api_key, value)
                    return "created"
            except CustodyUncertain:
                return "conflict"

        try:
            assert sorted(await asyncio.gather(send(), send())) == ["conflict", "created"]
        finally:
            await resolver.close()

    asyncio.run(run())
    assert len(native.custody.model_metadata()) == 1
    assert sorted(row[2] for row in native.custody.observations() if row[0] == "POST") == [201, 409]


@pytest.mark.parametrize("native", [{"model_staging": True, "seed_reserved": True}], indirect=True)
def test_model_create_cannot_replace_seeded_login_name(native):
    async def run():
        resolver = KubernetesCredentialResolver(native.config)
        adapter = ModelCredentialCustody(resolver)
        attempt = operation(adapter)
        attempt["context"]["nonce"] = "0" * 32
        try:
            for material in (secrets.token_urlsafe(32), None):
                with pytest.raises(CustodyUncertain):
                    async with adapter.observe(attempt, material):
                        pytest.fail("Seeded login material admitted as model custody")
        finally:
            await resolver.close()

    asyncio.run(run())
    assert native.custody.model_metadata() == ()
    assert [row[0::2] for row in native.custody.observations()] == [
        ("GET", 200),
        ("POST", 409),
        ("GET", 200),
    ]
