"""Private saved draft recovery; saving context grants no tool or workspace access."""

from datetime import UTC, datetime

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from ai_support.agents.service import (
    MAX_REVISION,
    AgentDrafts,
    validate_identity,
    validate_revision,
)
from ai_support.domain import CurrentAuthorityError, fail

SCOPE = (
    "tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s "
    "AND initiating_principal_id=%s"
)


class AgentToolSetup:
    def __init__(self, db, domain, session, project, identity):
        self.db, self.domain = db, domain
        self.scope = session["tenant_id"], project, identity, session["principal_id"]
        self.location = AgentDrafts(db, domain, session, project).location(identity) + "/tool-setup"

    def record(self, row):
        revision, draft_revision, digest, updated = row
        tenant, project, identity, principal = self.scope
        return {
            "tenant_id": tenant,
            "application_project_id": project,
            "initiating_principal_id": principal,
            "setup_revision": revision,
            "context": {
                "agent_definition_id": identity,
                "expected_revision": draft_revision,
                "candidate_digest": digest,
                "return_step": "tools_and_knowledge",
                "installation": None,
            },
            "updated_at": updated.isoformat(),
        }

    def get(self):
        row = self.db.execute(
            "SELECT setup_revision,draft_revision,candidate_digest,updated_at "
            "FROM aep.agent_tool_setup WHERE " + SCOPE,
            self.scope,
        ).fetchone()
        if row is None:
            fail(404)
        # A previous draft is intentionally recoverable for display.
        return self.record(row)

    def save(self, value, fresh):
        context = value["context"]
        # No installed inventory owner exists yet. A caller assertion or a
        # quarantined upload cannot establish an ExtensionInstallation.
        if context["installation"] is not None:
            fail(503)
        head = self.db.execute(
            "SELECT revision FROM aep.agent_definition_heads "
            "WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s "
            "FOR SHARE",
            self.scope[:3],
        ).fetchone()
        fresh()
        if head is None:
            fail(404)
        # Read the immutable revision in a new statement after any head-lock
        # wait; a joined statement could retain the pre-wait snapshot.
        draft = self.db.execute(
            "SELECT candidate_digest FROM aep.agent_definitions "
            "WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s "
            "AND revision=%s",
            (*self.scope[:3], head[0]),
        ).fetchone()
        if head[0] != context["expected_revision"] or draft[0] != context["candidate_digest"]:
            fail(409)
        previous = self.db.execute(
            "SELECT setup_revision FROM aep.agent_tool_setup WHERE " + SCOPE + " FOR UPDATE",
            self.scope,
        ).fetchone()
        fresh()
        expected = value["expected_setup_revision"]
        if expected != (previous[0] if previous else 0) or expected == MAX_REVISION:
            fail(409)
        row = expected + 1, head[0], draft[0], datetime.now(UTC)
        record = self.record(row)
        self.domain.registry.validate("AgentToolSetupRecord", record)
        if previous is None:
            inserted = self.db.execute(
                "INSERT INTO aep.agent_tool_setup "
                "(tenant_id,application_project_id,agent_definition_id,initiating_principal_id,"
                "setup_revision,draft_revision,candidate_digest,updated_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING setup_revision",
                (*self.scope, *row),
            ).fetchone()
            if inserted is None:
                fail(409)
        else:
            self.db.execute(
                "UPDATE aep.agent_tool_setup SET setup_revision=%s,draft_revision=%s,"
                "candidate_digest=%s,updated_at=%s WHERE " + SCOPE,
                (*row, *self.scope),
            )
        fresh()
        return 200, record, self.location


def install_routes(app, domain, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/agents/{id}/tool-setup"

    def authority(context, tenant, project, permission, installation=False):
        def fresh():
            try:
                current = domain.current_project_authority(
                    context.db,
                    tenant,
                    context.authority.current_session.session_id,
                    project,
                    content=True,
                )
            except CurrentAuthorityError as error:
                fail(error.status)
            required = {permission}
            if installation:
                required.add("project.tools.read")
            if not required <= set(current.project_permissions):
                fail(403)

        return fresh

    @app.get(base, operation_id="get_agent_tool_setup")
    def get(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        validate_identity(id)
        with domain.session_context(
            request, application_project_id, tenant_id, content=True
        ) as ctx:
            fresh = authority(ctx, tenant_id, application_project_id, "project.agents.read")
            fresh()
            record = AgentToolSetup(ctx.db, domain, ctx.view, application_project_id, id).get()
            fresh()
            return output("AgentToolSetupRecord", record)

    def save_transaction(request, tenant, project, identity, value):
        with domain.session_context(request, project, tenant, content=True) as ctx:
            key = domain.mutation(request, ctx.view, "project.agents.manage", origin)
            validate_identity(identity)
            context = value["context"]
            validate_identity(context["agent_definition_id"])
            validate_revision(context["expected_revision"])
            expected = value["expected_setup_revision"]
            if type(expected) is not int or not 0 <= expected <= MAX_REVISION:
                fail(422)
            if context["agent_definition_id"] != identity:
                fail(422)
            installation = context["installation"]
            if installation is not None:
                validate_identity(installation["installation_id"])
                validate_revision(installation["revision"])
            fresh = authority(
                ctx, tenant, project, "project.agents.manage", installation is not None
            )
            fresh()
            service = AgentToolSetup(ctx.db, domain, ctx.view, project, identity)
            result = domain.admitted(
                ctx.db,
                ctx.view,
                key,
                "save_agent_tool_setup",
                request.url.path,
                value,
                lambda _: service.save(value, fresh),
                validate_after_lock=fresh,
            )
            fresh()
        return admitted_response(result)

    @app.put(base, operation_id="save_agent_tool_setup")
    async def save(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        value = await body(request, "AgentToolSetupWrite")
        return await run_in_threadpool(
            save_transaction, request, tenant_id, application_project_id, id, value
        )
