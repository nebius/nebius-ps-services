"""Closed terminal model-draft source data; digests never confer custody."""

import re
from urllib.parse import quote

from .enrollment_records import closed, digest, encode, natural, require, sha, text

KIND = "model_draft"
SCOPE_FIELDS = ("tenant_id", "principal_id", "operation", "target", "retry_key")
IDENTITY_FIELDS = (
    "deployment_id",
    "environment_id",
    "tenant_id",
    "application_project_id",
    "configuration_id",
    "configuration_revision",
    "operation_id",
    "operation_kind",
    "candidate_digest",
    "action",
    "expected_revision",
    "request_sha256",
    "revision_sha256",
    "predecessor_sha256",
    "idempotency_scope",
    "idempotency_scope_sha256",
)


def location(identity):
    return "/v1/tenants/{}/projects/{}/model-configurations/{}".format(
        *(
            quote(identity[name], safe="")
            for name in ("tenant_id", "application_project_id", "configuration_id")
        )
    )


def target(identity):
    route = "/v1/tenants/{}/projects/{}/model-configurations".format(
        *(quote(identity[name], safe="") for name in ("tenant_id", "application_project_id"))
    )
    return route if identity["action"] == "create" else location(identity) + "/revisions"


def check_identity(value):
    closed(value, IDENTITY_FIELDS)
    for name in (*IDENTITY_FIELDS[:5], "operation_id"):
        text(value[name])
    require(type(value["operation_kind"]) is str and value["operation_kind"] == KIND)
    require(type(value["action"]) is str and value["action"] in ("create", "revise"))
    natural(value["expected_revision"])
    natural(value["configuration_revision"])
    require(value["configuration_revision"] == value["expected_revision"] + 1)
    if value["action"] == "create":
        require(value["expected_revision"] == 0 and value["predecessor_sha256"] is None)
    else:
        require(value["expected_revision"] > 0)
        sha(value["predecessor_sha256"])
    for name in (
        "candidate_digest",
        "request_sha256",
        "revision_sha256",
        "idempotency_scope_sha256",
    ):
        sha(value[name])
    scope = closed(value["idempotency_scope"], SCOPE_FIELDS)
    for name in SCOPE_FIELDS:
        text(scope[name])
    require(
        scope["tenant_id"] == value["tenant_id"]
        and scope["operation"] == value["action"] + "_project_model_configuration"
        and scope["target"] == target(value)
        and re.fullmatch(r"[A-Za-z0-9_-]{16,128}", scope["retry_key"]) is not None
    )
    require(
        value["idempotency_scope_sha256"] == digest(encode(scope))
        and value["operation_id"] == "model-draft:" + value["idempotency_scope_sha256"]
    )


def check_terminal_admission(request):
    """One terminal effect, two physical witnesses and no future reservation."""
    check_identity(request["identity"])
    require(
        request["transition"] == "admit"
        and request["before"] is None
        and request["after"] == dict(revision=1, phase="terminal", plan_sha256=None)
        and request["operation_state"] == "succeeded"
        and request["blocking_codes"] == []
        and request["plan"] is None
    )
    changes = request["changes"]
    require(
        len(changes) == 2
        and [row["relation"] for row in changes]
        == ["idempotency_requests", "project_model_configurations"]
        and changes[0]["before"] is None
        and (changes[1]["before"] is None) == (request["identity"]["action"] == "create")
    )
