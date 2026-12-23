"""Actual TLS issuer/API/custody and PostgreSQL; no real-provider/DNS qualification.

Setup provisions identity and administrator grants, then the product performs
login, sensitive reauthentication, candidate creation and credential staging.
The controlled issuer issues signed input only, never a product test receipt.
Fixture-only fault injection is explicit in each negative trial.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import socket
import ssl
import stat
import sys
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, parse_qsl, quote, urlencode, urlparse

import httpx
import jwt
import pytest
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege, RaiseException
from psycopg.types.json import Jsonb
from tests.integration.backend.test_auth_concurrency import DeferredCallback, SensitiveBrowser
from tests.integration.backend.test_federation_drafts import database as database
from tests.integration.backend.test_federation_drafts import fixture, policy, reservation

from ai_support.domain import COOKIE
from ai_support.federation_drafts.testing import TEST_COOKIE
from ai_support.security import digest

pytestmark = pytest.mark.local_network


def _browser_private_bytes(path, limit):
    """Read one exact protected fixture file, never a substituted link or stream."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1
            or info.st_uid != os.getuid()
            or info.st_size > limit
        ):
            raise ValueError("Invalid protected browser issuer file")
        raw = stream.read(limit + 1)
        if len(raw) != info.st_size:
            raise ValueError("Invalid protected browser issuer file")
        return raw


def load_browser_authorization(directory, profile, origin):
    """Opt-in synthetic issuer only; freeze registration/key before serving requests.

    Setup may reserve B with the real API, stop that exact API, then restart with
    browser-issuer.json. A missing registration keeps all native fixture behavior.
    Three authorizations cover sensitive sign-in, candidate test and ordinary
    re-login. This owner never reads or writes product database state.
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
    from starlette.responses import JSONResponse, RedirectResponse

    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("Duplicate registration field")
            value[key] = item
        return value

    try:
        raw = _browser_private_bytes(directory / "browser-issuer.json", 8192)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise ValueError("Invalid browser issuer registration") from None
    try:
        registration = json.loads(raw, object_pairs_hook=unique)
        if (
            type(registration) is not dict
            or set(registration) != {"issuer", "client_id", "subject", "redirect_uris"}
            or registration["issuer"] != profile["issuer"]
            or registration["issuer"] != "https://issuer.example.invalid"
            or profile["authorization_endpoint"] != registration["issuer"] + "/authorize"
            or registration["client_id"] != "foundation-client"
            or type(registration["subject"]) is not str
            or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", registration["subject"]) is None
            or re.fullmatch(r"https://127\.0\.0\.1:[1-9][0-9]{0,4}", origin) is None
            or not 1 <= urlparse(origin).port <= 65535
        ):
            raise ValueError
        redirects = registration["redirect_uris"]
        prefix = origin + "/auth/callback/"
        if (
            type(redirects) is not list
            or not 1 <= len(redirects) <= 2
            or any(type(value) is not str for value in redirects)
            or len(set(redirects)) != len(redirects)
            or any(
                not value.startswith(prefix)
                or re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value[len(prefix) :]) is None
                for value in redirects
            )
        ):
            raise ValueError
    except (KeyError, TypeError, UnicodeError, ValueError):
        raise ValueError("Invalid browser issuer registration") from None
    # Neither changes to this file nor later edits to registration can redirect
    # an admitted fixture browser flow. The only writes below are one-use codes.
    key = serialization.load_pem_private_key(
        _browser_private_bytes(directory / "tls-key.pem", 16384), password=None
    )
    if not isinstance(key, RSAPrivateKey) or key.key_size != 2048:
        raise ValueError("Invalid browser issuer signing key")
    issuer = registration["issuer"]
    subject = registration["subject"]
    callbacks = frozenset(redirects)
    endpoint_bytes = len((profile["authorization_endpoint"] + "?").encode())
    issued_count = 0

    def authorize(raw_query):
        nonlocal issued_count
        try:
            if type(raw_query) is not bytes or endpoint_bytes + len(raw_query) > 32768:
                raise ValueError
            text = raw_query.decode("ascii")
            if re.search(r"%(?![0-9A-Fa-f]{2})", text):
                raise ValueError
            pairs = parse_qsl(
                text,
                keep_blank_values=True,
                strict_parsing=True,
                encoding="utf-8",
                errors="strict",
                max_num_fields=9,
            )
            values = dict(pairs)
            if len(pairs) != 9 or set(values) != {
                "response_type",
                "client_id",
                "redirect_uri",
                "scope",
                "state",
                "nonce",
                "code_challenge",
                "code_challenge_method",
                "max_age",
            }:
                raise ValueError
            if (
                values["response_type"] != "code"
                or values["client_id"] != "foundation-client"
                or values["redirect_uri"] not in callbacks
                or values["scope"] != "openid profile email"
                or values["code_challenge_method"] != "S256"
                or values["max_age"] not in {"0", "3600"}
                or re.fullmatch(r"[A-Za-z0-9_-]{43}", values["nonce"]) is None
                or re.fullmatch(r"[A-Za-z0-9_-]{43}", values["code_challenge"]) is None
                or not 32 <= len(values["state"]) <= 16384
                or re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", values["state"]) is None
            ):
                raise ValueError
            state = values["state"]
            if (
                base64.urlsafe_b64encode(
                    base64.b64decode(state, altchars=b"-_", validate=True)
                ).decode()
                != state
            ):
                raise ValueError
        except (UnicodeError, ValueError):
            return JSONResponse(
                {"error": "invalid_request"}, 400, headers={"Cache-Control": "no-store"}
            )
        if issued_count >= 3:
            return JSONResponse(
                {"error": "fixture_capacity"}, 429, headers={"Cache-Control": "no-store"}
            )
        now = int(time.time())
        token = jwt.encode(
            {
                "iss": issuer,
                "aud": "foundation-client",
                "sub": subject,
                "nonce": values["nonce"],
                "iat": now,
                "exp": now + 600,
                "auth_time": now,
                "email": "person@example.invalid",
                "name": "Foundation person",
            },
            key,
            algorithm="RS256",
            headers={"kid": "fixture-signing-key"},
        )
        code = uuid.uuid4().hex
        fixture.protected_file(
            directory / (code + ".json"),
            json.dumps(
                {
                    "id_token": token,
                    "challenge": values["code_challenge"],
                    "redirect_uri": values["redirect_uri"],
                }
            ).encode(),
        )
        issued_count += 1
        return RedirectResponse(
            values["redirect_uri"] + "?" + urlencode({"state": state, "code": code, "iss": issuer}),
            status_code=303,
            headers={"Cache-Control": "no-store"},
        )

    return authorize


def serve_tls(config_path):
    """Owned fixture CLI: unchanged product app, closed real-HTTPS issuer bridge."""
    import uvicorn
    from fastapi import Request
    from starlette.responses import JSONResponse

    from ai_support.api import create_app
    from ai_support.federation_drafts.disablement import FederationDisablement
    from ai_support.federation_drafts.testing import FederationTesting

    config = json.loads(Path(config_path).read_text())
    directory = Path(config["directory"])
    profile = config["profile"]
    settings = config["settings"]
    browser_authorize = load_browser_authorization(directory, profile, settings["public_origin"])
    settings["session_secret"] = base64.b64decode(settings["session_secret"], validate=True)
    trust = ssl.create_default_context(cafile=str(directory / "tls.pem"))
    original_start = FederationTesting.start

    async def observed_start(owner, *args, **kwargs):
        try:
            return await original_start(owner, *args, **kwargs)
        except Exception as exc:
            diagnostic = {
                "type": type(exc).__name__,
                "status": getattr(exc, "status_code", None),
                "sqlstate": getattr(exc, "sqlstate", None),
                "frames": [
                    {
                        "file": Path(frame.filename).name,
                        "line": frame.lineno,
                        "function": frame.name,
                    }
                    for frame in traceback.extract_tb(exc.__traceback__)
                ],
            }
            # Safe coordinates only: never exception messages, request fields,
            # local variables, provider replies, tokens or credential material.
            target = directory / "start-diagnostic.json"
            if not target.exists():
                fixture.protected_file(target, json.dumps(diagnostic).encode())
            raise

    FederationTesting.start = observed_start
    original_disable = FederationDisablement.disable

    def observed_disable(owner, *args, **kwargs):
        try:
            return original_disable(owner, *args, **kwargs)
        except Exception as exc:
            diagnostic = {
                "type": type(exc).__name__,
                "status": getattr(exc, "status_code", None),
                "sqlstate": getattr(exc, "sqlstate", None),
                "frames": [
                    {
                        "file": Path(frame.filename).name,
                        "line": frame.lineno,
                        "function": frame.name,
                    }
                    for frame in traceback.extract_tb(exc.__traceback__)
                ],
            }
            # Coordinates only; neither SQL arguments nor exception text is retained.
            target = directory / "disable-diagnostic.json"
            if not target.exists():
                fixture.protected_file(target, json.dumps(diagnostic).encode())
            raise

    FederationDisablement.disable = observed_disable

    class TLSBridge(httpx.AsyncBaseTransport):
        def __init__(self):
            self.wire = httpx.AsyncHTTPTransport(
                verify=trust,
                trust_env=False,
                retries=0,
                limits=httpx.Limits(max_connections=4, max_keepalive_connections=0),
            )

        async def handle_async_request(self, request):
            if request.url.scheme != "https" or request.url.host != "issuer.example.invalid":
                raise ValueError("Undeclared issuer destination")
            target = httpx.URL(
                settings["public_origin"] + "/auth/__fixture-issuer" + request.url.path
            )
            headers = request.headers.copy()
            headers["host"] = target.netloc.decode()
            forwarded = httpx.Request(
                request.method,
                target,
                headers=headers,
                stream=request.stream,
                extensions=request.extensions,
            )
            return await self.wire.handle_async_request(forwarded)

        async def aclose(self):
            await self.wire.aclose()

    transport = httpx.AsyncClient(transport=TLSBridge(), trust_env=False, follow_redirects=False)
    app = create_app(
        settings,
        oidc_http=transport,
        resolve_host=lambda _host: ["93.184.216.34"],
        cancel_event=threading.Event(),
    )

    async def issuer(request: Request):
        assert request.url.scheme == "https" and request.client.host == "127.0.0.1"
        path = request.url.path.removeprefix("/auth/__fixture-issuer")
        allowed = {
            ("GET", "/.well-known/openid-configuration"),
            ("GET", "/jwks"),
            ("POST", "/token"),
        }
        if browser_authorize is not None:
            allowed.add(("GET", "/authorize"))
        if (request.method, path) not in allowed:
            return JSONResponse({}, 404)
        events = directory / "tls-issuer-events.json"
        prior = json.loads(events.read_text()) if events.exists() else []
        assert len(prior) < 256
        pending = directory / "tls-issuer-events.pending"
        fixture.protected_file(
            pending, json.dumps([*prior, [request.method, path, "https"]]).encode()
        )
        pending.replace(events)
        if path == "/authorize":
            return browser_authorize(request.scope["query_string"])
        # Bounded negative-test barrier, declared before dispatch. It never
        # fabricates a product result or changes a product-owned DB row.
        hold = directory / ("hold-" + ("token" if path == "/token" else "discovery"))
        if hold.exists():
            import asyncio

            deadline = time.monotonic() + 2
            while hold.exists() and time.monotonic() < deadline:
                await asyncio.sleep(0.01)
        if path == "/.well-known/openid-configuration":
            return JSONResponse(fixture.oidc_discovery_metadata(profile))
        if path == "/jwks":
            return JSONResponse({"keys": [config["jwk"]]})
        raw = await request.body()
        if len(raw) > 65_536:
            return JSONResponse({}, 413)
        form = parse_qs(raw.decode(), strict_parsing=True)
        code = form.get("code", [""])[0]
        if (
            re.fullmatch("[a-f0-9]{32}", code) is None
            or not (directory / (code + ".json")).is_file()
        ):
            return JSONResponse({"error": "invalid_grant"}, 400)
        issued = json.loads((directory / (code + ".json")).read_text())
        verifier = form.get("code_verifier", [""])[0]
        expected = (
            "Basic "
            + base64.b64encode(
                ("foundation-client:" + Path(config["credential_file"]).read_text()).encode()
            ).decode()
        )
        if not (
            form.get("grant_type") == ["authorization_code"]
            and form.get("redirect_uri") == [issued["redirect_uri"]]
            and fixture.b64url(hashlib.sha256(verifier.encode()).digest()) == issued["challenge"]
            and secrets.compare_digest(request.headers.get("authorization", ""), expected)
        ):
            return JSONResponse({"error": "invalid_grant"}, 400)
        (directory / (code + ".json")).unlink()
        fixture.observe_token_request(directory)
        # Declared issuer inputs apply only after the actual exchange checks.
        # Record only the refusal type and request number, never code or token.
        for failure, status, error in (
            ("unavailable", 503, "temporarily_unavailable"),
            ("disabled", 400, "invalid_grant"),
        ):
            if (directory / ("token-" + failure)).exists():
                fixture.protected_file(directory / f"token-refusal-{len(prior)}", failure.encode())
                return JSONResponse({"error": error}, status)
        return JSONResponse(
            {"id_token": issued["id_token"], "token_type": "Bearer", "expires_in": 600}
        )

    for path in ("/.well-known/openid-configuration", "/jwks", "/token"):
        app.add_api_route("/auth/__fixture-issuer" + path, issuer, methods=["GET", "POST"])
    if browser_authorize is not None:
        app.add_api_route("/auth/__fixture-issuer/authorize", issuer, methods=["GET"])
    listener = socket.socket(fileno=config["listener_fd"])
    uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            access_log=False,
            log_config=None,
            log_level="critical",
            ssl_certfile=str(directory / "tls.pem"),
            ssl_keyfile=str(directory / "tls-key.pem"),
            limit_concurrency=32,
            timeout_graceful_shutdown=5,
            proxy_headers=False,
            workers=1,
        )
    ).run(sockets=[listener])


def configure_tls_issuer(monkeypatch):
    """Use the same loopback issuer and policy with or without a staged candidate."""
    write, popen = fixture.protected_file, fixture.subprocess.Popen

    def configure(path, content):
        if path.name == "server.json":
            config = json.loads(content)
            config["settings"]["human_access"] = policy([config["profile"]])
            content = json.dumps(config).encode()
        return write(path, content)

    def launch(argv, **kwargs):
        if (
            len(argv) == 5
            and argv[2] == str(Path(fixture.__file__).resolve())
            and argv[3] == "serve"
        ):
            argv = [*argv[:2], str(Path(__file__).resolve()), *argv[3:]]
            kwargs["env"]["PYTHONPATH"] += ":" + str(Path(__file__).resolve().parents[3])
        return popen(argv, **kwargs)

    monkeypatch.setattr(fixture, "protected_file", configure)
    monkeypatch.setattr(fixture.subprocess, "Popen", launch)


@pytest.fixture
def trial(database, monkeypatch, request):
    request.node.user_properties.append(
        (
            "fixture_container",
            json.dumps(
                {
                    "id": database.container_id,
                    "owner": database.owner,
                    "volumes": database.volume_ids,
                    "directory": str(database.directory),
                }
            ),
        )
    )
    configure_tls_issuer(monkeypatch)
    protocol = fixture.ProtocolFixture(database, federation_staging=True)
    protocol.tenant += getattr(request, "param", "")
    with protocol as p:
        custody = p.custody
        request.node.user_properties.append(("fixture_api_pid", p.server.pid))
        assert p.login()[0].status_code == 303
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (p.tenant,))
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,'test-admin',%s,'tenant-administrator',NULL,1)",
                (p.tenant, p.group),
            )
        assert (
            p.login(browser=SensitiveBrowser(p.client), callback_browser=p.client)[0].status_code
            == 303
        )
        p.session = p.client.get("/v1/session").json()
        assert p.session["tenant_slug"] == p.slug != p.session["tenant_id"]
        assert p.session["identity_provider_id"] == p.provider
        p.base = f"/v1/tenants/{quote(p.tenant, safe='')}/access/identity-providers"
        command = {**reservation(p), "client_id": "foundation-client"}
        response = p.client.post(p.base, json=command, headers=p.headers(p.session))
        assert response.status_code == 200
        record = response.json()
        path = p.base + "/" + record["identity_provider_id"]
        value = {
            "expected_revision": record["revision"],
            "method": "client_secret",
            "client_secret": (p.directory / "issuer-client-secret").read_text(),
            "declared_expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        }
        staged = p.client.post(path + "/credentials", json=value, headers=p.headers(p.session))
        assert staged.status_code == 200 and staged.json()["status"] == "staged"
        yield SimpleNamespace(
            p=p,
            client=p.client,
            path=path,
            record=record,
            identity=record["identity_provider_id"],
            node=request.node,
        )
    request.node.user_properties.append(
        (
            "fixture_cleanup",
            json.dumps(
                {"api_quiescent": p.server is None, "custody": custody.cleanup_observation()}
            ),
        )
    )


def start(t, *, headers=None, revision=1):
    response = t.client.post(
        t.path + "/test",
        json={"expected_revision": revision},
        headers=headers or t.p.headers(t.p.session),
    )
    diagnostic = t.p.directory / "start-diagnostic.json"
    if response.status_code >= 400 and diagnostic.exists() and hasattr(t, "node"):
        t.node.user_properties.append(("start_diagnostic", diagnostic.read_text()))
    return response


def issue(t, response, *, claims=None, invalid=False):
    q = parse_qs(urlparse(response.json()["redirect_url"]).query)
    now = int(time.time())
    payload = {
        "iss": t.p.issuer,
        "aud": "foundation-client",
        "sub": "candidate-test-subject",
        "nonce": q["nonce"][0],
        "iat": now,
        "exp": now + 600,
        "auth_time": now,
        **(claims or {}),
    }
    token = jwt.encode(payload, t.p.key, algorithm="RS256", headers={"kid": "fixture-signing-key"})
    if invalid:
        token = token[:-4] + "AAAA"
    code = uuid.uuid4().hex
    fixture.protected_file(
        t.p.directory / (code + ".json"),
        json.dumps(
            {
                "id_token": token,
                "challenge": q["code_challenge"][0],
                "redirect_uri": q["redirect_uri"][0],
            }
        ).encode(),
    )
    return {"state": q["state"][0], "code": code, "iss": t.p.issuer}


def callback(t, query, client=None):
    return (client or t.client).get("/auth/callback/" + t.identity, params=query)


def attempt_rows(t):
    return t.p.database.observe(
        "SELECT test_id,state,receipt,context FROM aep.federation_tests WHERE tenant_id=%s AND identity_provider_id=%s ORDER BY started_at",
        (t.p.tenant, t.identity),
    )


def effects(t):
    return {
        table: t.p.database.observe(
            "SELECT row_to_json(t) FROM aep."
            + table
            + " t WHERE tenant_id=%s ORDER BY row_to_json(t)::text",
            (t.p.tenant,),
        )
        for table in (
            "principals",
            "sessions",
            "groups",
            "group_memberships",
            "role_assignments",
            "access_projects",
            "tenants",
        )
    }


def wire_events(t):
    return json.loads((t.p.directory / "tls-issuer-events.json").read_text())


@contextmanager
def scoped_db(t):
    """Explicit negative/setup writer; independent observations use observe()."""
    with t.p.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (t.p.tenant,))
        yield db


def test_actual_tls_pass_cookie_recovery_and_immutable_authority(trial):
    t = trial
    before = effects(t)
    active = t.p.database.observe(
        "SELECT connection,profile,credential_location,revision,state FROM aep.identity_providers WHERE tenant_id=%s ORDER BY identity_provider_id",
        (t.p.tenant,),
    )
    headers = t.p.headers(t.p.session)
    first = start(t, headers=headers)
    assert first.status_code == 200, first.status_code
    cookie = t.client.cookies.get(TEST_COOKIE)
    assert (
        cookie
        and "Secure" in first.headers["set-cookie"]
        and "HttpOnly" in first.headers["set-cookie"]
        and "SameSite=lax" in first.headers["set-cookie"]
    )
    t.client.cookies.delete(TEST_COOKIE)
    replay = start(t, headers=headers)
    assert replay.json() == first.json() and t.client.cookies.get(TEST_COOKIE) == cookie
    assert len(attempt_rows(t)) == 1
    query = issue(t, first)
    completed = callback(t, query)
    assert completed.status_code == 303
    assert completed.headers["location"] == (
        f"/t/{quote(t.p.tenant, safe='')}/settings/identity-providers"
    )
    assert "set-cookie" not in completed.headers
    assert effects(t) == before
    assert (
        t.p.database.observe(
            "SELECT connection,profile,credential_location,revision,state FROM aep.identity_providers WHERE tenant_id=%s ORDER BY identity_provider_id",
            (t.p.tenant,),
        )
        == active
    )
    row = attempt_rows(t)[0]
    assert row[1] == "passed" and row[2]["test_receipt_id"] == first.json()["test_id"]
    assert (
        row[2]["verified_issuer"] == t.p.issuer
        and row[2]["verified_client_id"] == "foundation-client"
    )
    assert row[2]["verified_directory_id"] is None
    assert row[2]["administrator_session_id"] == digest(t.client.cookies.get(COOKIE))
    assert t.client.get(t.path).json()["state"] == "tested"
    assert {tuple(event) for event in wire_events(t)} >= {
        ("GET", "/.well-known/openid-configuration", "https"),
        ("POST", "/token", "https"),
        ("GET", "/jwks", "https"),
    }
    count = len(wire_events(t))
    assert callback(t, query).status_code == 400 and len(wire_events(t)) == count
    replay = start(t, headers=headers)
    assert replay.json() == first.json() and "set-cookie" not in replay.headers
    for table in ("federation_audit", "federation_outbox"):
        assert t.p.database.observe(
            "SELECT record->>'operation' FROM aep."
            + table
            + " WHERE tenant_id=%s AND record->>'resource_id'=%s ORDER BY record->>'operation'",
            (t.p.tenant, first.json()["test_id"]),
        ) == [("complete_federation_test",), ("start_federation_test",)]


def test_competing_tests_and_rotated_session_keep_historical_reply_without_revival(trial):
    t = trial
    headers = t.p.headers(t.p.session)
    first = start(t, headers=headers)
    assert first.status_code == 200
    query = issue(t, first)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: start(t), range(2)))
    assert all(r.status_code == 200 for r in responses) and len(attempt_rows(t)) == 3
    before = len(wire_events(t))
    assert callback(t, query).status_code in (400, 409)
    assert len(wire_events(t)) == before
    assert start(t, headers=headers).json() == first.json()
    assert "set-cookie" not in start(t, headers=headers).headers
    assert (
        t.p.login(browser=SensitiveBrowser(t.client), callback_browser=t.client)[0].status_code
        == 303
    )
    t.p.session = t.client.get("/v1/session").json()
    replay = start(t, headers=t.p.headers(t.p.session, headers["Idempotency-Key"]))
    assert (
        replay.status_code == 200
        and replay.json() == first.json()
        and "set-cookie" not in replay.headers
    )


@pytest.mark.parametrize(
    "change",
    [
        "missing-session",
        "wrong-session",
        "revoked-permission",
        "candidate-revised",
        "credential-changed",
    ],
)
def test_stale_callback_denied_before_custody_or_issuer(trial, change):
    t = trial
    first = start(t)
    assert first.status_code == 200
    query = issue(t, first)
    if change == "missing-session":
        t.client.cookies.delete(COOKIE)
    elif change == "wrong-session":
        assert (
            t.p.login(browser=SensitiveBrowser(t.client), callback_browser=t.client)[0].status_code
            == 303
        )
    elif change == "revoked-permission":
        with scoped_db(t) as db:
            db.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='test-admin'",
                (t.p.tenant,),
            )
    elif change == "candidate-revised":
        response = t.client.post(
            t.path + "/draft",
            json={
                "expected_revision": 1,
                "display_name": "Changed candidate",
                "client_id": "foundation-client",
                "provider_profile_id": t.record["provider_profile_id"],
            },
            headers=t.p.headers(t.p.session),
        )
        assert response.status_code == 200
    else:
        with scoped_db(t) as db:
            db.execute(
                "UPDATE aep.identity_providers SET candidate_credential_generation=NULL WHERE tenant_id=%s AND identity_provider_id=%s",
                (t.p.tenant, t.identity),
            )
    before = len(wire_events(t))
    custody = t.p.custody.observations()
    result = callback(t, query)
    assert result.status_code in (400, 401, 403, 409)
    assert (
        "set-cookie" not in result.headers
        and len(wire_events(t)) == before
        and t.p.custody.observations() == custody
    )
    assert attempt_rows(t)[0][1:3] == ("pending", None)


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "wrong-client"},
        {"nonce": "wrong-nonce"},
        {"iss": "https://wrong.invalid"},
        {"auth_time": 0},
        None,
    ],
)
def test_bad_verified_facts_never_publish_receipt(trial, claims):
    t = trial
    first = start(t)
    assert first.status_code == 200
    result = callback(t, issue(t, first, claims=claims, invalid=claims is None))
    assert result.status_code == 400 and "set-cookie" not in result.headers
    assert attempt_rows(t)[0][1:3] == ("failed", None)
    assert t.client.get(t.path).json()["state"] == "draft"


def test_authority_revoked_during_actual_tls_token_exchange_cannot_publish(trial):
    t = trial
    first = start(t)
    assert first.status_code == 200
    query = issue(t, first)
    hold = t.p.directory / "hold-token"
    fixture.protected_file(hold, b"declared barrier")
    before = len(wire_events(t))
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(callback, t, query)
        try:
            deadline = time.monotonic() + 2
            while len(wire_events(t)) < before + 2:
                assert time.monotonic() < deadline
                time.sleep(0.01)
            with scoped_db(t) as db:
                db.execute(
                    "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id='test-admin'",
                    (t.p.tenant,),
                )
        finally:
            hold.unlink(missing_ok=True)
        response = pending.result(timeout=5)
    assert response.status_code == 403 and "set-cookie" not in response.headers
    assert attempt_rows(t)[0][1:3] == ("exchanging", None)


def test_migration_rls_identity_immutability_and_atomic_rollback(trial):
    t = trial
    first = start(t)
    assert first.status_code == 200
    with t.p.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (t.p.other_tenant,))
        assert db.execute("SELECT test_id FROM aep.federation_tests").fetchall() == []
    for query in (
        "UPDATE aep.federation_tests SET context='{}' WHERE tenant_id=%s",
        "DELETE FROM aep.federation_tests WHERE tenant_id=%s",
    ):
        with pytest.raises(InsufficientPrivilege), t.p.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (t.p.tenant,))
            db.execute(query, (t.p.tenant,))
    with pytest.raises(RaiseException), scoped_db(t) as db:
        db.execute(
            "UPDATE aep.federation_tests SET state='failed',completed_event_id=start_event_id WHERE tenant_id=%s",
            (t.p.tenant,),
        )
    with pytest.raises(ForeignKeyViolation), scoped_db(t) as db:
        db.execute(
            "UPDATE aep.identity_providers SET current_test_id=%s WHERE tenant_id=%s AND identity_provider_id=%s",
            (first.json()["test_id"], t.p.tenant, t.p.provider),
        )
    assert t.p.database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.federation_tests'::regclass"
    ) == [(True, True)]
    assert attempt_rows(t)[0][1] == "pending"
    # Force the existing outbox boundary to fail; all new-test writes must roll back.
    before = {
        table: t.p.database.observe(
            "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (t.p.tenant,)
        )
        for table in (
            "federation_tests",
            "federation_audit",
            "federation_outbox",
            "idempotency_requests",
            "oidc_transactions",
        )
    }
    with scoped_db(t) as db:
        db.execute(
            "CREATE FUNCTION aep.refuse_test_outbox() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fixture outbox refusal'; END $$"
        )
        db.execute(
            "CREATE TRIGGER refuse_test_outbox BEFORE INSERT ON aep.federation_outbox FOR EACH ROW EXECUTE FUNCTION aep.refuse_test_outbox()"
        )
    try:
        assert start(t).status_code == 500
    finally:
        with scoped_db(t) as db:
            db.execute("DROP TRIGGER refuse_test_outbox ON aep.federation_outbox")
            db.execute("DROP FUNCTION aep.refuse_test_outbox()")
    assert {
        table: t.p.database.observe(
            "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (t.p.tenant,)
        )
        for table in before
    } == before


def test_distinct_manager_projection_does_not_invert_sensitive_session_provider_locks(trial):
    t = trial
    # Setup a second real identity/session and its explicit administrator grant.
    with httpx.Client(
        base_url=t.p.origin, verify=t.p.context, follow_redirects=False, trust_env=False, timeout=10
    ) as manager:
        assert t.p.login(browser=manager, claims={"sub": "second-manager"})[0].status_code == 303
        with scoped_db(t) as db:
            person = db.execute(
                "SELECT principal_id FROM aep.principals WHERE tenant_id=%s AND subject='second-manager'",
                (t.p.tenant,),
            ).fetchone()[0]
            db.execute(
                "INSERT INTO aep.group_memberships(tenant_id,group_id,user_id,revision) VALUES(%s,%s,%s,1)",
                (t.p.tenant, t.p.group, person),
            )
            db.execute(
                "UPDATE aep.principals SET access_state='active' WHERE tenant_id=%s AND principal_id=%s",
                (t.p.tenant, person),
            )
        # Exercise the relevant case: test a new candidate of A's own active provider.
        path = t.p.base + "/" + t.p.provider
        response = t.client.post(
            path + "/draft",
            json={
                "expected_revision": 1,
                "display_name": "Own provider candidate",
                "client_id": "foundation-client",
                "provider_profile_id": t.record["provider_profile_id"],
            },
            headers=t.p.headers(t.p.session),
        )
        assert response.status_code == 200
        active = SimpleNamespace(
            p=t.p, client=t.client, path=path, identity=t.p.provider, record=response.json()
        )
        staged = t.client.post(
            path + "/credentials",
            json={
                "expected_revision": 2,
                "method": "client_secret",
                "client_secret": (t.p.directory / "issuer-client-secret").read_text(),
                "declared_expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            },
            headers=t.p.headers(t.p.session),
        )
        assert staged.status_code == 200
        first = start(active, revision=2)
        assert (
            first.status_code == 200 and callback(active, issue(active, first)).status_code == 303
        )
        assert manager.get(path).json()["state"] == "tested"
        _, sensitive = t.p.login(
            browser=SensitiveBrowser(t.client), callback_browser=DeferredCallback()
        )
        with ThreadPoolExecutor(max_workers=2) as pool:
            with scoped_db(t) as blocker:
                blocker.execute(
                    "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s FOR UPDATE",
                    (t.p.tenant, digest(t.client.cookies.get(COOKIE))),
                )
                reading = pool.submit(manager.get, path)
                deadline = time.monotonic() + 3
                while not t.p.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
                try:
                    # This is the next lock taken by sensitive session rotation.
                    # The old projection held this provider UPDATE lock while
                    # waiting for the original A session, forming a cycle.
                    blocker.execute(
                        "SELECT identity_provider_id FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s FOR SHARE NOWAIT",
                        (t.p.tenant, t.p.provider),
                    )
                    rotating = pool.submit(
                        t.client.get, "/auth/callback/" + t.p.provider, params=sensitive
                    )
                finally:
                    blocker.rollback()
            assert reading.result(timeout=5).status_code == 200
            assert rotating.result(timeout=5).status_code == 303
        assert manager.get(path).json()["state"] == "draft"


@pytest.mark.parametrize(
    "name,key",
    [("aep-model-credential-" + "a" * 32, "api_key"), ("aep-credential-" + "b" * 32, "api_key")],
)
def test_federation_custody_fixture_rejects_cross_mode_name_or_key(trial, name, key):
    t = trial
    settings = t.p.custody.runtime_settings()["kubernetes_runtime"]
    token = Path(settings["token_file"]).read_text()
    with httpx.Client(verify=t.p.context, trust_env=False, timeout=3) as client:
        response = client.post(
            settings["api_origin"] + "/api/v1/namespaces/" + settings["namespace"] + "/secrets",
            headers={"Authorization": "Bearer " + token},
            json={
                "apiVersion": "v1",
                "kind": "Secret",
                "type": "Opaque",
                "immutable": True,
                "metadata": {"namespace": settings["namespace"], "name": name},
                "data": {key: base64.b64encode(b"fixture-only").decode()},
            },
        )
    assert response.status_code == 422


@pytest.mark.parametrize("kind", ["new", "replay", "conflict", "expired"])
def test_sensitive_proof_expiring_during_receipt_lock_denies_every_outcome(trial, kind):
    t = trial
    headers = t.p.headers(t.p.session)
    if kind != "new":
        assert start(t, headers=headers).status_code == 200
    # Explicit authority/deadline fault setup before the declared blocked request.
    expiry = datetime.now(UTC) + timedelta(seconds=2)
    with scoped_db(t) as db:
        db.execute(
            "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,'{sensitive_authentication_proof,expires_at}',%s) WHERE tenant_id=%s AND session_hash=%s",
            (Jsonb(expiry.isoformat()), t.p.tenant, digest(t.client.cookies.get(COOKIE))),
        )
        if kind == "expired":
            db.execute(
                "UPDATE aep.idempotency_requests SET expires_at=now()-interval '1 second' WHERE tenant_id=%s AND operation='start_federation_test' AND retry_key=%s",
                (t.p.tenant, headers["Idempotency-Key"]),
            )
    before = attempt_rows(t)
    scope = (
        t.p.tenant,
        t.p.person,
        "start_federation_test",
        t.path + "/test",
        headers["Idempotency-Key"],
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        with scoped_db(t) as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = pool.submit(
                start, t, headers=headers, revision=2 if kind == "conflict" else 1
            )
            try:
                deadline = time.monotonic() + 2
                while not t.p.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
                time.sleep(max(0, (expiry - datetime.now(UTC)).total_seconds()) + 0.05)
            finally:
                blocker.rollback()
        result = pending.result(timeout=5)
    assert result.status_code == 403 and "set-cookie" not in result.headers
    assert attempt_rows(t) == before


def test_expired_test_original_reply_does_not_recreate_transaction_or_cookie(trial):
    t = trial
    # Shorten the real proof's lifetime as an explicit expiry input; do not forge
    # a success proof or attempt. The product derives the matching test deadline.
    with scoped_db(t) as db:
        db.execute(
            "UPDATE aep.sessions SET authentication_metadata=jsonb_set(authentication_metadata,'{sensitive_authentication_proof,expires_at}',%s) WHERE tenant_id=%s AND session_hash=%s",
            (
                Jsonb((datetime.now(UTC) + timedelta(seconds=2)).isoformat()),
                t.p.tenant,
                digest(t.client.cookies.get(COOKIE)),
            ),
        )
    headers = t.p.headers(t.p.session)
    first = start(t, headers=headers)
    assert first.status_code == 200
    deadline = datetime.fromisoformat(first.json()["expires_at"])
    time.sleep(max(0, (deadline - datetime.now(UTC)).total_seconds()) + 0.05)
    assert (
        t.p.login(browser=SensitiveBrowser(t.client), callback_browser=t.client)[0].status_code
        == 303
    )
    t.p.session = t.client.get("/v1/session").json()
    before = attempt_rows(t)
    replay = start(t, headers=t.p.headers(t.p.session, headers["Idempotency-Key"]))
    assert (
        replay.status_code == 200
        and replay.json() == first.json()
        and "set-cookie" not in replay.headers
    )
    assert attempt_rows(t) == before and t.client.get(t.path).json()["state"] == "draft"


@pytest.mark.parametrize("trial", ["雪 ?#%"], indirect=True)
def test_unicode_tenant_start_and_replay_keep_exact_ascii_location(trial):
    t = trial
    # The tenant identity is a fixture input set before seed/login/grants. The
    # graded workflow below contains only the original start and exact retry.
    headers = t.p.headers(t.p.session)
    before = effects(t)
    first = start(t, headers=headers)
    assert first.status_code == 200
    expected = t.path + "/test"
    assert "%E9%9B%AA%20%3F%23%25" in expected
    assert first.headers["location"] == expected and expected.isascii()
    replay = start(t, headers=headers)
    assert replay.status_code == 200 and replay.json() == first.json()
    assert replay.headers["location"] == expected
    assert len(attempt_rows(t)) == 1 and effects(t) == before
    rows = t.p.database.observe(
        "SELECT location,response FROM aep.idempotency_requests "
        "WHERE tenant_id=%s AND operation='start_federation_test' AND retry_key=%s",
        (t.p.tenant, headers["Idempotency-Key"]),
    )
    assert len(rows) == 1 and rows[0] == (expected, first.json())
    for table in ("federation_audit", "federation_outbox"):
        assert t.p.database.observe(
            "SELECT count(*) FROM aep."
            + table
            + " WHERE tenant_id=%s AND record->>'operation'='start_federation_test'",
            (t.p.tenant,),
        ) == [(1,)]

    # The successful callback is another declared product step after the exact
    # original start/replay assertions; it must use the trusted tenant ID.
    completed = callback(t, issue(t, first))
    assert completed.status_code == 303
    assert completed.headers["location"] == (
        f"/t/{quote(t.p.tenant, safe='')}/settings/identity-providers"
    )
    assert "set-cookie" not in completed.headers and effects(t) == before
    assert attempt_rows(t)[0][1] == "passed"
    for table in ("federation_audit", "federation_outbox"):
        assert t.p.database.observe(
            "SELECT count(*) FROM aep."
            + table
            + " WHERE tenant_id=%s AND record->>'operation'='complete_federation_test'",
            (t.p.tenant,),
        ) == [(1,)]


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "serve":
        raise SystemExit("Only the owned TLS fixture invocation is supported")
    serve_tls(sys.argv[2])
