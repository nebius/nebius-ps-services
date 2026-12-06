"""Immutable native-profile declarations; no provider, credential or effect authority."""

import hashlib
import re
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.contracts import canonical_json
from ai_support.domain import fail, identifier
from ai_support.integration_identities.service import require
from ai_support.pagination import Page

MAX_REVISION = 2**53 - 1
PAGE_BYTES = 1024 * 1024 - 2048
CREATE = "create_native_integration_profile"
REVISE = "revise_nativeintegrationprofile"


def validate_configuration(value):
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            if "\x00" in item:
                fail(422)
            try:
                item.encode("utf-8", errors="strict")
            except UnicodeError:
                fail(422)
        elif isinstance(item, dict):
            pending.extend(item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    for name in ("max_concurrency", "deadline_seconds"):
        if type(value[name]) is not int:
            fail(422)


def validate_revision(value):
    if type(value) is not int or not 1 <= value <= MAX_REVISION:
        fail(422)


def validate_identity(value):
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,512}", value) is None:
        fail(422)


class NativeProfiles:
    def __init__(self, db, domain, session):
        self.db, self.domain, self.session = db, domain, session
        self.tenant = session["tenant_id"]
        self.project = session["project_permissions"]["application_project_id"]

    def fresh(self):
        if datetime.fromisoformat(self.session["expires_at"]) <= datetime.now(UTC):
            fail(401)

    def location(self, identity):
        return (
            f"/v1/tenants/{quote(self.tenant, safe='')}/projects/{quote(self.project, safe='')}"
            f"/native-integration-profiles/{quote(identity, safe='')}"
        )

    def select(self):
        return (
            "SELECT h.page_key,CASE WHEN d.operation_id IS NULL THEN r.record "
            "ELSE r.record || jsonb_build_object('state','disabled') END FROM aep.native_profile_heads h "
            "JOIN aep.native_profile_revisions r USING "
            "(tenant_id,application_project_id,profile_id,environment_id,revision) "
            "LEFT JOIN aep.native_profile_disablements d USING(tenant_id,application_project_id,profile_id) "
            "WHERE h.tenant_id=%s AND h.application_project_id=%s "
        )

    def get(self, identity):
        validate_identity(identity)
        row = self.db.execute(
            self.select() + "AND h.profile_id=%s", (self.tenant, self.project, identity)
        ).fetchone()
        if row is None:
            fail(404)
        return row[1]

    def listing(self, page):
        rows: list[tuple[bytes, dict[str, object]]] = []
        used = 0
        with self.db.cursor(name="native_profile_page") as result:
            result.itersize = 1
            result.execute(
                self.select() + "AND h.page_key>%s ORDER BY h.page_key LIMIT %s",
                (self.tenant, self.project, page.after, page.limit + 1),
            )
            for key, record in result:
                size = len(canonical_json(record)) + 1
                if rows and used + size > PAGE_BYTES:
                    page.limit = len(rows)
                    rows.append((b"", record))
                    break
                rows.append((key, record))
                used += size
        return page.response(rows)

    def connection(self, value, identity):
        if value["connection_id"] is None:
            return
        row = self.db.execute(
            "SELECT record FROM aep.credential_connections WHERE tenant_id=%s "
            "AND application_project_id=%s AND connection_id=%s",
            (self.tenant, self.project, value["connection_id"]),
        ).fetchone()
        if row is None:
            fail(404)
        connection = row[0]
        if (
            connection["tenant_id"] != self.tenant
            or connection["application_project_id"] != self.project
            or connection["environment_id"] != value["environment_id"]
            or connection["owner_scope"] != "project"
            or connection["state"] != "reserved"
            or connection["integration_profile_id"] != identity
            or connection["target"] != value["target"]
            or connection["authentication_profile_id"] != value["authentication_profile_id"]
            or connection["destination_binding_id"]
            != value["endpoint_policy"]["destination_binding_id"]
            or (
                connection["auth_profile"] == "ssh_key"
                and (
                    value["transport"] != "ssh"
                    or not value["endpoint_policy"]["ssh_host_key_fingerprints"]
                )
            )
        ):
            fail(409)

    def save(self, value, identity=None):
        configuration = value if identity is None else value["configuration"]
        revision = 1
        if identity is None:
            identity = identifier()
        else:
            previous = self.db.execute(
                "SELECT revision,environment_id FROM aep.native_profile_heads "
                "WHERE tenant_id=%s AND application_project_id=%s AND profile_id=%s FOR UPDATE",
                (self.tenant, self.project, identity),
            ).fetchone()
            self.fresh()
            if previous is None:
                fail(404)
            if previous[0] != value["expected_revision"] or previous[0] == MAX_REVISION:
                fail(409)
            if previous[1] != configuration["environment_id"]:
                fail(409)
            if self.db.execute(
                "SELECT 1 FROM aep.native_profile_disablements WHERE tenant_id=%s "
                "AND application_project_id=%s AND profile_id=%s",
                (self.tenant, self.project, identity),
            ).fetchone():
                fail(409)
            revision = previous[0] + 1
        self.connection(configuration, identity)
        raw = canonical_json(configuration)
        record = {
            **configuration,
            "profile_id": identity,
            "tenant_id": self.tenant,
            "application_project_id": self.project,
            "revision": revision,
            "configuration_digest": hashlib.sha256(raw).hexdigest(),
            "state": "draft",
            "qualification_evidence_ref": None,
            "configuration_review_evidence_ref": None,
        }
        self.domain.registry.validate("NativeIntegrationProfile", record)
        if len(canonical_json(record)) > PAGE_BYTES - 1:
            fail(413)
        self.db.execute(
            "INSERT INTO aep.native_profile_revisions (tenant_id,application_project_id,profile_id,"
            "environment_id,revision,configuration_bytes,configuration_digest,connection_id,record) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                self.tenant,
                self.project,
                identity,
                configuration["environment_id"],
                revision,
                raw,
                record["configuration_digest"],
                configuration["connection_id"],
                Jsonb(record),
            ),
        )
        if revision == 1:
            self.db.execute(
                "INSERT INTO aep.native_profile_heads "
                "(tenant_id,application_project_id,profile_id,environment_id,revision,page_key) "
                "VALUES (%s,%s,%s,%s,1,%s)",
                (
                    self.tenant,
                    self.project,
                    identity,
                    configuration["environment_id"],
                    hashlib.sha256(identity.encode()).digest(),
                ),
            )
        else:
            self.db.execute(
                "UPDATE aep.native_profile_heads SET revision=%s WHERE tenant_id=%s "
                "AND application_project_id=%s AND profile_id=%s",
                (revision, self.tenant, self.project, identity),
            )
        event = {
            "event_id": identifier(),
            "tenant_id": self.tenant,
            "actor_id": self.session["principal_id"],
            "operation": CREATE if revision == 1 else REVISE,
            "outcome": "succeeded",
            "resource_id": identity,
            "revision": revision,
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
        self.fresh()
        return (201 if revision == 1 else 200), record, self.location(identity)


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/native-integration-profiles"

    def save_transaction(request, tenant, project, value, identity):
        with domain.session(request, project, tenant, content=True) as (db, session, _):
            key = domain.mutation(request, session, "project.integrations.manage", origin)
            require(session, "project.credentials.manage")
            service = NativeProfiles(db, domain, session)
            result = domain.admitted(
                db,
                session,
                key,
                CREATE if identity is None else REVISE,
                request.url.path,
                value,
                lambda _: service.save(value, identity),
                validate_after_lock=service.fresh,
            )
        return admitted_response(result)

    async def save(request, tenant, project, identity=None):
        query(request)
        if identity is not None:
            validate_identity(identity)
        value = await body(
            request,
            "NativeIntegrationProfileCreate"
            if identity is None
            else "NativeIntegrationProfileRevision",
        )
        if identity is not None:
            validate_revision(value["expected_revision"])
        validate_configuration(value if identity is None else value["configuration"])
        return await run_in_threadpool(save_transaction, request, tenant, project, value, identity)

    @app.post(base, operation_id=CREATE)
    async def create(request: Request, tenant_id: str, application_project_id: str):
        return await save(request, tenant_id, application_project_id)

    @app.post(base + "/{id}/revisions", operation_id=REVISE)
    async def revise(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await save(request, tenant_id, application_project_id, id)

    @app.get(base, operation_id="list_native_integration_profile")
    def listing(request: Request, tenant_id: str, application_project_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            visible,
        ):
            require(session, "project.integrations.manage")
            page = Page(
                request, domain.secret, session, visible, "native-profiles", application_project_id
            )
            return output(
                "NativeIntegrationProfilePage", NativeProfiles(db, domain, session).listing(page)
            )

    @app.get(base + "/{id}", operation_id="get_native_integration_profile")
    def get(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            require(session, "project.integrations.manage")
            return output("NativeIntegrationProfile", NativeProfiles(db, domain, session).get(id))

    @app.post(base + "/{id}/disable", operation_id="disable_nativeintegrationprofile")
    async def disable(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        validate_identity(id)
        value = await body(request, "NativeResourceCommand")
        validate_revision(value["expected_revision"])

        def command():
            from ai_support.native_profiles.disablement import (
                OPERATION,
                authorize_operation,
                current_authority,
                disable_profile,
            )

            with domain.session(request, application_project_id, tenant_id, content=True) as (
                db,
                session,
                _,
            ):
                key = domain.mutation(request, session, "project.integrations.manage", origin)
                require(session, "project.credentials.manage")
                service = NativeProfiles(db, domain, session)
                result = domain.admitted(
                    db,
                    session,
                    key,
                    OPERATION,
                    request.url.path,
                    value,
                    lambda _: disable_profile(service, request, id, value),
                    validate_after_lock=lambda: current_authority(service, request),
                )
                authorize_operation(service, request, result[1])
            return admitted_response(result)

        return await run_in_threadpool(command)

    @app.get(
        "/v1/tenants/{tenant_id}/agent-administration/administration-operations/{id}",
        operation_id="tenant_get_administration_operation",
    )
    def administration_status(request: Request, tenant_id: str, id: str):
        from ai_support.native_profiles.disablement import OPERATION, authorize_operation

        query(request)
        validate_identity(id)
        # The existing immutable governance journal reveals only the stored
        # project selector. No operation payload is read before project authority.
        with domain.session(request, tenant=tenant_id) as (db, session, _):
            row = db.execute(
                "SELECT application_project_id FROM aep.access_audit WHERE tenant_id=%s "
                "AND event_id=%s AND record->>'actor_id'=%s AND record->>'operation'=%s",
                (tenant_id, id, session["principal_id"], OPERATION),
            ).fetchone()
            if row is None:
                fail(404)
            project = row[0]
        with domain.session(request, project, tenant_id, content=True) as (db, session, _):
            require(session, "project.integrations.manage")
            require(session, "project.credentials.manage")
            row = db.execute(
                "SELECT record FROM aep.native_profile_disablements "
                "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
                (tenant_id, project, id),
            ).fetchone()
            if row is None:
                fail(404)
            service = NativeProfiles(db, domain, session)
            authorize_operation(service, request, row[0])
            return output("AdminOperation", row[0])
