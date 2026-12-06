"""Owner-scoped staging routes; secret ingress never enters generic replay."""

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from ai_support.model_connections.catalog_commands import ModelCatalogCommands
from ai_support.model_connections.catalog_routes import install_routes as install_catalog_routes
from ai_support.model_connections.credential_custody import CustodyRejected, CustodyUncertain
from ai_support.model_connections.credentials import ModelCredentialCommands, location


def install_routes(
    app,
    domain,
    *,
    approvals,
    catalog_approvals,
    custody,
    body,
    query,
    output,
    admitted_response,
    origin,
):
    commands = ModelCredentialCommands(domain, approvals, custody, origin)
    catalog_commands = ModelCatalogCommands(commands, catalog_approvals)
    install_catalog_routes(
        app,
        catalog_commands,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
    )
    tenant_base = "/v1/tenants/{tenant_id}/model-connections"
    project_base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections"

    async def stage(request, tenant, project, identity):
        query(request)
        capture = await run_in_threadpool(commands.preflight, request, tenant, project, identity)
        value = await body(request, "ProjectModelCredentialSubmission")
        material = None
        try:
            operation = await run_in_threadpool(
                commands.admit, request, tenant, project, identity, capture, value
            )
            material = value.pop("secret_value")
            permit = await run_in_threadpool(
                commands.dispatch, request, tenant, project, operation["operation_id"]
            )
            command = {field: value[field] for field in ("expected_revision", "candidate_digest")}
            rejected = False
            result = None
            if permit is not None:
                try:
                    async with custody.observe(permit, material) as observed:
                        result = await run_in_threadpool(
                            commands.settle,
                            request,
                            tenant,
                            project,
                            operation["operation_id"],
                            command,
                            observed=observed,
                            finish=True,
                            ingress=True,
                        )
                except CustodyRejected:
                    rejected = True
                except CustodyUncertain:
                    pass
            if result is None:
                result = await run_in_threadpool(
                    commands.settle,
                    request,
                    tenant,
                    project,
                    operation["operation_id"],
                    command,
                    rejected=rejected,
                    finish=True,
                    ingress=True,
                )
            response = output("ModelConnectionOperation", result)
            response.status_code = 202
            response.headers["Location"] = location(tenant, project, operation["operation_id"])
            response.headers["Idempotency-Key-Expires-At"] = operation["eligible_until"].isoformat()
            response.headers["Retry-After"] = "2"
            return response
        finally:
            value.pop("secret_value", None)
            material = None

    async def reconcile(request, tenant, project, identity):
        query(request)
        await run_in_threadpool(commands.reconcile_preflight, request, tenant, project, identity)
        value = await body(request, "ModelConnectionCommand")
        first = await run_in_threadpool(commands.settle, request, tenant, project, identity, value)
        if not isinstance(first, dict):
            return admitted_response(first)
        try:
            async with custody.observe(first) as observed:
                result = await run_in_threadpool(
                    commands.settle,
                    request,
                    tenant,
                    project,
                    identity,
                    value,
                    observed=observed,
                    finish=True,
                )
        except CustodyUncertain:
            result = await run_in_threadpool(
                commands.settle, request, tenant, project, identity, value, finish=True
            )
        return admitted_response(result)

    def get(request, tenant, project, identity, key=None):
        query(request)
        result, target = (
            commands.get(request, tenant, project, identity)
            if key is None
            else commands.lookup(request, tenant, project, identity, key)
        )
        response = output("ModelConnectionOperation", result)
        response.headers["Location"] = target
        return response

    @app.post(tenant_base + "/{id}/credentials", operation_id="credentials_tenant_model_connection")
    async def tenant_stage(request: Request, tenant_id: str, id: str):
        return await stage(request, tenant_id, None, id)

    @app.post(
        project_base + "/{id}/credentials", operation_id="credentials_project_model_connection"
    )
    async def project_stage(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await stage(request, tenant_id, application_project_id, id)

    @app.get(tenant_base + "/operations/{id}", operation_id="get_tenant_model_connection_operation")
    def tenant_get(request: Request, tenant_id: str, id: str):
        return get(request, tenant_id, None, id)

    @app.get(
        project_base + "/operations/{id}", operation_id="get_project_model_connection_operation"
    )
    def project_get(request: Request, tenant_id: str, application_project_id: str, id: str):
        from ai_support.domain import fail
        from ai_support.model_connections.disablement import authorize_operation
        from ai_support.model_connections.service import ModelConnections, validate_identity

        query(request)
        validate_identity(id)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _,
        ):
            disabled = db.execute(
                "SELECT record FROM aep.project_model_connection_disablements WHERE tenant_id=%s "
                "AND application_project_id=%s AND operation_id=%s AND principal_id=%s",
                (tenant_id, application_project_id, id, session["principal_id"]),
            ).fetchone()
            credential = db.execute(
                "SELECT 1 FROM aep.model_credentials WHERE tenant_id=%s AND owner_key=%s "
                "AND operation_id=%s AND principal_id=%s",
                (tenant_id, application_project_id, id, session["principal_id"]),
            ).fetchone()
            catalog = db.execute(
                "SELECT 1 FROM aep.model_catalog_checks WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s AND principal_id=%s",
                (tenant_id, application_project_id, id, session["principal_id"]),
            ).fetchone()
            if sum(row is not None for row in (disabled, credential, catalog)) > 1:
                fail(503)
            if disabled:
                service = ModelConnections(db, domain, session, application_project_id)
                authorize_operation(service, request, disabled[0])
                response = output("ModelConnectionOperation", disabled[0])
                response.headers["Location"] = location(tenant_id, application_project_id, id)
                return response
            if not credential and not catalog:
                fail(404)
        if catalog:
            record, target = catalog_commands.get(request, tenant_id, application_project_id, id)
            response = output("ModelConnectionOperation", record)
            response.headers["Location"] = target
            return response
        return get(request, tenant_id, application_project_id, id)

    @app.get(
        tenant_base + "/{id}/credentials/operations/{operation_key}",
        operation_id="get_tenant_model_credential_operation",
    )
    def tenant_lookup(request: Request, tenant_id: str, id: str, operation_key: str):
        return get(request, tenant_id, None, id, operation_key)

    @app.get(
        project_base + "/{id}/credentials/operations/{operation_key}",
        operation_id="get_project_model_credential_operation",
    )
    def project_lookup(
        request: Request, tenant_id: str, application_project_id: str, id: str, operation_key: str
    ):
        return get(request, tenant_id, application_project_id, id, operation_key)

    @app.post(
        tenant_base + "/operations/{id}/reconcile",
        operation_id="reconcile_tenant_model_connection_operation",
    )
    async def tenant_reconcile(request: Request, tenant_id: str, id: str):
        return await reconcile(request, tenant_id, None, id)

    @app.post(
        project_base + "/operations/{id}/reconcile",
        operation_id="reconcile_project_model_connection_operation",
    )
    async def project_reconcile(
        request: Request, tenant_id: str, application_project_id: str, id: str
    ):
        return await reconcile(request, tenant_id, application_project_id, id)
