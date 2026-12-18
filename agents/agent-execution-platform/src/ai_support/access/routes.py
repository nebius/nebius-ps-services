"""Scoped project access and tenant-owned group membership HTTP contracts."""

from __future__ import annotations

import re

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from ai_support.access.role_commands import CustomRoles
from ai_support.access.service import ProjectAccess
from ai_support.access.tenant import (
    TenantAccess,
    validate_assignment_command,
    validate_group_command,
    validate_identity,
    validate_membership_command,
)
from ai_support.access.user_sessions import revoke_sessions
from ai_support.domain import fail
from ai_support.pagination import Page


def install_routes(app, domain, *, body, query, output, admitted_response, origin):
    def revoke_user_sessions_transaction(request, tenant, user, value):
        with domain.session(request, tenant=tenant, authorization_write=True) as (db, session, _):
            key = domain.mutation(request, session, "tenant.access.manage", origin)
            validate_identity(user)
            validate_assignment_command(value, revoke=True)
            # Ownership is checked even for a historical receipt, but target
            # CAS and revocation only happen for a new admitted command.
            if (
                db.execute(
                    "SELECT 1 FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
                    (tenant, user),
                ).fetchone()
                is None
            ):
                fail(404)
            result = domain.admitted(
                db,
                session,
                key,
                "revoke_access_user_sessions",
                request.url.path,
                value,
                lambda _digest: revoke_sessions(
                    db, domain, session, user, value["expected_revision"]
                ),
            )
        return admitted_response(result)

    @app.post(
        "/v1/tenants/{tenant_id}/access/users/{id}/revoke-sessions",
        operation_id="revoke_access_user_sessions",
    )
    async def revoke_user_sessions(request: Request, tenant_id: str, id: str):
        query(request)
        value = await body(request, "AccessRevisionCommand")
        return await run_in_threadpool(
            revoke_user_sessions_transaction, request, tenant_id, id, value
        )

    def candidate_inputs(request, default_limit):
        query(request, ("query", "limit"))
        search = request.query_params.get("query", "")
        raw_limit = request.query_params.get("limit", default_limit)
        if (
            not 3 <= len(search) <= 120
            or "\x00" in search
            or re.fullmatch(r"[0-9]{1,2}", raw_limit) is None
        ):
            fail(422)
        limit = int(raw_limit)
        if not 1 <= limit <= 20:
            fail(422)
        return search, limit

    @app.get("/v1/tenants/{tenant_id}/access/groups", operation_id="list_access_groups")
    def tenant_groups_list(request: Request, tenant_id: str):
        with domain.session(request, tenant=tenant_id) as (db, session, visible):
            access = TenantAccess(db, domain, session)
            access.require_access()
            page = Page(request, domain.secret, session, visible, "tenant-access:groups")
            return output("AccessGroupPage", access.groups(page))

    @app.get(
        "/v1/tenants/{tenant_id}/access/member-candidates",
        operation_id="list_tenant_member_candidates",
    )
    def tenant_candidates(request: Request, tenant_id: str):
        with domain.session(request, tenant=tenant_id) as (db, session, _visible):
            access = TenantAccess(db, domain, session)
            access.require_access()
            search, limit = candidate_inputs(request, "20")
            return output("ProjectMemberCandidatePage", access.candidates(search, limit))

    def tenant_group_transaction(request, tenant, value, group=None):
        with domain.session(request, tenant=tenant, authorization_write=True) as (db, session, _):
            key = domain.mutation(request, session, "tenant.access.manage", origin)
            validate_group_command(value, rename=group is not None)
            access = TenantAccess(db, domain, session)
            if group is not None:
                # Current ownership is required even for a historical receipt.
                access.owned_group(group)
            operation = "create_accessgroup" if group is None else "update_accessgroup"

            def produce(_digest):
                result = (
                    access.create_group(value)
                    if group is None
                    else access.update_group(value, group)
                )
                domain.registry.validate("AccessGroup", result[1])
                return result

            result = domain.admitted(db, session, key, operation, request.url.path, value, produce)
        return admitted_response(result)

    @app.post("/v1/tenants/{tenant_id}/access/groups", operation_id="create_accessgroup")
    async def tenant_group_create(request: Request, tenant_id: str):
        query(request)
        value = await body(request, "AccessGroupCreate")
        return await run_in_threadpool(tenant_group_transaction, request, tenant_id, value)

    @app.post("/v1/tenants/{tenant_id}/access/groups/{id}", operation_id="update_accessgroup")
    async def tenant_group_update(request: Request, tenant_id: str, id: str):
        query(request)
        value = await body(request, "AccessGroupUpdate")
        return await run_in_threadpool(tenant_group_transaction, request, tenant_id, value, id)

    tenant_assignments = "/v1/tenants/{tenant_id}/access/role-assignments"

    def tenant_assignment_listing(request, tenant, method, definition):
        validate_identity(tenant)
        with domain.session(request, tenant=tenant) as (db, session, visible):
            access = TenantAccess(db, domain, session)
            access.require_access()
            page = Page(request, domain.secret, session, visible, "tenant-access:" + method)
            return output(definition, getattr(access, method)(page))

    @app.get("/v1/tenants/{tenant_id}/access/roles", operation_id="list_access_roles")
    def tenant_roles(request: Request, tenant_id: str):
        return tenant_assignment_listing(request, tenant_id, "roles", "AccessRolePage")

    def role_transaction(request, tenant, value, role, operation):
        with domain.session(request, tenant=tenant, authorization_write=True) as (db, session, _):
            key = domain.mutation(request, session, "tenant.access.manage", origin)
            if (
                len(request.headers.getlist("idempotency-key")) != 1
                or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key) is None
            ):
                fail(400)
            commands = CustomRoles(db, domain, session)
            commands.validate(value, role, operation)
            result = domain.admitted(
                db,
                session,
                key,
                operation,
                request.url.path,
                value,
                lambda _digest: commands.change(value, role, operation),
            )
        return admitted_response(result)

    @app.post("/v1/tenants/{tenant_id}/access/roles", operation_id="create_accessrole")
    async def role_create(request: Request, tenant_id: str):
        validate_identity(tenant_id)
        query(request)
        value = await body(request, "AccessRoleCreate")
        return await run_in_threadpool(
            role_transaction, request, tenant_id, value, None, "create_accessrole"
        )

    @app.post("/v1/tenants/{tenant_id}/access/roles/{id}", operation_id="update_accessrole")
    async def role_update(request: Request, tenant_id: str, id: str):
        validate_identity(tenant_id)
        query(request)
        value = await body(request, "AccessRoleUpdate")
        return await run_in_threadpool(
            role_transaction, request, tenant_id, value, id, "update_accessrole"
        )

    @app.post("/v1/tenants/{tenant_id}/access/roles/{id}/delete", operation_id="delete_accessrole")
    async def role_delete(request: Request, tenant_id: str, id: str):
        validate_identity(tenant_id)
        query(request)
        value = await body(request, "AccessRevisionCommand")
        return await run_in_threadpool(
            role_transaction, request, tenant_id, value, id, "delete_accessrole"
        )

    @app.get(tenant_assignments, operation_id="list_tenant_role_assignments")
    def tenant_assignment_list(request: Request, tenant_id: str):
        return tenant_assignment_listing(
            request, tenant_id, "assignments", "AccessRoleAssignmentPage"
        )

    def tenant_assignment_transaction(request, tenant, value, assignment=None):
        with domain.session(request, tenant=tenant, authorization_write=True) as (db, session, _):
            key = domain.mutation(request, session, "tenant.access.manage", origin)
            if (
                len(request.headers.getlist("idempotency-key")) != 1
                or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key) is None
            ):
                fail(400)
            validate_assignment_command(value, revoke=assignment is not None)
            access = TenantAccess(db, domain, session)
            if assignment is None:
                access.owned_group(value["group_id"])
            operation = (
                "create_tenant_role_assignment"
                if assignment is None
                else "revoke_tenant_role_assignment"
            )

            def produce(_digest):
                result = (
                    access.create_assignment(value)
                    if assignment is None
                    else access.revoke_assignment(value, assignment)
                )
                domain.registry.validate(
                    "AccessRoleAssignment" if assignment is None else "AccessMutationReceipt",
                    result[1],
                )
                return result

            result = domain.admitted(db, session, key, operation, request.url.path, value, produce)
        return admitted_response(result)

    @app.post(tenant_assignments, operation_id="create_tenant_role_assignment")
    async def tenant_assignment_create(request: Request, tenant_id: str):
        validate_identity(tenant_id)
        query(request)
        value = await body(request, "AccessRoleAssignmentCreate")
        return await run_in_threadpool(tenant_assignment_transaction, request, tenant_id, value)

    @app.post(tenant_assignments + "/{id}/revoke", operation_id="revoke_tenant_role_assignment")
    async def tenant_assignment_revoke(request: Request, tenant_id: str, id: str):
        validate_identity(tenant_id)
        validate_identity(id)
        query(request)
        value = await body(request, "AccessRevisionCommand")
        return await run_in_threadpool(tenant_assignment_transaction, request, tenant_id, value, id)

    tenant_members = "/v1/tenants/{tenant_id}/access/groups/{id}/members"

    @app.get(tenant_members, operation_id="list_access_members")
    def tenant_members_list(request: Request, tenant_id: str, id: str):
        with domain.session(request, tenant=tenant_id) as (db, session, visible):
            access = TenantAccess(db, domain, session)
            access.require_access()
            page = Page(request, domain.secret, session, visible, "tenant-access:members:" + id)
            return output("AccessMembershipPage", access.members(page, id))

    def tenant_membership_transaction(request, tenant, group, value):
        with domain.session(request, tenant=tenant, authorization_write=True) as (db, session, _):
            key = domain.mutation(request, session, "tenant.access.manage", origin)
            validate_membership_command(value)
            access = TenantAccess(db, domain, session)
            # Ownership is current authority even when an old receipt is replayed.
            access.owned_group(group)

            def produce(_digest):
                result = access.set_membership(value, group)
                domain.registry.validate("AccessMutationReceipt", result[1])
                return result

            result = domain.admitted(
                db,
                session,
                key,
                "set_access_membership",
                request.url.path,
                value,
                produce,
            )
        return admitted_response(result)

    @app.post(tenant_members, operation_id="set_access_membership")
    async def tenant_membership(request: Request, tenant_id: str, id: str):
        query(request)
        value = await body(request, "AccessMembershipCommand")
        return await run_in_threadpool(tenant_membership_transaction, request, tenant_id, id, value)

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
        search, limit = candidate_inputs(request, "10")
        with domain.session(request, application_project_id, tenant_id) as (db, session, _visible):
            access = ProjectAccess(db, domain, session, application_project_id)
            access.require_access()
            return output("ProjectMemberCandidatePage", access.candidates(search, limit))
