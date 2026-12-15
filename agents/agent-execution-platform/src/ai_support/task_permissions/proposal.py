"""Normalize control-only runner proposals from already authorized metadata.

The controller authenticates the capability and supplies the current originals.
This step does no discovery, assessment, approval, publication or dispatch.
"""

from dataclasses import dataclass
from datetime import UTC, datetime

from ai_support.contracts import canonical_json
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
from ai_support.task_permissions.records import digest as record_digest
from ai_support.wire_time import instant_key


@dataclass(frozen=True, slots=True, repr=False)
class ProposalCapability:
    purpose: str
    agent_instance_id: str
    launch_sha256: str
    metadata_sha256: str
    coordinator_sha256: str
    current_manifest_digest: str | None
    checked_at: datetime
    expires_at: str
    active: bool
    cancelled: bool
    cancellation_generation: int


@dataclass(frozen=True, slots=True, repr=False)
class PreparedProposal:
    """Unchanged fields identify candidates for rechecking, never inherited rights."""

    proposal_sha256: str
    manifest: bytes
    changed: tuple[str, ...]
    unchanged: tuple[str, ...]
    removed: tuple[str, ...]


_CONTEXT = (
    "agent_instance_id",
    "acceptance_criteria_ids",
    "source_scope_id",
    "audience_scope_id",
    "execution_profile_id",
    "cleanup_plan_digest",
    "recovery_plan_digest",
    "policy_digest",
)


def _index(rows, kind, key):
    require(type(rows) is list)
    indexed = {}
    for row in rows:
        identity = public(kind, row)[key]
        require(identity not in indexed)
        indexed[identity] = row
    return indexed


def _resolve(metadata, request, tenant):
    targets = _index(metadata["targets"], "TaskPermissionTarget", "target_scope_id")
    operations = _index(metadata["operations"], "TaskOperationPermission", "operation_profile_id")
    selected = set(request["operation_profile_ids"])
    requested = set(request["target_scope_ids"])
    require(
        selected <= operations.keys()
        and requested <= targets.keys()
        and all(targets[key]["tenant_id"] == tenant for key in requested)
        and {operations[key]["target_scope_id"] for key in selected} == requested,
        "authority_unavailable",
    )
    return {
        "targets": [targets[key] for key in sorted(requested)],
        "operations": [operations[key] for key in sorted(selected)],
    }


def _prior(previous, cap, task, expected):
    pin = cap.current_manifest_digest
    if previous is None:
        require(
            pin is None
            and expected == 0
            and task["permission_manifest_id"] is None
            and task["permission_manifest_digest"] is None,
            "revision_conflict",
        )
        return None
    prior = public("TaskPermissionManifest", decode(previous))
    unsigned = {k: v for k, v in prior.items() if k != "manifest_digest"}
    require(
        record_digest(unsigned) == prior["manifest_digest"] == digest(pin)
        and prior["binding"] == task["binding"]
        and prior["agent_instance_id"] == cap.agent_instance_id
        and prior["revision"] == expected
        and (task["permission_manifest_id"], task["permission_manifest_digest"])
        in ((None, None), (prior["manifest_id"], pin)),
        "revision_conflict",
    )
    return prior


def _parts(manifest):
    targets = _index(manifest["targets"], "TaskPermissionTarget", "target_scope_id")
    operations = _index(manifest["operations"], "TaskOperationPermission", "operation_profile_id")
    require(
        {row["target_scope_id"] for row in operations.values()} == targets.keys()
        and all(row["tenant_id"] == manifest["binding"]["tenant_id"] for row in targets.values())
    )
    return {key: (op, targets[op["target_scope_id"]]) for key, op in operations.items()}


def _delta(prior, current):
    # Compare the whole grant context once. A new sibling operation must not
    # invalidate an unrelated unchanged pair or conceal drift in its target.
    old = _parts(prior) if prior is not None else {}
    new = _parts(current)
    ignore = {
        "revision",
        "manifest_id",
        "manifest_digest",
        "previous_manifest_digest",
        "targets",
        "operations",
    }
    stable = prior is not None and all(prior[k] == v for k, v in current.items() if k not in ignore)
    same = {k for k, pair in new.items() if stable and old.get(k) == pair}
    return (
        tuple(sorted(new.keys() - same)),
        tuple(sorted(same)),
        tuple(sorted(old.keys() - new.keys())),
    )


def prepare_permission_proposal(
    *,
    task_id: str,
    proposal: bytes,
    launch: bytes,
    lease: bytes,
    metadata: bytes,
    capability: ProposalCapability,
    previous: bytes | None,
    manifest_id: str,
    expires_at: str,
    now: datetime,
) -> PreparedProposal:
    """Prepare a revision for the owner to assess and commit under its existing fence."""
    cap = capability
    require(type(cap) is ProposalCapability)
    require(type(now) is datetime and now.tzinfo is UTC and now.fold == 0)
    require(
        type(cap.checked_at) is datetime
        and cap.checked_at.tzinfo is UTC
        and cap.checked_at.fold == 0
        and cap.checked_at == now
        and cap.active is True
        and cap.cancelled is False
        and text(cap.purpose) == "propose_task_permissions",
        "authority_unavailable",
    )
    task = public("TaskLaunch", decode(launch))
    owner = public("CoordinatorLease", decode(lease))
    context = closed(decode(metadata), (*_CONTEXT, "targets", "operations"))
    deadline = task["budget"]["deadline"]
    moment = instant_key(now.isoformat())
    require(
        sha(launch) == digest(cap.launch_sha256)
        and sha(metadata) == digest(cap.metadata_sha256)
        and record_digest(owner["coordinator"]) == digest(cap.coordinator_sha256)
        and task["access_phase"] == "control_only"
        and task["task_access_lease_id"] is None
        and owner["state"] == "active"
        and owner["binding"] == task["binding"]
        and task["binding"]["task_id"] == text(task_id)
        and task["cancellation_generation"] == integer(cap.cancellation_generation)
        and context["agent_instance_id"] == text(cap.agent_instance_id)
        and moment < instant_key(text(cap.expires_at))
        and moment < instant_key(owner["expires_at"])
        and moment < instant_key(text(expires_at)) <= instant_key(deadline),
        "authority_unavailable",
    )
    request = public("TaskPermissionProposal", decode(proposal, canonical=False))
    revision = request["expected_revision"]
    prior = _prior(previous, cap, task, revision)
    manifest = {
        "schema_version": 1,
        "manifest_id": text(manifest_id),
        "revision": integer(revision + 1, 1),
        "previous_manifest_digest": cap.current_manifest_digest,
        "binding": task["binding"],
        "task_mode": request["task_mode"],
        "objective": task["objective"],
        "budget": task["budget"],
        "expires_at": expires_at,
        "task_deadline": deadline,
        **{key: context[key] for key in _CONTEXT},
        **_resolve(context, request, task["binding"]["tenant_id"]),
    }
    manifest["manifest_digest"] = record_digest(manifest)
    public("TaskPermissionManifest", manifest)
    raw = canonical_json(manifest)
    require(len(raw) <= 1024 * 1024, "bounded_profile_exceeded")
    return PreparedProposal(record_digest(request), raw, *_delta(prior, manifest))
