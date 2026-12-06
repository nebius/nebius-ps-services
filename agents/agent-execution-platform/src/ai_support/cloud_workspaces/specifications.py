"""Immutable, unassessed specification proposals over committed workspace files."""

from __future__ import annotations

import copy
import hashlib
import re
from datetime import UTC, datetime

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.cloud_workspaces.service import PAGE_BYTES, fresh
from ai_support.cloud_workspaces.upload_store import SCOPE_SQL, UploadStore
from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import fail, identifier
from ai_support.pagination import Page

BLOCKER = "SPECIFICATION_READINESS_UNASSESSED"


def checked_identity(value):
    if type(value) is not str or not 1 <= len(value) <= 512 or "\x00" in value:
        fail(422)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        fail(422)
    return value


def validate_create(value):
    for field in ("source_revision_id", "requirements_artifact_id", "design_artifact_id"):
        checked_identity(value[field])
    for acceptance in value["acceptance_ids"]:
        checked_identity(acceptance)


def source_identity(scope, value, source):
    """Construct only the accepted semantic fields from a validated source revision."""
    artifacts = {}
    for entry in source["manifest"]["entries"]:
        document = {key: entry[key] for key in ("file_id", "artifact_id", "sha256")}
        previous = artifacts.setdefault(entry["artifact_id"], document)
        if previous != document:
            fail(409)
    try:
        requirements = artifacts[value["requirements_artifact_id"]]
        design = artifacts[value["design_artifact_id"]]
    except KeyError:
        fail(404)
    return {
        "tenant_id": scope[0],
        "application_project_id": scope[1],
        "cloud_workspace_id": scope[2],
        "source_revision_id": source["revision_id"],
        "source_manifest_digest": source["manifest_digest"],
        "requirements": dict(requirements),
        "design": dict(design),
        "acceptance_ids": list(value["acceptance_ids"]),
    }


class SpecificationDrafts:
    def __init__(self, db, domain, session, project, workspace):
        for value in (session["tenant_id"], project, workspace):
            checked_identity(value)
        self.store = UploadStore(db, domain, session, project, workspace)
        self.db, self.domain, self.session = db, domain, session

    def authorize(self, *, write=False, lock=False):
        self.store.authorize(
            "project.specifications.write" if write else "project.specifications.read"
        )
        self.store.workspace(lock=lock)
        # Recheck RLS membership and object state in a new statement after any
        # workspace-lock wait; the locking statement's snapshot can be older.
        if lock:
            self.store.workspace()
        fresh(self.session)

    def pins(self, value):
        validate_create(value)
        source = self.store.revision(value["source_revision_id"])
        return source_identity(self.store.scope, value, source)

    def create(self, pins):
        content = canonical_json(pins)
        record = {
            **{
                key: pins[key]
                for key in ("tenant_id", "application_project_id", "cloud_workspace_id")
            },
            "specification_id": identifier(),
            "revision": 1,
            "source_revision_id": pins["source_revision_id"],
            "requirements_digest": pins["requirements"]["sha256"],
            "design_digest": pins["design"]["sha256"],
            "acceptance_ids": list(pins["acceptance_ids"]),
            "state": "draft",
            "digest": hashlib.sha256(content).hexdigest(),
            "blocking_codes": [BLOCKER],
        }
        self.domain.registry.validate("SpecificationRevision", record)
        if len(canonical_json(record)) > PAGE_BYTES - 1 or len(content) > PAGE_BYTES:
            fail(413)
        self.db.execute(
            "INSERT INTO aep.workspace_specifications "
            "(tenant_id,application_project_id,cloud_workspace_id,specification_id,source_revision_id,"
            "requirements_file_id,requirements_artifact_id,design_file_id,design_artifact_id,"
            "semantic_content,record,page_key,created_by,created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                *self.store.scope,
                record["specification_id"],
                pins["source_revision_id"],
                pins["requirements"]["file_id"],
                pins["requirements"]["artifact_id"],
                pins["design"]["file_id"],
                pins["design"]["artifact_id"],
                content,
                Jsonb(record),
                hashlib.sha256(record["specification_id"].encode()).digest(),
                self.session["principal_id"],
                datetime.now(UTC),
            ),
        )
        self.store.audit("create_specification_revision", record["specification_id"], 1)
        # The public contract has a collection GET, not a specification detail GET.
        return 201, record, self.store.location("specifications")

    def current_record(self, record, content, *, project=True):
        pins = strict_json(bytes(content), max_bytes=PAGE_BYTES)
        requested = {
            "source_revision_id": record["source_revision_id"],
            "requirements_artifact_id": pins["requirements"]["artifact_id"],
            "design_artifact_id": pins["design"]["artifact_id"],
            "acceptance_ids": record["acceptance_ids"],
        }
        expected = self.pins(requested)
        if (
            canonical_json(expected) != bytes(content)
            or record["digest"] != hashlib.sha256(bytes(content)).hexdigest()
            or record["requirements_digest"] != expected["requirements"]["sha256"]
            or record["design_digest"] != expected["design"]["sha256"]
        ):
            fail(409)
        self.domain.registry.validate("SpecificationRevision", record)
        if not project:
            return record
        result = copy.deepcopy(record)
        assessment = self.db.execute(
            "SELECT record FROM aep.workspace_specification_assessments WHERE "
            + SCOPE_SQL
            + " AND specification_id=%s",
            (*self.store.scope, record["specification_id"]),
        ).fetchone()
        if assessment is not None:
            result["blocking_codes"] = list(assessment[0]["blocking_codes"])
            result["state"] = "draft" if result["blocking_codes"] else "ready"
        accepted = self.db.execute(
            "SELECT accepted_head FROM aep.workspace_specification_acceptances WHERE "
            + SCOPE_SQL
            + " AND specification_id=%s",
            (*self.store.scope, record["specification_id"]),
        ).fetchone()
        if accepted is not None:
            head = self.store.workspace()["accepted_specification_head"]
            result["state"] = "accepted" if accepted[0] == head else "superseded"
        self.domain.registry.validate("SpecificationRevision", result)
        return result

    def listing(self, page):
        rows, used = [], 0
        with self.db.cursor(name="specification_page") as result:
            result.itersize = 1
            result.execute(
                "SELECT page_key,record,semantic_content FROM aep.workspace_specifications WHERE "
                + SCOPE_SQL
                + " AND page_key>%s ORDER BY page_key LIMIT %s",
                (*self.store.scope, page.after, page.limit + 1),
            )
            for key, record, content in result:
                record = self.current_record(record, content)
                size = len(canonical_json(record)) + 1
                if rows and used + size > PAGE_BYTES:
                    page.limit = len(rows)
                    rows.append((b"", record))
                    break
                rows.append((key, record))
                used += size
        fresh(self.session)
        return page.response(rows)


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/specifications"

    def authorize(request, session):
        key = domain.mutation(request, session, "project.specifications.write", origin)
        if len(request.headers.getlist("idempotency-key")) != 1 or not re.fullmatch(
            r"[A-Za-z0-9_-]{16,128}", key
        ):
            fail(422)
        return key

    def preflight(request, tenant, project, workspace):
        with domain.session(request, project, tenant, content=True) as (db, session, _):
            authorize(request, session)
            SpecificationDrafts(db, domain, session, project, workspace).authorize(write=True)

    def transaction(request, tenant, project, workspace, value):
        with domain.session(request, project, tenant, content=True, authorization_write=True) as (
            db,
            session,
            _,
        ):
            key = authorize(request, session)
            service = SpecificationDrafts(db, domain, session, project, workspace)
            service.authorize(write=True, lock=True)
            pins = service.pins(value)
            result = domain.admitted(
                db,
                session,
                key,
                "create_specification_revision",
                request.url.path,
                value,
                lambda _digest: service.create(pins),
            )
            service.authorize(write=True)
        return admitted_response(result)

    @app.post(base, operation_id="create_specification_revision")
    async def create(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str
    ):
        query(request)
        await run_in_threadpool(preflight, request, tenant_id, application_project_id, workspace_id)
        value = await body(request, "SpecificationRevisionCreate")
        return await run_in_threadpool(
            transaction,
            request,
            tenant_id,
            application_project_id,
            workspace_id,
            value,
        )

    @app.get(base, operation_id="list_workspace_specifications")
    def listing(request: Request, tenant_id: str, application_project_id: str, workspace_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            visible,
        ):
            service = SpecificationDrafts(db, domain, session, application_project_id, workspace_id)
            service.authorize()
            page = Page(
                request,
                domain.secret,
                session,
                visible,
                "workspace-specifications:" + workspace_id,
                application_project_id,
            )
            return output("SpecificationRevisionPage", service.listing(page))
