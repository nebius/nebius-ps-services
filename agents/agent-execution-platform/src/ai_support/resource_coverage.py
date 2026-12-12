"""Pure original-custody coverage correspondence; never runtime authority."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, fields
from threading import Event

from jsonschema import Draft202012Validator
from referencing import Registry

from ai_support import resource_observation_candidates as observations
from ai_support.contracts import canonical_json, strict_json
from ai_support.resource_observation_candidates import (
    ObservationBatchCandidate,
    ObservationReceivePins,
    ObservationRegistration,
    ObservationReplayReceipt,
    ObservationSequenceDelta,
    ObservationSource,
    RetainedObservationSequence,
)


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryMetricKey:
    rule_id: str
    signal_slot: str
    source_id: str
    source_incarnation: str
    source_kind: str
    scope: str
    scope_uid: str
    metric: str
    unit: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryConditionKey:
    condition_id: str
    source_id: str
    source_incarnation: str
    source_kind: str
    scope: str
    scope_uid: str
    semantics_sha256: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryRegistration:
    binding_json: bytes
    resource_binding_id: str
    runtime_binding_id: str
    resource_generation: int
    policy_sha256: str
    profile_id: str
    profile_sha256: str
    platform_profile_digest: str
    registration_sha256: str
    receive_clock_id: str
    metric_keys: tuple[RecoveryMetricKey, ...]
    condition_keys: tuple[RecoveryConditionKey, ...]
    qualification_receipt_id: str
    qualification_receipt_sha256: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryInterval:
    key: RecoveryMetricKey
    observation_json: bytes
    observation_sha256: str
    ingestion_receipt_id: str
    first_received_at: str
    first_received_monotonic_ms: int
    receive_clock_id: str
    covered_start_ms: int
    covered_end_ms: int
    max_usage: int | None
    min_available: int | None
    effective_limit: int | None
    complete: bool
    bound_method: str
    bound_receipt_id: str
    bound_receipt_sha256: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryConditionInterval:
    key: RecoveryConditionKey
    sequence: int
    source_evidence_sha256: str
    ingestion_receipt_id: str
    first_received_at: str
    first_received_monotonic_ms: int
    receive_clock_id: str
    covered_start_ms: int
    covered_end_ms: int
    status: str
    bound_receipt_id: str
    bound_receipt_sha256: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ClockCorrelation:
    correlation_id: str
    source_id: str
    source_incarnation: str
    source_clock_id: str
    receive_clock_id: str
    offset_lower_ms: int
    offset_upper_ms: int
    valid_from_ms: int
    valid_until_ms: int
    maximum_transport_lag_ms: int
    method_id: str
    evidence_sha256: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class CoverageRegistration:
    observation: ObservationRegistration
    recovery: RecoveryRegistration


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class CoverageMethodReceipt:
    method_id: str
    receipt_id: str
    receipt_sha256: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class CoverageQualification:
    declaration_json: bytes
    qualification_receipt_id: str
    qualification_receipt_sha256: str
    method_receipts: tuple[CoverageMethodReceipt, ...]


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class CoverageIngestionInput:
    original_batch_json: bytes
    receipt_id: str
    first_receive: ObservationReceivePins
    first_ingestion_candidate: ObservationBatchCandidate | None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class CoverageReceiveCustody:
    current: CoverageIngestionInput | None
    retained: tuple[CoverageIngestionInput, ...]


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RecoveryCoverageCandidate:
    intervals: tuple[RecoveryInterval, ...]
    condition_intervals: tuple[RecoveryConditionInterval, ...]
    input_fingerprint: str
    qualified_for_runtime: bool = field(default=False, init=False)


_MAX = 2**53 - 1
_ENVELOPE = 1024 * 1024
_AGGREGATE = 4 * _ENVELOPE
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
_REASONS = frozenset(
    (
        "identity_mismatch",
        "stale_observation",
        "invalid_counter",
        "missing_observation",
        "replay_receipt_unavailable",
        "replay_receipt_ambiguous",
    )
)
_RECORDS = (
    CoverageRegistration,
    CoverageQualification,
    CoverageMethodReceipt,
    CoverageReceiveCustody,
    CoverageIngestionInput,
    RecoveryRegistration,
    RecoveryMetricKey,
    RecoveryConditionKey,
    ObservationRegistration,
    ObservationSource,
    ObservationReceivePins,
    ObservationBatchCandidate,
    ObservationReplayReceipt,
    ObservationSequenceDelta,
    RetainedObservationSequence,
    ClockCorrelation,
)


def _require(condition: bool, code: str = "shape") -> None:
    if not condition:
        raise ValueError("resource_coverage_" + code)


def _cancel(event: Event) -> None:
    _require(type(event) is Event)
    _require("is_set" not in event.__dict__)
    flag = Event.is_set(event)
    _require(type(flag) is bool)
    if flag:
        raise RuntimeError("resource_coverage_cancelled")


def _integer(value: int, minimum: int = 0) -> None:
    _require(type(value) is int and minimum <= value <= _MAX)


def _identity(value: str, maximum: int = 128) -> None:
    _require(type(value) is str and 0 < len(value) <= maximum and "\0" not in value)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError("resource_coverage_shape") from None


def _digest(value: str) -> None:
    _require(type(value) is str and observations._DIGEST.fullmatch(value) is not None)


def _tuple(value: tuple, maximum: int) -> None:
    _require(type(value) is tuple and len(value) <= maximum)


def _pins(value: ObservationReceivePins) -> None:
    _require(type(value) is ObservationReceivePins)
    _identity(value.receive_clock_id)
    _integer(value.received_monotonic_ms)
    try:
        observations._instant(value.received_at)
    except ValueError:
        raise ValueError("resource_coverage_clock") from None


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _observation_call(function, *args):
    """Reuse the frozen parser/registration owner with C3's fixed diagnostics."""
    try:
        return function(*args)
    except RuntimeError:
        raise RuntimeError("resource_coverage_cancelled") from None
    except ValueError as error:
        code = str(error).removeprefix("observation_batch_")
        code = {"bounds": "shape", "identity_reuse": "duplicate"}.get(code, code)
        if code not in {"json", "canonical", "schema", "shape", "duplicate"}:
            code = "schema"
        raise ValueError("resource_coverage_" + code) from None


class _Inputs:
    """Per-call bounded parsing, with occurrence accounting independent of caching."""

    def __init__(self, schema_bytes: bytes, event: Event):
        _cancel(event)
        _require(
            type(schema_bytes) is bytes
            and len(schema_bytes) == observations._SCHEMA_SIZE
            and _sha(schema_bytes) == observations._SCHEMA_SHA,
            "schema",
        )
        self.schema_bytes = schema_bytes
        self.schema = json.loads(schema_bytes)
        self.event = event
        self.total = 0
        self.parsed = {}
        self.batches = {}

    def doc(self, raw: bytes) -> dict:
        _cancel(self.event)
        _require(type(raw) is bytes and 0 < len(raw) <= _ENVELOPE, "bytes")
        self.total += len(raw)
        _require(self.total <= _AGGREGATE, "bytes")
        if raw not in self.parsed:
            try:
                value = strict_json(raw, max_bytes=_ENVELOPE, max_nodes=100000)
            except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
                raise ValueError("resource_coverage_json") from None
            _require(type(value) is dict, "shape")
            _require(canonical_json(value) == raw, "canonical")
            self.parsed[raw] = value
        return self.parsed[raw]

    def schema_check(self, value: dict, name: str) -> None:
        _cancel(self.event)
        validator = Draft202012Validator(
            {**self.schema, "$ref": "#/$defs/" + name}, registry=Registry()
        )
        _require(next(validator.iter_errors(value), None) is None, "schema")
        # Canonical integer tokens do not make booleans acceptable counters.
        pending = [value]
        while pending:
            _cancel(self.event)
            item = pending.pop()
            if type(item) is dict:
                pending.extend(item.values())
            elif type(item) is list:
                pending.extend(item)
            elif type(item) is int:
                _integer(item)
            elif type(item) is float:
                _require(False, "shape")

    def batch(self, raw: bytes) -> dict:
        self.doc(raw)
        if raw not in self.batches:
            self.batches[raw] = _observation_call(
                observations._batch, raw, self.schema_bytes, self.event
            )
        return self.batches[raw]

    def project(self, value):
        _cancel(self.event)
        kind = type(value)
        if kind is bytes:
            return {"json": self.parsed[value], "sha256": _sha(value)}
        if kind in _RECORDS:
            return {item.name: self.project(getattr(value, item.name)) for item in fields(kind)}
        if kind is tuple:
            return [self.project(item) for item in value]
        _require(value is None or kind in (str, int, bool))
        return value


def _sequence(entry: RetainedObservationSequence, body: dict, batch_id: str) -> None:
    _require(type(entry) is RetainedObservationSequence)
    for name in ("source_id", "source_incarnation", "observation_id", "originating_batch_id"):
        _identity(getattr(entry, name))
    _integer(entry.sequence, 1)
    _digest(entry.canonical_sha256)
    _require(entry.originating_batch_id == batch_id, "identity")
    _require(entry == observations._sequence(body, batch_id), "sequence")


def _candidate(ctx: _Inputs, value: ObservationBatchCandidate, batch: dict, raw: bytes):
    _require(type(value) is ObservationBatchCandidate)
    _require(value.qualified_for_runtime is False)
    _identity(value.disposition)
    _require(value.disposition in {"new", "replay", "unknown"})
    _digest(value.batch_sha256)
    _digest(value.input_fingerprint)
    _require(value.batch_sha256 == _sha(raw), "identity")
    _pins(value.received_time_pins)
    items = {item["observation_id"]: item for item in batch["observations"]}
    count = len(items)
    for entries in (value.validated_observation_bytes, value.validated_observation_ids):
        _tuple(entries, count)
        _require(len(entries) == count, "identity")
    for ident, encoded, body in zip(
        value.validated_observation_ids,
        value.validated_observation_bytes,
        batch["observations"],
        strict=True,
    ):
        _identity(ident)
        ctx.doc(encoded)
        _require(ident == body["observation_id"] and encoded == canonical_json(body), "identity")
    _tuple(value.reason_codes, len(_REASONS))
    for reason in value.reason_codes:
        _identity(reason)
        _require(reason in _REASONS)
    _require(value.reason_codes == tuple(sorted(set(value.reason_codes))))
    _tuple(value.replay_receipts, count)
    _tuple(value.proposed_sequence_deltas, count)
    old, new, batches, receipts, sources = {}, {}, set(), set(), set()
    for receipt in value.replay_receipts:
        _cancel(ctx.event)
        _require(type(receipt) is ObservationReplayReceipt)
        _require(receipt.qualified_for_runtime is False)
        _identity(receipt.originating_batch_id)
        _identity(receipt.receipt_id)
        _pins(_receipt_pins(receipt))
        _require(
            receipt.originating_batch_id not in batches and receipt.receipt_id not in receipts,
            "duplicate",
        )
        batches.add(receipt.originating_batch_id)
        receipts.add(receipt.receipt_id)
        _tuple(receipt.observations, count)
        _require(bool(receipt.observations))
        for entry in receipt.observations:
            _require(type(entry) is RetainedObservationSequence)
            _identity(entry.observation_id)
            _require(entry.observation_id in items, "identity")
            _require(entry.observation_id not in old, "duplicate")
            _sequence(entry, items[entry.observation_id], receipt.originating_batch_id)
            old[entry.observation_id] = receipt
    for delta in value.proposed_sequence_deltas:
        _cancel(ctx.event)
        _require(type(delta) is ObservationSequenceDelta)
        _require(delta.qualified_for_runtime is False)
        _identity(delta.source_id)
        _identity(delta.source_incarnation)
        _integer(delta.expected_last_sequence)
        _integer(delta.proposed_last_sequence, 1)
        source = (delta.source_id, delta.source_incarnation)
        _require(source not in sources, "duplicate")
        sources.add(source)
        _tuple(delta.observation_ids, count)
        _require(bool(delta.observation_ids))
        previous = delta.expected_last_sequence
        positions = []
        for ident in delta.observation_ids:
            _identity(ident)
            _require(ident in items, "identity")
            _require(ident not in new and ident not in old, "duplicate")
            body = items[ident]
            _require(source == (body["source_id"], body["source_incarnation"]), "identity")
            _require(body["sequence"] > previous, "sequence")
            previous = body["sequence"]
            positions.append(value.validated_observation_ids.index(ident))
            new[ident] = delta
        _require(
            previous == delta.proposed_last_sequence and positions == sorted(positions), "sequence"
        )
    if value.disposition == "new":
        _require(value.prior_receipt_id is None and not value.reason_codes)
        _require(bool(new) and old.keys() | new.keys() == items.keys(), "sequence")
        _require(
            len(
                {
                    (item["resource_binding_id"], item["resource_generation"])
                    for item in items.values()
                }
            )
            == 1,
            "identity",
        )
    elif value.disposition == "replay":
        _identity(value.prior_receipt_id)
        _require(not new and not value.reason_codes and len(value.replay_receipts) == 1)
        _require(old.keys() == items.keys(), "sequence")
        receipt = value.replay_receipts[0]
        _require(receipt.receipt_id == value.prior_receipt_id, "identity")
        _require(_receipt_pins(receipt) == value.received_time_pins, "clock")
    else:
        _require(value.prior_receipt_id is None and not new and bool(value.reason_codes))
    return old, new


def _receipt_pins(receipt: ObservationReplayReceipt) -> ObservationReceivePins:
    return ObservationReceivePins(
        received_at=receipt.first_received_at,
        received_monotonic_ms=receipt.first_received_monotonic_ms,
        receive_clock_id=receipt.receive_clock_id,
    )


def _subset(batch: dict, ident: str):
    return tuple(
        canonical_json([proof for proof in batch[name] if proof["observation_id"] == ident])
        for name in ("metric_coverage", "condition_coverage")
    )


def _custody(ctx, custody, candidate, batch, raw):
    _require(type(custody) is CoverageReceiveCustody)
    _tuple(custody.retained, 64)
    entries, receipts, partitions = {}, set(), {}
    supplied = (() if custody.current is None else (custody.current,)) + custody.retained
    for entry in supplied:
        _cancel(ctx.event)
        _require(type(entry) is CoverageIngestionInput)
        _identity(entry.receipt_id)
        _pins(entry.first_receive)
        original = ctx.batch(entry.original_batch_json)
        ident = original["batch_id"]
        _require(ident not in entries and entry.receipt_id not in receipts, "duplicate")
        entries[ident] = (entry, original)
        receipts.add(entry.receipt_id)
        first = entry.first_ingestion_candidate
        if first is not None:
            old, new = _candidate(ctx, first, original, entry.original_batch_json)
            _require(first.disposition == "new")
            _require(first.received_time_pins == entry.first_receive, "clock")
            partitions[ident] = (old, new)
    # Validate supplied original associations even when their observation is not
    # needed for this batch. Missing unrelated predecessors do not trigger a walk.
    for owner_id, (old, _) in partitions.items():
        owner_body = entries[owner_id][1]
        owner_items = {item["observation_id"]: item for item in owner_body["observations"]}
        for ident, receipt in old.items():
            _cancel(ctx.event)
            target = entries.get(receipt.originating_batch_id)
            if target is None:
                continue
            original_entry, original_body = target
            _match_receipt(receipt, original_entry, original_body)
            original_items = {
                item["observation_id"]: item for item in original_body["observations"]
            }
            _require(
                ident in original_items and owner_items[ident] == original_items[ident], "identity"
            )
            _require(_subset(owner_body, ident) == _subset(original_body, ident), "identity")
            if original_entry.first_ingestion_candidate is not None:
                _require(ident in partitions[receipt.originating_batch_id][1], "sequence")
    current = custody.current
    gap = current is None or candidate.disposition == "unknown"
    if current is not None:
        _require(current.original_batch_json == raw, "identity")
        _require(current.first_receive == candidate.received_time_pins, "clock")
        first = current.first_ingestion_candidate
        if candidate.disposition == "new" and first is not None:
            _require(first == candidate, "identity")
        if candidate.disposition == "replay":
            _match_receipt(candidate.replay_receipts[0], current, batch)
        gap |= first is None

    # A root points directly to its first new admission, never through a chain.
    used, origins = set(), {}
    fallback = current is None or current.first_ingestion_candidate is None
    if not fallback:
        old, new = partitions[batch["batch_id"]]
        for ident in new:
            origins[ident] = (current.receipt_id, current.first_receive)
    else:
        old = {
            item.observation_id: receipt
            for receipt in candidate.replay_receipts
            for item in receipt.observations
        }
    for ident, receipt in old.items():
        _cancel(ctx.event)
        if not fallback:
            origins[ident] = (receipt.receipt_id, _receipt_pins(receipt))
        pair = entries.get(receipt.originating_batch_id)
        if pair is None:
            gap = True
            continue
        entry, original = pair
        _match_receipt(receipt, entry, original)
        used.add(receipt.originating_batch_id)
        original_items = {item["observation_id"]: item for item in original["observations"]}
        current_item = next(
            item for item in batch["observations"] if item["observation_id"] == ident
        )
        _require(ident in original_items and original_items[ident] == current_item, "identity")
        _require(_subset(original, ident) == _subset(batch, ident), "identity")
        if entry.first_ingestion_candidate is None:
            gap = True
        elif not fallback:
            _require(ident in partitions[receipt.originating_batch_id][1], "sequence")
        elif ident in partitions[receipt.originating_batch_id][1]:
            # This is an available original admission, not the fallback batch
            # receipt's potentially reconstructed per-observation association.
            origins[ident] = (entry.receipt_id, entry.first_receive)
    for entry in custody.retained:
        original = ctx.batches[entry.original_batch_json]
        _require(original["batch_id"] in used, "identity")
    return origins, gap


def _match_receipt(receipt, entry, batch):
    _require(
        receipt.originating_batch_id == batch["batch_id"]
        and receipt.receipt_id == entry.receipt_id,
        "identity",
    )
    _require(_receipt_pins(receipt) == entry.first_receive, "clock")
    items = {item["observation_id"]: item for item in batch["observations"]}
    for item in receipt.observations:
        _require(item.observation_id in items, "identity")
        _sequence(item, items[item.observation_id], batch["batch_id"])


def _key_projection(key):
    _require(type(key) is RecoveryMetricKey or type(key) is RecoveryConditionKey)
    result = {item.name: getattr(key, item.name) for item in fields(type(key))}
    for value in result.values():
        _identity(value)
    return result


def _key_order(key):
    return canonical_json(_key_projection(key))


def _source_key(value):
    if type(value) is dict:
        return tuple(
            value[name] for name in ("source_id", "source_incarnation", "scope", "scope_uid")
        )
    return (value.source_id, value.source_incarnation, value.scope, value.scope_uid)


def _metric_identity(key):
    return (*_source_key(key), key.metric)


def _registration(ctx, value):
    _require(type(value) is CoverageRegistration)
    sources = _observation_call(observations._registration, value.observation)
    recovery = value.recovery
    _require(type(recovery) is RecoveryRegistration)
    for name in (
        "resource_binding_id",
        "runtime_binding_id",
        "profile_id",
        "receive_clock_id",
        "qualification_receipt_id",
    ):
        _identity(getattr(recovery, name))
    for name in (
        "policy_sha256",
        "profile_sha256",
        "platform_profile_digest",
        "registration_sha256",
        "qualification_receipt_sha256",
    ):
        _digest(getattr(recovery, name))
    _integer(recovery.resource_generation, 1)
    binding = ctx.doc(recovery.binding_json)
    ctx.schema_check(binding, "Binding")
    for item in binding.values():
        if type(item) is str:
            _identity(item, 512)
    _require(
        (recovery.resource_binding_id, recovery.resource_generation, recovery.receive_clock_id)
        == (
            value.observation.resource_binding_id,
            value.observation.resource_generation,
            value.observation.receive_clock_id,
        ),
        "identity",
    )
    _tuple(recovery.metric_keys, 64)
    _tuple(recovery.condition_keys, 64)
    _require(bool(recovery.metric_keys))
    metric, condition = {}, {}
    for kind, keys, mapping in (
        (RecoveryMetricKey, recovery.metric_keys, metric),
        (RecoveryConditionKey, recovery.condition_keys, condition),
    ):
        for key in keys:
            _cancel(ctx.event)
            _require(type(key) is kind)
            for item in fields(kind):
                _identity(getattr(key, item.name))
            _require(key.scope in _ROLES and key.source_kind in observations._KINDS)
            source = sources.get(_source_key(key))
            _require(source is not None and source.source_kind == key.source_kind, "identity")
            if kind is RecoveryMetricKey:
                _require(key.metric in _UNITS and key.unit == _UNITS[key.metric], "identity")
                _require((key.metric, key.scope) != ("memory_bytes", "volume"), "identity")
                _require(key.metric in source.allowed_metrics, "identity")
                identity = _metric_identity(key)
            else:
                _digest(key.semantics_sha256)
                identity = (*_source_key(key), key.condition_id)
            _require(identity not in mapping, "duplicate")
            mapping[identity] = key
        _require(tuple(sorted(keys, key=_key_order)) == keys)
    expanded = {
        (*identity, metric_name)
        for identity, source in sources.items()
        for metric_name in source.allowed_metrics
    }
    _require(metric.keys() == expanded, "identity")
    return metric, condition


def _unique(rows, name):
    result = {}
    for row in rows:
        _identity(row[name])
        _require(row[name] not in result, "duplicate")
        result[row[name]] = row
    return result


def _qualification(ctx, qualification, recovery, metric, condition):
    _require(type(qualification) is CoverageQualification)
    _identity(qualification.qualification_receipt_id)
    _digest(qualification.qualification_receipt_sha256)
    declaration = ctx.doc(qualification.declaration_json)
    ctx.schema_check(declaration, "PlatformQualification")
    _require(type(declaration["version"]) is int)
    _require(_sha(qualification.declaration_json) == recovery.platform_profile_digest, "identity")
    _require(
        (qualification.qualification_receipt_id, qualification.qualification_receipt_sha256)
        == (recovery.qualification_receipt_id, recovery.qualification_receipt_sha256),
        "identity",
    )
    platform = declaration["platform_tuple"]
    for name, value in platform.items():
        _digest(value) if name.endswith("sha256") else _identity(value, 256)
    methods = _unique(declaration["bound_methods"], "method_id")
    slots = _unique(declaration["metric_slots"], "slot_id")
    conditions = _unique(declaration["pressure_conditions"], "condition_id")
    evidence = _unique(declaration["evidence_refs"], "evidence_id")
    for row in evidence.values():
        _identity(row["artifact_id"])
        _digest(row["sha256"])
        _integer(row["bytes"], 1)
    for method in methods.values():
        for name in ("measurement_error", "maximum_clock_error_ms", "maximum_transport_lag_ms"):
            _integer(method[name])
        growth = method["kind"] == "qualified_growth_bound"
        for name in ("maximum_change_per_second", "maximum_burst"):
            if growth:
                _integer(method[name])
            else:
                _require(method[name] is None, "schema")
        references = method["evidence_ids"]
        for ident in references:
            _identity(ident)
            _require(ident in evidence, "identity")
        _require(len(set(references)) == len(references), "duplicate")
    for row in (*slots.values(), *conditions.values()):
        _identity(row["bound_method_id"])
        _require(row["bound_method_id"] in methods, "identity")
        _require(row["coverage_role"] == _ROLES[row["scope"]], "identity")
        if "semantics_sha256" in row:
            _digest(row["semantics_sha256"])
        else:
            _require(row["unit"] == _UNITS[row["metric"]], "identity")
            _require((row["metric"], row["scope"]) != ("memory_bytes", "volume"), "identity")
    referenced, unsupported = set(), False
    slot_rules, rules, used_conditions = {}, {}, set()
    for key in metric.values():
        slot = slots.get(key.signal_slot)
        _require(slot is not None, "identity")
        _require(
            (key.scope, key.metric, key.unit) == (slot["scope"], slot["metric"], slot["unit"]),
            "identity",
        )
        rule = (key.signal_slot, key.scope, key.metric)
        _require(rules.get(key.rule_id, rule) == rule, "identity")
        _require(slot_rules.get(rule, key.rule_id) == key.rule_id, "identity")
        rules[key.rule_id], slot_rules[rule] = rule, key.rule_id
        method = methods[slot["bound_method_id"]]
        referenced.add(method["method_id"])
        unsupported |= (
            key.source_kind == "workspace_advisory"
            or method["kind"] == "complete_condition_history"
        )
        unsupported |= (
            key.metric in {"cpu_throttled_basis_points", "control_latency_ms"}
            and method["kind"] != "complete_extrema"
        )
    for key in condition.values():
        declared = conditions.get(key.condition_id)
        _require(declared is not None, "identity")
        _require(
            (key.scope, key.semantics_sha256) == (declared["scope"], declared["semantics_sha256"]),
            "identity",
        )
        used_conditions.add(key.condition_id)
        method = methods[declared["bound_method_id"]]
        referenced.add(method["method_id"])
        unsupported |= (
            key.source_kind == "workspace_advisory"
            or method["kind"] != "complete_condition_history"
        )
    _require(used_conditions == conditions.keys(), "identity")
    for declared in conditions.values():
        expected = {
            (key.scope, key.scope_uid) for key in metric.values() if key.scope == declared["scope"]
        }
        actual = {
            (key.scope, key.scope_uid)
            for key in condition.values()
            if key.condition_id == declared["condition_id"]
        }
        _require(bool(expected) and actual == expected, "identity")
    _tuple(qualification.method_receipts, 64)
    receipts = {}
    for receipt in qualification.method_receipts:
        _require(type(receipt) is CoverageMethodReceipt)
        _identity(receipt.method_id)
        _identity(receipt.receipt_id)
        _digest(receipt.receipt_sha256)
        _require(receipt.method_id not in receipts, "duplicate")
        receipts[receipt.method_id] = receipt
    _require(receipts.keys() == referenced, "identity")
    return slots, conditions, methods, receipts, unsupported


def _correlations(values):
    _tuple(values, 256)
    result = {}
    for correlation in values:
        _require(type(correlation) is ClockCorrelation)
        for name in (
            "correlation_id",
            "source_id",
            "source_incarnation",
            "source_clock_id",
            "receive_clock_id",
            "method_id",
        ):
            _identity(getattr(correlation, name))
        _digest(correlation.evidence_sha256)
        for name in ("offset_lower_ms", "offset_upper_ms"):
            _integer(getattr(correlation, name), -_MAX)
        for name in ("valid_from_ms", "valid_until_ms", "maximum_transport_lag_ms"):
            _integer(getattr(correlation, name))
        _require(correlation.offset_lower_ms <= correlation.offset_upper_ms, "clock")
        _require(correlation.valid_from_ms < correlation.valid_until_ms, "clock")
        _require(correlation.correlation_id not in result, "duplicate")
        result[correlation.correlation_id] = correlation
    return result


def _clock(proof, body, correlation, method, pins, receive_clock_id):
    _require(
        (
            correlation.source_id,
            correlation.source_incarnation,
            correlation.source_clock_id,
            correlation.method_id,
        )
        == (
            body["source_id"],
            body["source_incarnation"],
            proof["source_clock_id"],
            proof["method_id"],
        ),
        "identity",
    )
    _require(correlation.receive_clock_id == receive_clock_id, "clock")
    _require(correlation.maximum_transport_lag_ms <= method["maximum_transport_lag_ms"], "clock")
    _require(
        correlation.offset_upper_ms - correlation.offset_lower_ms
        <= 2 * method["maximum_clock_error_ms"],
        "clock",
    )
    coordinates = [
        proof[name] + offset
        for name in ("source_start_ms", "source_end_ms")
        for offset in (correlation.offset_lower_ms, correlation.offset_upper_ms)
    ]
    _require(all(0 <= value <= _MAX for value in coordinates), "overflow")
    start = max(proof["source_start_ms"] + correlation.offset_upper_ms, correlation.valid_from_ms)
    end = min(proof["source_end_ms"] + correlation.offset_lower_ms, correlation.valid_until_ms)
    if pins is not None:
        _require(pins.receive_clock_id == receive_clock_id, "clock")
        lag = pins.received_monotonic_ms - (proof["source_end_ms"] + correlation.offset_lower_ms)
        _require(0 <= lag <= correlation.maximum_transport_lag_ms, "clock")
        end = min(end, pins.received_monotonic_ms)
    _require(start < end, "clock")
    return start, end


def _metric_bounds(proof, body, method):
    metric, scope = body["metric"], body["scope"]
    usage = metric in {"cpu_throttled_basis_points", "control_latency_ms"} or (
        metric == "memory_bytes" and scope in {"container", "ancestor"}
    )
    bounded = metric in {"storage_bytes", "storage_inodes", "pids"} or (
        metric == "memory_bytes" and scope in {"container", "ancestor"}
    )
    selected, other = ("max_usage", "min_available") if usage else ("min_available", "max_usage")
    _require(proof[selected] is not None and proof[other] is None)
    claim = proof[selected]
    if bounded:
        _require(proof["effective_limit"] is not None, "identity")
        _require(proof["effective_limit"] == body["limit"], "identity")
        _require(claim <= proof["effective_limit"], "schema")
    else:
        _require(proof["effective_limit"] is None)
    if metric == "cpu_throttled_basis_points":
        _require(claim <= 10000, "schema")
    for name in ("initial_value", "terminal_value"):
        endpoint = proof[name]
        if endpoint is not None:
            _require(claim >= endpoint if usage else claim <= endpoint, "schema")
            if bounded:
                _require(endpoint <= proof["effective_limit"], "schema")
    if method["kind"] == "qualified_growth_bound":
        _require(proof["initial_value"] is not None)
        duration = proof["source_end_ms"] - proof["source_start_ms"]
        change = (method["maximum_change_per_second"] * duration + 999) // 1000
        change += method["measurement_error"] + method["maximum_burst"]
        bound = proof["initial_value"] + change if usage else proof["initial_value"] - change
        _require(bound >= 0, "schema")
        _require(bound <= _MAX, "overflow")
        _require(claim >= bound if usage else claim <= bound, "schema")


def _condition_bounds(proof):
    if proof["status"] == "clear":
        _require(proof["coverage_complete"] is True, "schema")
        _require(proof["initial_counter"] is not None and proof["terminal_counter"] is not None)
        _require(proof["initial_counter"] == proof["terminal_counter"], "sequence")


def _proofs(ctx, batch, registration, qualification, metric, condition, correlations, origins):
    recovery = registration.recovery
    slots, declared_conditions, methods, receipts, unsupported = qualification
    used, intervals, condition_intervals = set(), [], []
    items = {item["observation_id"]: item for item in batch["observations"]}
    # Registration ownership applies even to ingestion-only or unknown batches.
    for body in items.values():
        _require(
            (body["resource_binding_id"], body["resource_generation"])
            == (recovery.resource_binding_id, recovery.resource_generation),
            "identity",
        )
        key = metric.get((*_source_key(body), body["metric"]))
        _require(
            key is not None and (key.source_kind, key.unit) == (body["source_kind"], body["unit"]),
            "identity",
        )
    for collection in ("metric_coverage", "condition_coverage"):
        for proof in batch[collection]:
            _cancel(ctx.event)
            body = items[proof["observation_id"]]
            if collection == "metric_coverage":
                key = metric[(*_source_key(body), body["metric"])]
                selected = slots[key.signal_slot]
            else:
                key = condition.get((*_source_key(body), proof["condition_id"]))
                _require(key is not None, "identity")
                selected = declared_conditions[key.condition_id]
            _require(proof["method_id"] == selected["bound_method_id"], "identity")
            method = methods[proof["method_id"]]
            receipt = receipts[proof["method_id"]]
            correlation = correlations.get(proof["clock_correlation_id"])
            _require(correlation is not None, "identity")
            used.add(correlation.correlation_id)
            origin = origins.get(proof["observation_id"])
            pins = None if origin is None else origin[1]
            start, end = _clock(proof, body, correlation, method, pins, recovery.receive_clock_id)
            if collection == "metric_coverage":
                _metric_bounds(proof, body, method)
            else:
                _condition_bounds(proof)
            if origin is None:
                continue
            common = {
                "ingestion_receipt_id": origin[0],
                "first_received_at": pins.received_at,
                "first_received_monotonic_ms": pins.received_monotonic_ms,
                "receive_clock_id": pins.receive_clock_id,
                "covered_start_ms": start,
                "covered_end_ms": end,
                "bound_receipt_id": receipt.receipt_id,
                "bound_receipt_sha256": receipt.receipt_sha256,
            }
            if collection == "metric_coverage":
                encoded = canonical_json(body)
                interval = RecoveryInterval(
                    key=RecoveryMetricKey(**_key_projection(key)),
                    observation_json=encoded,
                    observation_sha256=_sha(encoded),
                    max_usage=proof["max_usage"],
                    min_available=proof["min_available"],
                    effective_limit=proof["effective_limit"],
                    complete=proof["coverage_complete"],
                    bound_method=method["kind"],
                    **common,
                )
                intervals.append((_key_order(key), body["sequence"], interval))
            else:
                interval = RecoveryConditionInterval(
                    key=RecoveryConditionKey(**_key_projection(key)),
                    sequence=body["sequence"],
                    source_evidence_sha256=proof["evidence_sha256"],
                    status=proof["status"],
                    **common,
                )
                condition_intervals.append((_key_order(key), body["sequence"], interval))
    _require(used == correlations.keys(), "identity")
    intervals.sort(key=lambda item: item[:2])
    condition_intervals.sort(key=lambda item: item[:2])
    return (
        tuple(item[2] for item in intervals),
        tuple(item[2] for item in condition_intervals),
        unsupported,
    )


def _classify_recovery_coverage(
    *,
    batch_json: bytes,
    registration: CoverageRegistration,
    observation_candidate: ObservationBatchCandidate,
    correlations: tuple[ClockCorrelation, ...],
    qualification: CoverageQualification,
    received_pins: CoverageReceiveCustody,
    schema_bytes: bytes,
    cancel_event: Event,
) -> RecoveryCoverageCandidate:
    """Check supplied original custody; never authenticate, persist, or grant recovery."""
    try:
        ctx = _Inputs(schema_bytes, cancel_event)
        batch = ctx.batch(batch_json)
        metric, condition = _registration(ctx, registration)
        qualified = _qualification(ctx, qualification, registration.recovery, metric, condition)
        clocks = _correlations(correlations)
        _candidate(ctx, observation_candidate, batch, batch_json)
        origins, gap = _custody(ctx, received_pins, observation_candidate, batch, batch_json)
        intervals, conditions, unsupported = _proofs(
            ctx,
            batch,
            registration,
            qualified,
            metric,
            condition,
            clocks,
            origins,
        )
        projection = {
            "kind": "resource-coverage-candidate-v1",
            "version": 1,
            "value": {
                "batch_json": ctx.project(batch_json),
                "registration": ctx.project(registration),
                "observation_candidate": ctx.project(observation_candidate),
                "correlations": ctx.project(correlations),
                "qualification": ctx.project(qualification),
                "received_pins": ctx.project(received_pins),
                "schema_sha256": observations._SCHEMA_SHA,
            },
        }
        fingerprint = _sha(canonical_json(projection))
        _cancel(cancel_event)
        return RecoveryCoverageCandidate(
            intervals=() if gap or unsupported else intervals,
            condition_intervals=() if gap or unsupported else conditions,
            input_fingerprint=fingerprint,
        )
    except (
        AttributeError,
        TypeError,
        KeyError,
        IndexError,
        UnicodeError,
        RecursionError,
        OverflowError,
    ):
        raise ValueError("resource_coverage_shape") from None
