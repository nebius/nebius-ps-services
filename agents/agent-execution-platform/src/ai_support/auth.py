"""Single-use browser OIDC code flow; no principal injection seam."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import jwt
from fastapi import HTTPException
from starlette.responses import RedirectResponse

from ai_support.db.transaction import tenant_transaction
from ai_support.domain import COOKIE, fail, identifier
from ai_support.oidc_jwks import JWKSCache
from ai_support.oidc_profile import OIDCProfile
from ai_support.security import digest, seal, unseal

TRANSACTION_COOKIE = "__Host-aep-login"


def require_supported_provider(connection):
    if connection.get("provider_kind") != "oidc":
        fail(503)


def select_signing_jwk(document, kid):
    keys = document.get("keys")
    if (
        not isinstance(keys, list)
        or not 1 <= len(keys) <= 32
        or any(not isinstance(key, dict) for key in keys)
    ):
        fail(400)
    selected = [
        key
        for key in keys
        if key.get("kid") == kid
        and key.get("kty") == "RSA"
        and key.get("use", "sig") == "sig"
        and key.get("alg", "RS256") == "RS256"
    ]
    if len(selected) != 1:
        fail(400)
    return selected[0]


def cookie(response, name, value, age):
    response.set_cookie(
        name, value, max_age=age, secure=True, httponly=True, samesite="lax", path="/"
    )


class Authentication:
    def __init__(self, domain, issuer):
        self.domain = domain
        self.issuer = issuer
        self.jwks_cache = JWKSCache()

    def lookup(self, slug, provider=None):
        with self.domain.pool.connection() as connection, connection.transaction():
            connection.execute("SELECT set_config('aep.login_slug',%s,true)", (slug,))
            row = connection.execute(
                "SELECT tenant_id FROM aep.tenants WHERE slug=%s", (slug,)
            ).fetchone()
            if row is None:
                fail(400)
            tenant = row[0]
            connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
            if provider is None:
                rows = connection.execute(
                    "SELECT identity_provider_id,connection FROM aep.identity_providers WHERE state='active' ORDER BY identity_provider_id LIMIT 10"
                ).fetchall()
                return {
                    "connections": [
                        {"connection_id": r[0], "display_name": r[1]["display_name"]} for r in rows
                    ]
                }
            row = connection.execute(
                "SELECT connection,profile,credential_ciphertext FROM aep.identity_providers WHERE identity_provider_id=%s AND state='active'",
                (provider,),
            ).fetchone()
            if row is None:
                fail(400)
            return tenant, row[0], row[1], row[2]

    async def login(self, request):
        if set(request.query_params) - {"tenant", "connection_id"}:
            fail(400)
        tenant, connection, profile, _credential = self.lookup(
            request.query_params.get("tenant", ""), request.query_params.get("connection_id", "")
        )
        require_supported_provider(connection)
        approved = OIDCProfile.from_mapping(profile)
        metadata = await self.issuer.request("GET", profile=approved, purpose="discovery")
        approved.verify_metadata(metadata)
        browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        state = seal(self.domain.secret, "state", {"tenant_id": tenant, "random": identifier()})
        payload = seal(
            self.domain.secret, "login-transaction", {"nonce": nonce, "verifier": verifier}
        )
        with (
            self.domain.pool.connection() as db,
            tenant_transaction(db, tenant_id=tenant, principal_id="login"),
        ):
            db.execute(
                "INSERT INTO aep.oidc_transactions VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    tenant,
                    digest(state),
                    digest(browser),
                    connection["identity_provider_id"],
                    connection["active_revision"],
                    payload,
                    datetime.now(UTC) + timedelta(minutes=5),
                ),
            )
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        params = {
            "response_type": "code",
            "client_id": connection["client_id"],
            "redirect_uri": connection["redirect_uri"],
            "scope": " ".join(connection["scopes"]),
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "max_age": "3600",
        }
        response = RedirectResponse(
            approved.endpoint("authorization")
            + ("&" if "?" in approved.endpoint("authorization") else "?")
            + urlencode(params),
            status_code=303,
        )
        cookie(response, TRANSACTION_COOKIE, browser, 300)
        return response

    async def callback(self, request, provider):
        query = request.query_params
        if set(query) - {
            "code",
            "state",
            "iss",
            "error",
            "error_description",
            "session_state",
        } or any(len(query.getlist(k)) != 1 for k in query):
            fail(400)
        if bool(query.get("code")) == bool(query.get("error")):
            fail(400)
        state = query.get("state", "")
        try:
            tenant = unseal(self.domain.secret, "state", state)["tenant_id"]
        except (ValueError, KeyError, TypeError):
            fail(400)
        with (
            self.domain.pool.connection() as db,
            tenant_transaction(db, tenant_id=tenant, principal_id="login"),
        ):
            row = db.execute(
                "DELETE FROM aep.oidc_transactions WHERE state_hash=%s AND browser_hash=%s AND identity_provider_id=%s AND expires_at>now() RETURNING payload,provider_revision",
                (digest(state), digest(request.cookies.get(TRANSACTION_COOKIE, "")), provider),
            ).fetchone()
            if row is None:
                fail(400)
            configuration = db.execute(
                "SELECT connection,profile,credential_ciphertext FROM aep.identity_providers WHERE identity_provider_id=%s AND state='active' AND revision=%s",
                (provider, row[1]),
            ).fetchone()
        if configuration is None or query.get("error"):
            fail(400)
        connection, profile, credential = configuration
        require_supported_provider(connection)
        approved = OIDCProfile.from_mapping(profile)
        if query.get("iss") != approved.data["issuer"]:
            fail(400)
        metadata = await self.issuer.request("GET", profile=approved, purpose="discovery")
        approved.verify_metadata(metadata)
        transaction = unseal(self.domain.secret, "login-transaction", row[0])
        material = unseal(self.domain.secret, "issuer-credential", credential)
        response = await self.issuer.request(
            "POST",
            profile=approved,
            purpose="token",
            data={
                "grant_type": "authorization_code",
                "code": query["code"],
                "redirect_uri": connection["redirect_uri"],
                "code_verifier": transaction["verifier"],
            },
            auth=(connection["client_id"], material),
        )
        token = response.get("id_token")
        if not isinstance(token, str) or len(token) > 32768:
            fail(400)
        try:
            header = jwt.get_unverified_header(token)
            if (
                header.get("alg") != "RS256"
                or header.get("crit")
                or not isinstance(header.get("kid"), str)
            ):
                fail(400)
            try:
                jwks = await self.jwks_cache.get(
                    profile_digest=approved.digest,
                    endpoint=approved.endpoint("jwks"),
                    kid=header["kid"],
                    fetch=lambda: self.issuer.request("GET", profile=approved, purpose="jwks"),
                )
            except ValueError:
                raise HTTPException(400) from None
            selected = select_signing_jwk(jwks, header["kid"])
            key = jwt.PyJWK.from_dict(selected, algorithm="RS256").key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=connection["client_id"],
                issuer=approved.data["issuer"],
                options={"require": ["iss", "sub", "aud", "iat", "exp", "nonce", "auth_time"]},
            )
            if (
                claims["nonce"] != transaction["nonce"]
                or not isinstance(claims["sub"], str)
                or not claims["sub"]
            ):
                fail(400)
            if (
                any(type(claims[k]) is not int for k in ("exp", "iat", "auth_time"))
                or claims["auth_time"] > time.time() + 60
                or time.time() - claims["auth_time"] > 3600
            ):
                fail(400)
            audience = claims["aud"]
            if (
                (isinstance(audience, list) and len(audience) > 1) or "azp" in claims
            ) and claims.get("azp") != connection["client_id"]:
                fail(400)
        except jwt.PyJWTError:
            raise HTTPException(400) from None
        now = datetime.now(UTC)
        expires = datetime.fromtimestamp(min(claims["exp"], now.timestamp() + 3600), UTC)
        bearer = seal(
            self.domain.secret,
            "session",
            {"tenant_id": tenant, "random": secrets.token_urlsafe(32)},
        )
        with (
            self.domain.pool.connection() as db,
            tenant_transaction(db, tenant_id=tenant, principal_id="login"),
        ):
            active = db.execute(
                "SELECT revision FROM aep.identity_providers WHERE identity_provider_id=%s AND state='active' FOR SHARE",
                (provider,),
            ).fetchone()
            if active is None or active[0] != row[1]:
                fail(401)
            person = db.execute(
                "SELECT principal_id,access_state FROM aep.principals WHERE identity_provider_id=%s AND issuer=%s AND subject=%s",
                (provider, claims["iss"], claims["sub"]),
            ).fetchone()
            if person is None:
                principal = identifier()
                name = claims.get("name", "New user")
                email = claims.get("email", "")
                if (
                    not isinstance(name, str)
                    or not name
                    or len(name) > 512
                    or not isinstance(email, str)
                    or len(email) > 512
                ):
                    fail(400)
                db.execute(
                    "INSERT INTO aep.principals VALUES (%s,%s,%s,%s,%s,%s,%s,'awaiting_assignment',1) ON CONFLICT (tenant_id,identity_provider_id,issuer,subject) DO NOTHING",
                    (tenant, principal, provider, claims["iss"], claims["sub"], email, name),
                )
                person = db.execute(
                    "SELECT principal_id,access_state FROM aep.principals WHERE identity_provider_id=%s AND issuer=%s AND subject=%s",
                    (provider, claims["iss"], claims["sub"]),
                ).fetchone()
            if person is None or person[1] not in ("active", "awaiting_assignment"):
                fail(403)
            db.execute(
                "INSERT INTO aep.sessions(tenant_id,session_hash,principal_id,identity_provider_id,provider_revision,expires_at,validated_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (tenant, digest(bearer), person[0], provider, row[1], expires, now),
            )
        result = RedirectResponse("/", status_code=303)
        result.delete_cookie(
            TRANSACTION_COOKIE, path="/", secure=True, httponly=True, samesite="lax"
        )
        cookie(result, COOKIE, bearer, max(1, int((expires - now).total_seconds())))
        return result
