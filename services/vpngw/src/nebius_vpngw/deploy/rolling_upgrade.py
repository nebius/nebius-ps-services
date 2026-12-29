"""Rolling release transition frontier beside the coordinated stopped-pair owner.

One rolling transaction upgrades the standby in place while the owner forwards,
performs one planned coordinated failover as the only traffic interruption, and
then upgrades the restored former owner. The coordinated and rolling frontiers
reject each other's markers; an interrupted rolling transaction resumes with its
original artifact only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from .apply_diagnostics import DiagnosticFailure, Failure
from .vm_ha_lifecycle import (
    VMHALifecycleMember,
    VMHALifecycleState,
    VMHALifecycleStatus,
    vm_ha_has_unsettled_replacement,
    vm_ha_missing_standby_owner_sequences,
    vm_ha_rolling_owner_binding_key,
    vm_ha_rolling_owner_sequences,
)

AUTHORITY = "rolling-upgrade-authority"
AUTHORITY_SCHEMA = "nebius-vpngw/rolling-upgrade-authority-v1"
TAIL = "rolling-coordinated-tail"
SUPERSEDED_PREFIX = "rolling-upgrade-superseded-"
SUPERSEDED_SCHEMA = "nebius-vpngw/rolling-upgrade-superseded-v1"
SUPERSEDED_CHECKPOINT = "rolling-upgrade-superseded"
SUPERSESSION_REASONS = frozenset(
    {"member-absent", "recreate-requested", "replacement-planned"}
)


class RollingSupersessionUnavailable(DiagnosticFailure, RuntimeError):
    """The rolling marker still owns the transaction and no recovery evidence retires it."""

    first = Failure("planning", "rolling-transition-pinned")
ARTIFACT = "heartbeat-upgrade-artifact"
PREPARE = "prepare-rolling-upgrade"
FINAL = "rolling-final-verify"
RELEASE_RECORD_PREFIX = "runtime-release-record:"
RELEASE_RECORD_SCHEMA = "nebius-vpngw/runtime-release-record-v1"

_DIGEST = re.compile(r"[0-9a-f]{64}")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}")
_PRINTABLE = re.compile(r"[\x20-\x7e]{1,64}")
_LEG_PHASES = ("lock", "stop-writers", "install", "verify")


def leg_effect(role: str, phase: str, node_id: str) -> str:
    """One canonical per-member rolling effect identity."""

    if role not in {"standby", "owner"} or phase not in _LEG_PHASES:
        raise ValueError("rolling upgrade leg effect identity is invalid")
    return f"rolling-{role}-{phase}-{node_id}"


def transfer_effect(standby_node_id: str) -> str:
    return f"rolling-transfer-{standby_node_id}"


def restore_effect(owner_node_id: str) -> str:
    return f"rolling-restore-{owner_node_id}"


def release_record_key(node_id: str) -> str:
    return f"{RELEASE_RECORD_PREFIX}{node_id}"


def release_record(
    *,
    version: str,
    wheel_sha256: str,
    verified_at: str,
    operation_id: str,
) -> str:
    """Serialize one member's verified installed release for the lifecycle."""

    value = {
        "schema": RELEASE_RECORD_SCHEMA,
        "version": version,
        "wheel_sha256": wheel_sha256,
        "verified_at": verified_at,
        "operation_id": operation_id,
    }
    validate_release_record(json.dumps(value, sort_keys=True, separators=(",", ":")))
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def validate_release_record(raw: str) -> dict[str, str]:
    try:
        value = json.loads(raw)
    except ValueError as error:
        raise ValueError("VM-HA release record is invalid") from error
    if (
        not isinstance(value, dict)
        or set(value) != {"schema", "version", "wheel_sha256", "verified_at", "operation_id"}
        or value["schema"] != RELEASE_RECORD_SCHEMA
        or not isinstance(value["version"], str)
        or _PRINTABLE.fullmatch(value["version"]) is None
        or not isinstance(value["wheel_sha256"], str)
        or _DIGEST.fullmatch(value["wheel_sha256"]) is None
        or not isinstance(value["verified_at"], str)
        or _PRINTABLE.fullmatch(value["verified_at"]) is None
        or not isinstance(value["operation_id"], str)
        or _IDENTIFIER.fullmatch(value["operation_id"]) is None
    ):
        raise ValueError("VM-HA release record is invalid")
    return {key: str(item) for key, item in value.items()}


def recorded_releases(state: VMHALifecycleState | None) -> dict[str, dict[str, str]]:
    """Return each member's verified release record keyed by node identifier."""

    if state is None or state.transaction is None:
        return {}
    members = {member.node_id for member in state.members}
    records: dict[str, dict[str, str]] = {}
    for key, value in state.transaction.resource_bindings:
        if not key.startswith(RELEASE_RECORD_PREFIX):
            continue
        node_id = key.removeprefix(RELEASE_RECORD_PREFIX)
        if node_id in members:
            records[node_id] = validate_release_record(value)
    return records


def authority_value(
    *,
    artifact: str,
    owner_node: str,
    standby_node: str,
    wire_capability: str,
    mtls_identity: str,
) -> str:
    value = {
        "schema": AUTHORITY_SCHEMA,
        "artifact": artifact,
        "owner_node": owner_node,
        "standby_node": standby_node,
        "wire_capability": wire_capability,
        "mtls_identity": mtls_identity,
    }
    _validate_authority_mapping(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _validate_authority_mapping(value: Any) -> dict[str, Any]:
    if (
        not isinstance(value, dict)
        or set(value)
        != {"schema", "artifact", "owner_node", "standby_node", "wire_capability", "mtls_identity"}
        or value["schema"] != AUTHORITY_SCHEMA
        or not isinstance(value["artifact"], str)
        or _DIGEST.fullmatch(value["artifact"]) is None
        or not isinstance(value["owner_node"], str)
        or _IDENTIFIER.fullmatch(value["owner_node"]) is None
        or not isinstance(value["standby_node"], str)
        or _IDENTIFIER.fullmatch(value["standby_node"]) is None
        or value["owner_node"] == value["standby_node"]
        or not isinstance(value["wire_capability"], str)
        or _IDENTIFIER.fullmatch(value["wire_capability"]) is None
        or not isinstance(value["mtls_identity"], str)
        or _DIGEST.fullmatch(value["mtls_identity"]) is None
    ):
        raise ValueError("rolling upgrade authority is invalid")
    return value


def authority(state: VMHALifecycleState | None) -> dict[str, Any] | None:
    """Return the validated rolling marker, or None for non-rolling operations."""

    if state is None or state.transaction is None:
        return None
    raw = dict(state.transaction.resource_bindings).get(AUTHORITY)
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except ValueError as error:
        raise ValueError("rolling upgrade authority is invalid") from error
    record = _validate_authority_mapping(value)
    members = {member.node_id for member in state.members}
    if {record["owner_node"], record["standby_node"]} - members:
        raise ValueError("rolling upgrade authority names a foreign member")
    return record


@dataclass(frozen=True)
class RollingProgress:
    """One derived, read-only view of a rolling transaction's leg frontier."""

    authority: dict[str, Any]
    owner_node: str
    standby_node: str
    completed: frozenset[str]
    pending: str | None
    tail: str | None

    @property
    def staged(self) -> bool:
        return {f"stage-{self.owner_node}", f"stage-{self.standby_node}"} <= self.completed

    @property
    def standby_leg_done(self) -> bool:
        return leg_effect("standby", "verify", self.standby_node) in self.completed

    @property
    def transfer_done(self) -> bool:
        return transfer_effect(self.standby_node) in self.completed

    @property
    def restore_done(self) -> bool:
        return restore_effect(self.owner_node) in self.completed

    @property
    def owner_leg_done(self) -> bool:
        return leg_effect("owner", "verify", self.owner_node) in self.completed

    @property
    def final_done(self) -> bool:
        return FINAL in self.completed


def progress(state: VMHALifecycleState) -> RollingProgress:
    record = validate_checkpoint(state)
    tx = state.transaction
    assert tx is not None
    bindings = dict(tx.resource_bindings)
    return RollingProgress(
        authority=record,
        owner_node=record["owner_node"],
        standby_node=record["standby_node"],
        completed=frozenset(tx.completed_effects),
        pending=tx.pending_effect,
        tail=bindings.get(TAIL),
    )


def _coordinated_tail_effects(state: VMHALifecycleState) -> set[str]:
    effects = {
        f"{action}-{member.node_id}"
        for member in state.members
        for action in (
            "install-apply-lock",
            "stop-upgrade-writers",
            "prepare-agent-package",
            "install-owner-adoption",
            "activate",
        )
    }
    return effects | {
        # The tail executor journals the shared heartbeat preparation before
        # its locks, so a crash on that frontier must stay resumable.
        "prepare-heartbeat-upgrade",
        "verify-active-forwarding-and-routes",
        "verify-passive-unlocked-non-forwarding",
    }


def _rolling_effects(record: dict[str, Any]) -> set[str]:
    standby, owner = record["standby_node"], record["owner_node"]
    return (
        {PREPARE, FINAL, transfer_effect(standby), restore_effect(owner)}
        | {leg_effect("standby", phase, standby) for phase in _LEG_PHASES}
        | {leg_effect("owner", phase, owner) for phase in _LEG_PHASES}
    )


def validate_checkpoint(state: VMHALifecycleState) -> dict[str, Any]:
    """Admit resume of one rolling transition and return its validated marker."""

    from .vm_ha_upgrade_recovery import release_started

    tx = state.transaction
    if (
        state.record_version != 4
        or state.status is not VMHALifecycleStatus.ACTIVATING
        or tx is None
        or tx.accepted_cloud_operation_id is not None
        or tx.accepted_cloud_operation_effect is not None
        or tx.replacement_host_recovery is not None
        or len(state.members) != 2
        or not state.allocation_id
    ):
        raise ValueError("rolling upgrade requires an exact rolling checkpoint")
    record = authority(state)
    if record is None:
        raise ValueError("rolling upgrade requires its authority marker")
    bindings = dict(tx.resource_bindings)
    if (
        bindings.get(ARTIFACT) != record["artifact"]
        or "heartbeat-initial-artifact" in bindings
        or vm_ha_has_unsettled_replacement(state)
        or not all(member.compute_id and member.disk_id for member in state.members)
    ):
        raise ValueError("rolling upgrade requires its original retained pair and artifact")
    rolling = _rolling_effects(record)
    allowed = rolling | {f"stage-{member.node_id}" for member in state.members}
    tail = bindings.get(TAIL)
    coordinated = _coordinated_tail_effects(state)
    if tail is not None:
        allowed |= coordinated
    if tx.pending_effect is not None and tx.pending_effect not in allowed:
        raise ValueError("rolling upgrade host frontier is unsafe")
    if tx.observation_guard is not None and tx.pending_effect != transfer_effect(
        record["standby_node"]
    ):
        raise ValueError("rolling upgrade holds an unexpected observation guard")
    completed = set(tx.completed_effects)
    standby, owner = record["standby_node"], record["owner_node"]
    standby_verified = leg_effect("standby", "verify", standby) in completed
    transferred = transfer_effect(standby) in completed
    restored = restore_effect(owner) in completed
    owner_effects = {leg_effect("owner", phase, owner) for phase in _LEG_PHASES}
    owner_started = bool(owner_effects & completed) or tx.pending_effect in owner_effects
    if transferred and not standby_verified:
        raise ValueError("rolling upgrade transferred ownership before standby verification")
    if tail is not None:
        if transferred or restored or owner_started or FINAL in completed:
            raise ValueError("rolling upgrade coordinated tail cannot mix with transfer legs")
    else:
        # Fencing-order invariants: transfer -> restoration -> owner leg -> final.
        if _gated_effects(coordinated) & completed:
            raise ValueError("rolling upgrade cannot mix coordinated stopped-pair effects")
        if restored and not transferred:
            raise ValueError("rolling upgrade restoration started before the transfer settled")
        if owner_started and not restored:
            raise ValueError("rolling upgrade owner leg started before restoration settled")
        if FINAL in completed and leg_effect("owner", "verify", owner) not in completed:
            raise ValueError("rolling upgrade final verification preceded the owner leg")
    sequences = vm_ha_rolling_owner_sequences(bindings)
    if bool(sequences) != transferred or len(sequences) > 1:
        raise ValueError("rolling upgrade owner bindings do not match the transfer frontier")
    if release_started(state) and tail is None:
        raise ValueError("rolling upgrade release frontier requires the coordinated tail")
    return record


def _gated_effects(coordinated: set[str]) -> set[str]:
    """Coordinated effects that must never appear outside the explicit tail.

    Shared per-member package preparation may journal its own effect name from
    inside a rolling leg, so only the lock, adoption, activation and release
    frontier names are exclusive to the stopped-pair mode.
    """

    return {
        effect
        for effect in coordinated
        if not effect.startswith("prepare-agent-package-")
    }


def validate_rolling_effects(
    previous: VMHALifecycleState,
    successor: VMHALifecycleState,
) -> None:
    """Police rolling bindings on one same-operation successor revision.

    Called for every generic same-operation successor; non-rolling operations
    may only add validated per-member release records.
    """

    assert previous.transaction is not None and successor.transaction is not None
    previous_bindings = dict(previous.transaction.resource_bindings)
    successor_bindings = dict(successor.transaction.resource_bindings)
    added = {
        key: value
        for key, value in successor_bindings.items()
        if key not in previous_bindings
    }
    members = {member.node_id for member in successor.members}
    for key, value in added.items():
        if key.startswith(RELEASE_RECORD_PREFIX):
            if key.removeprefix(RELEASE_RECORD_PREFIX) not in members:
                raise ValueError("VM-HA release record names a foreign member")
            validate_release_record(value)
    rolling_added = {
        key for key in added if key in (AUTHORITY, TAIL) or _OWNER_KEY.fullmatch(key)
    }
    if not rolling_added and AUTHORITY not in successor_bindings:
        return
    marker = authority(successor)
    if marker is None:
        raise ValueError("rolling upgrade bindings require the rolling authority marker")
    completed_now = set(successor.transaction.completed_effects) - set(
        previous.transaction.completed_effects
    )
    if TAIL not in successor_bindings:
        # Mode exclusion holds at write time, not only at resume: a
        # marker-bearing transaction may journal coordinated stopped-pair
        # effects only under the disclosed tail.
        journaled_now = set(completed_now)
        pending_effect = successor.transaction.pending_effect
        if pending_effect is not None and pending_effect != previous.transaction.pending_effect:
            journaled_now.add(pending_effect)
        if journaled_now & _gated_effects(_coordinated_tail_effects(successor)):
            raise ValueError(
                "rolling upgrade cannot journal coordinated stopped-pair effects "
                "without the disclosed tail"
            )
    if any(_REPLACEMENT_OWNER_KEY.fullmatch(key) for key in added):
        raise ValueError("rolling upgrade cannot mix standby-replacement ownership bindings")
    if AUTHORITY in added and vm_ha_missing_standby_owner_sequences(previous_bindings):
        raise ValueError("standby replacement ownership precludes a rolling authority marker")
    if AUTHORITY in added and not (
        PREPARE in completed_now or successor.transaction.pending_effect == PREPARE
    ):
        raise ValueError("rolling upgrade authority requires its preparation effect")
    owner_added = sorted(key for key in added if _OWNER_KEY.fullmatch(key))
    if owner_added:
        previous_sequences = vm_ha_rolling_owner_sequences(previous_bindings)
        expected_sequence = (previous_sequences[-1] if previous_sequences else 0) + 1
        expected = {
            vm_ha_rolling_owner_binding_key(kind, expected_sequence)
            for kind in ("instance", "compute", "nic")
        }
        if set(owner_added) != expected or transfer_effect(
            marker["standby_node"]
        ) not in completed_now:
            raise ValueError("rolling upgrade owner bindings require the completed transfer")
    if TAIL in added:
        completed = set(successor.transaction.completed_effects)
        if (
            leg_effect("standby", "verify", marker["standby_node"]) not in completed
            or transfer_effect(marker["standby_node"]) in completed
        ):
            raise ValueError("rolling upgrade coordinated tail requires a verified standby")


_OWNER_KEY = re.compile(r"rolling-[1-9][0-9]*-owner-(?:instance|compute|nic)")
_REPLACEMENT_OWNER_KEY = re.compile(
    r"standby-replacement-[1-9][0-9]*-owner-(?:instance|compute|nic)"
)


def _supersession_evidence(
    previous: VMHALifecycleState, reason: str, evidence: Any
) -> dict[str, Any]:
    """Canonicalize the recovery evidence that justifies retiring the marker."""

    if reason == "member-absent":
        missing = sorted({str(name) for name in (evidence or {}).get("missing", ())})
        names = {member.instance_name for member in previous.members}
        if not missing or not set(missing) <= names:
            raise ValueError("rolling supersession requires the absent member evidence")
        return {"missing": missing}
    return {}


def supersede(
    previous: VMHALifecycleState, *, reason: str, evidence: Any = None
) -> VMHALifecycleState:
    """Retire the rolling authority marker for one evidence-backed recovery.

    The displaced marker stays auditable under an append-only
    rolling-upgrade-superseded-<n> binding; coordinated effects may only be
    journaled after this successor is durable. A committed transfer or a
    disclosed coordinated tail is never superseded.
    """

    tx = previous.transaction
    if tx is None:
        raise ValueError("rolling supersession requires its pending transaction")
    record = authority(previous)
    if record is None:
        raise ValueError("rolling supersession requires the rolling authority marker")
    bindings = dict(tx.resource_bindings)
    if TAIL in bindings:
        raise ValueError("rolling supersession cannot retire a disclosed coordinated tail")
    if (
        transfer_effect(record["standby_node"]) in tx.completed_effects
        or vm_ha_rolling_owner_sequences(bindings)
    ):
        raise ValueError("rolling supersession cannot cross a committed transfer")
    if reason not in SUPERSESSION_REASONS:
        raise ValueError("rolling supersession reason is not admitted")
    canonical = _supersession_evidence(previous, reason, evidence)
    sequence = 1 + sum(1 for key in bindings if key.startswith(SUPERSEDED_PREFIX))
    displaced = bindings.pop(AUTHORITY)
    audit: dict[str, Any] = {
        "schema": SUPERSEDED_SCHEMA,
        "marker": displaced,
        "operation": tx.operation_id,
        "reason": reason,
        "evidence": canonical,
    }
    if tx.pending_effect is not None:
        # A rolling leg intent interrupted by the recovery is rewound with the
        # marker (every effect is crash-resumable); the recovery's own effects
        # must begin from a clean frontier instead of a generic pending-effect
        # refusal. The rewound name stays auditable.
        audit["displaced_pending"] = tx.pending_effect
    bindings[f"{SUPERSEDED_PREFIX}{sequence}"] = json.dumps(
        audit, sort_keys=True, separators=(",", ":")
    )
    after = replace(
        tx,
        predecessor_sha256=previous.record_sha256,
        revision=tx.revision + 1,
        checkpoint=SUPERSEDED_CHECKPOINT,
        pending_effect=None,
        resource_bindings=tuple(sorted(bindings.items())),
    )
    return replace(previous, transaction=after)


def validate_rolling_supersession(
    previous: VMHALifecycleState, successor: VMHALifecycleState
) -> bool:
    """Admit exactly one evidence-backed marker retirement successor."""

    tx = successor.transaction
    if tx is None or tx.checkpoint != SUPERSEDED_CHECKPOINT or previous.transaction is None:
        return False
    bindings = dict(tx.resource_bindings)
    sequence = sum(1 for key in bindings if key.startswith(SUPERSEDED_PREFIX))
    raw = bindings.get(f"{SUPERSEDED_PREFIX}{sequence}")
    if raw is None:
        raise ValueError("rolling supersession lacks its audit record")
    record = json.loads(raw)
    if not isinstance(record, dict) or record.get("schema") != SUPERSEDED_SCHEMA:
        raise ValueError("rolling supersession audit record is invalid")
    expected = supersede(
        previous, reason=record.get("reason", ""), evidence=record.get("evidence")
    )
    if successor != expected:
        raise ValueError("rolling supersession expanded its exact successor authority")
    return True


class RollingTargetPromoted(DiagnosticFailure, RuntimeError):
    """The planned leg target serves as owner, so the leg must not fence it."""

    first = Failure("rolling-leg", "rolling-target-promoted")


ROLES_REFRESHED_PREFIX = "rolling-roles-refreshed-"
ROLES_REFRESHED_SCHEMA = "nebius-vpngw/rolling-roles-refreshed-v1"
ROLES_REFRESHED_CHECKPOINT = "rolling-roles-refreshed"


def refresh_admissible(state: VMHALifecycleState) -> bool:
    """True while no fencing, transfer or tail authority has been exercised.

    The standby leg's own pending lock effect is tolerated: a promotion inside
    the probe-to-lock window releases the guest lock and refuses before the
    effect completes, and the refresh rewinds that pending intent (audited) so
    reruns are never pinned on it.
    """

    record = authority(state)
    tx = state.transaction
    if record is None or tx is None:
        return False
    bindings = dict(tx.resource_bindings)
    if TAIL in bindings or vm_ha_rolling_owner_sequences(bindings):
        return False
    allowed = {PREPARE} | {f"stage-{member.node_id}" for member in state.members}
    if not set(tx.completed_effects) <= allowed:
        return False
    return tx.pending_effect in (None, leg_effect("standby", "lock", record["standby_node"]))


def refresh_roles(
    previous: VMHALifecycleState, *, observation: Any
) -> VMHALifecycleState:
    """Swap the planned leg roles when the cloud already promoted the standby.

    Admitted only before any leg, transfer or tail effect: the refreshed marker
    keeps the artifact, wire capability and mTLS identity, and the displaced
    marker stays auditable under an append-only rolling-roles-refreshed-<n>
    binding.
    """

    tx = previous.transaction
    record = authority(previous)
    if record is None or tx is None:
        raise ValueError("rolling role refresh requires the rolling authority marker")
    if not refresh_admissible(previous):
        raise ValueError("rolling role refresh is admitted only before any leg effect")
    observed = dict(observation or {})
    if set(observed) != {"owner"} or observed.get("owner") != record["standby_node"]:
        raise ValueError("rolling role refresh requires the promoted-standby observation")
    bindings = dict(tx.resource_bindings)
    displaced = bindings[AUTHORITY]
    sequence = 1 + sum(1 for key in bindings if key.startswith(ROLES_REFRESHED_PREFIX))
    bindings[AUTHORITY] = authority_value(
        artifact=record["artifact"],
        owner_node=record["standby_node"],
        standby_node=record["owner_node"],
        wire_capability=record["wire_capability"],
        mtls_identity=record["mtls_identity"],
    )
    audit: dict[str, Any] = {
        "schema": ROLES_REFRESHED_SCHEMA,
        "marker": displaced,
        "operation": tx.operation_id,
        "observation": {"owner": str(observed["owner"])},
    }
    if tx.pending_effect is not None:
        # The guest lock was released (or never installed) before the refresh;
        # the rewound leg intent stays auditable and the swapped legs restart.
        audit["displaced_pending"] = tx.pending_effect
    bindings[f"{ROLES_REFRESHED_PREFIX}{sequence}"] = json.dumps(
        audit, sort_keys=True, separators=(",", ":")
    )
    after = replace(
        tx,
        predecessor_sha256=previous.record_sha256,
        revision=tx.revision + 1,
        checkpoint=ROLES_REFRESHED_CHECKPOINT,
        pending_effect=None,
        resource_bindings=tuple(sorted(bindings.items())),
    )
    return replace(previous, transaction=after)


def validate_rolling_roles_refresh(
    previous: VMHALifecycleState, successor: VMHALifecycleState
) -> bool:
    """Admit exactly one evidence-backed planned-role swap successor."""

    tx = successor.transaction
    if tx is None or tx.checkpoint != ROLES_REFRESHED_CHECKPOINT or previous.transaction is None:
        return False
    bindings = dict(tx.resource_bindings)
    sequence = sum(1 for key in bindings if key.startswith(ROLES_REFRESHED_PREFIX))
    raw = bindings.get(f"{ROLES_REFRESHED_PREFIX}{sequence}")
    if raw is None:
        raise ValueError("rolling role refresh lacks its audit record")
    record = json.loads(raw)
    if not isinstance(record, dict) or record.get("schema") != ROLES_REFRESHED_SCHEMA:
        raise ValueError("rolling role refresh audit record is invalid")
    expected = refresh_roles(previous, observation=record.get("observation"))
    if successor != expected:
        raise ValueError("rolling role refresh expanded its exact successor authority")
    return True


def activation_bindings(
    state: VMHALifecycleState,
    observation: Mapping[str, object],
    expected: dict[str, str],
) -> tuple[dict[str, str], VMHALifecycleMember | None]:
    """Project one exact owner for admission while a controller transfer is pending.

    Do not persist this view. Only the rolling executor can verify the transfer
    and append the successor owner to the lifecycle.
    """
    tx = state.transaction
    if tx is None or not (tx.pending_effect or "").startswith("rolling-transfer-"):
        return expected, None
    record = validate_checkpoint(state)
    standby = record["standby_node"]
    if (
        tx.pending_effect != transfer_effect(standby)
        or tx.observation_guard is not None
        or TAIL in dict(tx.resource_bindings)
        or leg_effect("standby", "verify", standby) not in tx.completed_effects
    ):
        raise ValueError("Rolling transfer has no verified standby")
    shared = observation.get("shared_allocation")
    owner = shared.get("owner") if isinstance(shared, dict) else None
    rows = observation.get("members")
    if (
        not isinstance(shared, dict)
        or shared.get("present") is not True
        or shared.get("allocation_id") != state.allocation_id
        or expected.get("shared-allocation-id") != state.allocation_id
        or not isinstance(owner, dict)
        or not isinstance(rows, list)
        or len(rows) != 2
    ):
        raise ValueError("Rolling transfer requires an assigned shared allocation")
    members = {m.instance_name: m for m in state.members}
    previous = (
        expected.get("shared-allocation-owner-compute"),
        expected.get("shared-allocation-owner-nic"),
    )
    if previous not in {(m.compute_id, m.network_interface_name) for m in members.values()}:
        raise ValueError("Rolling transfer has no retained predecessor")
    selected = None
    for row in rows:
        if not isinstance(row, dict) or row.get("present") is not True:
            raise ValueError("Rolling transfer requires both retained members")
        member = members.pop(str(row.get("instance_name")), None)
        if (
            member is None
            or row.get("compute_id") != member.compute_id
            or row.get("network_interface_name") != member.network_interface_name
        ):
            raise ValueError("Rolling transfer member identity changed")
        aliases = set(member.alias_allocation_ids) - {state.allocation_id}
        if owner.get("compute_id") == member.compute_id:
            if (
                selected is not None
                or owner.get("network_interface_name") != member.network_interface_name
            ):
                raise ValueError("Rolling transfer owner NIC changed")
            selected = member
            aliases.add(state.allocation_id)
        if row.get("aliases") != sorted(aliases):
            raise ValueError("Rolling transfer alias ownership is inconsistent")
    if selected is None:
        raise ValueError("Rolling transfer owner is outside the retained pair")
    return {
        **expected,
        "shared-allocation-owner-compute": selected.compute_id,
        "shared-allocation-owner-nic": selected.network_interface_name,
    }, selected


def rolling_drift_window(state: VMHALifecycleState) -> bool:
    """True when controller-owned cloud drift is tolerable for this transaction.

    The rolling executor journals its effects without refreshing the
    transaction's trusted observation, so once the marker owns a non-TAIL
    transaction the controller-owned surfaces (ownership, member power
    states, aliases and managed routes) may legitimately differ from that
    observation at any resume: before the legs through an automatic failover
    (the role refresh recovers it), during them through auto-healing, and
    permanently after the transfer. Under the disclosed coordinated tail the
    pair is fenced, no controller-driven movement is legitimate, and the
    strict comparison holds. Narrowing this window further requires
    observation-refresh machinery the effects do not have today.
    """

    tx = state.transaction
    if authority(state) is None or tx is None:
        return False
    return TAIL not in dict(tx.resource_bindings)
