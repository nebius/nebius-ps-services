"""Model staging admission, one-send dispatch, and explicit metadata recovery."""

import hashlib
import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json
from ai_support.domain import COOKIE, fail, identifier
from ai_support.model_connections.credential_custody import validate_material
from ai_support.model_connections.credential_policy import (
    exact_integer,
    hash_document,
    resolve_approval,
)
from ai_support.model_connections.service import validate_identity
from ai_support.security import digest

COLUMNS = (
    "operation_id,connection_id,generation,candidate_revision,principal_id,status,context,"
    "secret_mac,secret_location,custody_held,created_at,eligible_until,terminal_receipt"
)
NAMES = COLUMNS.split(",")
STATES = {
    "accepted": "accepted",
    "uncertain": "reconciliation_required",
    "staged": "succeeded",
    "failed": "failed",
}


def location(tenant, project, operation_id):
    base = f"/v1/tenants/{quote(tenant, safe='')}"
    if project is not None:
        base += f"/projects/{quote(project, safe='')}"
    return base + "/model-connections/operations/" + quote(operation_id, safe="")


def material_mac(key, operation, material):
    binding = {
        field: operation[field]
        for field in (
            "operation_id",
            "connection_id",
            "generation",
            "candidate_revision",
            "principal_id",
            "context",
        )
    }
    binding.update(
        created_at=operation["created_at"].isoformat(),
        eligible_until=operation["eligible_until"].isoformat(),
    )
    return hmac.new(
        key,
        b"aep:model-credential:v1\x00"
        + canonical_json(binding)
        + b"\x00"
        + material.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def record(operation):
    if operation["terminal_receipt"] is not None:
        return operation["terminal_receipt"]
    context = operation["context"]
    return {
        "operation_id": operation["operation_id"],
        "tenant_id": context["tenant_id"],
        "application_project_id": context["application_project_id"],
        "owner_scope": "tenant" if context["application_project_id"] is None else "project",
        "connection_id": operation["connection_id"],
        "revision": operation["candidate_revision"],
        "kind": "credentials",
        "state": STATES[operation["status"]],
        "blocking_codes": ["provider_not_qualified"],
        "created_at": operation["created_at"].isoformat(),
    }


class ModelCredentialCommands:
    def __init__(self, domain, approvals, custody, origin):
        self.domain, self.approvals, self.custody, self.origin = domain, approvals, custody, origin

    def authorize(self, request, session, project, *, mutation):
        owner = "tenant" if project is None else "project"
        permission = owner + ".credentials.manage"
        if mutation:
            key = self.domain.mutation(request, session, permission, self.origin)
        else:
            permissions = (
                session["governance_permissions"]
                if project is None
                else session["project_permissions"]["permissions"]
            )
            if permission not in permissions:
                fail(403)
            key = None
        if datetime.fromisoformat(session["expires_at"]) <= datetime.now(UTC):
            fail(401)
        return key

    @staticmethod
    def head(db, tenant, project, identity, *, lock=False):
        validate_identity(identity)
        row = db.execute(
            "SELECT revision,active_revision,credential_generation,state,blocking_codes FROM aep.model_connections "
            "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s"
            + (" FOR UPDATE" if lock else ""),
            (tenant, project or "", identity),
        ).fetchone()
        if row is None:
            fail(404)
        revision = db.execute(
            "SELECT settings,candidate_digest,credential_connection_id FROM aep.model_connection_revisions "
            "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s AND revision=%s",
            (tenant, project or "", identity, row[0]),
        ).fetchone()
        if revision is None:
            fail(503)
        last = db.execute(
            "SELECT coalesce(max(generation),0) FROM aep.model_credentials "
            "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s",
            (tenant, project or "", identity),
        ).fetchone()[0]
        return {
            "revision": row[0],
            "state": row[3],
            "promoted_generation": row[2],
            "settings": revision[0],
            "candidate_digest": revision[1],
            "runtime": hash_document([list(row[1:]), revision[2]]),
            "latest": max(last, row[2] or 0),
        }

    def authority(self, db, session, session_hash):
        current = self.domain.current_session(db, session["tenant_id"], session_hash)
        return {
            "session_hash": session_hash,
            "principal_id": current.principal_id,
            "principal_revision": current.authorization_revision,
            "tenant_revision": session["authorization_revision"],
            "project_revision": session["project_permissions"]["authorization_revision"]
            if session["project_permissions"]
            else None,
            "authentication_provider_id": current.provider_id,
            "authentication_provider_revision": current.provider_revision,
            "recovery_generation": current.recovery_generation,
        }

    def context(self, db, session, request, tenant, project, identity, head):
        return {
            **self.authority(db, session, digest(request.cookies.get(COOKIE, ""))),
            "tenant_id": tenant,
            "application_project_id": project,
            "connection_id": identity,
            "candidate_revision": head["revision"],
            "candidate_digest": head["candidate_digest"],
            "promoted_generation": head["promoted_generation"],
            "latest": head["latest"],
            "runtime": head["runtime"],
            "approval": resolve_approval(
                self.approvals, tenant=tenant, project=project, settings=head["settings"]
            ),
            "custody": self.custody.binding(),
        }

    def duplicate(self, db, tenant, project, identity, principal, key):
        row = db.execute(
            "SELECT operation_id,principal_id FROM aep.model_credentials WHERE tenant_id=%s AND owner_key=%s "
            "AND connection_id=%s AND ((principal_id=%s AND retry_key=%s) OR custody_held) "
            "ORDER BY (principal_id=%s AND retry_key=%s) DESC,generation DESC LIMIT 1",
            (tenant, project or "", identity, principal, key, principal, key),
        ).fetchone()
        if row:
            # A retained attempt can block another administrator, but its
            # metadata endpoint still requires the initiating principal.
            raise HTTPException(409, headers={"Location": location(tenant, project, row[0])})

    def preflight(self, request, tenant, project, identity):
        with self.domain.session(request, project, tenant, content=True) as (db, session, _):
            key = self.authorize(request, session, project, mutation=True)
            head = self.head(db, tenant, project, identity)
            if head["state"] in ("disabled", "revoked"):
                fail(409)
            self.duplicate(db, tenant, project, identity, session["principal_id"], key)
            return self.context(db, session, request, tenant, project, identity, head)

    def audit(self, db, session, operation, action, outcome):
        event = {
            "event_id": identifier(),
            "tenant_id": session["tenant_id"],
            "actor_id": session["principal_id"],
            "operation": action,
            "outcome": outcome,
            "resource_id": operation["connection_id"],
            "revision": operation["candidate_revision"],
            "occurred_at": datetime.now(UTC).isoformat(),
            "changed_permissions": [],
        }
        self.domain.registry.validate("AccessAuditEvent", event)
        for table in ("model_credential_audit", "model_credential_outbox"):
            db.execute(
                f"INSERT INTO aep.{table} VALUES (%s,%s,%s,%s,%s)",
                (
                    session["tenant_id"],
                    operation["context"]["application_project_id"],
                    event["event_id"],
                    operation["operation_id"],
                    Jsonb(event),
                ),
            )

    def admit(self, request, tenant, project, identity, capture, value):
        try:
            validate_material(value["secret_value"])
        except ValueError:
            fail(422)
        if (
            not exact_integer(value["expected_revision"])
            or value["expected_credential_generation"] is not None
            and not exact_integer(value["expected_credential_generation"])
        ):
            fail(422)
        with self.domain.session(
            request, project, tenant, content=True, authorization_write=True
        ) as (db, session, _):
            key = self.authorize(request, session, project, mutation=True)
            head = self.head(db, tenant, project, identity, lock=True)
            if head["state"] in ("disabled", "revoked"):
                fail(409)
            self.duplicate(db, tenant, project, identity, session["principal_id"], key)
            current = self.context(db, session, request, tenant, project, identity, head)
            if (
                current != capture
                or value["expected_revision"] != head["revision"]
                or value["candidate_digest"] != head["candidate_digest"]
                or value["expected_credential_generation"] != head["promoted_generation"]
            ):
                fail(409)
            generation = head["latest"] + 1
            if not exact_integer(generation):
                fail(409)
            now = datetime.now(UTC)
            operation = {
                "operation_id": identifier(),
                "connection_id": identity,
                "generation": generation,
                "candidate_revision": head["revision"],
                "principal_id": session["principal_id"],
                "status": "accepted",
                "context": {**current, "nonce": secrets.token_hex(16)},
                "secret_location": None,
                "custody_held": True,
                "terminal_receipt": None,
                "created_at": now,
                "eligible_until": now + timedelta(hours=24),
            }
            operation["secret_mac"] = material_mac(
                self.domain.secret, operation, value["secret_value"]
            )
            db.execute(
                "INSERT INTO aep.model_credentials (tenant_id,application_project_id,connection_id,operation_id,generation,"
                "candidate_revision,principal_id,retry_key,status,context,secret_mac,created_at,eligible_until) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'accepted',%s,%s,%s,%s)",
                (
                    tenant,
                    project,
                    identity,
                    operation["operation_id"],
                    generation,
                    head["revision"],
                    session["principal_id"],
                    key,
                    Jsonb(operation["context"]),
                    operation["secret_mac"],
                    now,
                    operation["eligible_until"],
                ),
            )
            self.audit(db, session, operation, "admit_model_credential", "succeeded")
        return operation

    def operation(self, db, tenant, project, operation_id, principal, *, lock=False):
        validate_identity(operation_id)
        row = db.execute(
            f"SELECT {COLUMNS} FROM aep.model_credentials WHERE tenant_id=%s AND owner_key=%s AND operation_id=%s AND principal_id=%s"
            + (" FOR UPDATE" if lock else ""),
            (tenant, project or "", operation_id, principal),
        ).fetchone()
        if row is None:
            fail(404)
        return dict(zip(NAMES, row, strict=True))

    def valid(self, db, session, head, operation):
        context = operation["context"]
        try:
            original = self.authority(db, session, context["session_hash"])
            return (
                all(original[key] == context[key] for key in original)
                and session["principal_id"] == operation["principal_id"]
                and head["revision"] == operation["candidate_revision"]
                and head["candidate_digest"] == context["candidate_digest"]
                and head["promoted_generation"] == context["promoted_generation"]
                and head["latest"] == operation["generation"]
                and head["runtime"] == context["runtime"]
                and resolve_approval(
                    self.approvals,
                    tenant=context["tenant_id"],
                    project=context["application_project_id"],
                    settings=head["settings"],
                )
                == context["approval"]
                and self.custody.binding() == context["custody"]
                and operation["eligible_until"] > datetime.now(UTC)
            )
        except HTTPException:
            return False

    def transition(self, db, session, operation, status, *, actual=None, release=None):
        previous = operation["status"]
        operation["status"] = status
        operation["secret_location"] = actual
        operation["custody_held"] = release is None
        if status in ("staged", "failed"):
            operation["terminal_receipt"] = record(operation)
        row = db.execute(
            "UPDATE aep.model_credentials SET status=%s,secret_location=%s,custody_held=%s,release_reason=%s,terminal_receipt=%s "
            "WHERE tenant_id=%s AND owner_key=%s AND operation_id=%s AND status=%s RETURNING operation_id",
            (
                status,
                Jsonb(actual) if actual else None,
                release is None,
                release,
                Jsonb(operation["terminal_receipt"]) if operation["terminal_receipt"] else None,
                session["tenant_id"],
                operation["context"]["application_project_id"] or "",
                operation["operation_id"],
                previous,
            ),
        ).fetchone()
        if row is None:
            fail(409)
        self.audit(
            db,
            session,
            operation,
            "stage_model_credential",
            "succeeded" if status == "staged" else "failed" if status == "failed" else "succeeded",
        )

    def dispatch(self, request, tenant, project, operation_id):
        with self.domain.session(
            request, project, tenant, content=True, authorization_write=True
        ) as (db, session, _):
            self.authorize(request, session, project, mutation=True)
            candidate = self.operation(db, tenant, project, operation_id, session["principal_id"])
            head = self.head(db, tenant, project, candidate["connection_id"], lock=True)
            operation = self.operation(
                db, tenant, project, operation_id, session["principal_id"], lock=True
            )
            if operation["status"] != "accepted":
                return None
            valid = self.valid(db, session, head, operation)
            self.transition(
                db,
                session,
                operation,
                "uncertain" if valid else "failed",
                release=None if valid else "no_send",
            )
            if valid and not self.valid(db, session, head, operation):
                fail(409)
        # Only definite committed context exit provides a send permit.
        return operation if valid else None

    def get(self, request, tenant, project, operation_id):
        with self.domain.session(request, project, tenant, content=True) as (db, session, _):
            self.authorize(request, session, project, mutation=False)
            operation = self.operation(db, tenant, project, operation_id, session["principal_id"])
            return record(operation), location(tenant, project, operation_id)

    def lookup(self, request, tenant, project, identity, key):
        with self.domain.session(request, project, tenant, content=True) as (db, session, _):
            self.authorize(request, session, project, mutation=False)
            validate_identity(identity)
            if re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key) is None:
                fail(422)
            row = db.execute(
                "SELECT operation_id FROM aep.model_credentials WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s AND principal_id=%s AND retry_key=%s",
                (tenant, project or "", identity, session["principal_id"], key),
            ).fetchone()
            if row is None:
                fail(404)
            operation = self.operation(db, tenant, project, row[0], session["principal_id"])
            return record(operation), location(tenant, project, row[0])

    def reconcile_preflight(self, request, tenant, project, operation_id):
        with self.domain.session(request, project, tenant, content=True) as (db, session, _):
            self.authorize(request, session, project, mutation=True)
            self.operation(db, tenant, project, operation_id, session["principal_id"])

    def settle(
        self,
        request,
        tenant,
        project,
        operation_id,
        value,
        *,
        observed=None,
        rejected=False,
        finish=False,
        ingress=False,
    ):
        if not exact_integer(value["expected_revision"]):
            fail(422)
        with self.domain.session(
            request, project, tenant, content=True, authorization_write=True
        ) as (db, session, _):
            key = self.authorize(request, session, project, mutation=True)
            candidate = self.operation(db, tenant, project, operation_id, session["principal_id"])
            head = self.head(db, tenant, project, candidate["connection_id"], lock=True)
            operation = self.operation(
                db, tenant, project, operation_id, session["principal_id"], lock=True
            )
            if (
                value["expected_revision"] != head["revision"]
                or value["candidate_digest"] != head["candidate_digest"]
            ):
                fail(409)
            valid = self.valid(db, session, head, operation)
            if not finish and operation["status"] == "uncertain" and valid:
                return operation

            was_pending = operation["status"] == "uncertain"

            def apply(_=None):
                # Generic retry admission may wait after the first fence check.
                valid = self.valid(db, session, head, operation)
                if operation["status"] == "accepted":
                    self.transition(db, session, operation, "failed", release="no_send")
                elif operation["status"] == "uncertain":
                    if rejected:
                        self.transition(db, session, operation, "failed", release="no_create")
                    elif observed is not None:
                        actual, material = observed
                        matching = hmac.compare_digest(
                            material_mac(self.domain.secret, operation, material.api_key),
                            operation["secret_mac"],
                        )
                        self.transition(
                            db,
                            session,
                            operation,
                            "staged" if matching and valid else "failed",
                            actual=actual if matching else None,
                        )
                    elif not valid:
                        self.transition(db, session, operation, "failed")
                value = record(operation)
                self.domain.registry.validate("ModelConnectionOperation", value)
                return 200, value, location(tenant, project, operation_id)

            if ingress:
                result = apply()[1]
            else:
                action = (
                    "reconcile_"
                    + ("tenant" if project is None else "project")
                    + "_model_connection_operation"
                )
                result = self.domain.admitted(
                    db, session, key, action, request.url.path, value, apply
                )
            # Audit/receipt writes can also wait. Roll back a new success if its
            # original session or staging eligibility expired before commit.
            if (
                was_pending
                and operation["status"] == "staged"
                and not self.valid(db, session, head, operation)
            ):
                fail(409)
            return result
