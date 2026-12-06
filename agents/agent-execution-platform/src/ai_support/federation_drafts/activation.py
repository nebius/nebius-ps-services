"""Consume passed federation evidence and atomically publish a login head; no I/O."""

import copy
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.domain import fail, identifier
from ai_support.federation_drafts.credentials import runtime_digest
from ai_support.federation_drafts.disablement import previous_publication
from ai_support.federation_drafts.testing import candidate_pins, fingerprint, target_binding, utc
from ai_support.login_connections import require_login_ready
from ai_support.login_credentials import CredentialBinding, SecretLocation


def command(value):
    if not isinstance(value, dict) or set(value) != {
        "expected_revision",
        "expected_active_revision",
        "test_receipt_id",
    }:
        fail(422)
    for key in ("expected_revision", "expected_active_revision"):
        if key == "expected_active_revision" and value[key] is None:
            continue
        if type(value[key]) is not int or not 0 <= value[key] <= 9007199254740991:
            fail(422)
    receipt = value["test_receipt_id"]
    if not isinstance(receipt, str) or not 1 <= len(receipt) <= 512 or "\x00" in receipt:
        fail(422)


def require_deadlines(deadlines):
    now = datetime.now(UTC)
    if any(deadline <= now for deadline in deadlines):
        fail(409)


class FederationActivation:
    def __init__(self, testing):
        self.testing = testing
        self.domain = testing.domain
        self.credentials = testing.credentials

    @staticmethod
    def runtime(db, tenant, identity):
        row = db.execute(
            "SELECT state,revision,connection,profile,credential_location "
            "FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s",
            (tenant, identity),
        ).fetchone()
        if row is None:
            fail(404)
        return row

    def publication(self, db, tenant, identity, runtime):
        """Validate managed publication identity without refreshing its old eligibility."""
        if runtime[0] == "disabled":
            previous = previous_publication(db, tenant, identity, runtime)
            self.publication(db, tenant, identity, previous)
            return None
        row = db.execute(
            "SELECT test_id,test_receipt_id,target_digest,activated_revision "
            "FROM aep.federation_activations WHERE tenant_id=%s AND identity_provider_id=%s "
            "AND published_head_digest=%s",
            (tenant, identity, runtime_digest(*runtime)),
        ).fetchone()
        if row is None:
            if db.execute(
                "SELECT 1 FROM aep.federation_activations "
                "WHERE tenant_id=%s AND identity_provider_id=%s LIMIT 1",
                (tenant, identity),
            ).fetchone():
                fail(409)
            return None
        test, receipt = self.testing.receipt(db, tenant, identity, row[1])
        connection = runtime[2]
        if (
            row[0] != test["test_id"]
            or row[2] != fingerprint(target_binding(test["context"]["candidate"]))
            or row[3] != test["candidate_revision"]
            or runtime[0] != "active"
            or runtime[1] != row[3]
            or connection["state"] != "active"
            or connection["revision"] != row[3]
            or connection["active_revision"] != row[3]
            or connection["test_receipt_id"] != receipt["test_receipt_id"]
            or receipt["provider_profile_id"] != connection["provider_profile_id"]
            or receipt["metadata_digest"] != connection["metadata_digest"]
        ):
            fail(409)
        return row[2]

    def project(self, db, tenant, identity, record):
        head = self.credentials.head(db, tenant, identity)
        runtime = self.runtime(db, tenant, identity)
        published_target = self.publication(db, tenant, identity, runtime)
        result = copy.deepcopy(record)
        if runtime[0] == "disabled":
            return result
        if result["state"] in ("active", "tested"):
            result.update(state="draft", test_receipt_id=None)
        if published_target is not None:
            if head["attempt"] is None:
                return result
            operation = self.credentials.operation(
                db, tenant, identity, head["attempt"], lock=False
            )
            current_target = fingerprint(
                target_binding(candidate_pins(head, operation, self.testing.custody.binding()))
            )
            if current_target != published_target:
                return result
        elif not (
            runtime[0] == "active"
            and head["attempt"] is None
            and head["revision"] == runtime[1] == runtime[2]["active_revision"]
            and head["record"] == runtime[2]
            and head["profile"] == runtime[3]
        ):
            return result
        # A preexisting head has no historical custody pin. Validate the current
        # typed location; never manufacture past secret or receipt evidence.
        location = SecretLocation(**runtime[4])
        binding = CredentialBinding(tenant, identity, runtime[2]["credential"], location)
        if binding.metadata["credential_generation"] != location.credential_generation:
            fail(409)
        return copy.deepcopy(runtime[2])

    def activate(self, request, tenant, identity, value):
        command(value)
        with self.domain.session(request, tenant=tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            key, authority = self.testing.authorize(db, request, session, mutation=True)
            published_deadlines = None

            def fresh():
                self.testing.authorize(db, request, session, original=authority)

            def produce(_digest):
                nonlocal published_deadlines
                # Read immutable evidence first, but lock it only after every
                # target session and the provider. This never confers authority.
                test, receipt = self.testing.receipt(db, tenant, identity, value["test_receipt_id"])
                if (
                    test["session_hash"] != authority["session_id"]
                    or test["principal_id"] != session["principal_id"]
                ):
                    fail(403)
                deadlines = (
                    test["expires_at"],
                    utc(receipt["expires_at"]),
                    utc(test["context"]["authority"]["expires_at"]),
                    utc(test["context"]["authority"]["proof_expires_at"]),
                    utc(authority["expires_at"]),
                    utc(authority["proof_expires_at"]),
                )
                require_deadlines(deadlines)
                db.execute(
                    "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s "
                    "AND identity_provider_id=%s ORDER BY session_hash FOR UPDATE",
                    (tenant, identity),
                ).fetchall()
                fresh()
                require_deadlines(deadlines)
                head = self.credentials.head(db, tenant, identity, lock=True)
                fresh()
                require_deadlines(deadlines)
                runtime = self.runtime(db, tenant, identity)
                if (
                    head["revision"] != value["expected_revision"]
                    or runtime[2]["active_revision"] != value["expected_active_revision"]
                ):
                    fail(409)
                locked, locked_receipt = self.testing.receipt(
                    db, tenant, identity, value["test_receipt_id"], lock=True
                )
                fresh()
                require_deadlines(deadlines)
                if locked != test or locked_receipt != receipt:
                    fail(409)
                profile, record, operation = self.testing.eligible(
                    db, tenant, identity, test, state="passed"
                )
                fresh()
                deadlines += (utc(operation["metadata"]["expires_at"]),)
                require_deadlines(deadlines)
                if (
                    receipt["provider_profile_id"] != record["provider_profile_id"]
                    or receipt["metadata_digest"] != record["metadata_digest"]
                ):
                    fail(409)
                target = fingerprint(target_binding(test["context"]["candidate"]))
                if self.publication(db, tenant, identity, runtime) == target:
                    fail(409)
                if db.execute(
                    "SELECT 1 FROM aep.federation_activations WHERE tenant_id=%s "
                    "AND identity_provider_id=%s AND test_id=%s",
                    (tenant, identity, test["test_id"]),
                ).fetchone():
                    fail(409)
                if runtime[2]["first_activated_at"] is not None and any(
                    runtime[2][field] != record[field]
                    for field in ("issuer", "client_id", "entra_directory_id")
                ):
                    fail(409)
                active_count = db.execute(
                    "SELECT count(*) FROM aep.identity_providers WHERE tenant_id=%s AND state='active'",
                    (tenant,),
                ).fetchone()[0]
                if runtime[0] != "active" and active_count >= 10:
                    fail(409)
                now = datetime.now(UTC)
                published = copy.deepcopy(record)
                published.update(
                    state="active",
                    active_revision=head["revision"],
                    first_activated_at=runtime[2]["first_activated_at"] or now.isoformat(),
                    test_receipt_id=receipt["test_receipt_id"],
                    credential={**operation["metadata"], "status": "verified"},
                )
                self.domain.registry.validate("FederationConnection", published)
                require_login_ready(published, profile=profile, now=now)
                event_id = identifier()
                event = {
                    "event_id": event_id,
                    "tenant_id": tenant,
                    "actor_id": session["principal_id"],
                    "operation": "activate_federation",
                    "outcome": "succeeded",
                    "resource_id": identity,
                    "revision": head["revision"],
                    "occurred_at": now.isoformat(),
                    "changed_permissions": [],
                }
                self.domain.registry.validate("AccessAuditEvent", event)
                published_hash = runtime_digest(
                    "active",
                    head["revision"],
                    published,
                    head["profile"],
                    operation["secret_location"],
                )
                fresh()
                require_deadlines(deadlines)
                db.execute(
                    "INSERT INTO aep.federation_activations VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        tenant,
                        identity,
                        test["test_id"],
                        receipt["test_receipt_id"],
                        target,
                        value["expected_active_revision"],
                        head["revision"],
                        session["principal_id"],
                        authority["session_id"],
                        event_id,
                        published_hash,
                        now,
                    ),
                )
                db.execute(
                    "UPDATE aep.identity_providers SET state='active',revision=%s,connection=%s,profile=%s,credential_location=%s "
                    "WHERE tenant_id=%s AND identity_provider_id=%s",
                    (
                        head["revision"],
                        Jsonb(published),
                        Jsonb(head["profile"]),
                        Jsonb(operation["secret_location"]),
                        tenant,
                        identity,
                    ),
                )
                db.execute(
                    "UPDATE aep.sessions SET revoked=true,authentication_metadata="
                    "jsonb_set(authentication_metadata,'{sensitive_authentication_proof}','null'::jsonb) "
                    "WHERE tenant_id=%s AND identity_provider_id=%s",
                    (tenant, identity),
                )
                for table in ("federation_audit", "federation_outbox"):
                    db.execute(
                        f"INSERT INTO aep.{table} VALUES(%s,%s,%s,%s,%s)",
                        (tenant, event_id, identity, head["revision"], Jsonb(event)),
                    )
                published_deadlines = deadlines
                location = f"/v1/tenants/{quote(tenant, safe='')}/access/identity-providers/{quote(identity, safe='')}"
                return 200, published, location

            result = self.domain.admitted(
                db,
                session,
                key,
                "activate_federation",
                request.url.path,
                value,
                produce,
                validate_after_lock=fresh,
            )
            if published_deadlines is None:
                fresh()  # Historical receipt remains subject to current authority.
            else:
                # The actor may have been intentionally revoked above. Rechecking
                # live authority now would roll back that required transition.
                require_deadlines(published_deadlines)
        return result


def install_routes(app, owner, *, body, query, admitted_response):
    @app.post(
        "/v1/tenants/{tenant_id}/access/identity-providers/{id}/activate",
        operation_id="activate_federation",
    )
    async def activate(request: Request, tenant_id: str, id: str):
        query(request)
        value = await body(request, "FederationActivate")
        result = await run_in_threadpool(owner.activate, request, tenant_id, id, value)
        return admitted_response(result)
