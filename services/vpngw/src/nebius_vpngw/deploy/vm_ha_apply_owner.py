"""Pre-fence apply-owner re-check for the coordinated VM-HA stopped-pair path.

Activation resolves the shared-alias owner once, from the owner binding the
final provisioning proof froze into the ACTIVATING transaction. Staging and
package planning run between that proof and the first fencing effect, so an
automatic failover can land in between. Before any apply lock, writer stop or
owner-adoption marker, the coordinated path re-reads the cloud owner and
refuses a changed one with a typed cause, mirroring the rolling legs' refusal
to fence a member that is no longer passive under the expected owner.

While no fencing effect exists, the refusal first persists one validated owner
refresh: the transaction rebinds the observed owner and its trusted cloud
proof, keeps the displaced owner in an append-only audit record, and a plain
rerun of apply re-plans against the current owner. The refresh never moves the
shared allocation; promotion keeps its own former-owner-Stopped and
candidate-allocation proofs.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any

from .apply_diagnostics import DiagnosticFailure, Failure
from .vm_ha_lifecycle import (
    VMHALifecycleState,
    VMHALifecycleStatus,
    normalize_vm_ha_observation,
    vm_ha_activation_effect_is_host_only,
    vm_ha_effective_resource_bindings,
    vm_ha_missing_standby_owner_sequences,
    vm_ha_observation_changed_paths,
    vm_ha_rolling_owner_sequences,
)

REFRESHED_PREFIX = "activation-owner-refreshed-"
REFRESHED_SCHEMA = "nebius-vpngw/vm-ha-activation-owner-refreshed-v1"
REFRESHED_CHECKPOINT = "activation-owner-refreshed"

# Journal-only intent recorded before the first lock; it fences nothing.
_PRE_FENCE_HOST_EFFECTS = frozenset({"prepare-heartbeat-upgrade"})
# Bindings of a transition that already owns the pair's ownership or tables.
_FOREIGN_AUTHORITY_PREFIXES = (
    "rolling-",
    "standby-replacement-",
    "enforced-route-cutover",
    "enforced-route-preparation",
    "enforced-route-lock:",
)
# The controller-owned ownership surface. The exact displaced Compute state
# transition is admitted separately after member identity and alias checks.
_OWNER_SURFACE = re.compile(
    r"/shared_allocation/(?:owner(?:/compute_id|/network_interface_name)?|resource_revision)"
    r"|/members/[0-9]+/(?:aliases(?:/[0-9]+)?|compute_revision)"
)

Owner = tuple[str, str]


class ApplyOwnerChanged(DiagnosticFailure, RuntimeError):
    """The cloud owner moved after the activation proof and before any fencing effect."""

    first = Failure("activation-owner", "apply-owner-changed")


def _normalized(observation: object) -> tuple[tuple[str, str], ...]:
    # The validator re-derives from the persisted, already-normalized leaves.
    if isinstance(observation, tuple):
        return observation
    return normalize_vm_ha_observation(observation)


def _leaf(leaves: dict[str, str], path: str) -> Any:
    raw = leaves.get(path)
    return None if raw is None else json.loads(raw)


def observed_owner(observation: object) -> Owner | None:
    """Return the exact shared-allocation owner NIC from one cloud observation."""

    leaves = dict(_normalized(observation))
    compute = _leaf(leaves, "/shared_allocation/owner/compute_id")
    nic = _leaf(leaves, "/shared_allocation/owner/network_interface_name")
    if not compute or not nic:
        return None
    return str(compute), str(nic)


def bound_owner(state: VMHALifecycleState) -> Owner:
    """Return the owner the transaction currently binds activation to."""

    if state.transaction is None:
        raise ValueError("VM-HA activation owner requires a transaction")
    bindings = vm_ha_effective_resource_bindings(dict(state.transaction.resource_bindings))
    compute = bindings.get("shared-allocation-owner-compute")
    nic = bindings.get("shared-allocation-owner-nic")
    if not compute or not nic:
        raise ValueError("VM-HA activation owner binding is incomplete")
    return compute, nic


def refresh_blocker(state: VMHALifecycleState) -> str | None:
    """Return why the saved activation cannot adopt a moved owner, or None.

    Admitted only while no fencing, rolling, replacement or route-table
    authority has been exercised: completed host effects are limited to
    staging and the journal-only upgrade intent, with no pending effect.
    """

    tx = state.transaction
    if (
        state.record_version != 4
        or state.status is not VMHALifecycleStatus.ACTIVATING
        or tx is None
    ):
        return "the lifecycle is not a v4 ACTIVATING transaction"
    if (
        tx.pending_effect is not None
        or tx.observation_guard is not None
        or tx.accepted_cloud_operation_id is not None
        or tx.replacement_host_recovery is not None
    ):
        return "an effect is still pending in the saved activation"
    bindings = dict(tx.resource_bindings)
    if (
        any(key.startswith(_FOREIGN_AUTHORITY_PREFIXES) for key in bindings)
        or vm_ha_missing_standby_owner_sequences(bindings)
        or vm_ha_rolling_owner_sequences(bindings)
    ):
        return "another transition already owns this activation"
    staged = {f"stage-{member.node_id}" for member in state.members}
    if any(
        vm_ha_activation_effect_is_host_only(effect)
        and effect not in staged
        and effect not in _PRE_FENCE_HOST_EFFECTS
        for effect in tx.completed_effects
    ):
        return "a fencing or activation effect already completed"
    return None


def refresh_owner(previous: VMHALifecycleState, *, observation: object) -> VMHALifecycleState:
    """Rebind a moved cloud owner before any fencing effect.

    The successor is a pure function of the predecessor and the normalized
    observation, so the lifecycle validator re-derives it exactly.
    """

    blocker = refresh_blocker(previous)
    if blocker is not None:
        raise ValueError(f"VM-HA activation owner refresh is not admitted: {blocker}")
    tx = previous.transaction
    assert tx is not None
    normalized = _normalized(observation)
    leaves = dict(normalized)
    displaced = bound_owner(previous)
    current = observed_owner(normalized)
    if current is None or current == displaced:
        raise ValueError("VM-HA activation owner refresh requires a changed exact cloud owner")
    if _leaf(leaves, "/shared_allocation/allocation_id") != previous.allocation_id:
        raise ValueError("VM-HA activation owner refresh shared allocation changed")
    indexes = {
        _leaf(leaves, path): path.split("/")[2]
        for path in leaves
        if re.fullmatch(r"/members/[0-9]+/instance_name", path)
    }
    members = []
    owners = 0
    prior_leaves = dict(tx.observation)
    stopped_owner_paths: set[str] = set()
    for member in previous.members:
        found = indexes.get(member.instance_name)
        if found is None or _leaf(leaves, f"/members/{found}/present") is not True:
            raise ValueError("VM-HA activation owner refresh requires both exact members")
        index: str = found

        def observed(field: str, *, index: str = index) -> str:
            return str(_leaf(leaves, f"/members/{index}/{field}") or "")

        if (
            observed("compute_id"),
            observed("network_interface_name"),
        ) != (member.compute_id, member.network_interface_name):
            raise ValueError("VM-HA activation owner refresh member identity changed")
        aliases = tuple(
            sorted(
                str(_leaf(leaves, path))
                for path in leaves
                if re.fullmatch(rf"/members/{index}/aliases/[0-9]+", path)
            )
        )
        owner = (member.compute_id, member.network_interface_name) == current
        owners += owner
        if aliases != ((previous.allocation_id,) if owner else ()):
            raise ValueError("VM-HA activation owner refresh alias placement is not exact")
        state_path = f"/members/{index}/state"
        compute_state = _leaf(leaves, state_path)
        if owner and compute_state != "running":
            raise ValueError("VM-HA activation owner refresh requires the current owner running")
        if (member.compute_id, member.network_interface_name) == displaced:
            if compute_state not in ("running", "stopped"):
                raise ValueError(
                    "VM-HA activation owner refresh requires the displaced owner running or stopped"
                )
            if _leaf(prior_leaves, state_path) == "running" and compute_state == "stopped":
                stopped_owner_paths.add(state_path)
        revision = observed("compute_revision")
        if revision != member.compute_revision:
            try:
                advanced = int(revision) > int(member.compute_revision)
            except ValueError:
                advanced = False
            if not advanced:
                raise ValueError("VM-HA activation owner refresh member revision did not advance")
        members.append(replace(member, alias_allocation_ids=aliases, compute_revision=revision))
    if owners != 1:
        raise ValueError("VM-HA activation owner refresh owner is not an exact member NIC")
    unexpected = sorted(
        path
        for path in vm_ha_observation_changed_paths(tx.observation, normalized)
        if not _OWNER_SURFACE.fullmatch(path) and path not in stopped_owner_paths
    )
    if unexpected:
        raise ValueError(
            "VM-HA activation owner refresh observed cloud drift beyond ownership at: "
            + ", ".join(unexpected)
        )
    bindings = dict(tx.resource_bindings)
    sequence = 1 + sum(1 for key in bindings if key.startswith(REFRESHED_PREFIX))
    bindings["shared-allocation-owner-compute"], bindings["shared-allocation-owner-nic"] = current
    bindings[f"{REFRESHED_PREFIX}{sequence}"] = json.dumps(
        {
            "schema": REFRESHED_SCHEMA,
            "operation": tx.operation_id,
            "displaced_owner": {
                "compute_id": displaced[0],
                "network_interface_name": displaced[1],
            },
            "owner": {"compute_id": current[0], "network_interface_name": current[1]},
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    after = replace(
        tx,
        predecessor_sha256=previous.record_sha256,
        revision=tx.revision + 1,
        checkpoint=REFRESHED_CHECKPOINT,
        resource_bindings=tuple(sorted(bindings.items())),
        observation=normalized,
    )
    first, second = members
    return replace(previous, members=(first, second), transaction=after)


def validate_successor(previous: VMHALifecycleState, successor: VMHALifecycleState) -> bool:
    """Admit exactly one evidence-backed owner refresh; refuse forged audit records."""

    tx = successor.transaction
    if tx is None or previous.transaction is None:
        return False
    before = {key for key, _ in previous.transaction.resource_bindings}
    added = {
        key
        for key, _ in tx.resource_bindings
        if key.startswith(REFRESHED_PREFIX) and key not in before
    }
    if tx.checkpoint != REFRESHED_CHECKPOINT:
        if added and tx.operation_id == previous.transaction.operation_id:
            raise ValueError("VM-HA activation owner refresh record lacks its exact transition")
        return False
    expected = refresh_owner(previous, observation=tx.observation)
    if successor != expected:
        raise ValueError("VM-HA activation owner refresh expanded its exact successor authority")
    return True


def require_unchanged(journal: Any, observation: object, *, node_ids: dict[Owner, str]) -> None:
    """Refuse a moved cloud owner before any fencing effect.

    When the saved activation admits it, persist the owner refresh first so a
    plain rerun re-plans against the current owner.
    """

    displaced = bound_owner(journal.state)
    current = observed_owner(observation)
    if current == displaced:
        return
    moved = f"from {node_ids.get(displaced, displaced[0])} to " + (
        node_ids.get(current, current[0]) if current is not None else "no member"
    )
    blocker = refresh_blocker(journal.state)
    if blocker is None and current is None:
        blocker = "the shared allocation has no current owner"
    if blocker is None:
        try:
            refreshed = refresh_owner(journal.state, observation=observation)
        except ValueError as error:
            blocker = str(error).removeprefix("VM-HA activation owner refresh ")
        else:
            journal.transition(refreshed)
            raise ApplyOwnerChanged(
                f"VM-HA shared allocation owner moved {moved} after the activation "
                "proof; no apply lock, writer stop or owner-adoption marker was "
                "installed. The saved activation now binds the current owner: rerun "
                "the same apply to re-plan against it."
            )
    raise ApplyOwnerChanged(
        f"VM-HA shared allocation owner moved {moved} after the activation proof; "
        "no apply lock, writer stop or owner-adoption marker was installed. The "
        f"saved activation cannot adopt the new owner because {blocker}, so a rerun "
        "reports checkpoint-binding-changed until the cloud owner is again "
        f"{node_ids.get(displaced, displaced[0])}; run status to confirm the pair "
        "settled before rerunning apply."
    )
