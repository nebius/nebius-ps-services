"""Original head correspondence and permanently blocked current context."""

from ai_support.contracts import canonical_json
from ai_support.task_context.inputs import (
    LIMITS,
    MIB,
    SCOPE_FIELDS,
    bounds,
    byte_pair,
    closed,
    decode,
    digest,
    integer,
    public,
    require,
    scope_record,
    text,
)

HEAD_BYTES = (
    "original_launch",
    "current_binding",
    "permission_receipt",
    "original_bounds",
    "current_bounds",
)
HEAD_FIELDS = (
    "schema_version",
    "scope",
    "original_launch_bytes",
    "original_launch_sha256",
    "current_binding_bytes",
    "current_binding_sha256",
    "permission_receipt_id",
    "permission_receipt_bytes",
    "permission_receipt_sha256",
    "authorization_epoch",
    "cancellation_generation",
    "context_revision",
    "progress_sequence",
    "producer_execution_id",
    "input_manifest_id",
    "input_sealed_revision",
    "checkpoint_reference",
    "closed",
    "original_bounds_bytes",
    "original_bounds_sha256",
    "current_bounds_bytes",
    "current_bounds_sha256",
    "active_claim_ids",
    "accepted_admissions",
    "retained_metadata_bytes",
)
BLOCKED_BYTES = canonical_json(
    {
        "outcome": "blocked_required_state",
        "brief": None,
        "manifest": None,
        "reason_code": "context_compiler_unavailable",
        "resource_view": None,
    }
)


def inspect_head(raw):
    head = closed(decode(raw, 16 * MIB), HEAD_FIELDS)
    integer(head["schema_version"], 1, 1)
    scope_record(head["scope"])
    originals = {name: byte_pair(head, name) for name in HEAD_BYTES}
    launch = public("TaskLaunch", decode(originals["original_launch"]))
    current = public("Binding", decode(originals["current_binding"]))
    require(
        all(current[key] == head["scope"][key] for key in SCOPE_FIELDS), "input_binding_mismatch"
    )
    require(
        all(launch["binding"][key] == head["scope"][key] for key in SCOPE_FIELDS[:5]),
        "input_binding_mismatch",
    )
    text(head["permission_receipt_id"], 128, private=True)
    text(head["producer_execution_id"], 128, private=True)
    text(head["input_manifest_id"])
    for name in (
        "authorization_epoch",
        "cancellation_generation",
        "context_revision",
        "progress_sequence",
        "input_sealed_revision",
    ):
        integer(head[name])
    integer(head["accepted_admissions"], maximum=LIMITS["accepted_admissions_lifetime"])
    integer(head["retained_metadata_bytes"], maximum=LIMITS["immutable_metadata_bytes_lifetime"])
    require(type(head["closed"]) is bool)
    checkpoint = head["checkpoint_reference"]
    if checkpoint is not None:
        closed(checkpoint, ("checkpoint_id", "checkpoint_sha256"))
        text(checkpoint["checkpoint_id"], 128, private=True)
        digest(checkpoint["checkpoint_sha256"])
    active = head["active_claim_ids"]
    require(type(active) is list)
    require(len(active) <= LIMITS["active_claims"], "bounded_profile_exceeded")
    for identity in active:
        text(identity, 128, private=True)
    require(active == sorted(set(active)))
    original = bounds(originals["original_bounds"])
    current_bounds = bounds(originals["current_bounds"])
    require(
        all(len(raw) <= original["head_byte_field_bytes"] for raw in originals.values())
        and len(active) <= original["active_claims"],
        "bounded_profile_exceeded",
    )
    require(
        head["accepted_admissions"] <= original["accepted_admissions_lifetime"]
        and head["retained_metadata_bytes"] <= original["immutable_metadata_bytes_lifetime"],
        "bounded_profile_exceeded",
    )
    return head, {
        name: min(original[name], current_bounds[name], limit) for name, limit in LIMITS.items()
    }


def read_blocked_context(connection, *, scope):
    from ai_support.task_context.store import protected_head

    with protected_head(connection, scope, lock=False):
        return BLOCKED_BYTES
