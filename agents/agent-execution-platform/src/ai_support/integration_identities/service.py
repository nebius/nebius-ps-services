"""Initial declarative records: no verification, credentials or provider effects."""

import hashlib
import re
from datetime import UTC, datetime
from types import SimpleNamespace
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import QueryParams

from ai_support.contracts import canonical_json
from ai_support.domain import fail, identifier
from ai_support.pagination import Page

PAGE_BYTES = 1024 * 1024 - 2048
OPERATION = "tenant_create_integration_identity"


def text_value(value):
    # JSON schema owns string bounds. PostgreSQL cannot persist a NUL character.
    if isinstance(value, str):
        if "\x00" in value:
            fail(422)
    elif isinstance(value, dict):
        for item in value.values():
            text_value(item)
    elif isinstance(value, list):
        for item in value:
            text_value(item)


def validate_intent(value):
    text_value(value)
    # JSON Schema date-time checking depends on an optional package. Enforce
    # the existing RFC 3339 syntax/calendar boundary without that dependency.
    timestamp = value["review_due_at"]
    if (
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
            r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
            timestamp,
        )
        is None
    ):
        fail(422)
    try:
        datetime.fromisoformat(timestamp.upper())
    except ValueError:
        fail(422)


def require(session, permission):
    scope = session["project_permissions"]
    if not scope or permission not in scope["permissions"]:
        fail(403)


class IntegrationIdentities:
    def __init__(self, db, domain, session):
        self.db, self.domain, self.session = db, domain, session
        self.tenant = session["tenant_id"]
        self.project = session["project_permissions"]["application_project_id"]

    def get(self, identity):
        row = self.db.execute(
            "SELECT record FROM aep.integration_identities WHERE tenant_id=%s "
            "AND application_project_id=%s AND identity_id=%s",
            (self.tenant, self.project, identity),
        ).fetchone()
        if row is None:
            fail(404)
        return row[0]

    def listing(self, page, environment):
        rows, used = [], 0
        with self.db.cursor(name="integration_identity_page") as result:
            result.itersize = 1
            result.execute(
                "SELECT page_key,record FROM aep.integration_identities WHERE tenant_id=%s "
                "AND application_project_id=%s AND environment_id=%s AND page_key>%s "
                "ORDER BY page_key LIMIT %s",
                (self.tenant, self.project, environment, page.after, page.limit + 1),
            )
            for key, record in result:
                size = len(canonical_json(record)) + 1
                if rows and used + size > PAGE_BYTES:
                    page.limit = len(rows)
                    rows.append((b"", record))
                    break
                rows.append((key, record))
                used += size
        return {**page.response(rows), "snapshot_id": page.scope}

    def create(self, value):
        record = {
            **value,
            "identity_id": identifier(),
            "tenant_id": self.tenant,
            "owner_scope": "project",
            "generation": 1,
            "verification_state": "unverified",
            "intent_digest": hashlib.sha256(canonical_json(value)).hexdigest(),
        }
        self.domain.registry.validate("IntegrationIdentity", record)
        if len(canonical_json(record)) > PAGE_BYTES:
            fail(413)
        self.db.execute(
            "INSERT INTO aep.integration_identities VALUES (%s,%s,%s,%s,%s,%s)",
            (
                self.tenant,
                self.project,
                record["identity_id"],
                record["environment_id"],
                Jsonb(record),
                hashlib.sha256(record["identity_id"].encode()).digest(),
            ),
        )
        event = {
            "event_id": identifier(),
            "tenant_id": self.tenant,
            "actor_id": self.session["principal_id"],
            "operation": OPERATION,
            "outcome": "succeeded",
            "resource_id": record["identity_id"],
            "revision": 1,
            "occurred_at": datetime.now(UTC).isoformat(),
            "changed_permissions": [],
        }
        self.domain.registry.validate("AccessAuditEvent", event)
        metadata = {"application_project_id": self.project}
        self.db.execute(
            "INSERT INTO aep.access_audit VALUES (%s,%s,%s,%s,%s)",
            (self.tenant, self.project, event["event_id"], Jsonb(event), Jsonb(metadata)),
        )
        self.db.execute(
            "INSERT INTO aep.access_outbox VALUES (%s,%s,%s,%s)",
            (self.tenant, self.project, event["event_id"], Jsonb({**event, **metadata})),
        )
        return (
            201,
            record,
            f"/v1/tenants/{quote(self.tenant, safe='')}/agent-administration/"
            f"integration-identities/{record['identity_id']}",
        )


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/agent-administration/integration-identities"

    def create_transaction(request, tenant, value):
        with domain.session(request, value["application_project_id"], tenant, content=True) as (
            db,
            session,
            _,
        ):
            key = domain.mutation(request, session, "project.integrations.manage", origin)
            require(session, "project.credentials.manage")
            if len(request.headers.getlist("idempotency-key")) != 1 or not re.fullmatch(
                r"[A-Za-z0-9_-]{16,128}", key
            ):
                fail(422)
            service = IntegrationIdentities(db, domain, session)
            result = domain.admitted(
                db,
                session,
                key,
                OPERATION,
                request.url.path,
                value,
                lambda _: service.create(value),
            )
        return admitted_response(result)

    @app.post(base, operation_id=OPERATION)
    async def create(request: Request, tenant_id: str):
        query(request)
        value = await body(request, "IntegrationIdentityRequest")
        validate_intent(value)
        return await run_in_threadpool(create_transaction, request, tenant_id, value)

    @app.get(base, operation_id="tenant_list_integration_identities")
    def listing(request: Request, tenant_id: str):
        query(request, ("application_project_id", "environment_id", "limit", "cursor"))
        project = request.query_params.get("application_project_id", "")
        environment = request.query_params.get("environment_id", "")
        if not 1 <= len(project) <= 512 or not 1 <= len(environment) <= 512:
            fail(422)
        text_value([project, environment])
        with domain.session(request, project, tenant_id, content=True) as (db, session, visible):
            require(session, "project.integrations.read")
            page = Page(
                SimpleNamespace(
                    query_params=QueryParams(
                        [
                            (key, value)
                            for key, value in request.query_params.multi_items()
                            if key in {"limit", "cursor"}
                        ]
                    )
                ),
                domain.secret,
                session,
                visible,
                {"name": "integration-identities", "environment_id": environment},
                project,
            )
            return output(
                "IntegrationIdentityPage",
                IntegrationIdentities(db, domain, session).listing(page, environment),
            )

    @app.get(base + "/{id}", operation_id="tenant_get_integration_identity")
    def get(request: Request, tenant_id: str, id: str):
        query(request)
        with domain.session(
            request, tenant=tenant_id, resource=("integration_identity", id), content=True
        ) as (db, session, _):
            require(session, "project.integrations.read")
            return output("IntegrationIdentity", IntegrationIdentities(db, domain, session).get(id))
