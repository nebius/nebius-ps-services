"""Closed terminal project-request receipts; these values confer no authority."""

import re
from urllib.parse import quote

from ai_support.contracts import ContractRegistry

from .enrollment_records import closed, digest, encode, require, sha, text

KIND = "runtime_request"
OPERATION = "create_access_project"
SCOPE_FIELDS = ("tenant_id", "principal_id", "operation", "target", "retry_key")
IDENTITY_FIELDS = (
    "deployment_id",
    "environment_id",
    "tenant_id",
    "application_project_id",
    "operation_id",
    "operation_kind",
    "command",
    "idempotency_scope",
    "idempotency_scope_sha256",
    "request_sha256",
    "provisioning_receipt_id",
    "creation_event_id",
)


def target(tenant):
    return "/v1/tenants/" + quote(text(tenant), safe="") + "/projects"


def location(identity):
    return (
        target(identity["tenant_id"])
        + "/"
        + quote(identity["application_project_id"], safe="")
        + "/provisioning/"
        + quote(identity["provisioning_receipt_id"], safe="")
    )


def check_identity(value):
    closed(value, IDENTITY_FIELDS)
    for name in (
        "deployment_id",
        "environment_id",
        "tenant_id",
        "application_project_id",
        "operation_id",
        "provisioning_receipt_id",
        "creation_event_id",
    ):
        text(value[name])
    require(value["operation_kind"] == KIND)
    ContractRegistry().validate("AccessProjectCreate", value["command"])
    scope = closed(value["idempotency_scope"], SCOPE_FIELDS)
    for name in SCOPE_FIELDS:
        text(scope[name])
    require(
        scope["tenant_id"] == value["tenant_id"]
        and scope["operation"] == OPERATION
        and scope["target"] == target(value["tenant_id"])
        and re.fullmatch(r"[A-Za-z0-9_-]{16,128}", scope["retry_key"]) is not None
    )
    sha(value["idempotency_scope_sha256"])
    sha(value["request_sha256"])
    require(
        value["idempotency_scope_sha256"] == digest(encode(scope))
        and value["operation_id"] == "runtime-request:" + value["idempotency_scope_sha256"]
        and value["request_sha256"]
        == digest(encode(dict(operation=OPERATION, target=scope["target"], body=value["command"])))
    )


def check_terminal_admission(request):
    check_identity(request["identity"])
    require(
        request["transition"] == "admit"
        and request["before"] is None
        and request["after"] == dict(revision=1, phase="terminal", plan_sha256=None)
        and request["operation_state"] == "accepted"
        and request["blocking_codes"] == []
        and request["plan"] is None
    )
    changes = request["changes"]
    require(
        len(changes) == 1
        and changes[0]["relation"] == "idempotency_requests"
        and changes[0]["before"] is None
    )
