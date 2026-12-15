"""Structural ingestion and replay correspondence, never current health proof."""

import copy
import dataclasses
import hashlib
import json
import traceback
from pathlib import Path
from threading import Event

import pytest

from ai_support import resource_observation_candidates as observations
from ai_support.contracts import canonical_json
from ai_support.resource_contract import load_resource_contract_schema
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
OBSERVED = "2026-01-01T00:00:00Z"
RECEIVED = "2026-01-01T00:00:00.500000Z"


@pytest.fixture(scope="module")
def schema_bytes():
    return load_resource_contract_schema()


def sample(**changes):
    return {
        "observation_id": "observation-1",
        "source_id": "source-1",
        "source_incarnation": "incarnation-1",
        "sequence": 1,
        "source_kind": "trusted_runtime_guard",
        "resource_binding_id": "binding-1",
        "scope": "container",
        "scope_uid": "container-1",
        "resource_generation": 1,
        "metric": "memory_bytes",
        "unit": "bytes",
        "observed_at": OBSERVED,
        "interval_ms": 1000,
        "completeness": "complete",
        "usage": 100,
        "limit": 1000,
        "available": 900,
    } | changes


def batch(*items, batch_id="batch-1"):
    return {
        "batch_id": batch_id,
        "observations": list(items) if items else [sample()],
        "metric_coverage": [],
        "condition_coverage": [],
    }


def source(**changes):
    return ObservationSource(
        **{
            "source_id": "source-1",
            "source_incarnation": "incarnation-1",
            "source_kind": "trusted_runtime_guard",
            "scope": "container",
            "scope_uid": "container-1",
            "allowed_metrics": ("memory_bytes", "cpu_throttled_basis_points"),
        }
        | changes
    )


def registration(**changes):
    return ObservationRegistration(
        **{
            "resource_binding_id": "binding-1",
            "resource_generation": 1,
            "receive_clock_id": "clock-1",
            "registered_sources": (source(),),
            "required_keys": (("container", "container-1", "memory_bytes"),),
            "max_age_ms_per_scope": (("container", 1000),),
            "max_clock_skew_ms": 100,
        }
        | changes
    )


def empty_prior():
    return ObservationReplaySnapshot(batches=(), sequence_heads=(), retained_sequences=())


def retained(
    value, *, receipt_id="receipt-1", at="2026-01-01T00:00:00.250000Z", mono=100, clock="clock-1"
):
    heads, entries = {}, []
    for item in value["observations"]:
        key = (item["source_id"], item["source_incarnation"])
        heads[key] = max(heads.get(key, 0), item["sequence"])
        entries.append(
            RetainedObservationSequence(
                source_id=key[0],
                source_incarnation=key[1],
                sequence=item["sequence"],
                canonical_sha256=hashlib.sha256(canonical_json(item)).hexdigest(),
                observation_id=item["observation_id"],
                originating_batch_id=value["batch_id"],
            )
        )
    return ObservationReplaySnapshot(
        batches=(
            PriorObservationBatch(
                batch_id=value["batch_id"],
                canonical_sha256=hashlib.sha256(canonical_json(value)).hexdigest(),
                receipt_id=receipt_id,
                first_received_at=at,
                first_received_monotonic_ms=mono,
                receive_clock_id=clock,
            ),
        ),
        sequence_heads=tuple(
            ObservationSequenceHead(source_id=key[0], source_incarnation=key[1], last_sequence=seq)
            for key, seq in heads.items()
        ),
        retained_sequences=tuple(entries),
    )


def classify(value, schema_bytes, **overrides):
    arguments = {
        "batch_json": canonical_json(value),
        "registration": registration(),
        "prior": empty_prior(),
        "received_at": RECEIVED,
        "received_monotonic_ms": 200,
        "schema_bytes": schema_bytes,
        "cancel_event": Event(),
    }
    return _classify_observation_batch(**(arguments | overrides))


def cpu(sequence=2, **changes):
    return sample(
        observation_id="cpu-observation",
        sequence=sequence,
        metric="cpu_throttled_basis_points",
        unit="basis_points",
        usage=1000,
        limit=None,
        available=None,
        **changes,
    )


def test_new_batch_preserves_bytes_identity_and_proposes_one_monotonic_delta(schema_bytes):
    value = batch(sample(), cpu())
    before = copy.deepcopy(value)
    result = classify(value, schema_bytes)
    assert result.disposition == "new"
    assert result.prior_receipt_id is None and result.replay_receipts == ()
    assert result.reason_codes == () and not result.qualified_for_runtime
    assert result.validated_observation_bytes == tuple(
        canonical_json(item) for item in value["observations"]
    )
    assert result.validated_observation_ids == ("observation-1", "cpu-observation")
    assert result.batch_sha256 == hashlib.sha256(canonical_json(value)).hexdigest()
    (delta,) = result.proposed_sequence_deltas
    assert (
        delta.source_id,
        delta.source_incarnation,
        delta.expected_last_sequence,
        delta.proposed_last_sequence,
        delta.observation_ids,
    ) == ("source-1", "incarnation-1", 0, 2, ("observation-1", "cpu-observation"))
    assert not delta.qualified_for_runtime
    assert dataclasses.asdict(result.received_time_pins) == {
        "received_at": RECEIVED,
        "received_monotonic_ms": 200,
        "receive_clock_id": "clock-1",
    }
    assert value == before
    assert classify(value, schema_bytes) == result


def test_exact_batch_replay_preserves_original_receipt_and_clock_after_restart(schema_bytes):
    value = batch()
    prior = retained(value, clock="original-clock", mono=1234)
    current = registration(
        registered_sources=(source(source_incarnation="new-incarnation"),),
        receive_clock_id="new-clock",
    )
    result = classify(
        value,
        schema_bytes,
        prior=prior,
        registration=current,
        received_at="2026-12-01T00:00:00Z",
        received_monotonic_ms=0,
    )
    assert result.disposition == "replay" and result.prior_receipt_id == "receipt-1"
    assert result.proposed_sequence_deltas == () and result.reason_codes == ()
    assert result.received_time_pins.received_at == prior.batches[0].first_received_at
    assert result.received_time_pins.received_monotonic_ms == 1234
    assert result.received_time_pins.receive_clock_id == "original-clock"
    (receipt,) = result.replay_receipts
    assert receipt.originating_batch_id == "batch-1"
    assert receipt.observations == prior.retained_sequences
    assert not receipt.qualified_for_runtime


def test_exact_batch_hash_supports_replay_after_sequence_identity_pruning(schema_bytes):
    value = batch()
    prior = dataclasses.replace(retained(value), retained_sequences=())
    result = classify(value, schema_bytes, prior=prior)
    assert result.disposition == "replay" and result.prior_receipt_id == "receipt-1"
    assert result.proposed_sequence_deltas == ()
    assert result.replay_receipts[0].observations[0].originating_batch_id == "batch-1"


def test_new_all_retained_batch_returns_original_receipt_without_alias_or_freshness_reset(
    schema_bytes,
):
    original = batch(sample(), cpu())
    prior = retained(original)
    value = {**original, "batch_id": "another-batch"}
    result = classify(value, schema_bytes, prior=prior, received_at="2026-12-01T00:00:00Z")
    assert result.disposition == "replay" and result.prior_receipt_id == "receipt-1"
    assert result.received_time_pins.received_at == prior.batches[0].first_received_at
    assert result.proposed_sequence_deltas == ()
    assert tuple(entry.originating_batch_id for entry in result.replay_receipts) == ("batch-1",)
    assert tuple(entry.batch_id for entry in prior.batches) == ("batch-1",)


@pytest.mark.parametrize(
    "field,value", (("resource_binding_id", "another-binding"), ("resource_generation", 2))
)
def test_historical_replay_cannot_borrow_receipt_for_other_resource_owner(
    schema_bytes, field, value
):
    original = batch()
    result = classify(
        original,
        schema_bytes,
        prior=retained(original),
        registration=registration(**{field: value}),
    )
    assert result.disposition == "unknown" and "identity_mismatch" in result.reason_codes
    assert result.prior_receipt_id is None and result.replay_receipts == ()
    assert result.proposed_sequence_deltas == ()


def test_all_replay_across_receipts_retains_associations_but_cannot_invent_single_receipt(
    schema_bytes,
):
    first = retained(batch(), receipt_id="receipt-a")
    second = retained(
        batch(cpu(), batch_id="batch-2"),
        receipt_id="receipt-b",
        at="2026-01-01T00:00:00.300000Z",
        mono=150,
        clock="other-clock",
    )
    prior = ObservationReplaySnapshot(
        batches=first.batches + second.batches,
        sequence_heads=second.sequence_heads,
        retained_sequences=first.retained_sequences + second.retained_sequences,
    )
    result = classify(batch(sample(), cpu(), batch_id="combined"), schema_bytes, prior=prior)
    assert result.disposition == "unknown" and result.prior_receipt_id is None
    assert result.reason_codes == ("replay_receipt_ambiguous",)
    assert result.proposed_sequence_deltas == ()
    assert tuple(entry.originating_batch_id for entry in result.replay_receipts) == (
        "batch-1",
        "batch-2",
    )
    assert tuple(entry.receipt_id for entry in result.replay_receipts) == ("receipt-a", "receipt-b")
    assert result.replay_receipts[1].receive_clock_id == "other-clock"
    assert result.replay_receipts[1].observations == second.retained_sequences


def test_mixed_batch_proposes_only_new_sequences_and_keeps_original_replay_pins(schema_bytes):
    prior = retained(batch())
    result = classify(batch(sample(), cpu(), batch_id="mixed"), schema_bytes, prior=prior)
    assert result.disposition == "new" and result.prior_receipt_id is None
    (delta,) = result.proposed_sequence_deltas
    assert delta.expected_last_sequence == 1 and delta.proposed_last_sequence == 2
    assert delta.observation_ids == ("cpu-observation",)
    assert result.received_time_pins.received_at == RECEIVED
    assert result.replay_receipts[0].first_received_at == prior.batches[0].first_received_at
    assert result.replay_receipts[0].observations == prior.retained_sequences


def test_stale_replay_in_mixed_batch_cannot_supply_current_coverage_or_advance(schema_bytes):
    prior = retained(batch())
    result = classify(
        batch(sample(), cpu(observed_at="2026-01-01T00:00:01.900000Z"), batch_id="mixed"),
        schema_bytes,
        prior=prior,
        received_at="2026-01-01T00:00:02Z",
    )
    assert result.disposition == "unknown"
    assert (
        "stale_observation" in result.reason_codes and "missing_observation" in result.reason_codes
    )
    assert result.proposed_sequence_deltas == () and result.prior_receipt_id is None
    assert result.replay_receipts[0].first_received_at == prior.batches[0].first_received_at


@pytest.mark.parametrize("mutation", ("batch_hash", "sequence_content", "observation_id_reuse"))
def test_reused_identity_with_changed_content_rejects_before_unknown(schema_bytes, mutation):
    original = batch()
    prior = retained(original)
    value = copy.deepcopy(original)
    if mutation == "batch_hash":
        value["observations"][0]["observed_at"] = "2026-01-01T00:00:00.100000Z"
    elif mutation == "sequence_content":
        value["batch_id"] = "new-batch"
        value["observations"][0]["available"] = 800
    else:
        value["batch_id"] = "new-batch"
        value["observations"][0]["sequence"] = 2
    with pytest.raises(ValueError, match="^observation_batch_identity_reuse$"):
        classify(value, schema_bytes, prior=prior)


@pytest.mark.parametrize("mutation", ("retained_missing", "receipt_missing", "head_missing"))
def test_incomplete_old_sequence_evidence_is_unknown_never_new(schema_bytes, mutation):
    prior = retained(batch())
    value = batch(batch_id="new-batch")
    if mutation == "retained_missing":
        prior = dataclasses.replace(prior, retained_sequences=())
    elif mutation == "receipt_missing":
        prior = dataclasses.replace(prior, batches=())
    else:
        prior = dataclasses.replace(prior, sequence_heads=())
        value = batch(cpu(), batch_id="new-batch")
    result = classify(value, schema_bytes, prior=prior)
    assert result.disposition == "unknown" and "replay_receipt_unavailable" in result.reason_codes
    assert result.proposed_sequence_deltas == ()


@pytest.mark.parametrize(
    "items", ((sample(), sample()), (sample(), cpu(sequence=1)), (sample(), sample(sequence=2)))
)
def test_duplicate_sequence_or_observation_id_inside_batch_rejects(schema_bytes, items):
    with pytest.raises(ValueError, match="^observation_batch_identity_reuse$"):
        classify(batch(*items), schema_bytes)


def test_new_sequences_must_increase_in_supplied_order(schema_bytes):
    result = classify(batch(cpu(), sample()), schema_bytes)
    assert result.disposition == "unknown" and "identity_mismatch" in result.reason_codes
    assert result.proposed_sequence_deltas == ()


def test_authenticated_new_incarnation_has_independent_sequence_head(schema_bytes):
    prior = retained(batch())
    value = batch(sample(source_incarnation="incarnation-2"), batch_id="batch-2")
    current = registration(registered_sources=(source(source_incarnation="incarnation-2"),))
    # Observation IDs must also be new; restarting cannot reuse an old identity.
    value["observations"][0]["observation_id"] = "new-incarnation-observation"
    result = classify(value, schema_bytes, prior=prior, registration=current)
    assert result.disposition == "new"
    (delta,) = result.proposed_sequence_deltas
    assert delta.source_incarnation == "incarnation-2" and delta.expected_last_sequence == 0
    assert delta.proposed_last_sequence == 1


@pytest.mark.parametrize(
    "field,value",
    (
        ("source_id", "unregistered"),
        ("source_incarnation", "unregistered"),
        ("scope", "ancestor"),
        ("scope_uid", "another-container"),
        ("source_kind", "trusted_node_adapter"),
        ("resource_binding_id", "other-binding"),
        ("resource_generation", 2),
    ),
)
def test_current_observation_must_match_registered_identity(schema_bytes, field, value):
    result = classify(batch(sample(**{field: value})), schema_bytes)
    assert result.disposition == "unknown" and "identity_mismatch" in result.reason_codes
    assert result.proposed_sequence_deltas == ()


def test_advisory_sample_cannot_supply_mandatory_coverage_or_spoof_trusted_source(schema_bytes):
    current = registration(registered_sources=(source(source_kind="workspace_advisory"),))
    result = classify(
        batch(sample(source_kind="workspace_advisory")), schema_bytes, registration=current
    )
    assert result.reason_codes == ("missing_observation",) and result.proposed_sequence_deltas == ()
    spoofed = classify(batch(), schema_bytes, registration=current)
    assert "identity_mismatch" in spoofed.reason_codes and spoofed.disposition == "unknown"


def test_registration_limits_runtime_guard_to_container(schema_bytes):
    current = registration(
        registered_sources=(source(scope="node"),),
        max_age_ms_per_scope=(("container", 1000), ("node", 1000)),
    )
    with pytest.raises(ValueError, match="^observation_batch_schema$"):
        classify(batch(), schema_bytes, registration=current)


def test_one_runtime_guard_cannot_register_multiple_container_uids(schema_bytes):
    current = registration(registered_sources=(source(), source(scope_uid="other-container")))
    with pytest.raises(ValueError, match="^observation_batch_schema$"):
        classify(batch(), schema_bytes, registration=current)


def test_one_node_adapter_may_register_multiple_scopes_under_one_sequence_head(schema_bytes):
    node = source(source_kind="trusted_node_adapter", scope="node", scope_uid="node-1")
    ancestor = source(source_kind="trusted_node_adapter", scope="ancestor", scope_uid="ancestor-1")
    current = registration(
        registered_sources=(node, ancestor),
        required_keys=(
            ("node", "node-1", "memory_bytes"),
            ("ancestor", "ancestor-1", "memory_bytes"),
        ),
        max_age_ms_per_scope=(("node", 1000), ("ancestor", 1000)),
    )
    value = batch(
        sample(source_kind="trusted_node_adapter", scope="node", scope_uid="node-1", available=800),
        sample(
            observation_id="ancestor-observation",
            sequence=2,
            source_kind="trusted_node_adapter",
            scope="ancestor",
            scope_uid="ancestor-1",
        ),
    )
    result = classify(value, schema_bytes, registration=current)
    assert result.disposition == "new" and len(result.proposed_sequence_deltas) == 1
    assert result.proposed_sequence_deltas[0].proposed_last_sequence == 2


def test_cgroup_memory_subtraction_does_not_replace_node_available_signal(schema_bytes):
    invalid = classify(batch(sample(available=800)), schema_bytes)
    assert invalid.disposition == "unknown" and "invalid_counter" in invalid.reason_codes
    current = registration(
        registered_sources=(
            source(source_kind="trusted_node_adapter", scope="node", scope_uid="node-1"),
        ),
        required_keys=(("node", "node-1", "memory_bytes"),),
        max_age_ms_per_scope=(("node", 1000),),
    )
    value = batch(
        sample(source_kind="trusted_node_adapter", scope="node", scope_uid="node-1", available=800)
    )
    assert classify(value, schema_bytes, registration=current).disposition == "new"


@pytest.mark.parametrize(
    "changes", ({"usage": 1001}, {"available": 1001}, {"usage": 1000, "available": 1})
)
def test_impossible_capacity_counters_are_unknown(schema_bytes, changes):
    result = classify(batch(sample(**changes)), schema_bytes)
    assert result.disposition == "unknown" and "invalid_counter" in result.reason_codes
    assert result.proposed_sequence_deltas == ()


@pytest.mark.parametrize(
    "changes",
    (
        {"usage": None},
        {"limit": None},
        {"available": None},
        {"completeness": "partial"},
        {"completeness": "unavailable"},
    ),
)
def test_null_partial_or_unavailable_mandatory_counters_do_not_cover_key(schema_bytes, changes):
    result = classify(batch(sample(**changes)), schema_bytes)
    assert result.disposition == "unknown" and "missing_observation" in result.reason_codes
    assert result.proposed_sequence_deltas == ()


@pytest.mark.parametrize(
    "usage,limit,available", ((10001, None, None), (1000, 10000, None), (1000, None, 9000))
)
def test_cpu_uses_bounded_basis_points_and_no_inapplicable_capacity_counters(
    schema_bytes, usage, limit, available
):
    item = cpu()
    item.update(usage=usage, limit=limit, available=available)
    result = classify(batch(sample(), item), schema_bytes)
    assert result.disposition == "unknown" and "invalid_counter" in result.reason_codes


@pytest.mark.parametrize(
    "metric,unit",
    (
        ("storage_bytes", "bytes"),
        ("storage_inodes", "count"),
        ("pids", "count"),
        ("control_latency_ms", "milliseconds"),
    ),
)
def test_all_registered_metric_families_keep_original_units_and_counters(
    schema_bytes, metric, unit
):
    item = sample(metric=metric, unit=unit)
    if metric == "control_latency_ms":
        item.update(limit=None, available=None)
    current = registration(
        registered_sources=(source(allowed_metrics=(metric,)),),
        required_keys=(("container", "container-1", metric),),
    )
    result = classify(batch(item), schema_bytes, registration=current)
    assert result.disposition == "new"
    assert result.validated_observation_bytes == (canonical_json(item),)


def test_sixty_four_observations_form_one_exact_monotonic_delta(schema_bytes):
    items = [
        sample(observation_id=f"observation-{index}", sequence=index) for index in range(1, 65)
    ]
    result = classify(batch(*items), schema_bytes)
    assert result.disposition == "new" and len(result.validated_observation_ids) == 64
    assert result.proposed_sequence_deltas[0].proposed_last_sequence == 64
    assert result.proposed_sequence_deltas[0].observation_ids == tuple(
        item["observation_id"] for item in items
    )


def test_absent_required_key_and_unregistered_metric_cannot_be_inferred(schema_bytes):
    current = registration(
        required_keys=(
            ("container", "container-1", "memory_bytes"),
            ("container", "container-1", "pids"),
        )
    )
    result = classify(batch(), schema_bytes, registration=current)
    assert result.disposition == "unknown" and "missing_observation" in result.reason_codes
    item = sample(metric="pids", unit="count")
    result = classify(batch(item), schema_bytes)
    assert "identity_mismatch" in result.reason_codes and result.proposed_sequence_deltas == ()


@pytest.mark.parametrize(
    "received,observed,disposition",
    (
        ("2026-01-01T00:00:00.900000Z", OBSERVED, "new"),
        ("2026-01-01T00:00:00.900001Z", OBSERVED, "unknown"),
        (RECEIVED, "2026-01-01T00:00:00.600000Z", "new"),
        (RECEIVED, "2026-01-01T00:00:00.600001Z", "unknown"),
    ),
)
def test_conservative_age_and_future_skew_at_exact_microsecond_boundaries(
    schema_bytes, received, observed, disposition
):
    result = classify(batch(sample(observed_at=observed)), schema_bytes, received_at=received)
    assert result.disposition == disposition
    if disposition == "unknown":
        assert "stale_observation" in result.reason_codes and result.proposed_sequence_deltas == ()


@pytest.mark.parametrize(
    "instant",
    (
        "2026-01-01T00:00:00",
        "2026-01-01T00:00:00-00:00",
        "2026-01-01T00:00:00+01:00",
        "2026-01-01T00:00:00.1234567Z",
        "2026-02-30T00:00:00Z",
        "2026-01-01T00:00:60Z",
        "2026-01-01 00:00:00Z",
    ),
)
@pytest.mark.parametrize("target", ("received", "observed", "retained"))
def test_only_explicit_utc_instants_with_microsecond_precision_are_accepted(
    schema_bytes, instant, target
):
    value = batch()
    overrides = {}
    if target == "received":
        overrides["received_at"] = instant
    elif target == "observed":
        value["observations"][0]["observed_at"] = instant
    else:
        prior = retained(value)
        overrides["prior"] = dataclasses.replace(
            prior, batches=(dataclasses.replace(prior.batches[0], first_received_at=instant),)
        )
    with pytest.raises(ValueError, match="^observation_batch_schema$"):
        classify(value, schema_bytes, **overrides)


def test_explicit_zero_offset_is_preserved_without_normalizing_original_bytes(schema_bytes):
    instant = "2026-01-01T00:00:00.500+00:00"
    value = batch(sample(observed_at="2026-01-01T00:00:00+00:00"))
    result = classify(value, schema_bytes, received_at=instant)
    assert result.disposition == "new" and result.received_time_pins.received_at == instant
    assert result.validated_observation_bytes[0] == canonical_json(value["observations"][0])


def test_monotonic_receive_comparison_is_limited_to_same_clock_identity(schema_bytes):
    prior = retained(batch(), mono=1000)
    value = batch(sample(sequence=2, observation_id="next"), batch_id="next-batch")
    same = classify(value, schema_bytes, prior=prior, received_monotonic_ms=0)
    assert same.disposition == "unknown" and "stale_observation" in same.reason_codes
    other = classify(
        value,
        schema_bytes,
        prior=prior,
        received_monotonic_ms=0,
        registration=registration(receive_clock_id="different-clock"),
    )
    assert other.disposition == "new"


@pytest.mark.parametrize("target", ("batches", "sequence_heads", "retained_sequences"))
def test_duplicate_prior_collection_keys_reject(schema_bytes, target):
    prior = retained(batch())
    prior = dataclasses.replace(prior, **{target: getattr(prior, target) * 2})
    with pytest.raises(ValueError, match="^observation_batch_identity_reuse$"):
        classify(batch(), schema_bytes, prior=prior)


def test_different_original_batches_cannot_share_receipt_id(schema_bytes):
    prior = retained(batch())
    alias = dataclasses.replace(prior.batches[0], batch_id="alias")
    prior = dataclasses.replace(prior, batches=prior.batches + (alias,))
    with pytest.raises(ValueError, match="^observation_batch_identity_reuse$"):
        classify(batch(), schema_bytes, prior=prior)


@pytest.mark.parametrize("target", ("batches", "sequence_heads", "retained_sequences"))
def test_each_prior_collection_has_independent_bound(schema_bytes, target):
    prior = retained(batch())
    prior = dataclasses.replace(prior, **{target: getattr(prior, target) * 1025})
    with pytest.raises(ValueError, match="^observation_batch_bounds$"):
        classify(batch(), schema_bytes, prior=prior)


@pytest.mark.parametrize(
    "current",
    (
        registration(registered_sources=[source()]),
        registration(required_keys=(("container", "container-1", "memory_bytes"),) * 2),
        registration(registered_sources=(source(), source())),
        registration(
            registered_sources=(source(), source(source_incarnation="other", scope_uid="other"))
        ),
        registration(
            registered_sources=(source(allowed_metrics=("memory_bytes", "memory_bytes")),)
        ),
        registration(max_age_ms_per_scope=()),
        registration(max_clock_skew_ms=True),
    ),
)
def test_malformed_or_ambiguous_registration_rejects_before_ordinary_denial(schema_bytes, current):
    with pytest.raises(ValueError, match="^observation_batch_(bounds|schema|identity_reuse)$"):
        classify(batch(sample(resource_binding_id="foreign")), schema_bytes, registration=current)


def test_private_registration_row_bound_is_distinct_from_metric_key_bound(schema_bytes):
    sources = tuple(
        source(source_id=f"source-{index}", allowed_metrics=("memory_bytes",))
        for index in range(256)
    )
    current = registration(registered_sources=sources)
    assert classify(batch(), schema_bytes, registration=current).disposition == "new"
    current = dataclasses.replace(
        current, registered_sources=sources + (source(source_id="extra"),)
    )
    with pytest.raises(ValueError, match="^observation_batch_bounds$"):
        classify(batch(), schema_bytes, registration=current)


def test_distinct_allowed_metric_keys_are_bounded_independently_of_source_rows(schema_bytes):
    sources = tuple(
        source(
            source_id=f"source-{index}",
            scope_uid=f"container-{index}",
            allowed_metrics=("memory_bytes",),
        )
        for index in range(64)
    )
    current = registration(registered_sources=sources)
    assert classify(batch(), schema_bytes, registration=current).disposition == "new"
    current = dataclasses.replace(
        current,
        registered_sources=sources
        + (source(source_id="extra", scope_uid="extra", allowed_metrics=("memory_bytes",)),),
    )
    with pytest.raises(ValueError, match="^observation_batch_bounds$"):
        classify(batch(), schema_bytes, registration=current)


def test_required_metric_key_count_is_bounded_even_when_sources_are_absent(schema_bytes):
    keys = tuple(("container", f"container-{index}", "memory_bytes") for index in range(64))
    current = registration(registered_sources=(), required_keys=keys)
    result = classify(batch(), schema_bytes, registration=current)
    assert result.disposition == "unknown"
    assert result.reason_codes == ("identity_mismatch", "missing_observation")
    with pytest.raises(ValueError, match="^observation_batch_bounds$"):
        classify(
            batch(),
            schema_bytes,
            registration=dataclasses.replace(
                current, required_keys=keys + (("container", "extra", "memory_bytes"),)
            ),
        )


def test_combined_metric_key_union_rejects_65_distinct_keys(schema_bytes):
    # The default source allows memory and CPU keys. Exactly one of those
    # overlaps these 64 required memory keys, leaving a combined union of 65.
    keys = tuple(("container", f"container-{index}", "memory_bytes") for index in range(64))
    with pytest.raises(ValueError, match="^observation_batch_bounds$"):
        classify(batch(), schema_bytes, registration=registration(required_keys=keys))


@pytest.mark.parametrize("overlap", ("partial", "complete", "none"))
def test_combined_metric_key_union_accepts_64_without_double_counting(schema_bytes, overlap):
    if overlap == "partial":
        keys = tuple(("container", f"container-{index}", "memory_bytes") for index in range(63))
        current = registration(required_keys=keys)
    elif overlap == "complete":
        keys = tuple(("container", f"container-{index}", "memory_bytes") for index in range(64))
        sources = tuple(
            source(
                source_id=f"source-{index}",
                scope_uid=f"container-{index}",
                allowed_metrics=("memory_bytes",),
            )
            for index in range(64)
        )
        current = registration(registered_sources=sources, required_keys=keys)
    else:
        keys = tuple(
            ("container", f"container-{index}", "memory_bytes") for index in range(100, 163)
        )
        current = registration(
            registered_sources=(source(allowed_metrics=("memory_bytes",)),), required_keys=keys
        )
    result = classify(batch(), schema_bytes, registration=current)
    assert result.disposition == "unknown" and result.reason_codes == ("missing_observation",)
    assert result.proposed_sequence_deltas == ()


@pytest.mark.parametrize(
    "malformed_key", (("container", "container-1", "invalid_metric"), ("container", "container-1"))
)
def test_all_metric_key_shapes_validate_before_union_bound(schema_bytes, malformed_key):
    sources = tuple(
        source(
            source_id=f"source-{index}",
            scope_uid=f"container-{index}",
            allowed_metrics=("memory_bytes",),
        )
        for index in range(65)
    )
    with pytest.raises(ValueError, match="^observation_batch_schema$"):
        classify(
            batch(),
            schema_bytes,
            registration=registration(registered_sources=sources, required_keys=(malformed_key,)),
        )


@pytest.mark.parametrize(
    "field", ("sequence", "resource_generation", "interval_ms", "usage", "limit", "available")
)
def test_boolean_counters_are_never_integers(schema_bytes, field):
    with pytest.raises(ValueError, match="^observation_batch_schema$"):
        classify(batch(sample(**{field: True})), schema_bytes)


@pytest.mark.parametrize(
    "raw,code",
    (
        (b"", "bounds"),
        (b"x" * (1024 * 1024 + 1), "bounds"),
        (bytearray(b"{}"), "bounds"),
        (b'{"x":1,"x":2}', "json"),
        (b'{"x":NaN}', "json"),
        (b"\xff", "json"),
        (b"{}\n", "canonical"),
        (b"[]", "schema"),
        (b'"\\ud800"', "json"),
        (b"[" * 34 + b"0" + b"]" * 34, "json"),
        (b"[" + b"0," * 100000 + b"0]", "json"),
        (b'{"x":9007199254740992}', "json"),
    ),
)
def test_batch_envelope_is_bounded_strict_and_canonical(schema_bytes, raw, code):
    with pytest.raises(ValueError, match="^observation_batch_" + code + "$"):
        classify(batch(), schema_bytes, batch_json=raw)


@pytest.mark.parametrize(
    "mutation", ("extra", "unit", "empty", "too_many", "missing", "wrong_type")
)
def test_closed_original_schema_and_observation_count_are_enforced(schema_bytes, mutation):
    value = batch()
    if mutation == "extra":
        value["observations"][0]["extra"] = True
    elif mutation == "unit":
        value["observations"][0]["unit"] = "count"
    elif mutation == "empty":
        value["observations"] = []
    elif mutation == "too_many":
        value["observations"] = [sample(sequence=i + 1, observation_id=str(i)) for i in range(65)]
    elif mutation == "missing":
        del value["observations"][0]["source_incarnation"]
    else:
        value["observations"][0]["sequence"] = "1"
    with pytest.raises(ValueError, match="^observation_batch_schema$"):
        classify(value, schema_bytes)


def test_exact_schema_pin_prevents_untrusted_remote_resolution(schema_bytes):
    changed = json.loads(schema_bytes)
    changed["$defs"]["ResourceObservationBatch"] = {"$ref": "https://example.invalid/schema"}
    for raw in (
        b"{}",
        b"[" + schema_bytes[1:],
        schema_bytes + b"\n",
        bytearray(schema_bytes),
        json.dumps(changed).encode(),
    ):
        with pytest.raises(ValueError, match="^observation_batch_schema$"):
            classify(batch(), raw)


def test_safe_integer_sequence_and_memory_boundaries_are_preserved(schema_bytes):
    value = batch(sample(sequence=MAX, usage=MAX, limit=MAX, available=0))
    result = classify(value, schema_bytes, received_monotonic_ms=MAX)
    assert (
        result.disposition == "new"
        and result.proposed_sequence_deltas[0].proposed_last_sequence == MAX
    )
    assert result.received_time_pins.received_monotonic_ms == MAX
    with pytest.raises(ValueError, match="^observation_batch_bounds$"):
        classify(value, schema_bytes, received_monotonic_ms=MAX + 1)


def test_results_and_owner_inputs_are_immutable_and_repr_hides_content(schema_bytes):
    value = batch(sample(), cpu(), batch_id="mixed")
    prior = retained(batch())
    result = classify(value, schema_bytes, prior=prior)
    before = copy.deepcopy(value)
    assert value == before and prior == retained(batch())
    value["observations"][0]["usage"] = 555
    assert json.loads(result.validated_observation_bytes[0])["usage"] == 100
    for record in (result, result.proposed_sequence_deltas[0], result.replay_receipts[0]):
        assert not record.qualified_for_runtime and not hasattr(record, "__dict__")
        assert "source-1" not in repr(record) and "receipt-1" not in repr(record)
        with pytest.raises(dataclasses.FrozenInstanceError):
            record.qualified_for_runtime = True
        with pytest.raises(ValueError, match="init=False"):
            dataclasses.replace(record, qualified_for_runtime=True)


def test_fingerprint_binds_original_owner_evidence_and_current_receive_pins(schema_bytes):
    value = batch()
    first = classify(value, schema_bytes)
    second = classify(value, schema_bytes, received_monotonic_ms=201)
    third = classify(value, schema_bytes, registration=registration(max_clock_skew_ms=101))
    assert first.batch_sha256 == second.batch_sha256 == third.batch_sha256
    assert len({first.input_fingerprint, second.input_fingerprint, third.input_fingerprint}) == 3
    prior = retained(value)
    replay = classify(value, schema_bytes, prior=prior)
    changed = dataclasses.replace(
        prior, batches=(dataclasses.replace(prior.batches[0], receive_clock_id="different"),)
    )
    assert (
        classify(value, schema_bytes, prior=changed).input_fingerprint != replay.input_fingerprint
    )


def test_cancellation_before_and_during_classification(schema_bytes, monkeypatch):
    event = Event()
    event.set()
    with pytest.raises(RuntimeError, match="^observation_batch_cancelled$"):
        classify(batch(), schema_bytes, cancel_event=event)
    event.clear()
    original = observations._current_reasons

    def cancel_after_classification(*args):
        result = original(*args)
        event.set()
        return result

    monkeypatch.setattr(observations, "_current_reasons", cancel_after_classification)
    with pytest.raises(RuntimeError, match="^observation_batch_cancelled$"):
        classify(batch(), schema_bytes, cancel_event=event)


def test_classification_performs_no_filesystem_or_network_io(schema_bytes, monkeypatch):
    value = batch()

    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected I/O")

    monkeypatch.setattr("builtins.open", forbidden)
    monkeypatch.setattr(Path, "open", forbidden)
    monkeypatch.setattr("socket.socket", forbidden)
    assert classify(value, schema_bytes).disposition == "new"


def test_parse_errors_do_not_expose_input_or_parser_context(schema_bytes):
    marker = "untrusted-marker"
    with pytest.raises(ValueError) as caught:
        classify(batch(), schema_bytes, batch_json=("{" + marker).encode())
    assert str(caught.value) == "observation_batch_json"
    rendered = "".join(traceback.format_exception(caught.value))
    assert marker not in rendered and "JSONDecodeError" not in rendered


def test_later_malformed_observation_is_not_hidden_by_first_identity_denial(schema_bytes):
    value = batch(sample(resource_binding_id="foreign"), cpu())
    value["observations"][1]["unit"] = "bytes"
    with pytest.raises(ValueError, match="^observation_batch_schema$"):
        classify(value, schema_bytes)


def test_later_reused_sequence_is_not_hidden_by_first_unknown_record(schema_bytes):
    prior = retained(batch())
    invalid = sample(available=800)
    value = batch(sample(source_id="foreign", observation_id="foreign"), invalid, batch_id="other")
    with pytest.raises(ValueError, match="^observation_batch_identity_reuse$"):
        classify(value, schema_bytes, prior=prior)


def test_same_length_semantically_equal_schema_still_refuses(schema_bytes):
    original = schema_bytes
    changed = original.replace(b"{\n", b"{ ", 1)
    assert len(changed) == len(original) and changed != original
    assert json.loads(changed) == json.loads(original)
    with pytest.raises(ValueError, match="^observation_batch_schema$"):
        classify(batch(), changed)
