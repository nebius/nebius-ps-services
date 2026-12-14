"""Untrusted child bytes cannot widen or qualify detached file measurements."""

import dataclasses
import json
import time

import pytest
from tests.unit.test_resource_measurements import capture
from tests.unit.test_resource_measurements import scope as scope

from ai_support import _resource_measurement_protocol as wire
from ai_support.resource_measurements import MeasurementUnavailable


@pytest.fixture
def result(scope):
    return capture(scope)


def decode(value, result):
    return wire.parse_result(
        json.dumps(value).encode(),
        result.directory_identity,
        result.started_ns,
        time.monotonic_ns(),
        1000,
    )


def test_roundtrip_sets_partial_flags_locally_and_preserves_exact_values(result):
    restored = decode(json.loads(wire.encode_result(result)), result)
    assert dataclasses.asdict(restored) == dataclasses.asdict(result)
    assert restored.completeness == "partial" and not restored.qualified_for_runtime
    assert "directory_identity" not in repr(restored)


@pytest.mark.parametrize(
    "field,value",
    [
        ("directory_identity", [True, 2]),
        ("directory_identity", [0, 0]),
        ("started_ns", True),
        ("started_ns", 0),
        ("completed_ns", 0),
        ("completed_ns", 2**64),
        ("completed_ns", 1.0),
        ("memory_bytes", -1),
        ("memory_bytes", 2**64),
        ("memory_bytes", True),
        ("memory_limit_bytes", 1),
        ("pid_limit", True),
        ("pid_limit", None),
        ("cpu_quota_usec", 0),
        ("cpu_period_usec", 0),
        ("cpu_ranges", [[0, True]]),
        ("cpu_ranges", [[0, 65536]]),
        ("cpu_ranges", "0-3"),
        ("settings", {}),
        ("tables", []),
        ("qualified_for_runtime", True),
        ("completeness", "complete"),
    ],
)
def test_malformed_or_inconsistent_fields_reject(result, field, value):
    encoded = json.loads(wire.encode_result(result))
    encoded[field] = value
    with pytest.raises(MeasurementUnavailable):
        decode(encoded, result)


@pytest.mark.parametrize(
    "mutation", ["duplicate", "bool", "unknown-table", "order", "oversize", "events"]
)
def test_tables_are_closed_bounded_canonical_and_typed(result, mutation):
    value = json.loads(wire.encode_result(result))
    tables = value["tables"]
    if mutation == "duplicate":
        tables[0][1].append(tables[0][1][0])
    elif mutation == "bool":
        tables[0][1][0][1] = True
    elif mutation == "unknown-table":
        tables[0][0] = "processes"
    elif mutation == "order":
        tables[0][1].reverse()
    elif mutation == "oversize":
        tables[0][1] *= 256
    else:
        tables[-1][1][0][1] = 2
    with pytest.raises(MeasurementUnavailable):
        decode(value, result)


@pytest.mark.parametrize("raw", [b"", b"{", b"{}{}", b'{"a":1,"a":2}', b"[]", b"0"])
def test_bad_json_or_duplicate_keys_reject(result, raw):
    with pytest.raises(MeasurementUnavailable):
        wire.parse_result(raw, result.directory_identity, 0, time.monotonic_ns(), 1000)


def test_output_budget_and_parent_capture_interval_are_enforced(result):
    raw = wire.encode_result(result)
    for lower, upper, duration in (
        (result.started_ns + 1, result.completed_ns, 1000),
        (result.started_ns, result.completed_ns - 1, 1000),
        (result.started_ns, result.completed_ns, 0),
    ):
        with pytest.raises(MeasurementUnavailable):
            wire.parse_result(raw, result.directory_identity, lower, upper, duration)
    with pytest.raises(MeasurementUnavailable):
        wire.decode(b" " * (wire.OUTPUT_LIMIT + 1), wire.OUTPUT_LIMIT)


@pytest.mark.parametrize(
    "directory,identity,duration",
    [
        ("relative", (1, 2), 250),
        ("/a/../b", (1, 2), 250),
        ("/a//b", (1, 2), 250),
        ("/a\0b", (1, 2), 250),
        ("/a", (True, 2), 250),
        ("/a", (1, -1), 250),
        ("/a", [1, 2], 250),
        ("/a", (1, 2), True),
        ("/a", (1, 2), 0),
        ("/a", (1, 2), 1001),
    ],
)
def test_request_has_no_path_type_or_budget_fallback(directory, identity, duration):
    with pytest.raises(MeasurementUnavailable):
        wire.request(directory, identity, duration)


def test_request_roundtrip_and_unknown_fields():
    raw = wire.request("/controlled/scope", (1, 2), 250)
    assert wire.parse_request(raw) == ("/controlled/scope", (1, 2), 250)
    value = json.loads(raw)
    value["command"] = "ignored"
    with pytest.raises(MeasurementUnavailable):
        wire.parse_request(json.dumps(value).encode())
