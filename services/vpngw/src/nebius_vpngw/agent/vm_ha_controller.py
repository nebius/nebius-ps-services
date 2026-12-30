"""Deterministic, fail-closed policy for two-node VM HA.

The policy consumes already authenticated peer state and authoritative cloud
observations.  It returns at most one idempotent external action.  A caller
must durably persist ``decision.checkpoint`` before executing that action and
persist the next checkpoint after its authoritative postcondition is observed.
Peer state and checkpoints are deliberately never cloud-ownership authority.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum
from typing import Protocol

from nebius_vpngw.agent.vm_ha.models import DigestSet, PeerHeartbeat
from nebius_vpngw.faults import FaultCategory

# A serving owner holds a proven BGP-learned route change because the two
# members disagree; the VPC routes keep the last published set until an
# operator reconciles the pair (the agent logs it and CLI status reports it).
OWNER_ROUTE_REFRESH_DEFERRED_MEMBER_MISMATCH = "owner-route-refresh-deferred-member-mismatch"
# A serving owner's in-place route refresh failed; it keeps forwarding on the
# last published VPC routes, holds no pending action (so apply is admitted) and
# retries with backoff. The agent journals the failure and CLI status reports it.
OWNER_ROUTE_REFRESH_DEFERRED = "owner-route-refresh-deferred"


class HAState(str, Enum):
    NORMAL = "normal"
    SUSPECT = "suspect"
    FENCING = "fencing"
    OWNERSHIP_TRANSFER = "ownership-transfer"
    PROMOTING = "promoting"
    ACTIVE = "active"
    DEGRADED_PATH = "degraded-path"
    REPAIRING = "repairing"
    REPAIR_EXHAUSTED = "repair-exhausted"
    DEGRADED = "degraded"
    BLOCKED = "blocked"


class ConfiguredRole(str, Enum):
    ACTIVE = "active"
    PASSIVE = "passive"


class TransferIntent(str, Enum):
    """One typed transfer trigger, independent of execution state."""

    PLANNED_FAILOVER = "planned-failover"
    PLANNED_FAILBACK = "planned-failback"
    AUTOMATIC_FAILOVER = "automatic-failover"
    APPLY_OWNER_ADOPTION = "apply-owner-adoption"


class ComputeState(str, Enum):
    STOPPED = "stopped"
    RUNNING = "running"
    STOPPING = "stopping"
    TRANSITIONAL = "transitional"
    ERROR = "error"
    UNKNOWN = "unknown"


class DataPlaneMode(str, Enum):
    BLOCKED = "blocked"
    PASSIVE = "passive"
    ORIGINATING = "originating"
    ACTIVE = "active"


class ActionKind(str, Enum):
    INSTALL_COLD_START_GUARD = "install-cold-start-guard"
    ENTER_PASSIVE = "enter-passive"
    DISABLE_ACTIVE = "disable-active"
    REPAIR_LOCAL_DATAPLANE = "repair-local-dataplane"
    STOP_FORMER_OWNER = "stop-former-owner"
    DETACH_FORMER_ATTACHMENT = "detach-former-attachment"
    DETACH_CANDIDATE_FOR_REPROOF = "detach-candidate-for-reproof"
    ATTACH_CANDIDATE = "attach-candidate"
    CONFIRM_CANDIDATE_OWNERSHIP = "confirm-candidate-ownership"
    PREPARE_CANDIDATE_DATAPLANE = "prepare-candidate-dataplane"
    PREPARE_OWNER_ORIGINATION = "prepare-owner-origination"
    RECONCILE_ROUTES = "reconcile-routes"
    ENABLE_ACTIVE = "enable-active"


_PASSIVE_REPLAY_ACTIONS = frozenset(
    {
        ActionKind.STOP_FORMER_OWNER,
        ActionKind.DETACH_FORMER_ATTACHMENT,
        ActionKind.DETACH_CANDIDATE_FOR_REPROOF,
        ActionKind.ATTACH_CANDIDATE,
        ActionKind.CONFIRM_CANDIDATE_OWNERSHIP,
        ActionKind.PREPARE_CANDIDATE_DATAPLANE,
        ActionKind.RECONCILE_ROUTES,
    }
)
_FORMER_OWNER_ACTIONS = frozenset(
    {ActionKind.STOP_FORMER_OWNER, ActionKind.DETACH_FORMER_ATTACHMENT}
)
_LOCAL_SAFETY_ACTIONS = frozenset(
    {
        ActionKind.INSTALL_COLD_START_GUARD,
        ActionKind.ENTER_PASSIVE,
        ActionKind.DISABLE_ACTIVE,
    }
)

_REPAIR_BUDGET_SECONDS = 5.0
_REPAIR_FENCE_RESERVE_SECONDS = 1.0
_REPAIR_HEALTHY_RESET_SECONDS = 60.0


@dataclass(frozen=True)
class LocalReadiness:
    service_healthy: bool
    static_ready: bool
    bgp_ready: bool
    xfrm_ready: bool
    path_degraded: bool = False
    degraded_reasons: tuple[str, ...] = ()
    candidate_preparation_required: bool = False
    cold_standby_ready: bool = False
    routing_hygiene_ready: bool = True
    passive_policy_refresh_required: bool = False
    serving_ready: bool = False
    sample_complete: bool = True
    protection_ready: bool = False
    local_defects: tuple[str, ...] = ()
    required_destinations: tuple[str, ...] = ()
    covered_destinations: tuple[str, ...] = ()
    origination_required: bool = False
    origination_ready: bool = False
    diagnostic_reasons: tuple[str, ...] = ()

    @property
    def fault_category(self) -> FaultCategory:
        if not self.routing_hygiene_ready:
            return FaultCategory.SAFETY
        if self.local_defects:
            return FaultCategory.LOCAL_DEFECT
        if not self.sample_complete:
            return FaultCategory.UNKNOWN
        if not self.service_healthy:
            return FaultCategory.UNKNOWN
        return FaultCategory.NONE if self.promotion_ready else FaultCategory.COVERAGE_LOSS

    @property
    def promotion_ready(self) -> bool:
        return all(
            (
                self.service_healthy,
                self.static_ready,
                self.bgp_ready,
                self.xfrm_ready,
                self.routing_hygiene_ready,
            )
        )

    @property
    def transfer_ready(self) -> bool:
        """Return whether a non-owner can safely enter the fenced transfer chain."""

        return self.routing_hygiene_ready and (self.promotion_ready or self.cold_standby_ready)

    @property
    def transfer_blocked_reasons(self) -> tuple[str, ...]:
        if self.transfer_ready:
            return ()
        return self.blocked_reasons

    @property
    def blocked_reasons(self) -> tuple[str, ...]:
        checks = (
            (self.service_healthy, "local-service-unhealthy"),
            (self.static_ready, "static-routes-not-ready"),
            (self.bgp_ready, "bgp-not-ready"),
            (self.xfrm_ready, "xfrm-not-ready"),
            (self.routing_hygiene_ready, "routing-hygiene-not-ready"),
        )
        return tuple(
            dict.fromkeys(
                (
                    *tuple(reason for ready, reason in checks if not ready),
                    *self.diagnostic_reasons,
                    *self.local_defects,
                )
            )
        )


@dataclass(frozen=True)
class CloudObservation:
    """Fresh cloud truth for one controller evaluation."""

    authoritative: bool
    allocation_id: str
    observed_owner_node_id: str | None
    former_owner_node_id: str
    former_owner_compute_state: ComputeState
    former_attachment_absent: bool
    candidate_attachment_exact: bool
    ownership_re_read_exact: bool
    ownership_epoch: str = ""
    former_attachment_exact: bool = False
    candidate_attachment_absent: bool = False
    observed_owner_epoch: str = ""

    def local_attachment_exact(self, node_id: str) -> bool:
        """Return fresh exact ownership without inferring a transfer."""

        return bool(
            self.authoritative
            and self.allocation_id
            and self.ownership_epoch
            and self.observed_owner_node_id == node_id
            and self.former_attachment_absent
            and self.candidate_attachment_exact
            and self.ownership_re_read_exact
        )

    def transfer_complete(self, node_id: str) -> bool:
        """Return exact ownership plus the mandatory takeover fencing proof."""

        return bool(
            self.local_attachment_exact(node_id)
            and self.former_owner_compute_state is ComputeState.STOPPED
            and self.former_attachment_absent
        )

    def passive_attachment_exact(self, local_node_id: str, peer_node_id: str) -> bool:
        """Prove the running peer owns the allocation and this member has none."""
        return bool(
            self.former_owner_compute_state is ComputeState.RUNNING
            and self.non_owner_attachment_exact(local_node_id, peer_node_id)
        )

    def non_owner_attachment_exact(self, local_node_id: str, peer_node_id: str) -> bool:
        """Prove attachment geometry, without asserting peer health or fencing.

        This permits fenced local cleanup while an attached former owner stops.
        It does not authorize takeover, forwarding, or healthy standby status.
        """
        return bool(
            local_node_id != peer_node_id
            and self.authoritative
            and self.allocation_id
            and self.ownership_epoch
            and self.observed_owner_node_id == self.former_owner_node_id == peer_node_id
            and self.former_attachment_exact
            and not self.former_attachment_absent
            and self.candidate_attachment_absent
            and not self.candidate_attachment_exact
            and not self.ownership_re_read_exact
        )


@dataclass(frozen=True)
class OwnershipContext:
    """Stable identity of one uninterrupted authoritative attachment."""

    owner_node_id: str
    allocation_id: str
    ownership_epoch: str


@dataclass(frozen=True)
class RouteReconciliationContext:
    """Authority and policy identity covered by one route reconciliation."""

    owner_node_id: str
    allocation_id: str
    ownership_epoch: str
    generation_id: str
    digests: DigestSet
    route_runtime_id: str
    ownership_incarnation: int = 0
    operation_id: str = ""

    def __post_init__(self) -> None:
        if not self.route_runtime_id:
            raise ValueError("route reconciliation requires an exact route runtime identity")

    @property
    def ownership_context(self) -> OwnershipContext:
        return OwnershipContext(
            owner_node_id=self.owner_node_id,
            allocation_id=self.allocation_id,
            ownership_epoch=self.ownership_epoch,
        )


@dataclass(frozen=True)
class RestorationRouteAuthority:
    ownership_incarnation: int
    operator_request_id: str | None = None


@dataclass(frozen=True)
class ControllerSnapshot:
    now: float
    boot_id: str
    cluster_id: str
    local_node_id: str
    peer_node_id: str
    configured_role: ConfiguredRole
    local_generation_id: str
    local_digests: DigestSet
    peer_heartbeat: PeerHeartbeat | None
    peer_received_at: float | None
    apply_locked: bool
    emergency_active_only: bool
    readiness: LocalReadiness
    cloud: CloudObservation
    guard_boot_id: str | None
    data_plane_mode: DataPlaneMode
    routes_reconciled_context: RouteReconciliationContext | None
    route_runtime_id: str = ""
    completed_effect_operation_id: str | None = None
    transfer_intent: TransferIntent | None = None
    transfer_effect_started: bool = False
    apply_owner_adoption: bool = False
    transfer_completion_recorded: bool = False
    transfer_inhibited: bool = False
    standby_replacement_inhibited: bool = False
    tunnel_recovery_remaining: float | None = None
    wall_time: float | None = None
    established_routes_context: RouteReconciliationContext | None = None
    restoration_route_authority: RestorationRouteAuthority | None = None
    # The same complete, unblocked route observation that invalidated the live
    # receipt proved a legitimate BGP-learned route change for this owner.
    route_refresh_required: bool = False
    # Authority of a route mutation this binding recorded but did not finish
    # (for example a backend call that failed or timed out), present only when
    # it matches the current exact allocation ownership. While it is recorded,
    # neither the live receipt nor the retained publication can be proven.
    pending_route_mutation_context: RouteReconciliationContext | None = None

    def __post_init__(self) -> None:
        if not all(
            (
                self.boot_id,
                self.cluster_id,
                self.local_node_id,
                self.peer_node_id,
            )
        ):
            raise ValueError("boot, cluster, and both node identities are required")
        if self.local_node_id == self.peer_node_id:
            raise ValueError("VM HA requires two distinct node identities")
        if not math.isfinite(self.now):
            raise ValueError("now must be finite")
        if self.peer_received_at is not None and not math.isfinite(self.peer_received_at):
            raise ValueError("peer_received_at must be finite")
        if self.transfer_effect_started and self.transfer_intent is None:
            raise ValueError("started transfer lineage requires an exact typed intent")

    @property
    def route_reconciliation_context(self) -> RouteReconciliationContext:
        return RouteReconciliationContext(
            owner_node_id=self.local_node_id,
            allocation_id=self.cloud.allocation_id,
            ownership_epoch=self.cloud.ownership_epoch,
            generation_id=self.local_generation_id,
            digests=self.local_digests,
            route_runtime_id=self.route_runtime_id,
        )

    @property
    def ownership_context(self) -> OwnershipContext:
        return self.route_reconciliation_context.ownership_context


@dataclass(frozen=True)
class ControllerAction:
    kind: ActionKind
    operation_id: str
    boot_id: str
    target_node_id: str
    allocation_id: str
    ownership_epoch: str
    generation_id: str
    digests: DigestSet
    ownership_incarnation: int = 0
    takeover_fence_required: bool = False
    repair_deadline_at: float | None = None
    repair_reasons: tuple[str, ...] = ()
    repair_mode: DataPlaneMode = DataPlaneMode.ACTIVE

    def __post_init__(self) -> None:
        if self.repair_mode not in {DataPlaneMode.ACTIVE, DataPlaneMode.PASSIVE}:
            raise ValueError("local repair mode is invalid")
        if self.kind is ActionKind.REPAIR_LOCAL_DATAPLANE:
            if (
                self.repair_deadline_at is None
                or not math.isfinite(self.repair_deadline_at)
                or not self.repair_reasons
            ):
                raise ValueError("local repair action requires a deadline and failure fingerprint")
        elif (
            self.repair_deadline_at is not None
            or self.repair_reasons
            or self.repair_mode is not DataPlaneMode.ACTIVE
        ):
            raise ValueError("non-repair action cannot carry local repair authority")


@dataclass(frozen=True)
class RepairAttempt:
    """One mode-bound local repair budget; never cloud ownership authority."""

    operation_id: str
    owner_node_id: str
    allocation_id: str
    ownership_epoch: str
    ownership_incarnation: int
    generation_id: str
    boot_id: str
    failure_fingerprint: tuple[str, ...]
    started_at: float
    deadline_at: float
    healthy_since: float | None = None
    healthy_observations: int = 0
    repair_mode: DataPlaneMode = DataPlaneMode.ACTIVE

    def __post_init__(self) -> None:
        if self.repair_mode not in {DataPlaneMode.ACTIVE, DataPlaneMode.PASSIVE}:
            raise ValueError("repair attempt mode is invalid")
        if not all(
            (
                self.operation_id,
                self.owner_node_id,
                self.allocation_id,
                self.ownership_epoch,
                self.generation_id,
                self.boot_id,
                self.failure_fingerprint,
            )
        ):
            raise ValueError("repair attempt identity is incomplete")
        if self.ownership_incarnation < 0:
            raise ValueError("repair attempt ownership incarnation is invalid")
        if not (
            math.isfinite(self.started_at)
            and math.isfinite(self.deadline_at)
            and self.deadline_at > self.started_at
        ):
            raise ValueError("repair attempt deadline is invalid")
        if self.healthy_since is not None and not math.isfinite(self.healthy_since):
            raise ValueError("repair attempt healthy timestamp is invalid")
        if not 0 <= self.healthy_observations <= 2:
            raise ValueError("repair attempt healthy observation count is invalid")


@dataclass(frozen=True)
class TransferContinuity:
    """Durable proof that one exact candidate attachment advanced Compute state."""

    attach_operation_id: str
    allocation_id: str
    former_owner_node_id: str
    candidate_node_id: str
    generation_id: str
    digests: DigestSet
    ownership_incarnation: int
    pre_attach_revision: str
    post_attach_revision: str | None = None
    ownership_confirmed: bool = False

    def __post_init__(self) -> None:
        if not all(
            (
                self.attach_operation_id,
                self.allocation_id,
                self.former_owner_node_id,
                self.candidate_node_id,
                self.generation_id,
                self.pre_attach_revision,
            )
        ):
            raise ValueError("transfer continuity identity is incomplete")
        if self.former_owner_node_id == self.candidate_node_id:
            raise ValueError("transfer continuity requires distinct nodes")
        if self.ownership_incarnation < 0:
            raise ValueError("transfer continuity ownership incarnation is invalid")
        if self.post_attach_revision is not None:
            if not (
                self.pre_attach_revision.isascii()
                and self.post_attach_revision.isascii()
                and self.pre_attach_revision.isdecimal()
                and self.post_attach_revision.isdecimal()
                and int(self.pre_attach_revision) > 0
                and int(self.post_attach_revision) > int(self.pre_attach_revision)
            ):
                raise ValueError("transfer continuity Compute revision did not advance")
        if self.ownership_confirmed and self.post_attach_revision is None:
            raise ValueError("confirmed transfer continuity has no post-attach revision")


@dataclass(frozen=True)
class ControllerCheckpoint:
    """Durable recovery state; it is never allocation authority.

    The established context records continuity only.  The controller always
    pairs it with a fresh exact authoritative attachment observation.
    """

    sequence: int = 0
    state: HAState = HAState.BLOCKED
    suspect_since: float | None = None
    suspicion_boot_id: str | None = None
    pending_action: ControllerAction | None = None
    established_ownership_context: OwnershipContext | None = None
    ownership_continuity_invalidated: bool = False
    ownership_incarnation: int = 0
    transfer_continuity: TransferContinuity | None = None
    repair_attempt: RepairAttempt | None = None
    path_transfer_destinations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        import ipaddress

        if tuple(sorted(set(self.path_transfer_destinations))) != self.path_transfer_destinations:
            raise ValueError("path transfer destinations must be canonical")
        for prefix in self.path_transfer_destinations:
            if str(ipaddress.IPv4Network(prefix, strict=True)) != prefix:
                raise ValueError("path transfer destination is invalid")
        if self.sequence < 0:
            raise ValueError("checkpoint sequence must be non-negative")
        if self.ownership_incarnation < 0:
            raise ValueError("ownership incarnation must be non-negative")
        if self.ownership_continuity_invalidated:
            if self.ownership_incarnation == 0:
                raise ValueError(
                    "ownership continuity invalidation requires a positive incarnation"
                )
            if self.established_ownership_context is not None:
                raise ValueError(
                    "ownership continuity invalidation cannot retain established context"
                )
        if (self.suspect_since is None) != (self.suspicion_boot_id is None):
            raise ValueError("suspicion time and boot identity must be paired")
        if self.suspect_since is not None and (
            isinstance(self.suspect_since, bool)
            or not isinstance(self.suspect_since, (int, float))
            or not math.isfinite(self.suspect_since)
            or self.suspect_since < 0
            or not isinstance(self.suspicion_boot_id, str)
            or not self.suspicion_boot_id.strip()
        ):
            raise ValueError("suspicion requires a valid boot and finite nonnegative time")
        continuity = self.transfer_continuity
        if (
            continuity is not None
            and continuity.ownership_incarnation != self.ownership_incarnation
        ):
            raise ValueError("transfer continuity ownership incarnation changed")
        repair = self.repair_attempt
        if repair is not None and repair.ownership_incarnation != self.ownership_incarnation:
            raise ValueError("repair attempt ownership incarnation changed")
        action = self.pending_action
        if action is not None and action.kind is ActionKind.REPAIR_LOCAL_DATAPLANE:
            if repair is None:
                raise ValueError("pending repair action lost its durable attempt")
            if not (
                repair.operation_id == action.operation_id
                and repair.owner_node_id == action.target_node_id
                and repair.allocation_id == action.allocation_id
                and repair.ownership_epoch == action.ownership_epoch
                and repair.ownership_incarnation == action.ownership_incarnation
                and repair.generation_id == action.generation_id
                and repair.boot_id == action.boot_id
                and repair.deadline_at == action.repair_deadline_at
                and repair.failure_fingerprint == action.repair_reasons
                and repair.repair_mode is action.repair_mode
            ):
                raise ValueError("pending repair action does not match its durable attempt")


@dataclass(frozen=True)
class ControllerResult:
    """One immutable controller decision and its required pre-effect checkpoint."""

    state: HAState
    reasons: tuple[str, ...]
    forwarding_enabled: bool
    action: ControllerAction | None
    checkpoint: ControllerCheckpoint


class CheckpointStore(Protocol):
    def load(self) -> ControllerCheckpoint: ...

    def save(self, checkpoint: ControllerCheckpoint) -> None: ...


class EffectPort(Protocol):
    """Execute each operation ID at most once and make retries idempotent."""

    def apply(self, action: ControllerAction) -> None: ...


class SnapshotPort(Protocol):
    def observe(self) -> ControllerSnapshot: ...


class VMHAController:
    """Pure two-node state machine with bounded suspicion and crash replay."""

    def __init__(self, *, peer_timeout_seconds: float, suspicion_seconds: float) -> None:
        if not math.isfinite(peer_timeout_seconds) or peer_timeout_seconds <= 0:
            raise ValueError("peer_timeout_seconds must be finite and positive")
        if not math.isfinite(suspicion_seconds) or suspicion_seconds < 0:
            raise ValueError("suspicion_seconds must be finite and non-negative")
        self.peer_timeout_seconds = peer_timeout_seconds
        self.suspicion_seconds = suspicion_seconds

    def decide(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> ControllerResult:
        """Return one safe action, checkpointed before execution."""

        if checkpoint.suspicion_boot_id != snapshot.boot_id:
            checkpoint = replace(checkpoint, suspect_since=None, suspicion_boot_id=None)

        if not snapshot.route_runtime_id:
            return self._result(
                HAState.BLOCKED,
                ("route-runtime-identity-missing",),
                snapshot,
                replace(checkpoint, state=HAState.BLOCKED, pending_action=None),
            )

        pending = checkpoint.pending_action
        if pending is not None:
            expected_target = (
                snapshot.peer_node_id
                if pending.kind in _FORMER_OWNER_ACTIONS
                else snapshot.local_node_id
            )
            expected_operation = (
                f"{pending.boot_id}:{checkpoint.sequence}:{pending.kind.value}:{expected_target}"
                if isinstance(pending.kind, ActionKind)
                else ""
            )
            if not (
                checkpoint.sequence > 0
                and pending.boot_id
                and pending.target_node_id == expected_target
                and pending.ownership_incarnation == checkpoint.ownership_incarnation
                and pending.operation_id == expected_operation
            ):
                raise ValueError("pending action does not match its durable checkpoint")
            if (
                pending.boot_id == snapshot.boot_id
                and (
                    pending.kind in _PASSIVE_REPLAY_ACTIONS
                    or pending.kind
                    in {
                        ActionKind.ENABLE_ACTIVE,
                        ActionKind.REPAIR_LOCAL_DATAPLANE,
                    }
                )
                and snapshot.guard_boot_id != snapshot.boot_id
            ):
                guard_action = ActionKind.INSTALL_COLD_START_GUARD
                if snapshot.data_plane_mode in {DataPlaneMode.ACTIVE, DataPlaneMode.ORIGINATING}:
                    guard_action = ActionKind.DISABLE_ACTIVE
                return self._action(
                    HAState.BLOCKED,
                    ("checkpointed-action-requires-current-boot-guard",),
                    snapshot,
                    replace(checkpoint, state=HAState.BLOCKED, pending_action=None),
                    guard_action,
                )
            postcondition_met = self.pending_action_postcondition(
                pending,
                snapshot,
                checkpoint,
            )
            if pending.boot_id != snapshot.boot_id or postcondition_met:
                continuity = checkpoint.transfer_continuity
                if pending.kind is ActionKind.ATTACH_CANDIDATE and postcondition_met:
                    if continuity is None:
                        raise ValueError("candidate attach lost durable transfer continuity")
                    continuity = replace(
                        continuity,
                        former_owner_node_id=snapshot.peer_node_id,
                        candidate_node_id=snapshot.local_node_id,
                        post_attach_revision=snapshot.cloud.ownership_epoch,
                    )
                elif pending.kind is ActionKind.CONFIRM_CANDIDATE_OWNERSHIP and postcondition_met:
                    if continuity is None or continuity.post_attach_revision is None:
                        raise ValueError("candidate confirmation lost attachment continuity")
                    continuity = replace(continuity, ownership_confirmed=True)
                elif pending.kind is ActionKind.DETACH_CANDIDATE_FOR_REPROOF and postcondition_met:
                    continuity = None
                checkpoint = replace(checkpoint, pending_action=None)
                checkpoint = replace(checkpoint, transfer_continuity=continuity)
                if pending.kind is ActionKind.RECONCILE_ROUTES and postcondition_met:
                    checkpoint = replace(
                        checkpoint,
                        established_ownership_context=snapshot.ownership_context,
                        ownership_continuity_invalidated=False,
                    )
            elif self.owner_route_refresh(pending, snapshot):
                # The forwarding owner refreshes its own BGP-learned routes in
                # place. Replay only under unchanged settled authority and
                # complete health; otherwise retire the intent so the ordinary
                # owner decision re-derives retention or fencing afresh.
                if (
                    self._owner_route_refresh_admissible(snapshot, checkpoint)
                    and self._pending_action_context_matches(pending, snapshot, checkpoint)
                    and not self._routes_current(snapshot, checkpoint)
                ):
                    return self._result(
                        checkpoint.state,
                        ("replaying-checkpointed-action",),
                        snapshot,
                        checkpoint,
                        pending,
                    )
                checkpoint = replace(checkpoint, pending_action=None)
            elif (
                pending.kind in _PASSIVE_REPLAY_ACTIONS
                and snapshot.data_plane_mode is not DataPlaneMode.PASSIVE
                and not (
                    pending.kind is ActionKind.RECONCILE_ROUTES
                    and snapshot.data_plane_mode is DataPlaneMode.ORIGINATING
                )
            ):
                passive_action = (
                    ActionKind.DISABLE_ACTIVE
                    if snapshot.data_plane_mode in {DataPlaneMode.ACTIVE, DataPlaneMode.ORIGINATING}
                    else ActionKind.ENTER_PASSIVE
                )
                return self._action(
                    HAState.BLOCKED,
                    ("checkpointed-action-requires-passive-dataplane",),
                    snapshot,
                    replace(checkpoint, pending_action=None),
                    passive_action,
                )
            elif (
                pending.kind is ActionKind.ENTER_PASSIVE
                and snapshot.apply_locked
                and snapshot.apply_owner_adoption
                and not snapshot.transfer_inhibited
                and snapshot.guard_boot_id == snapshot.boot_id
                and snapshot.data_plane_mode is DataPlaneMode.BLOCKED
                and snapshot.cloud.local_attachment_exact(snapshot.local_node_id)
                and pending.allocation_id == snapshot.cloud.allocation_id
                and pending.ownership_epoch == snapshot.cloud.ownership_epoch
                and (
                    pending.generation_id != snapshot.local_generation_id
                    or pending.digests != snapshot.local_digests
                )
            ):
                # Runtime handlers require the installed generation even for
                # local safety effects. Checkpoint a new operation instead of
                # replaying old intent against a different runtime binding.
                return self._action(
                    HAState.BLOCKED,
                    ("apply-adoption-requires-current-generation-passive-action",),
                    snapshot,
                    replace(checkpoint, pending_action=None),
                    ActionKind.ENTER_PASSIVE,
                )
            elif (
                pending.kind is ActionKind.REPAIR_LOCAL_DATAPLANE
                and snapshot.readiness.fault_category is not FaultCategory.LOCAL_DEFECT
                and self._pending_repair_authority(pending, snapshot, checkpoint)
            ):
                # Recovery may remove the defect before a deferred effect runs.
                # Retire its mutation intent, retaining the consumed attempt and
                # deadline. Unknown/path evidence is not lost VM authority.
                checkpoint = replace(checkpoint, pending_action=None)
            elif not self._pending_action_safe(pending, snapshot, checkpoint):
                retire_locked_repair = bool(
                    pending.kind is ActionKind.REPAIR_LOCAL_DATAPLANE and snapshot.apply_locked
                )
                checkpoint = self._invalidate_ownership_if_lost(
                    snapshot,
                    replace(
                        checkpoint,
                        state=HAState.BLOCKED,
                        pending_action=None,
                        repair_attempt=(
                            None if retire_locked_repair else checkpoint.repair_attempt
                        ),
                        suspect_since=(None if retire_locked_repair else checkpoint.suspect_since),
                        suspicion_boot_id=(
                            None if retire_locked_repair else checkpoint.suspicion_boot_id
                        ),
                    ),
                )
                if snapshot.data_plane_mode in {DataPlaneMode.ACTIVE, DataPlaneMode.ORIGINATING}:
                    return self._action(
                        HAState.BLOCKED,
                        ("checkpointed-action-prerequisites-changed",),
                        snapshot,
                        checkpoint,
                        ActionKind.DISABLE_ACTIVE,
                    )
                return self._result(
                    HAState.BLOCKED,
                    ("checkpointed-action-prerequisites-changed",),
                    snapshot,
                    checkpoint,
                )
            else:
                return self._result(
                    checkpoint.state,
                    ("replaying-checkpointed-action",),
                    snapshot,
                    checkpoint,
                    pending,
                )

        # Every boot begins behind a guard tied to this boot identity.
        if snapshot.guard_boot_id != snapshot.boot_id:
            return self._action(
                HAState.BLOCKED,
                ("cold-start-guard-not-installed",),
                snapshot,
                checkpoint,
                ActionKind.INSTALL_COLD_START_GUARD,
            )

        if not snapshot.cloud.authoritative:
            return self._block_or_disable("cloud-ownership-unavailable", snapshot, checkpoint)

        checkpoint = self._invalidate_ownership_if_lost(snapshot, checkpoint)
        cloud_reasons = self._cloud_consistency_reasons(snapshot)
        if cloud_reasons:
            return self._block_or_disable(cloud_reasons, snapshot, checkpoint)

        local_owns = snapshot.cloud.local_attachment_exact(snapshot.local_node_id)
        if local_owns and (snapshot.apply_owner_adoption or snapshot.transfer_completion_recorded):
            checkpoint = replace(
                checkpoint,
                established_ownership_context=snapshot.ownership_context,
                ownership_continuity_invalidated=False,
                transfer_continuity=None,
                suspect_since=None,
                suspicion_boot_id=None,
            )
        continuity = checkpoint.transfer_continuity
        if (
            local_owns
            and self._continuity_matches(continuity, snapshot, require_post=True)
            and continuity is not None
            and not continuity.ownership_confirmed
        ):
            return self._action(
                HAState.PROMOTING,
                ("candidate-ownership-re-read-required",),
                snapshot,
                checkpoint,
                ActionKind.CONFIRM_CANDIDATE_OWNERSHIP,
            )
        local_ownership_safe = self._local_ownership_safe(snapshot, checkpoint)
        if local_owns and snapshot.apply_locked:
            # Fencing/passive materialization needs no authority to forward.
            # Stale owner history must not deadlock an exact guarded upgrade.
            return self._owner_decision(snapshot, checkpoint, self._parity_reasons(snapshot))
        if local_owns and not local_ownership_safe:
            if snapshot.data_plane_mode in {DataPlaneMode.ACTIVE, DataPlaneMode.ORIGINATING}:
                return self._action(
                    HAState.BLOCKED,
                    ("local-ownership-lacks-establishment-proof",),
                    snapshot,
                    checkpoint,
                    ActionKind.DISABLE_ACTIVE,
                )
            if not self._transfer_in_progress(snapshot, checkpoint):
                return self._result(
                    HAState.BLOCKED,
                    ("local-ownership-lacks-establishment-proof",),
                    snapshot,
                    replace(checkpoint, state=HAState.BLOCKED),
                )
        if (
            snapshot.data_plane_mode in {DataPlaneMode.ACTIVE, DataPlaneMode.ORIGINATING}
            and not local_owns
        ):
            return self._action(
                HAState.BLOCKED,
                ("active-node-lacks-exact-allocation-ownership",),
                snapshot,
                checkpoint,
                ActionKind.DISABLE_ACTIVE,
            )

        parity_reasons = self._parity_reasons(snapshot)
        if local_owns and local_ownership_safe:
            return self._owner_decision(snapshot, checkpoint, parity_reasons)

        if (
            snapshot.configured_role is ConfiguredRole.PASSIVE
            and snapshot.transfer_intent is TransferIntent.PLANNED_FAILBACK
        ):
            return self._result(
                HAState.BLOCKED,
                ("manual-failback-invalid-for-passive-role",),
                snapshot,
                replace(
                    checkpoint, state=HAState.BLOCKED, suspect_since=None, suspicion_boot_id=None
                ),
            )
        if (
            snapshot.configured_role is ConfiguredRole.ACTIVE
            and snapshot.transfer_intent is TransferIntent.PLANNED_FAILOVER
        ):
            return self._result(
                HAState.BLOCKED,
                ("manual-failover-invalid-for-active-role",),
                snapshot,
                replace(
                    checkpoint, state=HAState.BLOCKED, suspect_since=None, suspicion_boot_id=None
                ),
            )

        # A non-owner must remain passive before it can suspect or transfer.
        if snapshot.data_plane_mode is not DataPlaneMode.PASSIVE:
            return self._action(
                HAState.NORMAL,
                ("non-owner-must-remain-passive",),
                snapshot,
                checkpoint,
                ActionKind.ENTER_PASSIVE,
            )

        if snapshot.transfer_inhibited:
            return self._result(
                HAState.BLOCKED,
                ("mtls-rotation-active",),
                snapshot,
                replace(
                    checkpoint, state=HAState.BLOCKED, suspect_since=None, suspicion_boot_id=None
                ),
            )
        if snapshot.apply_locked:
            return self._result(
                HAState.BLOCKED,
                ("apply-lock-held",),
                snapshot,
                replace(
                    checkpoint, state=HAState.BLOCKED, suspect_since=None, suspicion_boot_id=None
                ),
            )
        if snapshot.emergency_active_only:
            return self._result(
                HAState.BLOCKED,
                ("emergency-active-only-generation",),
                snapshot,
                replace(
                    checkpoint, state=HAState.BLOCKED, suspect_since=None, suspicion_boot_id=None
                ),
            )
        if parity_reasons:
            return self._result(
                HAState.BLOCKED,
                parity_reasons,
                snapshot,
                replace(
                    checkpoint, state=HAState.BLOCKED, suspect_since=None, suspicion_boot_id=None
                ),
            )
        checkpoint, standby_repair = self._standby_repair_decision(snapshot, checkpoint)
        if standby_repair is not None:
            return standby_repair
        if not snapshot.readiness.transfer_ready:
            return self._result(
                HAState.BLOCKED,
                snapshot.readiness.transfer_blocked_reasons,
                snapshot,
                replace(
                    checkpoint, state=HAState.BLOCKED, suspect_since=None, suspicion_boot_id=None
                ),
            )

        if (
            not snapshot.transfer_effect_started
            and not self._planned_transfer_requested(snapshot)
            and self._peer_fresh(snapshot)
        ):
            return self._result(
                HAState.NORMAL,
                ("authoritative-owner-peer-is-healthy",),
                snapshot,
                replace(
                    checkpoint, state=HAState.NORMAL, suspect_since=None, suspicion_boot_id=None
                ),
            )

        return self._transfer_decision(snapshot, checkpoint)

    def _owner_decision(
        self,
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
        parity_reasons: tuple[str, ...],
    ) -> ControllerResult:
        if snapshot.apply_locked:
            checkpoint = replace(
                checkpoint,
                repair_attempt=None,
                suspect_since=None,
                suspicion_boot_id=None,
            )
            if snapshot.data_plane_mode in {DataPlaneMode.ACTIVE, DataPlaneMode.ORIGINATING}:
                return self._action(
                    HAState.BLOCKED,
                    ("apply-lock-held",),
                    snapshot,
                    checkpoint,
                    ActionKind.DISABLE_ACTIVE,
                )
            if snapshot.data_plane_mode is not DataPlaneMode.PASSIVE:
                return self._action(
                    HAState.NORMAL,
                    ("owner-must-materialize-passive-dataplane",),
                    snapshot,
                    checkpoint,
                    ActionKind.ENTER_PASSIVE,
                )
            return self._result(
                HAState.BLOCKED,
                ("apply-lock-held",),
                snapshot,
                replace(checkpoint, state=HAState.BLOCKED),
            )

        reasons = (*parity_reasons, *snapshot.readiness.blocked_reasons)
        routes_current = self._routes_current(snapshot, checkpoint)
        category = snapshot.readiness.fault_category
        retained_routes = self._retained_routes_current(snapshot, checkpoint)
        if (
            snapshot.route_refresh_required
            and not routes_current
            and retained_routes
            and self._owner_route_refresh_settled(snapshot, checkpoint)
        ):
            if parity_reasons:
                # The members disagree (configuration, role, identity, or no
                # peer heartbeat since this controller started). Do not publish
                # routes from one side of a pair an operator must reconcile,
                # and do not fence a serving owner either: keep forwarding on
                # the retained publication and refresh once the members agree.
                return self._result(
                    HAState.DEGRADED,
                    (OWNER_ROUTE_REFRESH_DEFERRED_MEMBER_MISMATCH, *parity_reasons),
                    snapshot,
                    replace(checkpoint, state=HAState.DEGRADED),
                )
            # The owner reconciles BGP routes from its own FRR RIB. The same
            # complete route observation that invalidated the live receipt
            # proved a learned-route change (a new prefix, or another stable
            # absence observation toward withdrawal), so refresh in place while
            # the retained publication keeps proving forwarding authority.
            return self._action(
                HAState.ACTIVE,
                ("owner-learned-routes-require-reconciliation",),
                snapshot,
                checkpoint,
                ActionKind.RECONCILE_ROUTES,
            )
        if (
            not routes_current
            and not retained_routes
            and self._owner_route_mutation_unfinished(snapshot, checkpoint)
            and self._owner_route_refresh_admissible(snapshot, checkpoint)
        ):
            # An earlier in-place refresh recorded a route mutation and its
            # backend call failed, so no publication can be proven until it is
            # finished. That record is this owner's own, under its current exact
            # authority, and a refresh resumes it before planning anything new.
            # Resume it while forwarding instead of fencing; any change in
            # ownership, configuration or member agreement still fences below.
            return self._action(
                HAState.ACTIVE,
                ("owner-learned-routes-require-reconciliation",),
                snapshot,
                checkpoint,
                ActionKind.RECONCILE_ROUTES,
            )
        if category is FaultCategory.NONE and not routes_current and retained_routes:
            # Readiness and the live route receipt are sampled separately. A
            # daemon can fail between them; verified retained publication proves
            # authority, but the inconsistent native evidence proves no health.
            category = FaultCategory.UNKNOWN
        if snapshot.data_plane_mode is DataPlaneMode.ACTIVE:
            if not snapshot.readiness.protection_ready or category is FaultCategory.SAFETY:
                return self._action(
                    HAState.BLOCKED,
                    ("destination-protection-or-routing-safety-unproven",),
                    snapshot,
                    checkpoint,
                    ActionKind.DISABLE_ACTIVE,
                )
        if (
            snapshot.data_plane_mode is DataPlaneMode.ACTIVE
            and not parity_reasons
            and (routes_current or retained_routes)
        ):
            if (
                category in {FaultCategory.UNKNOWN, FaultCategory.COVERAGE_LOSS}
                and checkpoint.repair_attempt is not None
            ):
                checkpoint = replace(
                    checkpoint,
                    repair_attempt=replace(
                        checkpoint.repair_attempt, healthy_since=None, healthy_observations=0
                    ),
                )
            if category is FaultCategory.UNKNOWN:
                return self._result(
                    HAState.DEGRADED,
                    ("local-evidence-unknown",),
                    snapshot,
                    replace(checkpoint, state=HAState.DEGRADED),
                )
            if category is FaultCategory.COVERAGE_LOSS:
                state = (
                    HAState.REPAIRING
                    if (snapshot.tunnel_recovery_remaining or 0) > 0
                    else HAState.DEGRADED_PATH
                )
                return self._result(
                    state,
                    ("native-path-recovery",),
                    snapshot,
                    replace(checkpoint, state=state),
                )
        repair = checkpoint.repair_attempt
        if repair is not None and (
            repair.repair_mode is not DataPlaneMode.ACTIVE
            or not self._repair_attempt_matches(repair, snapshot, checkpoint)
        ):
            checkpoint = replace(checkpoint, repair_attempt=None)
            repair = None

        if not parity_reasons and (routes_current or retained_routes):
            if snapshot.readiness.promotion_ready:
                # Complete usable coverage is healthy even when a redundant
                # peer is down. Count it toward the existing recovery/reset
                # contract; otherwise the consumed attempt never retires.
                checkpoint, waiting_for_health = self._record_repair_health(snapshot, checkpoint)
                repair = checkpoint.repair_attempt
                if waiting_for_health:
                    return self._result(
                        HAState.REPAIRING,
                        ("repair-health-verification-active",),
                        snapshot,
                        replace(checkpoint, state=HAState.REPAIRING),
                    )
            elif repair is not None:
                return self._existing_repair_decision(snapshot, checkpoint, repair)
            elif (
                snapshot.data_plane_mode is DataPlaneMode.ACTIVE
                and category is FaultCategory.LOCAL_DEFECT
            ):
                return self._repair_action(snapshot, checkpoint)

        repair = checkpoint.repair_attempt
        if repair is not None and snapshot.data_plane_mode is not DataPlaneMode.ACTIVE:
            return self._result(
                HAState.REPAIR_EXHAUSTED,
                ("local-repair-exhausted-forwarding-fenced",),
                snapshot,
                replace(checkpoint, state=HAState.REPAIR_EXHAUSTED),
            )

        if snapshot.data_plane_mode is DataPlaneMode.ACTIVE:
            if not routes_current:
                return self._action(
                    HAState.BLOCKED,
                    ("active-route-reconciliation-context-stale",),
                    snapshot,
                    checkpoint,
                    ActionKind.DISABLE_ACTIVE,
                )
            if reasons:
                state = HAState.DEGRADED
            elif snapshot.readiness.path_degraded:
                state = HAState.DEGRADED_PATH
                reasons = snapshot.readiness.degraded_reasons or ("redundant-path-degraded",)
            else:
                state = HAState.ACTIVE
            return self._result(
                state,
                reasons or ("authoritative-owner-active",),
                snapshot,
                replace(
                    checkpoint,
                    state=state,
                    suspect_since=None,
                    suspicion_boot_id=None,
                    established_ownership_context=snapshot.ownership_context,
                    path_transfer_destinations=(),
                    # Receipt publication may wait for the rearm writer. Until
                    # its durable intent is retired, every active tick must
                    # still prove the exact fenced transfer, including restart.
                    transfer_continuity=(
                        checkpoint.transfer_continuity
                        if snapshot.transfer_intent is not None
                        else None
                    ),
                ),
            )

        # Even the authoritative owner must first enter the non-forwarding
        # passive mode.  That transition authorizes only node-local tunnel
        # materialization; promotion readiness and owner-only effects are
        # evaluated on a later observation.
        if snapshot.data_plane_mode not in {DataPlaneMode.PASSIVE, DataPlaneMode.ORIGINATING}:
            return self._action(
                HAState.NORMAL,
                ("owner-must-materialize-passive-dataplane",),
                snapshot,
                checkpoint,
                ActionKind.ENTER_PASSIVE,
            )

        promotion_blockers: tuple[str, ...] = ()
        if snapshot.apply_locked:
            promotion_blockers = ("apply-lock-held",)
        elif snapshot.emergency_active_only:
            promotion_blockers = ("emergency-active-only-generation",)
        elif parity_reasons:
            promotion_blockers = parity_reasons
        if promotion_blockers:
            if snapshot.data_plane_mode is DataPlaneMode.ORIGINATING:
                return self._block_or_disable(promotion_blockers, snapshot, checkpoint)
            return self._result(
                HAState.BLOCKED,
                promotion_blockers,
                snapshot,
                replace(
                    checkpoint, state=HAState.BLOCKED, suspect_since=None, suspicion_boot_id=None
                ),
            )

        if snapshot.readiness.passive_policy_refresh_required:
            return self._action(
                HAState.NORMAL,
                ("owner-passive-bgp-policy-requires-refresh",),
                snapshot,
                checkpoint,
                ActionKind.ENTER_PASSIVE,
            )

        if snapshot.readiness.origination_required:
            if snapshot.transfer_inhibited:
                return self._block_or_disable("origination-inhibited", snapshot, checkpoint)
            if snapshot.data_plane_mode is DataPlaneMode.PASSIVE:
                # The fenced preparation action installs and verifies protection
                # before advertising. Requiring it here would deadlock a fresh
                # gateway or an upgrade without the destination-protection table.
                if not (
                    snapshot.readiness.service_healthy
                    and snapshot.readiness.sample_complete
                    and snapshot.readiness.routing_hygiene_ready
                    and not snapshot.readiness.local_defects
                ):
                    return self._result(
                        HAState.BLOCKED,
                        ("origination-preparation-unready", *reasons),
                        snapshot,
                        replace(checkpoint, state=HAState.BLOCKED),
                    )
                return self._action(
                    HAState.PROMOTING,
                    ("owner-local-prefix-origination-required",),
                    snapshot,
                    checkpoint,
                    ActionKind.PREPARE_OWNER_ORIGINATION,
                )
            if not snapshot.readiness.origination_ready:
                return self._action(
                    HAState.BLOCKED,
                    ("origination-policy-unproven",),
                    snapshot,
                    checkpoint,
                    ActionKind.DISABLE_ACTIVE,
                )

        if snapshot.readiness.candidate_preparation_required:
            return self._action(
                HAState.PROMOTING,
                ("candidate-dataplane-requires-owner-only-preparation",),
                snapshot,
                checkpoint,
                ActionKind.PREPARE_CANDIDATE_DATAPLANE,
            )

        if not routes_current:
            if not snapshot.readiness.promotion_ready:
                return self._result(
                    HAState.DEGRADED,
                    reasons,
                    snapshot,
                    replace(
                        checkpoint,
                        state=HAState.DEGRADED,
                        suspect_since=None,
                        suspicion_boot_id=None,
                    ),
                )
            return self._action(
                HAState.PROMOTING,
                ("owner-routes-require-reconciliation",),
                snapshot,
                checkpoint,
                ActionKind.RECONCILE_ROUTES,
            )
        if not snapshot.readiness.promotion_ready:
            return self._result(
                HAState.DEGRADED,
                reasons,
                snapshot,
                replace(
                    checkpoint, state=HAState.DEGRADED, suspect_since=None, suspicion_boot_id=None
                ),
            )
        return self._action(
            HAState.PROMOTING,
            ("exact-owner-ready-to-enable-forwarding",),
            snapshot,
            checkpoint,
            ActionKind.ENABLE_ACTIVE,
        )

    def _standby_repair_authorized(self, snapshot: ControllerSnapshot) -> bool:
        peer = snapshot.peer_heartbeat
        return bool(
            snapshot.data_plane_mode is DataPlaneMode.PASSIVE
            and snapshot.guard_boot_id == snapshot.boot_id
            and snapshot.cloud.passive_attachment_exact(
                snapshot.local_node_id, snapshot.peer_node_id
            )
            and not snapshot.apply_locked
            and not snapshot.transfer_inhibited
            and not snapshot.emergency_active_only
            and snapshot.transfer_intent is None
            and not snapshot.transfer_effect_started
            and not self._parity_reasons(snapshot)
            and peer is not None
            and peer.node_id == peer.observed_owner_id == snapshot.peer_node_id
            and peer.authority_fresh(snapshot.now)
            and peer.local_service_fresh(snapshot.now)
            and snapshot.peer_received_at is not None
            and 0 <= snapshot.now - snapshot.peer_received_at < self.peer_timeout_seconds
        )

    def _standby_repair_decision(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> tuple[ControllerCheckpoint, ControllerResult | None]:
        repair = checkpoint.repair_attempt
        if repair is not None and (
            repair.repair_mode is not DataPlaneMode.PASSIVE
            or not self._repair_attempt_matches(repair, snapshot, checkpoint)
        ):
            checkpoint = replace(checkpoint, repair_attempt=None)
            repair = None
        if not self._standby_repair_authorized(snapshot):
            return checkpoint, None
        missing = (
            snapshot.readiness.local_defects == ("daemon-configuration-missing:strongswan",)
            and snapshot.readiness.sample_complete
        )
        if repair is None:
            return checkpoint, self._repair_action(snapshot, checkpoint) if missing else None
        if snapshot.readiness.promotion_ready:
            checkpoint, waiting = self._record_repair_health(snapshot, checkpoint)
            if not waiting:
                return checkpoint, None
            state, reason = HAState.REPAIRING, "standby-repair-health-verification"
        else:
            checkpoint = self._reset_repair_health(checkpoint)
            state = (
                HAState.REPAIRING if snapshot.now < repair.deadline_at else HAState.REPAIR_EXHAUSTED
            )
            reason = (
                "standby-repair-verification"
                if state is HAState.REPAIRING
                else ("standby-repair-exhausted-forwarding-fenced")
            )
        return checkpoint, self._result(
            state,
            (reason,),
            snapshot,
            replace(checkpoint, state=state),
        )

    def _repair_action(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> ControllerResult:
        reasons = tuple(sorted(snapshot.readiness.blocked_reasons))
        deadline = snapshot.now + _REPAIR_BUDGET_SECONDS
        sequence = checkpoint.sequence + 1
        operation_id = (
            f"{snapshot.boot_id}:{sequence}:"
            f"{ActionKind.REPAIR_LOCAL_DATAPLANE.value}:{snapshot.local_node_id}"
        )
        attempt = RepairAttempt(
            operation_id=operation_id,
            owner_node_id=snapshot.local_node_id,
            allocation_id=snapshot.cloud.allocation_id,
            ownership_epoch=snapshot.cloud.ownership_epoch,
            ownership_incarnation=checkpoint.ownership_incarnation,
            generation_id=snapshot.local_generation_id,
            boot_id=snapshot.boot_id,
            failure_fingerprint=reasons,
            started_at=snapshot.now,
            deadline_at=deadline,
            repair_mode=snapshot.data_plane_mode,
        )
        action = ControllerAction(
            kind=ActionKind.REPAIR_LOCAL_DATAPLANE,
            operation_id=operation_id,
            boot_id=snapshot.boot_id,
            target_node_id=snapshot.local_node_id,
            allocation_id=snapshot.cloud.allocation_id,
            ownership_epoch=snapshot.cloud.ownership_epoch,
            generation_id=snapshot.local_generation_id,
            digests=snapshot.local_digests,
            ownership_incarnation=checkpoint.ownership_incarnation,
            repair_deadline_at=deadline,
            repair_reasons=reasons,
            repair_mode=snapshot.data_plane_mode,
        )
        next_checkpoint = replace(
            checkpoint,
            sequence=sequence,
            state=HAState.REPAIRING,
            pending_action=action,
            repair_attempt=attempt,
        )
        return self._result(
            HAState.REPAIRING,
            (
                "standby-local-repair-started"
                if snapshot.data_plane_mode is DataPlaneMode.PASSIVE
                else "owner-local-repair-started",
                *reasons,
            ),
            snapshot,
            next_checkpoint,
            action,
        )

    def _existing_repair_decision(
        self,
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
        repair: RepairAttempt,
    ) -> ControllerResult:
        if snapshot.readiness.fault_category is not FaultCategory.LOCAL_DEFECT:
            return self._result(
                HAState.DEGRADED_PATH,
                ("local-defect-no-longer-proven",),
                snapshot,
                replace(checkpoint, state=HAState.DEGRADED_PATH),
            )
        checkpoint = self._reset_repair_health(checkpoint)
        repair = checkpoint.repair_attempt or repair
        fence_at = repair.deadline_at - _REPAIR_FENCE_RESERVE_SECONDS
        if snapshot.data_plane_mode is not DataPlaneMode.ACTIVE:
            return self._result(
                HAState.REPAIR_EXHAUSTED,
                ("local-repair-exhausted-forwarding-fenced",),
                snapshot,
                replace(checkpoint, state=HAState.REPAIR_EXHAUSTED),
            )
        if snapshot.now < fence_at:
            return self._result(
                HAState.REPAIRING,
                ("local-repair-verification-active",),
                snapshot,
                replace(checkpoint, state=HAState.REPAIRING),
            )
        return self._action(
            HAState.REPAIR_EXHAUSTED,
            ("local-repair-budget-exhausted",),
            snapshot,
            checkpoint,
            ActionKind.DISABLE_ACTIVE,
        )

    def _record_repair_health(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> tuple[ControllerCheckpoint, bool]:
        repair = checkpoint.repair_attempt
        if repair is None:
            return checkpoint, False
        healthy_since = repair.healthy_since
        observations = repair.healthy_observations
        if healthy_since is None:
            healthy_since = snapshot.now
            observations = 1
        else:
            observations = min(2, observations + 1)
        repair = replace(
            repair,
            healthy_since=healthy_since,
            healthy_observations=observations,
        )
        if observations >= 2 and snapshot.now - healthy_since >= _REPAIR_HEALTHY_RESET_SECONDS:
            return replace(checkpoint, repair_attempt=None), False
        return replace(checkpoint, repair_attempt=repair), observations < 2

    @staticmethod
    def _reset_repair_health(checkpoint: ControllerCheckpoint) -> ControllerCheckpoint:
        repair = checkpoint.repair_attempt
        if repair is None or (repair.healthy_since is None and repair.healthy_observations == 0):
            return checkpoint
        return replace(
            checkpoint,
            repair_attempt=replace(
                repair,
                healthy_since=None,
                healthy_observations=0,
            ),
        )

    @staticmethod
    def _repair_attempt_matches(
        repair: RepairAttempt,
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
    ) -> bool:
        return bool(
            repair.owner_node_id == snapshot.local_node_id
            and repair.allocation_id == snapshot.cloud.allocation_id
            and repair.ownership_epoch == snapshot.cloud.ownership_epoch
            and repair.ownership_incarnation == checkpoint.ownership_incarnation
            and repair.generation_id == snapshot.local_generation_id
            and repair.boot_id == snapshot.boot_id
        )

    def _transfer_decision(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> ControllerResult:
        cloud = snapshot.cloud
        if not self._path_obligation_ready(snapshot, checkpoint):
            return self._result(
                HAState.BLOCKED,
                ("path-transfer-coverage-unproven",),
                snapshot,
                replace(checkpoint, state=HAState.BLOCKED),
            )
        suspect_since = checkpoint.suspect_since
        if not self._planned_transfer_requested(snapshot):
            if suspect_since is None:
                return self._result(
                    HAState.SUSPECT,
                    (
                        "peer-heartbeat-unhealthy"
                        if self._peer_recent(snapshot)
                        else "peer-heartbeat-stale",
                    ),
                    snapshot,
                    replace(
                        checkpoint,
                        state=HAState.SUSPECT,
                        suspect_since=snapshot.now,
                        suspicion_boot_id=snapshot.boot_id,
                    ),
                )
            if snapshot.now - suspect_since < self.suspicion_seconds:
                return self._result(
                    HAState.SUSPECT,
                    ("suspicion-window-active",),
                    snapshot,
                    replace(checkpoint, state=HAState.SUSPECT),
                )

        if cloud.former_owner_compute_state is not ComputeState.STOPPED:
            if cloud.former_owner_compute_state in {
                ComputeState.ERROR,
                ComputeState.UNKNOWN,
            }:
                return self._result(
                    HAState.BLOCKED,
                    ("former-owner-compute-state-ambiguous",),
                    snapshot,
                    replace(checkpoint, state=HAState.BLOCKED),
                )
            return self._action(
                HAState.FENCING,
                ("former-owner-must-be-stopped",),
                snapshot,
                checkpoint,
                ActionKind.STOP_FORMER_OWNER,
            )
        if not cloud.former_attachment_absent:
            return self._action(
                HAState.OWNERSHIP_TRANSFER,
                ("former-allocation-attachment-must-be-absent",),
                snapshot,
                checkpoint,
                ActionKind.DETACH_FORMER_ATTACHMENT,
            )
        if not cloud.candidate_attachment_exact:
            return self._action(
                HAState.OWNERSHIP_TRANSFER,
                ("candidate-requires-exact-shared-allocation",),
                snapshot,
                checkpoint,
                ActionKind.ATTACH_CANDIDATE,
            )
        continuity = checkpoint.transfer_continuity
        if not self._continuity_matches(continuity, snapshot, require_post=True):
            return self._action(
                HAState.OWNERSHIP_TRANSFER,
                ("candidate-attachment-requires-reproof",),
                snapshot,
                replace(checkpoint, transfer_continuity=None),
                ActionKind.DETACH_CANDIDATE_FOR_REPROOF,
            )
        assert continuity is not None
        if not continuity.ownership_confirmed:
            return self._action(
                HAState.PROMOTING,
                ("candidate-ownership-re-read-required",),
                snapshot,
                checkpoint,
                ActionKind.CONFIRM_CANDIDATE_OWNERSHIP,
            )
        # Exact local ownership will be visible on the next observation.  The
        # retained transfer checkpoint keeps the fencing proof mandatory until
        # promotion has completed.
        return self._result(
            HAState.PROMOTING,
            ("candidate-ownership-awaiting-authoritative-observation",),
            snapshot,
            replace(checkpoint, state=HAState.PROMOTING),
        )

    def suspicion_evidence(self, snapshot: ControllerSnapshot) -> dict[str, object]:
        """Pure diagnostic decomposition of the peer-freshness decision.

        Journal/presentation evidence only: boolean and age values naming the
        specific trigger. It never feeds decisions, timers or authority.
        """
        heartbeat = snapshot.peer_heartbeat
        received_at = snapshot.peer_received_at
        if heartbeat is None or received_at is None:
            return {
                "trigger": "peer-transport-stale",
                "evidence": ("peer-heartbeat-never-received=True",),
            }
        age = snapshot.now - received_at
        if not 0 <= age < self.peer_timeout_seconds:
            return {
                "trigger": "peer-transport-stale",
                "evidence": (
                    f"receive-age-seconds={age:.1f}",
                    f"peer-timeout-seconds={self.peer_timeout_seconds:.0f}",
                ),
            }
        cloud = snapshot.cloud
        authority = bool(heartbeat.authority_fresh(snapshot.now))
        service = bool(heartbeat.local_service_fresh(snapshot.now))
        identity = bool(
            heartbeat.observed_owner_id == heartbeat.node_id == cloud.observed_owner_node_id
        )
        attachments = bool(cloud.former_attachment_exact and cloud.candidate_attachment_absent)
        evidence = [
            f"receive-age-seconds={age:.1f}",
            f"owner-authority-fresh={authority}",
            f"owner-service-sample-fresh={service}",
            f"cloud-observation-authoritative={bool(cloud.authoritative)}",
            f"owner-identity-agreed={identity}",
            f"shared-attachment-exact={attachments}",
            f"fallback-health-fresh={bool(heartbeat.local_health_fresh(snapshot.now))}",
            f"fallback-service-healthy={bool(heartbeat.service_healthy)}",
            f"fallback-route-ready={bool(heartbeat.route_ready)}",
            f"fallback-promotion-ready={bool(heartbeat.promotion_ready)}",
        ]
        if authority and service and cloud.authoritative and identity and attachments:
            trigger = (
                "owner-path-transfer"
                if self._path_transfer_eligible(snapshot)
                else "owner-appears-fresh"
            )
        elif not authority:
            trigger = "owner-authority-stale"
        elif not service:
            trigger = "owner-health-sample-stale"
        elif not identity:
            trigger = "owner-identity-mismatch"
        else:
            # The only remaining presence failure is cloud/attachment evidence;
            # fallback readiness appears in the evidence lines.
            trigger = "cloud-attachment-drift"
        return {"trigger": trigger, "evidence": tuple(evidence)}

    def _peer_fresh(self, snapshot: ControllerSnapshot) -> bool:
        heartbeat = snapshot.peer_heartbeat
        received_at = snapshot.peer_received_at
        if (
            heartbeat is None
            or received_at is None
            or not 0 <= snapshot.now - received_at < self.peer_timeout_seconds
        ):
            return False
        owner_present = bool(
            heartbeat.authority_fresh(snapshot.now)
            and heartbeat.local_service_fresh(snapshot.now)
            and snapshot.cloud.authoritative
            and heartbeat.observed_owner_id
            == heartbeat.node_id
            == snapshot.cloud.observed_owner_node_id
            and snapshot.cloud.former_attachment_exact
            and snapshot.cloud.candidate_attachment_absent
        )
        if owner_present:
            return not self._path_transfer_eligible(snapshot)
        return bool(
            heartbeat.local_health_fresh(snapshot.now)
            and heartbeat.service_healthy
            and heartbeat.route_ready
            and heartbeat.promotion_ready
        )

    @staticmethod
    def _path_transfer_eligible(snapshot: ControllerSnapshot) -> bool:
        from ..ha_tunnel_policy import covers

        peer = snapshot.peer_heartbeat
        if (
            peer is None
            or not peer.authority_fresh(snapshot.now)
            or not peer.local_service_fresh(snapshot.now)
        ):
            return False
        claim = peer.tunnel_recovery
        if (
            claim is None
            or not claim["exhausted"]
            or peer.coverage_state != "unhealthy"
            or peer.fault_category != FaultCategory.COVERAGE_LOSS.value
        ):
            return False
        owner = claim["owner"]
        return bool(
            owner["owner"] == peer.node_id == snapshot.cloud.observed_owner_node_id
            and owner["cluster"] == snapshot.cluster_id
            and owner["allocation"] == snapshot.cloud.allocation_id
            and owner["epoch"] == snapshot.cloud.observed_owner_epoch
            and snapshot.readiness.sample_complete
            and snapshot.readiness.promotion_ready
            and not snapshot.readiness.cold_standby_ready
            and peer.required_destinations
            and covers(
                frozenset(snapshot.readiness.covered_destinations),
                frozenset(peer.required_destinations),
            )
        )

    def _peer_recent(self, snapshot: ControllerSnapshot) -> bool:
        received_at = snapshot.peer_received_at
        return bool(
            snapshot.peer_heartbeat is not None
            and received_at is not None
            and 0 <= snapshot.now - received_at < self.peer_timeout_seconds
        )

    @staticmethod
    def _parity_reasons(snapshot: ControllerSnapshot) -> tuple[str, ...]:
        peer = snapshot.peer_heartbeat
        if peer is None:
            return ("peer-generation-unavailable",)
        reasons: list[str] = []
        if peer.cluster_id != snapshot.cluster_id or peer.node_id != snapshot.peer_node_id:
            reasons.append("peer-identity-mismatch")
        expected_peer_role = (
            ConfiguredRole.PASSIVE
            if snapshot.configured_role is ConfiguredRole.ACTIVE
            else ConfiguredRole.ACTIVE
        )
        if peer.configured_role != expected_peer_role.value:
            reasons.append("peer-configured-role-mismatch")
        if peer.generation_id != snapshot.local_generation_id:
            reasons.append("generation-mismatch")
        if peer.digests.configuration != snapshot.local_digests.configuration:
            reasons.append("configuration-digest-mismatch")
        if peer.digests.static_routes != snapshot.local_digests.static_routes:
            reasons.append("static-route-digest-mismatch")
        if peer.digests.bgp_policy != snapshot.local_digests.bgp_policy:
            reasons.append("bgp-policy-digest-mismatch")
        return tuple(reasons)

    @staticmethod
    def _cloud_consistency_reasons(snapshot: ControllerSnapshot) -> tuple[str, ...]:
        cloud = snapshot.cloud
        reasons: list[str] = []
        if not cloud.allocation_id:
            reasons.append("shared-allocation-identity-missing")
        if not cloud.ownership_epoch:
            reasons.append("authoritative-ownership-epoch-missing")
        if cloud.former_owner_node_id != snapshot.peer_node_id:
            reasons.append("former-owner-identity-mismatch")
        if cloud.observed_owner_node_id not in {
            None,
            snapshot.local_node_id,
            snapshot.peer_node_id,
        }:
            reasons.append("unexpected-allocation-owner")
        if (
            cloud.former_attachment_absent
            and cloud.observed_owner_node_id == cloud.former_owner_node_id
        ):
            reasons.append("former-attachment-observation-inconsistent")
        if (
            cloud.observed_owner_node_id == snapshot.local_node_id
            and not cloud.candidate_attachment_exact
        ):
            reasons.append("candidate-owner-observation-without-exact-attachment")
        if (
            cloud.observed_owner_node_id == snapshot.local_node_id
            and not cloud.former_attachment_absent
        ):
            reasons.append("candidate-owner-observation-with-former-attachment-present")
        if cloud.candidate_attachment_exact and (
            cloud.observed_owner_node_id != snapshot.local_node_id
        ):
            reasons.append("candidate-attachment-observation-inconsistent")
        if cloud.ownership_re_read_exact and not cloud.candidate_attachment_exact:
            reasons.append("ownership-confirmation-without-exact-attachment")
        return tuple(reasons)

    def _block_or_disable(
        self,
        reason: str | tuple[str, ...],
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
    ) -> ControllerResult:
        reasons = (reason,) if isinstance(reason, str) else reason
        if snapshot.data_plane_mode in {DataPlaneMode.ACTIVE, DataPlaneMode.ORIGINATING}:
            return self._action(
                HAState.BLOCKED,
                reasons,
                snapshot,
                checkpoint,
                ActionKind.DISABLE_ACTIVE,
            )
        return self._result(
            HAState.BLOCKED,
            reasons,
            snapshot,
            replace(checkpoint, state=HAState.BLOCKED, suspect_since=None, suspicion_boot_id=None),
        )

    @staticmethod
    def _path_obligation_ready(
        snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        from ..ha_tunnel_policy import covers

        required = checkpoint.path_transfer_destinations
        return not required or bool(
            snapshot.readiness.sample_complete
            and snapshot.readiness.promotion_ready
            and not snapshot.readiness.cold_standby_ready
            and covers(frozenset(snapshot.readiness.covered_destinations), frozenset(required))
        )

    def _action(
        self,
        state: HAState,
        reasons: tuple[str, ...],
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
        kind: ActionKind,
    ) -> ControllerResult:
        if kind is ActionKind.STOP_FORMER_OWNER and not snapshot.transfer_effect_started:
            peer = snapshot.peer_heartbeat
            checkpoint = replace(
                checkpoint,
                path_transfer_destinations=(
                    peer.required_destinations
                    if peer is not None and self._path_transfer_eligible(snapshot)
                    else ()
                ),
            )
        sequence = checkpoint.sequence + 1
        target = (
            snapshot.cloud.former_owner_node_id
            if kind in _FORMER_OWNER_ACTIONS
            else snapshot.local_node_id
        )
        action = ControllerAction(
            kind=kind,
            operation_id=f"{snapshot.boot_id}:{sequence}:{kind.value}:{target}",
            boot_id=snapshot.boot_id,
            target_node_id=target,
            allocation_id=snapshot.cloud.allocation_id,
            ownership_epoch=snapshot.cloud.ownership_epoch,
            generation_id=snapshot.local_generation_id,
            digests=snapshot.local_digests,
            ownership_incarnation=checkpoint.ownership_incarnation,
            takeover_fence_required=(
                kind
                in {
                    ActionKind.PREPARE_CANDIDATE_DATAPLANE,
                    ActionKind.PREPARE_OWNER_ORIGINATION,
                    ActionKind.RECONCILE_ROUTES,
                }
                and self._transfer_in_progress(snapshot, checkpoint)
            ),
        )
        next_checkpoint = replace(
            checkpoint,
            sequence=sequence,
            state=state,
            pending_action=action,
        )
        if kind is ActionKind.ATTACH_CANDIDATE:
            next_checkpoint = replace(
                next_checkpoint,
                transfer_continuity=TransferContinuity(
                    attach_operation_id=action.operation_id,
                    allocation_id=action.allocation_id,
                    former_owner_node_id=snapshot.cloud.former_owner_node_id,
                    candidate_node_id=snapshot.local_node_id,
                    generation_id=action.generation_id,
                    digests=action.digests,
                    ownership_incarnation=action.ownership_incarnation,
                    pre_attach_revision=action.ownership_epoch,
                ),
            )
        return self._result(state, reasons, snapshot, next_checkpoint, action)

    @staticmethod
    def _postcondition(action: ControllerAction, snapshot: ControllerSnapshot) -> bool:
        cloud = snapshot.cloud
        kind = action.kind
        return {
            ActionKind.INSTALL_COLD_START_GUARD: snapshot.guard_boot_id == snapshot.boot_id
            and snapshot.data_plane_mode is DataPlaneMode.BLOCKED,
            ActionKind.ENTER_PASSIVE: snapshot.data_plane_mode is DataPlaneMode.PASSIVE,
            ActionKind.DISABLE_ACTIVE: snapshot.data_plane_mode
            in {DataPlaneMode.BLOCKED, DataPlaneMode.PASSIVE},
            ActionKind.PREPARE_OWNER_ORIGINATION: snapshot.data_plane_mode
            is DataPlaneMode.ORIGINATING
            and snapshot.readiness.origination_ready,
            ActionKind.REPAIR_LOCAL_DATAPLANE: (
                snapshot.completed_effect_operation_id == action.operation_id
            ),
            ActionKind.STOP_FORMER_OWNER: cloud.former_owner_compute_state is ComputeState.STOPPED,
            ActionKind.DETACH_FORMER_ATTACHMENT: cloud.former_attachment_absent,
            ActionKind.DETACH_CANDIDATE_FOR_REPROOF: bool(
                cloud.former_owner_compute_state is ComputeState.STOPPED
                and cloud.former_attachment_absent
                and not cloud.candidate_attachment_exact
                and cloud.observed_owner_node_id is None
            ),
            ActionKind.ATTACH_CANDIDATE: cloud.candidate_attachment_exact,
            ActionKind.CONFIRM_CANDIDATE_OWNERSHIP: cloud.transfer_complete(snapshot.local_node_id),
            ActionKind.PREPARE_CANDIDATE_DATAPLANE: bool(
                snapshot.readiness.promotion_ready
                and not snapshot.readiness.candidate_preparation_required
            ),
            ActionKind.RECONCILE_ROUTES: snapshot.routes_reconciled_context
            == replace(
                snapshot.route_reconciliation_context,
                ownership_incarnation=action.ownership_incarnation,
                operation_id=action.operation_id,
            ),
            ActionKind.ENABLE_ACTIVE: snapshot.data_plane_mode is DataPlaneMode.ACTIVE
            and cloud.local_attachment_exact(snapshot.local_node_id),
        }[kind]

    def pending_action_postcondition(
        self,
        action: ControllerAction,
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
    ) -> bool:
        """Return the exact full postcondition used to clear a pending action."""

        return bool(
            action.boot_id == snapshot.boot_id
            and self._postcondition(action, snapshot)
            and (
                action.kind in _LOCAL_SAFETY_ACTIONS
                or (
                    action.kind is ActionKind.ATTACH_CANDIDATE
                    and self._attach_completion_context_matches(action, snapshot, checkpoint)
                )
                or (
                    action.kind is not ActionKind.ATTACH_CANDIDATE
                    and self._pending_action_context_matches(action, snapshot, checkpoint)
                )
            )
        )

    def _pending_action_safe(
        self,
        action: ControllerAction,
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
    ) -> bool:
        """Revalidate mutable authority before replaying a checkpointed effect."""

        kind = action.kind
        cloud = snapshot.cloud
        expected_target = (
            cloud.former_owner_node_id if kind in _FORMER_OWNER_ACTIONS else snapshot.local_node_id
        )
        if action.target_node_id != expected_target:
            return False
        if kind in _LOCAL_SAFETY_ACTIONS:
            return True
        if not self._pending_action_context_matches(action, snapshot, checkpoint):
            return False
        if kind is ActionKind.PREPARE_OWNER_ORIGINATION:
            return bool(
                cloud.authoritative
                and self._local_ownership_safe(snapshot, checkpoint)
                and snapshot.data_plane_mode in {DataPlaneMode.PASSIVE, DataPlaneMode.ORIGINATING}
                and not snapshot.apply_locked
                and not snapshot.transfer_inhibited
                and not snapshot.emergency_active_only
                and not self._parity_reasons(snapshot)
                and snapshot.readiness.service_healthy
                and snapshot.readiness.sample_complete
                and snapshot.readiness.routing_hygiene_ready
                and not snapshot.readiness.local_defects
                and (
                    not action.takeover_fence_required
                    or (
                        cloud.transfer_complete(snapshot.local_node_id)
                        and self._transfer_intent_valid(snapshot, checkpoint)
                    )
                )
            )
        if not self._path_obligation_ready(snapshot, checkpoint):
            return False
        if kind is ActionKind.REPAIR_LOCAL_DATAPLANE:
            return bool(
                snapshot.readiness.fault_category is FaultCategory.LOCAL_DEFECT
                and self._pending_repair_authority(action, snapshot, checkpoint)
                and (
                    action.repair_mode is DataPlaneMode.ACTIVE
                    or (
                        snapshot.readiness.local_defects
                        == ("daemon-configuration-missing:strongswan",)
                        and snapshot.readiness.sample_complete
                    )
                )
            )
        if kind is ActionKind.PREPARE_CANDIDATE_DATAPLANE:
            return bool(
                cloud.authoritative
                and self._local_ownership_safe(snapshot, checkpoint)
                and (
                    not snapshot.transfer_inhibited
                    or self._standby_replacement_owner_recovery_allowed(
                        snapshot,
                        checkpoint,
                    )
                )
                and snapshot.data_plane_mode is DataPlaneMode.PASSIVE
                and snapshot.readiness.candidate_preparation_required
                and (
                    not action.takeover_fence_required
                    or (
                        cloud.transfer_complete(snapshot.local_node_id)
                        and self._transfer_intent_valid(snapshot, checkpoint)
                    )
                )
            )
        if not cloud.authoritative:
            return False
        if kind in _PASSIVE_REPLAY_ACTIONS and (
            snapshot.data_plane_mode is not DataPlaneMode.PASSIVE
            and not (
                kind is ActionKind.RECONCILE_ROUTES
                and snapshot.data_plane_mode is DataPlaneMode.ORIGINATING
            )
        ):
            return False
        if kind is ActionKind.ENABLE_ACTIVE:
            # Transfer inhibition fences ownership-changing work, not
            # forwarding restoration on the already-authoritative owner.  The
            # owner must still reprove every ordinary local forwarding gate.
            return bool(
                not snapshot.apply_locked
                and not snapshot.emergency_active_only
                and not self._parity_reasons(snapshot)
                and self._local_ownership_safe(snapshot, checkpoint)
                and snapshot.readiness.promotion_ready
                and self._routes_current(snapshot, checkpoint)
            )
        if kind is ActionKind.RECONCILE_ROUTES and (
            self._standby_replacement_owner_recovery_allowed(snapshot, checkpoint)
        ):
            return bool(
                snapshot.data_plane_mode is DataPlaneMode.PASSIVE
                and snapshot.readiness.promotion_ready
            )
        if not self._promotion_gates_clear(snapshot):
            return False
        if kind in {
            ActionKind.STOP_FORMER_OWNER,
            ActionKind.DETACH_FORMER_ATTACHMENT,
            ActionKind.DETACH_CANDIDATE_FOR_REPROOF,
            ActionKind.ATTACH_CANDIDATE,
            ActionKind.CONFIRM_CANDIDATE_OWNERSHIP,
        } and not self._transfer_intent_valid(snapshot, checkpoint):
            return False
        if checkpoint.path_transfer_destinations and not self._path_obligation_ready(
            snapshot, checkpoint
        ):
            return False
        if kind is ActionKind.STOP_FORMER_OWNER:
            if (
                checkpoint.path_transfer_destinations
                and not snapshot.transfer_effect_started
                and not self._path_transfer_eligible(snapshot)
            ):
                return False
            return cloud.observed_owner_node_id == cloud.former_owner_node_id
        if kind is ActionKind.DETACH_FORMER_ATTACHMENT:
            return bool(
                cloud.former_owner_compute_state is ComputeState.STOPPED
                and cloud.observed_owner_node_id == cloud.former_owner_node_id
            )
        if kind is ActionKind.ATTACH_CANDIDATE:
            return bool(
                cloud.former_owner_compute_state is ComputeState.STOPPED
                and cloud.former_attachment_absent
                and cloud.observed_owner_node_id is None
            )
        if kind is ActionKind.DETACH_CANDIDATE_FOR_REPROOF:
            return bool(
                cloud.former_owner_compute_state is ComputeState.STOPPED
                and cloud.former_attachment_absent
                and cloud.candidate_attachment_exact
                and cloud.observed_owner_node_id == snapshot.local_node_id
            )
        if kind is ActionKind.CONFIRM_CANDIDATE_OWNERSHIP:
            return bool(
                cloud.former_owner_compute_state is ComputeState.STOPPED
                and cloud.former_attachment_absent
                and cloud.candidate_attachment_exact
                and cloud.observed_owner_node_id == snapshot.local_node_id
            )
        if kind is ActionKind.RECONCILE_ROUTES:
            return (
                self._local_ownership_safe(snapshot, checkpoint)
                and snapshot.readiness.promotion_ready
            )
        return False

    def _standby_replacement_owner_recovery_allowed(
        self,
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
    ) -> bool:
        """Admit only local owner recovery behind the replacement writer gate."""

        return bool(
            snapshot.transfer_inhibited
            and snapshot.standby_replacement_inhibited
            and snapshot.transfer_intent is None
            and not snapshot.transfer_effect_started
            and not snapshot.apply_locked
            and not snapshot.emergency_active_only
            and snapshot.cloud.authoritative
            and snapshot.cloud.local_attachment_exact(snapshot.local_node_id)
            and self._local_ownership_safe(snapshot, checkpoint)
        )

    def _pending_repair_authority(
        self,
        action: ControllerAction,
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
    ) -> bool:
        """Reprove repair ownership independently of the native defect being repaired."""
        repair = checkpoint.repair_attempt
        if not (
            repair is not None
            and repair.operation_id == action.operation_id
            and self._repair_attempt_matches(repair, snapshot, checkpoint)
            and self._pending_action_context_matches(action, snapshot, checkpoint)
            and self._path_obligation_ready(snapshot, checkpoint)
            and snapshot.guard_boot_id == snapshot.boot_id
            and snapshot.data_plane_mode is action.repair_mode
            and not snapshot.apply_locked
            and not snapshot.transfer_inhibited
            and not snapshot.emergency_active_only
            and snapshot.transfer_intent is None
            and snapshot.readiness.routing_hygiene_ready
        ):
            return False
        if action.repair_mode is DataPlaneMode.PASSIVE:
            return self._standby_repair_authorized(snapshot)
        return bool(
            snapshot.readiness.protection_ready
            and snapshot.cloud.local_attachment_exact(snapshot.local_node_id)
            and self._local_ownership_safe(snapshot, checkpoint)
            and (
                self._routes_current(snapshot, checkpoint)
                or self._retained_routes_current(snapshot, checkpoint)
            )
        )

    @staticmethod
    def _pending_action_context_matches(
        action: ControllerAction,
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
    ) -> bool:
        return bool(
            action.allocation_id == snapshot.cloud.allocation_id
            and action.ownership_epoch == snapshot.cloud.ownership_epoch
            and action.generation_id == snapshot.local_generation_id
            and action.digests == snapshot.local_digests
            and action.ownership_incarnation == checkpoint.ownership_incarnation
        )

    @staticmethod
    def _attach_completion_context_matches(
        action: ControllerAction,
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
    ) -> bool:
        """Bind attach completion to the exact newer Compute revision."""

        cloud = snapshot.cloud
        continuity = checkpoint.transfer_continuity
        if continuity is None or continuity.attach_operation_id != action.operation_id:
            return False
        pre_revision = continuity.pre_attach_revision
        observed_revision = cloud.ownership_epoch
        try:
            revisions_advance = bool(
                pre_revision.isascii()
                and observed_revision.isascii()
                and pre_revision.isdecimal()
                and observed_revision.isdecimal()
                and int(pre_revision) > 0
                and int(observed_revision) > int(pre_revision)
            )
        except ValueError:
            revisions_advance = False
        return bool(
            revisions_advance
            and cloud.authoritative
            and action.target_node_id == snapshot.local_node_id
            and action.allocation_id == cloud.allocation_id
            and action.generation_id == snapshot.local_generation_id
            and action.digests == snapshot.local_digests
            and action.ownership_incarnation == checkpoint.ownership_incarnation
            and cloud.former_owner_node_id == snapshot.peer_node_id
            and cloud.former_owner_compute_state is ComputeState.STOPPED
            and cloud.former_attachment_absent
            and cloud.candidate_attachment_exact
            and cloud.observed_owner_node_id == snapshot.local_node_id
        )

    @staticmethod
    def _continuity_matches(
        continuity: TransferContinuity | None,
        snapshot: ControllerSnapshot,
        *,
        require_post: bool,
    ) -> bool:
        if continuity is None:
            return False
        return bool(
            (not require_post or continuity.post_attach_revision == snapshot.cloud.ownership_epoch)
            and continuity.allocation_id == snapshot.cloud.allocation_id
            and continuity.former_owner_node_id == snapshot.peer_node_id
            and continuity.candidate_node_id == snapshot.local_node_id
            and continuity.generation_id == snapshot.local_generation_id
            and continuity.digests == snapshot.local_digests
        )

    def _promotion_gates_clear(self, snapshot: ControllerSnapshot) -> bool:
        return not (
            snapshot.apply_locked
            or snapshot.transfer_inhibited
            or snapshot.emergency_active_only
            or self._parity_reasons(snapshot)
            or not snapshot.readiness.transfer_ready
        )

    def _transfer_intent_valid(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        intent = snapshot.transfer_intent
        if intent is TransferIntent.PLANNED_FAILBACK:
            return snapshot.configured_role is ConfiguredRole.ACTIVE
        if intent is TransferIntent.PLANNED_FAILOVER:
            return snapshot.configured_role is ConfiguredRole.PASSIVE
        if intent is TransferIntent.AUTOMATIC_FAILOVER:
            if snapshot.transfer_effect_started:
                return True
        elif intent is not None:
            return False
        return bool(
            checkpoint.suspect_since is not None
            and snapshot.now - checkpoint.suspect_since >= self.suspicion_seconds
            and not self._peer_fresh(snapshot)
        )

    @staticmethod
    def _transfer_in_progress(
        snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        return bool(snapshot.transfer_intent is not None or checkpoint.suspect_since is not None)

    @staticmethod
    def owner_route_refresh(action: ControllerAction, snapshot: ControllerSnapshot) -> bool:
        """Return whether an action refreshes the forwarding owner's routes in place."""

        return bool(
            action.kind is ActionKind.RECONCILE_ROUTES
            and not action.takeover_fence_required
            and action.target_node_id == snapshot.local_node_id
            and snapshot.data_plane_mode is DataPlaneMode.ACTIVE
        )

    def _owner_route_refresh_admissible(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        """Admit an in-place route refresh only for a settled, unfenced owner.

        A consumed local repair does not block it: the repair restarts daemons
        and BGP relearns its prefixes, and the repair's health verification
        can only resume once the owner's routes are current again.
        """

        return bool(
            not self._parity_reasons(snapshot)
            and self._owner_route_refresh_settled(snapshot, checkpoint)
        )

    def _owner_route_refresh_settled(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        """Every owner-refresh gate except agreement between the two members."""

        return bool(
            snapshot.data_plane_mode is DataPlaneMode.ACTIVE
            and snapshot.guard_boot_id == snapshot.boot_id
            and snapshot.cloud.authoritative
            and not snapshot.apply_locked
            and not snapshot.emergency_active_only
            and not snapshot.transfer_inhibited
            and not snapshot.standby_replacement_inhibited
            and not snapshot.transfer_effect_started
            and not self._transfer_in_progress(snapshot, checkpoint)
            and self._local_ownership_safe(snapshot, checkpoint)
            and snapshot.readiness.protection_ready
            and snapshot.readiness.fault_category is FaultCategory.NONE
        )

    @staticmethod
    def _planned_transfer_requested(snapshot: ControllerSnapshot) -> bool:
        return snapshot.transfer_intent in {
            TransferIntent.PLANNED_FAILBACK,
            TransferIntent.PLANNED_FAILOVER,
        }

    def _local_ownership_safe(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        cloud = snapshot.cloud
        if not cloud.local_attachment_exact(snapshot.local_node_id):
            return False
        if self._transfer_in_progress(snapshot, checkpoint):
            if not cloud.transfer_complete(snapshot.local_node_id):
                return False
            continuity = checkpoint.transfer_continuity
            return bool(
                self._continuity_matches(continuity, snapshot, require_post=True)
                and continuity is not None
                and continuity.ownership_confirmed
            )
        if (
            snapshot.restoration_route_authority is not None
            and snapshot.restoration_route_authority.ownership_incarnation
            == checkpoint.ownership_incarnation
            and (
                not checkpoint.ownership_continuity_invalidated
                or snapshot.restoration_route_authority.operator_request_id is not None
            )
            and cloud.transfer_complete(snapshot.local_node_id)
        ):
            # Fresh restoration reconciliation remains subject to all route/forwarding gates.
            return True
        if snapshot.configured_role is ConfiguredRole.ACTIVE:
            # A stable configured-active baseline may be adopted after a fresh
            # exact cloud read, but invalidated route evidence is still forced
            # through owner-gated reconciliation before forwarding.
            return True
        return bool(
            not checkpoint.ownership_continuity_invalidated
            and checkpoint.established_ownership_context == snapshot.ownership_context
        )

    def _invalidate_ownership_if_lost(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> ControllerCheckpoint:
        """Persist loss of exact ownership independently of caller epochs."""

        cloud = snapshot.cloud
        if not cloud.authoritative or cloud.local_attachment_exact(snapshot.local_node_id):
            return checkpoint
        continuity = checkpoint.transfer_continuity
        if (
            cloud.observed_owner_node_id == snapshot.local_node_id
            and cloud.candidate_attachment_exact
            and cloud.former_attachment_absent
            and self._continuity_matches(continuity, snapshot, require_post=True)
            and continuity is not None
            and not continuity.ownership_confirmed
        ):
            # The attach completed at the exact expected Compute revision, but
            # the independent ownership re-read has not completed yet.  Keep
            # the durable attach proof while continuing to treat the node as a
            # non-owner until confirmation succeeds.
            return checkpoint
        passive_repair = checkpoint.repair_attempt
        if not (
            passive_repair is not None
            and passive_repair.repair_mode is DataPlaneMode.PASSIVE
            and snapshot.data_plane_mode is DataPlaneMode.PASSIVE
            and checkpoint.ownership_continuity_invalidated
            and VMHAController._repair_attempt_matches(passive_repair, snapshot, checkpoint)
        ):
            passive_repair = None
        return replace(
            checkpoint,
            established_ownership_context=None,
            ownership_continuity_invalidated=True,
            transfer_continuity=None,
            repair_attempt=passive_repair,
            ownership_incarnation=(
                checkpoint.ownership_incarnation
                if checkpoint.ownership_continuity_invalidated
                else checkpoint.ownership_incarnation + 1
            ),
        )

    @staticmethod
    def _route_context(
        snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> RouteReconciliationContext:
        return replace(
            snapshot.route_reconciliation_context,
            ownership_incarnation=checkpoint.ownership_incarnation,
        )

    def _routes_current(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        reconciled = snapshot.routes_reconciled_context
        return bool(
            not checkpoint.ownership_continuity_invalidated
            and reconciled is not None
            and reconciled.operation_id
            and replace(reconciled, operation_id="") == self._route_context(snapshot, checkpoint)
        )

    def _retained_routes_current(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        retained = snapshot.established_routes_context
        return bool(
            not checkpoint.ownership_continuity_invalidated
            and retained is not None
            and retained.operation_id
            and replace(retained, operation_id="") == self._route_context(snapshot, checkpoint)
        )

    def owner_routes_confirmed(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        """Require an exact live or retained receipt for this ownership incarnation."""
        return self._routes_current(snapshot, checkpoint) or self._retained_routes_current(
            snapshot, checkpoint
        )

    def _owner_route_mutation_unfinished(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> bool:
        """Whether an unfinished route mutation carries this owner's exact authority."""

        pending = snapshot.pending_route_mutation_context
        return bool(
            not checkpoint.ownership_continuity_invalidated
            and pending is not None
            and pending.operation_id
            and replace(pending, operation_id="") == self._route_context(snapshot, checkpoint)
        )

    @staticmethod
    def _result(
        state: HAState,
        reasons: tuple[str, ...],
        snapshot: ControllerSnapshot,
        checkpoint: ControllerCheckpoint,
        action: ControllerAction | None = None,
    ) -> ControllerResult:
        return ControllerResult(
            state=state,
            reasons=reasons,
            forwarding_enabled=bool(
                action is None
                and state
                in {HAState.ACTIVE, HAState.DEGRADED, HAState.DEGRADED_PATH, HAState.REPAIRING}
                and snapshot.data_plane_mode is DataPlaneMode.ACTIVE
                and snapshot.cloud.local_attachment_exact(snapshot.local_node_id)
            ),
            action=action,
            checkpoint=checkpoint,
        )


_OWNER_REFRESH_INITIAL_BACKOFF_SECONDS = 5.0
_OWNER_REFRESH_MAX_BACKOFF_SECONDS = 60.0


class AutomaticStopCancelled(RuntimeError):
    """Admission durably retired an exact, uncommitted automatic Stop."""

    def __init__(self, checkpoint: ControllerCheckpoint) -> None:
        super().__init__("automatic Stop cancelled after fresh peer evidence")
        self.checkpoint = checkpoint


class FormerOwnerStopPending(RuntimeError):
    """An exact Stop is in progress; retain its checkpoint and yield this pass."""


class RecoverableController:
    """Small orchestration shell enforcing checkpoint-before-effect ordering."""

    def __init__(
        self,
        *,
        policy: VMHAController,
        snapshots: SnapshotPort,
        checkpoints: CheckpointStore,
        effects: EffectPort,
        before_observe: Callable[[ControllerCheckpoint], None] | None = None,
        decision_observer: (
            Callable[[ControllerSnapshot, ControllerCheckpoint, ControllerResult], None] | None
        ) = None,
        decision_preflights: tuple[
            Callable[[ControllerSnapshot, ControllerCheckpoint, ControllerResult], bool], ...
        ] = (),
    ) -> None:
        self.before_observe = before_observe or (lambda _checkpoint: None)
        self.policy = policy
        self.snapshots = snapshots
        self.checkpoints = checkpoints
        self.effects = effects
        self.decision_observer = decision_observer or (
            lambda _snapshot, _checkpoint, _decision: None
        )
        self.decision_preflights = decision_preflights
        self._owner_refresh_retry_at: float | None = None
        self._owner_refresh_backoff = 0.0
        # Last failed in-place refresh, for the agent journal only.
        self.owner_refresh_error: str | None = None

    def step(self) -> ControllerResult:
        checkpoint = self.checkpoints.load()
        try:
            self.before_observe(checkpoint)
        except FormerOwnerStopPending:
            return self._waiting_for_stop(self.snapshots.observe(), checkpoint)
        snapshot = self.snapshots.observe()
        decision = self.policy.decide(snapshot, checkpoint)
        # A renewal can arrive during a tunnel probe. Give each owner one
        # turn on the latest evidence, without looping or reusing authority.
        for preflight in self.decision_preflights:
            if not preflight(snapshot, checkpoint, decision):
                continue
            checkpoint = self.checkpoints.load()
            snapshot = self.snapshots.observe()
            decision = self.policy.decide(snapshot, checkpoint)
        owner_refresh = decision.action is not None and VMHAController.owner_route_refresh(
            decision.action, snapshot
        )
        if (
            owner_refresh
            and self._owner_refresh_retry_at is not None
            and snapshot.now < self._owner_refresh_retry_at
        ):
            # Back off without persisting the refresh intent, so the owner stays
            # quiescent (no pending action) and an operator apply is admitted.
            return self._owner_refresh_deferred(snapshot, checkpoint)
        if decision.checkpoint != checkpoint:
            self.checkpoints.save(decision.checkpoint)
        self.decision_observer(snapshot, checkpoint, decision)
        if decision.action is not None:
            try:
                self.effects.apply(decision.action)
            except FormerOwnerStopPending:
                return self._waiting_for_stop(snapshot, decision.checkpoint)
            except AutomaticStopCancelled as cancelled:
                if decision.action.kind is not ActionKind.STOP_FORMER_OWNER:
                    raise
                return replace(
                    decision,
                    state=HAState.NORMAL,
                    reasons=("automatic-stop-cancelled-peer-healthy",),
                    action=None,
                    checkpoint=cancelled.checkpoint,
                    forwarding_enabled=False,
                )
            except Exception as error:
                if not owner_refresh:
                    raise
                # A failed in-place refresh proves nothing about ownership or
                # forwarding safety. Release its intent and retry a fresh
                # refresh after a bounded backoff; each later step re-derives
                # authority from fresh evidence and fences if it no longer
                # holds. A partially applied route mutation stays durable in the
                # route store and is recovered by the next refresh or apply.
                self._owner_refresh_backoff = min(
                    _OWNER_REFRESH_MAX_BACKOFF_SECONDS,
                    max(_OWNER_REFRESH_INITIAL_BACKOFF_SECONDS, self._owner_refresh_backoff * 2),
                )
                self._owner_refresh_retry_at = snapshot.now + self._owner_refresh_backoff
                self.owner_refresh_error = f"{type(error).__name__}: {error}"[:300]
                return self._owner_refresh_deferred(snapshot, decision.checkpoint)
            if owner_refresh:
                self._owner_refresh_retry_at = None
                self._owner_refresh_backoff = 0.0
                self.owner_refresh_error = None
        return decision

    def _owner_refresh_deferred(
        self, snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> ControllerResult:
        """Hold a deferred owner refresh as degraded routing with no pending action."""

        pending = checkpoint.pending_action
        if pending is not None and VMHAController.owner_route_refresh(pending, snapshot):
            checkpoint = replace(checkpoint, pending_action=None, state=HAState.DEGRADED)
            self.checkpoints.save(checkpoint)
        return VMHAController._result(
            HAState.DEGRADED,
            (OWNER_ROUTE_REFRESH_DEFERRED,),
            snapshot,
            checkpoint,
        )

    @staticmethod
    def _waiting_for_stop(
        snapshot: ControllerSnapshot, checkpoint: ControllerCheckpoint
    ) -> ControllerResult:
        # Waiting grants no mutation authority. A restarted runtime may still be
        # BLOCKED behind its current-boot guard while an accepted Stop settles.
        pending = checkpoint.pending_action
        if (
            pending is None
            or pending.kind is not ActionKind.STOP_FORMER_OWNER
            or snapshot.guard_boot_id != snapshot.boot_id
            or snapshot.data_plane_mode not in {DataPlaneMode.PASSIVE, DataPlaneMode.BLOCKED}
        ):
            raise RuntimeError("pending former-owner Stop requires a locally fenced controller")
        return ControllerResult(
            state=HAState.FENCING,
            reasons=("former-owner-stop-pending",),
            forwarding_enabled=False,
            action=None,
            checkpoint=checkpoint,
        )
