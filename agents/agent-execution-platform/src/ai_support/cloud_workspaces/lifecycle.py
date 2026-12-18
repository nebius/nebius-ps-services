"""Atomic terminal lifecycle of private content with settled upload custody."""

import hashlib
import re
from urllib.parse import quote

from fastapi import Request
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from ai_support.cloud_workspaces.service import CloudWorkspaces
from ai_support.contracts import canonical_json
from ai_support.domain import COOKIE, CurrentAuthorityError, fail, identifier
from ai_support.security import digest

OPERATION = "change_workspace_lifecycle"
PERMISSION = "project.workspaces.manage"


def current_authority(service, request):
    try:
        authority = service.domain.current_project_authority(
            service.db,
            service.tenant,
            digest(request.cookies.get(COOKIE, "")),
            service.project,
            content=True,
        )
    except CurrentAuthorityError as error:
        fail(error.status)
    if PERMISSION not in authority.project_permissions:
        fail(403)
    if authority.current_session.principal_id != service.session["principal_id"]:
        fail(404)
    return authority


def location(service, operation_id):
    return (
        f"/v1/tenants/{quote(service.tenant, safe='')}/projects/"
        f"{quote(service.project, safe='')}/work-operations/{quote(operation_id, safe='')}"
    )


def operation_record(service, request, operation_id):
    current_authority(service, request)
    row = service.db.execute(
        "SELECT record FROM aep.workspace_suspensions WHERE tenant_id=%s "
        "AND application_project_id=%s AND operation_id=%s AND principal_id=%s",
        (service.tenant, service.project, operation_id, service.session["principal_id"]),
    ).fetchone()
    if row is None:
        fail(404)
    operation = row[0]
    if (
        operation["kind"] != "workspace_lifecycle"
        or operation["originating_operation_id"] != OPERATION
    ):
        fail(503)
    service.get(operation["target_id"])
    current_authority(service, request)
    return operation


def transition(service, request, workspace_id, command):
    scope = service.tenant, service.project, workspace_id
    row = service.db.execute(
        "SELECT record FROM aep.cloud_workspaces WHERE tenant_id=%s "
        "AND application_project_id=%s AND cloud_workspace_id=%s FOR UPDATE",
        scope,
    ).fetchone()
    if row is None or row[0]["owner_principal_id"] != service.session["principal_id"]:
        fail(404)
    saved = row[0]
    target_state = {"suspend": "suspended", "archive": "archived"}.get(command["action"])
    if (
        target_state is None
        or command["active_work_disposition"] != "reject_if_active"
        or command["expected_head_revision_id"] != saved["head_revision_id"]
        or command["expected_lifecycle_revision"] != saved["lifecycle_revision"]
        or not service.db.execute("SELECT aep.workspace_suspendable(%s,%s,%s)", scope).fetchone()[0]
    ):
        fail(409)
    selection = service.capability_selection(workspace_id)
    payload = {key: value for key, value in selection.items() if key != "digest"}
    if selection["digest"] != hashlib.sha256(canonical_json(payload)).hexdigest():
        fail(409)
    authority = current_authority(service, request)
    operation_id = identifier()
    now = service.db.execute("SELECT clock_timestamp()").fetchone()[0].isoformat()
    operation = {
        "tenant_id": service.tenant,
        "application_project_id": service.project,
        "operation_id": operation_id,
        "kind": "workspace_lifecycle",
        "target_id": workspace_id,
        "originating_operation_id": OPERATION,
        "originating_principal_id": authority.current_session.principal_id,
        "state": "succeeded",
        "result_artifact_id": None,
        "reason_code": None,
        "created_at": now,
        "updated_at": now,
    }
    service.domain.registry.validate("WorkOperation", operation)
    event = {
        "event_id": operation_id,
        "tenant_id": service.tenant,
        "actor_id": authority.current_session.principal_id,
        "operation": OPERATION,
        "outcome": "succeeded",
        "resource_id": workspace_id,
        "revision": 1,
        "occurred_at": now,
        "changed_permissions": [],
    }
    service.domain.registry.validate("AccessAuditEvent", event)
    metadata = {"application_project_id": service.project}
    service.db.execute(
        "INSERT INTO aep.access_audit VALUES(%s,%s,%s,%s,%s)",
        (service.tenant, service.project, operation_id, Jsonb(event), Jsonb(metadata)),
    )
    service.db.execute(
        "INSERT INTO aep.access_outbox VALUES(%s,%s,%s,%s)",
        (service.tenant, service.project, operation_id, Jsonb(event | metadata)),
    )
    service.db.execute(
        "INSERT INTO aep.workspace_suspensions "
        "(tenant_id,application_project_id,cloud_workspace_id,principal_id,operation_id,record,target_state) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s)",
        (*scope, service.session["principal_id"], operation_id, Jsonb(operation), target_state),
    )
    service.db.execute(
        "UPDATE aep.cloud_workspaces SET record=%s WHERE tenant_id=%s "
        "AND application_project_id=%s AND cloud_workspace_id=%s",
        (Jsonb({**saved, "state": target_state, "lifecycle_revision": 1}), *scope),
    )
    current_authority(service, request)
    return 202, operation, location(service, operation_id)


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}"

    @app.post(base + "/workspaces/{workspace_id}/lifecycle", operation_id=OPERATION)
    async def change(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str
    ):
        query(request)
        if not 1 <= len(workspace_id) <= 512 or "\x00" in workspace_id:
            fail(422)
        value = await body(request, "WorkspaceLifecycleCommand")
        if (
            type(value["expected_lifecycle_revision"]) is not int
            or not 0 <= value["expected_lifecycle_revision"] <= 9007199254740991
        ):
            fail(422)

        def transaction():
            with domain.session(request, application_project_id, tenant_id, content=True) as (
                db,
                session,
                _,
            ):
                key = domain.mutation(request, session, PERMISSION, origin)
                if (
                    len(request.headers.getlist("idempotency-key")) != 1
                    or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key) is None
                ):
                    fail(422)
                service = CloudWorkspaces(db, domain, session, application_project_id)
                result = domain.admitted(
                    db,
                    session,
                    key,
                    OPERATION,
                    request.url.path,
                    value,
                    lambda _: transition(service, request, workspace_id, value),
                    validate_after_lock=lambda: current_authority(service, request),
                )
                if operation_record(service, request, result[1]["operation_id"]) != result[1]:
                    fail(503)
            return admitted_response(result)

        return await run_in_threadpool(transaction)

    @app.get(base + "/work-operations/{id}", operation_id="get_work_operation")
    def get(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        if not 1 <= len(id) <= 512 or "\x00" in id:
            fail(422)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            service = CloudWorkspaces(db, domain, session, application_project_id)
            response = output("WorkOperation", operation_record(service, request, id))
            response.headers["Location"] = location(service, id)
            return response
