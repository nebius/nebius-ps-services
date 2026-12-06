"""Durable agent revisions and disable over the transaction and authority owners."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.contracts import canonical_json
from ai_support.domain import fail, identifier
from ai_support.pagination import Page
from ai_support.specialist_contracts import SpecialistContractError, SpecialistContracts

# Leave room for page framing and the bounded continuation token.
PAGE_BYTES = 1024 * 1024 - 2048


def wire_size(value):
    return len(
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    )


def validate_identity(identity):
    if not 1 <= len(identity) <= 512 or "\x00" in identity:
        fail(422)


def validate_draft(settings, catalog):
    """Validate release provenance; unresolved capability references remain drafts."""
    pending = [settings]
    while pending:
        item = pending.pop()
        if isinstance(item, str) and "\x00" in item:
            fail(422)  # PostgreSQL JSONB cannot store NUL text.
        if isinstance(item, dict):
            pending.extend(item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    if not settings["name"].strip() or not settings["instructions"].strip():
        fail(422)
    if settings["profile"] is not None:
        try:
            profile = catalog.profile(settings["profile"])
        except SpecialistContractError:
            fail(422)
        if any(profile[key] != settings[key] for key in ("template_id", "output_contract_id")):
            fail(422)


class AgentDrafts:
    def __init__(self, db, domain, session, project):
        self.db, self.domain, self.session = db, domain, session
        self.tenant, self.project = session["tenant_id"], project

    def require_read(self):
        scope = self.session["project_permissions"]
        if not scope or "project.agents.read" not in scope["permissions"]:
            fail(403)

    def location(self, identity):
        return (
            f"/v1/tenants/{quote(self.tenant, safe='')}/projects/"
            f"{quote(self.project, safe='')}/agents/{quote(identity, safe='')}"
        )

    @staticmethod
    def record(row):
        identity, tenant, project, revision, active, state, blockers, settings, digest, created = (
            row
        )
        return {
            "agent_definition_id": identity,
            "tenant_id": tenant,
            "application_project_id": project,
            "revision": revision,
            "active_revision": active,
            "state": state,
            "blocking_codes": blockers,
            "settings": settings,
            "candidate_digest": digest,
            "created_at": created.isoformat(),
        }

    def select(self):
        return (
            "SELECT h.agent_definition_id,h.tenant_id,h.application_project_id,h.revision,"
            "h.active_revision,h.state,h.blocking_codes,d.settings,d.candidate_digest,d.created_at "
            "FROM aep.agent_definition_heads h JOIN aep.agent_definitions d "
            "USING (tenant_id,application_project_id,agent_definition_id,revision) "
            "WHERE h.tenant_id=%s AND h.application_project_id=%s "
        )

    def get(self, identity):
        self.require_read()
        validate_identity(identity)
        row = self.db.execute(
            self.select() + "AND h.agent_definition_id=%s",
            (self.tenant, self.project, identity),
        ).fetchone()
        if row is None:
            fail(404)
        return self.record(row)

    def listing(self, page):
        self.require_read()
        rows: list[tuple[bytes, dict[str, object]]] = []
        used = 0
        # A client cursor would buffer up to 101 full documents before applying
        # the byte bound. Fetch only one document of lookahead from PostgreSQL.
        with self.db.cursor(name="agent_draft_page") as result:
            result.itersize = 1
            result.execute(
                self.select() + "AND h.page_key>%s ORDER BY h.page_key LIMIT %s",
                (self.tenant, self.project, page.after, page.limit + 1),
            )
            for row in result:
                record = self.record(row)
                size = wire_size(record) + 1
                if rows and used + size > PAGE_BYTES:
                    page.limit = len(rows)
                    rows.append((b"", record))  # Lookahead only; never used as a cursor.
                    break
                rows.append((hashlib.sha256(row[0].encode()).digest(), record))
                used += size
        return page.response(rows)

    def save(self, body, identity=None):
        settings = body["settings"]
        revision, active = 1, None
        if identity is not None:
            row = self.db.execute(
                "SELECT revision,active_revision FROM aep.agent_definition_heads "
                "WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s "
                "FOR UPDATE",
                (self.tenant, self.project, identity),
            ).fetchone()
            if row is None:
                fail(404)
            if row[0] != body["expected_revision"]:
                fail(409)
            revision, active = row[0] + 1, row[1]
        else:
            identity = identifier()
        digest = hashlib.sha256(canonical_json(settings)).hexdigest()
        created = datetime.now(UTC)
        record = self.record(
            (
                identity,
                self.tenant,
                self.project,
                revision,
                active,
                "draft",
                ["configuration_not_checked"],
                settings,
                digest,
                created,
            )
        )
        self.domain.registry.validate("AgentDefinition", record)
        if wire_size(record) > PAGE_BYTES - 1:
            fail(413)
        self.db.execute(
            "INSERT INTO aep.agent_definitions "
            "(tenant_id,application_project_id,agent_definition_id,revision,settings,"
            "candidate_digest,created_at,created_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                self.tenant,
                self.project,
                identity,
                revision,
                Jsonb(settings),
                digest,
                created,
                self.session["principal_id"],
            ),
        )
        if revision == 1:
            self.db.execute(
                "INSERT INTO aep.agent_definition_heads "
                "(tenant_id,application_project_id,agent_definition_id,revision,active_revision,"
                "state,blocking_codes,page_key) VALUES (%s,%s,%s,1,NULL,'draft',%s,%s)",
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
                "UPDATE aep.agent_definition_heads SET revision=%s,state='draft',blocking_codes=%s "
                "WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s",
                (revision, Jsonb(record["blocking_codes"]), self.tenant, self.project, identity),
            )
        return (201 if revision == 1 else 200), record, self.location(identity)

    def disable(self, body, identity):
        row = self.db.execute(
            "SELECT revision FROM aep.agent_definition_heads "
            "WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s "
            "FOR UPDATE",
            (self.tenant, self.project, identity),
        ).fetchone()
        if row is None:
            fail(404)
        if row[0] != body["expected_revision"]:
            fail(409)
        # Read the immutable revision after acquiring the same head lock as save.
        # A joined pre-lock snapshot could otherwise observe a superseded head.
        record = self.record(
            self.db.execute(
                self.select() + "AND h.agent_definition_id=%s",
                (self.tenant, self.project, identity),
            ).fetchone()
        )
        if record["candidate_digest"] != body["candidate_digest"]:
            fail(409)
        record.update(state="disabled", active_revision=None, blocking_codes=["agent_disabled"])
        self.domain.registry.validate("AgentDefinition", record)
        self.db.execute(
            "UPDATE aep.agent_definition_heads SET state='disabled',active_revision=NULL,"
            "blocking_codes=%s WHERE tenant_id=%s AND application_project_id=%s "
            "AND agent_definition_id=%s",
            (Jsonb(record["blocking_codes"]), self.tenant, self.project, identity),
        )
        return 200, record, self.location(identity)


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    catalog = SpecialistContracts()
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/agents"

    @app.get(base, operation_id="list_project_agents")
    def listing(request: Request, tenant_id: str, application_project_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            visible,
        ):
            service = AgentDrafts(db, domain, session, application_project_id)
            service.require_read()
            page = Page(
                request,
                domain.secret,
                session,
                visible,
                "agent-definitions",
                application_project_id,
            )
            return output("AgentDefinitionPage", service.listing(page))

    @app.get(base + "/{id}", operation_id="get_project_agent")
    def get(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            return output(
                "AgentDefinition", AgentDrafts(db, domain, session, application_project_id).get(id)
            )

    def save_transaction(request, tenant, project, value, identity):
        with domain.session(request, project, tenant, content=True) as (db, session, _):
            key = domain.mutation(request, session, "project.agents.manage", origin)
            if identity is not None:
                validate_identity(identity)
            validate_draft(value["settings"], catalog)
            service = AgentDrafts(db, domain, session, project)
            result = domain.admitted(
                db,
                session,
                key,
                "create_project_agent" if identity is None else "revise_project_agent",
                request.url.path,
                value,
                lambda _: service.save(value, identity),
            )
        return admitted_response(result)

    async def save(request, tenant, project, identity=None):
        query(request)
        value = await body(
            request, "AgentDefinitionCreate" if identity is None else "AgentDefinitionRevision"
        )
        return await run_in_threadpool(save_transaction, request, tenant, project, value, identity)

    @app.post(base, operation_id="create_project_agent")
    async def create(request: Request, tenant_id: str, application_project_id: str):
        return await save(request, tenant_id, application_project_id)

    @app.post(base + "/{id}/revisions", operation_id="revise_project_agent")
    async def revise(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await save(request, tenant_id, application_project_id, id)

    def disable_transaction(request, tenant, project, value, identity):
        with domain.session(request, project, tenant, content=True) as (db, session, _):
            key = domain.mutation(request, session, "project.agents.manage", origin)
            validate_identity(identity)
            service = AgentDrafts(db, domain, session, project)
            result = domain.admitted(
                db,
                session,
                key,
                "disable_project_agent",
                request.url.path,
                value,
                lambda _: service.disable(value, identity),
            )
        return admitted_response(result)

    @app.post(base + "/{id}/disable", operation_id="disable_project_agent")
    async def disable(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        value = await body(request, "AgentDefinitionCommand")
        return await run_in_threadpool(
            disable_transaction, request, tenant_id, application_project_id, value, id
        )
