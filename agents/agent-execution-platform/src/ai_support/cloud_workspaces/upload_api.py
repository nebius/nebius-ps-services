"""Private workspace upload routes; no I/O is performed by a DB callback."""

import re

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from ai_support.cloud_workspaces.upload_manifest import MANIFEST_BYTES, FilePage
from ai_support.cloud_workspaces.upload_store import UploadStore
from ai_support.domain import fail


def install_routes(app, domain, runtime, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}"

    def authorize(request, session):
        key = domain.mutation(request, session, "project.workspaces.write", origin)
        if (
            len(request.headers.getlist("idempotency-key")) != 1
            or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key) is None
        ):
            fail(422)
        return key

    def preflight(request, tenant, project, workspace, *, write=False):
        with domain.session(request, project, tenant, content=True) as (db, session, _):
            store = UploadStore(db, domain, session, project, workspace)
            store.authorize("project.workspaces.write" if write else "project.workspaces.read")
            if write:
                authorize(request, session)
            store.workspace()
            if runtime is None:
                fail(503)

    def metadata_command(request, tenant, project, workspace, value, *, publish=False):
        with domain.session(request, project, tenant, content=True, authorization_write=True) as (
            db,
            session,
            _,
        ):
            store = UploadStore(db, domain, session, project, workspace)
            store.authorize("project.workspaces.write")
            key = authorize(request, session)
            store.workspace(lock=True)
            if runtime is None:
                fail(503)
            operation = "create_workspace_revision" if publish else "admit_workspace_upload"

            def produce(_digest):
                if publish:
                    return store.publish(value, quota_limit=runtime.quota)
                return store.admit(
                    value, quota_limit=runtime.quota, storage_binding_id=runtime.storage_binding_id
                )

            result = domain.admitted(db, session, key, operation, request.url.path, value, produce)
            # The historical response is returned only after fresh source checks.
            if publish:
                store.revision(result[1]["revision_id"])
                store.publication_fresh()
            else:
                store.upload(result[1]["upload_id"])
        return admitted_response(result)

    @app.post(base + "/uploads", operation_id="admit_workspace_upload")
    async def admit(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str
    ):
        query(request)
        await run_in_threadpool(
            preflight, request, tenant_id, application_project_id, workspace_id, write=True
        )
        value = await body(request, "UploadAdmissionCreate")
        previous = await runtime.before_admission(
            request, (tenant_id, application_project_id, workspace_id), value
        )
        if previous is not None:
            return admitted_response(previous)
        return await run_in_threadpool(
            metadata_command, request, tenant_id, application_project_id, workspace_id, value
        )

    @app.get(base + "/uploads/{id}", operation_id="get_workspace_upload")
    def get_upload(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str, id: str
    ):
        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            store = UploadStore(db, domain, session, application_project_id, workspace_id)
            store.authorize("project.workspaces.read")
            store.workspace()
            if runtime is None:
                fail(503)
            return output("UploadAdmission", store.admission(store.upload(id)))

    @app.post(base + "/revisions", operation_id="create_workspace_revision")
    async def publish(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str
    ):
        query(request)
        await run_in_threadpool(
            preflight, request, tenant_id, application_project_id, workspace_id, write=True
        )
        value = await body(request, "WorkspaceRevisionCreate", limit=MANIFEST_BYTES)
        return await run_in_threadpool(
            metadata_command,
            request,
            tenant_id,
            application_project_id,
            workspace_id,
            value,
            publish=True,
        )

    @app.get(base + "/revisions/{revision_id}", operation_id="get_workspace_revision")
    def revision(
        request: Request,
        tenant_id: str,
        application_project_id: str,
        workspace_id: str,
        revision_id: str,
    ):
        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            store = UploadStore(db, domain, session, application_project_id, workspace_id)
            store.authorize("project.workspaces.read")
            store.workspace()
            if runtime is None:
                fail(503)
            return output("WorkspaceRevision", store.revision(revision_id))

    @app.get(base + "/files", operation_id="list_workspace_files")
    def files(request: Request, tenant_id: str, application_project_id: str, workspace_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            visible,
        ):
            store = UploadStore(db, domain, session, application_project_id, workspace_id)
            store.authorize("project.workspaces.read")
            head = store.workspace()
            if runtime is None:
                fail(503)
            page = FilePage(
                request, domain.secret, session, visible, workspace_id, head["head_revision_id"]
            )
            return output("WorkspaceFilePage", page.response(store.files(page.revision)))

    @app.put(base + "/uploads/{id}/content", operation_id="upload_workspace_content")
    async def content(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str, id: str
    ):
        query(request)
        await run_in_threadpool(
            preflight, request, tenant_id, application_project_id, workspace_id, write=True
        )
        return admitted_response(
            await runtime.upload(request, tenant_id, application_project_id, workspace_id, id)
        )

    @app.post(base + "/uploads/{id}/complete", operation_id="complete_workspace_upload")
    async def complete(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str, id: str
    ):
        query(request)
        await run_in_threadpool(
            preflight, request, tenant_id, application_project_id, workspace_id, write=True
        )
        value = await body(request, "UploadComplete")
        return admitted_response(
            await runtime.complete(
                request, tenant_id, application_project_id, workspace_id, id, value
            )
        )

    @app.get(base + "/files/{id}/content", operation_id="get_workspace_file_content")
    async def download(
        request: Request, tenant_id: str, application_project_id: str, workspace_id: str, id: str
    ):
        query(request)
        await run_in_threadpool(preflight, request, tenant_id, application_project_id, workspace_id)
        return await runtime.download(request, tenant_id, application_project_id, workspace_id, id)
