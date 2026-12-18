"""Thin public FastAPI boundary for the authenticated foundation slice."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict, StrictBytes, StrictInt, StrictStr
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, Response

from ai_support._protected_key import check_cancelled
from ai_support.access.routes import install_routes
from ai_support.administration_operations import (
    install_routes as install_administration_operation_routes,
)
from ai_support.agent_profiles import install_routes as install_profile_routes
from ai_support.agents.duty_assignment_routes import (
    install_routes as install_duty_assignment_routes,
)
from ai_support.agents.duty_policy import load_duty_policy
from ai_support.agents.duty_policy_routes import install_routes as install_duty_policy_routes
from ai_support.agents.service import install_routes as install_agent_routes
from ai_support.agents.specialist_contracts import SpecialistContracts
from ai_support.agents.tool_setup import install_routes as install_agent_tool_setup_routes
from ai_support.agents.validation import load_validation_candidate
from ai_support.artifact_destinations.service import (
    install_routes as install_artifact_destination_routes,
)
from ai_support.auth import Authentication
from ai_support.authoring_options import install_routes as install_authoring_routes
from ai_support.authoring_options import load_startup_options
from ai_support.cases.contracts import load_case_intake_settings
from ai_support.cases.service import install_routes as install_case_routes
from ai_support.cloud_workspaces.lifecycle import (
    install_routes as install_workspace_lifecycle_routes,
)
from ai_support.cloud_workspaces.service import install_routes as install_workspace_routes
from ai_support.cloud_workspaces.specification_assessments import (
    install_routes as install_readiness_routes,
)
from ai_support.cloud_workspaces.specifications import (
    install_routes as install_specification_routes,
)
from ai_support.cloud_workspaces.upload_api import install_routes as install_upload_routes
from ai_support.cloud_workspaces.upload_runtime import configure as configure_uploads
from ai_support.contracts import ContractRegistry, strict_json
from ai_support.credential_connections.service import install_routes as install_connection_routes
from ai_support.db.pool import DomainPool
from ai_support.domain import COOKIE, Domain, fail
from ai_support.federation_drafts.activation import FederationActivation
from ai_support.federation_drafts.activation import (
    install_routes as install_federation_activation_routes,
)
from ai_support.federation_drafts.credential_custody import FederationCredentialCustody
from ai_support.federation_drafts.credentials import install_routes as install_credential_routes
from ai_support.federation_drafts.disablement import FederationDisablement
from ai_support.federation_drafts.disablement import (
    install_routes as install_federation_disablement_routes,
)
from ai_support.federation_drafts.policy import approved_profiles
from ai_support.federation_drafts.service import install_routes as install_federation_routes
from ai_support.federation_drafts.testing import FederationTesting
from ai_support.federation_drafts.testing import install_routes as install_federation_test_routes
from ai_support.integration_identities.service import install_routes as install_integration_routes
from ai_support.login_credentials import KubernetesCredentialResolver, KubernetesRuntime
from ai_support.login_freshness import load_recovery_generation
from ai_support.model_configurations.policy import load_approvals
from ai_support.model_configurations.qualification_relay import QualificationRelay
from ai_support.model_configurations.service import (
    install_routes as install_model_configuration_routes,
)
from ai_support.model_connections.catalog_policy import load_catalog_approvals
from ai_support.model_connections.credential_custody import ModelCredentialCustody
from ai_support.model_connections.credential_policy import (
    load_approvals as load_model_credential_approvals,
)
from ai_support.model_connections.credential_routes import (
    install_routes as install_model_credential_routes,
)
from ai_support.model_connections.service import install_routes as install_model_routes
from ai_support.model_defaults import install_routes as install_model_default_routes
from ai_support.native_profiles.service import install_routes as install_native_profile_routes
from ai_support.pagination import Page
from ai_support.project_lifecycle import suspend_project
from ai_support.repositories.service import install_routes as install_repository_routes
from ai_support.security import IssuerHTTP, digest
from ai_support.task_permissions.service import TaskPermissions

BODY_TIMEOUT_SECONDS = 10


class ModelQualificationRelaySettings(BaseModel):
    """Protected client transport settings; no control database credential."""

    model_config = ConfigDict(extra="forbid", strict=True)
    origin: StrictStr
    certificate_file: StrictStr
    key_file: StrictStr
    ca_file: StrictStr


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
    human_access: dict[str, object] | None = None
    deployment_profile: dict[str, object] | None = None
    agent_validation_candidate: dict[str, object] | None = None
    environment_id: StrictStr | None = None
    case_intake: dict[str, object] | None = None
    model_configuration_approvals: dict[str, object] | None = None
    model_qualification_relay: ModelQualificationRelaySettings | None = None
    model_credential_approvals: dict[str, object] | None = None
    model_catalog_approvals: dict[str, object] | None = None
    workspace_upload_profile: StrictStr | None = None
    workspace_object_store: dict[str, object] | None = None
    workspace_scanner: dict[str, object] | None = None
    workspace_storage_quota_bytes: StrictInt | None = None
    extension_quarantine: dict[str, object] | None = None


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


def admitted_response(result):
    status, value, location, expires = result
    # jsonb does not preserve object insertion order. Use the same compact
    # representation for both the initial result and the retained receipt.
    return Response(
        json.dumps(
            value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
        ),
        media_type="application/json",
        status_code=status,
        headers={
            "Location": location,
            "Idempotency-Key-Expires-At": expires.isoformat(),
            "Retry-After": "2",
        },
    )


def create_app(settings, *, cancel_event: threading.Event, oidc_http=None, resolve_host=None):
    check_cancelled(cancel_event)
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
    agent_validation = load_validation_candidate(
        config.agent_validation_candidate,
        config.deployment_profile,
        environment_id=config.environment_id,
        release_id=config.deployment_id,
        public_origin=config.public_origin,
        cancel_event=cancel_event,
    )
    check_cancelled(cancel_event)
    federation_profiles = approved_profiles(config.human_access, registry)
    authoring_options = load_startup_options(
        config.deployment_profile,
        registry,
        public_origin=config.public_origin,
        release_id=config.deployment_id,
    )
    model_approvals = load_approvals(
        config.model_configuration_approvals, config.deployment_profile, registry
    )
    model_credential_approvals = load_model_credential_approvals(
        config.model_credential_approvals, config.deployment_profile, registry
    )
    model_catalog_approvals = load_catalog_approvals(
        config.model_catalog_approvals,
        config.deployment_profile,
        registry,
        model_credential_approvals,
    )
    case_settings = load_case_intake_settings(
        config.case_intake, config.deployment_profile, config.environment_id
    )
    qualification_relay = (
        None
        if config.model_qualification_relay is None
        else QualificationRelay(**config.model_qualification_relay.model_dump())
    )
    identity = {
        "release_id": config.deployment_id,
        "mandatory_duty_policy_sha256": load_duty_policy().canonical_sha256,
        "api_schema_digest": hashlib.sha256((contracts / "openapi.json").read_bytes()).hexdigest(),
        "runtime_event_schema_digest": hashlib.sha256(
            (contracts / "schemas/domain.schema.json").read_bytes()
        ).hexdigest(),
        "ui_contract_digest": hashlib.sha256(
            (contracts / "behavior/web-ui.md").read_bytes()
        ).hexdigest(),
    }
    recovery = load_recovery_generation(Path(config.recovery_generation_file))
    check_cancelled(cancel_event)
    credentials = KubernetesCredentialResolver(KubernetesRuntime(**config.kubernetes_runtime))
    pool = DomainPool(config.database_binding, config.database_urls["application_db"])
    domain = Domain(pool, registry, config.session_secret, identity, recovery)
    uploads = configure_uploads(
        config.workspace_upload_profile,
        config.workspace_object_store,
        config.workspace_scanner,
        config.workspace_storage_quota_bytes,
        domain,
        config.public_origin,
    )
    task_permissions = TaskPermissions(domain)
    from ai_support.extensions.installation_runtime import ExtensionInstallations
    from ai_support.extensions.installation_runtime import (
        install_routes as install_extension_installations,
    )
    from ai_support.extensions.upload_runtime import configure as configure_extensions
    from ai_support.extensions.upload_runtime import install_routes as install_extension_uploads

    extension_uploads = configure_extensions(
        config.extension_quarantine, domain, config.public_origin
    )
    extension_installations = ExtensionInstallations(
        domain, config.public_origin, extension_uploads
    )
    issuer = IssuerHTTP(oidc_http, resolve_host)
    authentication = Authentication(domain, issuer, credentials, config.public_origin)
    federation_testing = FederationTesting(
        domain,
        authentication,
        federation_profiles,
        FederationCredentialCustody(credentials),
        config.public_origin,
    )
    authentication.federation_testing = federation_testing
    federation_activation = FederationActivation(federation_testing)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            check_cancelled(cancel_event)
            pool.open()
            check_cancelled(cancel_event)
            yield
        finally:
            cancel_event.set()
            if uploads is not None:
                await run_in_threadpool(uploads.close)
            if extension_uploads is not None:
                quiet = await run_in_threadpool(extension_uploads.close)
                if not await run_in_threadpool(extension_installations.close, quiescent=quiet):
                    logging.getLogger(__name__).warning(
                        "Extension validation shutdown retains unresolved claims"
                    )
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
    agent_catalog = SpecialistContracts()
    install_profile_routes(app, domain, registry, agent_catalog)
    install_authoring_routes(app, domain, registry, authoring_options)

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

    async def body(request, definition, *, limit=1024 * 1024):
        if (
            request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            fail(415)
        data = bytearray()
        try:
            async with asyncio.timeout(BODY_TIMEOUT_SECONDS):
                async for chunk in request.stream():
                    if len(data) + len(chunk) > limit:
                        fail(413)
                    data.extend(chunk)
        except (TimeoutError, ClientDisconnect):
            raise HTTPException(400) from None
        try:
            value = strict_json(bytes(data), max_bytes=limit)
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
        return JSONResponse(value, headers={"X-Request-ID": secrets.token_hex(16)})

    install_duty_assignment_routes(
        app,
        domain,
        body=body,
        query=query,
        admitted_response=admitted_response,
        origin=config.public_origin,
        cancel_event=cancel_event,
    )
    install_duty_policy_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
        cancel_event=cancel_event,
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
        with domain.session(request, session_write=True) as (db, session, _visible):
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
        response = Response(status_code=303, headers={"Location": "/"})
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return response

    @app.get("/v1/session", operation_id="get_session_bootstrap")
    def session_view(request: Request):
        query(request, ("application_project_id",))
        project = request.query_params.get("application_project_id")
        if project is not None and re.fullmatch(r"[A-Za-z0-9_-]{1,512}", project) is None:
            fail(400)
        with domain.session(request, project) as (_db, session, _visible):
            return output("SessionView", session)

    @app.get("/v1/tenants/{tenant_id}/projects", operation_id="list_access_projects")
    def list_projects(request: Request, tenant_id: str):
        with domain.session(request, tenant=tenant_id) as (db, session, _visible):
            _, permissions = domain.assigned_permissions(
                db, tenant_id, session["principal_id"], active=session["access_state"] == "active"
            )
            visible = {
                project for project, grants in permissions.items() if "project.view" in grants
            }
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

    def create_project_transaction(request, tenant_id, value):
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

    @app.post("/v1/tenants/{tenant_id}/projects", operation_id="create_access_project")
    async def create_project(request: Request, tenant_id: str):
        query(request)
        value = await body(request, "AccessProjectCreate")
        return await run_in_threadpool(create_project_transaction, request, tenant_id, value)

    @app.get(
        "/v1/tenants/{tenant_id}/projects/{application_project_id}",
        operation_id="get_access_project",
    )
    def get_project(request: Request, tenant_id: str, application_project_id: str):
        query(request)
        with domain.session(request, application_project_id, tenant_id) as (db, session, _visible):
            if (
                "tenant.projects.manage" not in session["governance_permissions"]
                and "project.view" not in session["project_permissions"]["permissions"]
            ):
                fail(403)
            row = db.execute(
                "SELECT record FROM aep.access_projects WHERE application_project_id=%s",
                (application_project_id,),
            ).fetchone()
            if row is None:
                fail(404)
            return output("AccessProject", row[0])

    def lifecycle_transaction(request, tenant, project, value):
        with domain.session(request, project, tenant, authorization_write=True) as (
            db,
            session,
            _visible,
        ):
            permission = (
                "tenant.projects.manage"
                if "tenant.projects.manage" in session["governance_permissions"]
                else "project.lifecycle.manage"
            )
            key = domain.mutation(request, session, permission, config.public_origin)
            if any(
                type(value[name]) is not int
                for name in ("expected_revision", "expected_authorization_revision")
            ):
                fail(422)
            if value["operation"] != "suspend":
                fail(503)
            result = domain.admitted(
                db,
                session,
                key,
                "change_project_lifecycle",
                request.url.path,
                value,
                lambda request_digest: suspend_project(
                    db, domain, session, project, value, request_digest
                ),
            )
        return admitted_response(result)

    @app.post(
        "/v1/tenants/{tenant_id}/projects/{application_project_id}/lifecycle",
        operation_id="change_project_lifecycle",
    )
    async def lifecycle(request: Request, tenant_id: str, application_project_id: str):
        query(request)
        value = await body(request, "AccessProjectLifecycleCommand")
        return await run_in_threadpool(
            lifecycle_transaction, request, tenant_id, application_project_id, value
        )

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
            project_permissions = session["project_permissions"]
            can_view = "tenant.projects.manage" in session["governance_permissions"] or (
                project_permissions is not None
                and "project.view" in project_permissions["permissions"]
            )
            if row is None or not can_view:
                fail(404)
            return output("ProjectProvisioningReceipt", row[0])

    @app.get("/v1/agent-tasks/{id}/permissions", operation_id="get_task_permissions")
    def get_task_permissions(request: Request, id: str):
        query(request)
        with domain.session(request, resource=("task", id)) as (db, session, _visible):
            return output("TaskPermissionReview", task_permissions.view(db, session, id))

    def decide_permission_transaction(request, id, value):
        with domain.session(request, resource=("approval", id)) as (db, session, _visible):
            result = task_permissions.admit(db, session, request, id, value, config.public_origin)
        return admitted_response(result)

    async def decide_permission(request, id, definition):
        query(request)
        value = await body(request, definition)
        return await run_in_threadpool(decide_permission_transaction, request, id, value)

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
            row = db.execute(
                "SELECT record->>'kind' FROM aep.commands WHERE tenant_id=%s "
                "AND application_project_id=%s AND command_id=%s",
                (
                    session["tenant_id"],
                    session["project_permissions"]["application_project_id"],
                    id,
                ),
            ).fetchone()
            if row is None:
                fail(404)
            if row[0] in {"create", "message", "cancel"}:
                return output("CommandReceipt", case_service.receipt(db, session, id))
            if row[0] == "approval":
                return output("CommandReceipt", task_permissions.receipt(db, session, id))
            fail(404)

    case_service = install_case_routes(
        app,
        domain,
        case_settings,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )

    install_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )

    install_workspace_lifecycle_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_workspace_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_specification_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_readiness_routes(
        app,
        domain,
        uploads,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_upload_routes(
        app,
        domain,
        uploads,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_extension_uploads(
        app, domain, extension_uploads, output=output, origin=config.public_origin
    )
    install_extension_installations(
        app,
        domain,
        extension_installations,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
    )
    install_federation_routes(
        app,
        domain,
        profiles=federation_profiles,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
        testing=federation_testing,
        activation=federation_activation,
    )
    install_federation_test_routes(
        app, federation_testing, body=body, query=query, admitted_response=admitted_response
    )
    install_federation_activation_routes(
        app, federation_activation, body=body, query=query, admitted_response=admitted_response
    )
    install_federation_disablement_routes(
        app,
        FederationDisablement(federation_activation),
        body=body,
        query=query,
        admitted_response=admitted_response,
    )
    install_credential_routes(
        app,
        domain,
        profiles=federation_profiles,
        custody=FederationCredentialCustody(credentials),
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_agent_routes(
        app,
        domain,
        catalog=agent_catalog,
        cancel_event=cancel_event,
        validation_candidate=agent_validation,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_agent_tool_setup_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_model_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_model_credential_routes(
        app,
        domain,
        approvals=model_credential_approvals,
        catalog_approvals=model_catalog_approvals,
        custody=ModelCredentialCustody(credentials),
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )

    install_model_configuration_routes(
        app,
        domain,
        model_approvals,
        qualification_relay=qualification_relay,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )

    install_model_default_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )

    install_integration_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )

    install_connection_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )

    install_native_profile_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_repository_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )
    install_artifact_destination_routes(
        app,
        domain,
        body=body,
        query=query,
        output=output,
        admitted_response=admitted_response,
        origin=config.public_origin,
    )

    install_administration_operation_routes(app, domain, query=query, output=output)

    @app.api_route("/v1/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unavailable(request: Request, path: str):
        parts = path.split("/")
        if len(parts) >= 5 and parts[0] == "tenants" and parts[2] == "projects":
            access_path = parts[4] == "access"
            with domain.session(
                request, parts[3], parts[1], content=not access_path, activity=False
            ):
                fail(404 if access_path else 503)
        with domain.session(request, activity=False):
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

    # FastAPI documents replacing this instance method to customize its schema.
    app.openapi = openapi  # type: ignore[method-assign]
    return app


if __name__ == "__main__":
    from ai_support.api_startup import main

    raise SystemExit(main())
