"""Authenticated publication and terminal withdrawal, without implicit approval."""

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from ai_support.agents.duty_policy import DutyPolicyError, command
from ai_support.agents.duty_policy_records import (
    duty_policy_authority,
    policy_view,
    publish_or_withdraw,
)
from ai_support.domain import fail

BASE = "/v1/tenants/{tenant_id}/projects/{application_project_id}/agent-administration/mandatory-duty-policy"


def install_routes(app, domain, *, body, query, output, admitted_response, origin, cancel_event):
    @app.get(BASE, operation_id="get_mandatory_duty_policy")
    def get(request: Request, tenant_id: str, application_project_id: str):
        query(request)
        try:
            # A GET, including absent GET, creates no browser-activity row.
            with domain.session_context(
                request, application_project_id, tenant_id, content=True, activity=False
            ) as context:
                authority = duty_policy_authority(domain, context, cancel_event=cancel_event)
                result = policy_view(authority)
                authority.fresh()
            return output("MandatoryDutyPolicyView", result)
        except DutyPolicyError:
            fail(409)

    def transaction(request, tenant, project, value):
        try:
            with domain.session_context(request, project, tenant, content=True) as context:
                authority = duty_policy_authority(domain, context, cancel_event=cancel_event)
                key = domain.mutation(request, context.view, "tenant.agent.manage", origin)
                authority.fresh(write=True)
                result = domain.admitted(
                    context.db,
                    context.view,
                    key,
                    "write_mandatory_duty_policy",
                    request.url.path,
                    value,
                    lambda _: (200, publish_or_withdraw(authority, value), request.url.path),
                    validate_after_lock=lambda: authority.fresh(write=True),
                )
                domain.registry.validate("PolicyPublicationReceipt", result[1])
                authority.fresh(write=True)
            return admitted_response(result)
        except DutyPolicyError:
            fail(409)

    @app.post(BASE, operation_id="write_mandatory_duty_policy")
    async def post(request: Request, tenant_id: str, application_project_id: str):
        query(request)
        value = await body(request, "MandatoryDutyPolicyCommand", limit=16384)
        try:
            value = command(value)
        except DutyPolicyError:
            fail(422)
        return await run_in_threadpool(
            transaction, request, tenant_id, application_project_id, value
        )
