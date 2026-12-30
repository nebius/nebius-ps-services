"""Exact retained or created member lineage for the outer apply receipt."""

from __future__ import annotations

import re
from typing import Any

from .apply_diagnostics import ProvisioningObservationChanged
from .vm_ha_lifecycle import (
    VMHALifecycleMember,
    VMHALifecycleState,
    VMHALifecycleStatus,
    vm_ha_effective_resource_bindings,
    vm_ha_failed_passive_bootstrap_effect,
    vm_ha_missing_standby_replacement_effect,
    vm_ha_passive_replacement_binding_key,
    vm_ha_passive_replacement_cycles,
    vm_ha_passive_replacement_effect,
)


def intent(members: tuple, *, created: set[str], replacement: Any = None) -> dict:
    result = {}
    for member in members:
        name = member.instance_name
        selected = {
            "node_id": member.node_id,
            "instance_index": member.instance_index,
            "role": member.role,
            "kind": "created" if name in created else "retained",
            "compute_id": member.compute_id,
            "disk_id": member.disk_id,
        }
        if replacement is not None and name == replacement.target_instance_name:
            selected.update(
                kind="replacement",
                cycle=replacement.replacement_cycle,
                approval=replacement.approval_digest,
                compute_id=replacement.retired_compute_id,
                disk_id=replacement.retired_disk_id,
            )
        elif selected["kind"] == "retained" and not (member.compute_id and member.disk_id):
            raise RuntimeError("Retained HA member lacks exact Compute and disk identities")
        result[name] = selected
    return result


def targets(members: dict) -> tuple[str, ...]:
    return tuple(
        sorted(
            value["compute_id"] if value["kind"] == "retained" else "create:" + value["node_id"]
            for value in members.values()
        )
    )


def verify_members(
    state: VMHALifecycleState, expected: dict, *, terminal_provisioning: bool = False
) -> bool:
    """Creation receipts prove lineage; they never prove current cloud readiness."""
    tx = state.transaction
    if tx is None or tx.pending_effect or tx.accepted_cloud_operation_id or tx.observation_guard:
        return False
    return verify_lineage(state, expected, terminal_provisioning=terminal_provisioning)


def _failed_passive_chain(
    state: VMHALifecycleState, member: VMHALifecycleMember, cycles: tuple[int, ...]
) -> bool:
    """Check every authorized successor from the original creation to the live pair."""
    tx = state.transaction
    if state.record_version != 4 or tx is None:
        return False
    name = member.instance_name
    raw = dict(tx.resource_bindings)
    previous = raw.get(f"compute:{name}"), raw.get(f"disk:{name}")
    if not all(previous) or f"provision-{name}-boot-disk" not in tx.completed_effects:
        return False
    approvals = {tx.approval_digest}
    seen = set(previous)
    for ordinal, cycle in enumerate(cycles, start=1):
        fields = {
            kind: raw.get(vm_ha_passive_replacement_binding_key(kind, name, cycle), "")
            for kind in ("approval", "retired-compute", "retired-disk", "compute", "disk")
        }
        approval = fields["approval"]
        created = fields["compute"], fields["disk"]
        if (
            cycle != ordinal
            or not re.fullmatch(r"[0-9a-f]{64}", approval)
            or approval in approvals
            or previous != (fields["retired-compute"], fields["retired-disk"])
            or not all(created)
            or created[0] == created[1]
            or seen.intersection(created)
            or vm_ha_failed_passive_bootstrap_effect(name, cycle) not in tx.completed_effects
            or any(
                vm_ha_passive_replacement_effect(name, cycle, action) not in tx.completed_effects
                for action in (
                    "intent",
                    "delete-compute",
                    "delete-boot-disk",
                    "create-boot-disk",
                    "create-compute",
                )
            )
        ):
            return False
        approvals.add(approval)
        seen.update(created)
        previous = created
    return previous == (member.compute_id, member.disk_id)


def require_provisioning_attachments(
    manager: Any,
    plan: dict,
    state: VMHALifecycleState,
    replacement: tuple[str, str] | None = None,
) -> dict:
    """Verify unchanged NIC policy against the exact terminal provisioning members."""
    from . import security_group_apply as attachments

    members = {member.instance_name: member for member in state.members}
    before = plan["members"]
    # Only a live replacement may have seen a retired VM or the gap between
    # deletion and creation. An ACTIVE resume must see the final pair twice.
    expected = dict(before)
    if replacement is not None:
        name, approval = replacement
        passive = members.get(name)
        tx = state.transaction
        raw = dict(tx.resource_bindings) if tx else {}
        cycles = vm_ha_passive_replacement_cycles(raw, name)
        if (
            tx is None
            or tx.pending_effect
            or tx.accepted_cloud_operation_id
            or tx.observation_guard
            or passive is None
            or passive.role != "passive"
            or not cycles
            or raw.get(vm_ha_passive_replacement_binding_key("approval", name, cycles[-1]))
            != approval
            or not _failed_passive_chain(state, passive, cycles)
        ):
            raise ProvisioningObservationChanged(
                "Security Group verification lacks an approved passive successor"
            )
        retired = raw[vm_ha_passive_replacement_binding_key("retired-compute", name, cycles[-1])]
        if name not in before:
            # Both gateway NICs share the approved subnet and group policy.
            # Use the retained member's preflight evidence across the gap.
            active = next(m.instance_name for m in state.members if m.role == "active")
            if active in before:
                expected[name] = {**before[active], "compute_id": passive.compute_id}
        elif before[name]["compute_id"] == retired:
            expected[name] = {**before[name], "compute_id": passive.compute_id}

    current = attachments.inspect_plan(manager, tuple(members), tuple(plan["desired_ids"]))
    if (
        state.status is not VMHALifecycleStatus.ACTIVE
        or set(expected) != set(members)
        or set(current["members"]) != set(members)
        or attachments.changed(current)
        or attachments.changed(plan)
    ):
        raise ProvisioningObservationChanged("Security Group member inventory or membership changed")
    for hostname, member in members.items():
        observed = current["members"][hostname]
        if observed["compute_id"] != member.compute_id:
            raise ProvisioningObservationChanged(
                "Security Group verification found a foreign Compute instance"
            )
        nics = observed["before"]
        if (
            len(nics) != 1
            or nics[0]["name"] != member.network_interface_name
            or nics[0]["subnet_id"] != member.network_interface_subnet_id
            or observed != expected[hostname]
        ):
            raise ProvisioningObservationChanged("Security Group plan drifted during provisioning")
    return current


def verify_lineage(
    state: VMHALifecycleState, expected: dict, *, terminal_provisioning: bool = False
) -> bool:
    """Prove completed creation separately from the current host-only frontier."""
    tx = state.transaction
    if tx is None or tx.accepted_cloud_operation_id or tx.observation_guard:
        return False
    actual = {member.instance_name: member for member in state.members}
    if set(actual) != set(expected):
        return False
    raw = dict(tx.resource_bindings)
    effective = vm_ha_effective_resource_bindings(raw)
    for name, desired in expected.items():
        member = actual[name]
        if not member.binding_complete or any(
            getattr(member, key) != desired[key] for key in ("node_id", "instance_index", "role")
        ):
            return False
        if any(
            effective.get(f"{kind}:{name}") != value
            for kind, value in (("compute", member.compute_id), ("disk", member.disk_id))
        ):
            return False
        if desired["kind"] == "retained":
            if (member.compute_id, member.disk_id) != (desired["compute_id"], desired["disk_id"]):
                return False
        elif desired["kind"] == "created":
            if f"provision-{name}-compute" not in tx.completed_effects:
                return False
            cycles = vm_ha_passive_replacement_cycles(raw, name)
            if not cycles:
                # Retired bindings can change the effective identity even when
                # all cycle approvals are absent. Only the original pair is valid.
                if (member.compute_id, member.disk_id) != (
                    raw.get(f"compute:{name}"),
                    raw.get(f"disk:{name}"),
                ):
                    return False
            elif not (
                terminal_provisioning
                and member.role == "passive"
                and _failed_passive_chain(state, member, cycles)
            ):
                return False
        elif desired["kind"] == "replacement":
            cycle = desired["cycle"]
            cycles = vm_ha_passive_replacement_cycles(raw, name)
            if not cycles or cycles[-1] != cycle:
                return False
            for kind, value in (
                ("approval", desired["approval"]),
                ("retired-compute", desired["compute_id"]),
                ("retired-disk", desired["disk_id"]),
                ("compute", member.compute_id),
                ("disk", member.disk_id),
            ):
                if raw.get(vm_ha_passive_replacement_binding_key(kind, name, cycle)) != value:
                    return False
            if (
                vm_ha_missing_standby_replacement_effect(name, cycle, "create-compute")
                not in tx.completed_effects
            ):
                return False
        else:
            return False
    return True
