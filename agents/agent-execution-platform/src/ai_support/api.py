"""Thin public FastAPI boundary for the authenticated foundation slice."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import json
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, StrictBytes, StrictStr
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, Response

from ai_support.access.routes import install_routes
from ai_support.auth import Authentication
from ai_support.contracts import ContractRegistry, strict_json
from ai_support.db.pool import DomainPool
from ai_support.domain import COOKIE, Domain, fail
from ai_support.login_credentials import KubernetesCredentialResolver, KubernetesRuntime
from ai_support.login_freshness import load_recovery_generation
from ai_support.pagination import Page
from ai_support.security import IssuerHTTP, digest
from ai_support.task_permissions.service import TaskPermissions

BODY_TIMEOUT_SECONDS = 10


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    deployment_id: StrictStr
    public_origin: StrictStr
    contracts_dir: StrictStr
    database_urls: dict[str, str]
    database_binding: dict
    session_secret: StrictBytes
    kubernetes_runtime: dict[str, StrictStr]
    recovery_generation_file: StrictStr


def problem(status, *, contract_mismatch=False):
    codes = {
        400: "invalid_input",
        401: "unauthenticated",
        403: "forbidden",
        404: "not_found",
        405: "method_not_allowed",
        406: "not_acceptable",
        409: "conflict",
        410: "expired",
        413: "payload_too_large",
        415: "unsupported_media_type",
        422: "invalid_input",
        429: "rate_limited",
        500: "internal_error",
        503: "dependency_unavailable",
    }
    code = (
        "contract_mismatch"
        if status == 409 and contract_mismatch
        else codes.get(status, "internal_error")
    )
    value = {
        "type": "urn:agent-execution-platform:problem:" + code,
        "title": code.replace("_", " ").capitalize(),
        "status": status,
        "code": code,
        "correlation_id": secrets.token_hex(16),
    }
    headers = {"Cache-Control": "no-store"}
    if status == 401:
        headers["WWW-Authenticate"] = 'Session realm="aep"'
    return JSONResponse(
        value, status_code=status, headers=headers, media_type="application/problem+json"
    )


def create_app(settings, *, oidc_http=None, resolve_host=None):
    config = Settings.model_validate(settings)
    origin = urlsplit(config.public_origin)
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username
        or origin.password
        or origin.path
        or origin.query
        or origin.fragment
        or len(config.session_secret) != 32
    ):
        raise ValueError("Invalid protected runtime settings")
    if (
        set(config.database_urls) != {"application_db"}
        or config.database_binding.get("database_name") != "application_db"
    ):
        raise ValueError("The API accepts only its application-domain runtime credential")
    contracts = Path(config.contracts_dir)
    registry = ContractRegistry(contracts)
    identity = {
        "release_id": config.deployment_id,
        "api_schema_digest": hashlib.sha256((contracts / "openapi.json").read_bytes()).hexdigest(),
        "runtime_event_schema_digest": hashlib.sha256(
            (contracts / "schemas/domain.schema.json").read_bytes()
        ).hexdigest(),
        "ui_contract_digest": hashlib.sha256(
            (contracts / "behavior/web-ui.md").read_bytes()
        ).hexdigest(),
    }
    recovery = load_recovery_generation(Path(config.recovery_generation_file))
    credentials = KubernetesCredentialResolver(KubernetesRuntime(**config.kubernetes_runtime))
    pool = DomainPool(config.database_binding, config.database_urls["application_db"])
    domain = Domain(pool, registry, config.session_secret, identity, recovery)
    task_permissions = TaskPermissions(domain)
    issuer = IssuerHTTP(oidc_http, resolve_host)
    authentication = Authentication(domain, issuer, credentials, config.public_origin)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            pool.open()
            yield
        finally:
            await authentication.jwks_cache.close()
            await credentials.close()
            pending = issuer.close()
            if pending:
                logging.getLogger(__name__).warning(
                    "Issuer shutdown retains %d running DNS jobs; threads cannot be cancelled",
                    pending,
                )
            pool.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def public_boundary(request: Request, call_next):
        if request.headers.get("host") != origin.netloc or request.url.scheme != "https":
            return problem(400)
        if (
            len(request.url.query) > 4096
            or sum(len(k) + len(v) for k, v in request.headers.items()) > 16384
        ):
            return problem(413)
        if not (request.url.path.startswith("/auth/") or request.url.path.startswith("/v1/")):
            return problem(404)
        try:
            response = await call_next(request)
        except Exception:
            return problem(500)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request, exc):
        result = problem(exc.status_code, contract_mismatch=exc.detail == "contract_mismatch")
        if exc.headers:
            result.headers.update(exc.headers)
        return result

    @app.exception_handler(RequestValidationError)
    async def input_error(_request, _exc):
        return problem(422)

    @app.exception_handler(ValueError)
    async def invalid(_request, _exc):
        return problem(400)

    @app.exception_handler(httpx.HTTPError)
    async def dependency(_request, _exc):
        return problem(503)

    async def body(request, definition):
        if (
            request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            fail(415)
        data = bytearray()
        try:
            async with asyncio.timeout(BODY_TIMEOUT_SECONDS):
                async for chunk in request.stream():
                    if len(data) + len(chunk) > 1024 * 1024:
                        fail(413)
                    data.extend(chunk)
        except (TimeoutError, ClientDisconnect):
            raise HTTPException(400) from None
        try:
            value = strict_json(bytes(data))
        except (ValueError, UnicodeError, RecursionError):
            raise HTTPException(400) from None
        try:
            return registry.validate(definition, value)
        except ValueError:
            raise HTTPException(422) from None

    def query(request, allowed=()):
        if set(request.query_params) - set(allowed) or any(
            len(request.query_params.getlist(k)) != 1 for k in request.query_params
        ):
            fail(400)

    def output(definition, value):
        registry.validate(definition, value)
        return JSONResponse(value)

    def admitted_response(result):
        status, value, location, expires = result
        return JSONResponse(
            value,
            status_code=status,
            headers={
                "Location": location,
                "Idempotency-Key-Expires-At": expires.isoformat(),
                "Retry-After": "2",
            },
        )

    @app.get("/auth/tenant-connections", operation_id="get_login_connections")
    def connections(request: Request):
        query(request, ("tenant",))
        return output(
            "LoginConnectionOptions", authentication.lookup(request.query_params.get("tenant", ""))
        )

    @app.get("/auth/login", operation_id="auth_login")
    async def login(request: Request):
        query(request, ("tenant", "connection_id", "purpose"))
        return await authentication.login(request)

    @app.get("/auth/callback/{connection_id}", operation_id="auth_callback")
    async def callback(request: Request, connection_id: str):
        return await authentication.callback(request, connection_id)

    @app.post("/auth/logout", operation_id="auth_logout")
    def logout(request: Request):
        query(request)
        with domain.session(request) as (db, session, _visible):
            if request.headers.get("origin") != config.public_origin or not hmac.compare_digest(
                request.headers.get("x-csrf-token", ""), session["csrf_token"]
            ):
                fail(403)
            domain.contract_identity(request)
            db.execute(
                "UPDATE aep.sessions SET revoked=true, authentication_metadata="
                "jsonb_set(authentication_metadata, '{sensitive_authentication_proof}', 'null'::jsonb) "
                "WHERE session_hash=%s",
                (digest(request.cookies.get(COOKIE, "")),),
            )
        response = Response(status_code=204)
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return response

    @app.get("/v1/session", operation_id="get_session_bootstrap")
    def session_view(request: Request):
        query(request, ("application_project_id",))
        with domain.session(request, request.query_params.get("application_project_id")) as (
            _db,
            session,
            _visible,
        ):
            return output("SessionView", session)

    @app.get("/v1/tenants/{tenant_id}/projects", operation_id="list_access_projects")
    def list_projects(request: Request, tenant_id: str):
        with domain.session(request, tenant=tenant_id) as (db, session, visible):
            page = Page(request, domain.secret, session, visible, "projects")
            rows = db.execute(
                "SELECT sha256(convert_to(application_project_id,'UTF8')) AS page_key,record "
                "FROM aep.access_projects WHERE tenant_id=%s "
                "AND (%s OR application_project_id=ANY(%s::text[])) "
                "AND sha256(convert_to(application_project_id,'UTF8'))>%s "
                "ORDER BY page_key LIMIT %s",
                (
                    tenant_id,
                    "tenant.projects.manage" in session["governance_permissions"],
                    sorted(visible),
                    page.after,
                    page.limit + 1,
                ),
            ).fetchall()
            return output("AccessProjectPage", page.response(rows))

    @app.post("/v1/tenants/{tenant_id}/projects", operation_id="create_access_project")
    async def create_project(request: Request, tenant_id: str):
        query(request)
        value = await body(request, "AccessProjectCreate")
        with domain.session(request, tenant=tenant_id, authorization_write=True) as (
            db,
            session,
            _visible,
        ):
            key = domain.mutation(request, session, "tenant.projects.create", config.public_origin)
            result = domain.admitted(
                db,
                session,
                key,
                "create_access_project",
                request.url.path,
                value,
                lambda request_digest: domain.create_project(db, session, value, request_digest),
            )
        return admitted_response(result)

    @app.get(
        "/v1/tenants/{tenant_id}/projects/{application_project_id}",
        operation_id="get_access_project",
    )
    def get_project(request: Request, tenant_id: str, application_project_id: str):
        query(request)
        with domain.session(request, application_project_id, tenant_id) as (db, _session, _visible):
            row = db.execute(
                "SELECT record FROM aep.access_projects WHERE application_project_id=%s",
                (application_project_id,),
            ).fetchone()
            if row is None:
                fail(404)
            return output("AccessProject", row[0])

    @app.get(
        "/v1/tenants/{tenant_id}/projects/{application_project_id}/provisioning/{id}",
        operation_id="get_project_provisioning_receipt",
    )
    def receipt(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        with domain.session(request, application_project_id, tenant_id) as (db, session, _visible):
            row = db.execute(
                "SELECT record FROM aep.project_provisioning_receipts WHERE application_project_id=%s AND receipt_id=%s",
                (application_project_id, id),
            ).fetchone()
            if (
                row is None
                or row[0]["requester_id"] != session["principal_id"]
                or "tenant.projects.create" not in session["governance_permissions"]
            ):
                fail(404)
            return output("ProjectProvisioningReceipt", row[0])

    def model_permission(session, permission):
        if permission not in session["project_permissions"]["permissions"]:
            fail(403)

    model_base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/model-connections"

    @app.get(model_base, operation_id="list_project_model_connections")
    def list_models(request: Request, tenant_id: str, application_project_id: str):
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            visible,
        ):
            model_permission(session, "project.models.read")
            page = Page(
                request,
                domain.secret,
                session,
                visible,
                "model-connections",
                application_project_id,
            )
            rows = db.execute(
                "SELECT sha256(convert_to(connection_id,'UTF8')) AS page_key,record "
                "FROM aep.model_connections WHERE tenant_id=%s AND application_project_id=%s "
                "AND sha256(convert_to(connection_id,'UTF8'))>%s ORDER BY page_key LIMIT %s",
                (tenant_id, application_project_id, page.after, page.limit + 1),
            ).fetchall()
            return output("ModelConnectionPage", page.response(rows))

    @app.get(model_base + "/{id}", operation_id="get_project_model_connection")
    def get_model(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _visible,
        ):
            model_permission(session, "project.models.read")
            row = db.execute(
                "SELECT record FROM aep.model_connections WHERE connection_id=%s", (id,)
            ).fetchone()
            if row is None:
                fail(404)
            return output("ModelConnection", row[0])

    @app.post(model_base, operation_id="create_project_model_connection")
    async def create_model(request: Request, tenant_id: str, application_project_id: str):
        query(request)
        value = await body(request, "ModelConnectionCreate")
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _visible,
        ):
            key = domain.mutation(request, session, "project.models.manage", config.public_origin)
            result = domain.admitted(
                db,
                session,
                key,
                "create_project_model_connection",
                request.url.path,
                value,
                lambda _digest: domain.model(
                    db, session, application_project_id, value["settings"]
                ),
            )
        return admitted_response(result)

    @app.post(model_base + "/{id}/revisions", operation_id="revise_project_model_connection")
    async def revise_model(request: Request, tenant_id: str, application_project_id: str, id: str):
        query(request)
        value = await body(request, "ModelConnectionRevision")
        with domain.session(request, application_project_id, tenant_id, content=True) as (
            db,
            session,
            _visible,
        ):
            key = domain.mutation(request, session, "project.models.manage", config.public_origin)

            def produce(_digest):
                row = db.execute(
                    "SELECT record FROM aep.model_connections WHERE connection_id=%s FOR UPDATE",
                    (id,),
                ).fetchone()
                if row is None:
                    fail(404)
                if (
                    row[0]["revision"] != value["expected_revision"]
                    or row[0]["active_revision"] is not None
                ):
                    fail(409)
                return domain.model(db, session, application_project_id, value["settings"], row[0])

            result = domain.admitted(
                db,
                session,
                key,
                "revise_project_model_connection",
                request.url.path,
                value,
                produce,
            )
        return admitted_response(result)

    @app.get("/v1/agent-tasks/{id}/permissions", operation_id="get_task_permissions")
    def get_task_permissions(request: Request, id: str):
        query(request)
        with domain.session(request, resource=("task", id)) as (db, session, _visible):
            return output("TaskPermissionReview", task_permissions.view(db, session, id))

    async def decide_permission(request, id, definition):
        query(request)
        value = await body(request, definition)
        with domain.session(request, resource=("approval", id)) as (db, session, _visible):
            result = task_permissions.admit(db, session, request, id, value, config.public_origin)
        return admitted_response(result)

    @app.post("/v1/approvals/{id}/approve", operation_id="approve_proposal")
    async def approve_proposal(request: Request, id: str):
        return await decide_permission(request, id, "ApprovalApprove")

    @app.post("/v1/approvals/{id}/deny", operation_id="deny_proposal")
    async def deny_proposal(request: Request, id: str):
        return await decide_permission(request, id, "ApprovalDeny")

    @app.get("/v1/commands/{id}", operation_id="get_command_receipt")
    def get_command_receipt(request: Request, id: str):
        query(request)
        with domain.session(request, resource=("command", id)) as (db, session, _visible):
            return output("CommandReceipt", task_permissions.receipt(db, session, id))

    install_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )

    @app.api_route("/v1/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unavailable(request: Request, path: str):
        parts = path.split("/")
        if len(parts) >= 5 and parts[0] == "tenants" and parts[2] == "projects":
            access_path = parts[4] == "access"
            with domain.session(request, parts[3], parts[1], content=not access_path):
                fail(404 if access_path else 503)
        with domain.session(request):
            fail(503)

    source = json.loads((contracts / "openapi.json").read_text())
    implemented = {getattr(route, "operation_id", None) for route in app.routes}

    def openapi():
        result = copy.deepcopy(source)
        for item in result["paths"].values():
            for operation in item.values():
                if isinstance(operation, dict) and "operationId" in operation:
                    operation["x-foundation-implemented"] = operation["operationId"] in implemented
        result["x-source-sha256"] = identity["api_schema_digest"]
        return result

    app.openapi = openapi
    return app
