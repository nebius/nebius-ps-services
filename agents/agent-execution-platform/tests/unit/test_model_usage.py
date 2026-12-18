"""PC-09 and PC-10 disjoint counters and lower bounds on protected observations."""

from copy import deepcopy

import pytest

from ai_support.model_usage import check_model_usage


def usage(**changes):
    return {
        "availability": "complete",
        "total_input_tokens": 21,
        "uncached_input_tokens": 10,
        "cache_read_input_tokens": 6,
        "cache_write_input_tokens": 5,
        "cache_write_breakdown": [
            {"billing_class": "5m", "tokens": 2},
            {"billing_class": "1h", "tokens": 3},
        ],
        "output_tokens": 9,
        "billing_basis": "token",
        "pricing_revision": "price-v1",
        "provider_receipt_ref": "receipt",
        "billed_cost_microunits": None,
        **changes,
    }


def missing(**changes):
    return usage(
        **{
            "availability": "unavailable",
            "total_input_tokens": None,
            "uncached_input_tokens": None,
            "cache_read_input_tokens": None,
            "cache_write_input_tokens": None,
            "cache_write_breakdown": [],
            "output_tokens": None,
            "provider_receipt_ref": None,
            **changes,
        }
    )


def test_complete_write_classes_count_once_and_return_detached():
    source = usage()
    before = deepcopy(source)
    checked, floor = check_model_usage(source)
    assert checked == before and floor == 21
    checked["cache_write_breakdown"].clear()
    assert source == before


@pytest.mark.parametrize(
    "changes,bound",
    [
        ({}, 21),
        ({"cache_write_breakdown": []}, 21),
        ({"total_input_tokens": None}, 21),
        ({"cache_write_input_tokens": None, "total_input_tokens": None}, 21),
        (
            {
                "cache_write_input_tokens": None,
                "total_input_tokens": None,
                "cache_write_breakdown": [],
            },
            16,
        ),
        (
            {
                "cache_write_input_tokens": None,
                "total_input_tokens": None,
                "cache_write_breakdown": [{"billing_class": "30m", "tokens": 2}],
            },
            18,
        ),
        (
            {
                "uncached_input_tokens": None,
                "total_input_tokens": None,
                "cache_write_breakdown": [],
            },
            11,
        ),
        (
            {
                "uncached_input_tokens": None,
                "cache_write_input_tokens": None,
                "total_input_tokens": 32,
            },
            32,
        ),
        (
            {
                "cache_write_breakdown": [{"billing_class": "12h", "tokens": 1}],
                "billed_cost_microunits": 5,
            },
            21,
        ),
    ],
)
def test_partial_lower_bound_does_not_invent_counters(changes, bound):
    data = usage(availability="partial", **changes)
    assert check_model_usage(data) == (data, bound)


def test_missing_counters_and_zero_are_distinct():
    assert check_model_usage(missing()) == (missing(), None)
    assert check_model_usage(missing(availability="partial", billed_cost_microunits=7))[1] is None
    assert check_model_usage(missing(availability="partial", cache_read_input_tokens=0))[1] == 0


@pytest.mark.parametrize("availability", ["complete", "partial"])
@pytest.mark.parametrize(
    "change",
    [
        {"total_input_tokens": 22},
        {"total_input_tokens": 20},
        {"cache_write_breakdown": [{"billing_class": "5m", "tokens": 6}]},
        {
            "cache_write_breakdown": [
                {"billing_class": "5m", "tokens": 2},
                {"billing_class": "5m", "tokens": 3},
            ]
        },
        {
            "cache_write_breakdown": [
                {"billing_class": "5m", "tokens": 2.0},
                {"billing_class": "1h", "tokens": 3},
            ]
        },
        {"cache_write_breakdown": [{"billing_class": "unknown", "tokens": 5}]},
        {"cache_read_input_tokens": True},
        {"cache_read_input_tokens": 6.0},
        {"billed_cost_microunits": 0.0},
        {"output_tokens": -1},
        {"output_tokens": 9.0},
        {"total_input_tokens": 21.0},
        {"usage_tokens": 21},
    ],
)
def test_contradictions_and_non_integers_are_refused(change, availability):
    with pytest.raises(ValueError):
        check_model_usage(usage(availability=availability, **change))


@pytest.mark.parametrize(
    "data",
    [
        usage(cache_write_breakdown=[]),
        usage(cache_write_breakdown=[{"billing_class": "30m", "tokens": 4}]),
        usage(cache_write_input_tokens=None),
        usage(provider_receipt_ref=None),
        missing(cache_read_input_tokens=0),
        missing(billed_cost_microunits=0),
        usage(availability="partial", total_input_tokens=20, cache_write_input_tokens=None),
        usage(availability="partial", total_input_tokens=10, uncached_input_tokens=None),
        usage(availability="partial", total_input_tokens=None, uncached_input_tokens=2**53 - 1),
        usage(
            availability="partial",
            total_input_tokens=None,
            cache_write_input_tokens=None,
            cache_write_breakdown=[{"billing_class": "1h", "tokens": 2**53 - 1}],
        ),
        usage(availability="partial", total_input_tokens=None, cache_write_input_tokens=1),
    ],
)
def test_impossible_or_incomplete_evidence(data):
    with pytest.raises(ValueError):
        check_model_usage(data)


@pytest.mark.parametrize(
    "change",
    [
        {"total_input_tokens": 15},
        {"billing_basis": "gpu_hour"},
        {"availability": "partial"},
        {"billed_cost_microunits": None},
        {"billed_cost_microunits": 1},
        {"billed_cost_microunits": 0.0},
        {
            "cache_write_input_tokens": 1,
            "total_input_tokens": 17,
            "cache_write_breakdown": [{"billing_class": "5m", "tokens": 1}],
        },
        {"cache_write_breakdown": [{"billing_class": "1h", "tokens": 0}]},
        {"cache_read_input_tokens": 6.0},
        {"output_tokens": False},
    ],
)
def test_controlled_qualification_remains_stricter_than_general_usage(change):
    from ai_support.model_configurations.capability_records import _usage
    from ai_support.model_configurations.qualification_probe import _complete_usage

    data = usage(
        total_input_tokens=16,
        cache_write_input_tokens=0,
        cache_write_breakdown=[],
        billed_cost_microunits=0,
    )
    bounds = dict(max_tokens=25, max_output_tokens=9, max_cost=0)
    assert _complete_usage(data, **bounds) == data
    _usage(data)
    invalid = {**data, **change}
    with pytest.raises(ValueError):
        _complete_usage(invalid, **bounds)
    with pytest.raises(ValueError):
        _usage(invalid)


@pytest.mark.parametrize("limit", ["max_tokens", "max_output_tokens"])
def test_probe_counts_cached_input_against_full_context(limit):
    from ai_support.model_configurations.qualification_probe import _complete_usage

    data = usage(
        total_input_tokens=16,
        cache_write_input_tokens=0,
        cache_write_breakdown=[],
        billed_cost_microunits=0,
    )
    bounds = dict(max_tokens=25, max_output_tokens=9, max_cost=0)
    bounds[limit] -= 1
    with pytest.raises(ValueError):
        _complete_usage(data, **bounds)
