"""Reject unbounded commands before database work; normalize set-like ordering."""

import copy
import json

import pytest
import rfc8785

from ai_support.contracts import canonical_json
from ai_support.task_graphs import inputs
from ai_support.task_graphs.inputs import request_bytes


def command():
    return {
        "operation_id": "operation",
        "run_id": "run",
        "expected_revision": 0,
        "original_policy_digest": "a" * 64,
        "current_policy_digest": "b" * 64,
        "tasks": [
            {"task_id": "a", "group_id": "group", "assignment_digest": "c" * 64, "dependencies": []}
        ],
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("extra", True),
        ("operation_id", ""),
        ("run_id", "x" * 513),
        ("run_id", "a\x00b"),
        ("expected_revision", True),
        ("expected_revision", 1.0),
        ("expected_revision", -1),
        ("expected_revision", 101),
        ("original_policy_digest", "x" * 64),
        ("current_policy_digest", None),
        ("tasks", []),
        ("tasks", {}),
        ("tasks", [{}]),
    ],
)
def test_reject_invalid_command(field, value):
    value_command = command()
    value_command[field] = value
    with pytest.raises(ValueError):
        request_bytes(value_command)


@pytest.mark.parametrize(
    "field,value",
    [
        ("extra", True),
        ("task_id", None),
        ("group_id", 0),
        ("assignment_digest", "a" * 63),
        ("dependencies", {}),
        ("dependencies", [1]),
        ("dependencies", ["a", "a"]),
        ("dependencies", [str(i) for i in range(1001)]),
    ],
)
def test_reject_invalid_task(field, value):
    value_command = command()
    value_command["tasks"][0][field] = value
    with pytest.raises(ValueError):
        request_bytes(value_command)


def test_canonical_order_is_stable_without_mutating_command():
    value = command()
    original = copy.deepcopy(value)
    other = {**value["tasks"][0], "task_id": "b", "dependencies": ["z", "a"]}
    value["tasks"].insert(0, other)
    first = request_bytes(value)
    assert original["tasks"][0] == value["tasks"][1]
    assert other["dependencies"] == ["z", "a"]
    value["tasks"].reverse()
    other["dependencies"].reverse()
    assert request_bytes(value) == first
    assert json.loads(first)["tasks"][1]["dependencies"] == ["a", "z"]


def test_task_identity_must_be_unique_across_groups():
    value = command()
    value["tasks"].append({**value["tasks"][0], "group_id": "other"})
    with pytest.raises(ValueError, match="^Duplicate graph task$"):
        request_bytes(value)


def test_total_edge_work_is_bounded_before_encoding():
    value = command()
    value["tasks"] = [
        {**value["tasks"][0], "task_id": str(i), "dependencies": [str(n) for n in range(1000)]}
        for i in range(41)
    ]
    with pytest.raises(ValueError, match="edges exceed"):
        request_bytes(value)


def test_encoded_limit_counts_exact_canonical_bytes(monkeypatch):
    value = command()
    value["tasks"][0]["dependencies"] = ["line\nbreak", "雪", "🐍"]
    expected = canonical_json(value)
    monkeypatch.setattr(inputs, "MAX_BYTES", len(expected))
    assert request_bytes(value) == expected
    monkeypatch.setattr(inputs, "MAX_BYTES", len(expected) - 1)
    with pytest.raises(ValueError, match="^Graph command exceeds limit$"):
        request_bytes(value)


def test_oversized_command_stops_at_first_overflow(monkeypatch):
    value = command()
    value["tasks"][0]["dependencies"] = [f"{i:04}" + "雪" * 500 for i in range(1000)]
    monkeypatch.setattr(inputs, "MAX_BYTES", 4096)
    original = rfc8785.dump
    observed = []

    def observe_buffer(obj, sink):
        try:
            original(obj, sink)
        finally:
            observed.append(sink.tell())

    monkeypatch.setattr(rfc8785, "dump", observe_buffer)
    with pytest.raises(ValueError, match="^Graph command exceeds limit$"):
        request_bytes(value)
    assert len(observed) == 1
    assert 0 < observed[0] <= inputs.MAX_BYTES


def test_invalid_unicode_is_rejected_before_sql():
    value = command()
    value["tasks"][0]["task_id"] = "\ud800"
    with pytest.raises(ValueError, match="^Unsupported canonical JSON$"):
        request_bytes(value)
