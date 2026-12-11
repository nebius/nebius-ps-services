"""Immutable repository drafts; connection proposals confer no source authority."""

import hashlib
import re
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.contracts import canonical_json
from ai_support.domain import COOKIE, CurrentAuthorityError, fail, identifier
from ai_support.integration_identities.service import require, text_value
from ai_support.pagination import Page
from ai_support.security import digest

MAX_REVISION = 2**53 - 1
PAGE_BYTES = 1024 * 1024 - 2048
CREATE = "create_repository"
REVISE = "revise_repositorybinding"


def validate_configuration(value):
    text_value(value)


def validate_revision(value):
    if type(value) is not int or not 1 <= value <= MAX_REVISION:
        fail(422)


def validate_identity(value):
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,512}", value) is None:
        fail(422)


class Repositories:
    def __init__(self, db, domain, session, request):
        self.db, self.domain, self.session, self.request = db, domain, session, request
        self.tenant = session["tenant_id"]
        self.project = session["project_permissions"]["application_project_id"]

    def authorize(self, permissions=None):
        permissions = permissions or {"project.integrations.manage", "project.credentials.manage"}
        try:
            authority = self.domain.current_project_authority(
                self.db,
                self.tenant,
                digest(self.request.cookies.get(COOKIE, "")),
                self.project,
                content=True,
            )
        except CurrentAuthorityError as error:
            fail(error.status)
        if not authority.project_permissions >= permissions:
            fail(403)
        if authority.current_session.principal_id != self.session["principal_id"]:
            fail(404)
        return authority

    def location(self, identity):
        return (
            f"/v1/tenants/{quote(self.tenant, safe='')}/projects/{quote(self.project, safe='')}"
            f"/repositories/{quote(identity, safe='')}"
        )

    def select(self):
        return (
            "SELECT h.page_key,r.record FROM aep.repository_heads h "
            "JOIN aep.repository_revisions r USING "
            "(tenant_id,application_project_id,repository_id,environment_id,revision) "
            "WHERE h.tenant_id=%s AND h.application_project_id=%s "
        )

    def get(self, identity):
        validate_identity(identity)
        row = self.db.execute(
            self.select() + "AND h.repository_id=%s", (self.tenant, self.project, identity)
        ).fetchone()
        if row is None:
            fail(404)
        self.authorize({"project.repositories.read"})
        return row[1]

    def listing(self, page):
        rows: list[tuple[bytes, dict[str, object]]] = []
        used = 0
        with self.db.cursor(name="repository_page") as result:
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
        self.authorize({"project.repositories.read"})
        return page.response(rows)

    def connections(self, value):
        identities = sorted(
            {value["connection_id"]}
            | (
                {value["provider_api_connection_id"]}
                if value["provider_api_connection_id"] is not None
                else set()
            )
        )
        rows = self.db.execute(
            "SELECT connection_id,environment_id,record FROM aep.credential_connections "
            "WHERE tenant_id=%s AND application_project_id=%s AND connection_id=ANY(%s) "
            "ORDER BY connection_id FOR UPDATE",
            (self.tenant, self.project, identities),
        ).fetchall()
        self.authorize()
        if len(rows) != len(identities):
            fail(404)
        # A fresh statement after all sorted locks observes a prior disconnect winner.
        if self.db.execute(
            "SELECT 1 FROM aep.connection_disconnections WHERE tenant_id=%s "
            "AND application_project_id=%s AND connection_id=ANY(%s)",
            (self.tenant, self.project, identities),
        ).fetchone():
            fail(409)
        records = {}
        for identity, environment, record in rows:
            if (
                record["tenant_id"] != self.tenant
                or record["application_project_id"] != self.project
                or record["connection_id"] != identity
                or record["environment_id"] != environment
                or record["owner_scope"] != "project"
                or record["state"] != "reserved"
            ):
                fail(409)
            records[identity] = record
        transport = records[value["connection_id"]]
        if transport["target"]["kind"] != "git":
            fail(409)
        provider = value["provider_api_connection_id"]
        if provider is not None and (
            records[provider]["target"]["kind"] != "provider_api"
            or records[provider]["environment_id"] != transport["environment_id"]
        ):
            fail(409)
        return transport["environment_id"]

    def save(self, value, identity=None):
        configuration = value if identity is None else value["configuration"]
        revision = 1
        previous_environment = None
        if identity is None:
            identity = identifier()
        else:
            previous = self.db.execute(
                "SELECT revision,environment_id FROM aep.repository_heads "
                "WHERE tenant_id=%s AND application_project_id=%s AND repository_id=%s FOR UPDATE",
                (self.tenant, self.project, identity),
            ).fetchone()
            self.authorize()
            if previous is None:
                fail(404)
            if previous[0] != value["expected_revision"] or previous[0] == MAX_REVISION:
                fail(409)
            previous_environment = previous[1]
            revision = previous[0] + 1
        environment = self.connections(configuration)
        if previous_environment is not None and previous_environment != environment:
            fail(409)
        raw = canonical_json(configuration)
        record = {
            **configuration,
            "repository_id": identity,
            "tenant_id": self.tenant,
            "application_project_id": self.project,
            "environment_id": environment,
            "revision": revision,
            "configuration_digest": hashlib.sha256(raw).hexdigest(),
            "state": "draft",
            "configuration_review_evidence_ref": None,
        }
        self.domain.registry.validate("RepositoryBinding", record)
        if len(canonical_json(record)) > PAGE_BYTES - 1:
            fail(413)
        self.db.execute(
            "INSERT INTO aep.repository_revisions (tenant_id,application_project_id,repository_id,"
            "environment_id,revision,configuration_bytes,configuration_digest,connection_id,provider_api_connection_id,record) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                self.tenant,
                self.project,
                identity,
                environment,
                revision,
                raw,
                record["configuration_digest"],
                configuration["connection_id"],
                configuration["provider_api_connection_id"],
                Jsonb(record),
            ),
        )
        if revision == 1:
            self.db.execute(
                "INSERT INTO aep.repository_heads "
                "(tenant_id,application_project_id,repository_id,environment_id,revision,page_key) "
                "VALUES (%s,%s,%s,%s,1,%s)",
                (
                    self.tenant,
                    self.project,
                    identity,
                    environment,
                    hashlib.sha256(identity.encode()).digest(),
                ),
            )
        else:
            self.db.execute(
                "UPDATE aep.repository_heads SET revision=%s WHERE tenant_id=%s "
                "AND application_project_id=%s AND repository_id=%s",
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
        self.authorize()
        return (201 if revision == 1 else 200), record, self.location(identity)


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/repositories"

    def save_transaction(request, tenant, project, value, identity):
        with domain.session(request, project, tenant, content=True) as (db, session, _):
            key = domain.mutation(request, session, "project.integrations.manage", origin)
            require(session, "project.credentials.manage")
            service = Repositories(db, domain, session, request)
            result = domain.admitted(
                db,
                session,
                key,
                CREATE if identity is None else REVISE,
                request.url.path,
                value,
                lambda _: service.save(value, identity),
                validate_after_lock=service.authorize,
            )
            service.authorize()
        return admitted_response(result)

    async def save(request, tenant, project, identity=None):
        query(request)
        if identity is not None:
            validate_identity(identity)
        value = await body(
            request,
            "RepositoryBindingCreate" if identity is None else "RepositoryBindingRevision",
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

    @app.get(base, operation_id="list_repository")
    def listing(request: Request, tenant_id: str, application_project_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            visible,
        ):
            require(session, "project.repositories.read")
            page = Page(
                request,
                domain.secret,
                session,
                visible,
                "repository-bindings",
                application_project_id,
            )
            return output(
                "RepositoryBindingPage", Repositories(db, domain, session, request).listing(page)
            )

    @app.get(base + "/{id}", operation_id="get_repository")
    def get(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            require(session, "project.repositories.read")
            return output("RepositoryBinding", Repositories(db, domain, session, request).get(id))
