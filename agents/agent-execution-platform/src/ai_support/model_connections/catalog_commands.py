"""Project catalog admission is metadata-only; protected gateway owns effects."""

from datetime import timedelta
from urllib.parse import quote

from psycopg.types.json import Jsonb

from ai_support.domain import COOKIE, fail, identifier
from ai_support.model_connections.catalog_policy import CatalogApprovals
from ai_support.model_connections.credential_policy import exact_integer, hash_document
from ai_support.model_connections.credentials import location
from ai_support.model_connections.service import validate_identity
from ai_support.security import digest

OPERATION = "check_project_model_catalog"


def staged_pins(operation):
    return hash_document(
        {
            **{
                name: operation[name]
                for name in (
                    "operation_id",
                    "connection_id",
                    "generation",
                    "candidate_revision",
                    "principal_id",
                    "context",
                    "secret_location",
                    "secret_mac",
                    "status",
                    "custody_held",
                )
            },
            "created_at": operation["created_at"].isoformat(),
            "eligible_until": operation["eligible_until"].isoformat(),
        }
    )


class ModelCatalogCommands:
    def __init__(self, credentials, approvals):
        self.credentials, self.domain = credentials, credentials.domain
        if approvals is not None and type(approvals) is not CatalogApprovals:
            raise ValueError("Invalid catalog approval owner")
        self.approvals = approvals

    def authorize(self, request, session, project, *, mutation):
        if project is None:
            fail(404)
        key = self.credentials.authorize(request, session, project, mutation=mutation)
        if "project.models.manage" not in session["project_permissions"]["permissions"]:
            fail(403)
        return key

    def preflight(self, request, tenant, project):
        with self.domain.session(request, project, tenant, content=True) as (_, session, _):
            self.authorize(request, session, project, mutation=True)

    @staticmethod
    def target(tenant, project, connection):
        values = [quote(value, safe="") for value in (tenant, project, connection)]
        return f"/v1/tenants/{values[0]}/projects/{values[1]}/model-connections/{values[2]}/credentials/catalog-checks"

    def admit(self, request, tenant, project, connection, value):
        self.domain.registry.validate("ProjectModelCatalogCheck", value)
        if not exact_integer(value["expected_revision"]):
            fail(422)
        validate_identity(connection)
        validate_identity(value["credential_operation_id"])
        with self.domain.session(
            request, project, tenant, content=True, authorization_write=True
        ) as (db, session, _):
            key = self.authorize(request, session, project, mutation=True)
            token = request.cookies.get(COOKIE, "")
            original = self.credentials.authority(db, session, digest(token))

            def recheck():
                # The owner reauthenticates after receipt/connection lock waits;
                # no caller supplies a success flag or authority callback.
                current = self.domain.current_project_authority(
                    db, tenant, digest(token), project, content=True
                )
                view = self.domain.session_view(current, token)
                self.authorize(request, view, project, mutation=True)
                if self.credentials.authority(db, view, digest(token)) != original:
                    fail(409)

            def produce(request_digest):
                head = self.credentials.head(db, tenant, project, connection, lock=True)
                staged = self.credentials.operation(
                    db,
                    tenant,
                    project,
                    value["credential_operation_id"],
                    session["principal_id"],
                    lock=True,
                )
                recheck()
                if (
                    head["state"] in {"disabled", "revoked"}
                    or head["revision"] != value["expected_revision"]
                    or head["candidate_digest"] != value["candidate_digest"]
                    or staged["connection_id"] != connection
                    or staged["status"] != "staged"
                    or not staged["custody_held"]
                    or staged["secret_location"] is None
                    or not self.credentials.valid(db, session, head, staged)
                ):
                    fail(409)
                if self.approvals is None:
                    fail(503)
                try:
                    approval = self.approvals.resolve(tenant, project, head["settings"])
                except ValueError:
                    fail(503)
                if approval.record["staging_approval"] != staged["context"]["approval"]:
                    fail(409)
                count = db.execute(
                    "SELECT count(*) FROM aep.model_catalog_checks WHERE tenant_id=%s AND application_project_id=%s AND NOT finished",
                    (tenant, project),
                ).fetchone()[0]
                pending = db.execute(
                    "SELECT operation_id FROM aep.model_catalog_checks WHERE tenant_id=%s AND application_project_id=%s AND connection_id=%s AND NOT finished",
                    (tenant, project, connection),
                ).fetchone()
                if pending:
                    from fastapi import HTTPException

                    raise HTTPException(
                        409, headers={"Location": location(tenant, project, pending[0])}
                    )
                if count >= approval.record["max_pending_checks"]:
                    fail(429)
                now = db.execute("SELECT clock_timestamp()").fetchone()[0]
                expires = min(now + timedelta(minutes=10), staged["eligible_until"])
                if expires <= now:
                    fail(409)
                identity = identifier()
                record = {
                    "operation_id": identity,
                    "tenant_id": tenant,
                    "application_project_id": project,
                    "owner_scope": "project",
                    "connection_id": connection,
                    "revision": head["revision"],
                    "kind": "catalog_check",
                    "state": "accepted",
                    "blocking_codes": ["provider_not_qualified"],
                    "created_at": now.isoformat(),
                    "catalog_source_operation_id": staged["operation_id"],
                    "staged_credential_generation": staged["generation"],
                    "catalog_observation": None,
                }
                self.domain.registry.validate("ModelConnectionOperation", record)
                context = {
                    **original,
                    "candidate_digest": head["candidate_digest"],
                    "policy_sha256": approval.digest,
                    "staged_source_sha256": staged_pins(staged),
                }
                db.execute(
                    "INSERT INTO aep.model_catalog_checks (tenant_id,application_project_id,connection_id,operation_id,credential_operation_id,generation,revision,principal_id,request_digest,context,created_at,expires_at,record) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        tenant,
                        project,
                        connection,
                        identity,
                        staged["operation_id"],
                        staged["generation"],
                        head["revision"],
                        session["principal_id"],
                        request_digest,
                        Jsonb(context),
                        now,
                        expires,
                        Jsonb(record),
                    ),
                )
                self.credentials.audit(
                    db,
                    session,
                    {
                        "operation_id": identity,
                        "connection_id": connection,
                        "candidate_revision": head["revision"],
                        "context": {"application_project_id": project},
                    },
                    OPERATION,
                    "succeeded",
                )
                recheck()
                return 202, record, location(tenant, project, identity)

            return self.domain.admitted(
                db,
                session,
                key,
                OPERATION,
                self.target(tenant, project, connection),
                value,
                produce,
                validate_after_lock=recheck,
            )

    def get(self, request, tenant, project, identity):
        validate_identity(identity)
        with self.domain.session(request, project, tenant, content=True) as (db, session, _):
            self.authorize(request, session, project, mutation=False)
            row = db.execute(
                "SELECT record FROM aep.model_catalog_checks WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s AND principal_id=%s",
                (tenant, project, identity, session["principal_id"]),
            ).fetchone()
            if row is None:
                fail(404)
            return row[0], location(tenant, project, identity)

    def lookup(self, request, tenant, project, connection, key):
        validate_identity(connection)
        validate_identity(key)
        with self.domain.session(request, project, tenant, content=True) as (db, session, _):
            self.authorize(request, session, project, mutation=False)
            row = db.execute(
                "SELECT response->>'operation_id' FROM aep.idempotency_requests WHERE tenant_id=%s AND principal_id=%s AND operation=%s AND target=%s AND retry_key=%s",
                (
                    tenant,
                    session["principal_id"],
                    OPERATION,
                    self.target(tenant, project, connection),
                    key,
                ),
            ).fetchone()
            if row is None:
                fail(404)
            identity = row[0]
        return self.get(request, tenant, project, identity)
