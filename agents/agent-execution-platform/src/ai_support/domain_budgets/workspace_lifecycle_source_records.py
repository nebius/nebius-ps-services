"""Closed terminal workspace source data; records never grant transaction custody."""

import re
from urllib.parse import quote

from .enrollment_records import closed, digest, encode, natural, require, sha, text

KIND = "workspace_lifecycle"
OPERATION = "change_workspace_lifecycle"
IDENTITY_FIELDS = (
    "deployment_id",
    "environment_id",
    "tenant_id",
    "application_project_id",
    "workspace_id",
    "operation_id",
    "operation_kind",
    "command",
    "idempotency_scope",
    "idempotency_scope_sha256",
)
SCOPE_FIELDS = ("tenant_id", "principal_id", "operation", "target", "retry_key")
COMMAND_FIELDS = (
    "action",
    "expected_head_revision_id",
    "expected_lifecycle_revision",
    "active_work_disposition",
)


def target(identity):
    return "/v1/tenants/{}/projects/{}/workspaces/{}/lifecycle".format(
        *(
            quote(identity[name], safe="")
            for name in ("tenant_id", "application_project_id", "workspace_id")
        )
    )


def location(identity):
    return "/v1/tenants/{}/projects/{}/work-operations/{}".format(
        *(
            quote(identity[name], safe="")
            for name in ("tenant_id", "application_project_id", "operation_id")
        )
    )


def check_identity(value):
    closed(value, IDENTITY_FIELDS)
    for name in IDENTITY_FIELDS[:6]:
        text(value[name])
    require(type(value["operation_kind"]) is str and value["operation_kind"] == KIND)
    command = closed(value["command"], COMMAND_FIELDS)
    require(type(command["action"]) is str and command["action"] in ("archive", "suspend"))
    require(
        type(command["active_work_disposition"]) is str
        and command["active_work_disposition"] == "reject_if_active"
    )
    if command["expected_head_revision_id"] is not None:
        text(command["expected_head_revision_id"])
    natural(command["expected_lifecycle_revision"])
    scope = closed(value["idempotency_scope"], SCOPE_FIELDS)
    for name in SCOPE_FIELDS:
        text(scope[name])
    require(
        scope["tenant_id"] == value["tenant_id"]
        and scope["operation"] == OPERATION
        and scope["target"] == target(value)
        and re.fullmatch(r"[A-Za-z0-9_-]{16,128}", scope["retry_key"]) is not None
    )
    sha(value["idempotency_scope_sha256"])
    require(value["idempotency_scope_sha256"] == digest(encode(scope)))


def check_terminal_admission(request):
    """Require one final admission and exactly one newly charged receipt row."""
    require(
        request["transition"] == "admit"
        and request["before"] is None
        and request["after"] == dict(revision=1, phase="terminal", plan_sha256=None)
        and request["operation_state"] == "succeeded"
        and request["blocking_codes"] == []
        and request["plan"] is None
        and len(request["changes"]) == 1
        and request["changes"][0]["relation"] == "idempotency_requests"
        and request["changes"][0]["before"] is None
    )
