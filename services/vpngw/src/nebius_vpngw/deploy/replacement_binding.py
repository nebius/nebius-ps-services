"""Admission of ordinary operations while a logical member is being replaced."""

from __future__ import annotations

from typing import Any

from ..nebius_pagination import collect_nebius_pages, nebius_resource_id
from .replacement_cloud import LOGICAL_LABEL, ROLE_LABEL, TRANSACTION_LABEL


class ReplacementPending(RuntimeError):
    """A pending logical binding must never fall back to a configured address."""


def admit(instance: Any, logical_name: str) -> None:
    labels = dict(getattr(instance.metadata, "labels", {}) or {})
    operation = labels.get(TRANSACTION_LABEL)
    if not operation:
        return
    if (
        labels.get(LOGICAL_LABEL) != logical_name
        or labels.get(ROLE_LABEL) != "active"
        or instance.metadata.name != logical_name
    ):
        raise ReplacementPending(
            "Gateway replacement is pending; preserve resources and use apply --resume-replacement PATH"
        )


def owns_retired_ha_primary(state: Any, allocation: Any) -> bool:
    """A staged HA replacement leaves the old static reservation detached.

    The configured name belongs to the source. The successor's primary is
    assigned by Compute and disappears with that VM. Require the complete
    replacement receipt to connect the source ID to this exact lifecycle.
    """
    from .replacement import Journal
    from .vm_ha_cloud import allocation_observation
    from .vm_ha_lifecycle import VMHALifecycleState, VMHALifecycleStatus
    from .vm_ha_prepared_replacement import KIND, PREFIX

    if state is None or state.status is not VMHALifecycleStatus.ACTIVE:
        return False
    operation = state.transaction
    if (
        operation is None
        or operation.approval_kind != KIND
        or operation.checkpoint != PREFIX + "complete"
    ):
        return False
    snapshot = Journal(state.project_id, state.gateway_name).snapshot()
    tx = snapshot.get("transaction") if snapshot else None
    if (
        not tx
        or tx["phase"] != "complete"
        or tx["approval"] != operation.approval_digest
        or tx["plan"]["operation_id"] != operation.operation_id
        or not tx["plan"]["vm_ha"]
        or (tx["results"].get("ha-lifecycle") or [None])[-1] != state.to_dict()
    ):
        return False
    source = VMHALifecycleState.from_dict(tx["plan"]["ha"]["lifecycle"])
    metadata = allocation.metadata
    if (
        source.record_sha256 != operation.current_state_digest
        or metadata.parent_id != state.project_id
        or not allocation.status.static
        or allocation_observation(metadata.id, allocation).owner is not None
    ):
        return False
    for member in source.members:
        if metadata.name != f"{member.instance_name}-eth0-private-ip":
            continue
        return (
            member.network_interface_name == "eth0"
            and member.primary_allocation_id == metadata.id
            and member.network_interface_subnet_id == allocation.spec.ipv4_private.subnet_id
            and any(
                item["logical_name"] == member.instance_name
                and item["compute_id"] == member.compute_id
                and item["primary_allocations"] == [metadata.id]
                for item in tx["plan"]["members"]
            )
        )
    return False


def admit_absence(sdk: Any, project: str, logical_name: str) -> None:
    """A rename gap must never be mistaken for authorization to create a VM."""
    from nebius.api.nebius.compute.v1 import InstanceServiceClient, ListInstancesRequest

    instances: Any = collect_nebius_pages(
        lambda token: InstanceServiceClient(sdk).list(
            ListInstancesRequest(parent_id=project, page_token=token, page_size=100)
        ),
        context="Replacement logical member",
        item_identity=nebius_resource_id,
    )
    for instance in instances:
        if instance.metadata.labels.get(LOGICAL_LABEL) == logical_name:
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
        sdk = manager._get_client()
        if sdk is None:
            raise RuntimeError(
                "Gateway replacement admission requires authoritative Compute discovery"
            )
        for instance in plan.iter_instance_configs():
            current = manager._get_vm_by_name(sdk, instance.hostname)
            if current is None:
                raise RuntimeError(
                    "Configured gateway is absent; no SSH address fallback is permitted"
                )
            address = manager._vm_public_ip_from_object(current)
            if not address:
                raise RuntimeError("Configured gateway has no authoritative management address")
            instance.external_ip = address
