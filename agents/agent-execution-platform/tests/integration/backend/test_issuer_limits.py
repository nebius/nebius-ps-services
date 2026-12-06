"""Controlled resolver/stream trials; no DNS, provider, or external network."""

import asyncio
import hashlib
import importlib.util
import threading
import time
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock
from urllib.parse import urlsplit

import certifi
import httpx
import pytest
from fastapi import HTTPException
from starlette.datastructures import QueryParams

from ai_support import api, auth, security
from ai_support.issuer_resolver import ResolverPool
from ai_support.security import IssuerHTTP

PROJECT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "aep_issuer_limits_foundation", PROJECT / "tests/fixtures/foundation.py"
)
assert SPEC and SPEC.loader
foundation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(foundation)

pytestmark = pytest.mark.local_network
URL = "https://issuer.example.invalid/metadata"
PUBLIC = "93.184.216.34"


def oidc_discovery_metadata(profile):
    """The exact discovery bytes approved by this synthetic fixture."""
    return {
        "issuer": profile["issuer"],
        "authorization_endpoint": profile["authorization_endpoint"],
        "token_endpoint": profile["token_endpoint"],
        "jwks_uri": profile["jwks_uri"],
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic"],
        "code_challenge_methods_supported": ["S256"],
        "authorization_response_iss_parameter_supported": True,
        "claims_supported": ["iss", "sub", "aud", "exp", "iat", "nonce", "auth_time"],
    }


def approved_profile_mapping(endpoint=URL):
    from ai_support.contracts import canonical_json

    parsed = urlsplit(endpoint)
    issuer = parsed.scheme + "://" + parsed.netloc
    profile = {
        "profile_id": "issuer-limit-synthetic",
        "issuer": issuer,
        "authorization_endpoint": issuer + "/authorize",
        "token_endpoint": issuer + "/token",
        "jwks_uri": endpoint,
        "client_auth_method": "client_secret_basic",
        "id_token_algorithms": ["RS256"],
        "authorization_response_iss_supported": True,
        "pkce_s256": True,
        "auth_time_max_age": True,
        "metadata_digest": "0" * 64,
        "client_assertion_algorithm": None,
    }
    profile["metadata_digest"] = hashlib.sha256(
        canonical_json(oidc_discovery_metadata(profile))
    ).hexdigest()
    return profile


def approved_profile(endpoint=URL):
    from ai_support.oidc_profile import OIDCProfile

    return OIDCProfile.from_mapping(approved_profile_mapping(endpoint))


class Stream(httpx.AsyncByteStream):
    def __init__(self, chunks, delay=0):
        self.chunks = chunks
        self.delay = delay
        self.delivered = 0
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            if self.delay:
                await asyncio.sleep(self.delay)
            self.delivered += 1
            yield chunk

    async def aclose(self):
        self.closed = True


async def wait_until(predicate):
    async with asyncio.timeout(2):
        while not predicate():
            await asyncio.sleep(0.005)


def test_dns_timeout_keeps_all_four_slots_until_actual_completion(monkeypatch):
    monkeypatch.setattr(security, "ISSUER_TIMEOUT_SECONDS", 0.1)
    release = Event()
    entered = [Event() for _ in range(4)]

    def resolve(host):
        entered[int(host.split(".")[0])].set()
        assert release.wait(5)
        return [PUBLIC]

    async def trial():
        handler = Mock(return_value=httpx.Response(200, content=b"{}"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            issuer = IssuerHTTP(client, resolve)
            tasks = [
                asyncio.create_task(
                    issuer.request(
                        "GET",
                        profile=approved_profile(f"https://{i}.example.invalid/"),
                        purpose="jwks",
                    )
                )
                for i in range(4)
            ]
            try:
                await wait_until(lambda: all(event.is_set() for event in entered))
                assert issuer.resolver.pending_count == ResolverPool.CAPACITY == 4
                with pytest.raises(httpx.PoolTimeout):
                    await issuer.request("GET", profile=approved_profile(), purpose="jwks")
                outcomes = await asyncio.gather(*tasks, return_exceptions=True)
                assert all(isinstance(outcome, httpx.TimeoutException) for outcome in outcomes)
                assert issuer.resolver.pending_count == 4
                with pytest.raises(httpx.PoolTimeout):
                    await issuer.request("GET", profile=approved_profile(), purpose="jwks")
                assert issuer.close() == 4
                with pytest.raises(httpx.PoolTimeout):
                    await issuer.request("GET", profile=approved_profile(), purpose="jwks")
                handler.assert_not_called()
            finally:
                release.set()
                await asyncio.gather(*tasks, return_exceptions=True)
                await wait_until(lambda: issuer.resolver.pending_count == 0)
                assert issuer.close() == 0
            handler.assert_not_called()

    asyncio.run(trial())


def test_caller_cancellation_does_not_release_running_dns():
    release, entered = Event(), Event()

    def resolve(_host):
        entered.set()
        assert release.wait(5)
        return [PUBLIC]

    async def trial():
        pool = ResolverPool(resolve)
        task = asyncio.create_task(pool.resolve("issuer.example.invalid"))
        try:
            await wait_until(entered.is_set)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert pool.pending_count == 1
            assert pool.close() == 1
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
            await wait_until(lambda: pool.pending_count == 0)
            assert pool.close() == 0

    asyncio.run(trial())


def test_trickling_body_cannot_extend_actual_three_second_deadline():
    async def trial():
        stream = Stream([b" "] * 12 + [b"{}"], delay=0.4)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))
        ) as client:
            issuer = IssuerHTTP(client, lambda _: [PUBLIC])
            started = asyncio.get_running_loop().time()
            try:
                with pytest.raises(httpx.TimeoutException):
                    await issuer.request("GET", profile=approved_profile(), purpose="jwks")
                elapsed = asyncio.get_running_loop().time() - started
                assert 2.8 <= elapsed < 4
                assert 1 < stream.delivered < len(stream.chunks)
                assert stream.closed
            finally:
                assert issuer.close() == 0

    asyncio.run(trial())


def test_dns_and_body_spend_one_deadline(monkeypatch):
    monkeypatch.setattr(security, "ISSUER_TIMEOUT_SECONDS", 0.12)

    def resolve(_host):
        time.sleep(0.07)
        return [PUBLIC]

    async def trial():
        stream = Stream([b"{}"], delay=0.08)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))
        ) as client:
            issuer = IssuerHTTP(client, resolve)
            try:
                with pytest.raises(httpx.TimeoutException):
                    await issuer.request("GET", profile=approved_profile(), purpose="jwks")
                assert stream.delivered == 0
                assert stream.closed
            finally:
                assert issuer.close() == 0

    asyncio.run(trial())


@pytest.mark.parametrize("extra", [0, 1])
def test_exact_response_byte_boundary_before_appending(extra):
    async def trial():
        stream = Stream([b" " * (security.ISSUER_RESPONSE_BYTES - 2), b"{}" + b" " * extra])
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=stream))
        ) as client:
            issuer = IssuerHTTP(client, lambda _: [PUBLIC])
            try:
                if extra:
                    with pytest.raises(ValueError, match="exceeds limit"):
                        await issuer.request("GET", profile=approved_profile(), purpose="jwks")
                else:
                    assert (
                        await issuer.request("GET", profile=approved_profile(), purpose="jwks")
                        == {}
                    )
                assert stream.closed
            finally:
                assert issuer.close() == 0

    asyncio.run(trial())


@pytest.mark.parametrize("boundary", ["transport", "parse"])
def test_noncooperative_synchronous_work_cannot_return_late_success(monkeypatch, boundary):
    monkeypatch.setattr(security, "ISSUER_TIMEOUT_SECONDS", 0.03)
    original_loads = security.json.loads

    def handler(_request):
        if boundary == "transport":
            time.sleep(0.06)
        return httpx.Response(200, content=b"{}")

    def loads(value):
        time.sleep(0.06)
        return original_loads(value)

    profile = approved_profile()

    async def trial():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            issuer = IssuerHTTP(client, lambda _: [PUBLIC])
            if boundary == "parse":
                monkeypatch.setattr(security.json, "loads", loads)
            try:
                with pytest.raises(httpx.TimeoutException):
                    await issuer.request("GET", profile=profile, purpose="jwks")
            finally:
                assert issuer.close() == 0

    asyncio.run(trial())


@pytest.mark.parametrize("production", [False, True])
def test_redirects_are_denied_on_injected_and_pinned_paths(monkeypatch, production):
    async def trial():
        requests, configurations = [], []

        def handler(request):
            requests.append(request)
            return httpx.Response(302, headers={"Location": "https://other.example.invalid/"})

        original_client = httpx.AsyncClient

        def factory(**options):
            configurations.append(options)
            return original_client(transport=httpx.MockTransport(handler), **options)

        async with original_client(
            transport=httpx.MockTransport(handler), follow_redirects=True
        ) as injected:
            if production:
                monkeypatch.setattr(security.httpx, "AsyncClient", factory)
            issuer = IssuerHTTP(None if production else injected, lambda _: [PUBLIC])
            try:
                with pytest.raises(ValueError, match="request rejected"):
                    await issuer.request("GET", profile=approved_profile(), purpose="jwks")
                assert len(requests) == 1
                if production:
                    assert requests[0].url.host == PUBLIC
                    assert requests[0].headers["host"] == "issuer.example.invalid"
                    assert requests[0].extensions["sni_hostname"] == "issuer.example.invalid"
                    assert configurations[0]["trust_env"] is False
                    assert configurations[0]["follow_redirects"] is False
                    assert configurations[0].get("verify", True) is True
                else:
                    assert requests[0].url.host == "issuer.example.invalid"
            finally:
                assert issuer.close() == 0

    asyncio.run(trial())


def test_each_request_revalidates_dns_before_http():
    async def trial():
        resolver = Mock(side_effect=[[PUBLIC], ["127.0.0.1"]])
        handler = Mock(return_value=httpx.Response(200, content=b"{}"))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            issuer = IssuerHTTP(client, resolver)
            try:
                assert await issuer.request("GET", profile=approved_profile(), purpose="jwks") == {}
                with pytest.raises(ValueError, match="not public"):
                    await issuer.request("GET", profile=approved_profile(), purpose="jwks")
                assert resolver.call_count == 2
                assert handler.call_count == 1
            finally:
                assert issuer.close() == 0

    asyncio.run(trial())


def test_resolver_error_uses_safe_dependency_exception():
    def unavailable(_host):
        raise OSError("Controlled DNS failure")

    async def trial():
        issuer = IssuerHTTP(None, unavailable)
        try:
            with pytest.raises(httpx.ConnectError, match="Issuer resolution failed"):
                await issuer.request("GET", profile=approved_profile(), purpose="jwks")
        finally:
            assert issuer.close() == 0

    asyncio.run(trial())


def test_application_closes_resolver_and_maps_timeout_and_saturation(monkeypatch, caplog, tmp_path):
    pools = {}

    def pool_factory(binding, name, **_options):
        pool = MagicMock()
        pool.connection.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = (
            name + "_runtime",
            name,
            False,
            False,
        )
        pools[name] = pool
        return pool

    issuer = Mock(close=Mock(return_value=1))
    monkeypatch.setattr(api, "DomainPool", pool_factory)
    monkeypatch.setattr(api, "IssuerHTTP", Mock(return_value=issuer))
    app = api.create_app(
        {
            "deployment_id": "test",
            "public_origin": "https://application.example.invalid",
            "contracts_dir": str(Path(__file__).resolve().parents[3] / "docs/contracts"),
            "database_urls": {"application_db": "application_db"},
            "database_binding": {
                "database_name": "application_db",
                "runtime_role": "application_db_runtime",
                "owner_role": "application_db_owner",
                "migration_role": "application_db_migration",
                "cluster_binding_id": "fixture",
                "pool_limit": 2,
                "migration_ledger": "aep.application_migrations",
                "object_namespace": "application-artifacts",
                "runtime_secret_ref": "app-runtime",
                "migration_secret_ref": "app-migration",
                "runtime_database_access": ["application_db"],
                "migration_database_access": ["application_db"],
            },
            "session_secret": bytes(range(32)),
            **foundation.login_runtime_settings(
                tmp_path / "login-runtime",
                ca_file=Path(certifi.where()),
                api_origin="https://127.0.0.1:9",
            ),
        },
        cancel_event=threading.Event(),
    )

    async def trial():
        async with app.router.lifespan_context(app):
            for error in (httpx.TimeoutException("deadline"), httpx.PoolTimeout("saturated")):
                response = await app.exception_handlers[httpx.HTTPError](None, error)
                assert response.status_code == 503
                assert b"dependency_unavailable" in response.body
                assert b"deadline" not in response.body
                assert b"saturated" not in response.body
            issuer.close.assert_not_called()

    asyncio.run(trial())
    issuer.close.assert_called_once_with()
    assert "retains 1 running DNS jobs" in caplog.text
    for pool in pools.values():
        pool.close.assert_called_once_with()


@pytest.mark.parametrize("count", [32, 33])
def test_callback_key_cardinality_precedes_key_decode_and_identity_effects(monkeypatch, count):
    from ai_support.login_freshness import PinnedRecoveryGeneration

    domain = SimpleNamespace(pool=MagicMock(), secret=object())
    db = domain.pool.connection.return_value.__enter__.return_value
    profile = approved_profile_mapping()
    now = datetime.now(UTC)
    connection = {
        "tenant_id": "tenant",
        "identity_provider_id": "provider",
        "display_name": "Isolated key-cardinality predicate",
        "entra_directory_id": None,
        "client_id": "client",
        "issuer": profile["issuer"],
        "redirect_uri": "https://application.example.invalid/auth/callback/provider",
        "scopes": ["openid", "profile", "email"],
        "revision": 1,
        "draft_digest": "0" * 64,
        "active_revision": 1,
        "state": "active",
        "credential": {
            "credential_generation": 1,
            "status": "verified",
            "method": "client_secret",
            "expires_at": (now + timedelta(hours=1)).isoformat(),
            "expires_at_source": "administrator",
            "certificate_sha256": None,
        },
        "test_receipt_id": "predicate-precondition-not-qualification",
        "provider_kind": "oidc",
        "provider_profile_id": profile["profile_id"],
        "metadata_digest": profile["metadata_digest"],
        "first_activated_at": now.isoformat(),
    }
    location = {
        "namespace": "oidc-fixture",
        "name": "client",
        "uid": "predicate-uid",
        "credential_generation": 1,
        "data_keys": {"client_secret": "client-secret"},
    }
    recovery = PinnedRecoveryGeneration(recovery_generation="predicate-generation")

    @asynccontextmanager
    async def borrow(binding, *, profile, now):
        # Only this existing pre-decode predicate substitutes custody. No HTTP,
        # DB identity, session or proof result is supplied or claimed here.
        assert binding.tenant_id == connection["tenant_id"]
        assert binding.identity_provider_id == connection["identity_provider_id"]
        assert binding.secret.uid == location["uid"]
        yield SimpleNamespace(client_secret="material")

    credentials = SimpleNamespace(borrow=borrow, close=AsyncMock())
    domain.recovery = recovery
    transaction = foundation.ordinary_login_payload(
        connection,
        nonce="nonce",
        verifier="v" * 43,
        recovery_generation=recovery.recovery_generation,
        started_at=now,
        expires_at=now + timedelta(minutes=5),
    )
    configuration = (connection, profile, location)
    db.execute.side_effect = [
        Mock(fetchone=Mock(return_value=("purpose-transaction",))),
        Mock(fetchone=Mock(return_value=("transaction", 1, now + timedelta(minutes=5)))),
        Mock(fetchone=Mock(return_value=configuration)),
    ]
    keys = [{"kid": "selected", "kty": "RSA"}] + [{"kid": str(i)} for i in range(count - 1)]
    issuer = SimpleNamespace(
        request=AsyncMock(
            side_effect=[oidc_discovery_metadata(profile), {"id_token": "opaque"}, {"keys": keys}]
        )
    )
    monkeypatch.setattr(auth, "tenant_transaction", lambda *args, **kwargs: nullcontext())
    monkeypatch.setattr(
        auth,
        "unseal",
        Mock(
            side_effect=[
                {"tenant_id": "tenant", "random": "fixture-state"},
                transaction,
                transaction,
            ]
        ),
    )
    monkeypatch.setattr(
        auth.jwt, "get_unverified_header", Mock(return_value={"alg": "RS256", "kid": "selected"})
    )

    class ReachedKeyDecode(Exception):
        pass

    decode = Mock(side_effect=ReachedKeyDecode)
    monkeypatch.setattr(auth.jwt.PyJWK, "from_dict", decode)
    request = SimpleNamespace(
        query_params=QueryParams("state=state&code=code&iss=" + profile["issuer"]),
        cookies={auth.TRANSACTION_COOKIE: "binding"},
    )
    expected = ReachedKeyDecode if count == 32 else HTTPException

    async def trial():
        authentication = auth.Authentication(
            domain, issuer, credentials, "https://application.example.invalid"
        )
        try:
            await authentication.callback(request, "provider")
        finally:
            await authentication.jwks_cache.close()

    with pytest.raises(expected):
        asyncio.run(trial())
    assert decode.call_count == (1 if count == 32 else 0)
    assert db.execute.call_count == 3
    assert (
        db.execute.call_args_list[0].args[0].startswith("SELECT payload FROM aep.oidc_transactions")
    )
    assert db.execute.call_args_list[1].args[0].startswith("DELETE FROM aep.oidc_transactions")
    assert (
        db.execute.call_args_list[2]
        .args[0]
        .startswith("SELECT connection,profile,credential_location")
    )
    assert domain.pool.connection.call_count == 2
    assert all(
        call.args == () and call.kwargs == {} for call in domain.pool.connection.call_args_list
    )
