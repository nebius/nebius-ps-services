"""Closed activate source projections. Records confer no SQL or publication authority."""

from .c10_tail_records import _positive
from .enrollment_records import closed, digest, encode, require, sha, text

BINDING_FIELDS = (
    "plan_sha256",
    "import_sha256",
    "desired_generation",
    "expected_active_digest",
    "expected_active_generation",
    "expected_active_publication_id",
    "mapping_sha256",
    "affected_scopes_sha256",
)
PREDECESSOR_FIELDS = (
    "expected_active_digest",
    "expected_active_generation",
    "expected_active_publication_id",
)


def check_predecessor(value):
    present = [value[name] is not None for name in PREDECESSOR_FIELDS]
    require(all(present) or not any(present))
    if all(present):
        sha(value["expected_active_digest"])
        _positive(value["expected_active_generation"])
        text(value["expected_active_publication_id"])


def check_identity(value):
    from .source_tail_records import IDENTITY_FIELDS, SCOPE_FIELDS

    closed(value, (*IDENTITY_FIELDS, "publication_binding"))
    require(value["operation_kind"] == "activate")
    for name in (*IDENTITY_FIELDS[:5], "operation_id"):
        text(value[name])
    _positive(value["configuration_revision"])
    for name in ("candidate_digest", "context_sha256", "idempotency_scope_sha256"):
        sha(value[name])
    command = closed(value["command"], ("expected_revision", "candidate_digest"))
    _positive(command["expected_revision"])
    sha(command["candidate_digest"])
    require(
        command
        == dict(
            expected_revision=value["configuration_revision"],
            candidate_digest=value["candidate_digest"],
        )
    )
    scope = closed(value["idempotency_scope"], SCOPE_FIELDS)
    for name in SCOPE_FIELDS:
        text(scope[name])
    require(scope["tenant_id"] == value["tenant_id"])
    require(scope["operation"] == "activate_project_model_configuration")
    require(value["idempotency_scope_sha256"] == digest(encode(scope)))
    binding = closed(value["publication_binding"], BINDING_FIELDS)
    for name in ("plan_sha256", "import_sha256", "mapping_sha256", "affected_scopes_sha256"):
        sha(binding[name])
    _positive(binding["desired_generation"])
    check_predecessor(binding)


def check_transition(value):
    """Called after common closed request, snapshot and witness validation."""
    from .source_tail_records import PLAN_FIELDS, _snapshot

    identity = value["identity"]
    check_identity(identity)
    binding = identity["publication_binding"]
    before, after = value["before"], value["after"]
    relations = [change["relation"] for change in value["changes"]]
    action = value["transition"]
    if action == "admit":
        require(before is None and value["plan"] is None)
        require(after == dict(revision=1, phase="admitted", plan_sha256=None))
        require(value["operation_state"] == "accepted" and not value["blocking_codes"])
        require(relations == ["idempotency_requests", "project_model_operations"])
        require(all(change["before"] is None for change in value["changes"]))
        return
    _snapshot(before)
    require(after["revision"] == before["revision"] + 1)
    if action == "plan":
        require(before == dict(revision=1, phase="admitted", plan_sha256=None))
        require(after == dict(revision=2, phase="planned", plan_sha256=binding["plan_sha256"]))
        require(value["operation_state"] == "accepted" and not value["blocking_codes"])
        plan = closed(value["plan"], PLAN_FIELDS)
        for name in PLAN_FIELDS[:-1]:
            sha(plan[name])
        _positive(plan["generation"])
        require(plan["record_sha256"] == binding["plan_sha256"])
        require(plan["context_sha256"] == identity["context_sha256"])
        require(plan["import_sha256"] == binding["import_sha256"])
        require(plan["generation"] == binding["desired_generation"])
        require(relations == ["configuration_verification_plans"])
        require(value["changes"][0]["before"] is None)
    else:
        require(action == "refuse" and before["phase"] == "planned")
        require(before["plan_sha256"] == after["plan_sha256"] == binding["plan_sha256"])
        require(after["phase"] == "refused" and value["plan"] is None)
        require(value["operation_state"] == "failed")
        require(value["blocking_codes"] == ["qualification_unavailable"])
        require(
            relations == ["project_model_operations"] and value["changes"][0]["before"] is not None
        )


def plan_binding(plan):
    """Extract the exact inert identity from a validated PublicationPlan."""
    from ai_support.deployment_control.publication_profile_records import PublicationPlan

    require(type(plan) is PublicationPlan)
    value = plan.record
    return dict(
        plan_sha256=plan.digest,
        import_sha256=value["original"]["import_sha256"],
        desired_generation=value["original"]["desired_generation"],
        **{name: value["whole_publication"][name] for name in BINDING_FIELDS[3:]},
    )
