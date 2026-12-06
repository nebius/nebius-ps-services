"""Explicit catalog admission and original-key metadata recovery; no network effects."""

from fastapi import Request
from starlette.concurrency import run_in_threadpool


def install_routes(app, commands, *, body, query, output, admitted_response):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections/{id}/credentials/catalog-checks"

    @app.post(base, operation_id="check_project_model_catalog")
    async def admit(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        await run_in_threadpool(commands.preflight, request, tenant_id, application_project_id)
        value = await body(request, "ProjectModelCatalogCheck")
        result = await run_in_threadpool(
            commands.admit, request, tenant_id, application_project_id, id, value
        )
        response = admitted_response(result)
        response.headers["Retry-After"] = "2"
        return response

    @app.get(base + "/{operation_key}", operation_id="get_project_model_catalog_operation")
    def lookup(
        request: Request, tenant_id: str, application_project_id: str, id: str, operation_key: str
    ):
        query(request)
        record, location = commands.lookup(
            request, tenant_id, application_project_id, id, operation_key
        )
        response = output("ModelConnectionOperation", record)
        response.headers["Location"] = location
        return response
