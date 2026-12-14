"""Explicit larger structure budgets preserve every default wire constraint."""

import pytest

from ai_support.contracts import canonical_json, strict_json


def test_default_structure_limit_remains_exact():
    value = [None] * 99999
    assert strict_json(canonical_json(value)) == value
    with pytest.raises(ValueError, match="structure exceeds"):
        strict_json(canonical_json([*value, None]))


def test_explicit_structure_limit_is_inclusive_and_does_not_change_the_default():
    value = [None] * 100000
    raw = canonical_json(value)
    assert strict_json(raw, max_nodes=100001) == value
    with pytest.raises(ValueError, match="structure exceeds"):
        strict_json(raw, max_nodes=100000)
    with pytest.raises(ValueError, match="structure exceeds"):
        strict_json(raw)


@pytest.mark.parametrize("limit", [True, False, 0, -1, 1.5, "100000", None])
def test_invalid_structure_limit_fails_before_parsing(limit):
    with pytest.raises(ValueError, match="Invalid JSON structure limit"):
        strict_json(b"invalid", max_nodes=limit)


@pytest.mark.parametrize("raw", [b'{"a":1,"a":2}', b"NaN", b"Infinity", b"-Infinity", b"\xff"])
def test_larger_node_budget_preserves_json_rejections(raw):
    with pytest.raises(ValueError):
        strict_json(raw, max_nodes=2000000)


def test_larger_node_budget_preserves_depth_and_byte_limits():
    with pytest.raises(ValueError, match="structure exceeds"):
        strict_json(b"[" * 33 + b"0" + b"]" * 33, max_nodes=2000000)
    with pytest.raises(ValueError, match="JSON exceeds"):
        strict_json(b"[0]", max_nodes=2000000, max_bytes=2)
