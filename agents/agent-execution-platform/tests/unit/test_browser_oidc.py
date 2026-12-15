"""Closed synthetic issuer controls; no product or browser authority is implied."""

import base64
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from tests.fixtures.browser_oidc import BrowserOIDC
from tests.fixtures.foundation import b64url

from ai_support.oidc_profile import OIDCProfile
from ai_support.security import seal


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def issuer(key):
    owner = BrowserOIDC("https://127.0.0.1:4443", "provider", "subject", key, "x" * 32)
    yield owner
    owner.close()


def authorize_parameters(issuer):
    return {
        "response_type": "code",
        "client_id": issuer.client_id,
        "redirect_uri": issuer.callback,
        "scope": "openid profile email",
        "state": seal(b"a" * 32, "state", {"tenant_id": "tenant", "random": "b" * 32}),
        "nonce": "n" * 43,
        "code_challenge": b64url(hashlib.sha256(("v" * 43).encode()).digest()),
        "code_challenge_method": "S256",
        "max_age": "3600",
    }


def issue(issuer):
    params = authorize_parameters(issuer)
    callback = issuer.authorize(urlencode(params).encode())
    query = parse_qs(urlsplit(callback).query)
    assert callback.startswith(issuer.callback + "?")
    assert query["state"] == [params["state"]] and query["iss"] == [issuer.issuer]
    return query["code"][0]


def token_request(issuer, code, **changes):
    value = {
        "grant_type": "authorization_code",
        "redirect_uri": issuer.callback,
        "code": code,
        "code_verifier": "v" * 43,
        **changes,
    }
    return httpx.Request(
        "POST",
        issuer.profile["token_endpoint"],
        content=urlencode(value).encode(),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": "Basic "
            + base64.b64encode((issuer.client_id + ":" + "x" * 32).encode()).decode(),
        },
    )


def test_profile_and_one_use_rs256_nonce_audience(issuer, key):
    profile = OIDCProfile.from_mapping(issuer.profile)
    response = issuer.transport(httpx.Request("GET", profile.endpoint("discovery")))
    profile.verify_metadata(response.json())
    code = issue(issuer)
    response = issuer.transport(token_request(issuer, code))
    assert response.status_code == 200
    token = response.json()["id_token"]
    claims = jwt.decode(
        token,
        key.public_key(),
        algorithms=["RS256"],
        audience=issuer.client_id,
        issuer=issuer.issuer,
    )
    assert claims["nonce"] == "n" * 43 and claims["sub"] == "subject"
    assert all(type(claims[k]) is int for k in ("iat", "exp", "auth_time"))
    assert claims["exp"] - claims["iat"] == 300
    with pytest.raises(jwt.InvalidAudienceError):
        jwt.decode(
            token, key.public_key(), algorithms=["RS256"], audience="wrong", issuer=issuer.issuer
        )
    assert issuer.transport(token_request(issuer, code)).status_code == 400


@pytest.mark.parametrize(
    "field,value",
    [
        ("response_type", "token"),
        ("client_id", "other"),
        ("redirect_uri", "https://other.invalid/callback"),
        ("scope", "openid profile email admin"),
        ("scope", "openid email profile"),
        ("state", "short"),
        ("nonce", "short"),
        ("code_challenge_method", "plain"),
        ("code_challenge", "x"),
        ("max_age", "-1"),
    ],
)
def test_authorization_rejects_wrong_closed_values(issuer, field, value):
    params = {**authorize_parameters(issuer), field: value}
    with pytest.raises(ValueError):
        issuer.authorize(urlencode(params).encode())


@pytest.mark.parametrize("change", ["duplicate", "unknown", "missing", "oversize"])
def test_authorization_shape(issuer, change):
    params = authorize_parameters(issuer)
    if change == "missing":
        del params["nonce"]
    raw = urlencode(params).encode()
    if change == "duplicate":
        raw += b"&state=duplicate"
    if change == "unknown":
        raw += b"&prompt=none"
    if change == "oversize":
        raw += b"x" * 4096
    with pytest.raises(ValueError):
        issuer.authorize(raw)


def test_repeated_authorization_state_and_capacity(issuer):
    params = authorize_parameters(issuer)
    issuer.authorize(urlencode(params).encode())
    with pytest.raises(ValueError):
        issuer.authorize(urlencode(params).encode())
    for number in range(255):
        issuer.authorize(urlencode({**params, "state": str(number).zfill(43)}).encode())
    with pytest.raises(ValueError):
        issuer.authorize(urlencode({**params, "state": "z" * 43}).encode())


@pytest.mark.parametrize(
    "change", ["verifier", "callback", "auth", "duplicate", "client", "grant", "nonce"]
)
def test_redemption_rejects_mismatch_without_consuming_valid_code(issuer, change):
    code = issue(issuer)
    changes = {
        "verifier": {"code_verifier": "q" * 43},
        "callback": {"redirect_uri": "https://other.invalid"},
        "grant": {"grant_type": "password"},
        "client": {"client_id": "other"},
        "nonce": {"nonce": "different"},
    }
    request = token_request(issuer, code, **changes.get(change, {}))
    if change == "auth":
        request.headers["Authorization"] = "Basic wrong"
    if change == "duplicate":
        request = httpx.Request(
            request.method,
            request.url,
            headers=request.headers,
            content=request.content + b"&code=duplicate",
        )
    assert issuer.transport(request).status_code == 400
    assert issuer.transport(token_request(issuer, code)).status_code == 200


def test_expiry_and_clock_rollback(issuer):
    now = int(time.time())
    issuer._clock = lambda: now
    code = issue(issuer)
    issuer._clock = lambda: now + 300
    assert issuer.transport(token_request(issuer, code)).status_code == 400
    issuer._clock = lambda: now - 1
    assert issuer.transport(token_request(issuer, code)).status_code == 400


def test_concurrent_redemption_has_one_success(issuer):
    code = issue(issuer)
    with ThreadPoolExecutor(max_workers=8) as pool:
        result = list(
            pool.map(lambda _: issuer.transport(token_request(issuer, code)).status_code, range(8))
        )
    assert sorted(result) == [200] + [400] * 7


def test_transport_resolver_and_close_are_closed(issuer):
    assert issuer.resolve_host("localhost") == ["93.184.216.34"]
    with pytest.raises(ValueError):
        issuer.resolve_host("other.invalid")
    for url in (issuer.issuer + "/token?x=1", "https://other.invalid/jwks"):
        with pytest.raises(ValueError):
            issuer.transport(httpx.Request("GET", url))
    issuer.close()
    issuer.close()
    with pytest.raises(ValueError):
        issue(issuer)
    with pytest.raises(ValueError):
        issuer.transport(httpx.Request("GET", issuer.profile["jwks_uri"]))
