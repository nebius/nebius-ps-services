"""The same diagnostic records drive the contract and the private observation check."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.diagnostic_observation import ObservationBinding, _inspect_observation
from ai_support.wire_time import instant_key


@pytest.fixture(scope="module")
def examples():
    root = Path(__file__).parents[2]
    records = json.loads((root / "docs/contracts/fixtures/domain.json").read_bytes())
    return {
        row["name"]: row
        for row in records["fixtures"]
        if row["definition"] == "DiagnosticObservation"
    }


def binding():
    return ObservationBinding(
        "synthetic-metrics-query",
        "b" * 64,
        "metrics",
        "service-example",
        "1",
        "trace-reader-v1",
        "a" * 64,
        "pool_wait",
        "ms",
        "p95",
        "same synthetic requests",
        "2026-10-01T10:00:00Z",
        "2026-10-01T10:05:00Z",
    )


def check(row, expected=None, *, raw=None, digest=None):
    if raw is None:
        raw = canonical_json(row)
    return _inspect_observation(
        raw,
        expected=expected if expected is not None else binding(),
        expected_digest=digest if digest is not None else hashlib.sha256(raw).hexdigest(),
    )


def test_existing_telemetry_fixtures(examples):
    covered = set()
    for name, row in examples.items():
        if "telemetry_context" not in row["value"]:
            continue
        covered.add(name)
        if not row["expected_valid"]:
            with pytest.raises(ValueError, match="^diagnostic_observation_input$"):
                check(row["value"])
        else:
            result = check(row["value"])
            assert result.quality == row["value"]["quality"]
            assert result.effects == row["value"]["effects"]
            if result.quality == "denied":
                assert result.truncated is None
            else:
                assert result.truncated == row["value"]["telemetry_context"]["truncated"]
            assert not result.qualified_for_runtime
    assert len(covered) == 10


@pytest.mark.parametrize(
    ("suffix", "quality"),
    [
        ("empty", "empty"),
        ("denied", "denied"),
        ("missing_collection", "missing_collection"),
        ("measured-zero", "complete"),
        ("truncated-partial", "partial"),
    ],
)
def test_missing_is_distinct_from_zero_and_truncation(examples, suffix, quality):
    result = check(examples["TelemetryObservation-" + suffix]["value"])
    assert result.quality == quality
    assert result.measured_zero is (quality in {"complete", "partial"})
    assert result.has_value is result.measured_zero
    assert not hasattr(result, "value") and "service-example" not in repr(result)


@pytest.fixture
def measured(examples):
    return examples["TelemetryObservation-measured-zero"]["value"]


@pytest.mark.parametrize("value", [False, True, "0", "untrusted text", 17])
def test_nonzero_and_boolean_values_are_not_zero(measured, value):
    item = check(measured | {"value": value})
    assert item.has_value and not item.measured_zero


@pytest.mark.parametrize(
    "field",
    [
        "query_binding_id",
        "query_digest",
        "signal",
        "target_id",
        "source_revision",
        "tool_version",
        "configuration_digest",
        "metric",
        "unit",
        "statistic",
        "population",
        "start",
        "end",
    ],
)
def test_the_expected_query_cannot_be_substituted_even_with_a_new_body_digest(measured, field):
    other = {
        "start": "2026-10-01T09:59:59Z",
        "end": "2026-10-01T10:05:01Z",
        "signal": "logs",
        "query_digest": "d" * 64,
        "configuration_digest": "e" * 64,
    }.get(field, "other")
    with pytest.raises(ValueError, match="^diagnostic_observation_mismatch$"):
        check(measured, replace(binding(), **{field: other}))


@pytest.mark.parametrize("quality", ["stale", "clock_uncertain", "partial"])
def test_incomplete_values_keep_their_quality_and_effects(measured, quality):
    result = check(measured | {"quality": quality, "effects": "timing_or_state_affecting"})
    assert (result.quality, result.effects) == (quality, "timing_or_state_affecting")


@pytest.mark.parametrize(
    "fields",
    [
        {"sample_count": True},
        {"sample_count": 0},
        {"sample_count": 1.0},
        {"expected_sample_count": 2},
        {"gaps": ["missing interval"]},
        {"truncated": True},
    ],
)
def test_complete_coverage_requires_consistent_measurements(measured, fields):
    row = measured | {"telemetry_context": measured["telemetry_context"] | fields}
    raw = canonical_json(row)
    if type(fields.get("sample_count")) is float:
        raw = raw.replace(b'"sample_count":1', b'"sample_count":1.0')
    with pytest.raises(ValueError, match="^diagnostic_observation_input$"):
        check(row, raw=raw)


def test_sampled_results_carry_sampling_and_gaps(measured):
    data = measured["telemetry_context"] | {
        "sampling_ratio": 0.25,
        "expected_sample_count": 5,
        "gaps": ["interval"],
    }
    result = check(measured | {"quality": "partial", "telemetry_context": data})
    assert result.sampling_ratio == 0.25 and result.has_gaps
    assert (result.sample_count, result.expected_sample_count) == (1, 5)


def test_denied_or_tampered_record_never_releases_payload(measured):
    raw = canonical_json(measured)
    with pytest.raises(ValueError, match="^diagnostic_observation_mismatch$"):
        check(measured, digest="0" * 64)
    duplicate = raw[:-1] + b',"quality":"complete"}'
    for bad in (duplicate, raw + b" ", b"[]", b"not json", b"!" * 1048577):
        with pytest.raises(ValueError, match="^diagnostic_observation_input$"):
            check(measured, raw=bad)
    with pytest.raises(ValueError, match="^diagnostic_observation_input$"):
        check({k: v for k, v in measured.items() if k != "telemetry_context"})


@pytest.mark.parametrize("field", ["source_revision", "start", "configuration_digest"])
def test_bad_expected_record_does_not_override_a_valid_response(measured, field):
    with pytest.raises(ValueError, match="^diagnostic_observation_input$"):
        check(measured, replace(binding(), **{field: False}))


def test_missing_configuration_pin_and_unavailable_observation(measured):
    row = measured | {
        "value": None,
        "quality": "unavailable",
        "configuration_digest": None,
        "limitations": ["unknown"],
    }
    result = check(row, replace(binding(), configuration_digest=None))
    assert result.quality == "unavailable" and not result.has_value


def test_denied_receipt_cannot_disclose_counts_or_sampling(measured):
    data = measured["telemetry_context"] | {
        "sample_count": 9,
        "expected_sample_count": 10,
        "gaps": ["restricted"],
        "truncated": True,
    }
    result = check(measured | {"value": None, "quality": "denied", "telemetry_context": data})
    assert result.quality == "denied"
    assert result.sample_count is result.expected_sample_count is result.sampling_ratio is None
    assert result.has_gaps is result.truncated is None


def test_exact_closed_and_reversed_windows_fail_even_when_expected(measured):
    for start, end in [
        ("2026-10-01T11:05:00+01:00", "2026-10-01T10:05:00Z"),
        ("2026-10-01T10:05:00.000000002Z", "2026-10-01T10:05:00.000000001Z"),
    ]:
        with pytest.raises(ValueError, match="^diagnostic_observation_input$"):
            check(
                measured | {"window": {"start": start, "end": end}},
                replace(binding(), start=start, end=end),
            )


def test_precise_window_is_not_rounded_to_zero(measured):
    start, end = "2026-10-01T10:05:00.000000001Z", "2026-10-01T10:05:00.000000002Z"
    assert check(
        measured | {"window": {"start": start, "end": end}},
        replace(binding(), start=start, end=end),
    ).has_value


@pytest.mark.parametrize(
    "instant",
    [
        "2026-10-01T10:00:00+00:60",
        "2026-02-29T00:00:00Z",
        "2026-01-01T00:00:00+24:00",
        "not-a-date",
    ],
)
def test_invalid_offsets_or_calendar_dates_never_normalize(instant):
    with pytest.raises(ValueError, match="^Invalid evidence timestamp$"):
        instant_key(instant)


def test_fractional_keys_keep_extreme_dates_and_lowercase_zone():
    assert instant_key("0001-01-01T01:00:00+02:00") < instant_key("0001-01-01t00:00:00z")
    assert instant_key("9999-12-31T23:59:59.9-02:00") > instant_key("9999-12-31T23:59:59.9Z")
    assert instant_key("2025-11-05T01:02:03.0100Z") == instant_key("2025-11-05t01:02:03.01z")


def test_reject_a_canonical_floating_point_sample_count(measured):
    data = measured["telemetry_context"] | {"sample_count": 1e21}
    with pytest.raises(ValueError, match="^diagnostic_observation_input$"):
        check(measured | {"telemetry_context": data})


def test_inexact_wire_or_untyped_expected_are_invalid(measured):
    with pytest.raises(ValueError, match="^diagnostic_observation_input$"):
        check(measured, expected={})
    with pytest.raises(ValueError, match="^diagnostic_observation_input$"):
        check(measured | {"value": None})
