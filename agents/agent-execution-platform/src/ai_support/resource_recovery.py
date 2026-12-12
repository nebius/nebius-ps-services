"""Pure recovery correspondence. Every execution action remains an owner duty."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, fields, replace
from threading import Event

from jsonschema import Draft202012Validator
from referencing import Registry

from ai_support.contracts import canonical_json, strict_json
from ai_support.resource_coverage import (
    RecoveryConditionInterval,
    RecoveryConditionKey,
    RecoveryInterval,
    RecoveryMetricKey,
    RecoveryRegistration,
    _key_order,
)
from ai_support.resource_observation_candidates import _counter_state, _instant
from ai_support.resource_policy import (
    CompiledRecovery,
    CompiledRecoveryRule,
    CompiledResourcePolicy,
    CompiledResourceProfile,
    _compile_resource_policy,
)


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryAuthority:
    authorization_revision: int
    binding_sha256: str
    current_status: str
    lease_continuity: str
    lease_epoch: int
    lease_expires_monotonic_ms: int
    lease_id: str
    receipt_id: str
    receipt_sha256: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryContainment:
    predecessor_fence_status: str
    receipt_id: str
    receipt_sha256: str
    resource_generation: int
    runtime_binding_id: str
    state: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryStop:
    deadline_monotonic_ms: int | None
    deadline_utc: str
    origin_decision_id: str
    origin_revision: int
    receive_clock_id: str
    translation_receipt_id: str | None
    translation_receipt_sha256: str | None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryWindow:
    covered_end_ms: int | None
    effective_limit: int | None
    first_received_monotonic_ms: int | None
    key: RecoveryMetricKey | RecoveryConditionKey
    last_evidence_sha256: str | None
    last_ingestion_receipt_id: str | None
    last_sequence: int | None
    safe_start_ms: int | None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryState:
    binding_sha256: str
    condition_windows: tuple[RecoveryWindow, ...]
    history_sha256: str
    last_evaluated_monotonic_ms: int
    last_evaluation_id: str
    last_input_fingerprint: str
    lease_ever_lost: bool
    metric_windows: tuple[RecoveryWindow, ...]
    origin_restriction: str
    policy_sha256: str
    profile_sha256: str
    receive_clock_id: str
    registration_sha256: str
    resource_generation: int
    revision: int
    same_epoch_disqualified: bool
    schema_version: int
    stop: RecoveryStop | None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryEvidence:
    authority: RecoveryAuthority
    condition_intervals: tuple[RecoveryConditionInterval, ...]
    containment: RecoveryContainment
    decision_json: bytes
    evaluation_id: str
    intervals: tuple[RecoveryInterval, ...]
    owner_receipt_id: str
    owner_receipt_sha256: str
    reservation_records: tuple[bytes, ...]
    reservation_snapshot_complete: bool
    stop: RecoveryStop | None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryNow:
    monotonic_ms: int
    receive_clock_id: str
    utc: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryCandidate:
    disposition: str
    eligible_mode: str | None
    evidence_end_ms: int | None
    evidence_start_ms: int | None
    expected_prior_revision: int
    input_fingerprint: str
    next_state: RecoveryState | None
    preserved_stop: RecoveryStop | None
    reason_codes: tuple[str, ...]
    required_owner_actions: tuple[str, ...]
    dispatch_allowed: bool = field(default=False, init=False)
    qualified_for_runtime: bool = field(default=False, init=False)
    release_reservations: bool = field(default=False, init=False)


_MAX = 2**53 - 1
_ENVELOPE = 1024 * 1024
_SCHEMA_SIZE = 1_340_704
_SCHEMA_SHA = "5f3475e5099f4c79ec6c0d467ddcc16abb400f8485a5c27d6dfae5085f091d68"
_DIGEST = re.compile(r"[a-f0-9]{64}")
_UNITS = {
    "memory_bytes": "bytes",
    "storage_bytes": "bytes",
    "storage_inodes": "count",
    "pids": "count",
    "cpu_throttled_basis_points": "basis_points",
    "control_latency_ms": "milliseconds",
}
_ROLES = {
    "container": "bound_container",
    "ancestor": "all_effective_ancestors",
    "node": "bound_node",
    "volume": "all_bound_volumes",
}
_REASONS = (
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
_ACTIONS = (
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
_CLASSES = (
    CompiledResourcePolicy,
    CompiledResourceProfile,
    CompiledRecovery,
    CompiledRecoveryRule,
    RecoveryRegistration,
    RecoveryMetricKey,
    RecoveryConditionKey,
    RecoveryInterval,
    RecoveryConditionInterval,
    RecoveryAuthority,
    RecoveryContainment,
    RecoveryStop,
    RecoveryWindow,
    RecoveryState,
    RecoveryEvidence,
    RecoveryNow,
    RecoveryCandidate,
)
_BY_NAME = {cls.__name__: cls for cls in _CLASSES}


def _require(condition, code="shape"):
    if not condition:
        raise ValueError("resource_recovery_" + code)


def _cancel(event):
    _require(type(event) is Event)
    state = event.__dict__
    # Bound the pinned native Event layout before iteration or foreign-key lookup.
    _require(type(state) is dict and len(state) == 2)
    # A two-entry dictionary can still retain a large table of deleted entries.
    _require(dict.__sizeof__(state) <= 1024)
    _require(all(type(key) is str for key in state))
    _require("_cond" in state and "_flag" in state)
    _require(type(state["_flag"]) is bool)
    flag = Event.is_set(event)
    _require(type(flag) is bool)
    if flag:
        raise RuntimeError("resource_recovery_cancelled")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _digest(value):
    _require(type(value) is str and _DIGEST.fullmatch(value) is not None)


def _date(value):
    try:
        return _instant(value)
    except ValueError as error:
        if error.args == ("observation_batch_schema",):
            raise ValueError("resource_recovery_clock") from None
        raise


def _matches(value, annotation):
    """Only trusted, closed record annotations are inspected, never caller types."""
    if " | " in annotation:
        return any(_matches(value, part) for part in annotation.split(" | "))
    if annotation == "None":
        return value is None
    native = {"str": str, "int": int, "bool": bool, "bytes": bytes}
    if annotation in native:
        return type(value) is native[annotation]
    if annotation.startswith("tuple["):
        return type(value) is tuple
    return type(value) is _BY_NAME[annotation]


class _Snapshot:
    """Bounded detached projection, counting every caller occurrence, including bytes."""

    def __init__(self, event):
        self.event = event
        self.nodes = 0
        self.raw_bytes = 0
        self.documents = {}

    def tick(self, depth):
        _cancel(self.event)
        self.nodes += 1
        _require(depth <= 32 and self.nodes <= 100000)

    def wire(self, value, depth):
        self.tick(depth)
        if type(value) is dict:
            for key, item in value.items():
                self.wire(key, depth + 1)
                self.wire(item, depth + 1)
        elif type(value) is list:
            for item in value:
                self.wire(item, depth + 1)
        elif type(value) is int:
            _require(0 <= value <= _MAX, "schema")
        elif type(value) is str:
            _require("\0" not in value, "schema")
            try:
                value.encode("utf-8", errors="strict")
            except UnicodeError:
                raise ValueError("resource_recovery_json") from None
        else:
            _require(value is None or type(value) is bool, "schema")

    def doc(self, raw):
        _require(type(raw) is bytes and 0 < len(raw) <= _ENVELOPE, "bytes")
        if raw not in self.documents:
            try:
                value = strict_json(raw, max_bytes=_ENVELOPE, max_nodes=100000)
            except (ValueError, UnicodeError, RecursionError, OverflowError):
                raise ValueError("resource_recovery_json") from None
            _require(canonical_json(value) == raw, "canonical")
            self.documents[raw] = value
        return self.documents[raw]

    def project(self, value, annotation, depth=0):
        self.tick(depth)
        _require(_matches(value, annotation))
        if value is None:
            return None
        if type(value) is bytes:
            self.raw_bytes += len(value)
            _require(self.raw_bytes <= 4 * _ENVELOPE, "bytes")
            document = self.doc(value)
            self.wire(document, depth + 1)
            return {"json": document, "sha256": _sha(value)}
        if type(value) is str:
            _require(0 < len(value) <= 128 and "\0" not in value)
            try:
                value.encode("utf-8", errors="strict")
            except UnicodeError:
                raise ValueError("resource_recovery_shape") from None
            return value
        if type(value) is int:
            _require(0 <= value <= _MAX)
            return value
        if type(value) is bool:
            return value
        if type(value) is tuple:
            _require(len(value) <= 100000)
            inner = annotation[6:-1]
            if inner.endswith(", ..."):
                return [self.project(item, inner[:-5], depth + 1) for item in value]
            # C1's exact dimension/watermark pairs are the only fixed tuple type.
            _require(inner == "str, int" and len(value) == 2)
            return [
                self.project(value[0], "str", depth + 1),
                self.project(value[1], "int", depth + 1),
            ]
        result = {}
        for item in fields(type(value)):
            try:
                member = getattr(value, item.name)
            except AttributeError:
                raise ValueError("resource_recovery_shape") from None
            result[item.name] = self.project(member, item.type, depth + 1)
        return result


def _projection(value, event):
    """Project a validated/generated record without recharging the caller budget."""
    _cancel(event)
    if value is None or type(value) is str or type(value) is int or type(value) is bool:
        return value
    if type(value) is bytes:
        return {"json": strict_json(value), "sha256": _sha(value)}
    if type(value) is tuple:
        return [_projection(item, event) for item in value]
    _require(any(type(value) is cls for cls in _CLASSES))
    return {
        item.name: _projection(getattr(value, item.name), event) for item in fields(type(value))
    }


def _validate_wire(ctx, validators, raw, name):
    value = ctx.doc(raw)
    for error in validators[name].iter_errors(value):
        _cancel(ctx.event)
        _require(False, "duplicate" if error.validator == "uniqueItems" else "schema")
    return value


def _compile(policy, registration, schema_bytes, event, projected):
    _cancel(event)
    try:
        actual = _compile_resource_policy(
            raw_policy=policy.policy_json,
            expected_platform_profile_digest=registration.platform_profile_digest,
            schema_bytes=schema_bytes,
            cancel_event=event,
        )
    except RuntimeError as error:
        if error.args == ("resource_policy_cancelled",):
            raise RuntimeError("resource_recovery_cancelled") from None
        raise
    except ValueError as error:
        codes = {
            "bytes": "bytes",
            "json": "json",
            "canonical": "canonical",
            "duplicate": "duplicate",
            "overflow": "overflow",
            "digest": "identity",
            "schema": "schema",
            "quantities": "schema",
            "watermarks": "schema",
            "reserve": "schema",
            "timing": "schema",
        }
        for original, mapped in codes.items():
            if error.args == ("resource_policy_" + original,):
                raise ValueError("resource_recovery_" + mapped) from None
        raise
    _require(_projection(actual, event) == projected, "identity")
    return actual


def _key(key):
    _require(type(key) is RecoveryMetricKey or type(key) is RecoveryConditionKey)
    _require(key.scope in _ROLES, "identity")
    _require(
        key.source_kind in ("trusted_node_adapter", "trusted_runtime_guard", "workspace_advisory"),
        "identity",
    )
    _require(key.source_kind != "trusted_runtime_guard" or key.scope == "container", "identity")
    if type(key) is RecoveryMetricKey:
        _require(key.metric in _UNITS and key.unit == _UNITS[key.metric], "identity")
        _require((key.metric, key.scope) != ("memory_bytes", "volume"), "identity")
    else:
        _digest(key.semantics_sha256)
    return _key_order(key)


def _keys(keys, kind):
    _require(len(keys) <= 64)
    result, semantic = {}, set()
    for key in keys:
        _require(type(key) is kind)
        token = _key(key)
        identity = (
            key.source_id,
            key.source_incarnation,
            key.scope,
            key.scope_uid,
            key.metric if kind is RecoveryMetricKey else key.condition_id,
        )
        _require(identity not in semantic, "duplicate")
        semantic.add(identity)
        result[token] = key
    _require(tuple(result) == tuple(sorted(result)))
    return result


def _registration(ctx, reg, policy, validators, projected):
    for name in (
        "policy_sha256",
        "profile_sha256",
        "platform_profile_digest",
        "registration_sha256",
        "qualification_receipt_sha256",
    ):
        _digest(getattr(reg, name))
    _require(reg.resource_generation > 0)
    digest_projection = {
        key: value for key, value in projected.items() if key != "registration_sha256"
    }
    _require(_sha(canonical_json(digest_projection)) == reg.registration_sha256, "identity")
    binding = _validate_wire(ctx, validators, reg.binding_json, "Binding")
    profiles = [p for p in policy.profiles if p.profile_id == reg.profile_id]
    _require(len(profiles) == 1, "identity")
    profile = profiles[0]
    _require(
        (reg.policy_sha256, reg.profile_sha256, reg.platform_profile_digest)
        == (policy.policy_sha256, profile.profile_sha256, policy.platform_profile_digest),
        "identity",
    )
    metric = _keys(reg.metric_keys, RecoveryMetricKey)
    condition = _keys(reg.condition_keys, RecoveryConditionKey)
    _require(bool(metric), "identity")
    declaration = ctx.doc(policy.platform_qualification_json)
    slots = {row["slot_id"]: row for row in declaration["metric_slots"]}
    conditions = {row["condition_id"]: row for row in declaration["pressure_conditions"]}
    methods = {row["method_id"]: row for row in declaration["bound_methods"]}
    rules = {rule.rule_id: rule for rule in profile.recovery.metric_rules}
    sources, source_rows, rule_keys, guard_uids = {}, set(), {}, {}
    for token, key in metric.items():
        _cancel(ctx.event)
        identity = (key.source_incarnation, key.source_kind)
        _require(key.source_id not in sources or sources[key.source_id] == identity, "identity")
        sources[key.source_id] = identity
        source_rows.add((key.source_id, *identity, key.scope, key.scope_uid))
        if key.source_kind == "trusted_runtime_guard":
            _require(
                key.source_id not in guard_uids or guard_uids[key.source_id] == key.scope_uid,
                "identity",
            )
            guard_uids[key.source_id] = key.scope_uid
        rule = rules.get(key.rule_id)
        _require(rule is not None, "identity")
        slot = slots[rule.signal_slot]
        _require(
            (key.signal_slot, key.scope, key.metric, key.unit)
            == (rule.signal_slot, rule.scope, rule.metric, slot["unit"]),
            "identity",
        )
        _require(slot["coverage_role"] == _ROLES[key.scope], "identity")
        rule_keys[token] = (rule, methods[slot["bound_method_id"]]["kind"])
    _require({key.rule_id for key in metric.values()} == rules.keys(), "identity")
    for key in condition.values():
        _cancel(ctx.event)
        item = conditions.get(key.condition_id)
        _require(item is not None, "identity")
        _require(
            (key.scope, key.semantics_sha256, _ROLES[key.scope])
            == (item["scope"], item["semantics_sha256"], item["coverage_role"]),
            "identity",
        )
        _require(
            (key.source_id, key.source_incarnation, key.source_kind, key.scope, key.scope_uid)
            in source_rows,
            "identity",
        )
    _require(
        {key.condition_id for key in condition.values()}
        == set(profile.recovery.required_pressure_conditions),
        "identity",
    )
    for ident in profile.recovery.required_pressure_conditions:
        scope = conditions[ident]["scope"]
        _require(
            {key.scope_uid for key in condition.values() if key.condition_id == ident}
            == {key.scope_uid for key in metric.values() if key.scope == scope},
            "identity",
        )
    return binding, profile, metric, condition, rule_keys


def _stop_shape(stop):
    if stop is None:
        return
    _require(len(stop.origin_decision_id) <= 64 and stop.origin_revision > 0)
    _date(stop.deadline_utc)
    _require((stop.translation_receipt_id is None) == (stop.translation_receipt_sha256 is None))
    if stop.translation_receipt_sha256 is not None:
        _digest(stop.translation_receipt_sha256)
    _require(stop.deadline_monotonic_ms is not None or stop.translation_receipt_id is None)


def _finite(key):
    return type(key) is RecoveryMetricKey and (
        key.metric in ("storage_bytes", "storage_inodes", "pids")
        or (key.metric == "memory_bytes" and key.scope != "node")
    )


def _prior(prior, event):
    if prior is None:
        return
    _require(prior.schema_version == 1 and prior.revision > 0 and prior.resource_generation > 0)
    _require(prior.revision < _MAX, "overflow")
    for name in (
        "binding_sha256",
        "history_sha256",
        "last_input_fingerprint",
        "policy_sha256",
        "profile_sha256",
        "registration_sha256",
    ):
        _digest(getattr(prior, name))
    _require(
        prior.origin_restriction in ("warning", "shedding", "unknown", "draining", "suspended")
    )
    _require(
        not (prior.lease_ever_lost or prior.origin_restriction in ("draining", "suspended"))
        or prior.same_epoch_disqualified
    )
    _stop_shape(prior.stop)
    for windows, kind in (
        (prior.metric_windows, RecoveryMetricKey),
        (prior.condition_windows, RecoveryConditionKey),
    ):
        _keys(tuple(window.key for window in windows), kind)
        for window in windows:
            _cancel(event)
            metadata = (
                window.last_sequence,
                window.last_evidence_sha256,
                window.last_ingestion_receipt_id,
                window.first_received_monotonic_ms,
            )
            _require(all(v is None for v in metadata) or all(v is not None for v in metadata))
            _require((window.safe_start_ms is None) == (window.covered_end_ms is None))
            if window.last_sequence is None:
                _require(window.safe_start_ms is None and window.effective_limit is None)
            else:
                _require(window.last_sequence > 0)
                _digest(window.last_evidence_sha256)
                _require(
                    window.first_received_monotonic_ms <= prior.last_evaluated_monotonic_ms, "clock"
                )
                _require((window.effective_limit is not None) == _finite(window.key))
                if window.effective_limit is not None:
                    _require(window.effective_limit > 0)
                if window.safe_start_ms is not None:
                    _require(
                        window.safe_start_ms
                        < window.covered_end_ms
                        <= window.first_received_monotonic_ms,
                        "clock",
                    )


def _owners(ctx, evidence, reg, binding, validators, now):
    _require(len(evidence.reservation_records) <= 64)
    _digest(evidence.owner_receipt_sha256)
    authority, containment = evidence.authority, evidence.containment
    for record in (authority, containment):
        _digest(record.receipt_sha256)
    _digest(authority.binding_sha256)
    _require(authority.current_status in ("current", "expired", "unknown"))
    _require(authority.lease_continuity in ("continuous", "lost", "unknown"))
    _require(containment.state in ("running", "stopping", "quiescent", "unknown"))
    _require(containment.predecessor_fence_status in ("proven", "unproven", "unknown"))
    _require(
        (authority.binding_sha256, authority.authorization_revision, authority.lease_epoch)
        == (
            _sha(reg.binding_json),
            binding["project_authorization_revision"],
            binding["execution_epoch"],
        ),
        "identity",
    )
    _require(
        (containment.runtime_binding_id, containment.resource_generation)
        == (reg.runtime_binding_id, reg.resource_generation),
        "identity",
    )
    decision = _validate_wire(ctx, validators, evidence.decision_json, "ResourceDecision")
    _require(decision["binding"] == binding, "identity")
    _require(
        (
            decision["resource_generation"],
            decision["policy_digest"],
            decision["profile_id"],
            decision["runtime_binding_id"],
            decision["containment_state"],
        )
        == (
            reg.resource_generation,
            reg.policy_sha256,
            reg.profile_id,
            reg.runtime_binding_id,
            containment.state,
        ),
        "identity",
    )
    expiry = _date(decision["expires_at"])
    if decision["stop_deadline"] is not None:
        _date(decision["stop_deadline"])
    _stop_shape(evidence.stop)
    reservations, unresolved = set(), not evidence.reservation_snapshot_complete
    for raw in evidence.reservation_records:
        _cancel(ctx.event)
        row = _validate_wire(ctx, validators, raw, "RunResourceReservation")
        _require(row["reservation_id"] not in reservations, "duplicate")
        reservations.add(row["reservation_id"])
        _require(row["binding"] == binding, "identity")
        _require(
            (
                row["run_id"],
                row["resource_generation"],
                row["policy_digest"],
                row["profile_id"],
                row["lease_epoch"],
            )
            == (
                binding["run_id"],
                reg.resource_generation,
                reg.policy_sha256,
                reg.profile_id,
                authority.lease_epoch,
            ),
            "identity",
        )
        _require(
            row["runtime_binding_id"] is None
            or row["runtime_binding_id"] == reg.runtime_binding_id,
            "identity",
        )
        _require(row["consumed"] + row["uncertain"] <= row["reserved"], "schema")
        unresolved |= (
            row["uncertain"] != 0
            or row["runtime_binding_id"] is None
            or row["state"] not in ("active", "draining")
        )
    unresolved |= reservations != set(decision["reservation_ids"])
    reasons = set()
    if unresolved:
        reasons.add("reservation_unresolved")
    if authority.current_status == "unknown" or decision["state"] == "unknown":
        reasons.add("authority_unknown")
    if authority.current_status == "expired" or expiry <= _date(now.utc):
        reasons.add("authority_expired")
    return decision, reasons


def _intervals(ctx, intervals, keys, rules, reg, profile, validators, now, condition=False):
    _require(len(intervals) <= 64)
    result, previous, pairs = {}, None, set()
    for interval in intervals:
        _cancel(ctx.event)
        token = _key(interval.key)
        _require(token in keys, "identity")
        for name in ("bound_receipt_sha256",):
            _digest(getattr(interval, name))
        _date(interval.first_received_at)
        _require(interval.receive_clock_id == reg.receive_clock_id, "clock")
        _require(
            interval.covered_start_ms
            < interval.covered_end_ms
            <= interval.first_received_monotonic_ms
            <= now.monotonic_ms,
            "clock",
        )
        if condition:
            _require(interval.sequence > 0)
            _digest(interval.source_evidence_sha256)
            _require(interval.status in ("clear", "present", "unknown"))
            sequence = interval.sequence
            complete, safe = interval.status != "unknown", interval.status == "clear"
        else:
            _digest(interval.observation_sha256)
            _require(_sha(interval.observation_json) == interval.observation_sha256, "identity")
            observation = _validate_wire(
                ctx, validators, interval.observation_json, "ResourceObservation"
            )
            _date(observation["observed_at"])
            for name in (
                "source_id",
                "source_incarnation",
                "source_kind",
                "scope",
                "scope_uid",
                "metric",
                "unit",
            ):
                _require(observation[name] == getattr(interval.key, name), "identity")
            _require(
                (observation["resource_binding_id"], observation["resource_generation"])
                == (reg.resource_binding_id, reg.resource_generation),
                "identity",
            )
            counter_state = _counter_state(observation)
            _require(counter_state != "invalid", "schema")
            sequence = observation["sequence"]
            rule, method = rules[token]
            _require(interval.bound_method in ("complete_extrema", "qualified_growth_bound"))
            _require(interval.bound_method == method, "identity")
            finite = _finite(interval.key)
            _require((interval.effective_limit is not None) == finite, "schema")
            if finite:
                _require(interval.effective_limit > 0, "schema")
                _require(interval.effective_limit == observation["limit"], "identity")
            usage = rule.predicate != "available_above"
            value = interval.max_usage if usage else interval.min_available
            _require(
                value is not None
                and (interval.min_available if usage else interval.max_usage) is None,
                "schema",
            )
            if finite:
                _require(value <= interval.effective_limit, "schema")
            if interval.key.metric == "cpu_throttled_basis_points":
                _require(value <= 10000, "schema")
            if interval.key.metric == "memory_bytes" and interval.key.scope == "container":
                _require(
                    interval.effective_limit == dict(profile.limits)["memory_bytes"], "identity"
                )
            complete = interval.complete and counter_state == "complete"
            if rule.predicate == "memory_recovery":
                safe = (
                    100 * value
                    < interval.effective_limit * dict(profile.memory_watermarks)["recovery_percent"]
                    and interval.effective_limit - value > profile.response_reserve_bytes
                )
            elif rule.predicate == "available_above":
                _require(rule.threshold < interval.effective_limit if finite else True, "identity")
                safe = value > rule.threshold
            else:
                safe = value < rule.threshold
        pair = (token, sequence)
        _require(pair not in pairs, "duplicate")
        _require(previous is None or previous < pair)
        previous = pair
        pairs.add(pair)
        result.setdefault(token, []).append(
            (
                interval,
                sequence,
                complete,
                safe,
                _sha(canonical_json(_projection(interval, ctx.event))),
            )
        )
    return result


def _empty_window(key):
    return RecoveryWindow(
        key=key,
        safe_start_ms=None,
        covered_end_ms=None,
        effective_limit=None,
        last_sequence=None,
        last_evidence_sha256=None,
        last_ingestion_receipt_id=None,
        first_received_monotonic_ms=None,
    )


def _clear(window):
    return replace(window, safe_start_ms=None, covered_end_ms=None)


def _reduce_windows(keys, entries, previous, policy, prior, now, event, condition=False):
    windows, reasons = [], set()
    old = {_key_order(window.key): window for window in previous}
    for token, key in keys.items():
        _cancel(event)
        window = old.get(token, _empty_window(key))
        cutoff = (
            prior.last_evaluated_monotonic_ms
            if prior is not None and window.safe_start_ms is None
            else 0
        )
        age = policy.node_stale_ms if key.scope == "node" else policy.local_stale_ms
        rows, final, unresolved = entries.get(token, ()), set(), False
        if not rows:
            final.add("evidence_missing")
            window = _clear(window)
        for interval, sequence, complete, safe, identity in rows:
            _cancel(event)
            final = set()
            replay = window.last_sequence == sequence
            if window.last_sequence is not None:
                if replay:
                    _require(
                        (
                            identity,
                            interval.ingestion_receipt_id,
                            interval.first_received_monotonic_ms,
                        )
                        == (
                            window.last_evidence_sha256,
                            window.last_ingestion_receipt_id,
                            window.first_received_monotonic_ms,
                        ),
                        "sequence",
                    )
                elif sequence < window.last_sequence:
                    unresolved = True
                    window = _clear(window)
                    continue
                else:
                    _require(
                        interval.first_received_monotonic_ms >= window.first_received_monotonic_ms,
                        "clock",
                    )
                    _require(
                        window.covered_end_ms is None
                        or interval.covered_end_ms >= window.covered_end_ms,
                        "clock",
                    )
                if not condition:
                    _require(interval.effective_limit == window.effective_limit, "identity")
            if not replay:
                window = replace(
                    window,
                    last_sequence=sequence,
                    last_evidence_sha256=identity,
                    last_ingestion_receipt_id=interval.ingestion_receipt_id,
                    first_received_monotonic_ms=interval.first_received_monotonic_ms,
                    effective_limit=None if condition else interval.effective_limit,
                )
            if key.source_kind == "workspace_advisory":
                final.add("qualification_unknown")
            if (
                now - interval.first_received_monotonic_ms > age
                or now - interval.covered_end_ms > age
            ):
                final.add("evidence_stale")
            if not complete:
                final.add("evidence_incomplete")
            if final:
                window = _clear(window)
                cutoff = max(cutoff, interval.covered_end_ms)
            elif not safe:
                final.add("pressure_present" if condition else "metric_unsafe")
                window = _clear(window)
                cutoff = max(cutoff, interval.covered_end_ms)
            elif replay:
                if window.safe_start_ms is None:
                    final.add("coverage_gap")
            elif not unresolved:
                start = max(interval.covered_start_ms, cutoff)
                if window.safe_start_ms is not None and start <= window.covered_end_ms:
                    start = window.safe_start_ms
                if start < interval.covered_end_ms:
                    window = replace(
                        window, safe_start_ms=start, covered_end_ms=interval.covered_end_ms
                    )
                else:
                    final.add("coverage_gap")
                    window = _clear(window)
        if unresolved:
            final.add("sequence_unresolved")
            window = _clear(window)
        if key.source_kind == "workspace_advisory":
            final.add("qualification_unknown")
            window = _clear(window)
        reasons.update(final)
        windows.append(window)
    return tuple(windows), reasons


def _choose_stop(prior, incoming, decision):
    original = None if prior is None else prior.stop
    if original is None:
        if incoming is None:
            _require(decision["stop_deadline"] is None, "identity")
            return None
        _require(
            (incoming.origin_decision_id, incoming.origin_revision, incoming.deadline_utc)
            == (decision["decision_id"], decision["revision"], decision["stop_deadline"]),
            "identity",
        )
        return incoming
    if incoming is None:
        return original
    _require(
        (incoming.origin_decision_id, incoming.origin_revision)
        == (original.origin_decision_id, original.origin_revision),
        "identity",
    )
    if (
        incoming.receive_clock_id != original.receive_clock_id
        or incoming.deadline_monotonic_ms is None
        or original.deadline_monotonic_ms is None
    ):
        # No translation evidence is present in this API. Keep the prior obligation.
        return original
    incoming_utc, original_utc = _date(incoming.deadline_utc), _date(original.deadline_utc)
    wall = (incoming_utc > original_utc) - (incoming_utc < original_utc)
    mono = incoming.deadline_monotonic_ms - original.deadline_monotonic_ms
    _require(
        (wall < 0 and mono < 0) or (wall > 0 and mono > 0) or (wall == 0 and mono == 0),
        "clock",
    )
    return incoming if mono < 0 else original


def _evaluate_resource_recovery(
    *,
    policy: CompiledResourcePolicy,
    registration: RecoveryRegistration,
    prior: RecoveryState | None,
    evidence: RecoveryEvidence,
    now: RecoveryNow,
    schema_bytes: bytes,
    cancel_event: Event,
) -> RecoveryCandidate:
    """Validate every supplied fact, then propose bounded history without granting work."""
    _cancel(cancel_event)
    _require(
        type(schema_bytes) is bytes
        and len(schema_bytes) == _SCHEMA_SIZE
        and _sha(schema_bytes) == _SCHEMA_SHA,
        "schema",
    )
    ctx = _Snapshot(cancel_event)
    inputs = {}
    for name, value, annotation in (
        ("policy", policy, "CompiledResourcePolicy"),
        ("registration", registration, "RecoveryRegistration"),
        ("prior", prior, "RecoveryState | None"),
        ("evidence", evidence, "RecoveryEvidence"),
        ("now", now, "RecoveryNow"),
    ):
        inputs[name] = ctx.project(value, annotation)
        _require(len(canonical_json(inputs[name])) <= _ENVELOPE, "bytes")
    _require(sum(len(canonical_json(value)) for value in inputs.values()) <= 4 * _ENVELOPE, "bytes")
    inputs["schema_sha256"] = _SCHEMA_SHA
    fingerprint = _sha(
        canonical_json({"kind": "resource-recovery-candidate-v1", "version": 1, "value": inputs})
    )
    schema = json.loads(schema_bytes)
    validators = {
        name: Draft202012Validator({**schema, "$ref": "#/$defs/" + name}, registry=Registry())
        for name in ("Binding", "ResourceDecision", "RunResourceReservation", "ResourceObservation")
    }
    _compile(policy, registration, schema_bytes, cancel_event, inputs["policy"])
    binding, profile, metrics, conditions, rules = _registration(
        ctx, registration, policy, validators, inputs["registration"]
    )
    _date(now.utc)
    _require(now.receive_clock_id == registration.receive_clock_id, "clock")
    _prior(prior, cancel_event)
    if prior is not None:
        _require(evidence.evaluation_id != prior.last_evaluation_id, "sequence")
        if prior.receive_clock_id == now.receive_clock_id:
            _require(now.monotonic_ms >= prior.last_evaluated_monotonic_ms, "clock")
    decision, reasons = _owners(ctx, evidence, registration, binding, validators, now)
    metric_entries = _intervals(
        ctx, evidence.intervals, metrics, rules, registration, profile, validators, now
    )
    condition_entries = _intervals(
        ctx,
        evidence.condition_intervals,
        conditions,
        rules,
        registration,
        profile,
        validators,
        now,
        condition=True,
    )
    identity_changed = prior is not None and (
        prior.registration_sha256 != registration.registration_sha256
        or prior.binding_sha256 != _sha(registration.binding_json)
        or prior.resource_generation != registration.resource_generation
        or prior.policy_sha256 != registration.policy_sha256
        or prior.profile_sha256 != registration.profile_sha256
        or prior.receive_clock_id != registration.receive_clock_id
    )
    if prior is not None and not identity_changed:
        _require(
            tuple(_key_order(w.key) for w in prior.metric_windows) == tuple(metrics)
            and tuple(_key_order(w.key) for w in prior.condition_windows) == tuple(conditions),
            "identity",
        )
    stop = _choose_stop(prior, evidence.stop, decision)
    authority = evidence.authority
    lost = (
        authority.lease_continuity == "lost"
        or authority.lease_expires_monotonic_ms <= now.monotonic_ms
    )
    lease_lost = lost or (prior is not None and prior.lease_ever_lost)
    unknown_lease = authority.lease_continuity == "unknown"
    untranslated = stop is not None and (
        stop.receive_clock_id != now.receive_clock_id or stop.deadline_monotonic_ms is None
    )
    # Supplied unavailable/different-clock stop evidence cannot be hidden by a retained stop.
    untranslated |= evidence.stop is not None and (
        evidence.stop.receive_clock_id != now.receive_clock_id
        or evidence.stop.deadline_monotonic_ms is None
    )
    expired = (
        stop is not None and not untranslated and stop.deadline_monotonic_ms <= now.monotonic_ms
    )
    origin = prior.origin_restriction if prior is not None else decision["state"]
    disqualified = (
        (prior is not None and prior.same_epoch_disqualified)
        or lease_lost
        or unknown_lease
        or origin in ("draining", "suspended")
        or decision["state"] in ("draining", "suspended")
        or untranslated
        or expired
    )
    if lease_lost:
        reasons.add("lease_lost")
    if unknown_lease:
        reasons.add("lease_unknown")
    if untranslated:
        reasons.add("deadline_untranslated")
    if expired:
        reasons.add("deadline_expired")
    containment = evidence.containment
    if containment.predecessor_fence_status != "proven" or containment.state != (
        "quiescent" if disqualified else "running"
    ):
        reasons.add("containment_unresolved")
    start, end, state, eligible_mode = None, None, None, None
    normal = decision["state"] == "normal"
    if identity_changed:
        reasons.add("identity_changed")
        if prior.receive_clock_id != now.receive_clock_id:
            reasons.add("clock_unresolved")
        stop = prior.stop
    elif normal and prior is None:
        reasons.add("not_recovery_state")
    else:
        metric_windows, metric_reasons = _reduce_windows(
            metrics,
            metric_entries,
            () if prior is None else prior.metric_windows,
            policy,
            prior,
            now.monotonic_ms,
            cancel_event,
        )
        condition_windows, condition_reasons = _reduce_windows(
            conditions,
            condition_entries,
            () if prior is None else prior.condition_windows,
            policy,
            prior,
            now.monotonic_ms,
            cancel_event,
            True,
        )
        reasons |= metric_reasons | condition_reasons
        if normal:
            reasons.add("not_recovery_state")
            metric_windows = tuple(_clear(w) for w in metric_windows)
            condition_windows = tuple(_clear(w) for w in condition_windows)
        all_windows = metric_windows + condition_windows
        if all(w.safe_start_ms is not None for w in all_windows):
            start = max(w.safe_start_ms for w in all_windows)
            end = min(w.covered_end_ms for w in all_windows)
            if start > end:
                start, end = None, None
                reasons.add("coverage_gap")
        state = RecoveryState(
            schema_version=1,
            revision=1 if prior is None else prior.revision + 1,
            registration_sha256=registration.registration_sha256,
            binding_sha256=_sha(registration.binding_json),
            resource_generation=registration.resource_generation,
            policy_sha256=registration.policy_sha256,
            profile_sha256=registration.profile_sha256,
            receive_clock_id=registration.receive_clock_id,
            last_evaluated_monotonic_ms=now.monotonic_ms,
            last_evaluation_id=evidence.evaluation_id,
            last_input_fingerprint=fingerprint,
            origin_restriction=origin,
            lease_ever_lost=lease_lost,
            same_epoch_disqualified=disqualified,
            stop=stop,
            metric_windows=metric_windows,
            condition_windows=condition_windows,
            history_sha256="0" * 64,
        )
        projected = _projection(state, cancel_event)
        del projected["history_sha256"]
        history = _sha(
            canonical_json(
                {
                    "kind": "resource-recovery-history-v1",
                    "prior_history_sha256": None if prior is None else prior.history_sha256,
                    "input_fingerprint": fingerprint,
                    "next_state": projected,
                }
            )
        )
        state = replace(state, history_sha256=history)
    unknown_reasons = reasons - {
        "lease_lost",
        "lease_unknown",
        "deadline_expired",
        "metric_unsafe",
        "pressure_present",
    }
    if identity_changed or normal:
        disposition = "unknown"
    elif reasons & {"metric_unsafe", "pressure_present"}:
        disposition = "unsafe"
    elif unknown_reasons or start is None:
        disposition = "unknown"
    elif end - start < policy.recovery_stable_ms:
        disposition = "collecting"
        reasons.add("stable_window_pending")
    else:
        disposition = "eligible"
        eligible_mode = "new_epoch_owner_recheck" if disqualified else "same_epoch_owner_recheck"
        reasons.add("new_epoch_eligible" if disqualified else "same_epoch_eligible")
    actions = {"refresh_current_authority_and_lease", "verify_reservation_snapshot"}
    if stop is not None:
        actions.add("preserve_stop_deadline")
    if disqualified or identity_changed:
        actions.add("stop_or_reconcile_original_runtime")
    if disqualified:
        actions.update(
            (
                "prove_predecessor_fenced_and_quiescent",
                "obtain_initiating_user_resume",
                "admit_new_execution_epoch",
                "reconstruct_under_new_epoch",
            )
        )
    if state is not None:
        actions.add("persist_candidate_cas")
    if eligible_mode is not None:
        actions.add("recheck_before_dispatch")
    result = RecoveryCandidate(
        disposition=disposition,
        reason_codes=tuple(r for r in _REASONS if r in reasons),
        eligible_mode=eligible_mode,
        evidence_start_ms=start,
        evidence_end_ms=end,
        expected_prior_revision=0 if prior is None else prior.revision,
        next_state=state,
        preserved_stop=stop,
        required_owner_actions=tuple(a for a in _ACTIONS if a in actions),
        input_fingerprint=fingerprint,
    )
    _require(len(canonical_json(_projection(result, cancel_event))) <= _ENVELOPE, "bytes")
    _cancel(cancel_event)
    return result
