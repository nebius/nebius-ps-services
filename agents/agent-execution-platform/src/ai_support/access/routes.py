"""The frozen project-access HTTP contract; no tenant-governance mutation path."""

from __future__ import annotations

import re

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from ai_support.access.service import ProjectAccess
from ai_support.domain import fail
from ai_support.pagination import Page


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    base = "/v1/tenants/{tenant_id}/projects/{application_project_id}/access"

    def listing(request, tenant, project, method, definition, group=None):
        with domain.session(request, project, tenant) as (db, session, visible):
            access = ProjectAccess(db, domain, session, project)
            access.require_access()
            page = Page(
                request,
                domain.secret,
                session,
                visible,
                "access:" + method + (":" + group if group is not None else ""),
                project,
            )
            value = (
                getattr(access, method)(page, group)
                if group is not None
                else getattr(access, method)(page)
            )
            return output(definition, value)

    def command_transaction(
        request, tenant, project, operation, response_schema, method, value, resource
    ):
        with domain.session(request, project, tenant, authorization_write=True) as (
            db,
            session,
            _visible,
        ):
            key = domain.mutation(request, session, "project.access.manage", origin)
            access = ProjectAccess(db, domain, session, project)

            def produce(_digest):
                status, record, location = getattr(access, method)(value, resource)
                domain.registry.validate(response_schema, record)
                return status, record, location

            result = domain.admitted(db, session, key, operation, request.url.path, value, produce)
        return admitted_response(result)

    async def command(
        request, tenant, project, operation, definition, response_schema, method, resource=None
    ):
        query(request)
        value = await body(request, definition)
        return await run_in_threadpool(
            command_transaction,
            request,
            tenant,
            project,
            operation,
            response_schema,
            method,
            value,
            resource,
        )

    @app.get(base + "/groups", operation_id="project_list_access_groups")
    def groups(request: Request, tenant_id: str, application_project_id: str):
        return listing(request, tenant_id, application_project_id, "groups", "AccessGroupPage")

    @app.post(base + "/groups", operation_id="project_create_accessgroup")
    async def create_group(request: Request, tenant_id: str, application_project_id: str):
        return await command(
            request,
            tenant_id,
            application_project_id,
            "project_create_accessgroup",
            "AccessGroupCreate",
            "AccessGroup",
            "create_group",
        )

    @app.post(base + "/groups/{id}", operation_id="project_update_accessgroup")
    async def update_group(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await command(
            request,
            tenant_id,
            application_project_id,
            "project_update_accessgroup",
            "AccessGroupUpdate",
            "AccessGroup",
            "update_group",
            id,
        )

    @app.post(base + "/groups/{id}/delete", operation_id="project_delete_accessgroup")
    async def delete_group(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await command(
            request,
            tenant_id,
            application_project_id,
            "project_delete_accessgroup",
            "AccessRevisionCommand",
            "AccessMutationReceipt",
            "delete_group",
            id,
        )

    @app.get(base + "/groups/{id}/members", operation_id="project_list_access_members")
    def members(request: Request, tenant_id: str, application_project_id: str, id: str):
        return listing(
            request, tenant_id, application_project_id, "members", "AccessMembershipPage", id
        )

    @app.post(base + "/groups/{id}/members", operation_id="project_set_access_membership")
    async def membership(request: Request, tenant_id: str, application_project_id: str, id: str):
        return await command(
            request,
            tenant_id,
            application_project_id,
            "project_set_access_membership",
            "AccessMembershipCommand",
            "AccessMutationReceipt",
            "set_membership",
            id,
        )

    @app.get(base + "/role-assignments", operation_id="list_project_role_assignments")
    def assignments(request: Request, tenant_id: str, application_project_id: str):
        return listing(
            request, tenant_id, application_project_id, "assignments", "AccessRoleAssignmentPage"
        )

    @app.post(base + "/role-assignments", operation_id="create_project_role_assignment")
    async def create_assignment(request: Request, tenant_id: str, application_project_id: str):
        return await command(
            request,
            tenant_id,
            application_project_id,
            "create_project_role_assignment",
            "AccessRoleAssignmentCreate",
            "AccessRoleAssignment",
            "create_assignment",
        )

    @app.post(base + "/role-assignments/{id}/revoke", operation_id="revoke_project_role_assignment")
    async def revoke_assignment(
        request: Request, tenant_id: str, application_project_id: str, id: str
    ):
        return await command(
            request,
            tenant_id,
            application_project_id,
            "revoke_project_role_assignment",
            "AccessRevisionCommand",
            "AccessMutationReceipt",
            "revoke_assignment",
            id,
        )

    @app.get(base + "/roles", operation_id="list_project_assignable_roles")
    def roles(request: Request, tenant_id: str, application_project_id: str):
        return listing(request, tenant_id, application_project_id, "roles", "AccessRolePage")

    @app.get(base + "/member-candidates", operation_id="list_project_member_candidates")
    def candidates(request: Request, tenant_id: str, application_project_id: str):
        query(request, ("query", "limit"))
        search = request.query_params.get("query", "")
        raw_limit = request.query_params.get("limit", "10")
        if not 3 <= len(search) <= 120 or re.fullmatch(r"[0-9]{1,2}", raw_limit) is None:
            fail(422)
        limit = int(raw_limit)
        if not 1 <= limit <= 20:
            fail(422)
        with domain.session(request, application_project_id, tenant_id) as (db, session, _visible):
            access = ProjectAccess(db, domain, session, application_project_id)
            access.require_access()
            return output("ProjectMemberCandidatePage", access.candidates(search, limit))
