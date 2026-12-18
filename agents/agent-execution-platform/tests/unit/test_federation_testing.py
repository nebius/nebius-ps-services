"""Fail-closed test admission and authority checks around external operations."""

import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.responses import Response

from ai_support.domain import Domain
from ai_support.federation_drafts.credentials import _mac
from ai_support.federation_drafts.testing import (
    FederationTesting,
    authorization_redirect,
    install_routes,
    utc,
)
from ai_support.login_credentials import SecretLocation


@pytest.mark.parametrize("revision", [True, False, 1.0, "1", None, -1])
def test_non_integer_revision_is_rejected_before_session_or_receipt_lookup(revision):
    domain = SimpleNamespace(session=Mock(side_effect=AssertionError("must not enter DB")))
    owner = FederationTesting(domain, None, None, None, "https://aep.example.invalid")
    with pytest.raises(HTTPException) as error:
        owner.start_transaction(None, "tenant", "provider", {"expected_revision": revision})
    assert error.value.status_code == 422
    domain.session.assert_not_called()


@pytest.mark.parametrize(
    "keys",
    [
        [],
        ["short"],
        ["A" * 15],
        ["A" * 129],
        ["original.retry-key"],
        ["original~retry-key"],
        ["original-retry-key", "original-retry-key"],
        ["é" * 20],
    ],
)
def test_exact_single_ascii_key_precedes_receipt_lookup(keys):
    domain = SimpleNamespace(mutation=Mock(side_effect=AssertionError("must not admit")))
    owner = FederationTesting(domain, None, None, None, "https://aep.example.invalid")
    request = SimpleNamespace(
        headers=Headers(raw=[(b"idempotency-key", key.encode()) for key in keys])
    )
    with pytest.raises(HTTPException) as error:
        owner.authorize(
            None, request, {"governance_permissions": ["tenant.federation.manage"]}, mutation=True
        )
    assert error.value.status_code == 422
    domain.mutation.assert_not_called()


@pytest.mark.parametrize("value", [None, "bad", "2026-12-04T00:00:00", "2026-12-04T00:00:00+01:00"])
def test_deadline_requires_exact_utc(value):
    with pytest.raises(HTTPException):
        utc(value)


def test_revoked_callback_stops_before_any_issuer_or_custody_io():
    issuer = SimpleNamespace(request=AsyncMock())
    custody = SimpleNamespace(observe=Mock())
    owner = FederationTesting(
        None, SimpleNamespace(issuer=issuer), None, custody, "https://aep.example.invalid"
    )
    owner.consume = Mock(side_effect=HTTPException(403))
    with pytest.raises(HTTPException) as error:
        asyncio.run(owner.callback(None, "tenant", "provider", "state"))
    assert error.value.status_code == 403
    issuer.request.assert_not_called()
    custody.observe.assert_not_called()


def test_authority_lost_during_discovery_sends_no_custody_or_token_request():
    issuer = SimpleNamespace(request=AsyncMock(return_value={}))
    custody = SimpleNamespace(observe=Mock())
    owner = FederationTesting(
        None, SimpleNamespace(issuer=issuer), None, custody, "https://aep.example.invalid"
    )
    owner.consume = Mock(
        return_value=({"test_id": "test"}, {}, SimpleNamespace(verify_metadata=Mock()), {}, {})
    )
    owner.recheck_callback = Mock(side_effect=HTTPException(403))
    owner.finish = Mock(side_effect=HTTPException(403))
    with pytest.raises(HTTPException) as error:
        asyncio.run(owner.callback(SimpleNamespace(query_params={}), "tenant", "provider", "state"))
    assert error.value.status_code == 403
    assert issuer.request.call_count == 1
    assert issuer.request.call_args.kwargs["purpose"] == "discovery"
    custody.observe.assert_not_called()
    owner.finish.assert_called_once_with(
        owner.finish.call_args.args[0], "tenant", "provider", "test"
    )


def test_unavailable_test_does_not_rewrite_preexisting_active_candidate_projection():
    owner = FederationTesting(None, None, None, None, "https://aep.example.invalid")
    db = SimpleNamespace(execute=lambda *args: SimpleNamespace(fetchone=lambda: (None,)))
    record = {"state": "active", "test_receipt_id": None, "nested": {"untouched": True}}
    result = owner.project(db, "tenant", "provider", record)
    assert result == record and result is not record and result["nested"] is not record["nested"]


def test_expired_attempt_is_rejected_before_candidate_or_custody_access():
    owner = FederationTesting(None, None, None, None, "https://aep.example.invalid")
    owner.candidate = Mock()
    with pytest.raises(HTTPException) as error:
        owner.eligible(
            None,
            "tenant",
            "provider",
            {"state": "pending", "expires_at": datetime.now(UTC) - timedelta(seconds=1)},
            state="pending",
        )
    assert error.value.status_code == 409
    owner.candidate.assert_not_called()


def test_projection_resolves_original_session_without_provider_or_credential_lock():
    events = []
    owner = FederationTesting(
        SimpleNamespace(registry=SimpleNamespace(validate=lambda *_: None)),
        None,
        None,
        None,
        "https://aep.example.invalid",
    )
    deadline = datetime.now(UTC) + timedelta(seconds=60)
    test = {
        "test_id": "test",
        "state": "passed",
        "expires_at": deadline,
        "session_hash": "original-A",
        "context": {"candidate": {"pin": "exact"}, "authority": {"session": "A"}},
        "receipt": {"test_receipt_id": "public-receipt", "expires_at": deadline.isoformat()},
    }

    owner.row = lambda *_: test
    owner.authority = lambda *_: events.append("session-A") or {"session": "A"}

    def candidate(*args, **kwargs):
        assert events == ["session-A"]
        assert kwargs.get("lock") is False
        return {"pin": "exact"}, None, None, None

    owner.candidate = candidate
    db = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: ("test",)))
    assert owner.project(db, "tenant", "provider", {"state": "draft", "test_receipt_id": None}) == {
        "state": "tested",
        "test_receipt_id": "public-receipt",
    }


def test_cookie_accepts_postgresql_utc_zone_without_changing_absolute_deadline():
    routes = []
    app = SimpleNamespace(
        post=lambda *args, **kwargs: lambda function: routes.append(function) or function
    )
    expires = (datetime.now(UTC) + timedelta(seconds=60)).astimezone(ZoneInfo("Etc/UTC"))
    owner = SimpleNamespace(
        start=AsyncMock(return_value=((200, {}, "/test", expires), "opaque-test-binding", expires))
    )
    install_routes(
        app,
        owner,
        body=AsyncMock(return_value={"expected_revision": 1}),
        query=lambda _: None,
        admitted_response=lambda _: Response(status_code=200),
    )
    response = asyncio.run(routes[0](None, "tenant", "provider"))
    assert response.status_code == 200

    assert format_datetime(expires.astimezone(UTC), usegmt=True) in response.headers["set-cookie"]
    assert (
        "HttpOnly" in response.headers["set-cookie"] and "Secure" in response.headers["set-cookie"]
    )


@pytest.mark.parametrize(
    "tenant,provider,expected",
    [
        ("tenant", "provider", "/v1/tenants/tenant/access/identity-providers/provider/test"),
        (
            "tenant 雪?#%",
            "provider",
            "/v1/tenants/tenant%20%E9%9B%AA%3F%23%25/access/identity-providers/provider/test",
        ),
        (
            "tenant",
            "provider 雪?#%",
            "/v1/tenants/tenant/access/identity-providers/provider%20%E9%9B%AA%3F%23%25/test",
        ),
        (
            "tenant?#%",
            "provider?#%",
            "/v1/tenants/tenant%3F%23%25/access/identity-providers/provider%3F%23%25/test",
        ),
    ],
)
def test_start_receipt_location_quotes_identity_components_and_replays(tenant, provider, expected):
    owner, args, stored, _ = start_admission(tenant, provider)
    first = owner.start_transaction(*args)
    replay = owner.start_transaction(*args)
    assert replay == first and len(stored) == 1
    owner.candidate.assert_called_once()
    for result in (first, replay):
        response = Response(status_code=result[0][0], headers={"Location": result[0][2]})
        assert response.headers["location"] == expected


def start_admission(tenant="tenant", provider="provider", endpoint=None):
    stored = []
    statements = []

    def execute(statement, parameters):
        statements.append(statement)
        if statement.startswith("SELECT request_digest"):
            return SimpleNamespace(fetchone=lambda: stored[0] if stored else None)
        if statement.startswith("INSERT INTO aep.idempotency_requests"):
            stored.append(
                (parameters[5], parameters[6], parameters[7].obj, parameters[8], parameters[9])
            )
            return SimpleNamespace(fetchone=lambda: (stored[-1][2],))
        return SimpleNamespace(fetchone=lambda: (None,))

    db = SimpleNamespace(execute=execute)
    session = {"tenant_id": tenant, "principal_id": "administrator"}
    domain = SimpleNamespace(
        session=lambda *_args, **_kwargs: nullcontext((db, session, None)),
        secret=b"x" * 32,
        registry=SimpleNamespace(validate=lambda *_: None),
    )
    domain.admitted = partial(Domain.admitted, domain)
    owner = FederationTesting(domain, None, None, None, "https://aep.example.invalid")
    expires = datetime.now(UTC) + timedelta(minutes=5)
    authority = {
        "session_id": "current-session",
        "expires_at": expires.isoformat(),
        "proof_expires_at": expires.isoformat(),
    }
    owner.authorize = Mock(return_value=("original-retry-key", authority))
    pins = {"candidate_revision": 1}
    profile = SimpleNamespace(
        endpoint=lambda _: endpoint or "https://issuer.example.invalid/authorize"
    )
    owner.candidate = Mock(
        return_value=(
            pins,
            profile,
            {
                "client_id": "client",
                "scopes": ["openid"],
                "redirect_uri": "https://aep.example.invalid/auth/callback/provider",
            },
            {},
        )
    )
    owner.audit = Mock(return_value="start-event")
    owner.row = Mock(return_value={"session_hash": "different-session", "expires_at": expires})
    request = SimpleNamespace(
        url=SimpleNamespace(path=f"/v1/tenants/{tenant}/access/identity-providers/{provider}/test")
    )
    args = (
        request,
        tenant,
        provider,
        {"expected_revision": 1},
        {"candidate": pins, "authority": authority},
    )
    return owner, args, stored, statements


@pytest.mark.parametrize(
    "name",
    [
        "response_type",
        "client_id",
        "redirect_uri",
        "scope",
        "state",
        "nonce",
        "code_challenge",
        "code_challenge_method",
        "max_age",
        "request",
        "request_uri",
        "response_mode",
    ],
)
@pytest.mark.parametrize("encoded", [False, True])
def test_reserved_authorization_names_reject_before_any_durable_write(name, encoded):
    if encoded:
        name = "%" + format(ord(name[0]), "02x") + name[1:]
    owner, args, stored, statements = start_admission(
        endpoint="https://issuer.example.invalid/authorize?" + name + "=untrusted"
    )
    with pytest.raises(HTTPException) as error:
        owner.start_transaction(*args)
    assert error.value.status_code == 409
    assert not stored and not any(s.startswith(("INSERT", "UPDATE", "DELETE")) for s in statements)
    owner.audit.assert_not_called()


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://issuer.example.invalid/authorize",
        "/authorize",
        "https:/authorize",
        "https://user@issuer.example.invalid/authorize",
        "https://issuer.example.invalid/#",
        "https://issuer.example.invalid/\\path",
        "https://issuer.example.invalid:0/a",
        "https://issuer.example.invalid:/a",
        "https://issuer.example.invalid:65536/a",
        "https://issuer.example.invalid/?%FF=value",
        "https://issuer.example.invalid/?%=value",
        "https://issuer.example.invalid/?%zz=value",
        "https://issuer.example.invalid/?\ud800=value",
        *["https://issuer.example.invalid/" + chr(c) for c in (0, 9, 10, 13, 31, 32, 127)],
    ],
)
def test_authorization_url_rejects_ambiguous_or_invalid_original_text(endpoint):
    with pytest.raises(HTTPException) as error:
        authorization_redirect(endpoint, {"state": "bound"})
    assert error.value.status_code == 409


def test_authorization_url_preserves_approved_bytes_and_decodes_names_once_case_sensitively():
    endpoint = "https://issuer.example.invalid/authorize?prompt=login&ui_locales=en%20GB&STATE=other&%2573tate=opaque&brand=%E9%9B%AA"
    actual = authorization_redirect(endpoint, {"state": "bound state", "response_type": "code"})
    assert actual == endpoint + "&state=bound+state&response_type=code"
    query = parse_qs(urlsplit(actual).query)
    assert query["state"] == ["bound state"] and query["%73tate"] == ["opaque"]
    assert query["STATE"] == ["other"]


def test_authorization_url_bounds_complete_utf8_bytes_and_admission_writes():
    prefix = "https://issuer.example.invalid/authorize?brand=%E9%9B%AA"
    suffix = "&state=bound"
    endpoint = prefix + "a" * (32768 - len((prefix + suffix).encode()))
    assert len(authorization_redirect(endpoint, {"state": "bound"}).encode()) == 32768
    with pytest.raises(HTTPException):
        authorization_redirect(endpoint + "a", {"state": "bound"})
    owner, args, stored, statements = start_admission(endpoint=endpoint)
    with pytest.raises(HTTPException) as error:
        owner.start_transaction(*args)
    assert error.value.status_code == 409
    assert not stored and not any(s.startswith(("INSERT", "UPDATE", "DELETE")) for s in statements)
    owner.audit.assert_not_called()


def test_start_pins_single_generated_parameters_and_replays_original_url():
    endpoint = "https://issuer.example.invalid/authorize?prompt=login&brand=A%20B"
    owner, args, _, _ = start_admission(endpoint=endpoint)
    first = owner.start_transaction(*args)
    assert owner.start_transaction(*args) == first
    url = first[0][1]["redirect_url"]
    assert url.startswith(endpoint + "&")
    query = parse_qs(urlsplit(url).query)
    assert all(len(values) == 1 for values in query.values())
    assert set(query) == {
        "prompt",
        "brand",
        "response_type",
        "client_id",
        "redirect_uri",
        "scope",
        "state",
        "nonce",
        "code_challenge",
        "code_challenge_method",
        "max_age",
    }
    assert query["client_id"] == ["client"] and query["response_type"] == ["code"]
    assert query["redirect_uri"] == ["https://aep.example.invalid/auth/callback/provider"]
    assert query["scope"] == ["openid"] and query["code_challenge_method"] == ["S256"]
    assert query["max_age"] == ["0"]


def test_raw_unicode_authorization_uri_is_rejected_before_any_durable_write():
    owner, args, stored, statements = start_admission(
        endpoint="https://issuer.example.invalid/authorize?brand=雪"
    )
    with pytest.raises(HTTPException) as error:
        owner.start_transaction(*args)
    assert error.value.status_code == 409
    assert not stored and not any(s.startswith(("INSERT", "UPDATE", "DELETE")) for s in statements)
    owner.audit.assert_not_called()


@pytest.mark.parametrize(
    "tenant,expected",
    [
        ("tenant-id", "/t/tenant-id/settings/identity-providers"),
        ("tenant 雪?#%", "/t/tenant%20%E9%9B%AA%3F%23%25/settings/identity-providers"),
    ],
)
def test_successful_test_callback_returns_only_to_trusted_tenant_settings(tenant, expected):
    now = datetime.now(UTC)
    secret = b"x" * 32
    location = {
        "namespace": "fixture",
        "name": "credential",
        "uid": "fixture-uid",
        "credential_generation": 1,
        "data_keys": {"client_secret": "client-secret"},
    }
    operation = {
        "secret_location": location,
        "context": {"tenant_id": tenant, "identity_provider_id": "candidate", "nonce": "nonce"},
        "candidate_revision": 1,
        "generation": 1,
        "metadata": {"expires_at": (now + timedelta(hours=1)).isoformat()},
    }
    operation["secret_mac"] = _mac(secret, operation, "synthetic-material")
    claims = {"auth_time": int(now.timestamp())}
    authentication = SimpleNamespace(
        issuer=SimpleNamespace(request=AsyncMock(return_value={})),
        verified_claims=AsyncMock(return_value=claims),
    )
    custody = SimpleNamespace(
        observe=lambda _: nullcontext(
            (SecretLocation(**location), SimpleNamespace(client_secret="synthetic-material"))
        )
    )
    owner = FederationTesting(
        SimpleNamespace(secret=secret), authentication, None, custody, "https://aep.example.invalid"
    )
    owner.consume = Mock(
        return_value=(
            {"test_id": "test", "started_at": now},
            {"verifier": "bound"},
            SimpleNamespace(verify_metadata=Mock()),
            {
                "client_id": "client",
                "redirect_uri": "https://aep.example.invalid/auth/callback/candidate",
            },
            operation,
        )
    )
    owner.recheck_callback = Mock()
    owner.finish = Mock()
    request = SimpleNamespace(
        query_params={"code": "synthetic-code", "return_to": "https://elsewhere.invalid/"}
    )
    response = asyncio.run(owner.callback(request, tenant, "candidate", "state"))
    assert response.status_code == 303 and response.headers["location"] == expected
    owner.finish.assert_called_once_with(request, tenant, "candidate", "test", claims)
