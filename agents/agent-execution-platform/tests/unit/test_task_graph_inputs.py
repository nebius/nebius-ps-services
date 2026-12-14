"""Reject unbounded commands before database work; normalize set-like ordering."""

import copy
import json

import pytest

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


def test_total_edge_work_is_bounded_before_encoding():
    value = command()
    value["tasks"] = [
        {**value["tasks"][0], "task_id": str(i), "dependencies": [str(n) for n in range(1000)]}
        for i in range(41)
    ]
    with pytest.raises(ValueError, match="edges exceed"):
        request_bytes(value)
