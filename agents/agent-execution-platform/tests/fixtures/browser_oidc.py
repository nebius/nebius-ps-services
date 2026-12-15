"""Closed synthetic browser issuer; tokens never seed product sessions or cookies."""

import base64
import hashlib
import re
import secrets
import threading
import time
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx
import jwt
from starlette.responses import RedirectResponse, Response
from tests.fixtures.foundation import b64url, oidc_discovery_metadata

from ai_support.contracts import canonical_json


class BrowserOIDC:
    """One fixed identity and a bounded, atomic, one-use authorization-code store."""

    def __init__(self, origin, provider, subject, key, client_secret, *, clock=time.time):
        if not re.fullmatch(r"https://127\.0\.0\.1:[1-9][0-9]{0,4}", origin):
            raise ValueError("fixture_origin")
        if not 1 <= urlsplit(origin).port <= 65535:
            raise ValueError("fixture_port")
        if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", item) for item in (provider, subject)):
            raise ValueError("fixture_identity")
        if not isinstance(client_secret, str) or not 32 <= len(client_secret) <= 256:
            raise ValueError("fixture_secret")
        self.issuer = origin.replace("127.0.0.1", "localhost") + "/__fixture_oidc"
        self.callback = origin + "/auth/callback/" + provider
        self.client_id = "foundation-client"
        self.subject = subject
        self._key, self._secret, self._clock = key, client_secret, clock
        self._lock = threading.Lock()
        self._codes, self._states = {}, set()
        self._closed = False
        self.profile = {
            "profile_id": "browser-fixture-oidc",
            "issuer": self.issuer,
            "authorization_endpoint": self.issuer + "/authorize",
            "token_endpoint": self.issuer + "/token",
            "jwks_uri": self.issuer + "/jwks",
            "client_auth_method": "client_secret_basic",
            "id_token_algorithms": ["RS256"],
            "authorization_response_iss_supported": True,
            "pkce_s256": True,
            "auth_time_max_age": True,
            "metadata_digest": "0" * 64,
            "client_assertion_algorithm": None,
        }
        self._metadata = canonical_json(oidc_discovery_metadata(self.profile))
        self.profile["metadata_digest"] = hashlib.sha256(self._metadata).hexdigest()
        numbers = key.public_key().public_numbers()
        self._jwk = {
            "kty": "RSA",
            "kid": "browser-fixture-signing-key",
            "use": "sig",
            "alg": "RS256",
            "n": b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
            "e": b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
        }

    @staticmethod
    def _form(raw, fields):
        if type(raw) is not bytes or not 0 < len(raw) <= 4096:
            raise ValueError("fixture_parameters")
        pairs = parse_qsl(raw.decode("ascii"), keep_blank_values=True, strict_parsing=True)
        result = dict(pairs)
        if (
            len(pairs) != len(result)
            or set(result) != fields
            or any(not v for v in result.values())
        ):
            raise ValueError("fixture_parameters")
        return result

    def authorize(self, query):
        value = self._form(
            query,
            {
                "response_type",
                "client_id",
                "redirect_uri",
                "scope",
                "state",
                "nonce",
                "code_challenge",
                "code_challenge_method",
                "max_age",
            },
        )
        if (
            value["response_type"] != "code"
            or value["client_id"] != self.client_id
            or value["redirect_uri"] != self.callback
            or value["scope"] != "openid profile email"
            or value["code_challenge_method"] != "S256"
            or value["max_age"] not in {"0", "3600"}
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", value["code_challenge"])
            or not re.fullmatch(r"[A-Za-z0-9_-]{32,2048}={0,2}", value["state"])
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", value["nonce"])
        ):
            raise ValueError("fixture_authorization")
        state_digest = hashlib.sha256(value["state"].encode()).digest()
        with self._lock:
            if self._closed or state_digest in self._states or len(self._states) >= 256:
                raise ValueError("fixture_authorization_state")
            now = int(self._clock())
            code = secrets.token_urlsafe(32)
            self._states.add(state_digest)
            self._codes[hashlib.sha256(code.encode()).digest()] = {
                "nonce": value["nonce"],
                "challenge": value["code_challenge"],
                "issued": now,
            }
        return (
            self.callback
            + "?"
            + urlencode({"state": value["state"], "code": code, "iss": self.issuer})
        )

    async def __call__(self, scope, receive, send):
        try:
            if scope["type"] != "http" or scope["method"] != "GET":
                raise ValueError("fixture_method")
            response = RedirectResponse(
                self.authorize(scope.get("query_string", b"")), status_code=303
            )
        except (ValueError, UnicodeError):
            response = Response(status_code=400)
        response.headers["Cache-Control"] = "no-store"
        await response(scope, receive, send)

    def transport(self, request):
        with self._lock:
            if self._closed:
                raise ValueError("fixture_issuer_closed")
            if (
                request.method == "GET"
                and str(request.url) == self.issuer + "/.well-known/openid-configuration"
            ):
                return httpx.Response(
                    200, content=self._metadata, headers={"content-type": "application/json"}
                )
            if request.method == "GET" and str(request.url) == self.profile["jwks_uri"]:
                return httpx.Response(200, json={"keys": [self._jwk]})
            if request.method != "POST" or str(request.url) != self.profile["token_endpoint"]:
                raise ValueError("fixture_undeclared_transport")
            try:
                if request.headers.get("content-type") != "application/x-www-form-urlencoded":
                    raise ValueError("fixture_content_type")
                value = self._form(
                    request.content, {"grant_type", "redirect_uri", "code", "code_verifier"}
                )
                expected = (
                    "Basic "
                    + base64.b64encode((self.client_id + ":" + self._secret).encode()).decode()
                )
                if (
                    not secrets.compare_digest(request.headers.get("authorization", ""), expected)
                    or value["grant_type"] != "authorization_code"
                    or value["redirect_uri"] != self.callback
                    or not re.fullmatch(r"[A-Za-z0-9_-]{43}", value["code"])
                    or not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", value["code_verifier"])
                ):
                    raise ValueError("fixture_redemption")
                code = hashlib.sha256(value["code"].encode()).digest()
                issued = self._codes.get(code)
                now = int(self._clock())
                if (
                    issued is None
                    or not issued["issued"] <= now < issued["issued"] + 300
                    or not secrets.compare_digest(
                        b64url(hashlib.sha256(value["code_verifier"].encode()).digest()),
                        issued["challenge"],
                    )
                ):
                    raise ValueError("fixture_redemption")
                token = jwt.encode(
                    {
                        "iss": self.issuer,
                        "aud": self.client_id,
                        "sub": self.subject,
                        "nonce": issued["nonce"],
                        "iat": now,
                        "exp": now + 300,
                        "auth_time": issued["issued"],
                        "email": "person@example.invalid",
                        "name": "Browser fixture person",
                    },
                    self._key,
                    algorithm="RS256",
                    headers={"kid": self._jwk["kid"], "typ": "JWT"},
                )
                del self._codes[code]
            except (ValueError, UnicodeError):
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(
                200,
                json={
                    "id_token": token,
                    "token_type": "Bearer",
                    "expires_in": 300,
                    "access_token": secrets.token_urlsafe(32),
                },
            )

    def resolve_host(self, host, *_args, **_kwargs):
        if self._closed or host != "localhost":
            raise ValueError("fixture_undeclared_hostname")
        return ["93.184.216.34"]

    def close(self):
        with self._lock:
            self._closed = True
            self._codes.clear()
            self._states.clear()
            self._key = self._secret = None
