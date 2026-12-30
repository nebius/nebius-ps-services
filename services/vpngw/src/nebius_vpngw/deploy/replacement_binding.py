"""Admission of ordinary operations while a logical member is being replaced."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..nebius.observations import ObservedAllocation, ObservedInstance
from ..nebius.services import CloudServices
from .replacement_cloud import LOGICAL_LABEL, ROLE_LABEL, TRANSACTION_LABEL

if TYPE_CHECKING:
    from .vm_ha_lifecycle import VMHALifecycleState


class ReplacementPending(RuntimeError):
    """A pending logical binding must never fall back to a configured address."""


def admit(instance: ObservedInstance, logical_name: str) -> None:
    labels = dict(instance.labels)
    operation = labels.get(TRANSACTION_LABEL)
    if not operation:
        return
    if (
        labels.get(LOGICAL_LABEL) != logical_name
        or labels.get(ROLE_LABEL) != "active"
        or instance.name != logical_name
    ):
        raise ReplacementPending(
            "Gateway replacement is pending; preserve resources and use apply --resume-replacement PATH"
        )


def owns_retired_ha_primary(
    state: VMHALifecycleState | None, allocation: ObservedAllocation
) -> bool:
    """A staged HA replacement leaves the old static reservation detached.

    The configured name belongs to the source. The successor's primary is
    assigned by Compute and disappears with that VM. Require the complete
    replacement receipt to connect the source ID to this exact lifecycle.
    """
    from .vm_ha_lifecycle import VMHALifecycleStatus

    if (
        state is None
        or state.status is not VMHALifecycleStatus.ACTIVE
        or state.transaction is None
        or state.transaction.pending_effect
        or state.transaction.accepted_cloud_operation_id
        or allocation.parent_id != state.project_id
        or not allocation.static
        or not allocation.private
        or allocation.state != "ALLOCATED"
        or allocation.assignment_present
        or allocation.assigned
    ):
        return False
    try:
        ids = _verified_primary_ids(state)
        return any(
            allocation.name == f"{member.instance_name}-eth0-private-ip"
            and member.network_interface_subnet_id == allocation.requested_subnet_id
            and ids.get(member.instance_name) == allocation.id
            for member in state.members
        )
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        return False


def _verified_primary_ids(state: VMHALifecycleState) -> dict[str, str]:
    from .replacement import Journal, digest
    from .vm_ha_lifecycle import PRIMARY_ORIGIN, VMHALifecycleState
    from .vm_ha_prepared_replacement import (
        KIND,
        PHASES,
        PREFIX,
        identity,
        primary_origin,
        validate_primary_origin,
        validate_successor,
    )

    active = state.transaction
    assert active is not None
    journal = Journal(state.project_id, state.gateway_name)
    snapshot = journal.snapshot()
    if snapshot is None and active.approval_kind != KIND:
        from .destroy_repair import archived_replacement

        archived = archived_replacement(journal, ha=True)
        if archived:
            snapshot, _ = archived
    tx = snapshot.get("transaction") if snapshot else None
    if not snapshot or not tx or tx["phase"] != "complete" or not tx["plan"]["vm_ha"]:
        return {}
    chain = tx["results"]["ha-lifecycle"]
    if len(chain) != len(PHASES):
        return {}
    # Validate every published membership transition from the approved source.
    source = VMHALifecycleState.from_dict(tx["plan"]["ha"]["lifecycle"])
    previous = source
    for record in chain:
        successor = VMHALifecycleState.from_dict(record)
        if not validate_successor(previous, successor):
            return {}
        previous = successor
    operation = previous.transaction
    if (
        operation is None
        or operation.approval_kind != KIND
        or operation.checkpoint != PREFIX + "complete"
        or tx["approval"] != operation.approval_digest
        or digest(tx["plan"]) != tx["approval"]
        or tx["plan"]["operation_id"] != operation.operation_id
        or source.record_sha256 != operation.current_state_digest
    ):
        return {}
    if snapshot["bindings"] != {
        m.instance_name: {
            "compute_id": m.compute_id,
            "disk_id": m.disk_id,
            "operation_id": operation.operation_id,
        }
        for m in previous.members
    }:
        return {}
    expected = primary_origin(source)
    if dict(operation.resource_bindings).get(PRIMARY_ORIGIN, expected) != expected:
        return {}
    if active.approval_kind == KIND:
        if previous != state:
            return {}
    elif dict(active.resource_bindings).get(PRIMARY_ORIGIN) != expected or [
        identity(m) for m in previous.members
    ] != [identity(m) for m in state.members]:
        # A subsequent apply or repair must retain the exact pair and proof.
        return {}
    return validate_primary_origin(state, expected)


def admit_absence(services: CloudServices, project: str, logical_name: str) -> None:
    """A rename gap must never be mistaken for authorization to create a VM."""
    instances = services.compute.list_instances(
        project_id=project, page_size=100, list_context="Replacement logical member"
    )
    for instance in instances:
        if dict(instance.labels).get(LOGICAL_LABEL) == logical_name:
            # Even an active member under a different physical name is not an
            # absent gateway. The committed binding must first be repaired.
            raise ReplacementPending(
                "Gateway logical binding exists under a replacement identity; use apply --resume-replacement PATH"
            )


def require_idle(local: dict, plan: Any) -> None:
    """Resolve the complete logical group before commands that formerly used YAML IPs."""
    from .vm_manager import VMManager

    project = str(local.get("project_id") or "")
    if not project:
        raise RuntimeError("Gateway operations require project_id for exact replacement admission")
    with VMManager(project_id=project, region=plan.gateway_group.region) as manager:
        services = manager._get_client()
        if services is None:
            raise RuntimeError(
                "Gateway replacement admission requires authoritative Compute discovery"
            )
        for instance in plan.iter_instance_configs():
            current = manager._get_vm_by_name(services, instance.hostname)
            if current is None:
                raise RuntimeError(
                    "Configured gateway is absent; no SSH address fallback is permitted"
                )
            address = manager._vm_public_ip_from_object(current)
            if not address:
                raise RuntimeError("Configured gateway has no authoritative management address")
            instance.external_ip = address
