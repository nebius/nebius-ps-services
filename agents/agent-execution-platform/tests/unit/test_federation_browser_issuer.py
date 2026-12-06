"""In-process fixture controls; no browser, listening socket, provider or database."""

import asyncio
import base64
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from tests.integration.backend import test_federation_testing as issuer

ORIGIN = "https://127.0.0.1:43123"
ISSUER = "https://issuer.example.invalid"
CALLBACK = ORIGIN + "/auth/callback/issuer-fixture"
SECOND_CALLBACK = ORIGIN + "/auth/callback/" + "a" * 32
VERIFIER = "v" * 43


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def inputs(tmp_path, signing_key):
    tmp_path.chmod(0o700)
    key_bytes = signing_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    issuer.fixture.protected_file(tmp_path / "tls-key.pem", key_bytes)
    registration = {
        "issuer": ISSUER,
        "client_id": "foundation-client",
        "subject": "subject-fixture",
        "redirect_uris": [CALLBACK, SECOND_CALLBACK],
    }
    profile = {"issuer": ISSUER, "authorization_endpoint": ISSUER + "/authorize"}
    return SimpleNamespace(
        directory=tmp_path, key=signing_key, registration=registration, profile=profile
    )


def write_registration(inputs, value=None):
    issuer.fixture.protected_file(
        inputs.directory / "browser-issuer.json",
        json.dumps(inputs.registration if value is None else value).encode(),
    )


def query(**changes):
    values = {
        "response_type": "code",
        "client_id": "foundation-client",
        "redirect_uri": CALLBACK,
        "scope": "openid profile email",
        "state": base64.urlsafe_b64encode(b"opaque-sealed-state" * 4).decode(),
        "nonce": "n" * 43,
        "code_challenge": issuer.fixture.b64url(hashlib.sha256(VERIFIER.encode()).digest()),
        "code_challenge_method": "S256",
        "max_age": "0",
        **changes,
    }
    return urlencode(values).encode()


def load(inputs):
    return issuer.load_browser_authorization(inputs.directory, inputs.profile, ORIGIN)


def test_absent_registration_keeps_browser_authorization_disabled(inputs):
    (inputs.directory / "tls-key.pem").unlink()
    assert load(inputs) is None


@pytest.mark.parametrize("max_age", ["0", "3600"])
def test_exact_authorization_returns_signed_one_use_code_without_product_effects(inputs, max_age):
    write_registration(inputs)
    handler = load(inputs)
    before = set(inputs.directory.iterdir())
    response = handler(query(max_age=max_age))
    assert response.status_code == 303
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    target = urlsplit(response.headers["location"])
    assert target._replace(query="").geturl() == CALLBACK
    fields = parse_qs(target.query, strict_parsing=True)
    assert set(fields) == {"state", "code", "iss"}
    assert fields["state"] == parse_qs(query().decode())["state"]
    assert fields["iss"] == [ISSUER]
    code = fields["code"][0]
    path = inputs.directory / (code + ".json")
    assert set(inputs.directory.iterdir()) - before == {path}
    assert path.stat().st_mode & 0o777 == 0o600
    issued = json.loads(path.read_bytes())
    assert set(issued) == {"id_token", "challenge", "redirect_uri"}
    claims = jwt.decode(
        issued["id_token"],
        inputs.key.public_key(),
        algorithms=["RS256"],
        issuer=ISSUER,
        audience="foundation-client",
    )
    assert claims["sub"] == "subject-fixture" and claims["nonce"] == "n" * 43
    assert claims["exp"] - claims["iat"] == 600
    assert claims["auth_time"] == claims["iat"]
    assert issued["redirect_uri"] == CALLBACK
    assert issued["challenge"] == parse_qs(query().decode())["code_challenge"][0]


@pytest.mark.parametrize(
    "changes",
    [
        {"response_type": "token"},
        {"client_id": "foreign"},
        {"redirect_uri": ORIGIN + "/auth/callback/foreign"},
        {"redirect_uri": "https://foreign.example.invalid/auth/callback/issuer-fixture"},
        {"redirect_uri": CALLBACK + "?extra=1"},
        {"redirect_uri": CALLBACK + "#fragment"},
        {"scope": "openid profile email offline_access"},
        {"scope": "openid email profile"},
        {"scope": "openid profile profile"},
        {"code_challenge_method": "plain"},
        {"code_challenge": "short"},
        {"code_challenge": "a" * 42 + "+"},
        {"nonce": "short"},
        {"nonce": "n" * 44},
        {"nonce": "n" * 42 + "/"},
        {"state": "short"},
        {"state": "a" * 16385},
        {"state": "a" * 32 + "%"},
        {"state": "é" * 40},
        {"max_age": "1"},
        {"max_age": "00"},
    ],
)
def test_invalid_query_emits_no_code_or_sensitive_error(inputs, changes, caplog, capsys):
    write_registration(inputs)
    handler = load(inputs)
    before = set(inputs.directory.iterdir())
    response = handler(query(**changes))
    assert response.status_code == 400
    assert response.body == b'{"error":"invalid_request"}'
    assert "location" not in response.headers and "set-cookie" not in response.headers
    assert set(inputs.directory.iterdir()) == before
    assert not caplog.records
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    "suffix", [b"&state=other", b"&unknown=value", b"&nonce=", b"&bad", b"&%ZZ=x"]
)
def test_duplicate_unknown_or_malformed_parameters_do_not_issue(inputs, suffix):
    write_registration(inputs)
    response = load(inputs)(query() + suffix)
    assert response.status_code == 400
    assert len(list(inputs.directory.glob("*.json"))) == 1


@pytest.mark.parametrize("raw", [b"", b"x=" + b"a" * 32768, b"\xff", b"state=%FF"])
def test_query_encoding_and_total_url_bound_precede_issuance(inputs, raw):
    write_registration(inputs)
    assert load(inputs)(raw).status_code == 400
    assert len(list(inputs.directory.glob("*.json"))) == 1


def test_registration_is_loaded_once_and_three_authorizations_are_bounded(inputs):
    write_registration(inputs)
    handler = load(inputs)
    (inputs.directory / "browser-issuer.json").unlink()
    (inputs.directory / "tls-key.pem").unlink()
    replies = [handler(query(redirect_uri=SECOND_CALLBACK)) for _ in range(3)]
    assert all(reply.status_code == 303 for reply in replies)
    assert len({reply.headers["location"] for reply in replies}) == 3
    assert handler(query()).status_code == 429
    assert len(list(inputs.directory.glob("*.json"))) == 3


@pytest.mark.parametrize(
    "change",
    [
        {"issuer": "https://foreign.example.invalid"},
        {"client_id": "foreign"},
        {"subject": ""},
        {"subject": "s" * 129},
        {"subject": "subject\nvalue"},
        {"extra": "unrecognized"},
        {"redirect_uris": []},
        {"redirect_uris": [CALLBACK, CALLBACK]},
        {"redirect_uris": [CALLBACK, SECOND_CALLBACK, CALLBACK + "3"]},
        {"redirect_uris": [CALLBACK + "?query"]},
        {"redirect_uris": [ORIGIN + "/auth/callback/%61"]},
        {"redirect_uris": ["https://foreign.example.invalid/auth/callback/a"]},
    ],
)
def test_invalid_registration_fails_before_loading_signing_material(inputs, change):
    write_registration(inputs, {**inputs.registration, **change})
    (inputs.directory / "tls-key.pem").unlink()
    with pytest.raises(ValueError, match="Invalid browser issuer registration"):
        load(inputs)


@pytest.mark.parametrize(
    "fault", ["public", "symlink", "hardlink", "oversize", "duplicate", "truncated"]
)
def test_registration_requires_closed_bounded_protected_regular_file(inputs, fault):
    path = inputs.directory / "browser-issuer.json"
    if fault == "symlink":
        path.symlink_to(inputs.directory / "tls-key.pem")
    elif fault == "hardlink":
        os.link(inputs.directory / "tls-key.pem", path)
    elif fault == "oversize":
        issuer.fixture.protected_file(path, b" " * 8193)
    elif fault == "duplicate":
        issuer.fixture.protected_file(path, b'{"subject":"one","subject":"two"}')
    elif fault == "truncated":
        issuer.fixture.protected_file(path, b"{")
    else:
        write_registration(inputs)
        path.chmod(0o644)
    with pytest.raises(ValueError, match="Invalid browser issuer registration"):
        load(inputs)


def captured_app(inputs, monkeypatch, enabled=True):
    """Exercise actual serve_tls route registration without opening its listener."""
    import uvicorn

    from ai_support import api

    if enabled:
        write_registration(inputs)
    now = datetime.now(UTC)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "fixture")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(inputs.key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .sign(inputs.key, hashes.SHA256())
    )
    issuer.fixture.protected_file(
        inputs.directory / "tls.pem", cert.public_bytes(serialization.Encoding.PEM)
    )
    issuer.fixture.protected_file(
        inputs.directory / "issuer-client-secret", b"synthetic-client-value"
    )
    config = {
        "directory": str(inputs.directory),
        "profile": inputs.profile,
        "settings": {
            "public_origin": ORIGIN,
            "session_secret": base64.b64encode(b"s" * 32).decode(),
        },
        "credential_file": str(inputs.directory / "issuer-client-secret"),
        "listener_fd": 123,
        "jwk": {
            **json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(inputs.key.public_key())),
            "kid": "fixture-signing-key",
        },
    }
    issuer.fixture.protected_file(inputs.directory / "server.json", json.dumps(config).encode())
    captured = {}

    def create_app(_settings, **kwargs):
        captured["transport"] = kwargs["oidc_http"]
        return FastAPI()

    with monkeypatch.context() as patch:
        patch.setattr(api, "create_app", create_app)
        patch.setattr(issuer.socket, "socket", lambda **_: "unopened-fixture-listener")
        patch.setattr(uvicorn, "Config", lambda app, **_: SimpleNamespace(app=app))
        patch.setattr(
            uvicorn,
            "Server",
            lambda config: SimpleNamespace(run=lambda **_: captured.update(app=config.app)),
        )
        from ai_support.federation_drafts.testing import FederationTesting

        patch.setattr(FederationTesting, "start", FederationTesting.start)
        issuer.serve_tls(inputs.directory / "server.json")
    asyncio.run(captured["transport"].aclose())
    return captured["app"]


def test_actual_fixture_routes_preserve_disabled_authorize(inputs, monkeypatch):
    app = captured_app(inputs, monkeypatch, enabled=False)
    assert {route.path for route in app.routes if route.path.startswith("/auth/")} == {
        "/auth/__fixture-issuer/.well-known/openid-configuration",
        "/auth/__fixture-issuer/jwks",
        "/auth/__fixture-issuer/token",
    }


def test_actual_routes_consume_code_once_and_keep_pkce_client_and_redirect_checks(
    inputs, monkeypatch
):
    app = captured_app(inputs, monkeypatch)

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1)),
            base_url=ORIGIN,
            follow_redirects=False,
        ) as client:
            response = await client.get("/auth/__fixture-issuer/authorize?" + query().decode())
            assert response.status_code == 303, f"authorize status={response.status_code}"
            code = parse_qs(urlsplit(response.headers["location"]).query)["code"][0]
            form = {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": CALLBACK,
                "code_verifier": VERIFIER,
            }
            auth = ("foundation-client", "synthetic-client-value")
            for changes, credentials in [
                ({"code_verifier": "wrong"}, auth),
                ({"redirect_uri": SECOND_CALLBACK}, auth),
                ({}, ("foundation-client", "wrong")),
            ]:
                denied = await client.post(
                    "/auth/__fixture-issuer/token", data={**form, **changes}, auth=credentials
                )
                assert denied.status_code == 400
                assert (inputs.directory / (code + ".json")).exists()
            accepted = await client.post("/auth/__fixture-issuer/token", data=form, auth=auth)
            assert accepted.status_code == 200
            assert not (inputs.directory / (code + ".json")).exists()
            repeated = await client.post("/auth/__fixture-issuer/token", data=form, auth=auth)
            assert repeated.status_code == 400
            assert (await client.post("/auth/__fixture-issuer/authorize")).status_code == 405

    asyncio.run(exercise())
