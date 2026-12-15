"""Closed inert resource records; codecs establish no storage or current authority."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from threading import Event

from jsonschema import Draft202012Validator
from referencing import Registry
from rfc8785 import IntegerDomainError

from ai_support import resource_coverage as c3
from ai_support import resource_observation_candidates as c2
from ai_support import resource_policy as c1
from ai_support import resource_recovery as c4
from ai_support.contracts import canonical_json, strict_json

_MAX = 2**53 - 1
_COMPONENT = 1048576
_REQUEST = 16777216
_RAW = 134217728
_RECORD = 268435456
_SCHEMA_SIZE = 1_415_756
_SCHEMA_SHA = "baa84bebc4f219859bd26b079c32e98ce00e7b5eabcc1fdfbb3f4b6bb28d54fa"
_FORMAT = "aep.resource-control-store-request.v1"

_UNITS = {
    "memory_bytes": "bytes",
    "storage_bytes": "bytes",
    "storage_inodes": "count",
    "pids": "count",
    "cpu_throttled_basis_points": "basis_points",
    "control_latency_ms": "milliseconds",
}
_SCOPES = ("container", "ancestor", "node", "volume")
_SOURCE_KINDS = ("trusted_node_adapter", "trusted_runtime_guard", "workspace_advisory")
_RECOVERY_REASONS = (
    "not_recovery_state",
    "identity_changed",
    "qualification_unknown",
    "evidence_missing",
    "evidence_stale",
    "evidence_incomplete",
    "sequence_unresolved",
    "clock_unresolved",
    "coverage_gap",
    "metric_unsafe",
    "pressure_present",
    "reservation_unresolved",
    "authority_unknown",
    "authority_expired",
    "lease_lost",
    "lease_unknown",
    "containment_unresolved",
    "deadline_untranslated",
    "deadline_expired",
    "stable_window_pending",
    "same_epoch_eligible",
    "new_epoch_eligible",
)
_RECOVERY_ACTIONS = (
    "preserve_stop_deadline",
    "stop_or_reconcile_original_runtime",
    "refresh_current_authority_and_lease",
    "verify_reservation_snapshot",
    "prove_predecessor_fenced_and_quiescent",
    "obtain_initiating_user_resume",
    "admit_new_execution_epoch",
    "reconstruct_under_new_epoch",
    "persist_candidate_cas",
    "recheck_before_dispatch",
)


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ControllerFence:
    acquisition_request_id: str
    binding_sha256: str
    controller_id: str
    custody_evidence_sha256: str
    epoch: int
    predecessor_fence_sha256: str | None
    receive_clock_id: str
    resource_generation: int


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class CurrentRecoveryFences:
    authority_revision: int
    binding_sha256: str
    cancellation_revision: int
    containment_receipt_sha256: str
    decision_revision: int
    lease_epoch: int
    lease_id: str
    owner_clock_pin: OwnerClockPin
    recovery_revision: int
    registration_revision: int
    reservation_snapshot_sha256: str
    resource_generation: int
    source_head_revisions: tuple[SourceHeadRevision, ...]
    stop_sha256: str | None


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class DurableIngestionReceipt:
    batch_candidate_sha256: str
    batch_sha256: str
    binding_sha256: str
    controller_fence: ControllerFence
    coverage_candidate_sha256: str
    custody_sha256: str
    dispatch_allowed: bool = field(default=False, init=False)
    first_received_pins: c2.ObservationReceivePins
    observation_receipt: bytes
    prior_source_heads: tuple[SourceHeadRevision, ...]
    qualified_for_runtime: bool = field(default=False, init=False)
    registration_id: str
    registration_revision: int
    registration_sha256: str
    release_reservations: bool = field(default=False, init=False)
    request_id: str
    request_sha256: str
    resource_generation: int
    source_heads: tuple[SourceHeadRevision, ...]


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class DurableRecoveryReceipt:
    candidate_sha256: str
    controller_fence: ControllerFence
    dispatch_allowed: bool = field(default=False, init=False)
    evidence_sha256: str
    history_sha256: str
    preserved_stop_sha256: str | None
    prior_recovery_revision: int
    recovery_revision: int
    release_reservations: bool = field(default=False, init=False)
    request_id: str
    request_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ExpectedRecoveryHead:
    authority_revision: int
    binding_sha256: str
    decision_revision: int
    lease_epoch: int
    lease_id: str
    recovery_revision: int
    registration_revision: int
    resource_generation: int
    source_head_revisions: tuple[SourceHeadRevision, ...]
    stop_sha256: str | None


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class OwnerClockPin:
    evidence_sha256: str
    observation_id: str
    observed_at: str
    observed_monotonic_ms: int
    receive_clock_id: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class RegistrationReceipt:
    accepted_at: str
    binding_sha256: str
    controller_fence: ControllerFence
    dispatch_allowed: bool = field(default=False, init=False)
    platform_profile_digest: str
    policy_sha256: str
    profile_sha256: str
    qualification_receipt_ids: tuple[str, ...]
    receive_clock_id: str
    registration_id: str
    registration_sha256: str
    request_sha256: str
    revision: int
    source_assignments: tuple[SourceAssignment, ...]
    topology_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class RegistrationStatusReceipt:
    controller_fence: ControllerFence
    dispatch_allowed: bool = field(default=False, init=False)
    evidence_sha256: str
    prior_status_revision: int
    registration_id: str
    request_id: str
    request_sha256: str
    status: str
    status_revision: int


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class SourceAssignment:
    allowed_condition_keys: tuple[c3.RecoveryConditionKey, ...]
    allowed_metric_keys: tuple[c3.RecoveryMetricKey, ...]
    authenticated_subject_sha256: str
    clock_correlation_id: str
    scope: str
    scope_uid: str
    source_id: str
    source_incarnation: str
    source_kind: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class SourceHeadRevision:
    last_sequence: int
    revision: int
    source_id: str
    source_incarnation: str


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class StoreScope:
    binding_json: bytes
    binding_sha256: str
    resource_generation: int


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class StoreSnapshot:
    controller_fence: ControllerFence
    dispatch_allowed: bool = field(default=False, init=False)
    qualified_for_runtime: bool = field(default=False, init=False)
    receive_custody: c3.CoverageReceiveCustody
    recovery_revision: int
    recovery_state: c4.RecoveryState | None
    registration_receipt: RegistrationReceipt
    registration_status: str
    registration_status_revision: int
    replay_snapshot: c2.ObservationReplaySnapshot
    retained_request_ids: tuple[str, ...]
    scope: StoreScope
    source_heads: tuple[SourceHeadRevision, ...]


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class EvidenceBlob:
    evidence_id: str
    media_type: str
    content: bytes


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ResourceControlRequest:
    format: str
    operation: str
    request_id: str
    scope: StoreScope
    original_controller_fence: ControllerFence | None
    payload: tuple[tuple[str, object], ...]
    evidence: tuple[EvidenceBlob, ...]
    canonical_bytes: bytes


def _require(condition, code="shape"):
    if not condition:
        raise ValueError("resource_control_" + code)


def _cancel(event):
    _require(type(event) is Event)
    state = event.__dict__
    _require(type(state) is dict and len(state) == 2)
    _require(dict.__sizeof__(state) <= 1024)
    _require(all(type(key) is str for key in state))
    _require("_cond" in state and "_flag" in state)
    _require(type(state["_flag"]) is bool)
    if Event.is_set(event):
        raise RuntimeError("resource_control_cancelled")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


# Fixed trusted layouts: class identity is checked before each direct slot projection.
_LAYOUTS = (
    (
        "ClockCorrelation",
        c3.ClockCorrelation,
        (
            ("correlation_id", ("text", 128)),
            ("evidence_sha256", ("digest",)),
            ("maximum_transport_lag_ms", ("integer", 0, 9007199254740991)),
            ("method_id", ("text", 128)),
            ("offset_lower_ms", ("integer", -9007199254740991, 9007199254740991)),
            ("offset_upper_ms", ("integer", -9007199254740991, 9007199254740991)),
            ("receive_clock_id", ("text", 128)),
            ("source_clock_id", ("text", 128)),
            ("source_id", ("text", 128)),
            ("source_incarnation", ("text", 128)),
            ("valid_from_ms", ("integer", 0, 9007199254740991)),
            ("valid_until_ms", ("integer", 0, 9007199254740991)),
        ),
        lambda value: (
            value.correlation_id,
            value.evidence_sha256,
            value.maximum_transport_lag_ms,
            value.method_id,
            value.offset_lower_ms,
            value.offset_upper_ms,
            value.receive_clock_id,
            value.source_clock_id,
            value.source_id,
            value.source_incarnation,
            value.valid_from_ms,
            value.valid_until_ms,
        ),
    ),
    (
        "CoverageIngestionInput",
        c3.CoverageIngestionInput,
        (
            ("first_ingestion_candidate", ("optional", ("record", "ObservationBatchCandidate"))),
            ("first_receive", ("record", "ObservationReceivePins")),
            ("original_batch_json", ("bytes", "ResourceObservationBatch")),
            ("receipt_id", ("text", 128)),
        ),
        lambda value: (
            value.first_ingestion_candidate,
            value.first_receive,
            value.original_batch_json,
            value.receipt_id,
        ),
    ),
    (
        "CoverageMethodReceipt",
        c3.CoverageMethodReceipt,
        (
            ("method_id", ("text", 128)),
            ("receipt_id", ("text", 128)),
            ("receipt_sha256", ("digest",)),
        ),
        lambda value: (
            value.method_id,
            value.receipt_id,
            value.receipt_sha256,
        ),
    ),
    (
        "CoverageQualification",
        c3.CoverageQualification,
        (
            ("declaration_json", ("bytes", "PlatformQualification")),
            ("method_receipts", ("many", ("record", "CoverageMethodReceipt"), 64)),
            ("qualification_receipt_id", ("text", 128)),
            ("qualification_receipt_sha256", ("digest",)),
        ),
        lambda value: (
            value.declaration_json,
            value.method_receipts,
            value.qualification_receipt_id,
            value.qualification_receipt_sha256,
        ),
    ),
    (
        "CoverageReceiveCustody",
        c3.CoverageReceiveCustody,
        (
            ("current", ("optional", ("record", "CoverageIngestionInput"))),
            ("retained", ("many", ("record", "CoverageIngestionInput"), 64)),
        ),
        lambda value: (
            value.current,
            value.retained,
        ),
    ),
    (
        "CoverageRegistration",
        c3.CoverageRegistration,
        (
            ("observation", ("record", "ObservationRegistration")),
            ("recovery", ("record", "RecoveryRegistration")),
        ),
        lambda value: (
            value.observation,
            value.recovery,
        ),
    ),
    (
        "RecoveryConditionInterval",
        c3.RecoveryConditionInterval,
        (
            ("bound_receipt_id", ("text", 128)),
            ("bound_receipt_sha256", ("digest",)),
            ("covered_end_ms", ("integer", 0, 9007199254740991)),
            ("covered_start_ms", ("integer", 0, 9007199254740991)),
            ("first_received_at", ("utc",)),
            ("first_received_monotonic_ms", ("integer", 0, 9007199254740991)),
            ("ingestion_receipt_id", ("text", 128)),
            ("key", ("record", "RecoveryConditionKey")),
            ("receive_clock_id", ("text", 128)),
            ("sequence", ("integer", 1, 9007199254740991)),
            ("source_evidence_sha256", ("digest",)),
            ("status", ("text", 128)),
        ),
        lambda value: (
            value.bound_receipt_id,
            value.bound_receipt_sha256,
            value.covered_end_ms,
            value.covered_start_ms,
            value.first_received_at,
            value.first_received_monotonic_ms,
            value.ingestion_receipt_id,
            value.key,
            value.receive_clock_id,
            value.sequence,
            value.source_evidence_sha256,
            value.status,
        ),
    ),
    (
        "RecoveryConditionKey",
        c3.RecoveryConditionKey,
        (
            ("condition_id", ("text", 128)),
            ("scope", ("text", 128)),
            ("scope_uid", ("text", 128)),
            ("semantics_sha256", ("digest",)),
            ("source_id", ("text", 128)),
            ("source_incarnation", ("text", 128)),
            ("source_kind", ("text", 128)),
        ),
        lambda value: (
            value.condition_id,
            value.scope,
            value.scope_uid,
            value.semantics_sha256,
            value.source_id,
            value.source_incarnation,
            value.source_kind,
        ),
    ),
    (
        "RecoveryCoverageCandidate",
        c3.RecoveryCoverageCandidate,
        (
            ("condition_intervals", ("many", ("record", "RecoveryConditionInterval"), 64)),
            ("input_fingerprint", ("digest",)),
            ("intervals", ("many", ("record", "RecoveryInterval"), 64)),
            ("qualified_for_runtime", ("false",)),
        ),
        lambda value: (
            value.condition_intervals,
            value.input_fingerprint,
            value.intervals,
            value.qualified_for_runtime,
        ),
    ),
    (
        "RecoveryInterval",
        c3.RecoveryInterval,
        (
            ("bound_method", ("text", 128)),
            ("bound_receipt_id", ("text", 128)),
            ("bound_receipt_sha256", ("digest",)),
            ("complete", ("boolean",)),
            ("covered_end_ms", ("integer", 0, 9007199254740991)),
            ("covered_start_ms", ("integer", 0, 9007199254740991)),
            ("effective_limit", ("optional", ("integer", 0, 9007199254740991))),
            ("first_received_at", ("utc",)),
            ("first_received_monotonic_ms", ("integer", 0, 9007199254740991)),
            ("ingestion_receipt_id", ("text", 128)),
            ("key", ("record", "RecoveryMetricKey")),
            ("max_usage", ("optional", ("integer", 0, 9007199254740991))),
            ("min_available", ("optional", ("integer", 0, 9007199254740991))),
            ("observation_json", ("bytes", "ResourceObservation")),
            ("observation_sha256", ("digest",)),
            ("receive_clock_id", ("text", 128)),
        ),
        lambda value: (
            value.bound_method,
            value.bound_receipt_id,
            value.bound_receipt_sha256,
            value.complete,
            value.covered_end_ms,
            value.covered_start_ms,
            value.effective_limit,
            value.first_received_at,
            value.first_received_monotonic_ms,
            value.ingestion_receipt_id,
            value.key,
            value.max_usage,
            value.min_available,
            value.observation_json,
            value.observation_sha256,
            value.receive_clock_id,
        ),
    ),
    (
        "RecoveryMetricKey",
        c3.RecoveryMetricKey,
        (
            ("metric", ("text", 128)),
            ("rule_id", ("text", 128)),
            ("scope", ("text", 128)),
            ("scope_uid", ("text", 128)),
            ("signal_slot", ("text", 128)),
            ("source_id", ("text", 128)),
            ("source_incarnation", ("text", 128)),
            ("source_kind", ("text", 128)),
            ("unit", ("text", 128)),
        ),
        lambda value: (
            value.metric,
            value.rule_id,
            value.scope,
            value.scope_uid,
            value.signal_slot,
            value.source_id,
            value.source_incarnation,
            value.source_kind,
            value.unit,
        ),
    ),
    (
        "RecoveryRegistration",
        c3.RecoveryRegistration,
        (
            ("binding_json", ("bytes", "Binding")),
            ("condition_keys", ("many", ("record", "RecoveryConditionKey"), 64)),
            ("metric_keys", ("many", ("record", "RecoveryMetricKey"), 64)),
            ("platform_profile_digest", ("digest",)),
            ("policy_sha256", ("digest",)),
            ("profile_id", ("text", 128)),
            ("profile_sha256", ("digest",)),
            ("qualification_receipt_id", ("text", 128)),
            ("qualification_receipt_sha256", ("digest",)),
            ("receive_clock_id", ("text", 128)),
            ("registration_sha256", ("digest",)),
            ("resource_binding_id", ("text", 128)),
            ("resource_generation", ("integer", 1, 9007199254740991)),
            ("runtime_binding_id", ("text", 128)),
        ),
        lambda value: (
            value.binding_json,
            value.condition_keys,
            value.metric_keys,
            value.platform_profile_digest,
            value.policy_sha256,
            value.profile_id,
            value.profile_sha256,
            value.qualification_receipt_id,
            value.qualification_receipt_sha256,
            value.receive_clock_id,
            value.registration_sha256,
            value.resource_binding_id,
            value.resource_generation,
            value.runtime_binding_id,
        ),
    ),
    (
        "ObservationBatchCandidate",
        c2.ObservationBatchCandidate,
        (
            ("batch_sha256", ("digest",)),
            ("disposition", ("text", 128)),
            ("input_fingerprint", ("digest",)),
            ("prior_receipt_id", ("optional", ("text", 128))),
            ("proposed_sequence_deltas", ("many", ("record", "ObservationSequenceDelta"), 64)),
            ("qualified_for_runtime", ("false",)),
            ("reason_codes", ("many", ("text", 128), 6)),
            ("received_time_pins", ("record", "ObservationReceivePins")),
            ("replay_receipts", ("many", ("record", "ObservationReplayReceipt"), 64)),
            ("validated_observation_bytes", ("many", ("bytes", "ResourceObservation"), 64)),
            ("validated_observation_ids", ("many", ("text", 128), 64)),
        ),
        lambda value: (
            value.batch_sha256,
            value.disposition,
            value.input_fingerprint,
            value.prior_receipt_id,
            value.proposed_sequence_deltas,
            value.qualified_for_runtime,
            value.reason_codes,
            value.received_time_pins,
            value.replay_receipts,
            value.validated_observation_bytes,
            value.validated_observation_ids,
        ),
    ),
    (
        "ObservationReceivePins",
        c2.ObservationReceivePins,
        (
            ("receive_clock_id", ("text", 128)),
            ("received_at", ("utc",)),
            ("received_monotonic_ms", ("integer", 0, 9007199254740991)),
        ),
        lambda value: (
            value.receive_clock_id,
            value.received_at,
            value.received_monotonic_ms,
        ),
    ),
    (
        "ObservationRegistration",
        c2.ObservationRegistration,
        (
            (
                "max_age_ms_per_scope",
                ("many", ("fixed", (("text", 128), ("integer", 0, 9007199254740991))), 4),
            ),
            ("max_clock_skew_ms", ("integer", 0, 9007199254740991)),
            ("receive_clock_id", ("text", 128)),
            ("registered_sources", ("many", ("record", "ObservationSource"), 256)),
            (
                "required_keys",
                ("many", ("fixed", (("text", 128), ("text", 128), ("text", 128))), 64),
            ),
            ("resource_binding_id", ("text", 128)),
            ("resource_generation", ("integer", 1, 9007199254740991)),
        ),
        lambda value: (
            value.max_age_ms_per_scope,
            value.max_clock_skew_ms,
            value.receive_clock_id,
            value.registered_sources,
            value.required_keys,
            value.resource_binding_id,
            value.resource_generation,
        ),
    ),
    (
        "ObservationReplayReceipt",
        c2.ObservationReplayReceipt,
        (
            ("first_received_at", ("utc",)),
            ("first_received_monotonic_ms", ("integer", 0, 9007199254740991)),
            ("observations", ("many", ("record", "RetainedObservationSequence"), 64)),
            ("originating_batch_id", ("text", 128)),
            ("qualified_for_runtime", ("false",)),
            ("receipt_id", ("text", 128)),
            ("receive_clock_id", ("text", 128)),
        ),
        lambda value: (
            value.first_received_at,
            value.first_received_monotonic_ms,
            value.observations,
            value.originating_batch_id,
            value.qualified_for_runtime,
            value.receipt_id,
            value.receive_clock_id,
        ),
    ),
    (
        "ObservationReplaySnapshot",
        c2.ObservationReplaySnapshot,
        (
            ("batches", ("many", ("record", "PriorObservationBatch"), 64)),
            ("retained_sequences", ("many", ("record", "RetainedObservationSequence"), 256)),
            ("sequence_heads", ("many", ("record", "ObservationSequenceHead"), 64)),
        ),
        lambda value: (
            value.batches,
            value.retained_sequences,
            value.sequence_heads,
        ),
    ),
    (
        "ObservationSequenceDelta",
        c2.ObservationSequenceDelta,
        (
            ("expected_last_sequence", ("integer", 0, 9007199254740991)),
            ("observation_ids", ("many", ("text", 128), 64)),
            ("proposed_last_sequence", ("integer", 1, 9007199254740991)),
            ("qualified_for_runtime", ("false",)),
            ("source_id", ("text", 128)),
            ("source_incarnation", ("text", 128)),
        ),
        lambda value: (
            value.expected_last_sequence,
            value.observation_ids,
            value.proposed_last_sequence,
            value.qualified_for_runtime,
            value.source_id,
            value.source_incarnation,
        ),
    ),
    (
        "ObservationSequenceHead",
        c2.ObservationSequenceHead,
        (
            ("last_sequence", ("integer", 0, 9007199254740991)),
            ("source_id", ("text", 128)),
            ("source_incarnation", ("text", 128)),
        ),
        lambda value: (
            value.last_sequence,
            value.source_id,
            value.source_incarnation,
        ),
    ),
    (
        "ObservationSource",
        c2.ObservationSource,
        (
            ("allowed_metrics", ("many", ("text", 128), 6)),
            ("scope", ("text", 128)),
            ("scope_uid", ("text", 128)),
            ("source_id", ("text", 128)),
            ("source_incarnation", ("text", 128)),
            ("source_kind", ("text", 128)),
        ),
        lambda value: (
            value.allowed_metrics,
            value.scope,
            value.scope_uid,
            value.source_id,
            value.source_incarnation,
            value.source_kind,
        ),
    ),
    (
        "PriorObservationBatch",
        c2.PriorObservationBatch,
        (
            ("batch_id", ("text", 128)),
            ("canonical_sha256", ("digest",)),
            ("first_received_at", ("utc",)),
            ("first_received_monotonic_ms", ("integer", 0, 9007199254740991)),
            ("receipt_id", ("text", 128)),
            ("receive_clock_id", ("text", 128)),
        ),
        lambda value: (
            value.batch_id,
            value.canonical_sha256,
            value.first_received_at,
            value.first_received_monotonic_ms,
            value.receipt_id,
            value.receive_clock_id,
        ),
    ),
    (
        "RetainedObservationSequence",
        c2.RetainedObservationSequence,
        (
            ("canonical_sha256", ("digest",)),
            ("observation_id", ("text", 128)),
            ("originating_batch_id", ("text", 128)),
            ("sequence", ("integer", 1, 9007199254740991)),
            ("source_id", ("text", 128)),
            ("source_incarnation", ("text", 128)),
        ),
        lambda value: (
            value.canonical_sha256,
            value.observation_id,
            value.originating_batch_id,
            value.sequence,
            value.source_id,
            value.source_incarnation,
        ),
    ),
    (
        "CompiledRecovery",
        c1.CompiledRecovery,
        (
            ("metric_rules", ("many", ("record", "CompiledRecoveryRule"), 64)),
            ("required_pressure_conditions", ("many", ("text", 128), 64)),
        ),
        lambda value: (
            value.metric_rules,
            value.required_pressure_conditions,
        ),
    ),
    (
        "CompiledRecoveryRule",
        c1.CompiledRecoveryRule,
        (
            ("metric", ("text", 128)),
            ("predicate", ("text", 128)),
            ("rule_id", ("text", 128)),
            ("scope", ("text", 128)),
            ("signal_slot", ("text", 128)),
            ("threshold", ("optional", ("integer", 0, 9007199254740991))),
        ),
        lambda value: (
            value.metric,
            value.predicate,
            value.rule_id,
            value.scope,
            value.signal_slot,
            value.threshold,
        ),
    ),
    (
        "CompiledResourcePolicy",
        c1.CompiledResourcePolicy,
        (
            ("decision_latency_ms", ("integer", 1, 9007199254740991)),
            ("input_fingerprint", ("digest",)),
            ("local_sample_ms", ("integer", 1, 9007199254740991)),
            ("local_stale_ms", ("integer", 1, 9007199254740991)),
            ("max_clock_skew_ms", ("integer", 0, 9007199254740991)),
            ("memory_request_equals_limit", ("boolean",)),
            ("node_draining_available_bytes", ("integer", 1, 9007199254740991)),
            ("node_sample_ms", ("integer", 1, 9007199254740991)),
            ("node_shedding_available_bytes", ("integer", 1, 9007199254740991)),
            ("node_stale_ms", ("integer", 1, 9007199254740991)),
            ("node_warning_available_bytes", ("integer", 1, 9007199254740991)),
            ("platform_profile_digest", ("digest",)),
            ("platform_qualification_json", ("bytes", "PlatformQualification")),
            ("policy_id", ("text", 128)),
            ("policy_json", ("bytes", "ResourceManagementPolicy")),
            ("policy_sha256", ("digest",)),
            ("profiles", ("many", ("record", "CompiledResourceProfile"), 32)),
            ("qualified_for_runtime", ("false",)),
            ("recovery_stable_ms", ("integer", 1, 9007199254740991)),
            ("schema_version", ("integer", 2, 2)),
            ("stop_latency_ms", ("integer", 1, 9007199254740991)),
            ("unknown_reservations_held", ("boolean",)),
            ("visibility_loss_ms", ("integer", 1, 9007199254740991)),
        ),
        lambda value: (
            value.decision_latency_ms,
            value.input_fingerprint,
            value.local_sample_ms,
            value.local_stale_ms,
            value.max_clock_skew_ms,
            value.memory_request_equals_limit,
            value.node_draining_available_bytes,
            value.node_sample_ms,
            value.node_shedding_available_bytes,
            value.node_stale_ms,
            value.node_warning_available_bytes,
            value.platform_profile_digest,
            value.platform_qualification_json,
            value.policy_id,
            value.policy_json,
            value.policy_sha256,
            value.profiles,
            value.qualified_for_runtime,
            value.recovery_stable_ms,
            value.schema_version,
            value.stop_latency_ms,
            value.unknown_reservations_held,
            value.visibility_loss_ms,
        ),
    ),
    (
        "CompiledResourceProfile",
        c1.CompiledResourceProfile,
        (
            ("checkpoint_guard_bytes", ("integer", 0, 9007199254740991)),
            ("control_latency_draining_ms", ("integer", 1, 9007199254740991)),
            ("cpu_throttled_shedding_basis_points", ("integer", 0, 9007199254740991)),
            ("draining_usage_bytes", ("integer", 0, 9007199254740991)),
            ("inode_reserve", ("integer", 0, 9007199254740991)),
            ("limits", ("many", ("fixed", (("text", 128), ("integer", 0, 9007199254740991))), 10)),
            ("max_allocation_bytes_per_second", ("integer", 0, 9007199254740991)),
            ("max_queue_items", ("integer", 1, 9007199254740991)),
            ("max_stream_bytes", ("integer", 1, 9007199254740991)),
            ("max_uninterruptible_allocation_bytes", ("integer", 0, 9007199254740991)),
            (
                "memory_watermarks",
                ("many", ("fixed", (("text", 128), ("integer", 0, 9007199254740991))), 4),
            ),
            ("pid_reserve", ("integer", 0, 9007199254740991)),
            ("pressure_window_ms", ("integer", 1, 9007199254740991)),
            ("profile_id", ("text", 128)),
            ("profile_json", ("bytes", "ResourceWorkloadProfile")),
            ("profile_sha256", ("digest",)),
            ("qualified_for_runtime", ("false",)),
            ("recovery", ("record", "CompiledRecovery")),
            ("recovery_usage_bytes", ("integer", 0, 9007199254740991)),
            (
                "requests",
                ("many", ("fixed", (("text", 128), ("integer", 0, 9007199254740991))), 10),
            ),
            ("required_reserve_bytes", ("integer", 0, 9007199254740991)),
            ("response_reserve_bytes", ("integer", 0, 9007199254740991)),
            ("shedding_usage_bytes", ("integer", 0, 9007199254740991)),
            ("storage_reserve_bytes", ("integer", 0, 9007199254740991)),
            ("warning_usage_bytes", ("integer", 0, 9007199254740991)),
            ("workload_class", ("text", 128)),
        ),
        lambda value: (
            value.checkpoint_guard_bytes,
            value.control_latency_draining_ms,
            value.cpu_throttled_shedding_basis_points,
            value.draining_usage_bytes,
            value.inode_reserve,
            value.limits,
            value.max_allocation_bytes_per_second,
            value.max_queue_items,
            value.max_stream_bytes,
            value.max_uninterruptible_allocation_bytes,
            value.memory_watermarks,
            value.pid_reserve,
            value.pressure_window_ms,
            value.profile_id,
            value.profile_json,
            value.profile_sha256,
            value.qualified_for_runtime,
            value.recovery,
            value.recovery_usage_bytes,
            value.requests,
            value.required_reserve_bytes,
            value.response_reserve_bytes,
            value.shedding_usage_bytes,
            value.storage_reserve_bytes,
            value.warning_usage_bytes,
            value.workload_class,
        ),
    ),
    (
        "RecoveryAuthority",
        c4.RecoveryAuthority,
        (
            ("authorization_revision", ("integer", 0, 9007199254740991)),
            ("binding_sha256", ("digest",)),
            ("current_status", ("text", 128)),
            ("lease_continuity", ("text", 128)),
            ("lease_epoch", ("integer", 1, 9007199254740991)),
            ("lease_expires_monotonic_ms", ("integer", 0, 9007199254740991)),
            ("lease_id", ("text", 128)),
            ("receipt_id", ("text", 128)),
            ("receipt_sha256", ("digest",)),
        ),
        lambda value: (
            value.authorization_revision,
            value.binding_sha256,
            value.current_status,
            value.lease_continuity,
            value.lease_epoch,
            value.lease_expires_monotonic_ms,
            value.lease_id,
            value.receipt_id,
            value.receipt_sha256,
        ),
    ),
    (
        "RecoveryCandidate",
        c4.RecoveryCandidate,
        (
            ("dispatch_allowed", ("false",)),
            ("disposition", ("text", 128)),
            ("eligible_mode", ("optional", ("text", 128))),
            ("evidence_end_ms", ("optional", ("integer", 0, 9007199254740991))),
            ("evidence_start_ms", ("optional", ("integer", 0, 9007199254740991))),
            ("expected_prior_revision", ("integer", 0, 9007199254740991)),
            ("input_fingerprint", ("digest",)),
            ("next_state", ("optional", ("record", "RecoveryState"))),
            ("preserved_stop", ("optional", ("record", "RecoveryStop"))),
            ("qualified_for_runtime", ("false",)),
            ("reason_codes", ("many", ("text", 128), 22)),
            ("release_reservations", ("false",)),
            ("required_owner_actions", ("many", ("text", 128), 10)),
        ),
        lambda value: (
            value.dispatch_allowed,
            value.disposition,
            value.eligible_mode,
            value.evidence_end_ms,
            value.evidence_start_ms,
            value.expected_prior_revision,
            value.input_fingerprint,
            value.next_state,
            value.preserved_stop,
            value.qualified_for_runtime,
            value.reason_codes,
            value.release_reservations,
            value.required_owner_actions,
        ),
    ),
    (
        "RecoveryContainment",
        c4.RecoveryContainment,
        (
            ("predecessor_fence_status", ("text", 128)),
            ("receipt_id", ("text", 128)),
            ("receipt_sha256", ("digest",)),
            ("resource_generation", ("integer", 1, 9007199254740991)),
            ("runtime_binding_id", ("text", 128)),
            ("state", ("text", 128)),
        ),
        lambda value: (
            value.predecessor_fence_status,
            value.receipt_id,
            value.receipt_sha256,
            value.resource_generation,
            value.runtime_binding_id,
            value.state,
        ),
    ),
    (
        "RecoveryEvidence",
        c4.RecoveryEvidence,
        (
            ("authority", ("record", "RecoveryAuthority")),
            ("condition_intervals", ("many", ("record", "RecoveryConditionInterval"), 64)),
            ("containment", ("record", "RecoveryContainment")),
            ("decision_json", ("bytes", "ResourceDecision")),
            ("evaluation_id", ("text", 128)),
            ("intervals", ("many", ("record", "RecoveryInterval"), 64)),
            ("owner_receipt_id", ("text", 128)),
            ("owner_receipt_sha256", ("digest",)),
            ("reservation_records", ("many", ("bytes", "RunResourceReservation"), 64)),
            ("reservation_snapshot_complete", ("boolean",)),
            ("stop", ("optional", ("record", "RecoveryStop"))),
        ),
        lambda value: (
            value.authority,
            value.condition_intervals,
            value.containment,
            value.decision_json,
            value.evaluation_id,
            value.intervals,
            value.owner_receipt_id,
            value.owner_receipt_sha256,
            value.reservation_records,
            value.reservation_snapshot_complete,
            value.stop,
        ),
    ),
    (
        "RecoveryNow",
        c4.RecoveryNow,
        (
            ("monotonic_ms", ("integer", 0, 9007199254740991)),
            ("receive_clock_id", ("text", 128)),
            ("utc", ("utc",)),
        ),
        lambda value: (
            value.monotonic_ms,
            value.receive_clock_id,
            value.utc,
        ),
    ),
    (
        "RecoveryState",
        c4.RecoveryState,
        (
            ("binding_sha256", ("digest",)),
            ("condition_windows", ("many", ("record", "RecoveryWindow"), 64)),
            ("history_sha256", ("digest",)),
            ("last_evaluated_monotonic_ms", ("integer", 0, 9007199254740991)),
            ("last_evaluation_id", ("text", 128)),
            ("last_input_fingerprint", ("digest",)),
            ("lease_ever_lost", ("boolean",)),
            ("metric_windows", ("many", ("record", "RecoveryWindow"), 64)),
            ("origin_restriction", ("text", 128)),
            ("policy_sha256", ("digest",)),
            ("profile_sha256", ("digest",)),
            ("receive_clock_id", ("text", 128)),
            ("registration_sha256", ("digest",)),
            ("resource_generation", ("integer", 1, 9007199254740991)),
            ("revision", ("integer", 1, 9007199254740991)),
            ("same_epoch_disqualified", ("boolean",)),
            ("schema_version", ("integer", 1, 1)),
            ("stop", ("optional", ("record", "RecoveryStop"))),
        ),
        lambda value: (
            value.binding_sha256,
            value.condition_windows,
            value.history_sha256,
            value.last_evaluated_monotonic_ms,
            value.last_evaluation_id,
            value.last_input_fingerprint,
            value.lease_ever_lost,
            value.metric_windows,
            value.origin_restriction,
            value.policy_sha256,
            value.profile_sha256,
            value.receive_clock_id,
            value.registration_sha256,
            value.resource_generation,
            value.revision,
            value.same_epoch_disqualified,
            value.schema_version,
            value.stop,
        ),
    ),
    (
        "RecoveryStop",
        c4.RecoveryStop,
        (
            ("deadline_monotonic_ms", ("optional", ("integer", 0, 9007199254740991))),
            ("deadline_utc", ("utc",)),
            ("origin_decision_id", ("text", 64)),
            ("origin_revision", ("integer", 1, 9007199254740991)),
            ("receive_clock_id", ("text", 128)),
            ("translation_receipt_id", ("optional", ("text", 128))),
            ("translation_receipt_sha256", ("optional", ("digest",))),
        ),
        lambda value: (
            value.deadline_monotonic_ms,
            value.deadline_utc,
            value.origin_decision_id,
            value.origin_revision,
            value.receive_clock_id,
            value.translation_receipt_id,
            value.translation_receipt_sha256,
        ),
    ),
    (
        "RecoveryWindow",
        c4.RecoveryWindow,
        (
            ("covered_end_ms", ("optional", ("integer", 0, 9007199254740991))),
            ("effective_limit", ("optional", ("integer", 0, 9007199254740991))),
            ("first_received_monotonic_ms", ("optional", ("integer", 0, 9007199254740991))),
            (
                "key",
                ("union", (("record", "RecoveryMetricKey"), ("record", "RecoveryConditionKey"))),
            ),
            ("last_evidence_sha256", ("optional", ("digest",))),
            ("last_ingestion_receipt_id", ("optional", ("text", 128))),
            ("last_sequence", ("optional", ("integer", 0, 9007199254740991))),
            ("safe_start_ms", ("optional", ("integer", 0, 9007199254740991))),
        ),
        lambda value: (
            value.covered_end_ms,
            value.effective_limit,
            value.first_received_monotonic_ms,
            value.key,
            value.last_evidence_sha256,
            value.last_ingestion_receipt_id,
            value.last_sequence,
            value.safe_start_ms,
        ),
    ),
    (
        "ControllerFence",
        ControllerFence,
        (
            ("acquisition_request_id", ("text", 128)),
            ("binding_sha256", ("digest",)),
            ("controller_id", ("text", 128)),
            ("custody_evidence_sha256", ("digest",)),
            ("epoch", ("integer", 1, 9007199254740991)),
            ("predecessor_fence_sha256", ("optional", ("digest",))),
            ("receive_clock_id", ("text", 128)),
            ("resource_generation", ("integer", 1, 9007199254740991)),
        ),
        lambda value: (
            value.acquisition_request_id,
            value.binding_sha256,
            value.controller_id,
            value.custody_evidence_sha256,
            value.epoch,
            value.predecessor_fence_sha256,
            value.receive_clock_id,
            value.resource_generation,
        ),
    ),
    (
        "CurrentRecoveryFences",
        CurrentRecoveryFences,
        (
            ("authority_revision", ("integer", 0, 9007199254740991)),
            ("binding_sha256", ("digest",)),
            ("cancellation_revision", ("integer", 0, 9007199254740991)),
            ("containment_receipt_sha256", ("digest",)),
            ("decision_revision", ("integer", 0, 9007199254740991)),
            ("lease_epoch", ("integer", 1, 9007199254740991)),
            ("lease_id", ("text", 128)),
            ("owner_clock_pin", ("record", "OwnerClockPin")),
            ("recovery_revision", ("integer", 0, 9007199254740991)),
            ("registration_revision", ("integer", 1, 9007199254740991)),
            ("reservation_snapshot_sha256", ("digest",)),
            ("resource_generation", ("integer", 1, 9007199254740991)),
            ("source_head_revisions", ("many", ("record", "SourceHeadRevision"), 64)),
            ("stop_sha256", ("optional", ("digest",))),
        ),
        lambda value: (
            value.authority_revision,
            value.binding_sha256,
            value.cancellation_revision,
            value.containment_receipt_sha256,
            value.decision_revision,
            value.lease_epoch,
            value.lease_id,
            value.owner_clock_pin,
            value.recovery_revision,
            value.registration_revision,
            value.reservation_snapshot_sha256,
            value.resource_generation,
            value.source_head_revisions,
            value.stop_sha256,
        ),
    ),
    (
        "DurableIngestionReceipt",
        DurableIngestionReceipt,
        (
            ("batch_candidate_sha256", ("digest",)),
            ("batch_sha256", ("digest",)),
            ("binding_sha256", ("digest",)),
            ("controller_fence", ("record", "ControllerFence")),
            ("coverage_candidate_sha256", ("digest",)),
            ("custody_sha256", ("digest",)),
            ("dispatch_allowed", ("false",)),
            ("first_received_pins", ("record", "ObservationReceivePins")),
            ("observation_receipt", ("bytes", "ResourceObservationReceipt")),
            ("prior_source_heads", ("many", ("record", "SourceHeadRevision"), 64)),
            ("qualified_for_runtime", ("false",)),
            ("registration_id", ("text", 128)),
            ("registration_revision", ("integer", 1, 9007199254740991)),
            ("registration_sha256", ("digest",)),
            ("release_reservations", ("false",)),
            ("request_id", ("text", 128)),
            ("request_sha256", ("digest",)),
            ("resource_generation", ("integer", 1, 9007199254740991)),
            ("source_heads", ("many", ("record", "SourceHeadRevision"), 64)),
        ),
        lambda value: (
            value.batch_candidate_sha256,
            value.batch_sha256,
            value.binding_sha256,
            value.controller_fence,
            value.coverage_candidate_sha256,
            value.custody_sha256,
            value.dispatch_allowed,
            value.first_received_pins,
            value.observation_receipt,
            value.prior_source_heads,
            value.qualified_for_runtime,
            value.registration_id,
            value.registration_revision,
            value.registration_sha256,
            value.release_reservations,
            value.request_id,
            value.request_sha256,
            value.resource_generation,
            value.source_heads,
        ),
    ),
    (
        "DurableRecoveryReceipt",
        DurableRecoveryReceipt,
        (
            ("candidate_sha256", ("digest",)),
            ("controller_fence", ("record", "ControllerFence")),
            ("dispatch_allowed", ("false",)),
            ("evidence_sha256", ("digest",)),
            ("history_sha256", ("digest",)),
            ("preserved_stop_sha256", ("optional", ("digest",))),
            ("prior_recovery_revision", ("integer", 0, 9007199254740991)),
            ("recovery_revision", ("integer", 1, 9007199254740991)),
            ("release_reservations", ("false",)),
            ("request_id", ("text", 128)),
            ("request_sha256", ("digest",)),
        ),
        lambda value: (
            value.candidate_sha256,
            value.controller_fence,
            value.dispatch_allowed,
            value.evidence_sha256,
            value.history_sha256,
            value.preserved_stop_sha256,
            value.prior_recovery_revision,
            value.recovery_revision,
            value.release_reservations,
            value.request_id,
            value.request_sha256,
        ),
    ),
    (
        "ExpectedRecoveryHead",
        ExpectedRecoveryHead,
        (
            ("authority_revision", ("integer", 0, 9007199254740991)),
            ("binding_sha256", ("digest",)),
            ("decision_revision", ("integer", 0, 9007199254740991)),
            ("lease_epoch", ("integer", 1, 9007199254740991)),
            ("lease_id", ("text", 128)),
            ("recovery_revision", ("integer", 0, 9007199254740991)),
            ("registration_revision", ("integer", 1, 9007199254740991)),
            ("resource_generation", ("integer", 1, 9007199254740991)),
            ("source_head_revisions", ("many", ("record", "SourceHeadRevision"), 64)),
            ("stop_sha256", ("optional", ("digest",))),
        ),
        lambda value: (
            value.authority_revision,
            value.binding_sha256,
            value.decision_revision,
            value.lease_epoch,
            value.lease_id,
            value.recovery_revision,
            value.registration_revision,
            value.resource_generation,
            value.source_head_revisions,
            value.stop_sha256,
        ),
    ),
    (
        "OwnerClockPin",
        OwnerClockPin,
        (
            ("evidence_sha256", ("digest",)),
            ("observation_id", ("text", 128)),
            ("observed_at", ("utc",)),
            ("observed_monotonic_ms", ("integer", 0, 9007199254740991)),
            ("receive_clock_id", ("text", 128)),
        ),
        lambda value: (
            value.evidence_sha256,
            value.observation_id,
            value.observed_at,
            value.observed_monotonic_ms,
            value.receive_clock_id,
        ),
    ),
    (
        "RegistrationReceipt",
        RegistrationReceipt,
        (
            ("accepted_at", ("utc",)),
            ("binding_sha256", ("digest",)),
            ("controller_fence", ("record", "ControllerFence")),
            ("dispatch_allowed", ("false",)),
            ("platform_profile_digest", ("digest",)),
            ("policy_sha256", ("digest",)),
            ("profile_sha256", ("digest",)),
            ("qualification_receipt_ids", ("many", ("text", 128), 64)),
            ("receive_clock_id", ("text", 128)),
            ("registration_id", ("text", 128)),
            ("registration_sha256", ("digest",)),
            ("request_sha256", ("digest",)),
            ("revision", ("integer", 1, 9007199254740991)),
            ("source_assignments", ("many", ("record", "SourceAssignment"), 64)),
            ("topology_sha256", ("digest",)),
        ),
        lambda value: (
            value.accepted_at,
            value.binding_sha256,
            value.controller_fence,
            value.dispatch_allowed,
            value.platform_profile_digest,
            value.policy_sha256,
            value.profile_sha256,
            value.qualification_receipt_ids,
            value.receive_clock_id,
            value.registration_id,
            value.registration_sha256,
            value.request_sha256,
            value.revision,
            value.source_assignments,
            value.topology_sha256,
        ),
    ),
    (
        "RegistrationStatusReceipt",
        RegistrationStatusReceipt,
        (
            ("controller_fence", ("record", "ControllerFence")),
            ("dispatch_allowed", ("false",)),
            ("evidence_sha256", ("digest",)),
            ("prior_status_revision", ("integer", 0, 9007199254740991)),
            ("registration_id", ("text", 128)),
            ("request_id", ("text", 128)),
            ("request_sha256", ("digest",)),
            ("status", ("text", 128)),
            ("status_revision", ("integer", 1, 9007199254740991)),
        ),
        lambda value: (
            value.controller_fence,
            value.dispatch_allowed,
            value.evidence_sha256,
            value.prior_status_revision,
            value.registration_id,
            value.request_id,
            value.request_sha256,
            value.status,
            value.status_revision,
        ),
    ),
    (
        "SourceAssignment",
        SourceAssignment,
        (
            ("allowed_condition_keys", ("many", ("record", "RecoveryConditionKey"), 64)),
            ("allowed_metric_keys", ("many", ("record", "RecoveryMetricKey"), 64)),
            ("authenticated_subject_sha256", ("digest",)),
            ("clock_correlation_id", ("text", 128)),
            ("scope", ("text", 128)),
            ("scope_uid", ("text", 128)),
            ("source_id", ("text", 128)),
            ("source_incarnation", ("text", 128)),
            ("source_kind", ("text", 128)),
        ),
        lambda value: (
            value.allowed_condition_keys,
            value.allowed_metric_keys,
            value.authenticated_subject_sha256,
            value.clock_correlation_id,
            value.scope,
            value.scope_uid,
            value.source_id,
            value.source_incarnation,
            value.source_kind,
        ),
    ),
    (
        "SourceHeadRevision",
        SourceHeadRevision,
        (
            ("last_sequence", ("integer", 0, 9007199254740991)),
            ("revision", ("integer", 0, 9007199254740991)),
            ("source_id", ("text", 128)),
            ("source_incarnation", ("text", 128)),
        ),
        lambda value: (
            value.last_sequence,
            value.revision,
            value.source_id,
            value.source_incarnation,
        ),
    ),
    (
        "StoreScope",
        StoreScope,
        (
            ("binding_json", ("bytes", "Binding")),
            ("binding_sha256", ("digest",)),
            ("resource_generation", ("integer", 1, 9007199254740991)),
        ),
        lambda value: (
            value.binding_json,
            value.binding_sha256,
            value.resource_generation,
        ),
    ),
    (
        "StoreSnapshot",
        StoreSnapshot,
        (
            ("controller_fence", ("record", "ControllerFence")),
            ("dispatch_allowed", ("false",)),
            ("qualified_for_runtime", ("false",)),
            ("receive_custody", ("record", "CoverageReceiveCustody")),
            ("recovery_revision", ("integer", 0, 9007199254740991)),
            ("recovery_state", ("optional", ("record", "RecoveryState"))),
            ("registration_receipt", ("record", "RegistrationReceipt")),
            ("registration_status", ("text", 128)),
            ("registration_status_revision", ("integer", 1, 9007199254740991)),
            ("replay_snapshot", ("record", "ObservationReplaySnapshot")),
            ("retained_request_ids", ("many", ("text", 128), 64)),
            ("scope", ("record", "StoreScope")),
            ("source_heads", ("many", ("record", "SourceHeadRevision"), 64)),
        ),
        lambda value: (
            value.controller_fence,
            value.dispatch_allowed,
            value.qualified_for_runtime,
            value.receive_custody,
            value.recovery_revision,
            value.recovery_state,
            value.registration_receipt,
            value.registration_status,
            value.registration_status_revision,
            value.replay_snapshot,
            value.retained_request_ids,
            value.scope,
            value.source_heads,
        ),
    ),
    (
        "EvidenceBlob",
        EvidenceBlob,
        (
            ("content", ("bytes", "opaque")),
            ("evidence_id", ("text", 128)),
            ("media_type", ("text", 128)),
        ),
        lambda value: (
            value.content,
            value.evidence_id,
            value.media_type,
        ),
    ),
)
_PUBLIC_RECORD_NAMES = (
    "ControllerFence",
    "CurrentRecoveryFences",
    "DurableIngestionReceipt",
    "DurableRecoveryReceipt",
    "ExpectedRecoveryHead",
    "OwnerClockPin",
    "RegistrationReceipt",
    "RegistrationStatusReceipt",
    "SourceAssignment",
    "SourceHeadRevision",
    "StoreScope",
    "StoreSnapshot",
)


def _layout(name):
    for row in _LAYOUTS:
        if row[0] == name:
            return row
    raise AssertionError("unknown fixed layout")


def _selected(value, names):
    for name in names:
        if type(value) is _layout(name)[1]:
            return name
    _require(False)


def _closed(value, names):
    _require(type(value) is dict)
    _require(len(value) == len(names))
    _require(all(type(key) is str for key in value))
    _require(set(value) == set(names))


def _text(value, maximum=128):
    _require(type(value) is str)
    _require(0 < len(value) <= maximum, "bounds")
    _require("\0" not in value)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError("resource_control_shape") from None


def _quoted_size(value):
    # Exact JSON string size without allocating a second encoded caller value.
    total = 2
    for char in value:
        point = ord(char)
        if char in ('"', "\\", "\b", "\t", "\n", "\f", "\r"):
            total += 2
        elif point < 32:
            total += 6
        else:
            total += 1 if point < 128 else 2 if point < 2048 else 3 if point < 65536 else 4
    return total


class _Budget:
    """Per-call occurrence accounting, before any base64 or final serialization."""

    def __init__(self, limit, event):
        self.limit = limit
        self.event = event
        self.raw = 0
        self.nodes = 0
        self.encoded = 0

    def charge(self, depth, size, nodes=1):
        _cancel(self.event)
        self.nodes += nodes
        self.encoded += size
        _require(depth <= 32 and self.nodes <= 100000 and self.encoded <= self.limit, "bounds")

    def blob(self, size, depth):
        self.raw += size
        _require(self.raw <= _RAW, "bounds")
        # ByteRecord is one object and three scalar values, including its hash.
        overhead = len(b'{"data":"","encoding":"base64","sha256":""}') + 64
        self.charge(depth + 1, overhead + 4 * ((size + 2) // 3), 4)


def _parse(raw, maximum):
    _require(type(raw) is bytes)
    _require(len(raw) <= maximum, "bounds")
    try:
        value = strict_json(raw, max_bytes=maximum)
    except (ValueError, RecursionError, OverflowError) as error:
        if type(error.__cause__) is IntegerDomainError or error.args in (
            ("JSON exceeds limit",),
            ("JSON structure exceeds limit",),
        ):
            raise ValueError("resource_control_bounds") from None
        raise ValueError("resource_control_shape") from None
    pending = [value]
    while pending:
        item = pending.pop()
        if type(item) is dict:
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
        elif type(item) is float:
            _require(False)
    _require(canonical_json(value) == raw, "custody")
    return value


class _Context:
    def __init__(self, schema_bytes, event, limit):
        _cancel(event)
        _require(type(schema_bytes) is bytes)
        _require(len(schema_bytes) == _SCHEMA_SIZE and _sha(schema_bytes) == _SCHEMA_SHA)
        self.schema = json.loads(schema_bytes)
        self.event = event
        self.budget = _Budget(limit, event)
        self.records = []
        self.documents = []
        self.parsed = {}

    def doc(self, raw, definition="json"):
        _cancel(self.event)
        _require(type(raw) is bytes)
        _require(0 < len(raw) <= _COMPONENT, "bounds")
        key = (raw, definition)
        if key not in self.parsed:
            value = _parse(raw, _COMPONENT)
            if definition != "json":
                self.schema_check(value, definition)
                pending = [value]
                while pending:
                    item = pending.pop()
                    if type(item) is dict:
                        pending.extend(item.keys())
                        pending.extend(item.values())
                    elif type(item) is list:
                        pending.extend(item)
                    elif type(item) is str:
                        _require("\0" not in item)
                    elif type(item) is int:
                        _require(0 <= item <= _MAX, "bounds")
            self.parsed[key] = value
        return self.parsed[key]

    def schema_check(self, value, definition):
        validator = Draft202012Validator(
            {**self.schema, "$ref": "#/$defs/" + definition}, registry=Registry()
        )
        _require(next(validator.iter_errors(value), None) is None)

    def validate(self, request=None):
        for raw, definition in self.documents:
            self.doc(raw, definition)
        for name, value in self.records:
            _cancel(self.event)
            _identities(self, name, value)
        if request is not None:
            _request_joins(self, request)
        for raw, definition in self.documents:
            value = self.doc(raw, definition)
            if definition == "ResourceObservation":
                _utc(value["observed_at"])
            elif definition == "ResourceObservationBatch":
                for body in value["observations"]:
                    _utc(body["observed_at"])
            elif definition == "ResourceDecision":
                _utc(value["expires_at"])
            elif definition == "ResourceObservationReceipt":
                _utc(value["accepted_at"])
        for name, value in self.records:
            _cancel(self.event)
            _clocks(self, name, value)
        for name, value in self.records:
            layout = _layout(name)
            for (_, descriptor), member in zip(layout[2], layout[3](value), strict=True):
                if descriptor[0] == "false":
                    _require(member is False, "candidate")
        _cancel(self.event)


def _capture(ctx, value, descriptor, depth=0, *, wire=False):
    """Detach a fixed native graph and preflight its full wire expansion."""
    _cancel(ctx.event)
    kind = descriptor[0]
    if kind == "optional":
        if value is None:
            ctx.budget.charge(depth, 4)
            return None
        return _capture(ctx, value, descriptor[1], depth, wire=wire)
    if kind == "union":
        for option in descriptor[1]:
            row = _layout(option[1])
            if wire:
                if type(value) is dict and set(value) == {field[0] for field in row[2]}:
                    return _capture(ctx, value, option, depth, wire=True)
            elif type(value) is row[1]:
                return _capture(ctx, value, option, depth)
        _require(False)
    if kind in ("text", "digest", "utc"):
        _text(value, descriptor[1] if kind == "text" else 128)
        if kind == "digest":
            _require(re.fullmatch(r"[a-f0-9]{64}", value) is not None)
        ctx.budget.charge(depth, _quoted_size(value))
        return value
    if kind == "integer":
        _require(type(value) is int)
        _require(descriptor[1] <= value <= descriptor[2], "bounds")
        ctx.budget.charge(depth, len(str(value)))
        return value
    if kind in ("boolean", "false"):
        _require(type(value) is bool)
        ctx.budget.charge(depth, 4 if value else 5)
        return value
    if kind == "bytes":
        if wire:
            _closed(value, ("encoding", "sha256", "data"))
            _require(type(value["encoding"]) is str and value["encoding"] == "base64", "custody")
            _require(
                type(value["sha256"]) is str
                and re.fullmatch(r"[a-f0-9]{64}", value["sha256"]) is not None,
                "custody",
            )
            text = value["data"]
            _require(type(text) is str, "custody")
            _require(len(text) % 4 == 0, "custody")
            size = len(text) // 4 * 3 - (
                2 if text.endswith("==") else 1 if text.endswith("=") else 0
            )
            _require(size >= 0, "custody")
            if descriptor[1] != "opaque":
                _require(0 < size <= _COMPONENT, "bounds")
            ctx.budget.blob(size, depth)
            try:
                raw = base64.b64decode(text, validate=True)
            except (ValueError, binascii.Error):
                raise ValueError("resource_control_custody") from None
            _require(
                base64.b64encode(raw).decode("ascii") == text and _sha(raw) == value["sha256"],
                "custody",
            )
            value = raw
        else:
            _require(type(value) is bytes)
            if descriptor[1] != "opaque":
                _require(0 < len(value) <= _COMPONENT, "bounds")
            ctx.budget.blob(len(value), depth)
        if descriptor[1] != "opaque":
            ctx.documents.append((value, descriptor[1]))
        return value
    if kind in ("many", "fixed"):
        _require(type(value) is (list if wire else tuple))
        if kind == "many":
            _require(len(value) <= descriptor[2], "bounds")
            options = (descriptor[1],) * len(value)
        else:
            _require(len(value) == len(descriptor[1]))
            options = descriptor[1]
        ctx.budget.charge(depth, 2 + max(0, len(value) - 1))
        return tuple(
            _capture(ctx, item, option, depth + 1, wire=wire)
            for item, option in zip(value, options, strict=True)
        )
    _require(kind == "record")
    row = _layout(descriptor[1])
    if wire:
        _closed(value, tuple(field[0] for field in row[2]))
        members = tuple(value[field[0]] for field in row[2])
    else:
        _require(type(value) is row[1])
        try:
            members = row[3](value)
        except AttributeError:
            raise ValueError("resource_control_shape") from None
    ctx.budget.charge(
        depth, 2 + max(0, len(members) - 1) + sum(_quoted_size(field[0]) + 1 for field in row[2])
    )
    captured = tuple(
        _capture(ctx, member, field[1], depth + 1, wire=wire)
        for field, member in zip(row[2], members, strict=True)
    )
    data = {
        field[0]: member
        for field, member in zip(row[2], captured, strict=True)
        if field[1][0] != "false"
    }
    result = row[1](**data)
    for field_spec, member in zip(row[2], captured, strict=True):
        if field_spec[1][0] == "false":
            object.__setattr__(result, field_spec[0], member)
    ctx.records.append((row[0], result))
    return result


def _wire(value, descriptor):
    kind = descriptor[0]
    if kind == "optional":
        return None if value is None else _wire(value, descriptor[1])
    if kind == "union":
        return _wire(
            value, ("record", _selected(value, tuple(option[1] for option in descriptor[1])))
        )
    if kind == "bytes":
        return {
            "encoding": "base64",
            "sha256": _sha(value),
            "data": base64.b64encode(value).decode("ascii"),
        }
    if kind == "many":
        return [_wire(item, descriptor[1]) for item in value]
    if kind == "fixed":
        return [_wire(item, option) for item, option in zip(value, descriptor[1], strict=True)]
    if kind == "record":
        row = _layout(descriptor[1])
        return {
            field[0]: _wire(member, field[1])
            for field, member in zip(row[2], row[3](value), strict=True)
        }
    return value


def _utc(value):
    _require(
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)",
            value,
        )
        is not None,
        "clock",
    )
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("resource_control_clock") from None


def _ordered(values):
    _require(all(left < right for left, right in zip(values, values[1:], strict=False)), "identity")


def _unique(values):
    _require(len(set(values)) == len(values), "identity")


def _source(value):
    return (value.source_id, value.source_incarnation, value.scope, value.scope_uid)


def _head(value):
    return (value.source_id, value.source_incarnation)


def _key_order(value):
    name = _selected(value, ("RecoveryMetricKey", "RecoveryConditionKey"))
    return canonical_json(_wire(value, ("record", name)))


def _original_projection(ctx, value, descriptor):
    """Original owners' fixed byte projection for directly supplied hash joins."""
    kind = descriptor[0]
    if kind == "optional":
        return None if value is None else _original_projection(ctx, value, descriptor[1])
    if kind == "union":
        return _original_projection(
            ctx, value, ("record", _selected(value, tuple(option[1] for option in descriptor[1])))
        )
    if kind == "bytes":
        return {"json": ctx.doc(value, descriptor[1]), "sha256": _sha(value)}
    if kind == "many":
        return [_original_projection(ctx, item, descriptor[1]) for item in value]
    if kind == "fixed":
        return [
            _original_projection(ctx, item, option)
            for item, option in zip(value, descriptor[1], strict=True)
        ]
    if kind == "record":
        row = _layout(descriptor[1])
        return {
            field[0]: _original_projection(ctx, member, field[1])
            for field, member in zip(row[2], row[3](value), strict=True)
        }
    return value


def _keys(values, kind):
    _ordered(tuple(_key_order(value) for value in values))
    _unique(
        tuple(
            (*_source(value), value.metric if kind == "metric" else value.condition_id)
            for value in values
        )
    )


def _source_rows(rows):
    _unique(tuple(_source(value) for value in rows))
    current = {}
    guards = set()
    for value in rows:
        identity = (value.source_incarnation, value.source_kind)
        _require(current.get(value.source_id, identity) == identity, "identity")
        current[value.source_id] = identity
        if value.source_kind == "trusted_runtime_guard":
            _require(value.source_id not in guards, "identity")
            guards.add(value.source_id)


def _identities(ctx, name, value):
    if name in (
        "ObservationSource",
        "SourceAssignment",
        "RecoveryMetricKey",
        "RecoveryConditionKey",
    ):
        _require(value.scope in _SCOPES and value.source_kind in _SOURCE_KINDS)
        _require(
            value.source_kind != "trusted_runtime_guard" or value.scope == "container", "identity"
        )
    if name == "RecoveryMetricKey":
        _require(value.metric in _UNITS and value.unit == _UNITS[value.metric], "identity")
        _require((value.metric, value.scope) != ("memory_bytes", "volume"), "identity")
    elif name == "ObservationSource":
        _require(bool(value.allowed_metrics))
        _unique(value.allowed_metrics)
        _require(all(metric in _UNITS for metric in value.allowed_metrics))
    elif name == "SourceAssignment":
        _keys(value.allowed_metric_keys, "metric")
        _keys(value.allowed_condition_keys, "condition")
        for key in (*value.allowed_metric_keys, *value.allowed_condition_keys):
            _require(
                _source(key) == _source(value) and key.source_kind == value.source_kind, "identity"
            )
    elif name == "ObservationRegistration":
        _source_rows(value.registered_sources)
        _unique(value.required_keys)
        _unique(tuple(pair[0] for pair in value.max_age_ms_per_scope))
        _require(all(scope in _SCOPES and age > 0 for scope, age in value.max_age_ms_per_scope))
        _require(
            all(scope in _SCOPES and metric in _UNITS for scope, _, metric in value.required_keys)
        )
        allowed = {
            (row.scope, row.scope_uid, metric)
            for row in value.registered_sources
            for metric in row.allowed_metrics
        }
        required = set(value.required_keys)
        _require(len(allowed | required) <= 64, "bounds")
        scopes = {row.scope for row in value.registered_sources} | {
            row[0] for row in value.required_keys
        }
        _require(scopes <= {row[0] for row in value.max_age_ms_per_scope}, "identity")
    elif name == "RecoveryRegistration":
        _require(bool(value.metric_keys), "identity")
        _keys(value.metric_keys, "metric")
        _keys(value.condition_keys, "condition")
        projected = _original_projection(ctx, value, ("record", name))
        del projected["registration_sha256"]
        _require(_sha(canonical_json(projected)) == value.registration_sha256, "custody")
    elif name == "CoverageRegistration":
        observation, recovery = value.observation, value.recovery
        _require(
            (
                observation.resource_binding_id,
                observation.resource_generation,
                observation.receive_clock_id,
            )
            == (
                recovery.resource_binding_id,
                recovery.resource_generation,
                recovery.receive_clock_id,
            ),
            "identity",
        )
        expected = {
            (*_source(row), row.source_kind, metric)
            for row in observation.registered_sources
            for metric in row.allowed_metrics
        }
        actual = {(*_source(key), key.source_kind, key.metric) for key in recovery.metric_keys}
        _require(actual == expected, "identity")
        sources = {(*_source(row), row.source_kind) for row in observation.registered_sources}
        _require(
            all((*_source(key), key.source_kind) in sources for key in recovery.condition_keys),
            "identity",
        )
    elif name == "CoverageQualification":
        _unique(tuple(row.method_id for row in value.method_receipts))
        _evidence_digests(
            (
                (value.qualification_receipt_id, value.qualification_receipt_sha256),
                *((row.receipt_id, row.receipt_sha256) for row in value.method_receipts),
            )
        )
        _declaration(ctx.doc(value.declaration_json, "PlatformQualification"))
    elif name == "ObservationSequenceDelta":
        _require(value.proposed_last_sequence > value.expected_last_sequence, "identity")
        _require(bool(value.observation_ids))
        _unique(value.observation_ids)
    elif name == "ObservationReplayReceipt":
        _require(bool(value.observations))
        _unique(tuple(row.observation_id for row in value.observations))
        _unique(tuple((*_head(row), row.sequence) for row in value.observations))
        _require(
            all(
                row.originating_batch_id == value.originating_batch_id for row in value.observations
            ),
            "identity",
        )
    elif name == "ObservationReplaySnapshot":
        _unique(tuple(row.batch_id for row in value.batches))
        _unique(tuple(row.receipt_id for row in value.batches))
        _unique(tuple(_head(row) for row in value.sequence_heads))
        _unique(tuple((*_head(row), row.sequence) for row in value.retained_sequences))
        _unique(tuple(row.observation_id for row in value.retained_sequences))
        heads = {_head(row): row.last_sequence for row in value.sequence_heads}
        _require(
            all(
                _head(row) not in heads or row.sequence <= heads[_head(row)]
                for row in value.retained_sequences
            ),
            "identity",
        )
    elif name == "ObservationBatchCandidate":
        _observation_candidate(ctx, value)
    elif name == "CoverageIngestionInput":
        batch = ctx.doc(value.original_batch_json, "ResourceObservationBatch")
        if value.first_ingestion_candidate is not None:
            candidate = value.first_ingestion_candidate
            _require(candidate.batch_sha256 == _sha(value.original_batch_json), "custody")
            _require(
                candidate.validated_observation_ids
                == tuple(row["observation_id"] for row in batch["observations"]),
                "identity",
            )
            _require(
                candidate.validated_observation_bytes
                == tuple(canonical_json(row) for row in batch["observations"]),
                "custody",
            )
    elif name == "CoverageReceiveCustody":
        entries = (() if value.current is None else (value.current,)) + value.retained
        _unique(
            tuple(
                ctx.doc(row.original_batch_json, "ResourceObservationBatch")["batch_id"]
                for row in entries
            )
        )
        _unique(tuple(row.receipt_id for row in entries))
        _retained_joins(ctx, entries)
    elif name == "RecoveryInterval":
        _require(_sha(value.observation_json) == value.observation_sha256, "custody")
        observation = ctx.doc(value.observation_json, "ResourceObservation")
        _require(
            tuple(
                observation[key]
                for key in ("source_id", "source_incarnation", "scope", "scope_uid")
            )
            == _source(value.key),
            "identity",
        )
        _require(
            (observation["source_kind"], observation["metric"], observation["unit"])
            == (value.key.source_kind, value.key.metric, value.key.unit),
            "identity",
        )
        _require(value.bound_method in ("complete_extrema", "qualified_growth_bound"))
        _require(value.effective_limit is None or value.effective_limit > 0, "bounds")
        if value.key.metric in ("cpu_throttled_basis_points", "control_latency_ms"):
            _require(
                value.max_usage is not None
                and value.min_available is None
                and value.effective_limit is None
            )
            if value.key.metric == "cpu_throttled_basis_points":
                _require(value.max_usage <= 10000, "bounds")
        elif value.key.metric == "memory_bytes" and value.key.scope == "node":
            _require(
                value.max_usage is None
                and value.min_available is not None
                and value.effective_limit is None
            )
        else:
            _require(value.effective_limit is not None)
            _require((value.max_usage is not None) == (value.key.metric == "memory_bytes"))
            _require((value.min_available is not None) == (value.key.metric != "memory_bytes"))
            _require(value.effective_limit == observation["limit"], "identity")
            counter = value.max_usage if value.key.metric == "memory_bytes" else value.min_available
            _require(counter <= value.effective_limit, "bounds")
    elif name == "RecoveryConditionInterval":
        _require(value.status in ("clear", "present", "unknown"))
    elif name == "RecoveryCoverageCandidate":
        metric_order = tuple(
            (_key_order(row.key), ctx.doc(row.observation_json, "ResourceObservation")["sequence"])
            for row in value.intervals
        )
        condition_order = tuple(
            (_key_order(row.key), row.sequence) for row in value.condition_intervals
        )
        _ordered(metric_order)
        _ordered(condition_order)
    elif name == "CompiledRecoveryRule":
        ctx.schema_check(_wire(value, ("record", name)), "RecoveryMetricRule")
    elif name == "CompiledRecovery":
        _unique(tuple(rule.rule_id for rule in value.metric_rules))
        _unique(tuple((rule.signal_slot, rule.scope, rule.metric) for rule in value.metric_rules))
        _unique(value.required_pressure_conditions)
    elif name == "CompiledResourceProfile":
        _require(value.profile_sha256 == _sha(value.profile_json), "custody")
        raw = ctx.doc(value.profile_json, "ResourceWorkloadProfile")
        _require(
            value.profile_id == raw["profile_id"] and value.workload_class == raw["workload_class"],
            "identity",
        )
        dimensions = (
            "runtime_pods",
            "workspace_pods",
            "cpu_millicores",
            "memory_bytes",
            "ephemeral_bytes",
            "persistent_bytes",
            "pids",
            "output_bytes",
            "storage_inodes",
        )
        watermarks = ("recovery_percent", "warning_percent", "shedding_percent", "draining_percent")
        _require(
            value.requests == tuple((key, raw["requests"][key]) for key in dimensions), "identity"
        )
        _require(value.limits == tuple((key, raw["limits"][key]) for key in dimensions), "identity")
        _require(
            value.memory_watermarks
            == tuple((key, raw["memory_watermarks"][key]) for key in watermarks),
            "identity",
        )
        _plain_field_joins(name, value, raw)
        _require(
            _wire(value.recovery, ("record", "CompiledRecovery")) == raw["recovery"], "identity"
        )
    elif name == "CompiledResourcePolicy":
        _require(value.policy_sha256 == _sha(value.policy_json), "custody")
        _require(
            value.platform_profile_digest == _sha(value.platform_qualification_json), "custody"
        )
        raw = ctx.doc(value.policy_json, "ResourceManagementPolicy")
        _require(
            value.policy_id == raw["policy_id"]
            and value.platform_profile_digest == raw["platform_profile_digest"],
            "identity",
        )
        _require(
            value.platform_qualification_json == canonical_json(raw["platform_qualification"]),
            "custody",
        )
        _require(
            tuple(profile.profile_json for profile in value.profiles)
            == tuple(canonical_json(profile) for profile in raw["workload_profiles"]),
            "custody",
        )
        _require(
            value.memory_request_equals_limit is True and value.unknown_reservations_held is True
        )
        _plain_field_joins(name, value, raw)
        _declaration(raw["platform_qualification"])
    elif name == "RecoveryAuthority":
        _require(value.current_status in ("current", "expired", "unknown"))
        _require(value.lease_continuity in ("continuous", "lost", "unknown"))
    elif name == "RecoveryContainment":
        _require(value.state in ("running", "stopping", "quiescent", "unknown"))
        _require(value.predecessor_fence_status in ("proven", "unproven", "unknown"))
    elif name == "RecoveryStop":
        _require(
            (value.translation_receipt_id is None) == (value.translation_receipt_sha256 is None)
        )
        _require(value.deadline_monotonic_ms is not None or value.translation_receipt_id is None)
    elif name == "RecoveryWindow":
        metadata = (
            value.last_sequence,
            value.last_evidence_sha256,
            value.last_ingestion_receipt_id,
            value.first_received_monotonic_ms,
        )
        _require(
            all(item is None for item in metadata) or all(item is not None for item in metadata)
        )
        _require((value.safe_start_ms is None) == (value.covered_end_ms is None))
        if value.last_sequence is None:
            _require(value.safe_start_ms is None and value.effective_limit is None)
        else:
            _require(value.last_sequence > 0, "bounds")
            finite = type(value.key) is c3.RecoveryMetricKey and (
                value.key.metric in ("storage_bytes", "storage_inodes", "pids")
                or (value.key.metric == "memory_bytes" and value.key.scope != "node")
            )
            _require((value.effective_limit is not None) == finite)
            _require(value.effective_limit is None or value.effective_limit > 0, "bounds")
    elif name == "RecoveryState":
        _require(
            value.origin_restriction in ("warning", "shedding", "unknown", "draining", "suspended")
        )
        _require(
            not (value.lease_ever_lost or value.origin_restriction in ("draining", "suspended"))
            or value.same_epoch_disqualified
        )
        _require(all(type(row.key) is c3.RecoveryMetricKey for row in value.metric_windows))
        _require(all(type(row.key) is c3.RecoveryConditionKey for row in value.condition_windows))
        _keys(tuple(row.key for row in value.metric_windows), "metric")
        _keys(tuple(row.key for row in value.condition_windows), "condition")
    elif name == "RecoveryCandidate":
        _require(value.disposition in ("unknown", "unsafe", "collecting", "eligible"))
        _require(
            value.eligible_mode is None
            or value.eligible_mode in ("same_epoch_owner_recheck", "new_epoch_owner_recheck")
        )
        _require((value.evidence_start_ms is None) == (value.evidence_end_ms is None))
        _unique(value.reason_codes)
        _unique(value.required_owner_actions)
        _require(all(reason in _RECOVERY_REASONS for reason in value.reason_codes))
        _require(all(action in _RECOVERY_ACTIONS for action in value.required_owner_actions))
        _require(
            value.reason_codes
            == tuple(reason for reason in _RECOVERY_REASONS if reason in value.reason_codes),
            "identity",
        )
        _require(
            value.required_owner_actions
            == tuple(
                action for action in _RECOVERY_ACTIONS if action in value.required_owner_actions
            ),
            "identity",
        )
        _require((value.eligible_mode is not None) == (value.disposition == "eligible"))
        if value.next_state is not None:
            _require(value.next_state.revision == value.expected_prior_revision + 1, "identity")
            _require(value.next_state.stop == value.preserved_stop, "identity")
    elif name == "StoreScope":
        _require(value.binding_sha256 == _sha(value.binding_json), "custody")
    elif name == "ControllerFence":
        _require((value.predecessor_fence_sha256 is None) == (value.epoch == 1), "identity")
    elif name == "RegistrationReceipt":
        _ordered(value.qualification_receipt_ids)
        _ordered(tuple(_source(row) for row in value.source_assignments))
        _source_rows(value.source_assignments)
        _require(
            (value.binding_sha256, value.receive_clock_id)
            == (value.controller_fence.binding_sha256, value.controller_fence.receive_clock_id),
            "identity",
        )
    elif name == "RegistrationStatusReceipt":
        _require(value.status in ("active", "revoked"))
        _require(value.status_revision > value.prior_status_revision, "identity")
    elif name in ("CurrentRecoveryFences", "ExpectedRecoveryHead"):
        _ordered(tuple(_head(row) for row in value.source_head_revisions))
    elif name == "DurableIngestionReceipt":
        _ordered(tuple(_head(row) for row in value.prior_source_heads))
        _ordered(tuple(_head(row) for row in value.source_heads))
        _require(
            (value.binding_sha256, value.resource_generation)
            == (value.controller_fence.binding_sha256, value.controller_fence.resource_generation),
            "identity",
        )
    elif name == "DurableRecoveryReceipt":
        _require(value.recovery_revision > value.prior_recovery_revision, "identity")
    elif name == "StoreSnapshot":
        _require(value.registration_status in ("active", "revoked"))
        _ordered(tuple(_head(row) for row in value.source_heads))
        _ordered(value.retained_request_ids)
        _require(
            (value.scope.binding_sha256, value.scope.resource_generation)
            == (value.controller_fence.binding_sha256, value.controller_fence.resource_generation),
            "identity",
        )
        _require(
            value.registration_receipt.binding_sha256 == value.scope.binding_sha256, "identity"
        )
        _require(
            value.registration_receipt.controller_fence.resource_generation
            == value.scope.resource_generation,
            "identity",
        )
        _snapshot_joins(ctx, value)
        _require((value.recovery_state is None) == (value.recovery_revision == 0), "identity")
        if value.recovery_state is not None:
            _require(
                (
                    value.recovery_state.revision,
                    value.recovery_state.binding_sha256,
                    value.recovery_state.resource_generation,
                )
                == (
                    value.recovery_revision,
                    value.scope.binding_sha256,
                    value.scope.resource_generation,
                ),
                "identity",
            )
    elif name == "EvidenceBlob":
        _require(value.media_type in ("application/json", "application/octet-stream"))
        if value.media_type == "application/json":
            ctx.doc(value.content)


def _plain_field_joins(name, value, body):
    row = _layout(name)
    for (field_name, descriptor), member in zip(row[2], row[3](value), strict=True):
        if descriptor[0] in ("integer", "text", "boolean") and field_name in body:
            _require(member == body[field_name], "identity")


def _retained_joins(ctx, entries):
    """Compare supplied originals when present; absence never invents custody."""
    by_batch = {
        ctx.doc(entry.original_batch_json, "ResourceObservationBatch")["batch_id"]: entry
        for entry in entries
    }
    for entry in entries:
        candidate = entry.first_ingestion_candidate
        if candidate is None:
            continue
        current = ctx.doc(entry.original_batch_json, "ResourceObservationBatch")
        for receipt in candidate.replay_receipts:
            original = by_batch.get(receipt.originating_batch_id)
            if original is None:
                continue
            _require(receipt.receipt_id == original.receipt_id, "custody")
            _require(
                (
                    receipt.first_received_at,
                    receipt.first_received_monotonic_ms,
                    receipt.receive_clock_id,
                )
                == (
                    original.first_receive.received_at,
                    original.first_receive.received_monotonic_ms,
                    original.first_receive.receive_clock_id,
                ),
                "clock",
            )
            batch = ctx.doc(original.original_batch_json, "ResourceObservationBatch")
            bodies = {row["observation_id"]: row for row in batch["observations"]}
            for observation in receipt.observations:
                _require(observation.observation_id in bodies, "custody")
                _require(
                    _sha(canonical_json(bodies[observation.observation_id]))
                    == observation.canonical_sha256,
                    "custody",
                )
                for collection in ("metric_coverage", "condition_coverage"):
                    left = tuple(
                        row
                        for row in current[collection]
                        if row["observation_id"] == observation.observation_id
                    )
                    right = tuple(
                        row
                        for row in batch[collection]
                        if row["observation_id"] == observation.observation_id
                    )
                    _require(left == right, "custody")


def _snapshot_joins(ctx, value):
    custody = value.receive_custody
    entries = (() if custody.current is None else (custody.current,)) + custody.retained
    originals = {
        ctx.doc(entry.original_batch_json, "ResourceObservationBatch")["batch_id"]: entry
        for entry in entries
    }
    for batch in value.replay_snapshot.batches:
        entry = originals.get(batch.batch_id)
        if entry is not None:
            _require(
                (batch.canonical_sha256, batch.receipt_id)
                == (_sha(entry.original_batch_json), entry.receipt_id),
                "custody",
            )
            _require(
                (batch.first_received_at, batch.first_received_monotonic_ms, batch.receive_clock_id)
                == (
                    entry.first_receive.received_at,
                    entry.first_receive.received_monotonic_ms,
                    entry.first_receive.receive_clock_id,
                ),
                "clock",
            )
    for sequence in value.replay_snapshot.retained_sequences:
        entry = originals.get(sequence.originating_batch_id)
        if entry is not None:
            batch = ctx.doc(entry.original_batch_json, "ResourceObservationBatch")
            bodies = {body["observation_id"]: body for body in batch["observations"]}
            _require(sequence.observation_id in bodies, "custody")
            body = bodies[sequence.observation_id]
            _require(
                (*_head(sequence), sequence.sequence)
                == (body["source_id"], body["source_incarnation"], body["sequence"]),
                "identity",
            )
            _require(sequence.canonical_sha256 == _sha(canonical_json(body)), "custody")


def _observation_candidate(ctx, value):
    _require(value.disposition in ("new", "replay", "unknown"))
    _require(
        len(value.validated_observation_bytes) == len(value.validated_observation_ids), "identity"
    )
    _unique(value.validated_observation_ids)
    bodies = [ctx.doc(raw, "ResourceObservation") for raw in value.validated_observation_bytes]
    _require(
        tuple(row["observation_id"] for row in bodies) == value.validated_observation_ids,
        "identity",
    )
    _unique(tuple((row["source_id"], row["source_incarnation"], row["sequence"]) for row in bodies))
    _ordered(value.reason_codes)
    _require(
        all(
            reason
            in (
                "identity_mismatch",
                "stale_observation",
                "invalid_counter",
                "missing_observation",
                "replay_receipt_unavailable",
                "replay_receipt_ambiguous",
            )
            for reason in value.reason_codes
        )
    )
    _unique(tuple(row.originating_batch_id for row in value.replay_receipts))
    _unique(tuple(row.receipt_id for row in value.replay_receipts))
    _unique(tuple(_head(row) for row in value.proposed_sequence_deltas))
    ids = set(value.validated_observation_ids)
    old = tuple(
        entry.observation_id for receipt in value.replay_receipts for entry in receipt.observations
    )
    new = tuple(
        ident for delta in value.proposed_sequence_deltas for ident in delta.observation_ids
    )
    _unique((*old, *new))
    _require(set(old) | set(new) <= ids, "identity")
    by_id = {
        body["observation_id"]: (index, raw, body)
        for index, (raw, body) in enumerate(
            zip(value.validated_observation_bytes, bodies, strict=True)
        )
    }
    for receipt in value.replay_receipts:
        for entry in receipt.observations:
            _, raw, body = by_id[entry.observation_id]
            _require(
                (*_head(entry), entry.sequence)
                == (body["source_id"], body["source_incarnation"], body["sequence"]),
                "identity",
            )
            _require(entry.canonical_sha256 == _sha(raw), "custody")
    for delta in value.proposed_sequence_deltas:
        previous = delta.expected_last_sequence
        previous_index = -1
        for ident in delta.observation_ids:
            index, _, body = by_id[ident]
            _require(_head(delta) == (body["source_id"], body["source_incarnation"]), "identity")
            _require(body["sequence"] > previous and index > previous_index, "identity")
            previous, previous_index = body["sequence"], index
        _require(previous == delta.proposed_last_sequence, "identity")
    if value.disposition == "new":
        _require(value.prior_receipt_id is None and not value.reason_codes and bool(new))
        _require(set(old) | set(new) == ids, "identity")
        _require(
            len({(body["resource_binding_id"], body["resource_generation"]) for body in bodies})
            == 1,
            "identity",
        )
    elif value.disposition == "replay":
        _require(
            value.prior_receipt_id is not None
            and not new
            and not value.reason_codes
            and len(value.replay_receipts) == 1
        )
        _require(
            set(old) == ids and value.prior_receipt_id == value.replay_receipts[0].receipt_id,
            "identity",
        )
    else:
        _require(value.prior_receipt_id is None and not new and bool(value.reason_codes))


def _clocks(ctx, name, value):
    row = _layout(name)
    for (_, descriptor), member in zip(row[2], row[3](value), strict=True):
        if descriptor[0] == "utc":
            _utc(member)
    if name == "ClockCorrelation":
        _require(
            value.offset_lower_ms <= value.offset_upper_ms
            and value.valid_from_ms < value.valid_until_ms,
            "clock",
        )
    elif name in ("RecoveryInterval", "RecoveryConditionInterval"):
        _require(
            value.covered_start_ms < value.covered_end_ms <= value.first_received_monotonic_ms,
            "clock",
        )
    elif name == "RecoveryWindow" and value.safe_start_ms is not None:
        _require(
            value.first_received_monotonic_ms is not None
            and value.safe_start_ms < value.covered_end_ms <= value.first_received_monotonic_ms,
            "clock",
        )
    elif name == "RecoveryState":
        _require(
            all(
                row.first_received_monotonic_ms is None
                or row.first_received_monotonic_ms <= value.last_evaluated_monotonic_ms
                for row in (*value.metric_windows, *value.condition_windows)
            ),
            "clock",
        )
    elif name == "RecoveryCandidate" and value.evidence_start_ms is not None:
        _require(value.evidence_start_ms <= value.evidence_end_ms, "clock")
    elif name == "CoverageIngestionInput" and value.first_ingestion_candidate is not None:
        _require(value.first_receive == value.first_ingestion_candidate.received_time_pins, "clock")
    elif name == "ObservationBatchCandidate" and value.disposition == "replay":
        receipt = value.replay_receipts[0]
        _require(
            (
                receipt.first_received_at,
                receipt.first_received_monotonic_ms,
                receipt.receive_clock_id,
            )
            == (
                value.received_time_pins.received_at,
                value.received_time_pins.received_monotonic_ms,
                value.received_time_pins.receive_clock_id,
            ),
            "clock",
        )
    elif name == "DurableIngestionReceipt":
        receipt = ctx.doc(value.observation_receipt, "ResourceObservationReceipt")
        _utc(receipt["accepted_at"])
        _require(receipt["accepted_at"] == value.first_received_pins.received_at, "clock")
        _require(
            value.first_received_pins.receive_clock_id == value.controller_fence.receive_clock_id,
            "clock",
        )


_PAYLOADS = {
    "fence": (
        ("controller_id", ("text", 128)),
        ("custody_evidence_id", ("text", 128)),
        ("expected_fence", ("optional", ("record", "ControllerFence"))),
        ("receive_clock_id", ("text", 128)),
    ),
    "registration": (
        ("accepted_pin", ("record", "OwnerClockPin")),
        ("assembly_evidence_id", ("text", 128)),
        ("clock_evidence_ids", ("many", ("text", 128), 256)),
        ("correlations", ("many", ("record", "ClockCorrelation"), 256)),
        ("coverage_registration", ("record", "CoverageRegistration")),
        ("expected_registration_revision", ("integer", 0, 9007199254740991)),
        ("qualification", ("record", "CoverageQualification")),
        ("qualification_evidence_ids", ("many", ("text", 128), 65)),
        ("registration_id", ("text", 128)),
        ("service_peer_evidence_id", ("text", 128)),
        ("source_assignments", ("many", ("record", "SourceAssignment"), 64)),
        ("topology_evidence_id", ("text", 128)),
        ("topology_json", ("bytes", "json")),
    ),
    "revocation": (
        ("expected_registration_revision", ("integer", 1, 9007199254740991)),
        ("expected_status_revision", ("integer", 1, 9007199254740991)),
        ("registration_id", ("text", 128)),
        ("revocation_evidence_id", ("text", 128)),
    ),
    "ingestion": (
        ("batch_candidate", ("record", "ObservationBatchCandidate")),
        ("batch_json", ("bytes", "ResourceObservationBatch")),
        ("correlations", ("many", ("record", "ClockCorrelation"), 256)),
        ("coverage_candidate", ("record", "RecoveryCoverageCandidate")),
        ("expected_source_heads", ("many", ("record", "SourceHeadRevision"), 64)),
        ("first_received_pins", ("record", "ObservationReceivePins")),
        ("originating_batch_ids", ("many", ("text", 128), 64)),
        ("qualification", ("record", "CoverageQualification")),
        ("receipt_id", ("text", 128)),
        ("receive_clock_evidence_id", ("text", 128)),
        ("registration_receipt", ("record", "RegistrationReceipt")),
        ("schema_sha256", ("digest",)),
        ("source_peer_evidence_id", ("text", 128)),
    ),
    "recovery": (
        ("candidate", ("record", "RecoveryCandidate")),
        ("compiler_policy", ("record", "CompiledResourcePolicy")),
        ("current_fences", ("record", "CurrentRecoveryFences")),
        ("expected_head", ("record", "ExpectedRecoveryHead")),
        ("ingestion_receipt_ids", ("many", ("text", 128), 64)),
        ("now", ("record", "RecoveryNow")),
        ("owner_evidence_ids", ("many", ("text", 128), 64)),
        ("policy_json", ("bytes", "ResourceManagementPolicy")),
        ("prior_state_sha256", ("optional", ("digest",))),
        ("recovery_evidence", ("record", "RecoveryEvidence")),
        ("registration", ("record", "RecoveryRegistration")),
        ("schema_sha256", ("digest",)),
    ),
}


def _payload(ctx, value, operation, depth, wire):
    fields = _PAYLOADS[operation]
    names = tuple(field[0] for field in fields)
    if wire:
        _closed(value, names)
        members = tuple(value[name] for name in names)
    else:
        _require(type(value) is tuple and len(value) == len(names))
        for pair in value:
            _require(type(pair) is tuple and len(pair) == 2)
            _text(pair[0])
        actual = tuple(pair[0] for pair in value)
        _require(set(actual) == set(names))
        _require(actual == names, "identity")
        members = tuple(pair[1] for pair in value)
    ctx.budget.charge(
        depth, 2 + max(0, len(names) - 1) + sum(_quoted_size(name) + 1 for name in names)
    )
    return tuple(
        (field[0], _capture(ctx, member, field[1], depth + 1, wire=wire))
        for field, member in zip(fields, members, strict=True)
    )


def _request_capture(ctx, value, raw, *, wire):
    names = (
        "evidence",
        "format",
        "operation",
        "original_controller_fence",
        "payload",
        "request_id",
        "scope",
    )
    if wire:
        _closed(value, names)
        operation = value["operation"]
        members = tuple(value[name] for name in names)
    else:
        _require(type(value) is ResourceControlRequest)
        try:
            operation = value.operation
            members = (
                value.evidence,
                value.format,
                value.operation,
                value.original_controller_fence,
                value.payload,
                value.request_id,
                value.scope,
            )
        except AttributeError:
            raise ValueError("resource_control_shape") from None
    _text(operation)
    _require(operation in _PAYLOADS)
    descriptors = (
        ("many", ("record", "EvidenceBlob"), 100000),
        ("text", 128),
        ("text", 128),
        ("optional", ("record", "ControllerFence")),
        None,
        ("text", 128),
        ("record", "StoreScope"),
    )
    ctx.budget.charge(0, 2 + len(names) - 1 + sum(_quoted_size(name) + 1 for name in names))
    captured = {}
    for name, member, descriptor in zip(names, members, descriptors, strict=True):
        captured[name] = (
            _payload(ctx, member, operation, 1, wire)
            if name == "payload"
            else _capture(ctx, member, descriptor, 1, wire=wire)
        )
    _require(captured["format"] == _FORMAT)
    return ResourceControlRequest(**captured, canonical_bytes=raw)


def _request_wire(value):
    payload = dict(value.payload)
    return {
        "format": value.format,
        "operation": value.operation,
        "request_id": value.request_id,
        "scope": _wire(value.scope, ("record", "StoreScope")),
        "original_controller_fence": _wire(
            value.original_controller_fence, ("optional", ("record", "ControllerFence"))
        ),
        "payload": {
            name: _wire(payload[name], descriptor)
            for name, descriptor in _PAYLOADS[value.operation]
        },
        "evidence": _wire(value.evidence, ("many", ("record", "EvidenceBlob"), 100000)),
    }


def _evidence_digests(pairs):
    result = {}
    for ident, digest in pairs:
        _require(ident not in result or result[ident] == digest, "identity")
        result[ident] = digest
    return result


def _request_joins(ctx, request):
    payload = dict(request.payload)
    _ordered(tuple(row.evidence_id for row in request.evidence))
    evidence = {row.evidence_id: row for row in request.evidence}
    for key, value in request.payload:
        if key.endswith("_evidence_id"):
            _require(value in evidence, "custody")
        elif key.endswith("_evidence_ids"):
            _ordered(value)
            _require(set(value) <= evidence.keys(), "custody")
        elif key in ("originating_batch_ids", "ingestion_receipt_ids"):
            _ordered(value)
    fence = request.original_controller_fence
    if fence is not None:
        _require(
            (fence.binding_sha256, fence.resource_generation)
            == (request.scope.binding_sha256, request.scope.resource_generation),
            "identity",
        )
    else:
        _require(request.operation == "fence")
    if request.operation == "fence":
        _require(payload["expected_fence"] == fence, "identity")
        if fence is not None:
            _require(payload["receive_clock_id"] == fence.receive_clock_id, "clock")
    elif request.operation == "registration":
        reg = payload["coverage_registration"]
        _require(
            reg.recovery.binding_json == request.scope.binding_json
            and reg.recovery.resource_generation == request.scope.resource_generation,
            "identity",
        )
        _require(reg.recovery.receive_clock_id == fence.receive_clock_id, "clock")
        assignments = payload["source_assignments"]
        _ordered(tuple(_source(row) for row in assignments))
        _source_rows(assignments)
        _require(
            {_source(row) for row in assignments}
            == {_source(row) for row in reg.observation.registered_sources},
            "identity",
        )
        originals = {_source(row): row for row in reg.observation.registered_sources}
        for row in assignments:
            _require(row.source_kind == originals[_source(row)].source_kind, "identity")
            _require(
                row.allowed_metric_keys
                == tuple(key for key in reg.recovery.metric_keys if _source(key) == _source(row)),
                "identity",
            )
            _require(
                row.allowed_condition_keys
                == tuple(
                    key for key in reg.recovery.condition_keys if _source(key) == _source(row)
                ),
                "identity",
            )
        _qualification_joins(ctx, reg.recovery, payload["qualification"])
        clock_digests = _evidence_digests(
            (row.correlation_id, row.evidence_sha256) for row in payload["correlations"]
        )
        _require(len(clock_digests) == len(payload["correlations"]), "identity")
        _require(payload["clock_evidence_ids"] == tuple(sorted(clock_digests)), "identity")
        qualification = payload["qualification"]
        qualification_digests = _evidence_digests(
            (
                (
                    qualification.qualification_receipt_id,
                    qualification.qualification_receipt_sha256,
                ),
                *((row.receipt_id, row.receipt_sha256) for row in qualification.method_receipts),
            )
        )
        _require(
            payload["qualification_evidence_ids"] == tuple(sorted(qualification_digests)),
            "identity",
        )
        combined = _evidence_digests((*clock_digests.items(), *qualification_digests.items()))
        for ident, digest in combined.items():
            _require(ident in evidence and _sha(evidence[ident].content) == digest, "custody")
        for row in assignments:
            _require(row.clock_correlation_id in clock_digests, "identity")
            correlation = next(
                item
                for item in payload["correlations"]
                if item.correlation_id == row.clock_correlation_id
            )
            _require(
                _head(correlation) == _head(row)
                and correlation.receive_clock_id == reg.recovery.receive_clock_id,
                "identity",
            )
        _require(payload["accepted_pin"].receive_clock_id == reg.recovery.receive_clock_id, "clock")
    elif request.operation == "ingestion":
        _require(payload["schema_sha256"] == _SCHEMA_SHA, "identity")
        registration = payload["registration_receipt"]
        _require(
            registration.binding_sha256 == request.scope.binding_sha256
            and registration.controller_fence.resource_generation
            == request.scope.resource_generation,
            "identity",
        )
        _ordered(tuple(_head(row) for row in payload["expected_source_heads"]))
        batch = ctx.doc(payload["batch_json"], "ResourceObservationBatch")
        candidate = payload["batch_candidate"]
        _require(candidate.batch_sha256 == _sha(payload["batch_json"]), "custody")
        _require(
            candidate.validated_observation_ids
            == tuple(row["observation_id"] for row in batch["observations"]),
            "identity",
        )
        _require(
            candidate.validated_observation_bytes
            == tuple(canonical_json(row) for row in batch["observations"]),
            "custody",
        )
        _require(payload["first_received_pins"] == candidate.received_time_pins, "clock")
        _require(payload["first_received_pins"].receive_clock_id == fence.receive_clock_id, "clock")
        _unique(tuple(row.correlation_id for row in payload["correlations"]))
    elif request.operation == "recovery":
        _require(payload["schema_sha256"] == _SCHEMA_SHA, "identity")
        _require(payload["compiler_policy"].policy_json == payload["policy_json"], "custody")
        reg = payload["registration"]
        _require(
            reg.binding_json == request.scope.binding_json
            and reg.resource_generation == request.scope.resource_generation,
            "identity",
        )
        _require(reg.policy_sha256 == payload["compiler_policy"].policy_sha256, "identity")
        _require(
            reg.receive_clock_id == fence.receive_clock_id == payload["now"].receive_clock_id,
            "clock",
        )
        for head in (payload["expected_head"], payload["current_fences"]):
            _require(
                (head.binding_sha256, head.resource_generation)
                == (request.scope.binding_sha256, request.scope.resource_generation),
                "identity",
            )
        _require(
            (payload["prior_state_sha256"] is None)
            == (payload["expected_head"].recovery_revision == 0),
            "identity",
        )
        _require(
            payload["recovery_evidence"].authority.binding_sha256 == request.scope.binding_sha256,
            "identity",
        )
        _require(
            payload["recovery_evidence"].containment.resource_generation
            == request.scope.resource_generation,
            "identity",
        )


def _declaration(declaration):
    """Closed declared references only; no method qualification or coverage decision."""
    collections = ("bound_methods", "metric_slots", "pressure_conditions", "evidence_refs")
    identifiers = ("method_id", "slot_id", "condition_id", "evidence_id")
    for collection, identifier in zip(collections, identifiers, strict=True):
        _unique(tuple(row[identifier] for row in declaration[collection]))
    methods = {row["method_id"]: row for row in declaration["bound_methods"]}
    evidence = {row["evidence_id"] for row in declaration["evidence_refs"]}
    for method in methods.values():
        _unique(tuple(method["evidence_ids"]))
        _require(set(method["evidence_ids"]) <= evidence, "identity")
    roles = {
        "container": "bound_container",
        "ancestor": "all_effective_ancestors",
        "node": "bound_node",
        "volume": "all_bound_volumes",
    }
    for row in (*declaration["metric_slots"], *declaration["pressure_conditions"]):
        _require(
            row["bound_method_id"] in methods and row["coverage_role"] == roles[row["scope"]],
            "identity",
        )
        if "metric" in row:
            _require(
                row["unit"] == _UNITS[row["metric"]]
                and (row["metric"], row["scope"]) != ("memory_bytes", "volume"),
                "identity",
            )


def _qualification_joins(ctx, registration, qualification):
    _require(
        (registration.qualification_receipt_id, registration.qualification_receipt_sha256)
        == (qualification.qualification_receipt_id, qualification.qualification_receipt_sha256),
        "identity",
    )
    declaration = ctx.doc(qualification.declaration_json, "PlatformQualification")
    _require(
        _sha(qualification.declaration_json) == registration.platform_profile_digest, "custody"
    )
    slots = {row["slot_id"]: row for row in declaration["metric_slots"]}
    conditions = {row["condition_id"]: row for row in declaration["pressure_conditions"]}
    methods = set()
    rules, slots_to_rules = {}, {}
    for key in registration.metric_keys:
        _require(key.signal_slot in slots, "identity")
        slot = slots[key.signal_slot]
        _require(
            (key.scope, key.metric, key.unit) == (slot["scope"], slot["metric"], slot["unit"]),
            "identity",
        )
        identity = (key.signal_slot, key.scope, key.metric)
        _require(
            rules.get(key.rule_id, identity) == identity
            and slots_to_rules.get(identity, key.rule_id) == key.rule_id,
            "identity",
        )
        rules[key.rule_id], slots_to_rules[identity] = identity, key.rule_id
        methods.add(slot["bound_method_id"])
    for key in registration.condition_keys:
        _require(key.condition_id in conditions, "identity")
        item = conditions[key.condition_id]
        _require(
            (key.scope, key.semantics_sha256) == (item["scope"], item["semantics_sha256"]),
            "identity",
        )
        methods.add(item["bound_method_id"])
    _require(
        {key.condition_id for key in registration.condition_keys} == conditions.keys(), "identity"
    )
    for ident, condition in conditions.items():
        expected = {
            (key.scope, key.scope_uid)
            for key in registration.metric_keys
            if key.scope == condition["scope"]
        }
        actual = {
            (key.scope, key.scope_uid)
            for key in registration.condition_keys
            if key.condition_id == ident
        }
        _require(bool(expected) and actual == expected, "identity")
    _require({row.method_id for row in qualification.method_receipts} == methods, "identity")


def _finish(ctx, projected):
    _cancel(ctx.event)
    raw = canonical_json(projected)
    _require(len(raw) <= ctx.budget.limit, "bounds")
    _cancel(ctx.event)
    return raw


def _decode_resource_control_record(
    kind: str, raw: bytes, *, schema_bytes: bytes, cancel_event: Event
) -> object:
    """Decode one inert record; no producer, storage or authority assertion."""
    ctx = _Context(schema_bytes, cancel_event, _RECORD)
    _require(type(kind) is str and kind in _PUBLIC_RECORD_NAMES)
    parsed = _parse(raw, _RECORD)
    result = _capture(ctx, parsed, ("record", kind), wire=True)
    ctx.validate()
    _cancel(cancel_event)
    return result


def _encode_resource_control_record(
    value: object, *, schema_bytes: bytes, cancel_event: Event
) -> bytes:
    """Defensively capture, validate and encode an exact selected value record."""
    ctx = _Context(schema_bytes, cancel_event, _RECORD)
    name = _selected(value, _PUBLIC_RECORD_NAMES)
    captured = _capture(ctx, value, ("record", name))
    ctx.validate()
    return _finish(ctx, _wire(captured, ("record", name)))


def _decode_resource_control_request(
    raw: bytes, *, schema_bytes: bytes, cancel_event: Event
) -> ResourceControlRequest:
    """Decode a complete private request without performing its owner operation."""
    ctx = _Context(schema_bytes, cancel_event, _REQUEST)
    parsed = _parse(raw, _REQUEST)
    result = _request_capture(ctx, parsed, raw, wire=True)
    ctx.validate(request=result)
    _cancel(cancel_event)
    return result


def _encode_resource_control_request(
    value: ResourceControlRequest, *, schema_bytes: bytes, cancel_event: Event
) -> bytes:
    """Validate an inert request, including its exact original canonical bytes."""
    ctx = _Context(schema_bytes, cancel_event, _REQUEST)
    _require(type(value) is ResourceControlRequest)
    try:
        original = value.canonical_bytes
    except AttributeError:
        raise ValueError("resource_control_shape") from None
    _require(type(original) is bytes)
    _require(len(original) <= _REQUEST, "bounds")
    captured = _request_capture(ctx, value, original, wire=False)
    ctx.validate(request=captured)
    raw = _finish(ctx, _request_wire(captured))
    _require(raw == original, "custody")
    _cancel(cancel_event)
    return raw
