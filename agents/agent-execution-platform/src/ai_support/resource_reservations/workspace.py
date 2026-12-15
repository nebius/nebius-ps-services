"""Prepare one ordinary persistent C-33 workspace against the physical ledger.

Only the controller can supply current placement, original identities and
enforcement evidence. This private transaction participant issues no allocation,
launch, attachment, executable capability or quiescence receipt.
"""

import json
from dataclasses import dataclass, fields

from ai_support.contracts import canonical_json
from ai_support.resource_policy import _compile_validated_resource_policy
from ai_support.resource_reservations.inputs import (
    allocation_id,
    physical_pool_id,
    request_bytes,
    reservation_id,
)
from ai_support.resource_reservations.store import reserve
from ai_support.task_context.inputs import decode, digest, integer, public, require, sha, text


@dataclass(frozen=True, slots=True, repr=False)
class WorkspaceIntent:
    """One stable operation across retries. All physical UIDs are owner inputs."""

    operation_id: str
    binding_sha256: str
    profile_sha256: str
    task_group_id: str
    lease_epoch: int
    runtime_binding_id: str
    resource_generation: int
    resource_profile_id: str
    sandbox_digest: str
    platform_uid: str
    node_uid: str
    scratch_uid: str
    persistent_uid: str
    output_uid: str
    attachment_generation: int
    scratch_inodes: int


def _creation_id(intent: WorkspaceIntent) -> str:
    require(type(intent) is WorkspaceIntent)
    for name in ("lease_epoch", "resource_generation", "attachment_generation", "scratch_inodes"):
        integer(getattr(intent, name), 1)
    for pin in (intent.profile_sha256, intent.binding_sha256, intent.sandbox_digest):
        digest(pin)
    for uid in (
        intent.operation_id,
        intent.task_group_id,
        intent.runtime_binding_id,
        intent.resource_profile_id,
        intent.platform_uid,
        intent.node_uid,
        intent.scratch_uid,
        intent.persistent_uid,
        intent.output_uid,
    ):
        text(uid)
    # This layout has distinct scratch, persistent and provider output budgets.
    # One physical resource cannot supply multiple independent byte ceilings.
    require(len({intent.scratch_uid, intent.persistent_uid, intent.output_uid}) == 3)
    record = {field.name: getattr(intent, field.name) for field in fields(WorkspaceIntent)}
    return sha(canonical_json(["workspace-creation-v1", "provider-output", record]))


def _selected(rows: list, expected: str) -> dict:
    selected = [row for row in rows if row["digest"] == expected]
    require(
        len(selected) == 1
        and len({(row["profile_id"], row["revision"]) for row in rows}) == len(rows)
    )
    # References are necessary but never prove authenticity or qualification.
    evidence = selected[0]["qualification_evidence_ids"]
    require(bool(evidence) and len(set(evidence)) == len(evidence))
    return selected[0]


def _dimensions(spec: dict, intent: WorkspaceIntent):
    policy = _compile_validated_resource_policy(
        policy=spec["resource_management"], cancel_event=None
    )
    candidates = [p for p in policy.profiles if p.profile_id == intent.resource_profile_id]
    require(len(candidates) == 1 and candidates[0].workload_class == "workspace")
    profile = candidates[0]
    requests, limits = dict(profile.requests), dict(profile.limits)
    require(
        requests["workspace_pods"] == limits["workspace_pods"] == 1 and limits["runtime_pods"] == 0
    )
    registry = spec["profile_registry"]
    sandbox = _selected(registry["sandbox_execution"], intent.sandbox_digest)
    storage = _selected(registry["workspace_storage"], digest(sandbox["storage_profile_digest"]))
    persistent_inodes = limits["storage_inodes"] - intent.scratch_inodes
    # A rule for all bound volumes must leave room on each filesystem.
    # Having enough inodes in the aggregate does not ensure either can recover.
    for metric, available in (
        ("storage_bytes", min(limits["ephemeral_bytes"], limits["persistent_bytes"])),
        ("storage_inodes", min(intent.scratch_inodes, persistent_inodes)),
    ):
        floors = [
            rule.threshold
            for rule in profile.recovery.metric_rules
            if rule.scope == "volume" and rule.metric == metric
        ]
        require(bool(floors) and all(floor is not None and floor < available for floor in floors))
    require(
        storage["max_usable_bytes"] <= storage["max_device_bytes"]
        and limits["persistent_bytes"] <= storage["max_usable_bytes"] - storage["reserved_bytes"]
        and persistent_inodes <= storage["max_inodes"] - storage["reserved_inodes"]
    )
    # Charge ceilings, including the controller's reserves. Pressure headroom
    # is part of each allocation and cannot be sold to another workspace.
    return policy.policy_sha256, (
        ("node", intent.node_uid, "workspaces", 1),
        ("node", intent.node_uid, "cpu_millicores", limits["cpu_millicores"]),
        ("node", intent.node_uid, "memory_bytes", limits["memory_bytes"]),
        ("node", intent.node_uid, "processes", limits["pids"]),
        ("volume", intent.scratch_uid, "scratch_bytes", limits["ephemeral_bytes"]),
        ("volume", intent.scratch_uid, "storage_inodes", intent.scratch_inodes),
        ("volume", intent.persistent_uid, "persistent_bytes", limits["persistent_bytes"]),
        ("volume", intent.persistent_uid, "storage_inodes", persistent_inodes),
        ("provider", intent.output_uid, "output_bytes", limits["output_bytes"]),
    )


def workspace_request(*, profile: bytes, binding: bytes, intent: WorkspaceIntent) -> bytes:
    """Build the sole canonical reservation request for a dedicated workspace."""
    creation = _creation_id(intent)
    spec = public("DeploymentProfile", decode(profile))["spec"]
    scope = public("Binding", decode(binding))
    require(
        sha(profile) == intent.profile_sha256 and sha(binding) == intent.binding_sha256,
        "input_binding_mismatch",
    )
    text(scope["task_id"])
    tenant, project = scope["tenant_id"], scope["application_project_id"]
    policy, dimensions = _dimensions(spec, intent)
    records = []
    for kind, uid, category, amount in dimensions:
        pool = physical_pool_id(kind, intent.platform_uid, uid, category)
        row = {
            "reservation_id": reservation_id(pool, tenant, project, intent.operation_id),
            "parent_reservation_id": allocation_id(pool, tenant, project),
            "run_id": text(scope["run_id"]),
            "task_group_id": intent.task_group_id,
            "lease_epoch": intent.lease_epoch,
            "binding": scope,
            "resource_generation": intent.resource_generation,
            "profile_id": intent.resource_profile_id,
            "policy_digest": policy,
            "creation_intent_id": creation,
            "runtime_binding_id": intent.runtime_binding_id,
            "resource_scope": kind,
            "scope_binding_id": uid,
            "resource_class": category,
            "reserved": amount,
            "consumed": 0,
            "uncertain": 0,
            "state": "reserved",
            "release_reason": None,
            "release_receipt_id": None,
        }
        records.append({"pool_id": pool, "record": row})
    return request_bytes({"operation_id": intent.operation_id, "reservations": records})


def reserve_workspace(connection, *, profile: bytes, binding: bytes, intent: WorkspaceIntent):
    """Reserve the entire request in the caller's transaction. No dispatch grant."""
    raw = workspace_request(profile=profile, binding=binding, intent=intent)
    return reserve(connection, json.loads(raw))
