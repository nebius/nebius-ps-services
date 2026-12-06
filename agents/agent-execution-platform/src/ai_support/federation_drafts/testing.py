"""Candidate-bound OIDC tests; never login, activation, grants or credential promotion."""

import base64
import copy
import hashlib
import hmac
import re
import secrets
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, unquote_plus, urlencode, urlsplit

from fastapi import HTTPException, Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse

from ai_support.contracts import canonical_json
from ai_support.domain import COOKIE, fail, identifier
from ai_support.federation_drafts.credentials import CredentialCommands, _mac
from ai_support.login_connections import derive_callback
from ai_support.login_credentials import SecretLocation
from ai_support.login_freshness import LoginContractError, require_current_proof
from ai_support.security import digest, seal, unseal

TEST_COOKIE = "__Host-aep-federation-test"
PURPOSE = "federation_test"
_RESERVED_QUERY_NAMES = frozenset(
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
        "request",
        "request_uri",
        "response_mode",
    }
)
_COLUMNS = (
    "test_id,candidate_revision,principal_id,session_hash,context,browser_ciphertext,"
    "started_at,expires_at,state,receipt,start_event_id,completed_event_id"
)


def fingerprint(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def target_binding(pins):
    """Validate the closed producer pin shape; omit only its predecessor head."""
    digests = {
        "candidate_digest",
        "candidate_record_digest",
        "profile_digest",
        "runtime_digest",
        "credential_binding_digest",
        "custody",
    }
    fields = digests | {
        "candidate_revision",
        "credential_generation",
        "issuer",
        "client_id",
        "directory_id",
        "redirect_uri",
    }
    if not isinstance(pins, dict) or set(pins) != fields:
        fail(409)
    for key in digests:
        if not isinstance(pins[key], str) or re.fullmatch(r"[a-f0-9]{64}", pins[key]) is None:
            fail(409)
    for key, minimum in (("candidate_revision", 0), ("credential_generation", 1)):
        if type(pins[key]) is not int or not minimum <= pins[key] <= 9007199254740991:
            fail(409)
    for key in ("issuer", "client_id", "redirect_uri"):
        if not isinstance(pins[key], str) or not pins[key] or "\x00" in pins[key]:
            fail(409)
    if pins["directory_id"] is not None and (
        not isinstance(pins["directory_id"], str) or not pins["directory_id"]
    ):
        fail(409)
    return copy.deepcopy({key: value for key, value in pins.items() if key != "runtime_digest"})


def candidate_pins(head, operation, custody):
    """Pure identity only; live admission owns freshness and readiness checks."""
    record = head["record"]
    pins = {
        "candidate_revision": head["revision"],
        "candidate_digest": record["draft_digest"],
        "candidate_record_digest": fingerprint(record),
        "profile_digest": fingerprint(head["profile"]),
        "runtime_digest": head["runtime"],
        "credential_generation": head["attempt"],
        "credential_binding_digest": fingerprint(operation),
        "custody": custody,
        "issuer": record["issuer"],
        "client_id": record["client_id"],
        "directory_id": record["entra_directory_id"],
        "redirect_uri": record["redirect_uri"],
    }
    target_binding(pins)
    return pins


def utc(value):
    try:
        result = datetime.fromisoformat(value)
        if result.tzinfo is None or result.utcoffset() != timedelta(0):
            raise ValueError
        return result
    except (ValueError, TypeError):
        fail(409)


def authorization_redirect(endpoint, parameters):
    """Retain approved endpoint bytes while bounding the complete authorization URL."""
    try:
        endpoint.encode("utf-8", errors="strict")
        if not endpoint.isascii():
            raise ValueError
        if any(ord(char) <= 32 or ord(char) == 127 for char in endpoint) or any(
            char in endpoint for char in ("\\", "#")
        ):
            raise ValueError
        parts = urlsplit(endpoint)
        if (
            parts.scheme != "https"
            or not parts.netloc
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.netloc.endswith(":")
            or (parts.port is not None and parts.port < 1)
        ):
            raise ValueError
        for item in parts.query.split("&"):
            name = item.partition("=")[0]
            if re.search(r"%(?![0-9A-Fa-f]{2})", name):
                raise ValueError
            if unquote_plus(name, encoding="utf-8", errors="strict") in _RESERVED_QUERY_NAMES:
                raise ValueError
        result = endpoint + ("&" if "?" in endpoint else "?") + urlencode(parameters)
        if len(result.encode("utf-8", errors="strict")) > 32768:
            raise ValueError
        return result
    except (AttributeError, TypeError, ValueError, UnicodeError):
        fail(409)


class DiscoveryRequired(Exception):
    def __init__(self, context, profile):
        self.context, self.profile = context, profile


class FederationTesting:
    def __init__(self, domain, authentication, profiles, custody, origin):
        self.domain, self.authentication = domain, authentication
        self.profiles, self.custody, self.origin = profiles, custody, origin
        self.credentials = CredentialCommands(domain, profiles, custody, origin)

    def authority(self, db, tenant, session_hash):
        current = self.domain.current_session(db, tenant, session_hash)
        row = db.execute(
            "SELECT s.authentication_metadata,p.access_state FROM aep.sessions s "
            "JOIN aep.principals p USING(tenant_id,principal_id) "
            "WHERE s.tenant_id=%s AND s.session_hash=%s",
            (tenant, session_hash),
        ).fetchone()
        proof = None if row is None else row[0].get("sensitive_authentication_proof")
        if row is None or row[1] != "active":
            fail(403)
        try:
            require_current_proof(
                proof, current=current, recovery=self.domain.recovery, now=datetime.now(UTC)
            )
        except LoginContractError:
            fail(403)
        tenant_revision = db.execute(
            "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s", (tenant,)
        ).fetchone()[0]
        roles = db.execute(
            "SELECT a.role_id FROM aep.role_assignments a "
            "JOIN aep.group_memberships m USING(tenant_id,group_id) "
            "JOIN aep.groups g USING(tenant_id,group_id) "
            "WHERE m.user_id=%s AND a.application_project_id IS NULL "
            "AND g.application_project_id IS NULL",
            (current.principal_id,),
        ).fetchall()
        if not any(
            self.domain.roles.get(role, {}).get("scope") == "tenant"
            and "tenant.federation.manage" in self.domain.roles[role]["permissions"]
            for (role,) in roles
        ):
            fail(403)
        result = asdict(current)
        result["expires_at"] = current.expires_at.isoformat()
        result.update(
            tenant_authorization_revision=tenant_revision,
            proof_digest=fingerprint(proof),
            proof_expires_at=proof["expires_at"],
        )
        return result

    def authorize(self, db, request, session, *, original=None, mutation=False):
        if "tenant.federation.manage" not in session["governance_permissions"]:
            fail(403)
        key = None
        if mutation:
            keys = request.headers.getlist("idempotency-key")
            if len(keys) != 1 or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", keys[0]) is None:
                fail(422)
            key = self.domain.mutation(request, session, "tenant.federation.manage", self.origin)
        authority = self.authority(
            db, session["tenant_id"], digest(request.cookies.get(COOKIE, ""))
        )
        if authority["principal_id"] != session["principal_id"]:
            fail(401)
        if original is not None and authority != original:
            fail(403)
        return key, authority

    def candidate(self, db, tenant, identity, *, lock=False):
        head = self.credentials.head(db, tenant, identity, lock=lock)
        self.credentials.profile_digest(head)
        record = head["record"]
        if record["redirect_uri"] != derive_callback(self.origin, identity):
            fail(409)
        # The first qualified provider path is generic OIDC; directory evidence
        # is null, never inferred from a string in an unqualified provider token.
        if record["entra_directory_id"] is not None:
            fail(503)
        if head["attempt"] is None:
            fail(409)
        operation = self.credentials.operation(db, tenant, identity, head["attempt"], lock=lock)
        if (
            operation["status"] != "staged"
            or operation["candidate_revision"] != head["revision"]
            or operation["secret_location"] is None
            or operation["context"]["custody"] != self.custody.binding()
            or operation["metadata"]["method"] != "client_secret"
            or operation["metadata"]["expires_at_source"] != "administrator"
            or utc(operation["metadata"]["expires_at"]) <= datetime.now(UTC)
        ):
            fail(409)
        location = SecretLocation(**operation["secret_location"])
        if location.credential_generation != head["attempt"]:
            fail(409)
        profile = self.profiles[record["provider_profile_id"]]
        pins = candidate_pins(head, operation, self.custody.binding())
        return pins, profile, record, operation

    def receipt(self, db, tenant, identity, receipt_id, *, lock=False):
        """Resolve a public receipt by its stored scoped identity, never a test-ID alias."""
        rows = db.execute(
            "SELECT " + _COLUMNS + " FROM aep.federation_tests "
            "WHERE tenant_id=%s AND identity_provider_id=%s "
            "AND receipt->>'test_receipt_id'=%s LIMIT 2" + (" FOR UPDATE" if lock else ""),
            (tenant, identity, receipt_id),
        ).fetchall()
        if not rows:
            fail(404)
        if len(rows) != 1:
            fail(409)
        test = dict(zip(_COLUMNS.split(","), rows[0], strict=True))
        receipt = test["receipt"]
        self.domain.registry.validate("FederationTestReceipt", receipt)
        pins, authority = test["context"]["candidate"], test["context"]["authority"]
        target_binding(pins)
        expected = {
            "test_receipt_id": receipt_id,
            "tenant_id": tenant,
            "identity_provider_id": identity,
            "administrator_id": test["principal_id"],
            "administrator_session_id": test["session_hash"],
            "draft_digest": pins["candidate_digest"],
            "credential_generation": pins["credential_generation"],
            "recovery_generation": authority["recovery_generation"],
            "verified_directory_id": pins["directory_id"],
            "verified_client_id": pins["client_id"],
            "verified_issuer": pins["issuer"],
            "state": "passed",
        }
        if test["state"] != "passed" or any(
            receipt[key] != value for key, value in expected.items()
        ):
            fail(409)
        return test, receipt

    def row(self, db, tenant, identity, test_id):
        row = db.execute(
            "SELECT " + _COLUMNS + " FROM aep.federation_tests "
            "WHERE tenant_id=%s AND identity_provider_id=%s AND test_id=%s",
            (tenant, identity, test_id),
        ).fetchone()
        if row is None:
            fail(404)
        return dict(zip(_COLUMNS.split(","), row, strict=True))

    def eligible(self, db, tenant, identity, test, *, state, lock=True):
        """Resolve the stored binding under the caller's tenant guard, without I/O.

        Session authority precedes provider/credential locks. Read-only projection
        passes lock=False, retaining no provider lock across listed candidates.
        """
        if test["state"] != state or test["expires_at"] <= datetime.now(UTC):
            fail(409)
        current = db.execute(
            "SELECT current_test_id FROM aep.identity_providers "
            "WHERE tenant_id=%s AND identity_provider_id=%s",
            (tenant, identity),
        ).fetchone()
        if current is None or current[0] != test["test_id"]:
            fail(409)
        if self.authority(db, tenant, test["session_hash"]) != test["context"]["authority"]:
            fail(403)
        pins, profile, record, operation = self.candidate(db, tenant, identity, lock=lock)
        if pins != test["context"]["candidate"]:
            fail(409)
        return profile, record, operation

    def audit(self, db, tenant, identity, test, operation, outcome):
        event_id = identifier()
        event = {
            "event_id": event_id,
            "tenant_id": tenant,
            "actor_id": test["principal_id"],
            "operation": operation,
            "outcome": outcome,
            "resource_id": test["test_id"],
            "revision": test["candidate_revision"],
            "occurred_at": datetime.now(UTC).isoformat(),
            "changed_permissions": [],
        }
        self.domain.registry.validate("AccessAuditEvent", event)
        for table in ("federation_audit", "federation_outbox"):
            db.execute(
                f"INSERT INTO aep.{table} VALUES(%s,%s,%s,%s,%s)",
                (tenant, event_id, identity, test["candidate_revision"], Jsonb(event)),
            )
        return event_id

    def start_transaction(self, request, tenant, identity, value, discovery=None):
        if type(value.get("expected_revision")) is not int or value["expected_revision"] < 0:
            fail(422)
        with self.domain.session(request, tenant=tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            key, authority = self.authorize(db, request, session, mutation=True)

            def fresh():
                self.authorize(db, request, session, original=authority)

            def produce(_):
                pins, profile, record, _operation = self.candidate(db, tenant, identity, lock=True)
                if pins["candidate_revision"] != value["expected_revision"]:
                    fail(409)
                context = {"candidate": pins, "authority": authority}
                if discovery is None:
                    raise DiscoveryRequired(context, profile)
                if context != discovery:
                    fail(409)
                fresh()
                now = datetime.now(UTC)
                expires = min(
                    now + timedelta(minutes=5),
                    utc(authority["expires_at"]),
                    utc(authority["proof_expires_at"]),
                )
                test_id = identifier()
                browser, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
                state = seal(
                    self.domain.secret, "state", {"tenant_id": tenant, "random": identifier()}
                )
                context.update(state_hash=digest(state), browser_hash=digest(browser))
                payload = {
                    "purpose": PURPOSE,
                    "test_id": test_id,
                    "tenant_id": tenant,
                    "provider_id": identity,
                    "context": context,
                    "nonce": nonce,
                    "verifier": verifier,
                    "started_at": now.isoformat(),
                    "expires_at": expires.isoformat(),
                }
                challenge = (
                    base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                    .rstrip(b"=")
                    .decode()
                )
                params = {
                    "response_type": "code",
                    "client_id": record["client_id"],
                    "redirect_uri": record["redirect_uri"],
                    "scope": " ".join(record["scopes"]),
                    "state": state,
                    "nonce": nonce,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "max_age": "0",
                }
                endpoint = profile.endpoint("authorization")
                result = {
                    "test_id": test_id,
                    "redirect_url": authorization_redirect(endpoint, params),
                    "expires_at": expires.isoformat(),
                }
                self.domain.registry.validate("FederationTestStart", result)
                test = {
                    "test_id": test_id,
                    "principal_id": session["principal_id"],
                    "candidate_revision": pins["candidate_revision"],
                }
                event_id = self.audit(
                    db, tenant, identity, test, "start_federation_test", "succeeded"
                )
                db.execute(
                    "INSERT INTO aep.federation_tests("
                    + "tenant_id,identity_provider_id,"
                    + _COLUMNS
                    + ") "
                    "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending',NULL,%s,NULL)",
                    (
                        tenant,
                        identity,
                        test_id,
                        pins["candidate_revision"],
                        session["principal_id"],
                        authority["session_id"],
                        Jsonb(context),
                        seal(self.domain.secret, "federation-test-browser", {"browser": browser}),
                        now,
                        expires,
                        event_id,
                    ),
                )
                db.execute(
                    "INSERT INTO aep.oidc_transactions VALUES(%s,%s,%s,%s,%s,%s,%s)",
                    (
                        tenant,
                        digest(state),
                        digest(browser),
                        identity,
                        pins["candidate_revision"],
                        seal(self.domain.secret, "login-transaction", payload),
                        expires,
                    ),
                )
                db.execute(
                    "UPDATE aep.identity_providers SET current_test_id=%s WHERE tenant_id=%s AND identity_provider_id=%s",
                    (test_id, tenant, identity),
                )
                location = (
                    f"/v1/tenants/{quote(tenant, safe='')}/access/"
                    f"identity-providers/{quote(identity, safe='')}/test"
                )
                return 200, result, location

            result = self.domain.admitted(
                db,
                session,
                key,
                "start_federation_test",
                request.url.path,
                value,
                produce,
                validate_after_lock=fresh,
            )
            test = self.row(db, tenant, identity, result[1]["test_id"])
            # Receipt replay is independent of the candidate/profile/custody. A
            # different session cannot recover the original browser authority.
            browser = None
            current = db.execute(
                "SELECT current_test_id FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s",
                (tenant, identity),
            ).fetchone()
            if (
                test["session_hash"] == authority["session_id"]
                and test["state"] == "pending"
                and test["expires_at"] > datetime.now(UTC)
                and current
                and current[0] == test["test_id"]
            ):
                retained = db.execute(
                    "SELECT 1 FROM aep.oidc_transactions WHERE tenant_id=%s AND state_hash=%s AND browser_hash=%s AND expires_at>now()",
                    (tenant, test["context"]["state_hash"], test["context"]["browser_hash"]),
                ).fetchone()
                if retained:
                    try:
                        self.eligible(db, tenant, identity, test, state="pending")
                    except (HTTPException, ValueError, TypeError):
                        pass  # Historical receipt remains valid, but grants no cookie recovery.
                    else:
                        browser = unseal(
                            self.domain.secret,
                            "federation-test-browser",
                            test["browser_ciphertext"],
                        )["browser"]
            fresh()
        return result, browser, test["expires_at"]

    async def start(self, request, tenant, identity, value):
        try:
            return await run_in_threadpool(self.start_transaction, request, tenant, identity, value)
        except DiscoveryRequired as needed:
            context, profile = needed.context, needed.profile
        metadata = await self.authentication.issuer.request(
            "GET", profile=profile, purpose="discovery"
        )
        profile.verify_metadata(metadata)
        return await run_in_threadpool(
            self.start_transaction, request, tenant, identity, value, context
        )

    def consume(self, request, tenant, identity, state):
        with self.domain.session(request, tenant=tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            _, authority = self.authorize(db, request, session)
            row = db.execute(
                "SELECT payload,provider_revision,expires_at,browser_hash FROM aep.oidc_transactions WHERE tenant_id=%s AND state_hash=%s AND identity_provider_id=%s",
                (tenant, digest(state), identity),
            ).fetchone()
            if row is None:
                fail(400)
            try:
                payload = unseal(self.domain.secret, "login-transaction", row[0])
            except (ValueError, TypeError):
                fail(400)
            if not isinstance(payload, dict) or set(payload) != {
                "purpose",
                "test_id",
                "tenant_id",
                "provider_id",
                "context",
                "nonce",
                "verifier",
                "started_at",
                "expires_at",
            }:
                fail(400)
            test = self.row(db, tenant, identity, payload["test_id"])
            if (
                payload["purpose"] != PURPOSE
                or payload["tenant_id"] != tenant
                or payload["provider_id"] != identity
                or payload["context"] != test["context"]
                or test["context"]["authority"] != authority
                or payload["started_at"] != test["started_at"].isoformat()
                or utc(payload["expires_at"]) != test["expires_at"]
                or row[1] != test["candidate_revision"]
                or row[2] != test["expires_at"]
                or digest(state) != test["context"]["state_hash"]
                or row[3] != test["context"]["browser_hash"]
                or digest(request.cookies.get(TEST_COOKIE, "")) != row[3]
                or any(
                    not isinstance(payload[k], str) or not payload[k] for k in ("nonce", "verifier")
                )
            ):
                fail(400)
            profile, record, operation = self.eligible(db, tenant, identity, test, state="pending")
            if request.query_params.get("iss") != profile.data["issuer"]:
                fail(400)
            self.authorize(db, request, session, original=authority)
            deleted = db.execute(
                "DELETE FROM aep.oidc_transactions WHERE tenant_id=%s AND state_hash=%s AND browser_hash=%s AND expires_at>clock_timestamp() RETURNING state_hash",
                (tenant, digest(state), row[3]),
            ).fetchone()
            if deleted is None:
                fail(400)
            db.execute(
                "UPDATE aep.federation_tests SET state='exchanging' WHERE tenant_id=%s AND identity_provider_id=%s AND test_id=%s AND state='pending'",
                (tenant, identity, test["test_id"]),
            )
            self.authorize(db, request, session, original=authority)
        return test, payload, profile, record, operation

    def recheck_callback(self, request, tenant, identity, test_id):
        with self.domain.session(request, tenant=tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            test = self.row(db, tenant, identity, test_id)
            self.authorize(db, request, session, original=test["context"]["authority"])
            self.eligible(db, tenant, identity, test, state="exchanging")

    def finish(self, request, tenant, identity, test_id, claims=None):
        with self.domain.session(request, tenant=tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            test = self.row(db, tenant, identity, test_id)
            self.authorize(db, request, session, original=test["context"]["authority"])
            profile, record, operation = self.eligible(
                db, tenant, identity, test, state="exchanging"
            )
            receipt = None
            state = "failed"
            if claims is not None:
                now = datetime.now(UTC)
                authority = test["context"]["authority"]
                receipt = {
                    "test_receipt_id": test_id,
                    "tenant_id": tenant,
                    "identity_provider_id": identity,
                    "administrator_id": test["principal_id"],
                    "administrator_session_id": test["session_hash"],
                    "draft_digest": record["draft_digest"],
                    "credential_generation": operation["generation"],
                    "recovery_generation": authority["recovery_generation"],
                    "verified_directory_id": None,
                    "verified_client_id": record["client_id"],
                    "expires_at": min(
                        now + timedelta(minutes=5),
                        utc(authority["expires_at"]),
                        utc(authority["proof_expires_at"]),
                    ).isoformat(),
                    "state": "passed",
                    "verified_issuer": claims["iss"],
                    "provider_profile_id": profile.data["profile_id"],
                    "metadata_digest": profile.data["metadata_digest"],
                }
                self.domain.registry.validate("FederationTestReceipt", receipt)
                state = "passed"
            event_id = self.audit(
                db,
                tenant,
                identity,
                test,
                "complete_federation_test",
                "succeeded" if receipt else "failed",
            )
            db.execute(
                "UPDATE aep.federation_tests SET state=%s,receipt=%s,completed_event_id=%s WHERE tenant_id=%s AND identity_provider_id=%s AND test_id=%s",
                (state, Jsonb(receipt) if receipt else None, event_id, tenant, identity, test_id),
            )
            self.authorize(db, request, session, original=test["context"]["authority"])
            if test["expires_at"] <= datetime.now(UTC):
                fail(409)

    async def callback(self, request, tenant, identity, state):
        test, payload, profile, record, operation = await run_in_threadpool(
            self.consume, request, tenant, identity, state
        )
        try:
            if request.query_params.get("error"):
                fail(400)
            metadata = await self.authentication.issuer.request(
                "GET", profile=profile, purpose="discovery"
            )
            profile.verify_metadata(metadata)
            await run_in_threadpool(
                self.recheck_callback, request, tenant, identity, test["test_id"]
            )
            async with self.custody.observe(operation) as observed:
                if observed is None:
                    fail(400)
                location, material = observed
                if location != SecretLocation(
                    **operation["secret_location"]
                ) or not hmac.compare_digest(
                    _mac(self.domain.secret, operation, material.client_secret),
                    operation["secret_mac"],
                ):
                    fail(400)
                await run_in_threadpool(
                    self.recheck_callback, request, tenant, identity, test["test_id"]
                )
                response = await self.authentication.issuer.request(
                    "POST",
                    profile=profile,
                    purpose="token",
                    data={
                        "grant_type": "authorization_code",
                        "code": request.query_params["code"],
                        "redirect_uri": record["redirect_uri"],
                        "code_verifier": payload["verifier"],
                    },
                    auth=(record["client_id"], material.client_secret),
                )
            await run_in_threadpool(
                self.recheck_callback, request, tenant, identity, test["test_id"]
            )
            claims = await self.authentication.verified_claims(response, profile, record, payload)
            if datetime.fromtimestamp(claims["auth_time"], UTC) < test["started_at"] - timedelta(
                seconds=60
            ):
                fail(400)
        except Exception:
            await run_in_threadpool(self.finish, request, tenant, identity, test["test_id"])
            fail(400)
        await run_in_threadpool(self.finish, request, tenant, identity, test["test_id"], claims)
        return RedirectResponse(
            f"/t/{quote(tenant, safe='')}/settings/identity-providers", status_code=303
        )

    def project(self, db, tenant, identity, record):
        result = copy.deepcopy(record)
        current = db.execute(
            "SELECT current_test_id FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s",
            (tenant, identity),
        ).fetchone()
        if not current or current[0] is None:
            return result
        try:
            test = self.row(db, tenant, identity, current[0])
            self.eligible(db, tenant, identity, test, state="passed", lock=False)
            receipt = test["receipt"]
            self.domain.registry.validate("FederationTestReceipt", receipt)
            if utc(receipt["expires_at"]) <= datetime.now(UTC):
                return result
        except (HTTPException, ValueError, TypeError):
            return result
        result.update(state="tested", test_receipt_id=receipt["test_receipt_id"])
        return result


def install_routes(app, owner, *, body, query, admitted_response):
    @app.post(
        "/v1/tenants/{tenant_id}/access/identity-providers/{id}/test",
        operation_id="start_federation_test",
    )
    async def start(request: Request, tenant_id: str, id: str):
        query(request)
        value = await body(request, "AccessRevisionCommand")
        result, browser, expires = await owner.start(request, tenant_id, id, value)
        response = admitted_response(result)
        if browser is not None and expires > datetime.now(UTC):
            response.set_cookie(
                TEST_COOKIE,
                browser,
                max_age=max(0, int((expires - datetime.now(UTC)).total_seconds())),
                expires=expires.astimezone(UTC),
                secure=True,
                httponly=True,
                samesite="lax",
                path="/",
            )
        return response
