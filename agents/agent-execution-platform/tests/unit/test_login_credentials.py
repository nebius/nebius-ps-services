"""Actual credential resolver/parser over HTTP MockTransport, not Kubernetes proof.

No fake resolver, injected AsyncClient, product parser replacement or network.
Product imports are lazy. The canonical runner must retain --disable-socket and
allow only AF_UNIX for asyncio's self-pipe with --allow-unix-socket.
"""

from __future__ import annotations

import asyncio
import base64
import hmac
import importlib
import json
import math
import os
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
import pytest

NOW = datetime(2026, 1, 2, 12, tzinfo=UTC)
NAMESPACE = "aep-login"
SECRET_NAME = "connection-credential-g7"
SECRET_UID = "00000000-0000-4000-8000-000000000007"
SECRET_KEY = "client-secret"
API_ORIGIN = "https://kubernetes.example.invalid"


@pytest.fixture
def sut():
    return importlib.import_module("ai_support.login_credentials")


@dataclass(repr=False)
class Custody:
    config: object
    token: str = field(repr=False)
    value: str = field(repr=False)


@pytest.fixture
def custody(sut, tmp_path):
    # Synthetic secret values exist only at test runtime, in memory or the
    # protected file consumed by the real resolver. Never print their values.
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Credential unit test CA")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW - timedelta(days=1))
        .not_valid_after(NOW + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    ca_file = tmp_path / "ca.pem"
    ca_file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    token = secrets.token_urlsafe(36)
    token_file = tmp_path / "service-account-token"
    descriptor = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(token)
    config = sut.KubernetesRuntime(
        api_origin=API_ORIGIN, namespace=NAMESPACE, ca_file=ca_file, token_file=token_file
    )
    return Custody(config=config, token=token, value=secrets.token_urlsafe(48))


def approved_profile():
    from ai_support.oidc_profile import OIDCProfile

    return OIDCProfile.from_mapping(
        {
            "profile_id": "credential-unit-reference",
            "issuer": "https://issuer.example.invalid/organization",
            "authorization_endpoint": "https://issuer.example.invalid/organization/authorize",
            "token_endpoint": "https://issuer.example.invalid/organization/token",
            "jwks_uri": "https://issuer.example.invalid/organization/jwks",
            "client_auth_method": "client_secret_basic",
            "client_assertion_algorithm": None,
            "id_token_algorithms": ["RS256"],
            "authorization_response_iss_supported": True,
            "pkce_s256": True,
            "auth_time_max_age": True,
            "metadata_digest": "1" * 64,
        }
    )


def credential_metadata(**changes):
    return {
        "credential_generation": 7,
        "status": "verified",
        "expires_at": (NOW + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        "method": "client_secret",
        "expires_at_source": "administrator",
        "certificate_sha256": None,
        **changes,
    }


def location(sut, **changes):
    return sut.SecretLocation(
        **{
            "namespace": NAMESPACE,
            "name": SECRET_NAME,
            "uid": SECRET_UID,
            "credential_generation": 7,
            # Proposed logical-to-physical mapping; must be confirmed by root's
            # private interface admission before test materialization.
            "data_keys": {"client_secret": SECRET_KEY},
            **changes,
        }
    )


def binding(sut, *, metadata=None, secret="default", **changes):
    return sut.CredentialBinding(
        **{
            "tenant_id": "tenant-a",
            "identity_provider_id": "connection-a",
            "metadata": credential_metadata() if metadata is None else metadata,
            "secret": location(sut) if secret == "default" else secret,
            **changes,
        }
    )


def secret_document(custody):
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {
            "name": SECRET_NAME,
            "namespace": NAMESPACE,
            "uid": SECRET_UID,
            "resourceVersion": "117",
        },
        "type": "Opaque",
        "immutable": True,
        "data": {SECRET_KEY: base64.b64encode(custody.value.encode()).decode("ascii")},
    }


class ObserveHTTP(httpx.MockTransport):
    """Replace only HTTP I/O; do not retain request bearer tokens or responses."""

    def __init__(self, custody, response=None, *, handler=None):
        self.calls = []
        self.close_calls = 0

        async def observed(request):
            self.calls.append(
                {
                    "method": request.method,
                    "url": str(request.url),
                    "body": request.content,
                    "timeout": request.extensions.get("timeout"),
                }
            )
            actual = request.headers.get("authorization", "")
            if not hmac.compare_digest(actual, "Bearer " + custody.token):
                pytest.fail("Resolver did not send the admitted service-account bearer")
            if handler is not None:
                return await handler(request)
            value = secret_document(custody) if response is None else response
            return httpx.Response(200, json=value)

        super().__init__(observed)

    async def aclose(self):
        self.close_calls += 1
        await super().aclose()


def assert_no_disclosure(custody, text):
    # Boolean assertion avoids pytest's secret-value comparison rendering.
    assert not any(value in text for value in (custody.value, custody.token))


def assert_released(material, custody):
    try:
        value = material.client_secret
    except (AttributeError, ValueError, RuntimeError):
        return
    assert value is None or value == ""
    assert_no_disclosure(custody, repr(material))


async def borrow_once(sut, custody, transport, current=None, *, now=NOW, profile=None):
    resolver = sut.KubernetesCredentialResolver(custody.config, transport=transport)
    try:
        async with resolver.borrow(
            binding(sut) if current is None else current,
            profile=approved_profile() if profile is None else profile,
            now=now,
        ) as material:
            assert isinstance(material.client_secret, str)
            if not hmac.compare_digest(material.client_secret, custody.value):
                pytest.fail("Resolver borrowed different credential bytes")
            assert_no_disclosure(custody, repr(material) + str(material))
            with pytest.raises(TypeError):
                json.dumps(material)
        assert_released(material, custody)
        return material
    finally:
        await resolver.close()


def test_exact_namespaced_get_and_borrowed_secret(sut, custody, caplog):
    transport = ObserveHTTP(custody)
    asyncio.run(borrow_once(sut, custody, transport))
    assert len(transport.calls) == 1
    request = transport.calls[0]
    assert request["method"] == "GET"
    assert (
        request["url"] == API_ORIGIN + "/api/v1/namespaces/" + NAMESPACE + "/secrets/" + SECRET_NAME
    )
    assert request["body"] == b""
    timeouts = request["timeout"]
    assert isinstance(timeouts, dict)
    assert set(timeouts) == {"connect", "read", "write", "pool"}
    assert all(
        type(value) in (int, float) and math.isfinite(value) and value > 0
        for value in timeouts.values()
    )
    assert transport.close_calls >= 1
    assert_no_disclosure(custody, caplog.text)


@pytest.mark.parametrize("status", ["absent", "staged", "revoked", "uncertain"])
def test_unready_status_denied_before_lookup(sut, custody, status, caplog):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError) as denied:
            current = binding(sut, metadata=credential_metadata(status=status))
            await borrow_once(sut, custody, transport, current)
        assert_no_disclosure(custody, str(denied.value))

    asyncio.run(trial())
    assert transport.calls == []
    assert_no_disclosure(custody, caplog.text)


@pytest.mark.parametrize(
    "expiry",
    [None, "", "not-a-date", "2026-01-02T12:00:00", "2026-01-02T11:59:59Z", "2026-01-02T12:00:00Z"],
    ids=["unknown", "empty", "malformed", "naive", "expired", "equal-now"],
)
def test_expiry_is_required_strict_and_future_before_lookup(sut, custody, expiry):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            current = binding(sut, metadata=credential_metadata(expires_at=expiry))
            await borrow_once(sut, custody, transport, current)

    asyncio.run(trial())
    assert transport.calls == []


@pytest.mark.parametrize("generation", [-1, True, False, 7.0, "7", None, 6, 8])
def test_location_generation_must_be_exact_integer_match(sut, custody, generation):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            current = binding(sut, secret=location(sut, credential_generation=generation))
            await borrow_once(sut, custody, transport, current)

    asyncio.run(trial())
    assert transport.calls == []


@pytest.mark.parametrize("generation", [-1, True, False, 7.0, "7", None])
def test_metadata_generation_never_coerces(sut, custody, generation):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            current = binding(sut, metadata=credential_metadata(credential_generation=generation))
            await borrow_once(sut, custody, transport, current)

    asyncio.run(trial())
    assert transport.calls == []


@pytest.mark.parametrize(
    "namespace", ["other-namespace", "", "aep-login/../default", "aep-login?watch=true"]
)
def test_namespace_cannot_escape_admitted_runtime(sut, custody, namespace):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            current = binding(sut, secret=location(sut, namespace=namespace))
            await borrow_once(sut, custody, transport, current)

    asyncio.run(trial())
    assert transport.calls == []


@pytest.mark.parametrize(
    "name",
    ["", "../other", "name/extra", "name?watch=1", "name#fragment", "name%2fother", "name\nheader"],
)
def test_secret_name_cannot_change_exact_get_target(sut, custody, name):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            current = binding(sut, secret=location(sut, name=name))
            await borrow_once(sut, custody, transport, current)

    asyncio.run(trial())
    assert transport.calls == []


@pytest.mark.parametrize(
    "keys",
    [
        {},
        {"client_secret": ""},
        {"password": SECRET_KEY},
        {"client_secret": SECRET_KEY, "private_key": "key"},
    ],
)
def test_binding_key_shape_is_exact(sut, custody, keys):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            current = binding(sut, secret=location(sut, data_keys=keys))
            await borrow_once(sut, custody, transport, current)

    asyncio.run(trial())
    assert transport.calls == []


def test_absent_secret_reference_has_no_fallback_or_http(sut, custody):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            current = binding(sut, secret=None)
            await borrow_once(sut, custody, transport, current)

    asyncio.run(trial())
    assert transport.calls == []


def test_certificate_metadata_denied_for_delivered_secret_profile_before_http(sut, custody):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            current = binding(
                sut,
                metadata=credential_metadata(
                    method="certificate",
                    expires_at_source="certificate",
                    certificate_sha256="2" * 64,
                ),
            )
            await borrow_once(sut, custody, transport, current)

    asyncio.run(trial())
    assert transport.calls == []


@pytest.mark.parametrize("value", [None, {}, "approved", True])
def test_unapproved_profile_inputs_denied_before_http(sut, custody, value):
    transport = ObserveHTTP(custody)

    async def trial():
        resolver = sut.KubernetesCredentialResolver(custody.config, transport=transport)
        try:
            with pytest.raises(sut.LoginContractError):
                async with resolver.borrow(binding(sut), profile=value, now=NOW):
                    pytest.fail("An unapproved profile yielded credential material")
        finally:
            await resolver.close()

    asyncio.run(trial())
    assert transport.calls == []


@pytest.mark.parametrize("field", list(credential_metadata()))
def test_each_metadata_field_required(sut, custody, field):
    transport = ObserveHTTP(custody)

    async def trial():
        value = credential_metadata()
        del value[field]
        with pytest.raises(sut.LoginContractError):
            await borrow_once(sut, custody, transport, binding(sut, metadata=value))

    asyncio.run(trial())
    assert transport.calls == []


def test_unknown_metadata_fields_denied_before_http(sut, custody):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            current = binding(sut, metadata=credential_metadata(legacy_secret_value="forbidden"))
            await borrow_once(sut, custody, transport, current)

    asyncio.run(trial())
    assert transport.calls == []


@pytest.mark.parametrize(
    "change",
    [
        "namespace",
        "name",
        "uid",
        "mutable",
        "immutable-int",
        "immutable-missing",
        "data-missing",
        "key-missing",
        "extra-key",
        "wrong-kind",
        "wrong-api",
        "stringData",
        "bad-base64",
        "non-string",
        "invalid-utf8",
        "empty-value",
    ],
)
def test_actual_secret_parser_denies_mismatched_or_malformed_response(sut, custody, change, caplog):
    document = secret_document(custody)
    if change in {"namespace", "name", "uid"}:
        document["metadata"][change] = "different-object"
    elif change == "mutable":
        document["immutable"] = False
    elif change == "immutable-int":
        document["immutable"] = 1
    elif change == "immutable-missing":
        del document["immutable"]
    elif change == "data-missing":
        del document["data"]
    elif change == "key-missing":
        document["data"] = {}
    elif change == "extra-key":
        document["data"]["unexpected"] = "eA=="
    elif change == "wrong-kind":
        document["kind"] = "ConfigMap"
    elif change == "wrong-api":
        document["apiVersion"] = "other/v1"
    elif change == "stringData":
        del document["data"]
        document["stringData"] = {SECRET_KEY: custody.value}
    elif change == "bad-base64":
        document["data"][SECRET_KEY] = "%%%invalid%%%"
    elif change == "non-string":
        document["data"][SECRET_KEY] = 123
    elif change == "invalid-utf8":
        document["data"][SECRET_KEY] = base64.b64encode(b"\xff\xfe").decode("ascii")
    else:
        document["data"][SECRET_KEY] = ""
    transport = ObserveHTTP(custody, response=document)

    async def trial():
        with pytest.raises(sut.LoginContractError) as denied:
            await borrow_once(sut, custody, transport)
        assert_no_disclosure(custody, str(denied.value) + repr(denied.value))

    asyncio.run(trial())
    assert len(transport.calls) == 1
    assert transport.close_calls >= 1
    assert_no_disclosure(custody, caplog.text)


@pytest.mark.parametrize("status", [301, 302, 307, 308, 401, 403, 404, 429, 500, 503])
def test_redirect_or_failed_get_never_retries_and_does_not_disclose_body(
    sut, custody, status, caplog
):
    async def reply(request):
        return httpx.Response(
            status,
            content=custody.value.encode(),
            headers={"Location": "https://foreign.example.invalid/stolen"},
        )

    transport = ObserveHTTP(custody, handler=reply)

    async def trial():
        with pytest.raises(sut.LoginContractError) as denied:
            await borrow_once(sut, custody, transport)
        assert_no_disclosure(custody, str(denied.value))

    asyncio.run(trial())
    assert len(transport.calls) == 1
    assert transport.close_calls >= 1
    assert_no_disclosure(custody, caplog.text)


@pytest.mark.parametrize("kind", ["timeout", "connect"])
def test_transport_failure_has_static_error_and_no_automatic_retry(sut, custody, kind, caplog):
    async def failed(request):
        failure = httpx.ReadTimeout if kind == "timeout" else httpx.ConnectError
        raise failure(custody.value, request=request)

    transport = ObserveHTTP(custody, handler=failed)

    async def trial():
        with pytest.raises(sut.LoginContractError) as denied:
            await borrow_once(sut, custody, transport)
        assert_no_disclosure(custody, str(denied.value) + repr(denied.value))

    asyncio.run(trial())
    assert len(transport.calls) == 1
    assert transport.close_calls >= 1
    assert_no_disclosure(custody, caplog.text)


def test_borrow_does_not_cache_credentials_across_contexts(sut, custody):
    transport = ObserveHTTP(custody)

    async def trial():
        resolver = sut.KubernetesCredentialResolver(custody.config, transport=transport)
        try:
            for _ in range(2):
                async with resolver.borrow(
                    binding(sut), profile=approved_profile(), now=NOW
                ) as material:
                    assert hmac.compare_digest(material.client_secret, custody.value)
                assert_released(material, custody)
        finally:
            await resolver.close()
            await resolver.close()

    asyncio.run(trial())
    assert len(transport.calls) == 2


def test_context_failure_releases_borrowed_references(sut, custody, caplog):
    transport = ObserveHTTP(custody)

    class ConsumerFailure(Exception):
        pass

    async def trial():
        resolver = sut.KubernetesCredentialResolver(custody.config, transport=transport)
        try:
            with pytest.raises(ConsumerFailure):
                async with resolver.borrow(
                    binding(sut), profile=approved_profile(), now=NOW
                ) as material:
                    assert hmac.compare_digest(material.client_secret, custody.value)
                    raise ConsumerFailure("Consumer stopped")
            assert_released(material, custody)
        finally:
            await resolver.close()

    asyncio.run(trial())
    assert transport.close_calls >= 1
    assert_no_disclosure(custody, caplog.text)


def test_cancelled_borrow_context_releases_material(sut, custody):
    transport = ObserveHTTP(custody)

    async def trial():
        resolver = sut.KubernetesCredentialResolver(custody.config, transport=transport)
        entered = asyncio.Event()
        held = []

        async def consumer():
            async with resolver.borrow(
                binding(sut), profile=approved_profile(), now=NOW
            ) as material:
                held.append(material)
                entered.set()
                await asyncio.Future()

        task = asyncio.create_task(consumer())
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert len(held) == 1
            assert_released(held[0], custody)
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await resolver.close()

    asyncio.run(trial())
    assert transport.close_calls >= 1


def test_binding_detaches_nested_input_and_records_are_immutable(sut, custody):
    metadata = credential_metadata()
    keys = {"client_secret": SECRET_KEY}
    current_location = location(sut, data_keys=keys)
    current = binding(sut, metadata=metadata, secret=current_location)
    metadata["status"] = "revoked"
    keys["client_secret"] = "substituted"
    with pytest.raises((AttributeError, TypeError)):
        current.tenant_id = "different-tenant"
    with pytest.raises((AttributeError, TypeError)):
        current_location.uid = "different-uid"
    transport = ObserveHTTP(custody)
    asyncio.run(borrow_once(sut, custody, transport, current))
    assert len(transport.calls) == 1


def test_naive_verification_time_denied_before_http(sut, custody):
    transport = ObserveHTTP(custody)

    async def trial():
        with pytest.raises(sut.LoginContractError):
            await borrow_once(sut, custody, transport, now=NOW.replace(tzinfo=None))

    asyncio.run(trial())
    assert transport.calls == []


def test_response_invalid_json_is_static_nonsecret_denial(sut, custody, caplog):
    async def reply(request):
        return httpx.Response(200, content=b"{" + custody.value.encode())

    transport = ObserveHTTP(custody, handler=reply)

    async def trial():
        with pytest.raises(sut.LoginContractError) as denied:
            await borrow_once(sut, custody, transport)
        assert_no_disclosure(custody, str(denied.value))

    asyncio.run(trial())
    assert len(transport.calls) == 1
    assert_no_disclosure(custody, caplog.text)


# Exact private interface v2 bounds. These unit transport observations do not
# qualify TLS, network latency, production Kubernetes custody or RBAC.
RESPONSE_LIMIT_BYTES = 65_536
MATERIAL_LIMIT_BYTES = 4_096
OPERATION_LIMIT_SECONDS = 3.0
SCHEDULER_GRACE_SECONDS = 0.5
OUTER_WATCHDOG_SECONDS = 5.0


class ObservedBody(httpx.AsyncByteStream):
    """Expose consumed chunks and closure without retaining secrets in reports."""

    def __init__(self, chunks, *, deny_pull_after=None):
        self.chunks = tuple(chunks)
        self.deny_pull_after = deny_pull_after
        self.pulls = 0
        self.delivered_bytes = 0
        self.closed = False
        self.exhausted = False
        self.overread = False

    async def __aiter__(self):
        for chunk in self.chunks:
            self.pulls += 1
            if self.deny_pull_after is not None and self.pulls > self.deny_pull_after:
                self.overread = True
                raise AssertionError("Resolver requested bytes after the response limit")
            self.delivered_bytes += len(chunk)
            yield chunk
        self.exhausted = True

    async def aclose(self):
        self.closed = True


def padded_response(custody, size):
    payload = json.dumps(secret_document(custody), separators=(",", ":")).encode("utf-8")
    assert len(payload) < size
    # JSON permits trailing whitespace. This varies response bytes independently
    # of the valid, much smaller decoded credential and exact object metadata.
    return payload + b" " * (size - len(payload))


@pytest.mark.parametrize("size", [RESPONSE_LIMIT_BYTES - 1, RESPONSE_LIMIT_BYTES])
def test_streaming_response_accepts_below_and_at_exact_byte_limit(sut, custody, size):
    payload = padded_response(custody, size)
    body = ObservedBody((payload[:17], payload[17:]))

    async def reply(request):
        return httpx.Response(200, stream=body, headers={"Content-Type": "application/json"})

    transport = ObserveHTTP(custody, handler=reply)
    asyncio.run(borrow_once(sut, custody, transport))
    assert len(transport.calls) == 1
    assert body.delivered_bytes == size
    assert body.exhausted and body.closed
    assert transport.close_calls >= 1


@pytest.mark.parametrize("layout", ["single_chunk", "crossing_chunk"])
@pytest.mark.parametrize("advertisement", ["missing", "underreported", "accurate"])
def test_streaming_response_rejects_one_byte_over_without_reading_tail(
    sut, custody, layout, advertisement, caplog
):
    payload = padded_response(custody, RESPONSE_LIMIT_BYTES + 1)
    chunks = (payload,) if layout == "single_chunk" else (payload[:-1], payload[-1:])
    # The poisoned third/second pull detects an eager aread/get implementation:
    # denial after reading the full response cannot satisfy bounded streaming.
    body = ObservedBody((*chunks, b"forbidden-tail"), deny_pull_after=len(chunks))
    headers = {"Content-Type": "application/json"}
    if advertisement != "missing":
        headers["Content-Length"] = "1" if advertisement == "underreported" else str(len(payload))

    async def reply(request):
        return httpx.Response(200, stream=body, headers=headers)

    transport = ObserveHTTP(custody, handler=reply)

    async def trial():
        with pytest.raises(sut.LoginContractError) as denied:
            await borrow_once(sut, custody, transport)
        assert_no_disclosure(custody, str(denied.value) + repr(denied.value))

    asyncio.run(trial())
    assert len(transport.calls) == 1
    assert not body.overread
    assert body.pulls <= len(chunks)
    assert body.delivered_bytes <= RESPONSE_LIMIT_BYTES + 1
    assert body.closed
    assert transport.close_calls >= 1
    assert_no_disclosure(custody, caplog.text)


async def borrow_expected_bytes(sut, custody, transport, expected):
    resolver = sut.KubernetesCredentialResolver(custody.config, transport=transport)
    try:
        async with resolver.borrow(binding(sut), profile=approved_profile(), now=NOW) as material:
            value = material.client_secret
            assert isinstance(value, str)
            # compare_digest(str, str) accepts ASCII only. UTF-8 bytes preserve
            # the precise material under test without altering existing cases.
            if not hmac.compare_digest(value.encode("utf-8"), expected):
                pytest.fail("Borrowed material changed its decoded bytes")
            assert_no_disclosure(custody, repr(material) + str(material))
        assert_released(material, custody)
    finally:
        await resolver.close()


@pytest.mark.parametrize("size", [MATERIAL_LIMIT_BYTES - 1, MATERIAL_LIMIT_BYTES])
@pytest.mark.parametrize("encoding", ["ascii", "multibyte_utf8"])
def test_decoded_material_accepts_below_and_at_exact_byte_limit(sut, custody, size, encoding):
    width = 1 if encoding == "ascii" else 2
    unit = "x" if width == 1 else "\u00e9"
    value = unit * (size // width) + "x" * (size % width)
    synthetic_fixture_reference = custody.token
    sample = Custody(config=custody.config, token=synthetic_fixture_reference, value=value)
    expected = value.encode("utf-8")
    assert len(expected) == size
    transport = ObserveHTTP(sample)
    asyncio.run(borrow_expected_bytes(sut, sample, transport, expected))
    assert len(transport.calls) == 1
    assert transport.close_calls >= 1


@pytest.mark.parametrize("encoding", ["ascii", "multibyte_utf8"])
def test_decoded_material_rejects_one_byte_over_limit(sut, custody, encoding, caplog):
    size = MATERIAL_LIMIT_BYTES + 1
    width = 1 if encoding == "ascii" else 2
    unit = "x" if width == 1 else "\u00e9"
    value = unit * (size // width) + "x" * (size % width)
    synthetic_fixture_reference = custody.token
    sample = Custody(config=custody.config, token=synthetic_fixture_reference, value=value)
    expected = value.encode("utf-8")
    assert len(expected) == size
    if encoding == "multibyte_utf8":
        assert len(value) < MATERIAL_LIMIT_BYTES
    transport = ObserveHTTP(sample)

    async def trial():
        with pytest.raises(sut.LoginContractError) as denied:
            await borrow_expected_bytes(sut, sample, transport, expected)
        assert_no_disclosure(sample, str(denied.value) + repr(denied.value))

    asyncio.run(trial())
    assert len(transport.calls) == 1
    assert transport.close_calls >= 1
    assert_no_disclosure(sample, caplog.text)


def test_request_phase_timeouts_are_within_three_second_operation_budget(sut, custody):
    transport = ObserveHTTP(custody)
    asyncio.run(borrow_once(sut, custody, transport))
    assert len(transport.calls) == 1
    timeouts = transport.calls[0]["timeout"]
    assert isinstance(timeouts, dict)
    assert set(timeouts) == {"connect", "read", "write", "pool"}
    assert all(
        type(value) in (int, float)
        and math.isfinite(value)
        and 0 < value <= OPERATION_LIMIT_SECONDS
        for value in timeouts.values()
    )


class DeadlineBody(httpx.AsyncByteStream):
    """Actual coroutine stalls/trickle, never a fake resolver or injected clock."""

    def __init__(self, payload, *, trickle):
        self.payload = payload
        self.trickle = trickle
        self.closed = False
        self.cancelled = False
        self.delivered_chunks = 0

    async def __aiter__(self):
        try:
            if not self.trickle:
                yield self.payload[:1]
                self.delivered_chunks += 1
                await asyncio.Event().wait()
            else:
                # Each gap is less than three seconds. A per-read timeout alone
                # would allow the complete valid JSON after the total deadline.
                step = (len(self.payload) + 3) // 4
                for offset in range(0, len(self.payload), step):
                    await asyncio.sleep(0.85)
                    self.delivered_chunks += 1
                    yield self.payload[offset : offset + step]
        except asyncio.CancelledError:
            self.cancelled = True
            raise

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize("phase", ["response_headers", "response_body", "trickle_body"])
def test_whole_operation_deadline_covers_headers_and_streaming(sut, custody, phase, caplog):
    payload = json.dumps(secret_document(custody), separators=(",", ":")).encode("utf-8")
    body = DeadlineBody(payload, trickle=phase == "trickle_body")
    header_observation = {"cancelled": False}

    async def reply(request):
        if phase == "response_headers":
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                header_observation["cancelled"] = True
                raise
        if phase == "trickle_body":
            await asyncio.sleep(0.2)
        return httpx.Response(200, stream=body, headers={"Content-Type": "application/json"})

    transport = ObserveHTTP(custody, handler=reply)

    async def trial():
        resolver = sut.KubernetesCredentialResolver(custody.config, transport=transport)

        async def operation():
            async with resolver.borrow(binding(sut), profile=approved_profile(), now=NOW):
                pytest.fail("A stalled or over-deadline response yielded material")

        try:
            started = asyncio.get_running_loop().time()
            with pytest.raises(sut.LoginContractError) as denied:
                # The five-second watchdog is a test safety bound, not a product
                # allowance. Its TimeoutError cannot satisfy LoginContractError.
                await asyncio.wait_for(operation(), timeout=OUTER_WATCHDOG_SECONDS)
            elapsed = asyncio.get_running_loop().time() - started
            assert elapsed <= OPERATION_LIMIT_SECONDS + SCHEDULER_GRACE_SECONDS
            assert_no_disclosure(custody, str(denied.value) + repr(denied.value))
        finally:
            await resolver.close()

    asyncio.run(trial())
    assert len(transport.calls) == 1
    if phase == "response_headers":
        assert header_observation["cancelled"]
    else:
        assert body.cancelled and body.closed
        assert body.delivered_chunks < 4
    assert transport.close_calls >= 1
    assert_no_disclosure(custody, caplog.text)


def test_mid_stream_failure_closes_body_and_has_static_denial(sut, custody, caplog):
    class FailingBody(httpx.AsyncByteStream):
        def __init__(self):
            self.closed = False
            self.yielded = 0

        async def __aiter__(self):
            self.yielded += 1
            yield b"{"
            raise httpx.ReadError(custody.value)

        async def aclose(self):
            self.closed = True

    body = FailingBody()

    async def reply(request):
        return httpx.Response(200, stream=body, headers={"Content-Type": "application/json"})

    transport = ObserveHTTP(custody, handler=reply)

    async def trial():
        with pytest.raises(sut.LoginContractError) as denied:
            await borrow_once(sut, custody, transport)
        assert_no_disclosure(custody, str(denied.value) + repr(denied.value))

    asyncio.run(trial())
    assert len(transport.calls) == 1
    assert body.yielded == 1 and body.closed
    assert transport.close_calls >= 1
    assert_no_disclosure(custody, caplog.text)
