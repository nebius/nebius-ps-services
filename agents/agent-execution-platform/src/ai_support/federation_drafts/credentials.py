"""Tenant credential admission, one-send dispatch and metadata reconciliation."""

import copy
import hashlib
import hmac
import json
import re
import secrets
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import HTTPException, Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.contracts import canonical_json
from ai_support.domain import COOKIE, fail, identifier
from ai_support.federation_drafts.credential_custody import CustodyRejected, CustodyUncertain
from ai_support.security import digest

_COLUMNS = (
    "generation,candidate_revision,principal_id,status,metadata,context,secret_mac,secret_location"
)
_NAMES = _COLUMNS.split(",")


def runtime_digest(state, revision, connection, profile, location):
    """The single fingerprint of the actual published login head."""
    return _hash([state, revision, connection, profile, location])


def absent_credential():
    return {
        "credential_generation": 0,
        "status": "absent",
        "expires_at": None,
        "method": "client_secret",
        "expires_at_source": "unknown",
        "certificate_sha256": None,
    }


def credential_metadata(metadata, status):
    result = copy.deepcopy(metadata)
    result["status"] = {"accepted": "uncertain", "failed": "absent"}.get(status, status)
    return result


def reconciliation_location(tenant, identity, generation):
    return (
        f"/v1/tenants/{quote(tenant, safe='')}/access/identity-providers/"
        f"{quote(identity, safe='')}/credentials/{generation}/reconcile"
    )


def unresolved_location(db, tenant, identity):
    row = db.execute(
        "SELECT generation FROM aep.federation_credentials WHERE tenant_id=%s "
        "AND identity_provider_id=%s AND status IN ('accepted','uncertain')",
        (tenant, identity),
    ).fetchone()
    return reconciliation_location(tenant, identity, row[0]) if row else None


def _hash(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def _mac(secret, operation, material):
    binding = {
        key: operation["context"][key] for key in ("tenant_id", "identity_provider_id", "nonce")
    }
    binding.update(
        revision=operation["candidate_revision"],
        generation=operation["generation"],
        method="client_secret",
        expires_at=operation["metadata"]["expires_at"],
    )
    return hmac.new(
        secret,
        b"aep:federation-credential:v1\x00" + canonical_json(binding) + b"\x00" + material.encode(),
        hashlib.sha256,
    ).hexdigest()


class CredentialCommands:
    def __init__(self, domain, profiles, custody, origin):
        self.domain, self.profiles, self.custody, self.origin = domain, profiles, custody, origin

    def lookup(self, request, tenant, identity, key):
        with self.domain.session(request, tenant=tenant) as (db, session, _):
            if "tenant.federation.manage" not in session["governance_permissions"]:
                fail(403)
            if (
                re.fullmatch(r"[A-Za-z0-9_-]{1,512}", identity) is None
                or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key) is None
            ):
                fail(422)
            row = db.execute(
                "SELECT generation,status,metadata FROM aep.federation_credentials "
                "WHERE tenant_id=%s AND identity_provider_id=%s AND principal_id=%s "
                "AND retry_key=%s",
                (tenant, identity, session["principal_id"], key),
            ).fetchone()
            # PostgreSQL transaction time can precede an authorization lock wait.
            if datetime.fromisoformat(session["expires_at"]) <= datetime.now(UTC):
                fail(401)
            if row is None:
                fail(404)
            metadata = credential_metadata(row[2], row[1])
            if metadata["credential_generation"] != row[0]:
                fail(503)
            return metadata, reconciliation_location(tenant, identity, row[0])

    def authorize(self, request, session):
        key = self.domain.mutation(request, session, "tenant.federation.manage", self.origin)
        # This route uses the canonical, narrower key alphabet and one transport identity.
        if len(request.headers.getlist("idempotency-key")) != 1 or not re.fullmatch(
            r"[A-Za-z0-9_-]{16,128}", key
        ):
            fail(422)
        if datetime.fromisoformat(session["expires_at"]) <= datetime.now(UTC):
            fail(401)
        return key

    def head(self, db, tenant, identity, *, lock=False):
        if re.fullmatch(r"[A-Za-z0-9_-]{1,512}", identity) is None:
            fail(422)
        row = db.execute(
            "SELECT i.candidate_revision,i.candidate_credential_generation,r.record,r.profile,"
            "i.state,i.revision,i.connection,i.profile,i.credential_location "
            "FROM aep.identity_providers i JOIN aep.federation_revisions r "
            "ON r.tenant_id=i.tenant_id AND r.identity_provider_id=i.identity_provider_id "
            "AND r.revision=i.candidate_revision WHERE i.tenant_id=%s "
            "AND i.identity_provider_id=%s" + (" FOR UPDATE OF i" if lock else ""),
            (tenant, identity),
        ).fetchone()
        if row is None:
            fail(404)
        last = db.execute(
            "SELECT generation FROM aep.federation_credentials WHERE tenant_id=%s "
            "AND identity_provider_id=%s ORDER BY generation DESC LIMIT 1",
            (tenant, identity),
        ).fetchone()
        return {
            "revision": row[0],
            "attempt": row[1],
            "record": row[2],
            "profile": row[3],
            "runtime": runtime_digest(*row[4:]),
            "latest": max(last[0] if last else 0, row[6]["credential"]["credential_generation"]),
        }

    def profile_digest(self, head):
        if self.profiles is None:
            fail(503)
        record = head["record"]
        profile = self.profiles.get(record["provider_profile_id"])
        if profile is None:
            fail(422)
        document = json.loads(json.dumps(dict(profile.data)))
        if document != head["profile"] or record["issuer"] != document["issuer"]:
            fail(409)
        if (
            record["provider_kind"] != "oidc"
            or document["client_auth_method"] != "client_secret_basic"
            or document["client_assertion_algorithm"] is not None
            or document["id_token_algorithms"] != ["RS256"]
        ):
            fail(503)
        if record["client_id"] is None:
            fail(409)
        return _hash(document)

    def authority(self, db, session, session_hash):
        current = self.domain.current_session(db, session["tenant_id"], session_hash)
        if current.expires_at <= datetime.now(UTC):
            fail(401)
        return {
            "session_hash": session_hash,
            "principal_id": current.principal_id,
            "principal_revision": current.authorization_revision,
            "tenant_revision": session["authorization_revision"],
            "authentication_provider_id": current.provider_id,
            "authentication_provider_revision": current.provider_revision,
            "recovery_generation": current.recovery_generation,
        }

    def duplicate(self, db, tenant, identity, principal, key):
        row = db.execute(
            "SELECT generation FROM aep.federation_credentials WHERE tenant_id=%s "
            "AND identity_provider_id=%s AND ((principal_id=%s AND retry_key=%s) "
            "OR status IN ('accepted','uncertain')) ORDER BY generation DESC LIMIT 1",
            (tenant, identity, principal, key),
        ).fetchone()
        if row:
            raise HTTPException(
                409, headers={"Location": reconciliation_location(tenant, identity, row[0])}
            )

    def preflight(self, request, tenant, identity):
        with self.domain.session(request, tenant=tenant) as (db, session, _):
            key = self.authorize(request, session)
            head = self.head(db, tenant, identity)
            self.duplicate(db, tenant, identity, session["principal_id"], key)
            return {
                **self.authority(db, session, digest(request.cookies.get(COOKIE, ""))),
                "tenant_id": tenant,
                "identity_provider_id": identity,
                "key": key,
                "candidate_revision": head["revision"],
                "predecessor_generation": head["latest"],
                "predecessor_attempt": head["attempt"],
                "runtime": head["runtime"],
                "profile": self.profile_digest(head),
                "custody": self.custody.binding(),
            }

    def admit(self, request, tenant, identity, capture, value):
        if value["method"] != "client_secret":
            fail(503)
        material = value["client_secret"]
        if not 1 <= len(material.encode()) <= 4096 or type(value["expected_revision"]) is not int:
            fail(422)
        expires = datetime.fromisoformat(value["declared_expires_at"])
        if expires <= datetime.now(UTC):
            fail(422)
        with self.domain.session(request, tenant=tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            key = self.authorize(request, session)
            head = self.head(db, tenant, identity, lock=True)
            self.duplicate(db, tenant, identity, session["principal_id"], key)
            current = {
                **self.authority(db, session, digest(request.cookies.get(COOKIE, ""))),
                "tenant_id": tenant,
                "identity_provider_id": identity,
                "key": key,
                "candidate_revision": head["revision"],
                "predecessor_generation": head["latest"],
                "predecessor_attempt": head["attempt"],
                "runtime": head["runtime"],
                "profile": self.profile_digest(head),
                "custody": self.custody.binding(),
            }
            if current != capture or value["expected_revision"] != head["revision"]:
                fail(409)
            if expires <= datetime.now(UTC):
                fail(422)
            generation = head["latest"] + 1
            context = {**capture, "nonce": secrets.token_hex(16)}
            context.pop("key")
            operation = {
                "generation": generation,
                "candidate_revision": head["revision"],
                "principal_id": session["principal_id"],
                "status": "accepted",
                "context": context,
                "metadata": {
                    "credential_generation": generation,
                    "status": "uncertain",
                    "expires_at": expires.isoformat(),
                    "method": "client_secret",
                    "expires_at_source": "administrator",
                    "certificate_sha256": None,
                },
                "secret_location": None,
            }
            operation["secret_mac"] = _mac(self.domain.secret, operation, material)
            db.execute(
                "INSERT INTO aep.federation_credentials "
                "(tenant_id,identity_provider_id,generation,candidate_revision,principal_id,retry_key,"
                "status,metadata,context,secret_mac) VALUES (%s,%s,%s,%s,%s,%s,'accepted',%s,%s,%s)",
                (
                    tenant,
                    identity,
                    generation,
                    head["revision"],
                    session["principal_id"],
                    key,
                    Jsonb(operation["metadata"]),
                    Jsonb(context),
                    operation["secret_mac"],
                ),
            )
            db.execute(
                "UPDATE aep.identity_providers SET candidate_credential_generation=%s "
                "WHERE tenant_id=%s AND identity_provider_id=%s",
                (generation, tenant, identity),
            )
            self.audit(
                db, session, identity, head["revision"], "admit_federation_credential", "succeeded"
            )
        return operation

    def operation(self, db, tenant, identity, generation, *, lock=True):
        row = db.execute(
            f"SELECT {_COLUMNS} FROM aep.federation_credentials WHERE tenant_id=%s "
            "AND identity_provider_id=%s AND generation=%s" + (" FOR UPDATE" if lock else ""),
            (tenant, identity, generation),
        ).fetchone()
        if row is None:
            fail(404)
        return dict(zip(_NAMES, row, strict=True))

    def reconcile_preflight(self, request, tenant, identity):
        with self.domain.session(request, tenant=tenant) as (db, session, _):
            self.authorize(request, session)
            self.head(db, tenant, identity)

    def valid(self, db, session, head, operation):
        context = operation["context"]
        try:
            original = self.authority(db, session, context["session_hash"])
            return (
                all(original[key] == context[key] for key in original)
                and session["authorization_revision"] == context["tenant_revision"]
                and head["revision"] == operation["candidate_revision"]
                and head["attempt"] == operation["generation"]
                and head["latest"] == operation["generation"]
                and head["runtime"] == context["runtime"]
                and self.profile_digest(head) == context["profile"]
                and self.custody.binding() == context["custody"]
                and datetime.fromisoformat(operation["metadata"]["expires_at"]) > datetime.now(UTC)
            )
        except HTTPException:
            return False

    def transition(self, db, tenant, identity, operation, status, location=None):
        row = db.execute(
            "UPDATE aep.federation_credentials SET status=%s,secret_location=%s "
            "WHERE tenant_id=%s AND identity_provider_id=%s AND generation=%s AND status=%s "
            "RETURNING generation",
            (
                status,
                Jsonb(location) if location else None,
                tenant,
                identity,
                operation["generation"],
                operation["status"],
            ),
        ).fetchone()
        if row is None:
            fail(409)
        operation["status"], operation["secret_location"] = status, location

    def dispatch(self, request, tenant, identity, generation):
        with self.domain.session(request, tenant=tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            self.authorize(request, session)
            head = self.head(db, tenant, identity, lock=True)
            operation = self.operation(db, tenant, identity, generation)
            if operation["status"] != "accepted":
                return None
            status = "uncertain" if self.valid(db, session, head, operation) else "failed"
            self.transition(db, tenant, identity, operation, status)
            if status == "failed":
                self.audit(
                    db,
                    session,
                    identity,
                    operation["candidate_revision"],
                    "stage_federation_credential",
                    "failed",
                )
        # Returning only after context exit makes a definite commit the send permit.
        return operation if status == "uncertain" else None

    def audit(self, db, session, identity, revision, operation, outcome):
        event = {
            "event_id": identifier(),
            "tenant_id": session["tenant_id"],
            "actor_id": session["principal_id"],
            "operation": operation,
            "outcome": outcome,
            "resource_id": identity,
            "revision": revision,
            "occurred_at": datetime.now(UTC).isoformat(),
            "changed_permissions": [],
        }
        self.domain.registry.validate("AccessAuditEvent", event)
        for table in ("federation_audit", "federation_outbox"):
            db.execute(
                f"INSERT INTO aep.{table} VALUES (%s,%s,%s,%s,%s)",
                (session["tenant_id"], event["event_id"], identity, revision, Jsonb(event)),
            )

    def reconcile_transaction(
        self,
        request,
        tenant,
        identity,
        generation,
        value,
        *,
        observed=None,
        rejected=False,
        finish=False,
        ingress=False,
    ):
        with self.domain.session(request, tenant=tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            key = self.authorize(request, session)
            head = self.head(db, tenant, identity, lock=True)
            if value["expected_revision"] != head["revision"]:
                fail(409)
            operation = self.operation(db, tenant, identity, generation)
            if (
                operation["status"] == "staged"
                and operation["candidate_revision"] != head["revision"]
            ):
                fail(409)
            if not finish and operation["status"] == "uncertain":
                return operation
            location = reconciliation_location(tenant, identity, generation)

            def apply(_=None):
                if operation["status"] == "accepted":
                    self.transition(db, tenant, identity, operation, "failed")
                    self.audit(
                        db,
                        session,
                        identity,
                        operation["candidate_revision"],
                        "reconcile_federation_credential",
                        "failed",
                    )
                elif operation["status"] == "uncertain" and (rejected or observed is not None):
                    secret_location = None
                    matching = False
                    if observed is not None:
                        actual, material = observed
                        matching = hmac.compare_digest(
                            _mac(self.domain.secret, operation, material.client_secret),
                            operation["secret_mac"],
                        )
                        if matching:
                            secret_location = {
                                "namespace": actual.namespace,
                                "name": actual.name,
                                "uid": actual.uid,
                                "credential_generation": generation,
                                "data_keys": dict(actual.data_keys),
                            }
                    status = (
                        "staged"
                        if matching and self.valid(db, session, head, operation)
                        else "failed"
                    )
                    self.transition(db, tenant, identity, operation, status, secret_location)
                    self.audit(
                        db,
                        session,
                        identity,
                        operation["candidate_revision"],
                        "stage_federation_credential"
                        if ingress
                        else "reconcile_federation_credential",
                        "succeeded" if status == "staged" else "failed",
                    )
                metadata = credential_metadata(operation["metadata"], operation["status"])
                self.domain.registry.validate("FederationCredentialMetadata", metadata)
                return 200, metadata, location

            if ingress:
                return apply()[1]
            # Only the safe revision command enters generic replay; never ingress material.
            return self.domain.admitted(
                db, session, key, "reconcile_federation_credential", request.url.path, value, apply
            )


def install_routes(
    app, domain, *, profiles, custody, body, query, output, admitted_response, origin
):
    commands = CredentialCommands(domain, profiles, custody, origin)
    base = "/v1/tenants/{tenant_id}/access/identity-providers/{id}/credentials"

    @app.get(
        base + "/operations/{operation_key}", operation_id="get_federation_credential_operation"
    )
    async def lookup(request: Request, tenant_id: str, id: str, operation_key: str):
        query(request)
        metadata, location = await run_in_threadpool(
            commands.lookup, request, tenant_id, id, operation_key
        )
        response = output("FederationCredentialMetadata", metadata)
        response.headers["Location"] = location
        return response

    @app.post(base, operation_id="stage_federation_credential")
    async def stage(request: Request, tenant_id: str, id: str):
        query(request)
        capture = await run_in_threadpool(commands.preflight, request, tenant_id, id)
        value = await body(request, "FederationCredentialSubmission", limit=65_536)
        operation = await run_in_threadpool(commands.admit, request, tenant_id, id, capture, value)
        permit = await run_in_threadpool(
            commands.dispatch, request, tenant_id, id, operation["generation"]
        )
        command = {"expected_revision": value["expected_revision"]}
        rejected = False
        if permit is not None:
            try:
                async with custody.observe(permit, value["client_secret"]) as observed:
                    metadata = await run_in_threadpool(
                        commands.reconcile_transaction,
                        request,
                        tenant_id,
                        id,
                        operation["generation"],
                        command,
                        observed=observed,
                        finish=True,
                        ingress=True,
                    )
                    return output("FederationCredentialMetadata", metadata)
            except CustodyRejected:
                rejected = True
            except CustodyUncertain:
                pass
        metadata = await run_in_threadpool(
            commands.reconcile_transaction,
            request,
            tenant_id,
            id,
            operation["generation"],
            command,
            rejected=rejected,
            finish=True,
            ingress=True,
        )
        response = output("FederationCredentialMetadata", metadata)
        response.headers["Location"] = reconciliation_location(
            tenant_id, id, operation["generation"]
        )
        return response

    @app.post(
        base + "/{credential_generation}/reconcile", operation_id="reconcile_federation_credential"
    )
    async def reconcile(request: Request, tenant_id: str, id: str, credential_generation: str):
        query(request)
        if re.fullmatch(r"[1-9][0-9]{0,18}", credential_generation) is None:
            fail(422)
        generation = int(credential_generation)
        if generation > 2**63 - 1:
            fail(422)
        await run_in_threadpool(commands.reconcile_preflight, request, tenant_id, id)
        value = await body(request, "AccessRevisionCommand")
        if type(value["expected_revision"]) is not int:
            fail(422)
        first = await run_in_threadpool(
            commands.reconcile_transaction, request, tenant_id, id, generation, value
        )
        if not isinstance(first, dict):
            return admitted_response(first)
        try:
            async with custody.observe(first) as observed:
                result = await run_in_threadpool(
                    commands.reconcile_transaction,
                    request,
                    tenant_id,
                    id,
                    generation,
                    value,
                    observed=observed,
                    finish=True,
                )
        except CustodyUncertain:
            result = await run_in_threadpool(
                commands.reconcile_transaction,
                request,
                tenant_id,
                id,
                generation,
                value,
                finish=True,
            )
        return admitted_response(result)
