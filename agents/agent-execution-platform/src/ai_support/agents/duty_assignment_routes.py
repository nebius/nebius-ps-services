"""Authenticated authored intent with ordinary replay before new assignment CAS."""

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from ai_support.agents.duty_assignment_records import publish_assignment
from ai_support.agents.duty_assignments import command
from ai_support.agents.duty_policy import DutyPolicyError
from ai_support.agents.duty_policy_records import duty_policy_authority
from ai_support.domain import fail

BASE = "/v1/tenants/{tenant_id}/projects/{application_project_id}/agents/{agent_definition_id}/mandatory-duty-assignments"


def install_routes(app, domain, *, body, query, admitted_response, origin, cancel_event):
    def transaction(request, tenant, project, root_id, value):
        try:
            with domain.session_context(request, project, tenant, content=True) as context:
                authority = duty_policy_authority(domain, context, cancel_event=cancel_event)
                key = domain.mutation(request, context.view, "tenant.agent.manage", origin)
                authority.fresh(write=True)
                result = domain.admitted(
                    context.db,
                    context.view,
                    key,
                    "write_mandatory_duty_assignment",
                    request.url.path,
                    value,
                    lambda _: (
                        200,
                        publish_assignment(authority, root_id, value),
                        request.url.path,
                    ),
                    validate_after_lock=lambda: authority.fresh(write=True),
                )
                domain.registry.validate("MandatoryDutyAssignmentReceipt", result[1])
                authority.fresh(write=True)
            return admitted_response(result)
        except DutyPolicyError:
            fail(409)

    @app.post(BASE, operation_id="write_mandatory_duty_assignment")
    async def post(
        request: Request, tenant_id: str, application_project_id: str, agent_definition_id: str
    ):
        query(request)
        value = await body(request, "MandatoryDutyAssignmentCommand", limit=16384)
        try:
            value = command(agent_definition_id, value)
        except DutyPolicyError:
            fail(422)
        return await run_in_threadpool(
            transaction, request, tenant_id, application_project_id, agent_definition_id, value
        )
