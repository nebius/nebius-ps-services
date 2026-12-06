"""Empty private workspace metadata; no file, execution or sharing lifecycle."""

import hashlib
import re
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.contracts import canonical_json
from ai_support.domain import fail, identifier
from ai_support.pagination import Page

PAGE_BYTES = 1024 * 1024 - 2048


def fresh(session):
    if datetime.fromisoformat(session["expires_at"]) <= datetime.now(UTC):
        fail(401)


class CloudWorkspaces:
    def __init__(self, db, domain, session, project):
        self.db, self.domain, self.session = db, domain, session
        self.tenant, self.project = session["tenant_id"], project

    def require_read(self):
        fresh(self.session)
        scope = self.session["project_permissions"]
        if not scope or "project.workspaces.read" not in scope["permissions"]:
            fail(403)

    def get(self, identity):
        if not 1 <= len(identity) <= 512 or "\x00" in identity:
            fail(422)
        row = self.db.execute(
            "SELECT record FROM aep.cloud_workspaces WHERE tenant_id=%s "
            "AND application_project_id=%s AND cloud_workspace_id=%s",
            (self.tenant, self.project, identity),
        ).fetchone()
        if row is None:
            fail(404)
        return row[0]

    def members(self, identity):
        self.get(identity)
        row = self.db.execute(
            "SELECT record FROM aep.workspace_memberships WHERE tenant_id=%s "
            "AND application_project_id=%s AND cloud_workspace_id=%s",
            (self.tenant, self.project, identity),
        ).fetchone()
        if row is None:
            fail(500)
        return row[0]

    def capability_selection(self, identity):
        workspace = self.get(identity)
        row = self.db.execute(
            "SELECT record FROM aep.workspace_capability_selections WHERE tenant_id=%s "
            "AND application_project_id=%s AND cloud_workspace_id=%s AND revision=%s",
            (self.tenant, self.project, identity, workspace["capability_selection_revision"]),
        ).fetchone()
        if row is None:
            fail(500)
        return row[0]

    def listing(self, page):
        rows, used = [], 0
        with self.db.cursor(name="cloud_workspace_page") as result:
            result.itersize = 1
            result.execute(
                "SELECT page_key,record FROM aep.cloud_workspaces WHERE tenant_id=%s "
                "AND application_project_id=%s AND page_key>%s ORDER BY page_key LIMIT %s",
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

    def create(self, value):
        identity, person = identifier(), self.session["principal_id"]
        scope = {
            "tenant_id": self.tenant,
            "application_project_id": self.project,
            "cloud_workspace_id": identity,
        }
        record = {
            **scope,
            "name": value["name"],
            "owner_principal_id": person,
            "visibility": "private",
            "state": "active",
            "head_revision_id": None,
            "accepted_specification_head": None,
            "capability_selection_revision": 1,
            "lifecycle_revision": 0,
            "created_at": datetime.now(UTC).isoformat(),
        }
        membership = {
            **scope,
            "revision": 0,
            "members": [{"principal_id": person, "role": "owner"}],
        }
        selection = {
            **scope,
            "revision": 1,
            "installation_ids": [],
            "tool_selections": [],
            "denial_generation": 0,
        }
        selection["digest"] = hashlib.sha256(canonical_json(selection)).hexdigest()
        for definition, document in (
            ("CloudWorkspace", record),
            ("WorkspaceMembership", membership),
            ("WorkspaceCapabilitySelection", selection),
        ):
            self.domain.registry.validate(definition, document)
        self.db.execute(
            "INSERT INTO aep.cloud_workspaces VALUES (%s,%s,%s,%s,1,%s,%s)",
            (
                self.tenant,
                self.project,
                identity,
                person,
                Jsonb(record),
                hashlib.sha256(identity.encode()).digest(),
            ),
        )
        self.db.execute(
            "INSERT INTO aep.workspace_memberships VALUES (%s,%s,%s,%s,0,%s)",
            (self.tenant, self.project, identity, person, Jsonb(membership)),
        )
        self.db.execute(
            "INSERT INTO aep.workspace_capability_selections VALUES (%s,%s,%s,1,%s)",
            (self.tenant, self.project, identity, Jsonb(selection)),
        )
        event = {
            "event_id": identifier(),
            "tenant_id": self.tenant,
            "actor_id": person,
            "operation": "create_cloud_workspace",
            "outcome": "succeeded",
            "resource_id": identity,
            "revision": 0,
            "occurred_at": record["created_at"],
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
            f"/v1/tenants/{quote(self.tenant, safe='')}/projects/{quote(self.project, safe='')}/workspaces/{identity}",
        )


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces"

    def authorize(request, session):
        key = domain.mutation(request, session, "project.workspaces.create", origin)
        if len(request.headers.getlist("idempotency-key")) != 1 or not re.fullmatch(
            r"[A-Za-z0-9_-]{16,128}", key
        ):
            fail(422)
        fresh(session)
        return key

    def preflight(request, tenant, project):
        with domain.session(request, project, tenant, content=True) as (_, session, _):
            authorize(request, session)

    def create_transaction(request, tenant, project, value):
        with domain.session(request, project, tenant, content=True, authorization_write=True) as (
            db,
            session,
            _,
        ):
            key = authorize(request, session)
            if not value["name"].strip() or "\x00" in value["name"]:
                fail(422)
            service = CloudWorkspaces(db, domain, session, project)
            result = domain.admitted(
                db,
                session,
                key,
                "create_cloud_workspace",
                request.url.path,
                value,
                lambda _: service.create(value),
            )
            # Replay is still conditional on current object ownership and unexpired authority.
            fresh(session)
            service.get(result[1]["cloud_workspace_id"])
        return admitted_response(result)

    @app.post(base, operation_id="create_cloud_workspace")
    async def create(request: Request, tenant_id: str, application_project_id: str):
        query(request)
        await run_in_threadpool(preflight, request, tenant_id, application_project_id)
        value = await body(request, "CloudWorkspaceCreate")
        return await run_in_threadpool(
            create_transaction, request, tenant_id, application_project_id, value
        )

    @app.get(base, operation_id="list_cloud_workspaces")
    def listing(request: Request, tenant_id: str, application_project_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            visible,
        ):
            service = CloudWorkspaces(db, domain, session, application_project_id)
            service.require_read()
            page = Page(
                request, domain.secret, session, visible, "cloud-workspaces", application_project_id
            )
            return output("CloudWorkspacePage", service.listing(page))

    @app.get(base + "/{workspace_id}", operation_id="get_cloud_workspace")
    def get(request: Request, tenant_id: str, application_project_id: str, workspace_id: str):
        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            service = CloudWorkspaces(db, domain, session, application_project_id)
            service.require_read()
            return output("CloudWorkspace", service.get(workspace_id))

    @app.get(base + "/{workspace_id}/members", operation_id="get_workspace_members")
    def members(request: Request, tenant_id: str, application_project_id: str, workspace_id: str):
        query(request)
        if any(
            re.fullmatch(r"[A-Za-z0-9_-]{1,512}", value) is None
            for value in (tenant_id, application_project_id, workspace_id)
        ):
            fail(422)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            service = CloudWorkspaces(db, domain, session, application_project_id)
            service.require_read()
            return output("WorkspaceMembership", service.members(workspace_id))

    @app.get(
        base + "/{workspace_id}/capability-selection",
        operation_id="get_workspace_capability_selection",
    )
    def capability_selection(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str
    ):
        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            service = CloudWorkspaces(db, domain, session, application_project_id)
            service.require_read()
            return output(
                "WorkspaceCapabilitySelection", service.capability_selection(workspace_id)
            )
