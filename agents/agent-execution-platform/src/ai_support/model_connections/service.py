"""One draft owner for tenant and project model connection revisions."""

import hashlib
import json
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.contracts import canonical_json
from ai_support.domain import fail, identifier
from ai_support.pagination import Page

PAGE_BYTES = 1024 * 1024 - 2048


def wire_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def validate_text(value):
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str) and "\x00" in item:
            fail(422)
        if isinstance(item, dict):
            pending.extend(item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)


def validate_identity(identity):
    if not 1 <= len(identity) <= 512 or "\x00" in identity:
        fail(422)


class ModelConnections:
    def __init__(self, db, domain, session, project=None):
        self.db, self.domain, self.session = db, domain, session
        self.tenant, self.project = session["tenant_id"], project
        self.owner_key = project or ""

    def require_read(self):
        permission = "tenant.models.manage" if self.project is None else "project.models.read"
        permissions = (
            self.session["governance_permissions"]
            if self.project is None
            else (self.session["project_permissions"] or {}).get("permissions", [])
        )
        if permission not in permissions:
            fail(403)

    def location(self, identity):
        root = f"/v1/tenants/{quote(self.tenant, safe='')}"
        if self.project is not None:
            root += f"/projects/{quote(self.project, safe='')}"
        return root + f"/model-connections/{quote(identity, safe='')}"

    def select(self):
        return (
            "SELECT h.tenant_id,h.application_project_id,h.connection_id,h.revision,"
            "r.settings,r.candidate_digest,r.credential_connection_id,h.active_revision,"
            "h.credential_generation,h.state,h.blocking_codes "
            "FROM aep.model_connections h JOIN aep.model_connection_revisions r "
            "USING (tenant_id,owner_key,connection_id,revision) "
            "WHERE h.tenant_id=%s AND h.owner_key=%s "
        )

    @staticmethod
    def record(row):
        (
            tenant,
            project,
            identity,
            revision,
            settings,
            digest,
            credential,
            active,
            generation,
            state,
            blockers,
        ) = row
        return {
            "tenant_id": tenant,
            "application_project_id": project,
            "owner_scope": "tenant" if project is None else "project",
            "connection_id": identity,
            "revision": revision,
            "settings": settings,
            "candidate_digest": digest,
            "credential_connection_id": credential,
            "active_revision": active,
            "credential_generation": generation,
            "state": state,
            "blocking_codes": blockers,
        }

    def get(self, identity):
        self.require_read()
        validate_identity(identity)
        row = self.db.execute(
            self.select() + "AND h.connection_id=%s",
            (self.tenant, self.owner_key, identity),
        ).fetchone()
        if row is None:
            fail(404)
        return self.record(row)

    def listing(self, page):
        self.require_read()
        rows: list[tuple[bytes, dict[str, object]]] = []
        used = 0
        with self.db.cursor(name="model_connection_page") as result:
            result.itersize = 1
            result.execute(
                self.select() + "AND h.page_key>%s ORDER BY h.page_key LIMIT %s",
                (self.tenant, self.owner_key, page.after, page.limit + 1),
            )
            for row in result:
                record = self.record(row)
                size = wire_size(record) + 1
                if rows and used + size > PAGE_BYTES:
                    page.limit = len(rows)
                    rows.append((b"", record))
                    break
                rows.append((hashlib.sha256(row[2].encode()).digest(), record))
                used += size
        return page.response(rows)

    def save(self, value, identity=None):
        settings = value["settings"]
        revision, active, generation, credential = 1, None, None, identifier()
        if identity is not None:
            # Lock only the mutable head. After a wait, READ COMMITTED can see
            # its new revision while a joined revision remains outside the
            # statement snapshot. Read that exact revision in a fresh statement.
            row = self.db.execute(
                "SELECT revision,active_revision,credential_generation,state FROM aep.model_connections "
                "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s FOR UPDATE",
                (self.tenant, self.owner_key, identity),
            ).fetchone()
            if row is None:
                fail(404)
            if row[0] != value["expected_revision"] or row[3] in ("disabled", "revoked"):
                fail(409)
            previous = self.db.execute(
                "SELECT credential_connection_id FROM aep.model_connection_revisions "
                "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s AND revision=%s",
                (self.tenant, self.owner_key, identity, row[0]),
            ).fetchone()
            if previous is None:
                raise ValueError("Model head does not reference its owned revision")
            revision, active, generation, credential = row[0] + 1, row[1], row[2], previous[0]
        else:
            identity = identifier()
        digest = hashlib.sha256(canonical_json(settings)).hexdigest()
        record = self.record(
            (
                self.tenant,
                self.project,
                identity,
                revision,
                settings,
                digest,
                credential,
                active,
                generation,
                "draft",
                ["provider_not_qualified"],
            )
        )
        self.domain.registry.validate("ModelConnection", record)
        if wire_size(record) > PAGE_BYTES - 1:
            fail(413)
        self.db.execute(
            "INSERT INTO aep.model_connection_revisions "
            "(tenant_id,application_project_id,connection_id,revision,settings,"
            "candidate_digest,credential_connection_id) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (self.tenant, self.project, identity, revision, Jsonb(settings), digest, credential),
        )
        if revision == 1:
            self.db.execute(
                "INSERT INTO aep.model_connections "
                "(tenant_id,application_project_id,connection_id,revision,active_revision,"
                "credential_generation,state,blocking_codes,page_key) "
                "VALUES (%s,%s,%s,1,NULL,NULL,'draft',%s,%s)",
                (
                    self.tenant,
                    self.project,
                    identity,
                    Jsonb(record["blocking_codes"]),
                    hashlib.sha256(identity.encode()).digest(),
                ),
            )
        else:
            self.db.execute(
                "UPDATE aep.model_connections SET revision=%s,state='draft',blocking_codes=%s "
                "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s",
                (revision, Jsonb(record["blocking_codes"]), self.tenant, self.owner_key, identity),
            )
        return (201 if revision == 1 else 200), record, self.location(identity)


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    tenant_base = "/v1/tenants/{tenant_id}/model-connections"
    project_base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections"

    def listing(request, tenant, project=None):
        with domain.session(request, project, tenant, content=True) as (db, session, visible):
            service = ModelConnections(db, domain, session, project)
            service.require_read()
            page = Page(request, domain.secret, session, visible, "model-connections", project)
            return output("ModelConnectionPage", service.listing(page))

    def get(request, tenant, identity, project=None):
        query(request)
        with domain.session(request, project, tenant, content=True) as (db, session, _):
            return output(
                "ModelConnection", ModelConnections(db, domain, session, project).get(identity)
            )

    def save_transaction(request, tenant, project, value, identity):
        with domain.session(request, project, tenant, content=True) as (db, session, _):
            owner = "tenant" if project is None else "project"
            key = domain.mutation(request, session, owner + ".models.manage", origin)
            if identity is not None:
                domain.mutation(request, session, owner + ".credentials.manage", origin)
                validate_identity(identity)
                if type(value["expected_revision"]) is not int:
                    fail(422)
            validate_text(value["settings"])
            if not value["settings"]["name"].strip():
                fail(422)
            service = ModelConnections(db, domain, session, project)
            operation = ("create_" if identity is None else "revise_") + owner + "_model_connection"
            result = domain.admitted(
                db,
                session,
                key,
                operation,
                request.url.path,
                value,
                lambda _: service.save(value, identity),
            )
        return admitted_response(result)

    async def save(request, tenant, project=None, identity=None):
        query(request)
        value = await body(
            request, "ModelConnectionCreate" if identity is None else "ModelConnectionRevision"
        )
        return await run_in_threadpool(save_transaction, request, tenant, project, value, identity)

    @app.get(tenant_base, operation_id="list_tenant_model_connections")
    def tenant_listing(request: Request, tenant_id: str):
        return listing(request, tenant_id)

    @app.get(tenant_base + "/{id}", operation_id="get_tenant_model_connection")
    def tenant_get(request: Request, tenant_id: str, id: str):
        return get(request, tenant_id, id)

    @app.post(tenant_base, operation_id="create_tenant_model_connection")
    async def tenant_create(request: Request, tenant_id: str):
        return await save(request, tenant_id)

    @app.post(tenant_base + "/{id}/revisions", operation_id="revise_tenant_model_connection")
    async def tenant_revise(request: Request, tenant_id: str, id: str):
        return await save(request, tenant_id, identity=id)

    @app.get(project_base, operation_id="list_project_model_connections")
    def project_listing(request: Request, tenant_id: str, application_project_id: str):
        return listing(request, tenant_id, application_project_id)

    @app.get(project_base + "/{id}", operation_id="get_project_model_connection")
    def project_get(request: Request, tenant_id: str, application_project_id: str, id: str):
        return get(request, tenant_id, id, application_project_id)

    @app.post(project_base, operation_id="create_project_model_connection")
    async def project_create(request: Request, tenant_id: str, application_project_id: str):
        return await save(request, tenant_id, application_project_id)

    @app.post(project_base + "/{id}/revisions", operation_id="revise_project_model_connection")
    async def project_revise(
        request: Request, tenant_id: str, application_project_id: str, id: str
    ):
        return await save(request, tenant_id, application_project_id, id)

    @app.post(project_base + "/{id}/disable", operation_id="disable_project_model_connection")
    async def project_disable(
        request: Request, tenant_id: str, application_project_id: str, id: str
    ):
        from ai_support.model_connections.disablement import (
            OPERATION,
            authorize_operation,
            current_authority,
            disable_connection,
        )

        query(request)
        validate_identity(id)
        value = await body(request, "ModelConnectionCommand")
        if type(value["expected_revision"]) is not int:
            fail(422)

        def command():
            with domain.session(request, application_project_id, tenant_id, content=True) as (
                db,
                session,
                _,
            ):
                key = domain.mutation(request, session, "project.models.manage", origin)
                service = ModelConnections(db, domain, session, application_project_id)
                result = domain.admitted(
                    db,
                    session,
                    key,
                    OPERATION,
                    request.url.path,
                    value,
                    lambda _: disable_connection(service, request, id, value),
                    validate_after_lock=lambda: current_authority(service, request),
                )
                authorize_operation(service, request, result[1])
            return admitted_response(result)

        return await run_in_threadpool(command)
