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
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse

from ai_support.db.transaction import tenant_transaction
from ai_support.domain import COOKIE, fail, identifier
from ai_support.human_leases import HumanLeaseError, publish_created_oidc_session
from ai_support.login_connections import derive_callback, public_options, require_login_ready
from ai_support.login_credentials import CredentialBinding, SecretLocation
from ai_support.login_freshness import OidcEvidence, ReauthenticationBinding, make_oidc_proof
from ai_support.login_identity import (
    ExternalIdentity,
    require_same_identity,
    resolve_login_identity,
)
from ai_support.oidc_jwks import JWKSCache
from ai_support.oidc_profile import OIDCProfile
from ai_support.security import digest, seal, unseal
from ai_support.session_activity import issue_activity

TRANSACTION_COOKIE = "__Host-aep-login"
SENSITIVE = "sensitive_reauthentication"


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


def _session_times(signed_exp, validated_at):
    """Preserve the verified integer token ceiling without float or endpoint overflow."""
    if type(signed_exp) is not int:
        fail(400)
    try:
        token_expires = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=signed_exp)
    except (ValueError, OverflowError):
        fail(400)
    if token_expires <= validated_at:
        fail(400)
    expires = (
        token_expires
        if token_expires - validated_at <= timedelta(seconds=3600)
        else validated_at + timedelta(seconds=3600)
    )
    return token_expires, expires


class Authentication:
    def __init__(self, domain, issuer, credentials, public_origin):
        self.domain = domain
        self.issuer = issuer
        self.credentials = credentials
        self.public_origin = public_origin
        self.jwks_cache = JWKSCache()
        self.federation_testing = None

    def ready(self, tenant, provider, configuration, *, now):
        connection, profile, location = configuration
        require_supported_provider(connection)
        approved = OIDCProfile.from_mapping(profile)
        require_login_ready(connection, profile=approved, now=now)
        if (
            connection["tenant_id"] != tenant
            or connection["identity_provider_id"] != provider
            or connection["redirect_uri"] != derive_callback(self.public_origin, provider)
        ):
            fail(400)
        binding = CredentialBinding(
            tenant,
            provider,
            connection["credential"],
            None if location is None else SecretLocation(**location),
        )
        if binding.secret is None:
            fail(400)
        return connection, approved, binding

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
                    "SELECT identity_provider_id,connection,profile,credential_location "
                    "FROM aep.identity_providers WHERE state='active' "
                    "ORDER BY identity_provider_id LIMIT 11"
                ).fetchall()
                return public_options(
                    self.ready(tenant, row[0], row[1:], now=datetime.now(UTC))[0] for row in rows
                )
            row = connection.execute(
                "SELECT connection,profile,credential_location FROM aep.identity_providers WHERE identity_provider_id=%s AND state='active'",
                (provider,),
            ).fetchone()
            if row is None:
                fail(400)
            return tenant, row

    def predecessor(self, db, tenant, request, provider, *, lock=False):
        token = request.cookies.get(COOKIE, "")
        try:
            envelope = unseal(self.domain.secret, "session", token)
            if envelope["tenant_id"] != tenant:
                fail(401)
        except (ValueError, KeyError, TypeError):
            fail(401)
        current = self.domain.current_session(db, tenant, digest(token), lock=lock)
        if current.provider_id != provider:
            fail(401)
        return current

    def check_transaction(self, payload, *, tenant, provider, revision, expires, connection):
        if not isinstance(payload, dict) or set(payload) != {
            "purpose",
            "tenant_id",
            "provider_id",
            "provider_revision",
            "authorization_revision",
            "credential_generation",
            "recovery_generation",
            "client_id",
            "redirect_uri",
            "nonce",
            "verifier",
            "transaction_started_at",
            "expires_at",
            "predecessor",
        }:
            fail(400)
        try:
            started = datetime.fromisoformat(payload["transaction_started_at"])
            bound_expiry = datetime.fromisoformat(payload["expires_at"])
            valid_time = (
                started.tzinfo is not None
                and started.utcoffset() == timedelta(0)
                and bound_expiry == expires
                and timedelta(0) < expires - started <= timedelta(minutes=5)
                and started <= datetime.now(UTC) < expires
            )
        except (ValueError, TypeError, OverflowError):
            fail(400)
        if (
            not valid_time
            or payload["purpose"] not in ("login", SENSITIVE)
            or payload["tenant_id"] != tenant
            or payload["provider_id"] != provider
            or type(payload["provider_revision"]) is not int
            or payload["provider_revision"] != revision
            or connection["revision"] != revision
            or payload["recovery_generation"] != self.domain.recovery.recovery_generation
            or payload["client_id"] != connection["client_id"]
            or payload["redirect_uri"] != connection["redirect_uri"]
            or type(payload["credential_generation"]) is not int
            or payload["credential_generation"] != connection["credential"]["credential_generation"]
            or any(
                not isinstance(payload[key], str) or not payload[key]
                for key in ("nonce", "verifier")
            )
        ):
            fail(400)
        if payload["purpose"] == "login":
            if payload["predecessor"] is not None or payload["authorization_revision"] is not None:
                fail(400)
        elif (
            not isinstance(payload["predecessor"], dict)
            or set(payload["predecessor"]) != {"principal_id", "session_id", "issuer", "subject"}
            or type(payload["authorization_revision"]) is not int
        ):
            fail(400)

    def reauthentication_binding(self, payload, transaction_id):
        return ReauthenticationBinding(
            transaction_id=transaction_id,
            tenant_id=payload["tenant_id"],
            provider_id=payload["provider_id"],
            provider_revision=payload["provider_revision"],
            authorization_revision=payload["authorization_revision"],
            recovery_generation=payload["recovery_generation"],
            transaction_started_at=datetime.fromisoformat(payload["transaction_started_at"]),
            expires_at=datetime.fromisoformat(payload["expires_at"]),
            **payload["predecessor"],
        )

    def check_predecessor(self, db, request, payload, *, lock=False):
        current = self.predecessor(
            db, payload["tenant_id"], request, payload["provider_id"], lock=lock
        )
        predecessor = payload["predecessor"]
        if (
            any(getattr(current, field) != predecessor[field] for field in predecessor)
            or current.provider_revision != payload["provider_revision"]
            or current.authorization_revision != payload["authorization_revision"]
            or current.recovery_generation != payload["recovery_generation"]
        ):
            fail(401)
        return current

    async def login(self, request):
        if set(request.query_params) - {"tenant", "connection_id", "purpose"} or any(
            len(request.query_params.getlist(key)) != 1 for key in request.query_params
        ):
            fail(400)
        purpose = request.query_params.get("purpose", "login")
        if purpose not in ("login", SENSITIVE):
            fail(400)
        provider = request.query_params.get("connection_id", "")

        def prepare_login():
            tenant, configuration = self.lookup(
                request.query_params.get("tenant", ""),
                request.query_params.get("connection_id", ""),
            )
            connection, approved, _binding = self.ready(
                tenant, provider, configuration, now=datetime.now(UTC)
            )
            predecessor = None
            if purpose == SENSITIVE:
                with (
                    self.domain.pool.connection() as db,
                    tenant_transaction(db, tenant_id=tenant, principal_id="login"),
                ):
                    predecessor = self.predecessor(db, tenant, request, provider)
            return tenant, configuration, connection, approved, predecessor

        tenant, configuration, connection, approved, predecessor = await run_in_threadpool(
            prepare_login
        )
        # Provider and Secret IO never runs under a database lock.
        metadata = await self.issuer.request("GET", profile=approved, purpose="discovery")
        approved.verify_metadata(metadata)
        started = datetime.now(UTC)
        expires = started + timedelta(minutes=5)
        browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        state = seal(self.domain.secret, "state", {"tenant_id": tenant, "random": identifier()})
        payload = {
            "purpose": purpose,
            "tenant_id": tenant,
            "provider_id": provider,
            "provider_revision": connection["active_revision"],
            "authorization_revision": None
            if predecessor is None
            else predecessor.authorization_revision,
            "credential_generation": connection["credential"]["credential_generation"],
            "recovery_generation": self.domain.recovery.recovery_generation,
            "client_id": connection["client_id"],
            "redirect_uri": connection["redirect_uri"],
            "nonce": nonce,
            "verifier": verifier,
            "transaction_started_at": started.isoformat(),
            "expires_at": expires.isoformat(),
            "predecessor": None
            if predecessor is None
            else {
                "principal_id": predecessor.principal_id,
                "session_id": predecessor.session_id,
                "issuer": predecessor.issuer,
                "subject": predecessor.subject,
            },
        }

        def persist_transaction():
            with (
                self.domain.pool.connection() as db,
                tenant_transaction(db, tenant_id=tenant, principal_id="login"),
            ):
                db.execute(
                    "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (tenant,)
                )
                if purpose == SENSITIVE:
                    self.check_predecessor(db, request, payload, lock=True)
                active = db.execute(
                    "SELECT connection,profile,credential_location FROM aep.identity_providers "
                    "WHERE identity_provider_id=%s AND state='active' AND revision=%s FOR SHARE",
                    (provider, connection["active_revision"]),
                ).fetchone()
                if active != configuration:
                    fail(400)
                db.execute(
                    "INSERT INTO aep.oidc_transactions VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (
                        tenant,
                        digest(state),
                        digest(browser),
                        connection["identity_provider_id"],
                        connection["active_revision"],
                        seal(self.domain.secret, "login-transaction", payload),
                        expires,
                    ),
                )

        await run_in_threadpool(persist_transaction)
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
            "max_age": "0" if purpose == SENSITIVE else "3600",
        }
        response = RedirectResponse(
            approved.endpoint("authorization")
            + ("&" if "?" in approved.endpoint("authorization") else "?")
            + urlencode(params),
            status_code=303,
        )
        cookie(response, TRANSACTION_COOKIE, browser, 300)
        return response

    async def verified_claims(self, response, approved, connection, transaction):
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
        return claims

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

        def authenticated_purpose():
            with (
                self.domain.pool.connection() as db,
                tenant_transaction(db, tenant_id=tenant, principal_id="login"),
            ):
                stored = db.execute(
                    "SELECT payload FROM aep.oidc_transactions WHERE state_hash=%s "
                    "AND identity_provider_id=%s AND expires_at>now()",
                    (digest(state), provider),
                ).fetchone()
            if stored is None:
                fail(400)
            try:
                return unseal(self.domain.secret, "login-transaction", stored[0])["purpose"]
            except (ValueError, KeyError, TypeError):
                fail(400)

        purpose = await run_in_threadpool(authenticated_purpose)
        if purpose == "federation_test":
            if self.federation_testing is None:
                fail(503)
            return await self.federation_testing.callback(request, tenant, provider, state)
        if purpose not in ("login", SENSITIVE):
            fail(400)

        def consume_transaction():
            with (
                self.domain.pool.connection() as db,
                tenant_transaction(db, tenant_id=tenant, principal_id="login"),
            ):
                row = db.execute(
                    "DELETE FROM aep.oidc_transactions WHERE state_hash=%s AND browser_hash=%s AND identity_provider_id=%s AND expires_at>now() RETURNING payload,provider_revision,expires_at",
                    (digest(state), digest(request.cookies.get(TRANSACTION_COOKIE, "")), provider),
                ).fetchone()
                if row is None:
                    fail(400)
                configuration = db.execute(
                    "SELECT connection,profile,credential_location FROM aep.identity_providers WHERE identity_provider_id=%s AND state='active' AND revision=%s",
                    (provider, row[1]),
                ).fetchone()
            return row, configuration

        row, configuration = await run_in_threadpool(consume_transaction)
        if configuration is None or query.get("error"):
            fail(400)
        connection, approved, binding = self.ready(
            tenant, provider, configuration, now=datetime.now(UTC)
        )
        if query.get("iss") != approved.data["issuer"]:
            fail(400)
        transaction = unseal(self.domain.secret, "login-transaction", row[0])
        self.check_transaction(
            transaction,
            tenant=tenant,
            provider=provider,
            revision=row[1],
            expires=row[2],
            connection=connection,
        )
        if transaction["purpose"] == SENSITIVE:

            def validate_predecessor():
                with (
                    self.domain.pool.connection() as db,
                    tenant_transaction(db, tenant_id=tenant, principal_id="login"),
                ):
                    self.check_predecessor(db, request, transaction)

            await run_in_threadpool(validate_predecessor)
        metadata = await self.issuer.request("GET", profile=approved, purpose="discovery")
        approved.verify_metadata(metadata)
        async with self.credentials.borrow(
            binding, profile=approved, now=datetime.now(UTC)
        ) as material:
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
                auth=(connection["client_id"], material.client_secret),
            )
        claims = await self.verified_claims(response, approved, connection, transaction)
        bearer = seal(
            self.domain.secret,
            "session",
            {"tenant_id": tenant, "random": secrets.token_urlsafe(32)},
        )

        def establish_session():
            with (
                self.domain.pool.connection() as db,
                tenant_transaction(db, tenant_id=tenant, principal_id="login"),
            ):
                db.execute(
                    "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (tenant,)
                )
                current = (
                    self.check_predecessor(db, request, transaction, lock=True)
                    if transaction["purpose"] == SENSITIVE
                    else None
                )
                active = db.execute(
                    "SELECT connection,profile,credential_location FROM aep.identity_providers WHERE identity_provider_id=%s AND state='active' AND revision=%s FOR SHARE",
                    (provider, row[1]),
                ).fetchone()
                if active != configuration:
                    fail(401)
                now = datetime.now(UTC)
                token_expires, expires = _session_times(claims["exp"], now)
                self.ready(tenant, provider, active, now=now)
                self.check_transaction(
                    transaction,
                    tenant=tenant,
                    provider=provider,
                    revision=row[1],
                    expires=row[2],
                    connection=connection,
                )
                identity = ExternalIdentity(tenant, provider, claims["iss"], claims["sub"])
                proof = None
                if transaction["purpose"] == SENSITIVE:
                    # The predecessor lock can wait behind logout or another
                    # rotation. Freshness uses the clock after that wait.
                    now = datetime.now(UTC)
                    person = require_same_identity(
                        db, identity=identity, expected_principal_id=current.principal_id
                    )
                    proof = make_oidc_proof(
                        binding=self.reauthentication_binding(transaction, digest(state)),
                        current=current,
                        evidence=OidcEvidence(claims["iss"], claims["sub"], claims["auth_time"]),
                        recovery=self.domain.recovery,
                        proof_id=identifier(),
                        successor_session_id=digest(bearer),
                        successor_expires_at=expires,
                        verified_at=now,
                    )
                    db.execute(
                        "UPDATE aep.sessions SET revoked=true, authentication_metadata="
                        "jsonb_set(authentication_metadata, '{sensitive_authentication_proof}', 'null'::jsonb) "
                        "WHERE session_hash=%s",
                        (current.session_id,),
                    )
                else:
                    name = claims.get("name", "New user")
                    email = claims.get("email")
                    if (
                        not isinstance(name, str)
                        or not name
                        or len(name) > 512
                        or (email is not None and (not isinstance(email, str) or len(email) > 512))
                    ):
                        fail(400)
                    person = resolve_login_identity(
                        db, identity=identity, display_name=name, email=email
                    )
                if person.access_state not in ("active", "awaiting_assignment"):
                    fail(403)
                db.execute(
                    "INSERT INTO aep.sessions(tenant_id,session_hash,principal_id,identity_provider_id,provider_revision,expires_at,validated_at,authentication_metadata) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        tenant,
                        digest(bearer),
                        person.principal_id,
                        provider,
                        row[1],
                        expires,
                        now,
                        Jsonb(
                            {
                                "authorization_revision": person.authorization_revision,
                                "recovery_generation": self.domain.recovery.recovery_generation,
                                "sensitive_authentication_proof": proof,
                            }
                        ),
                    ),
                )
                issue_activity(db, tenant, digest(bearer), now, expires)
                try:
                    publish_created_oidc_session(
                        db,
                        self.domain,
                        session_hash=digest(bearer),
                        source_transaction_hash=digest(state),
                        source_purpose=transaction["purpose"],
                        original_id_token_expires_at=token_expires,
                    )
                except HumanLeaseError as error:
                    fail(400 if error.code == "expired" else 503)
            result = RedirectResponse("/", status_code=303)
            result.delete_cookie(
                TRANSACTION_COOKIE, path="/", secure=True, httponly=True, samesite="lax"
            )
            cookie(result, COOKIE, bearer, max(1, int((expires - now).total_seconds())))
            return result

        return await run_in_threadpool(establish_session)
