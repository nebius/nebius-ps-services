"""Pure observation correspondence; no authenticated receipt or healthy capacity."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from threading import Event

from jsonschema import Draft202012Validator
from referencing import Registry

from ai_support.contracts import canonical_json, strict_json

_MAX = 2**53 - 1
_SCHEMA_SIZE = 1_415_756
_SCHEMA_SHA = "baa84bebc4f219859bd26b079c32e98ce00e7b5eabcc1fdfbb3f4b6bb28d54fa"
_DIGEST = re.compile(r"[a-f0-9]{64}")
_UTC = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)"
)
_SCOPES = frozenset(("container", "ancestor", "node", "volume"))
_KINDS = frozenset(("trusted_node_adapter", "trusted_runtime_guard", "workspace_advisory"))
_METRICS = frozenset(
    (
        "memory_bytes",
        "storage_bytes",
        "storage_inodes",
        "pids",
        "cpu_throttled_basis_points",
        "control_latency_ms",
    )
)


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ObservationSource:
    source_id: str
    source_incarnation: str
    source_kind: str
    scope: str
    scope_uid: str
    allowed_metrics: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ObservationRegistration:
    resource_binding_id: str
    resource_generation: int
    receive_clock_id: str
    registered_sources: tuple[ObservationSource, ...]
    required_keys: tuple[tuple[str, str, str], ...]
    max_age_ms_per_scope: tuple[tuple[str, int], ...]
    max_clock_skew_ms: int


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ObservationReceivePins:
    received_at: str
    received_monotonic_ms: int
    receive_clock_id: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class PriorObservationBatch:
    batch_id: str
    canonical_sha256: str
    receipt_id: str
    first_received_at: str
    first_received_monotonic_ms: int
    receive_clock_id: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ObservationSequenceHead:
    source_id: str
    source_incarnation: str
    last_sequence: int


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class RetainedObservationSequence:
    source_id: str
    source_incarnation: str
    sequence: int
    canonical_sha256: str
    observation_id: str
    originating_batch_id: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ObservationReplaySnapshot:
    batches: tuple[PriorObservationBatch, ...]
    sequence_heads: tuple[ObservationSequenceHead, ...]
    retained_sequences: tuple[RetainedObservationSequence, ...]


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ObservationReplayReceipt:
    originating_batch_id: str
    receipt_id: str
    first_received_at: str
    first_received_monotonic_ms: int
    receive_clock_id: str
    observations: tuple[RetainedObservationSequence, ...]
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ObservationSequenceDelta:
    source_id: str
    source_incarnation: str
    expected_last_sequence: int
    proposed_last_sequence: int
    observation_ids: tuple[str, ...]
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ObservationBatchCandidate:
    disposition: str
    batch_sha256: str
    input_fingerprint: str
    prior_receipt_id: str | None
    validated_observation_bytes: tuple[bytes, ...]
    validated_observation_ids: tuple[str, ...]
    proposed_sequence_deltas: tuple[ObservationSequenceDelta, ...]
    reason_codes: tuple[str, ...]
    received_time_pins: ObservationReceivePins
    replay_receipts: tuple[ObservationReplayReceipt, ...]
    qualified_for_runtime: bool = field(default=False, init=False)


def _require(condition: bool, code: str = "schema") -> None:
    if not condition:
        raise ValueError("observation_batch_" + code)


def _cancel(event: Event) -> None:
    _require(type(event) is Event)
    if event.is_set():
        raise RuntimeError("observation_batch_cancelled")


def _identity(value: str) -> None:
    _require(type(value) is str and 0 < len(value) <= 128 and "\0" not in value)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError("observation_batch_schema") from None


def _integer(value: int, minimum: int = 0) -> None:
    _require(type(value) is int and minimum <= value <= _MAX, "bounds")


def _tuple(value: tuple, maximum: int) -> None:
    _require(type(value) is tuple and len(value) <= maximum, "bounds")


def _digest(value: str) -> None:
    _require(type(value) is str and _DIGEST.fullmatch(value) is not None)


def _instant(value: str) -> datetime:
    _require(type(value) is str and _UTC.fullmatch(value) is not None)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("observation_batch_schema") from None


def _microseconds(later: datetime, earlier: datetime) -> int:
    delta = later - earlier
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def _registration(value: ObservationRegistration) -> dict:
    _require(type(value) is ObservationRegistration)
    _identity(value.resource_binding_id)
    _identity(value.receive_clock_id)
    _integer(value.resource_generation, 1)
    _integer(value.max_clock_skew_ms)
    # This private row bound is independent of the distinct metric-key cap.
    _tuple(value.registered_sources, 256)
    _tuple(value.required_keys, 64)
    _tuple(value.max_age_ms_per_scope, 4)
    sources, current, allowed, scopes = {}, {}, set(), set()
    for source in value.registered_sources:
        _require(type(source) is ObservationSource)
        for name in ("source_id", "source_incarnation", "source_kind", "scope", "scope_uid"):
            _identity(getattr(source, name))
        _require(source.source_kind in _KINDS and source.scope in _SCOPES)
        _require(source.source_kind != "trusted_runtime_guard" or source.scope == "container")
        _tuple(source.allowed_metrics, 6)
        _require(bool(source.allowed_metrics))
        for metric in source.allowed_metrics:
            _identity(metric)
            _require(metric in _METRICS)
        _require(len(set(source.allowed_metrics)) == len(source.allowed_metrics), "identity_reuse")
        key = (source.source_id, source.source_incarnation, source.scope, source.scope_uid)
        _require(key not in sources, "identity_reuse")
        identity = (source.source_incarnation, source.source_kind)
        _require(current.get(source.source_id, identity) == identity, "identity_reuse")
        _require(source.source_kind != "trusted_runtime_guard" or source.source_id not in current)
        current[source.source_id] = identity
        sources[key] = source
        scopes.add(source.scope)
        allowed.update(
            (source.scope, source.scope_uid, metric) for metric in source.allowed_metrics
        )
    required = set()
    for key in value.required_keys:
        _tuple(key, 3)
        _require(len(key) == 3)
        for part in key:
            _identity(part)
        _require(key[0] in _SCOPES and key[2] in _METRICS)
        _require(key not in required, "identity_reuse")
        required.add(key)
        scopes.add(key[0])
    ages = {}
    for pair in value.max_age_ms_per_scope:
        _tuple(pair, 2)
        _require(len(pair) == 2)
        scope, age = pair
        _identity(scope)
        _require(scope in _SCOPES and scope not in ages)
        _integer(age, 1)
        ages[scope] = age
    _require(scopes <= ages.keys())
    _require(len(allowed | required) <= 64, "bounds")
    return sources


def _snapshot(value: ObservationReplaySnapshot, event: Event) -> tuple[dict, dict, dict]:
    _require(type(value) is ObservationReplaySnapshot)
    for rows in (value.batches, value.sequence_heads, value.retained_sequences):
        _tuple(rows, 1024)
    batches, heads, sequences, receipts, observation_ids = {}, {}, {}, set(), set()
    for entry in value.batches:
        _cancel(event)
        _require(type(entry) is PriorObservationBatch)
        for name in ("batch_id", "receipt_id", "receive_clock_id"):
            _identity(getattr(entry, name))
        _digest(entry.canonical_sha256)
        _instant(entry.first_received_at)
        _integer(entry.first_received_monotonic_ms)
        _require(
            entry.batch_id not in batches and entry.receipt_id not in receipts, "identity_reuse"
        )
        batches[entry.batch_id] = entry
        receipts.add(entry.receipt_id)
    for head in value.sequence_heads:
        _cancel(event)
        _require(type(head) is ObservationSequenceHead)
        _identity(head.source_id)
        _identity(head.source_incarnation)
        _integer(head.last_sequence)
        key = (head.source_id, head.source_incarnation)
        _require(key not in heads, "identity_reuse")
        heads[key] = head.last_sequence
    for entry in value.retained_sequences:
        _cancel(event)
        _require(type(entry) is RetainedObservationSequence)
        for name in ("source_id", "source_incarnation", "observation_id", "originating_batch_id"):
            _identity(getattr(entry, name))
        _integer(entry.sequence, 1)
        _digest(entry.canonical_sha256)
        key = (entry.source_id, entry.source_incarnation, entry.sequence)
        _require(
            key not in sequences and entry.observation_id not in observation_ids, "identity_reuse"
        )
        _require(key[:2] not in heads or entry.sequence <= heads[key[:2]])
        sequences[key] = entry
        observation_ids.add(entry.observation_id)
    return batches, heads, sequences


def _proof_shapes(batch: dict, event: Event) -> None:
    """Retain exact closed proof bytes without asserting continuous coverage."""
    observation_ids = {item["observation_id"] for item in batch["observations"]}
    for collection in ("metric_coverage", "condition_coverage"):
        seen = set()
        for proof in batch[collection]:
            _cancel(event)
            for name in ("observation_id", "method_id", "clock_correlation_id", "source_clock_id"):
                _identity(proof[name])
            _digest(proof["evidence_sha256"])
            _integer(proof["source_start_ms"])
            _integer(proof["source_end_ms"])
            _require(proof["source_start_ms"] < proof["source_end_ms"])
            _require(type(proof["coverage_complete"]) is bool)
            _require(proof["observation_id"] in observation_ids)
            if collection == "metric_coverage":
                key = proof["observation_id"]
                fields = (
                    "max_usage",
                    "min_available",
                    "effective_limit",
                    "initial_value",
                    "terminal_value",
                )
            else:
                _identity(proof["condition_id"])
                key = (proof["observation_id"], proof["condition_id"])
                fields = ("initial_counter", "terminal_counter")
            _require(key not in seen, "identity_reuse")
            seen.add(key)
            for name in fields:
                if proof[name] is not None:
                    _integer(proof[name], 1 if name == "effective_limit" else 0)


def _batch(raw: bytes, schema_bytes: bytes, event: Event) -> dict:
    _require(type(raw) is bytes and 0 < len(raw) <= 1024 * 1024, "bounds")
    try:
        batch = strict_json(raw, max_bytes=1024 * 1024, max_nodes=100000)
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise ValueError("observation_batch_json") from None
    _require(canonical_json(batch) == raw, "canonical")
    _require(
        type(schema_bytes) is bytes
        and len(schema_bytes) == _SCHEMA_SIZE
        and hashlib.sha256(schema_bytes).hexdigest() == _SCHEMA_SHA
    )
    _cancel(event)
    schema = json.loads(schema_bytes)
    validator = Draft202012Validator(
        {**schema, "$ref": "#/$defs/ResourceObservationBatch"}, registry=Registry()
    )
    for error in validator.iter_errors(batch):
        code = "identity_reuse" if error.validator == "uniqueItems" else "schema"
        raise ValueError("observation_batch_" + code) from None
    identifiers, sequences = set(), set()
    _identity(batch["batch_id"])
    for observation in batch["observations"]:
        _cancel(event)
        for name in (
            "observation_id",
            "source_id",
            "source_incarnation",
            "resource_binding_id",
            "scope_uid",
        ):
            _identity(observation[name])
        for name in ("sequence", "resource_generation", "interval_ms"):
            _integer(observation[name], 1)
        for name in ("usage", "limit", "available"):
            if observation[name] is not None:
                _integer(observation[name], 1 if name == "limit" else 0)
        _instant(observation["observed_at"])
        key = (observation["source_id"], observation["source_incarnation"], observation["sequence"])
        _require(
            observation["observation_id"] not in identifiers and key not in sequences,
            "identity_reuse",
        )
        identifiers.add(observation["observation_id"])
        sequences.add(key)
    _proof_shapes(batch, event)
    return batch


def _sequence(observation: dict, batch_id: str) -> RetainedObservationSequence:
    return RetainedObservationSequence(
        source_id=observation["source_id"],
        source_incarnation=observation["source_incarnation"],
        sequence=observation["sequence"],
        canonical_sha256=hashlib.sha256(canonical_json(observation)).hexdigest(),
        observation_id=observation["observation_id"],
        originating_batch_id=batch_id,
    )


def _receipt(entry: PriorObservationBatch, observations: tuple) -> ObservationReplayReceipt:
    return ObservationReplayReceipt(
        originating_batch_id=entry.batch_id,
        receipt_id=entry.receipt_id,
        first_received_at=entry.first_received_at,
        first_received_monotonic_ms=entry.first_received_monotonic_ms,
        receive_clock_id=entry.receive_clock_id,
        observations=observations,
    )


def _counter_state(observation: dict) -> str:
    usage, limit, available = (observation[key] for key in ("usage", "limit", "available"))
    metric = observation["metric"]
    if metric in ("cpu_throttled_basis_points", "control_latency_ms"):
        if limit is not None or available is not None:
            return "invalid"
        if metric == "cpu_throttled_basis_points" and usage is not None and usage > 10000:
            return "invalid"
        complete = usage is not None
    else:
        if limit is not None and (
            (usage is not None and usage > limit) or (available is not None and available > limit)
        ):
            return "invalid"
        complete = all(value is not None for value in (usage, limit, available))
        if (
            complete
            and metric == "memory_bytes"
            and observation["scope"] in ("container", "ancestor")
            and available != limit - usage
        ):
            return "invalid"
    return "complete" if complete and observation["completeness"] == "complete" else "incomplete"


def _current_reasons(
    observations: list[dict],
    registration: ObservationRegistration,
    sources: dict,
    received: datetime,
) -> set[str]:
    reasons, coverage = set(), set()
    ages = dict(registration.max_age_ms_per_scope)
    for observation in observations:
        key = (
            observation["source_id"],
            observation["source_incarnation"],
            observation["scope"],
            observation["scope_uid"],
        )
        source = sources.get(key)
        identity_valid = (
            source is not None
            and observation["source_kind"] == source.source_kind
            and observation["metric"] in source.allowed_metrics
        )
        if not identity_valid:
            reasons.add("identity_mismatch")
        age = _microseconds(received, _instant(observation["observed_at"]))
        skew = registration.max_clock_skew_ms * 1000
        fresh = (
            observation["scope"] in ages
            and age >= -skew
            and max(0, age) + skew <= ages[observation["scope"]] * 1000
        )
        if not fresh:
            reasons.add("stale_observation")
        counters = _counter_state(observation)
        if counters == "invalid":
            reasons.add("invalid_counter")
        if (
            identity_valid
            and fresh
            and counters == "complete"
            and source.source_kind != "workspace_advisory"
        ):
            coverage.add((observation["scope"], observation["scope_uid"], observation["metric"]))
    if not set(registration.required_keys) <= coverage:
        reasons.add("missing_observation")
    return reasons


def _classify_observation_batch(
    *,
    batch_json: bytes,
    registration: ObservationRegistration,
    prior: ObservationReplaySnapshot,
    received_at: str,
    received_monotonic_ms: int,
    schema_bytes: bytes,
    cancel_event: Event,
) -> ObservationBatchCandidate:
    """Propose immutable correspondence, never receipt issuance or sequence CAS.

    Exact historical replay retains its original clock evidence and bypasses
    current source/freshness/coverage checks. Mixed batches must establish current
    coverage with current receive time, including old replay observations. Unknown
    results never advance a head. The trusted owner supplies snapshot completeness,
    resource ownership, authenticated registrations, clocks and durable receipts.
    """
    _cancel(cancel_event)
    batch = _batch(batch_json, schema_bytes, cancel_event)
    sources = _registration(registration)
    batches, heads, retained = _snapshot(prior, cancel_event)
    received = _instant(received_at)
    _integer(received_monotonic_ms)
    pins = ObservationReceivePins(
        received_at=received_at,
        received_monotonic_ms=received_monotonic_ms,
        receive_clock_id=registration.receive_clock_id,
    )
    digest = hashlib.sha256(batch_json).hexdigest()
    fingerprint = hashlib.sha256(
        canonical_json(
            {
                "kind": "resource-observation-candidate-v1",
                "version": 1,
                "value": {
                    "batch": batch,
                    "registration": asdict(registration),
                    "prior": asdict(prior),
                    "received_time_pins": asdict(pins),
                    "schema_sha256": _SCHEMA_SHA,
                },
            }
        )
    ).hexdigest()
    observations = batch["observations"]
    raw_observations = tuple(canonical_json(item) for item in observations)
    ids = tuple(item["observation_id"] for item in observations)
    original = batches.get(batch["batch_id"])
    _require(original is None or original.canonical_sha256 == digest, "identity_reuse")
    known_ids = {entry.observation_id: key for key, entry in retained.items()}
    replay_groups, new, reasons = {}, [], set()
    for observation in observations:
        _cancel(cancel_event)
        key = (observation["source_id"], observation["source_incarnation"], observation["sequence"])
        entry = retained.get(key)
        identity = _sequence(observation, batch["batch_id"])
        _require(
            observation["observation_id"] not in known_ids
            or known_ids[observation["observation_id"]] == key,
            "identity_reuse",
        )
        if entry is not None:
            _require(
                entry.canonical_sha256 == identity.canonical_sha256
                and entry.observation_id == identity.observation_id,
                "identity_reuse",
            )
            if entry.originating_batch_id not in batches:
                reasons.add("replay_receipt_unavailable")
            else:
                replay_groups.setdefault(entry.originating_batch_id, []).append(entry)
        else:
            new.append(observation)
    if original is not None:
        # The original complete batch hash remains sufficient after sequence
        # identity retention has ended; no fresh receipt or head is proposed.
        replay_groups = {
            original.batch_id: [_sequence(item, original.batch_id) for item in observations]
        }
        new, reasons = [], set()
    replay_receipts = tuple(
        _receipt(batches[key], tuple(entries)) for key, entries in replay_groups.items()
    )
    owned = all(
        item["resource_binding_id"] == registration.resource_binding_id
        and item["resource_generation"] == registration.resource_generation
        for item in observations
    )
    if not owned:
        reasons.add("identity_mismatch")
        replay_receipts = ()
    historical = not new and not reasons
    prior_receipt_id = None
    deltas = ()
    if historical and len(replay_receipts) == 1:
        receipt = replay_receipts[0]
        disposition = "replay"
        prior_receipt_id = receipt.receipt_id
        pins = ObservationReceivePins(
            received_at=receipt.first_received_at,
            received_monotonic_ms=receipt.first_received_monotonic_ms,
            receive_clock_id=receipt.receive_clock_id,
        )
    elif historical:
        disposition = "unknown"
        reasons.add("replay_receipt_ambiguous")
    else:
        reasons.update(_current_reasons(observations, registration, sources, received))
        if any(
            entry.receive_clock_id == registration.receive_clock_id
            and entry.first_received_monotonic_ms > received_monotonic_ms
            for entry in prior.batches
        ):
            reasons.add("stale_observation")
        proposed, new_ids = {}, {}
        retained_sources = {key[:2] for key in retained}
        for observation in new:
            _cancel(cancel_event)
            key = (observation["source_id"], observation["source_incarnation"])
            if key not in heads and key in retained_sources:
                reasons.add("replay_receipt_unavailable")
            previous = proposed.get(key, heads.get(key, 0))
            if observation["sequence"] <= previous:
                reasons.add(
                    "replay_receipt_unavailable"
                    if observation["sequence"] <= heads.get(key, 0)
                    else "identity_mismatch"
                )
            else:
                proposed[key] = observation["sequence"]
                new_ids.setdefault(key, []).append(observation["observation_id"])
        disposition = "unknown" if reasons else "new"
        if not reasons:
            deltas = tuple(
                ObservationSequenceDelta(
                    source_id=key[0],
                    source_incarnation=key[1],
                    expected_last_sequence=heads.get(key, 0),
                    proposed_last_sequence=sequence,
                    observation_ids=tuple(new_ids[key]),
                )
                for key, sequence in proposed.items()
            )
    _cancel(cancel_event)
    return ObservationBatchCandidate(
        disposition=disposition,
        batch_sha256=digest,
        input_fingerprint=fingerprint,
        prior_receipt_id=prior_receipt_id,
        validated_observation_bytes=raw_observations,
        validated_observation_ids=ids,
        proposed_sequence_deltas=deltas,
        reason_codes=tuple(sorted(reasons)),
        received_time_pins=pins,
        replay_receipts=replay_receipts,
    )
