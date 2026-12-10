"""Rootfs transition planning for protected Soperator upgrades."""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from typing import Any

from .soperator_failures import SoperatorSafetyPauseError
from .soperator_jail_mounts import (
    apply_jail_persistent_mount_values,
    jail_rootfs_active_source,
)
from .soperator_jail_protection import prepare_disposable_passive_generation
from .soperator_populate_jail import (
    active_passive_jail_rootfs_slots,
    switch_active_passive_jail_rootfs_values,
)


def _follow_active_rootfs(values: dict[str, Any], *, previous_pvc: str, active_pvc: str) -> None:
    """Move a bound ActiveChecks jail volume with the active rootfs claim.

    Rendered configuration carries the health checks bound to the claim that was
    active when it was rendered; after a slot switch that claim is the old one.
    """
    checks = values.get("soperator-activechecks")
    container = checks.get("jobContainer") if isinstance(checks, dict) else None
    volumes = container.get("volumes") if isinstance(container, dict) else None
    for volume in volumes if isinstance(volumes, list) else ():
        claim = volume.get("persistentVolumeClaim") if isinstance(volume, dict) else None
        if (
            isinstance(claim, dict)
            and volume.get("name") == "jail"
            and claim.get("claimName") == previous_pvc
        ):
            claim["claimName"] = active_pvc


def plan_soperator_rootfs_transition(
    current_values: Mapping[str, Any],
    *,
    target_ref: str,
    layout: str,
    legacy_pvc_resolver: Callable[[], str],
) -> tuple[dict[str, Any], dict[str, object]]:
    """Plan the first release transition from one canonical active-rootfs source."""

    current_active_source = jail_rootfs_active_source(current_values)
    if current_active_source == "slot":
        current_values, allocated = prepare_disposable_passive_generation(current_values)
        current_slots = active_passive_jail_rootfs_slots(current_values)
        live_jail_pvc = current_slots.active_pvc
        switched_values = switch_active_passive_jail_rootfs_values(current_values)
        switched_rootfs = switched_values.get("jailRootfs")
        switched_rootfs_map = switched_rootfs if isinstance(switched_rootfs, dict) else {}
        switched_adoption = switched_rootfs_map.setdefault("adoption", {})
        if not isinstance(switched_adoption, dict):
            raise RuntimeError("protected Soperator jailRootfs adoption is invalid")
        switched_adoption["activeSource"] = "slot"
        switched_adoption["rollbackSource"] = "slot"
        switched_adoption.pop("legacyPvcName", None)
        switched_slots = active_passive_jail_rootfs_slots(switched_values)
        _follow_active_rootfs(
            switched_values, previous_pvc=live_jail_pvc, active_pvc=switched_slots.active_pvc
        )
        return switched_values, {
            "currentActiveSource": "slot",
            "currentActiveSlot": current_slots.active_slot,
            "currentInactiveSlot": current_slots.passive_slot,
            "desiredActiveSlot": switched_slots.active_slot,
            "livePvcName": live_jail_pvc,
            "targetPvcName": switched_slots.active_pvc,
            "recycleInactiveSlot": not allocated,
        }

    live_jail_pvc = str(legacy_pvc_resolver() or "").strip()
    if not live_jail_pvc:
        raise RuntimeError("protected Soperator live legacy jail PVC is empty")
    adopted_values = apply_jail_persistent_mount_values(
        current_values,
        target_ref=target_ref,
        layout=layout,
        legacy_active_source=True,
    )
    jail_rootfs = adopted_values.setdefault("jailRootfs", {})
    if not isinstance(jail_rootfs, dict):
        raise RuntimeError("protected Soperator jailRootfs values are invalid")
    adoption = jail_rootfs.setdefault("adoption", {})
    if not isinstance(adoption, dict):
        raise RuntimeError("protected Soperator jailRootfs adoption is invalid")
    adoption["legacyPvcName"] = live_jail_pvc
    switched_values = switch_active_passive_jail_rootfs_values(adopted_values)
    adopted_slots = active_passive_jail_rootfs_slots(adopted_values)
    switched_slots = active_passive_jail_rootfs_slots(switched_values)
    _follow_active_rootfs(
        switched_values, previous_pvc=live_jail_pvc, active_pvc=switched_slots.active_pvc
    )
    return switched_values, {
        "currentActiveSource": "legacy-rootfs",
        "currentActiveSlot": "legacy-rootfs",
        "currentInactiveSlot": adopted_slots.passive_slot,
        "desiredActiveSlot": switched_slots.active_slot,
        "livePvcName": live_jail_pvc,
        "targetPvcName": switched_slots.active_pvc,
        "recycleInactiveSlot": False,
    }


def recover_soperator_rootfs_transition(
    current_values: Mapping[str, Any],
    transition: Mapping[str, object],
    *,
    target_ref: str,
    layout: str,
) -> dict[str, Any]:
    """Reconstruct the admitted allocation, or accept its already activated target."""
    live_pvc = str(transition.get("livePvcName") or "").strip()
    desired_slot = str(transition.get("desiredActiveSlot") or "").strip()
    target_pvc = str(transition.get("targetPvcName") or "").strip()
    if not live_pvc or not desired_slot or not target_pvc:
        raise SoperatorSafetyPauseError("The active Soperator rootfs slot transition is incomplete")
    source = jail_rootfs_active_source(current_values)
    slots = active_passive_jail_rootfs_slots(current_values)
    if source == "slot" and slots.active_slot == desired_slot:
        switched = copy.deepcopy(dict(current_values))
        _follow_active_rootfs(switched, previous_pvc=live_pvc, active_pvc=target_pvc)
    else:
        # Reuse admission's planner: a retained passive slot may need a new
        # physical generation before it can become the active logical slot.
        switched, reconstructed = plan_soperator_rootfs_transition(
            current_values,
            target_ref=target_ref,
            layout=layout,
            legacy_pvc_resolver=lambda: live_pvc,
        )
        if reconstructed != dict(transition):
            raise SoperatorSafetyPauseError("The active Soperator rootfs slot transition changed")
    switched_slots = active_passive_jail_rootfs_slots(switched)
    if switched_slots.active_slot != desired_slot or switched_slots.active_pvc != target_pvc:
        raise SoperatorSafetyPauseError("The active Soperator desired rootfs slot identity changed")
    return switched
