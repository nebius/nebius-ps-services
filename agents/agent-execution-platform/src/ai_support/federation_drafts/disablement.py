"""Atomic federation retirement with a proven current alternate administrator."""

import copy
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.domain import COOKIE, fail, identifier
from ai_support.federation_drafts.credentials import absent_credential, runtime_digest
from ai_support.security import digest

MAX_REVISION = 9007199254740991


def previous_publication(db, tenant, identity, runtime):
    """Resolve only an exactly recorded disabled head, never reinterpret corruption."""
    row = db.execute(
        "SELECT previous_runtime,previous_digest,revision FROM aep.federation_disablements "
        "WHERE tenant_id=%s AND identity_provider_id=%s AND disabled_digest=%s",
        (tenant, identity, runtime_digest(*runtime)),
    ).fetchone()
    if row is None:
        fail(409)
    previous, previous_digest, revision = row
    if (
        not isinstance(previous, list)
        or len(previous) != 5
        or previous[0] not in {"draft", "active"}
        or runtime_digest(*previous) != previous_digest
        or runtime[0] != "disabled"
        or runtime[1] != revision
        or runtime[2]["state"] != "disabled"
        or runtime[2]["revision"] != revision
        or runtime[2]["active_revision"] != previous[2]["active_revision"]
        or runtime[2]["first_activated_at"] != previous[2]["first_activated_at"]
    ):
        fail(409)
    if previous[2]["first_activated_at"] is not None and any(
        runtime[2][key] != previous[2][key] for key in ("issuer", "client_id", "entra_directory_id")
    ):
        fail(409)
    return previous


class FederationDisablement:
    def __init__(self, activation):
        self.activation = activation
        self.domain = activation.domain
        self.credentials = activation.credentials
        self.origin = activation.testing.origin

    def authority(self, db, session, session_hash, identity):
        tenant = session["tenant_id"]
        current = self.domain.current_session(db, tenant, session_hash)
        if current.principal_id != session["principal_id"]:
            fail(401)
        if current.provider_id == identity:
            fail(409)
        if (
            db.execute(
                "SELECT 1 FROM aep.principals p "
                "JOIN aep.group_memberships m ON m.tenant_id=p.tenant_id AND m.user_id=p.principal_id "
                "JOIN aep.groups g ON g.tenant_id=m.tenant_id AND g.group_id=m.group_id "
                "JOIN aep.role_assignments a ON a.tenant_id=g.tenant_id AND a.group_id=g.group_id "
                "WHERE p.tenant_id=%s AND p.principal_id=%s AND p.access_state='active' "
                "AND g.application_project_id IS NULL AND a.application_project_id IS NULL "
                "AND a.role_id='tenant-administrator' LIMIT 1",
                (tenant, current.principal_id),
            ).fetchone()
            is None
        ):
            fail(403)
        return current

    def disable(self, request, tenant, identity, value):
        revision = value.get("expected_revision")
        if (
            set(value) != {"expected_revision"}
            or type(revision) is not int
            or not 0 <= revision < MAX_REVISION
        ):
            fail(422)
        with self.domain.session(request, tenant=tenant, authorization_write=True) as (
            db,
            session,
            _,
        ):
            key = self.domain.mutation(request, session, "tenant.federation.manage", self.origin)
            # Resolve ownership before admission, including historical replay.
            self.credentials.head(db, tenant, identity)
            session_hash = digest(request.cookies.get(COOKIE, ""))

            def fresh():
                return self.authority(db, session, session_hash, identity)

            authority = fresh()

            def produce(_):
                db.execute(
                    "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s "
                    "AND identity_provider_id=%s ORDER BY session_hash FOR UPDATE",
                    (tenant, identity),
                ).fetchall()
                fresh()
                head = self.credentials.head(db, tenant, identity, lock=True)
                fresh()
                runtime = self.activation.runtime(db, tenant, identity)
                if head["revision"] != revision or runtime[0] not in {"active", "draft"}:
                    fail(409)
                self.activation.publication(db, tenant, identity, runtime)
                if head["record"]["client_id"] is None:
                    fail(409)
                if runtime[2]["first_activated_at"] is not None and any(
                    head["record"][key] != runtime[2][key]
                    for key in ("issuer", "client_id", "entra_directory_id")
                ):
                    fail(409)
                before = db.execute(
                    "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s", (tenant,)
                ).fetchone()[0]
                if not 0 <= before < MAX_REVISION:
                    fail(409)
                record = copy.deepcopy(head["record"])
                record.update(
                    state="disabled",
                    revision=revision + 1,
                    active_revision=runtime[2]["active_revision"],
                    first_activated_at=runtime[2]["first_activated_at"],
                    credential=absent_credential(),
                    test_receipt_id=None,
                )
                self.domain.registry.validate("FederationConnection", record)
                event_id = identifier()
                event = {
                    "event_id": event_id,
                    "tenant_id": tenant,
                    "actor_id": session["principal_id"],
                    "operation": "disable_federation",
                    "outcome": "succeeded",
                    "resource_id": identity,
                    "revision": revision + 1,
                    "occurred_at": datetime.now(UTC).isoformat(),
                    "changed_permissions": [],
                }
                self.domain.registry.validate("AccessAuditEvent", event)
                db.execute(
                    "INSERT INTO aep.federation_revisions VALUES(%s,%s,%s,%s,%s)",
                    (tenant, identity, revision + 1, Jsonb(record), Jsonb(head["profile"])),
                )
                for table in ("federation_audit", "federation_outbox"):
                    db.execute(
                        f"INSERT INTO aep.{table} VALUES(%s,%s,%s,%s,%s)",
                        (tenant, event_id, identity, revision + 1, Jsonb(event)),
                    )
                db.execute(
                    "INSERT INTO aep.federation_disablements VALUES "
                    "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        tenant,
                        identity,
                        revision + 1,
                        revision,
                        Jsonb(list(runtime)),
                        runtime_digest(*runtime),
                        runtime_digest("disabled", revision + 1, record, head["profile"], None),
                        session["principal_id"],
                        session_hash,
                        authority.provider_id,
                        authority.provider_revision,
                        authority.expires_at,
                        before,
                        before + 1,
                        event_id,
                    ),
                )
                db.execute(
                    "UPDATE aep.identity_providers SET state='disabled',revision=%s,connection=%s,profile=%s,"
                    "credential_location=NULL,candidate_revision=%s,candidate_credential_generation=NULL,current_test_id=NULL "
                    "WHERE tenant_id=%s AND identity_provider_id=%s",
                    (
                        revision + 1,
                        Jsonb(record),
                        Jsonb(head["profile"]),
                        revision + 1,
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
                db.execute(
                    "DELETE FROM aep.oidc_transactions WHERE tenant_id=%s AND identity_provider_id=%s",
                    (tenant, identity),
                )
                db.execute(
                    "UPDATE aep.tenants SET authorization_revision=%s WHERE tenant_id=%s",
                    (before + 1, tenant),
                )
                fresh()
                return (
                    200,
                    record,
                    f"/v1/tenants/{quote(tenant, safe='')}/access/identity-providers/{quote(identity, safe='')}",
                )

            result = self.domain.admitted(
                db,
                session,
                key,
                "disable_federation",
                request.url.path,
                value,
                produce,
                validate_after_lock=fresh,
            )
            fresh()
        return result


def install_routes(app, owner, *, body, query, admitted_response):
    @app.post(
        "/v1/tenants/{tenant_id}/access/identity-providers/{id}/disable",
        operation_id="disable_federation",
    )
    async def disable(request: Request, tenant_id: str, id: str):
        query(request)
        value = await body(request, "AccessRevisionCommand")
        result = await run_in_threadpool(owner.disable, request, tenant_id, id, value)
        return admitted_response(result)
