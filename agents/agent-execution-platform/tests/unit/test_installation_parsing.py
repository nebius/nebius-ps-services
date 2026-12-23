"""Exact quantity and bounded render parser regressions; no target observations."""

import pytest

from ai_support.deployment_control.installation_parsing import parse_quantity, parse_render


@pytest.mark.parametrize(
    "left,right",
    [("1000m", "1"), ("1Gi", "1073741824"), ("1e3", "1000"), ("0.5", "500m"), ("1u", "0.000001")],
)
def test_quantity_exact_numeric_equality(left, right):
    assert parse_quantity(left) == parse_quantity(right)


@pytest.mark.parametrize("value", ["-1", "nan", "inf", "1.1.1", "1e9999", True, 1, "1 Mi", "0x10"])
def test_quantity_rejects_invalid(value):
    with pytest.raises(ValueError):
        parse_quantity(value)


def test_render_count_is_explicit_and_duplicate_keys_and_aliases_fail():
    document = b'{"apiVersion":"v1","kind":"ConfigMap","metadata":{"name":"example"}}'
    raw = document + b"\n---\n" + document
    assert len(parse_render(raw, expected_count=2)) == 2
    for value, count in (
        (raw, 1),
        (raw, 3),
        (raw.replace(b'"kind":', b'"kind":"Secret","kind":', 1), 2),
        (b"---\na: &value {}\nb: *value\n", 1),
    ):
        with pytest.raises(ValueError):
            parse_render(value, expected_count=count)


@pytest.mark.parametrize("count", [0, -1, 5001, True, 1.0])
def test_invalid_render_bound_is_rejected(count):
    with pytest.raises(ValueError):
        parse_render(b"{}", expected_count=count)
