"""Synthetic correspondence controls; no authenticated or durable custody claim."""

import dataclasses
import hashlib
import json
from pathlib import Path
from threading import Event

import pytest

from ai_support import resource_coverage as coverage
from ai_support.contracts import canonical_json
from ai_support.resource_observation_candidates import (
    ObservationRegistration,
    ObservationReplaySnapshot,
    ObservationSequenceHead,
    ObservationSource,
    PriorObservationBatch,
    RetainedObservationSequence,
    _classify_observation_batch,
)

MAX = 2**53 - 1
STAMP = "2026-01-01T00:00:00.100000Z"
HASH = "a" * 64


def digest(value):
    return hashlib.sha256(value).hexdigest()


@pytest.fixture(scope="module")
def schema_bytes():
    return (
        Path(__file__).resolve().parents[2] / "docs/contracts/schemas/domain.schema.json"
    ).read_bytes()


def observation(ident="obs-1", sequence=1, **changes):
    return {
        "observation_id": ident,
        "source_id": "source",
        "source_incarnation": "incarnation",
        "sequence": sequence,
        "source_kind": "trusted_runtime_guard",
        "resource_binding_id": "resource",
        "scope": "container",
        "scope_uid": "container",
        "resource_generation": 1,
        "metric": "memory_bytes",
        "unit": "bytes",
        "observed_at": "2026-01-01T00:00:00Z",
        "interval_ms": 80,
        "completeness": "complete",
        "usage": 30,
        "limit": 100,
        "available": 70,
    } | changes


def proof(ident="obs-1", **changes):
    return {
        "observation_id": ident,
        "method_id": "extrema",
        "clock_correlation_id": "correlation",
        "source_clock_id": "source-clock",
        "source_start_ms": 0,
        "source_end_ms": 80,
        "coverage_complete": True,
        "max_usage": 40,
        "min_available": None,
        "effective_limit": 100,
        "initial_value": None,
        "terminal_value": None,
        "evidence_sha256": HASH,
    } | changes


def batch(*items, batch_id="batch", metric_proofs=None, condition_proofs=None):
    return {
        "batch_id": batch_id,
        "observations": list(items) or [observation()],
        "metric_coverage": [proof()] if metric_proofs is None else metric_proofs,
        "condition_coverage": [] if condition_proofs is None else condition_proofs,
    }


def method(ident="extrema", kind="complete_extrema", **changes):
    return {
        "method_id": ident,
        "kind": kind,
        "maximum_change_per_second": 100 if kind == "qualified_growth_bound" else None,
        "maximum_burst": 2 if kind == "qualified_growth_bound" else None,
        "measurement_error": 1,
        "maximum_clock_error_ms": 10,
        "maximum_transport_lag_ms": 100,
        "evidence_ids": ["evidence"],
    } | changes


def declaration():
    return {
        "version": 1,
        "platform_tuple": {
            "kernel_release": "synthetic",
            "runtime_release": "synthetic",
            "orchestrator_release": "synthetic",
            "node_image_sha256": HASH,
            "observer_image_sha256": HASH,
        },
        "metric_slots": [
            {
                "slot_id": "memory",
                "scope": "container",
                "metric": "memory_bytes",
                "unit": "bytes",
                "coverage_role": "bound_container",
                "bound_method_id": "extrema",
            }
        ],
        "pressure_conditions": [],
        "bound_methods": [method()],
        "evidence_refs": [
            {"evidence_id": "evidence", "artifact_id": "artifact", "sha256": HASH, "bytes": 1}
        ],
    }


def metric_key(**changes):
    return coverage.RecoveryMetricKey(
        **{
            "rule_id": "rule",
            "signal_slot": "memory",
            "source_id": "source",
            "source_incarnation": "incarnation",
            "source_kind": "trusted_runtime_guard",
            "scope": "container",
            "scope_uid": "container",
            "metric": "memory_bytes",
            "unit": "bytes",
        }
        | changes
    )


def registration(declared, keys=None, conditions=()):
    keys = (metric_key(),) if keys is None else keys
    keys = tuple(sorted(keys, key=lambda item: canonical_json(dataclasses.asdict(item))))
    conditions = tuple(
        sorted(conditions, key=lambda item: canonical_json(dataclasses.asdict(item)))
    )
    source_rows = {}
    for key in keys:
        identity = (
            key.source_id,
            key.source_incarnation,
            key.source_kind,
            key.scope,
            key.scope_uid,
        )
        source_rows.setdefault(identity, []).append(key.metric)
    sources = tuple(
        ObservationSource(
            source_id=ident[0],
            source_incarnation=ident[1],
            source_kind=ident[2],
            scope=ident[3],
            scope_uid=ident[4],
            allowed_metrics=tuple(metrics),
        )
        for ident, metrics in source_rows.items()
    )
    original = ObservationRegistration(
        resource_binding_id="resource",
        resource_generation=1,
        receive_clock_id="receive-clock",
        registered_sources=sources,
        required_keys=((keys[0].scope, keys[0].scope_uid, keys[0].metric),),
        max_age_ms_per_scope=tuple((scope, 10000) for scope in sorted({key.scope for key in keys})),
        max_clock_skew_ms=0,
    )
    binding = {
        "tenant_id": "tenant",
        "case_id": None,
        "generation": None,
        "task_id": "task",
        "objective_revision": 1,
        "execution_epoch": 1,
        "recovery_generation": "recovery",
        "principal_id": "principal",
        "audience_id": "audience",
        "application_project_id": "project",
        "project_authorization_revision": 1,
        "run_id": "run",
    }
    recovery = coverage.RecoveryRegistration(
        binding_json=canonical_json(binding),
        resource_binding_id="resource",
        runtime_binding_id="runtime",
        resource_generation=1,
        policy_sha256=HASH,
        profile_id="profile",
        profile_sha256=HASH,
        platform_profile_digest=digest(canonical_json(declared)),
        registration_sha256=HASH,
        receive_clock_id="receive-clock",
        metric_keys=keys,
        condition_keys=conditions,
        qualification_receipt_id="qualified",
        qualification_receipt_sha256=HASH,
    )
    return coverage.CoverageRegistration(observation=original, recovery=recovery)


def correlation(**changes):
    return coverage.ClockCorrelation(
        **{
            "correlation_id": "correlation",
            "source_id": "source",
            "source_incarnation": "incarnation",
            "source_clock_id": "source-clock",
            "receive_clock_id": "receive-clock",
            "offset_lower_ms": 0,
            "offset_upper_ms": 0,
            "valid_from_ms": 0,
            "valid_until_ms": 1000,
            "maximum_transport_lag_ms": 100,
            "method_id": "extrema",
            "evidence_sha256": HASH,
        }
        | changes
    )


def empty_prior():
    return ObservationReplaySnapshot(batches=(), sequence_heads=(), retained_sequences=())


def candidate(value, reg, schema, prior=None, mono=100):
    return _classify_observation_batch(
        batch_json=canonical_json(value),
        registration=reg.observation,
        prior=empty_prior() if prior is None else prior,
        received_at=STAMP,
        received_monotonic_ms=mono,
        schema_bytes=schema,
        cancel_event=Event(),
    )


def retained(entry):
    value = json.loads(entry.original_batch_json)
    first = entry.first_ingestion_candidate
    new_ids = {ident for delta in first.proposed_sequence_deltas for ident in delta.observation_ids}
    return ObservationReplaySnapshot(
        batches=(
            PriorObservationBatch(
                batch_id=value["batch_id"],
                canonical_sha256=digest(entry.original_batch_json),
                receipt_id=entry.receipt_id,
                first_received_at=entry.first_receive.received_at,
                first_received_monotonic_ms=entry.first_receive.received_monotonic_ms,
                receive_clock_id=entry.first_receive.receive_clock_id,
            ),
        ),
        sequence_heads=tuple(
            ObservationSequenceHead(
                source_id=delta.source_id,
                source_incarnation=delta.source_incarnation,
                last_sequence=delta.proposed_last_sequence,
            )
            for delta in first.proposed_sequence_deltas
        ),
        retained_sequences=tuple(
            RetainedObservationSequence(
                source_id=item["source_id"],
                source_incarnation=item["source_incarnation"],
                sequence=item["sequence"],
                canonical_sha256=digest(canonical_json(item)),
                observation_id=item["observation_id"],
                originating_batch_id=value["batch_id"],
            )
            for item in value["observations"]
            if item["observation_id"] in new_ids
        ),
    )


def arguments(schema, *, value=None, declared=None, reg=None, clocks=None, prior=None, mono=100):
    declared = declaration() if declared is None else declared
    value = batch() if value is None else value
    reg = registration(declared) if reg is None else reg
    result = candidate(value, reg, schema, prior=prior, mono=mono)
    raw = canonical_json(value)
    current = coverage.CoverageIngestionInput(
        original_batch_json=raw,
        receipt_id=value["batch_id"] + "-receipt",
        first_receive=result.received_time_pins,
        first_ingestion_candidate=result,
    )
    referenced = {
        item["bound_method_id"]
        for item in declared["metric_slots"]
        if item["slot_id"] in {key.signal_slot for key in reg.recovery.metric_keys}
    }
    referenced |= {item["bound_method_id"] for item in declared["pressure_conditions"]}
    qualification = coverage.CoverageQualification(
        declaration_json=canonical_json(declared),
        qualification_receipt_id="qualified",
        qualification_receipt_sha256=HASH,
        method_receipts=tuple(
            coverage.CoverageMethodReceipt(
                method_id=ident,
                receipt_id=ident + "-receipt",
                receipt_sha256=HASH,
            )
            for ident in sorted(referenced)
        ),
    )
    return {
        "batch_json": raw,
        "registration": reg,
        "observation_candidate": result,
        "correlations": (correlation(),) if clocks is None else clocks,
        "qualification": qualification,
        "received_pins": coverage.CoverageReceiveCustody(current=current, retained=()),
        "schema_bytes": schema,
        "cancel_event": Event(),
    }


def classify(args, **changes):
    return coverage._classify_recovery_coverage(**(args | changes))


def custody(args, **changes):
    return dataclasses.replace(args["received_pins"], **changes)


def test_new_candidate_exact_extrema_and_detached_unqualified_output(schema_bytes):
    args = arguments(schema_bytes)
    result = classify(args)
    (interval,) = result.intervals
    assert (interval.covered_start_ms, interval.covered_end_ms) == (0, 80)
    assert (interval.max_usage, interval.min_available, interval.effective_limit) == (40, None, 100)
    assert (interval.ingestion_receipt_id, interval.first_received_monotonic_ms) == (
        "batch-receipt",
        100,
    )
    assert interval.key == args["registration"].recovery.metric_keys[0]
    assert interval.key is not args["registration"].recovery.metric_keys[0]
    assert not result.qualified_for_runtime and result.condition_intervals == ()
    assert classify(args) == result
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.input_fingerprint = HASH


def mixed_history(schema):
    first = arguments(schema, value=batch(batch_id="A"))
    original = first["received_pins"].current
    original_prior = retained(original)
    value = batch(
        observation(),
        observation("obs-2", 2),
        batch_id="B",
        metric_proofs=[proof(), proof("obs-2", source_start_ms=100, source_end_ms=180)],
    )
    mixed = arguments(schema, value=value, prior=original_prior, mono=200)
    mixed["received_pins"] = custody(mixed, retained=(original,))
    new_entry = mixed["received_pins"].current
    new_prior = retained(new_entry)
    combined = ObservationReplaySnapshot(
        batches=original_prior.batches + new_prior.batches,
        sequence_heads=new_prior.sequence_heads,
        retained_sequences=original_prior.retained_sequences + new_prior.retained_sequences,
    )
    replay = mixed | {
        "observation_candidate": candidate(value, mixed["registration"], schema, combined, 500)
    }
    return first, mixed, replay, combined


@pytest.mark.parametrize("prune", (False, True))
def test_mixed_then_exact_replay_keeps_each_original_receipt_and_age(schema_bytes, prune):
    first, mixed, replay, prior = mixed_history(schema_bytes)
    if prune:
        prior = dataclasses.replace(prior, retained_sequences=())
        replay["observation_candidate"] = candidate(
            json.loads(replay["batch_json"]), replay["registration"], schema_bytes, prior, 900
        )
    for args in (mixed, replay):
        result = classify(args)
        assert [
            (item.ingestion_receipt_id, item.first_received_monotonic_ms, item.covered_end_ms)
            for item in result.intervals
        ] == [("A-receipt", 100, 80), ("B-receipt", 200, 180)]
    assert classify(first).intervals[0].first_received_monotonic_ms == 100
    assert replay["observation_candidate"].replay_receipts[0].originating_batch_id == "B"


@pytest.mark.parametrize("multiple", (False, True))
def test_rewrapped_missing_current_validates_real_originals_without_coverage(
    schema_bytes, multiple
):
    first, mixed, _, prior = mixed_history(schema_bytes)
    original = first["received_pins"].current
    value = json.loads(mixed["batch_json"] if multiple else first["batch_json"])
    value["batch_id"] = "rewrapped"
    args = mixed if multiple else first
    actual_prior = prior if multiple else retained(original)
    args = args | {
        "batch_json": canonical_json(value),
        "observation_candidate": candidate(
            value, args["registration"], schema_bytes, actual_prior, 999
        ),
        "received_pins": coverage.CoverageReceiveCustody(
            current=None,
            retained=(original, mixed["received_pins"].current) if multiple else (original,),
        ),
    }
    result = classify(args)
    assert result.intervals == result.condition_intervals == ()
    assert len(result.input_fingerprint) == 64


def test_missing_first_or_original_is_whole_result_gap(schema_bytes):
    _, mixed, replay, _ = mixed_history(schema_bytes)
    assert classify(mixed, received_pins=custody(mixed, retained=())).intervals == ()
    missing = dataclasses.replace(replay["received_pins"].current, first_ingestion_candidate=None)
    assert (
        classify(
            replay, received_pins=coverage.CoverageReceiveCustody(current=missing, retained=())
        ).intervals
        == ()
    )
    # Missing current can validate B's original mixed first result without treating
    # the current batch-level replay B as a first-observation-origin assertion.
    assert (
        classify(
            replay,
            received_pins=coverage.CoverageReceiveCustody(
                current=None, retained=(replay["received_pins"].current,)
            ),
        ).intervals
        == ()
    )


def test_duplicate_extraneous_and_rewrapped_fake_receipt_refuse(schema_bytes):
    args = arguments(schema_bytes)
    current = args["received_pins"].current
    with pytest.raises(ValueError, match="^resource_coverage_duplicate$"):
        classify(args, received_pins=custody(args, retained=(current,)))
    foreign = arguments(schema_bytes, value=batch(batch_id="foreign"))["received_pins"].current
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(args, received_pins=custody(args, retained=(foreign,)))
    value = batch(batch_id="rewrapped")
    replay = candidate(value, args["registration"], schema_bytes, retained(current))
    fake = dataclasses.replace(
        current, original_batch_json=canonical_json(value), first_ingestion_candidate=None
    )
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(
            args,
            batch_json=canonical_json(value),
            observation_candidate=replay,
            received_pins=custody(args, current=fake),
        )


@pytest.mark.parametrize("field,value", (("max_usage", 39), ("evidence_sha256", "b" * 64)))
def test_changed_old_proof_refuses_before_missing_custody_gap(schema_bytes, field, value):
    first, mixed, _, prior = mixed_history(schema_bytes)
    changed = json.loads(mixed["batch_json"])
    changed["batch_id"] = "changed"
    changed["metric_coverage"][0][field] = value
    result = candidate(changed, mixed["registration"], schema_bytes, prior)
    args = mixed | {
        "batch_json": canonical_json(changed),
        "observation_candidate": result,
        "received_pins": coverage.CoverageReceiveCustody(
            current=None, retained=(first["received_pins"].current, mixed["received_pins"].current)
        ),
    }
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(args)


def test_fallback_batch_receipt_cannot_supply_older_observations_lag_clock(schema_bytes):
    _, _, replay, _ = mixed_history(schema_bytes)
    current = dataclasses.replace(replay["received_pins"].current, first_ingestion_candidate=None)
    # B/200 minus obs1 endpoint80 exceeds lag100; it is not obs1's original clock.
    result = classify(
        replay, received_pins=coverage.CoverageReceiveCustody(current=current, retained=())
    )
    assert result.intervals == result.condition_intervals == ()


@pytest.mark.parametrize(
    "mutation",
    (
        "disposition",
        "reason",
        "prior",
        "qualification",
        "missing",
        "duplicate",
        "source",
        "head",
        "order",
    ),
)
def test_invalid_first_candidate_partitions_refuse(schema_bytes, mutation):
    value = batch(observation(), observation("obs-2", 2), metric_proofs=[proof(), proof("obs-2")])
    args = arguments(schema_bytes, value=value)
    first = args["observation_candidate"]
    delta = first.proposed_sequence_deltas[0]
    changes = {
        "disposition": {"disposition": "unknown", "reason_codes": ("missing_observation",)},
        "reason": {"reason_codes": ("missing_observation",)},
        "prior": {"prior_receipt_id": "other"},
        "missing": {
            "proposed_sequence_deltas": (
                dataclasses.replace(delta, observation_ids=("obs-1",), proposed_last_sequence=1),
            )
        },
        "duplicate": {"proposed_sequence_deltas": (delta, delta)},
        "source": {"proposed_sequence_deltas": (dataclasses.replace(delta, source_id="other"),)},
        "head": {
            "proposed_sequence_deltas": (dataclasses.replace(delta, expected_last_sequence=1),)
        },
        "order": {
            "proposed_sequence_deltas": (
                dataclasses.replace(delta, observation_ids=("obs-2", "obs-1")),
            )
        },
    }
    if mutation == "qualification":
        first = dataclasses.replace(first)
        object.__setattr__(first, "qualified_for_runtime", True)
    else:
        first = dataclasses.replace(first, **changes[mutation])
    current = dataclasses.replace(args["received_pins"].current, first_ingestion_candidate=first)
    with pytest.raises(ValueError, match="^resource_coverage_"):
        classify(args, received_pins=custody(args, current=current))


@pytest.mark.parametrize(
    "field,value",
    (
        ("received_monotonic_ms", 101),
        ("receive_clock_id", "other"),
        ("received_at", "2026-01-01T00:00:00.200000Z"),
    ),
)
def test_every_original_receive_pin_is_joined_before_gap(schema_bytes, field, value):
    _, mixed, _, _ = mixed_history(schema_bytes)
    original = mixed["received_pins"].retained[0]
    changed = dataclasses.replace(
        original,
        first_receive=dataclasses.replace(original.first_receive, **{field: value}),
        first_ingestion_candidate=None,
    )
    with pytest.raises(ValueError, match="^resource_coverage_clock$"):
        classify(mixed, received_pins=custody(mixed, retained=(changed,)))


def reference_projection(value):
    if dataclasses.is_dataclass(value):
        return {
            item.name: reference_projection(getattr(value, item.name))
            for item in dataclasses.fields(value)
        }
    if type(value) is bytes:
        return {"json": json.loads(value), "sha256": digest(value)}
    if type(value) is tuple:
        return [reference_projection(item) for item in value]
    return value


def reference_fingerprint(args):
    values = {
        name: reference_projection(args[name])
        for name in (
            "batch_json",
            "registration",
            "observation_candidate",
            "correlations",
            "qualification",
            "received_pins",
        )
    }
    values["schema_sha256"] = digest(args["schema_bytes"])
    return digest(
        canonical_json({"kind": "resource-coverage-candidate-v1", "version": 1, "value": values})
    )


@pytest.mark.parametrize(
    "case", ("new", "mixed", "replay", "missing_current", "missing_first", "unknown")
)
def test_fingerprint_independently_projects_every_field_and_null(schema_bytes, case):
    first, mixed, replay, _ = mixed_history(schema_bytes)
    args = {"new": first, "mixed": mixed, "replay": replay}.get(case, first)
    if case == "missing_current":
        args = args | {"received_pins": custody(args, current=None)}
    elif case == "missing_first":
        args = args | {
            "received_pins": custody(
                args,
                current=dataclasses.replace(
                    args["received_pins"].current, first_ingestion_candidate=None
                ),
            )
        }
    elif case == "unknown":
        value = batch(observation(usage=None), metric_proofs=[])
        args = arguments(schema_bytes, value=value, clocks=())
        args["received_pins"] = coverage.CoverageReceiveCustody(current=None, retained=())
    assert classify(args).input_fingerprint == reference_fingerprint(args)


@pytest.mark.parametrize(
    "field",
    ("runtime_binding_id", "policy_sha256", "profile_id", "profile_sha256", "registration_sha256"),
)
def test_full_registration_fields_change_fingerprint(schema_bytes, field):
    args = arguments(schema_bytes)
    changed = dataclasses.replace(
        args["registration"].recovery,
        **{field: "b" * 64 if field.endswith("sha256") else "different"},
    )
    modified = args | {"registration": dataclasses.replace(args["registration"], recovery=changed)}
    assert classify(modified).input_fingerprint == reference_fingerprint(modified)
    assert classify(modified).input_fingerprint != classify(args).input_fingerprint


def test_candidate_fingerprint_and_current_receipt_are_in_full_projection(schema_bytes):
    args = arguments(schema_bytes)
    first = dataclasses.replace(args["observation_candidate"], input_fingerprint="b" * 64)
    current = dataclasses.replace(
        args["received_pins"].current, first_ingestion_candidate=first, receipt_id="different"
    )
    changed = args | {
        "observation_candidate": first,
        "received_pins": custody(args, current=current),
    }
    assert classify(changed).input_fingerprint == reference_fingerprint(changed)
    assert classify(changed).input_fingerprint != classify(args).input_fingerprint


@pytest.mark.parametrize(
    "field,value",
    (
        ("offset_lower_ms", -1),
        ("offset_upper_ms", 1),
        ("maximum_transport_lag_ms", 19),
        ("method_id", "wrong"),
        ("receive_clock_id", "wrong"),
        ("source_id", "wrong"),
    ),
)
def test_clock_contradictions_are_not_hidden_by_missing_current(schema_bytes, field, value):
    args = arguments(schema_bytes)
    # Unknown original receipt cannot authorize a lag clock; coordinate, method,
    # and identity contradictions are still checkable without one.
    if field == "maximum_transport_lag_ms":
        value = 101
    elif field == "offset_upper_ms":
        value = 21
    with pytest.raises(ValueError, match="^resource_coverage_"):
        classify(
            args,
            received_pins=custody(args, current=None),
            correlations=(correlation(**{field: value}),),
        )


@pytest.mark.parametrize(
    "lower,upper,first,lag,error,expected",
    (
        (0, 0, 100, 20, 0, (0, 80)),
        (0, 20, 100, 20, 10, (20, 80)),
        (-10, 10, 100, 30, 10, (10, 70)),
    ),
)
def test_signed_clock_and_error_lag_equalities(
    schema_bytes, lower, upper, first, lag, error, expected
):
    declared = declaration()
    declared["bound_methods"][0].update(maximum_clock_error_ms=error, maximum_transport_lag_ms=lag)
    start = 10 if lower < 0 else 0
    args = arguments(
        schema_bytes,
        declared=declared,
        value=batch(metric_proofs=[proof(source_start_ms=start)]),
        mono=first,
        clocks=(
            correlation(offset_lower_ms=lower, offset_upper_ms=upper, maximum_transport_lag_ms=lag),
        ),
    )
    interval = classify(args).intervals[0]
    assert (interval.covered_start_ms, interval.covered_end_ms) == (
        (20, 70) if lower < 0 else expected
    )


@pytest.mark.parametrize(
    "clocks,mono",
    (
        ((correlation(offset_upper_ms=21),), 100),
        ((correlation(maximum_transport_lag_ms=19),), 100),
        ((correlation(maximum_transport_lag_ms=101),), 100),
        ((correlation(),), 79),
        ((correlation(valid_from_ms=80),), 100),
        ((correlation(offset_lower_ms=-1),), 100),
    ),
)
def test_clock_one_unit_excess_empty_negative_and_overflow_refuse(schema_bytes, clocks, mono):
    args = arguments(schema_bytes, clocks=clocks, mono=mono)
    with pytest.raises(ValueError, match="^resource_coverage_(clock|overflow)$"):
        classify(args)


def test_timestamp_overflow_is_rejected_before_clipping(schema_bytes):
    declared = declaration()
    declared["bound_methods"][0].update(maximum_clock_error_ms=MAX, maximum_transport_lag_ms=MAX)
    args = arguments(
        schema_bytes,
        declared=declared,
        clocks=(
            correlation(
                offset_lower_ms=MAX,
                offset_upper_ms=MAX,
                valid_until_ms=MAX,
                maximum_transport_lag_ms=MAX,
            ),
        ),
    )
    with pytest.raises(ValueError, match="^resource_coverage_overflow$"):
        classify(args)


def test_maximum_safe_timestamp_is_accepted_at_zero_lag(schema_bytes):
    declared = declaration()
    declared["bound_methods"][0]["maximum_transport_lag_ms"] = 0
    value = batch(metric_proofs=[proof(source_start_ms=MAX - 80, source_end_ms=MAX)])
    args = arguments(
        schema_bytes,
        declared=declared,
        value=value,
        mono=MAX,
        clocks=(
            correlation(valid_from_ms=MAX - 100, valid_until_ms=MAX, maximum_transport_lag_ms=0),
        ),
    )
    interval = classify(args).intervals[0]
    assert (
        interval.covered_start_ms,
        interval.covered_end_ms,
        interval.first_received_monotonic_ms,
    ) == (MAX - 80, MAX, MAX)


def test_twice_maximum_clock_error_is_exact_comparison_not_timestamp(schema_bytes):
    declared = declaration()
    declared["bound_methods"][0]["maximum_clock_error_ms"] = MAX
    assert classify(arguments(schema_bytes, declared=declared)).intervals


@pytest.mark.parametrize(
    "field,value",
    (
        ("offset_lower_ms", True),
        ("offset_upper_ms", 0.0),
        ("valid_from_ms", -1),
        ("valid_until_ms", MAX + 1),
        ("maximum_transport_lag_ms", False),
    ),
)
def test_exact_integer_clock_fields(schema_bytes, field, value):
    with pytest.raises(ValueError, match="^resource_coverage_shape$"):
        classify(arguments(schema_bytes), correlations=(correlation(**{field: value}),))


def growth_arguments(schema, *, available=False, **proof_changes):
    declared = declaration()
    declared["bound_methods"] = [method("growth", "qualified_growth_bound")]
    declared["metric_slots"][0]["bound_method_id"] = "growth"
    changes = {"method_id": "growth", "max_usage": 25, "initial_value": 10, "terminal_value": 15}
    key, item = metric_key(), observation()
    if available:
        declared["metric_slots"][0].update(
            scope="volume", metric="storage_bytes", coverage_role="all_bound_volumes"
        )
        key = metric_key(
            scope="volume",
            scope_uid="volume",
            metric="storage_bytes",
            source_kind="trusted_node_adapter",
        )
        item = observation(
            scope="volume",
            scope_uid="volume",
            metric="storage_bytes",
            source_kind="trusted_node_adapter",
        )
        changes.update(max_usage=None, min_available=60, initial_value=80, terminal_value=70)
    reg = registration(declared, keys=(key,))
    return arguments(
        schema,
        declared=declared,
        reg=reg,
        value=batch(item, metric_proofs=[proof(**(changes | proof_changes))]),
        clocks=(correlation(method_id="growth"),),
    )


@pytest.mark.parametrize("claim,valid", ((20, False), (21, True), (25, True)))
def test_growth_recomputes_ceiling_and_preserves_stronger_usage_bound(schema_bytes, claim, valid):
    args = growth_arguments(schema_bytes, max_usage=claim)
    if valid:
        assert classify(args).intervals[0].max_usage == claim
    else:
        with pytest.raises(ValueError, match="^resource_coverage_schema$"):
            classify(args)


@pytest.mark.parametrize("claim,valid", ((70, False), (69, True), (60, True)))
def test_available_growth_retains_conservative_lower_bound(schema_bytes, claim, valid):
    args = growth_arguments(schema_bytes, available=True, min_available=claim)
    if valid:
        assert classify(args).intervals[0].min_available == claim
    else:
        with pytest.raises(ValueError, match="^resource_coverage_schema$"):
            classify(args)


def test_negative_growth_capacity_is_contradiction_not_clamped_gap(schema_bytes):
    args = growth_arguments(schema_bytes, available=True, initial_value=5, min_available=0)
    with pytest.raises(ValueError, match="^resource_coverage_schema$"):
        classify(args, received_pins=custody(args, current=None))


@pytest.mark.parametrize(
    "field,value",
    (
        ("initial_value", 41),
        ("terminal_value", 41),
        ("max_usage", None),
        ("min_available", 50),
        ("effective_limit", 101),
    ),
)
def test_extrema_nullability_effective_limit_and_endpoints(schema_bytes, field, value):
    args = arguments(schema_bytes, value=batch(metric_proofs=[proof(**{field: value})]))
    with pytest.raises(ValueError, match="^resource_coverage_"):
        classify(args)


def test_extrema_is_already_conservative_no_double_measurement_error(schema_bytes):
    declared = declaration()
    declared["bound_methods"][0]["measurement_error"] = 99
    result = classify(arguments(schema_bytes, declared=declared))
    assert result.intervals[0].max_usage == 40


def test_incomplete_metric_proof_is_preserved_without_claiming_complete(schema_bytes):
    result = classify(
        arguments(schema_bytes, value=batch(metric_proofs=[proof(coverage_complete=False)]))
    )
    assert result.intervals[0].complete is False


def condition_arguments(
    schema, *, status="clear", complete=True, initial=3, terminal=3, keys=None, condition_keys=None
):
    declared = declaration()
    declared["bound_methods"].append(method("history", "complete_condition_history"))
    declared["pressure_conditions"] = [
        {
            "condition_id": "pressure",
            "scope": "container",
            "coverage_role": "bound_container",
            "semantics_sha256": HASH,
            "bound_method_id": "history",
        }
    ]
    condition_key = coverage.RecoveryConditionKey(
        condition_id="pressure",
        source_id="source",
        source_incarnation="incarnation",
        source_kind="trusted_runtime_guard",
        scope="container",
        scope_uid="container",
        semantics_sha256=HASH,
    )
    condition_keys = (condition_key,) if condition_keys is None else condition_keys
    reg = registration(declared, keys=keys, conditions=condition_keys)
    cp = {
        name: value
        for name, value in proof().items()
        if name
        not in {"max_usage", "min_available", "effective_limit", "initial_value", "terminal_value"}
    }
    cp.update(
        condition_id="pressure",
        method_id="history",
        clock_correlation_id="history-clock",
        status=status,
        coverage_complete=complete,
        initial_counter=initial,
        terminal_counter=terminal,
    )
    return arguments(
        schema,
        declared=declared,
        reg=reg,
        value=batch(condition_proofs=[cp]),
        clocks=(correlation(), correlation(correlation_id="history-clock", method_id="history")),
    )


@pytest.mark.parametrize(
    "status,complete,initial,terminal,valid",
    (
        ("clear", True, 3, 3, True),
        ("clear", False, 3, 3, False),
        ("clear", True, None, 3, False),
        ("clear", True, 3, None, False),
        ("clear", True, 3, 4, False),
        ("clear", True, 4, 3, False),
        ("present", True, 3, 3, True),
        ("unknown", False, None, None, True),
    ),
)
def test_condition_history_never_turns_persistent_or_incomplete_into_clear(
    schema_bytes, status, complete, initial, terminal, valid
):
    args = condition_arguments(
        schema_bytes, status=status, complete=complete, initial=initial, terminal=terminal
    )
    if valid:
        assert classify(args).condition_intervals[0].status == status
    else:
        with pytest.raises(ValueError, match="^resource_coverage_"):
            classify(args, received_pins=custody(args, current=None))


def test_method_receipts_cover_registered_methods_even_with_no_proofs(schema_bytes):
    args = condition_arguments(schema_bytes)
    declared = json.loads(args["qualification"].declaration_json)
    args = arguments(
        schema_bytes,
        declared=declared,
        reg=args["registration"],
        value=batch(metric_proofs=[]),
        clocks=(),
    )
    assert classify(args).intervals == classify(args).condition_intervals == ()
    shortened = dataclasses.replace(
        args["qualification"], method_receipts=args["qualification"].method_receipts[:1]
    )
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(args, qualification=shortened)


def test_recovery_key_set_must_cover_allowed_metrics_not_only_required_subset(schema_bytes):
    args = arguments(schema_bytes)
    original = args["registration"].observation
    source = dataclasses.replace(
        original.registered_sources[0], allowed_metrics=("memory_bytes", "control_latency_ms")
    )
    changed = dataclasses.replace(
        args["registration"],
        observation=dataclasses.replace(original, registered_sources=(source,)),
    )
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(args, registration=changed)


def test_unreferenced_signed_slots_methods_remain_validated_and_fingerprinted(schema_bytes):
    args = arguments(schema_bytes)
    declared = declaration()
    declared["bound_methods"].append(method("unused"))
    declared["metric_slots"].append(
        declared["metric_slots"][0] | {"slot_id": "unused-slot", "bound_method_id": "unused"}
    )
    changed = arguments(schema_bytes, declared=declared)
    assert len(changed["qualification"].method_receipts) == 1
    assert classify(changed).intervals == classify(args).intervals
    assert classify(changed).input_fingerprint != classify(args).input_fingerprint
    bad = dataclasses.replace(
        changed["qualification"],
        method_receipts=changed["qualification"].method_receipts
        + (
            coverage.CoverageMethodReceipt(
                method_id="unused", receipt_id="unused-receipt", receipt_sha256=HASH
            ),
        ),
    )
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(changed, qualification=bad)


@pytest.mark.parametrize("kind", ("cpu_growth", "metric_history", "advisory"))
def test_valid_unsupported_qualification_is_whole_result_gap(schema_bytes, kind):
    declared = declaration()
    key, item, metric_proof = metric_key(), observation(), proof()
    if kind == "cpu_growth":
        declared["bound_methods"] = [method("extrema", "qualified_growth_bound")]
        declared["metric_slots"][0].update(metric="cpu_throttled_basis_points", unit="basis_points")
        key = metric_key(metric="cpu_throttled_basis_points", unit="basis_points")
        item = observation(
            metric="cpu_throttled_basis_points",
            unit="basis_points",
            usage=1000,
            limit=None,
            available=None,
        )
        metric_proof = proof(max_usage=1000, effective_limit=None, initial_value=900)
    elif kind == "metric_history":
        declared["bound_methods"] = [method("extrema", "complete_condition_history")]
    else:
        key = metric_key(source_kind="workspace_advisory")
        item = observation(source_kind="workspace_advisory")
    reg = registration(declared, keys=(key,))
    if kind == "advisory":
        reg = dataclasses.replace(
            reg, observation=dataclasses.replace(reg.observation, required_keys=())
        )
    args = arguments(
        schema_bytes, declared=declared, reg=reg, value=batch(item, metric_proofs=[metric_proof])
    )
    result = classify(args)
    assert result.intervals == result.condition_intervals == ()
    assert result.input_fingerprint == reference_fingerprint(args)
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(args, qualification=dataclasses.replace(args["qualification"], method_receipts=()))


@pytest.mark.parametrize(
    "scope,role", (("ancestor", "all_effective_ancestors"), ("volume", "all_bound_volumes"))
)
def test_condition_expansion_cannot_omit_registered_scope_uid(schema_bytes, scope, role):
    args = condition_arguments(schema_bytes)
    declared = json.loads(args["qualification"].declaration_json)
    metric = "storage_bytes" if scope == "volume" else "memory_bytes"
    declared["metric_slots"][0].update(scope=scope, coverage_role=role, metric=metric)
    declared["pressure_conditions"][0].update(scope=scope, coverage_role=role)
    keys = tuple(
        metric_key(scope=scope, scope_uid=uid, metric=metric, source_kind="trusted_node_adapter")
        for uid in ("first", "second")
    )
    condition_key = dataclasses.replace(
        args["registration"].recovery.condition_keys[0],
        scope=scope,
        scope_uid="first",
        source_kind="trusted_node_adapter",
    )
    reg = registration(declared, keys=keys, conditions=(condition_key,))
    item = observation(
        scope=scope, scope_uid="first", metric=metric, source_kind="trusted_node_adapter"
    )
    prepared = arguments(
        schema_bytes, declared=declared, reg=reg, value=batch(item, metric_proofs=[]), clocks=()
    )
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(prepared)


@pytest.mark.parametrize("both", (False, True))
def test_multiple_sources_one_uid_do_not_invent_extra_condition_assignment(schema_bytes, both):
    args = condition_arguments(schema_bytes)
    declared = json.loads(args["qualification"].declaration_json)
    keys = (metric_key(), metric_key(source_id="other"))
    original = args["registration"].recovery.condition_keys[0]
    conditions = (
        (original, dataclasses.replace(original, source_id="other")) if both else (original,)
    )
    reg = registration(declared, keys=keys, conditions=conditions)
    changed = arguments(
        schema_bytes,
        declared=declared,
        reg=reg,
        value=json.loads(args["batch_json"]),
        clocks=args["correlations"],
    )
    result = classify(changed)
    assert len(result.condition_intervals) == 1
    assert len(changed["registration"].recovery.condition_keys) == (2 if both else 1)
    assert result.input_fingerprint == reference_fingerprint(changed)


def test_key_projection_is_named_field_order_independent_and_exact(schema_bytes):
    key = metric_key()
    reversed_fields = dict(reversed(list(dataclasses.asdict(key).items())))
    assert coverage._key_order(key) == canonical_json(reversed_fields)
    assert coverage._key_projection(key) == reversed_fields
    with pytest.raises(ValueError, match="^resource_coverage_shape$"):
        coverage._key_projection(reversed_fields)


@pytest.mark.parametrize("helper", (coverage._key_projection, coverage._key_order))
def test_key_helpers_reject_foreign_metaclass_without_equality_callback(helper):
    calls = []

    class ForeignMeta(type):
        def __eq__(cls, other):
            calls.append("equality")
            return False

    class ForeignKey(metaclass=ForeignMeta):
        pass

    with pytest.raises(ValueError, match="^resource_coverage_shape$"):
        helper(ForeignKey())
    assert calls == [], f"Foreign metaclass equality ran {len(calls)} times"


def test_output_numeric_sequence_order_is_independent_of_proof_order(schema_bytes):
    value = batch(
        observation("two", 2), observation("ten", 10), metric_proofs=[proof("ten"), proof("two")]
    )
    result = classify(arguments(schema_bytes, value=value))
    assert [json.loads(item.observation_json)["sequence"] for item in result.intervals] == [2, 10]


def test_input_tuple_order_is_fingerprinted_without_rewriting_output(schema_bytes):
    args = condition_arguments(schema_bytes)
    changed = args | {
        "correlations": tuple(reversed(args["correlations"])),
        "qualification": dataclasses.replace(
            args["qualification"],
            method_receipts=tuple(reversed(args["qualification"].method_receipts)),
        ),
    }
    assert classify(changed).intervals == classify(args).intervals
    assert classify(changed).condition_intervals == classify(args).condition_intervals
    assert classify(changed).input_fingerprint == reference_fingerprint(changed)
    assert classify(changed).input_fingerprint != classify(args).input_fingerprint


@pytest.mark.parametrize("collection", ("metric_keys", "condition_keys"))
def test_duplicate_registration_keys_refuse(schema_bytes, collection):
    args = condition_arguments(schema_bytes)
    reg = args["registration"]
    keys = getattr(reg.recovery, collection)
    changed = dataclasses.replace(reg.recovery, **{collection: keys + keys})
    with pytest.raises(ValueError, match="^resource_coverage_duplicate$"):
        classify(args, registration=dataclasses.replace(reg, recovery=changed))


def test_registration_keys_require_canonical_order(schema_bytes):
    declared = declaration()
    reg = registration(declared, keys=(metric_key(source_id="z"), metric_key(source_id="a")))
    item = observation(source_id="a")
    args = arguments(
        schema_bytes,
        declared=declared,
        reg=reg,
        value=batch(item),
        clocks=(correlation(source_id="a"),),
    )
    reversed_reg = dataclasses.replace(
        reg.recovery, metric_keys=tuple(reversed(reg.recovery.metric_keys))
    )
    with pytest.raises(ValueError, match="^resource_coverage_shape$"):
        classify(args, registration=dataclasses.replace(reg, recovery=reversed_reg))


@pytest.mark.parametrize(
    "payload,code",
    (
        (b"", "bytes"),
        (b"x" * (1024 * 1024), "json"),
        (b"x" * (1024 * 1024 + 1), "bytes"),
        (b'{"x":1,"x":2}', "json"),
        (b"\xff", "json"),
    ),
)
def test_exact_envelope_byte_boundary_and_strict_json(schema_bytes, payload, code):
    with pytest.raises(ValueError, match="^resource_coverage_" + code + "$"):
        classify(arguments(schema_bytes), batch_json=payload)


def test_repeated_canonical_bytes_count_each_occurrence_at_real_aggregate_limit(schema_bytes):
    raw = canonical_json({"x": "a" * (1024 * 1024 - 8)})
    assert len(raw) == 1024 * 1024
    ctx = coverage._Inputs(schema_bytes, Event())
    for _ in range(4):
        ctx.doc(raw)
    assert ctx.total == 4 * 1024 * 1024
    with pytest.raises(ValueError, match="^resource_coverage_bytes$"):
        ctx.doc(b"{}")


@pytest.mark.parametrize(
    "field",
    (
        "correlations",
        "retained",
        "metric_keys",
        "candidate_bytes",
        "candidate_receipts",
        "candidate_deltas",
    ),
)
def test_cardinality_limits_precede_traversal(schema_bytes, field):
    args = arguments(schema_bytes)
    if field == "correlations":
        args["correlations"] = (None,) * 257
    elif field == "retained":
        args["received_pins"] = custody(args, retained=(None,) * 65)
    elif field == "metric_keys":
        reg = args["registration"]
        args["registration"] = dataclasses.replace(
            reg, recovery=dataclasses.replace(reg.recovery, metric_keys=(None,) * 65)
        )
    else:
        name = {
            "candidate_bytes": "validated_observation_bytes",
            "candidate_receipts": "replay_receipts",
            "candidate_deltas": "proposed_sequence_deltas",
        }[field]
        args["observation_candidate"] = dataclasses.replace(
            args["observation_candidate"], **{name: (None,) * 65}
        )
    with pytest.raises(ValueError, match="^resource_coverage_shape$"):
        classify(args)


@pytest.mark.parametrize(
    "field",
    (
        "registration",
        "observation_candidate",
        "qualification",
        "received_pins",
        "correlations",
        "cancel_event",
    ),
)
def test_exact_private_input_types_refuse_mappings_and_iterables(schema_bytes, field):
    args = arguments(schema_bytes)
    args[field] = {}
    with pytest.raises(ValueError, match="^resource_coverage_shape$"):
        classify(args)


def test_schema_identity_noncanonical_bytes_and_unknown_fields_refuse(schema_bytes):
    args = arguments(schema_bytes)
    with pytest.raises(ValueError, match="^resource_coverage_schema$"):
        classify(args, schema_bytes=schema_bytes + b" ")
    with pytest.raises(ValueError, match="^resource_coverage_canonical$"):
        classify(args, batch_json=args["batch_json"] + b"\n")
    value = json.loads(args["batch_json"]) | {"unknown": 1}
    with pytest.raises(ValueError, match="^resource_coverage_schema$"):
        classify(args, batch_json=canonical_json(value))


def test_unused_correlation_and_unknown_qualification_reference_refuse_before_gap(schema_bytes):
    args = arguments(schema_bytes)
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(
            args,
            received_pins=custody(args, current=None),
            correlations=args["correlations"] + (correlation(correlation_id="unused"),),
        )
    declared = declaration()
    declared["bound_methods"][0]["evidence_ids"] = ["missing"]
    invalid = arguments(schema_bytes, declared=declared)
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(invalid, received_pins=custody(invalid, current=None))


@pytest.mark.parametrize("phase", ("entry", "parse", "projection", "return"))
def test_cancellation_propagates_including_missing_custody_paths(schema_bytes, monkeypatch, phase):
    args = arguments(schema_bytes)
    event = args["cancel_event"]
    args["received_pins"] = custody(args, current=None)
    if phase == "entry":
        event.set()
    elif phase == "parse":
        original = coverage._Inputs.doc

        def cancelling_doc(self, raw):
            result = original(self, raw)
            event.set()
            return result

        monkeypatch.setattr(coverage._Inputs, "doc", cancelling_doc)
    elif phase == "projection":
        original = coverage._Inputs.project

        def cancelling_project(self, value):
            event.set()
            return original(self, value)

        monkeypatch.setattr(coverage._Inputs, "project", cancelling_project)
    else:
        original = coverage.canonical_json

        def cancelling_json(value):
            result = original(value)
            if type(value) is dict and value.get("kind") == "resource-coverage-candidate-v1":
                event.set()
            return result

        monkeypatch.setattr(coverage, "canonical_json", cancelling_json)
    with pytest.raises(RuntimeError, match="^resource_coverage_cancelled$"):
        classify(args)


def test_no_instance_callback_is_used_for_cancellation(schema_bytes):
    args = arguments(schema_bytes)

    def unexpected():
        raise AssertionError("caller callback invoked")

    args["cancel_event"].is_set = unexpected
    with pytest.raises(ValueError, match="^resource_coverage_shape$"):
        classify(args)


def test_refusal_diagnostic_does_not_echo_input(schema_bytes):
    args = arguments(schema_bytes)
    bad = correlation(method_id="sensitive-caller-supplied-value")
    with pytest.raises(ValueError) as failure:
        classify(args, correlations=(bad,))
    assert str(failure.value) == "resource_coverage_identity"
    assert failure.value.__cause__ is None


def test_exact_correlation_count_boundary():
    clocks = tuple(correlation(correlation_id=f"clock-{index}") for index in range(256))
    assert len(coverage._correlations(clocks)) == 256
    with pytest.raises(ValueError, match="^resource_coverage_shape$"):
        coverage._correlations(clocks + (correlation(correlation_id="excess"),))


def test_sixty_four_original_entries_and_source_keys_are_accepted_as_empty_rewrap(schema_bytes):
    declared = declaration()
    keys = tuple(metric_key(source_id=f"source-{index:02}") for index in range(64))
    reg = registration(declared, keys=keys)
    entries, batches, heads, sequences, items, proofs, clocks = [], [], [], [], [], [], []
    for index in range(64):
        ident, source = f"obs-{index}", f"source-{index:02}"
        item = observation(ident, source_id=source)
        cp = proof(ident, clock_correlation_id=f"clock-{index}")
        value = batch(item, batch_id=f"original-{index}", metric_proofs=[cp])
        original = arguments(schema_bytes, declared=declared, reg=reg, value=value)[
            "received_pins"
        ].current
        snapshot = retained(original)
        entries.append(original)
        batches.extend(snapshot.batches)
        heads.extend(snapshot.sequence_heads)
        sequences.extend(snapshot.retained_sequences)
        items.append(item)
        proofs.append(cp)
        clocks.append(correlation(correlation_id=f"clock-{index}", source_id=source))
    prior = ObservationReplaySnapshot(
        batches=tuple(batches), sequence_heads=tuple(heads), retained_sequences=tuple(sequences)
    )
    value = batch(*items, batch_id="rewrapped", metric_proofs=proofs)
    args = arguments(
        schema_bytes, declared=declared, reg=reg, value=value, clocks=tuple(clocks), prior=prior
    )
    args["received_pins"] = coverage.CoverageReceiveCustody(current=None, retained=tuple(entries))
    result = classify(args)
    assert result.intervals == result.condition_intervals == ()
    assert result.input_fingerprint == reference_fingerprint(args)


def test_duplicate_source_sequence_is_refused_not_silently_deduplicated(schema_bytes):
    args = arguments(schema_bytes)
    value = batch(observation("one", 2), observation("two", 2), metric_proofs=[])
    with pytest.raises(ValueError, match="^resource_coverage_duplicate$"):
        classify(args, batch_json=canonical_json(value))


@pytest.mark.parametrize(
    "scope,metric,unit,usage,bounded",
    (
        ("ancestor", "memory_bytes", "bytes", True, True),
        ("node", "memory_bytes", "bytes", False, False),
        ("volume", "storage_bytes", "bytes", False, True),
        ("volume", "storage_inodes", "count", False, True),
        ("container", "pids", "count", False, True),
        ("container", "cpu_throttled_basis_points", "basis_points", True, False),
        ("container", "control_latency_ms", "milliseconds", True, False),
    ),
)
def test_metric_specific_units_nullability_and_finite_capacity(
    schema_bytes, scope, metric, unit, usage, bounded
):
    role = {
        "ancestor": "all_effective_ancestors",
        "node": "bound_node",
        "volume": "all_bound_volumes",
        "container": "bound_container",
    }[scope]
    kind = "trusted_runtime_guard" if scope == "container" else "trusted_node_adapter"
    declared = declaration()
    declared["metric_slots"][0].update(scope=scope, metric=metric, unit=unit, coverage_role=role)
    key = metric_key(scope=scope, scope_uid=scope, metric=metric, unit=unit, source_kind=kind)
    point = observation(scope=scope, scope_uid=scope, metric=metric, unit=unit, source_kind=kind)
    if metric in {"cpu_throttled_basis_points", "control_latency_ms"}:
        point.update(limit=None, available=None)
    elif scope == "node":
        point["available"] = 60  # Node availability is not limit minus usage.
    cp = proof(
        max_usage=40 if usage else None,
        min_available=None if usage else 50,
        effective_limit=100 if bounded else None,
    )
    args = arguments(
        schema_bytes,
        declared=declared,
        reg=registration(declared, keys=(key,)),
        value=batch(point, metric_proofs=[cp]),
    )
    interval = classify(args).intervals[0]
    assert (interval.max_usage, interval.min_available, interval.effective_limit) == (
        cp["max_usage"],
        cp["min_available"],
        cp["effective_limit"],
    )


@pytest.mark.parametrize("registered", (False, True))
def test_memory_volume_scope_refuses_even_before_qualification_gap(schema_bytes, registered):
    declared = declaration()
    slot = declared["metric_slots"][0] | {
        "slot_id": "invalid",
        "scope": "volume",
        "coverage_role": "all_bound_volumes",
    }
    if registered:
        declared["metric_slots"] = [slot]
        key = metric_key(
            signal_slot="invalid",
            scope="volume",
            scope_uid="volume",
            source_kind="trusted_node_adapter",
        )
        reg = registration(declared, keys=(key,))
        item = observation(scope="volume", scope_uid="volume", source_kind="trusted_node_adapter")
    else:
        declared["metric_slots"].append(slot)
        reg, item = registration(declared), observation()
    args = arguments(
        schema_bytes, declared=declared, reg=reg, value=batch(item, metric_proofs=[]), clocks=()
    )
    with pytest.raises(ValueError, match="^resource_coverage_identity$"):
        classify(args, received_pins=custody(args, current=None))
