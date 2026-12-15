"""Recheck a registered passive read against current controller observations.

The transaction owner supplies locked authority and usage observations. Adapter
classification and full parameter normalization precede this check. No budget
is consumed, no capability is issued and no target is contacted here.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from ai_support.task_context.inputs import (
    closed,
    decode,
    digest,
    integer,
    public,
    require,
    sha,
    text,
)
from ai_support.task_permissions.proposal import _CONTEXT, _index
from ai_support.task_permissions.records import digest as record_digest
from ai_support.task_permissions.records import purpose_allowed, validate_authority, validate_review
from ai_support.wire_time import instant_key


@dataclass(frozen=True, slots=True, repr=False)
class PassiveReadHead:
    checked_at: datetime
    active: bool
    cancelled: bool
    cancellation_generation: int
    revocation_generation: int
    launch_sha256: str
    review_sha256: str
    coordinator_sha256: str
    agent_instance_id: str
    executor_identity_id: str
    approval_sha256: str
    approver_principal_id: str
    approver_authority: bytes
    requester_authority: bytes
    registry: bytes
    operation_calls: int
    task_tool_calls: int


def _authority(raw, now):
    source = decode(raw)
    validate_authority(source, now)
    require(
        source["source_entitled"] and source["audience_entitled"] and source["upstream_allows"],
        "authority_unavailable",
    )
    return source


def _approval(head, access, assessment, now):
    # Ordinary reads on an existing route only. A separate evidence or grant
    # decision needs its own current authority and cannot enter this path.
    require(len(access["approval_bindings"]) == 1)
    approval = access["approval_bindings"][0]
    actor = _authority(head.approver_authority, now)
    requester = _authority(head.requester_authority, now)
    require(
        requester["case_task_read"]
        and purpose_allowed(actor, "task_authorization")
        and approval["purpose"] == "task_authorization"
        and approval["separation_of_duties_satisfied"] is True
        and not approval["approved_action_ids"]
        and record_digest(approval) == digest(head.approval_sha256)
        and approval["approver_principal_id"] == text(head.approver_principal_id)
        and approval["authentication_evidence_id"] == actor["authentication_evidence_id"]
        and approval["authority_evidence_id"] == actor["authority_evidence_id"],
        "authority_unavailable",
    )
    current = instant_key(now.isoformat())
    require(
        instant_key(assessment["observed_at"])
        <= instant_key(approval["decided_at"])
        <= current
        < instant_key(access["expires_at"])
        <= min(
            instant_key(assessment["valid_until"]),
            instant_key(approval["expires_at"]),
            instant_key(actor["expires_at"]),
            instant_key(requester["expires_at"]),
        ),
        "authority_unavailable",
    )


def check_passive_read(
    *,
    launch: bytes,
    review: bytes,
    coordinator_lease: bytes,
    operation: bytes,
    target: bytes,
    head: PassiveReadHead,
    now: datetime,
) -> None:
    """Check one exact operation before the caller's atomic consume and dispatch."""
    require(
        type(head) is PassiveReadHead
        and type(now) is datetime
        and now.tzinfo is UTC
        and now.fold == 0
        and type(head.checked_at) is datetime
        and head.checked_at.tzinfo is UTC
        and head.checked_at.fold == 0
        and head.checked_at == now
    )
    task = public("TaskLaunch", decode(launch))
    current = public("TaskPermissionFullReview", decode(review))
    owner = public("CoordinatorLease", decode(coordinator_lease))
    access = current["lease"]
    require(
        head.active is True
        and head.cancelled is False
        and task["access_phase"] == "target_enabled"
        and task["cancellation_generation"] == integer(head.cancellation_generation)
        and sha(launch) == digest(head.launch_sha256)
        and sha(review) == digest(head.review_sha256)
        and owner["state"] == "active"
        and owner["binding"] == task["binding"]
        and record_digest(owner["coordinator"]) == digest(head.coordinator_sha256)
        and instant_key(now.isoformat()) < instant_key(owner["expires_at"])
        and current["state"] == "ready"
        and not current["approval_challenges"]
        and access is not None,
        "authority_unavailable",
    )
    catalog = closed(decode(head.registry), (*_CONTEXT, "targets", "operations"))
    validate_review(
        current,
        binding=task["binding"],
        agent_instance_id=text(head.agent_instance_id),
        target_scopes=_index(catalog["targets"], "TaskPermissionTarget", "target_scope_id"),
        operation_profiles=_index(
            catalog["operations"], "TaskOperationPermission", "operation_profile_id"
        ),
    )
    manifest = current["manifest"]
    assessment = current["assessment"]
    require(
        all(catalog[key] == manifest[key] for key in _CONTEXT)
        and manifest["task_mode"] == "read_only"
        and manifest["manifest_id"] == task["permission_manifest_id"]
        and manifest["manifest_digest"] == task["permission_manifest_digest"]
        and manifest["objective"] == task["objective"]
        and manifest["budget"] == task["budget"]
        and instant_key(access["expires_at"])
        <= instant_key(manifest["expires_at"])
        <= instant_key(manifest["task_deadline"])
        <= instant_key(task["budget"]["deadline"])
        and access["lease_id"] == task["task_access_lease_id"]
        and access["revocation_generation"] == integer(head.revocation_generation)
        and access["status"] == "active"
        and access["provisioning_verified"] is True
        and access["dispatch_denied"] is False
        and not access["owned_grants"]
        and access["cleanup_intent_id"] is None
        and access["cleanup_receipt_id"] is None
        and assessment["executor_identity_id"] == text(head.executor_identity_id)
        and assessment["visibility_complete"] is True
        and assessment["status"] == "sufficient"
        and assessment["provisioning_mode"] == "reuse_existing"
        and assessment["evidence_manifest_ids"]
        and not assessment["missing_permission_ids"]
        and not assessment["excess_permission_ids"]
        and assessment["accepted_excess_decision_id"] is None,
        "authority_unavailable",
    )
    _approval(head, access, assessment, now)
    op = public("TaskOperationPermission", decode(operation))
    scope = public("TaskPermissionTarget", decode(target))
    require(
        op in manifest["operations"]
        and scope in manifest["targets"]
        and op["target_scope_id"] == scope["target_scope_id"]
        and op["effect_class"] == "passive_read"
        and not op["action_ids"]
        and integer(head.operation_calls) < op["max_calls"]
        and head.operation_calls
        <= integer(head.task_tool_calls)
        < task["budget"]["max_tool_calls"],
        "authority_unavailable",
    )
