"""Explicit immutable specification review and accepted-head compare-and-set.

Transactions own authority, source pins and durable facts. Verified document
transfers happen only between transactions, through the existing upload owner.
"""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.cloud_workspaces import specification_readiness as review
from ai_support.cloud_workspaces.service import fresh
from ai_support.cloud_workspaces.specifications import SpecificationDrafts, checked_identity
from ai_support.cloud_workspaces.upload_store import SCOPE_SQL
from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import fail, identifier

PREVIEW_BYTES = 1048576
COMMAND_BYTES = 65536
ASSESSMENT_BYTES = 131072
SAFE_INTEGER = 9007199254740991
ASSESS = "create_specification_readiness_assessment"
ACCEPT = "accept_specification_revision"


def bounded(value, limit):
    content = canonical_json(value)
    if len(content) > limit:
        fail(413)
    return content


def guards(value, proposal):
    if (
        type(value["expected_revision"]) is not int
        or not 1 <= value["expected_revision"] <= SAFE_INTEGER
    ):
        fail(422)
    if value["expected_revision"] != proposal["revision"] or value["digest"] != proposal["digest"]:
        fail(409)


def checked_command(value):
    """Reject scalar coercion before canonical retry lookup without document I/O.

    JSON Schema regards integral floats as integers and canonical JSON equates
    1.0 and 1. This API requires exact safe integers even on historical replay.
    The public closed schema owns the remaining field shapes.
    """
    pending = [value]
    while pending:
        item = pending.pop()
        if type(item) is float or (type(item) is int and abs(item) > SAFE_INTEGER):
            fail(422)
        if isinstance(item, str):
            try:
                item.encode("utf-8", errors="strict")
            except UnicodeError:
                fail(422)
            if "\x00" in item:
                fail(422)
        elif isinstance(item, dict):
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    bounded(value, COMMAND_BYTES)


def proposal_identity(record):
    return {
        key: record[key]
        for key in (
            "tenant_id",
            "application_project_id",
            "cloud_workspace_id",
            "specification_id",
            "revision",
            "digest",
        )
    }


def parsed(call, *args):
    try:
        return call(*args)
    except review.LimitError:
        fail(413)
    except review.InputError:
        fail(422)


class SpecificationAssessments(SpecificationDrafts):
    def authorize_review(self, permission, *, documents=False, lock=False):
        # Check independent permissions before touching the object or transfer owner.
        self.store.authorize(permission)
        if documents:
            self.store.authorize("project.workspaces.read")
            self.store.authorize("project.specifications.read")
        self.store.workspace(lock=lock)
        if lock:
            self.store.workspace()
        fresh(self.session)

    def load(self, specification_id):
        row = self.db.execute(
            "SELECT record,semantic_content FROM aep.workspace_specifications WHERE "
            + SCOPE_SQL
            + " AND specification_id=%s",
            (*self.store.scope, checked_identity(specification_id)),
        ).fetchone()
        if row is None:
            fail(404)
        record = self.current_record(row[0], row[1], project=False)
        return record, strict_json(bytes(row[1]), max_bytes=PREVIEW_BYTES)

    def assessment(self, specification_id, *, required=True):
        row = self.db.execute(
            "SELECT record,semantic_content,preview_content FROM aep.workspace_specification_assessments WHERE "
            + SCOPE_SQL
            + " AND specification_id=%s",
            (*self.store.scope, specification_id),
        ).fetchone()
        if row is None:
            if required:
                fail(404)
            return None
        record, semantic, preview = row
        value = {key: item for key, item in record.items() if key != "digest"}
        if (
            bounded(value, ASSESSMENT_BYTES) != bytes(semantic)
            or hashlib.sha256(bytes(semantic)).hexdigest() != record["digest"]
            or hashlib.sha256(bytes(preview)).hexdigest() != record["preview_digest"]
        ):
            fail(409)
        self.domain.registry.validate("SpecificationReadinessAssessment", record)
        bounded(record, ASSESSMENT_BYTES)
        return record

    def unassessed(self, specification_id):
        if (
            self.assessment(specification_id, required=False) is not None
            or self.db.execute(
                "SELECT 1 FROM aep.workspace_specification_acceptances WHERE "
                + SCOPE_SQL
                + " AND specification_id=%s",
                (*self.store.scope, specification_id),
            ).fetchone()
        ):
            fail(409)

    def save(self, record, semantic, preview_content):
        specification_id = record["proposal"]["specification_id"]
        self.unassessed(specification_id)
        self.db.execute(
            "INSERT INTO aep.workspace_specification_assessments "
            "(tenant_id,application_project_id,cloud_workspace_id,specification_id,assessment_id,digest,"
            "preview_digest,preview_content,semantic_content,record,created_by,created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                *self.store.scope,
                specification_id,
                record["assessment_id"],
                record["digest"],
                record["preview_digest"],
                preview_content,
                semantic,
                Jsonb(record),
                self.session["principal_id"],
                datetime.fromisoformat(record["created_at"]),
            ),
        )
        self.store.audit(ASSESS, specification_id, record["proposal"]["revision"])
        return (
            201,
            record,
            self.store.location(
                "specifications/" + quote(specification_id, safe="") + "/readiness-assessment"
            ),
        )

    def accept(self, value, record, content):
        guards(value, record)
        assessment = self.assessment(record["specification_id"], required=False)
        if assessment is None:
            fail(409)
        expected = value["expected_accepted_head"]
        if expected is not None and (
            type(expected["revision"]) is not int or not 1 <= expected["revision"] <= SAFE_INTEGER
        ):
            fail(422)
        if (
            assessment["assessment_id"] != value["readiness_assessment_id"]
            or assessment["digest"] != value["readiness_assessment_digest"]
            or assessment["proposal"] != proposal_identity(record)
            or assessment["blocking_codes"]
        ):
            fail(409)
        current = self.store.workspace()["accepted_specification_head"]
        if (
            current != value["expected_accepted_head"]
            or self.db.execute(
                "SELECT 1 FROM aep.workspace_specification_acceptances WHERE "
                + SCOPE_SQL
                + " AND specification_id=%s",
                (*self.store.scope, record["specification_id"]),
            ).fetchone()
        ):
            fail(409)
        head = {key: record[key] for key in ("specification_id", "revision", "digest")}
        self.db.execute(
            "INSERT INTO aep.workspace_specification_acceptances "
            "(tenant_id,application_project_id,cloud_workspace_id,specification_id,assessment_id,"
            "assessment_digest,expected_head,accepted_head,created_by,created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                *self.store.scope,
                record["specification_id"],
                assessment["assessment_id"],
                assessment["digest"],
                Jsonb(current),
                Jsonb(head),
                self.session["principal_id"],
                datetime.now(UTC),
            ),
        )
        self.db.execute(
            "UPDATE aep.cloud_workspaces SET record=jsonb_set(record,'{accepted_specification_head}',%s) WHERE "
            + SCOPE_SQL,
            (Jsonb(head), *self.store.scope),
        )
        self.store.audit(ACCEPT, record["specification_id"], record["revision"])
        result = self.current_record(record, canonical_json(content))
        return 201, result, self.store.location("specifications")


def install_routes(app, domain, uploads, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/specifications/{id}"

    @contextmanager
    def current(request, scope, specification_id, *, write=False, accept=False, documents=False):
        permission = "project.specifications." + (
            "accept" if accept else "write" if write else "read"
        )
        with domain.session(
            request, scope[1], scope[0], content=True, authorization_write=write
        ) as (db, session, _):
            key = None
            if write:
                key = domain.mutation(request, session, permission, origin)
                if len(request.headers.getlist("idempotency-key")) != 1 or not re.fullmatch(
                    r"[A-Za-z0-9_-]{16,128}", key
                ):
                    fail(422)
            service = SpecificationAssessments(db, domain, session, scope[1], scope[2])

            def validate():
                service.authorize_review(permission, documents=documents)
                return service.load(specification_id)

            service.authorize_review(permission, documents=documents, lock=write)
            snapshot = service.load(specification_id)
            yield service, key, snapshot, validate
            validate()

    def prepare(request, scope, specification_id, value, *, write=False):
        with current(request, scope, specification_id, write=write, documents=True) as (
            service,
            key,
            snapshot,
            validate,
        ):
            checked_command(value)
            guards(value, snapshot[0])
            if write:
                _, previous = domain.lookup_admission(
                    service.db,
                    service.session,
                    key,
                    ASSESS,
                    request.url.path,
                    value,
                    validate_after_lock=validate,
                )
                if previous is not None:
                    return previous, None
                service.unassessed(specification_id)
            return None, snapshot

    async def documents(request, scope, snapshot):
        if uploads is None:
            fail(503)
        record, pins = snapshot
        contents = {}
        for name in ("requirements", "design"):
            file_id = pins[name]["file_id"]
            if file_id not in contents:
                contents[file_id] = await uploads.read_specification_document(
                    request, scope, file_id
                )
        return tuple(contents[pins[name]["file_id"]] for name in ("requirements", "design"))

    def preview_finish(request, scope, specification_id, value, snapshot, preview):
        with current(request, scope, specification_id, documents=True) as (_, _, actual, _):
            guards(value, actual[0])
            if actual != snapshot:
                fail(409)
            bounded(preview, PREVIEW_BYTES)
            return output("SpecificationReadinessPreview", preview)

    @app.get(base + "/readiness-preview", operation_id="get_specification_readiness_preview")
    async def preview_route(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str, id: str
    ):
        query(request, ("expected_revision", "digest"))
        revision, digest = (
            request.query_params.get("expected_revision", ""),
            request.query_params.get("digest", ""),
        )
        if (
            not re.fullmatch(r"[1-9][0-9]{0,15}", revision)
            or int(revision) > SAFE_INTEGER
            or not re.fullmatch(r"[a-f0-9]{64}", digest)
        ):
            fail(422)
        value = {"expected_revision": int(revision), "digest": digest}
        scope = tenant_id, application_project_id, workspace_id
        _, snapshot = await run_in_threadpool(prepare, request, scope, id, value)
        first, second = await documents(request, scope, snapshot)
        preview, _ = parsed(
            review.build_preview, proposal_identity(snapshot[0]), snapshot[1], first, second
        )
        return await run_in_threadpool(preview_finish, request, scope, id, value, snapshot, preview)

    def mutation_preflight(request, scope, specification_id, *, accept=False):
        with current(
            request, scope, specification_id, write=True, accept=accept, documents=not accept
        ):
            pass

    def finish(
        request,
        scope,
        specification_id,
        value,
        snapshot,
        preview,
        preview_content,
        semantic_review,
        codes,
    ):
        with current(request, scope, specification_id, write=True, documents=True) as (
            service,
            key,
            actual,
            validate,
        ):

            def produce(_digest):
                guards(value, actual[0])
                if snapshot != actual or value["preview_digest"] != preview["preview_digest"]:
                    fail(409)
                semantic, content, digest = parsed(
                    review.assessment_identity,
                    identifier(),
                    proposal_identity(actual[0]),
                    preview["preview_digest"],
                    semantic_review,
                    codes,
                    {"tenant_id": scope[0], "principal_id": service.session["principal_id"]},
                    datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z"),
                )
                record = {**semantic, "digest": digest}
                bounded(record, ASSESSMENT_BYTES)
                service.domain.registry.validate("SpecificationReadinessAssessment", record)
                return service.save(record, content, preview_content)

            result = domain.admitted(
                service.db,
                service.session,
                key,
                ASSESS,
                request.url.path,
                value,
                produce,
                validate_after_lock=validate,
            )
        return admitted_response(result)

    @app.post(base + "/readiness-assessment", operation_id=ASSESS)
    async def assess_route(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str, id: str
    ):
        query(request)
        scope = tenant_id, application_project_id, workspace_id
        await run_in_threadpool(mutation_preflight, request, scope, id)
        value = await body(request, "SpecificationReadinessAssessmentCreate", limit=COMMAND_BYTES)
        previous, snapshot = await run_in_threadpool(prepare, request, scope, id, value, write=True)
        if previous is not None:
            return admitted_response(previous)
        first, second = await documents(request, scope, snapshot)
        preview, preview_content = parsed(
            review.build_preview, proposal_identity(snapshot[0]), snapshot[1], first, second
        )
        bounded(preview, PREVIEW_BYTES)
        if value["preview_digest"] != preview["preview_digest"]:
            fail(409)
        semantic_review, codes = parsed(review.validate_review, value, preview, first, second)
        return await run_in_threadpool(
            finish,
            request,
            scope,
            id,
            value,
            snapshot,
            preview,
            preview_content,
            semantic_review,
            codes,
        )

    @app.get(base + "/readiness-assessment", operation_id="get_specification_readiness_assessment")
    def assessment_route(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str, id: str
    ):
        query(request)
        with current(request, (tenant_id, application_project_id, workspace_id), id) as (
            service,
            _,
            _,
            _,
        ):
            return output("SpecificationReadinessAssessment", service.assessment(id))

    def accept_transaction(request, scope, specification_id, value):
        with current(request, scope, specification_id, write=True, accept=True) as (
            service,
            key,
            snapshot,
            validate,
        ):
            checked_command(value)
            guards(value, snapshot[0])
            result = domain.admitted(
                service.db,
                service.session,
                key,
                ACCEPT,
                request.url.path,
                value,
                lambda _digest: service.accept(value, *snapshot),
                validate_after_lock=validate,
            )
        return admitted_response(result)

    @app.post(base + "/accept", operation_id=ACCEPT)
    async def accept_route(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str, id: str
    ):
        query(request)
        scope = tenant_id, application_project_id, workspace_id
        await run_in_threadpool(mutation_preflight, request, scope, id, accept=True)
        value = await body(request, "SpecificationAccept", limit=COMMAND_BYTES)
        return await run_in_threadpool(accept_transaction, request, scope, id, value)
