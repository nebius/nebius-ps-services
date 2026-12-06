"""A rewritten config keeps the operator's key order."""

from __future__ import annotations

from nebius_cxcli.config_loader import ordered_like


def test_keys_follow_the_reference_and_new_keys_come_last():
    value = {"apps": [{"version": "2", "id": "a", "new": 1}], "infra": {"b": 1, "a": 2, "z": 3}}
    reference = {"infra": {"z": 0, "a": 0}, "apps": [{"id": "a", "version": "1"}]}

    ordered = ordered_like(value, reference)

    assert list(ordered) == ["infra", "apps"]
    assert list(ordered["infra"]) == ["z", "a", "b"]
    assert list(ordered["apps"][0]) == ["id", "version", "new"]
    assert ordered == value


def test_unmatched_shapes_are_returned_unchanged():
    assert ordered_like({"b": 1, "a": 2}, None) == {"b": 1, "a": 2}
    assert list(ordered_like({"b": 1, "a": 2}, ["x"])) == ["b", "a"]
    assert ordered_like([{"b": 1}, {"c": 2}], [{"b": 0}]) == [{"b": 1}, {"c": 2}]
