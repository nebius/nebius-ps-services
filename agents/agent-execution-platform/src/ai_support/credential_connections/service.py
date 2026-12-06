"""Immutable connection proposals; no enrollment, custody or provider operations."""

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
from ai_support.integration_identities.service import require, text_value
from ai_support.pagination import Page

PAGE_BYTES = 1024 * 1024 - 2048
OPERATION = "tenant_create_connection"


def validate_configuration(value):
    text_value(value)
    if value["target"]["kind"] == "model_provider":
        fail(422)
    smtp = value["smtp_profile"]
    if smtp is not None:
        expected = {
            "smtp_password": "password",
            "smtp_app_password": "app_password",
            "smtp_expiring_token": "expiring_token",
            "service_oauth": "oauth",
            "delegated_oauth": "oauth",
        }
        if smtp["authentication"]["kind"] != expected.get(value["auth_profile"]):
            fail(422)
        if smtp["authentication"]["kind"] == "expiring_token":
            timestamp = smtp["authentication"]["expires_at"]
            if (
                re.fullmatch(
                    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-5][0-9]"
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


class ConnectionReservations:
    def __init__(self, db, domain, session):
        self.db, self.domain, self.session = db, domain, session
        self.tenant = session["tenant_id"]
        self.project = session["project_permissions"]["application_project_id"]

    def identity_binding(self, value):
        if value["identity_id"] is None:
            return None
        row = self.db.execute(
            "SELECT record FROM aep.integration_identities WHERE tenant_id=%s "
            "AND application_project_id=%s AND identity_id=%s AND environment_id=%s",
            (self.tenant, self.project, value["identity_id"], value["environment_id"]),
        ).fetchone()
        if row is None:
            fail(404)
        return {key: row[0][key] for key in ("identity_id", "generation", "intent_digest")}

    @staticmethod
    def select():
        return (
            "SELECT c.page_key,CASE WHEN f.operation_id IS NULL THEN c.record ELSE "
            "c.record || jsonb_build_object('state','disconnected','authorization_generation',f.authorization_generation,"
            "'blocking_codes','[\"connection_disconnected\"]'::jsonb) END "
            "FROM aep.credential_connections c LEFT JOIN aep.connection_disconnections f "
            "USING(tenant_id,application_project_id,connection_id) "
            "WHERE c.tenant_id=%s AND c.application_project_id=%s "
        )

    def get(self, identity):
        row = self.db.execute(
            self.select() + "AND c.connection_id=%s",
            (self.tenant, self.project, identity),
        ).fetchone()
        if row is None:
            fail(404)
        return row[1]

    def listing(self, page, environment):
        rows: list[tuple[bytes, dict[str, object]]] = []
        used = 0
        with self.db.cursor(name="connection_reservation_page") as result:
            result.itersize = 1
            result.execute(
                self.select()
                + "AND c.environment_id=%s AND c.page_key>%s ORDER BY c.page_key LIMIT %s",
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

    def create(self, value, binding):
        raw = canonical_json(value)
        record = {
            **value,
            "connection_id": identifier(),
            "tenant_id": self.tenant,
            "owner_scope": "project",
            "approved_configuration_digest": None,
            "generation": 1,
            "authorization_generation": 1,
            "credential_generation": None,
            "credential_ref": None,
            "state": "reserved",
            "granted_scopes": [],
            "verified_subject": None,
            "verified_provider_tenant": None,
            "expires_at": None,
            "last_verified_at": None,
            "refresh_supported": False,
            "upstream_revocation": "not_requested",
            "blocking_codes": ["configuration_review_required"],
            "workload_identity_binding_id": None,
        }
        try:
            self.domain.registry.validate("CredentialConnection", record)
        except ValueError:
            fail(422)
        if len(canonical_json(record)) > PAGE_BYTES:
            fail(413)
        self.db.execute(
            "INSERT INTO aep.credential_connections "
            "(tenant_id,application_project_id,connection_id,environment_id,request_bytes,"
            "request_sha256,record,identity_id,identity_generation,identity_intent_digest,page_key) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                self.tenant,
                self.project,
                record["connection_id"],
                value["environment_id"],
                raw,
                hashlib.sha256(raw).digest(),
                Jsonb(record),
                value["identity_id"],
                binding["generation"] if binding else None,
                binding["intent_digest"] if binding else None,
                hashlib.sha256(record["connection_id"].encode()).digest(),
            ),
        )
        event = {
            "event_id": identifier(),
            "tenant_id": self.tenant,
            "actor_id": self.session["principal_id"],
            "operation": OPERATION,
            "outcome": "succeeded",
            "resource_id": record["connection_id"],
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
            f"/v1/tenants/{quote(self.tenant, safe='')}/agent-administration/connections/{record['connection_id']}",
        )


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/agent-administration/connections"

    def create_transaction(request, tenant, value):
        with domain.session(request, value["application_project_id"], tenant, content=True) as (
            db,
            session,
            _,
        ):
            key = domain.mutation(request, session, "project.integrations.manage", origin)
            if value["auth_profile"] != "none":
                require(session, "project.credentials.manage")
            service = ConnectionReservations(db, domain, session)
            binding = service.identity_binding(value)
            result = domain.admitted(
                db,
                session,
                key,
                OPERATION,
                request.url.path,
                value,
                lambda _: service.create(value, binding),
            )
        return admitted_response(result)

    @app.post(base, operation_id=OPERATION)
    async def create(request: Request, tenant_id: str):
        query(request)
        value = await body(request, "ConnectionCreate")
        validate_configuration(value)
        return await run_in_threadpool(create_transaction, request, tenant_id, value)

    @app.get(base, operation_id="tenant_list_connections")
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
                {"name": "connection-reservations", "environment_id": environment},
                project,
            )
            return output(
                "CredentialConnectionPage",
                ConnectionReservations(db, domain, session).listing(page, environment),
            )

    @app.get(base + "/{id}", operation_id="tenant_get_connection")
    def get(request: Request, tenant_id: str, id: str):
        query(request)
        with domain.session(
            request, tenant=tenant_id, resource=("credential_connection", id), content=True
        ) as (db, session, _):
            require(session, "project.integrations.read")
            return output(
                "CredentialConnection", ConnectionReservations(db, domain, session).get(id)
            )

    @app.post(base + "/{id}/disconnect", operation_id="tenant_disconnect_connection")
    async def disconnect(request: Request, tenant_id: str, id: str):
        from ai_support.credential_connections.disconnection import (
            OPERATION as DISCONNECT,
        )
        from ai_support.credential_connections.disconnection import (
            authorize_operation,
            current_authority,
            disconnect_reservation,
        )
        from ai_support.native_profiles.service import validate_identity, validate_revision

        query(request)
        validate_identity(id)
        value = await body(request, "ConnectionCommand")
        for expected in value.values():
            validate_revision(expected)

        def command():
            with domain.session(
                request, tenant=tenant_id, resource=("credential_connection", id), content=True
            ) as (db, session, _):
                key = domain.mutation(request, session, "project.credentials.manage", origin)
                service = ConnectionReservations(db, domain, session)
                result = domain.admitted(
                    db,
                    session,
                    key,
                    DISCONNECT,
                    request.url.path,
                    value,
                    lambda _: disconnect_reservation(service, request, id, value),
                    validate_after_lock=lambda: current_authority(service, request),
                )
                authorize_operation(service, request, result[1])
            return admitted_response(result)

        return await run_in_threadpool(command)
