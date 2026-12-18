"""Usage correspondence proofs only; no receipt authentication or settlement."""

from __future__ import annotations

import hashlib
import json
import traceback
from dataclasses import FrozenInstanceError, asdict, replace
from pathlib import Path
from threading import Event

import pytest

from ai_support import model_usage_consistency as kernel
from ai_support.contracts import canonical_json
from ai_support.model_usage_consistency import UsageReceiptPins, _inspect_model_usage

_MAX = 9_007_199_254_740_991
_SCHEMA_SHA = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"


@pytest.fixture(scope="module")
def schema():
    raw = (Path(__file__).parents[2] / "docs/contracts/schemas/domain.schema.json").read_bytes()
    assert len(raw) == 1_493_392
    assert hashlib.sha256(raw).hexdigest() == _SCHEMA_SHA
    return raw


def usage(**changes):
    value = {
        "availability": "complete",
        "total_input_tokens": 100,
        "uncached_input_tokens": 60,
        "cache_read_input_tokens": 30,
        "cache_write_input_tokens": 10,
        "cache_write_breakdown": [
            {"billing_class": "30m", "tokens": 4},
            {"billing_class": "12h", "tokens": 6},
        ],
        "output_tokens": 7,
        "billing_basis": "token",
        "pricing_revision": "price-v1",
        "provider_receipt_ref": "receipt-one",
        "billed_cost_microunits": 23,
    }
    return {**value, **changes}


def partial(**changes):
    value = usage(
        availability="partial",
        total_input_tokens=None,
        uncached_input_tokens=None,
        cache_read_input_tokens=None,
        cache_write_input_tokens=None,
        cache_write_breakdown=[],
        output_tokens=None,
        billed_cost_microunits=None,
    )
    return {**value, **changes}


def pins(value, *, amount=None):
    return UsageReceiptPins(
        hashlib.sha256(canonical_json(value)).hexdigest(),
        value["provider_receipt_ref"],
        "a" * 64,
        value["pricing_revision"],
        value["billing_basis"],
        amount,
    )


def inspect(schema, value, receipt=None, *, raw=None, event=None):
    return _inspect_model_usage(
        usage_json=canonical_json(value) if raw is None else raw,
        receipt_pins=receipt,
        schema_bytes=schema,
        cancel_event=Event() if event is None else event,
    )


def fails(code):
    return pytest.raises(ValueError, match="^usage_consistency_" + code + "$")


def test_complete_input_preserves_original_counters_and_does_not_double_count_writes(schema):
    value = usage()
    result = inspect(schema, value)
    assert result.classification == "consistent" and result.reason_codes == ()
    assert result.known_input_lower_bound == 100 and result.known_write_lower_bound == 10
    assert result.reported_total_input_tokens == 100 and result.reported_output_tokens == 7
    assert result.accounting_basis == "unavailable"
    assert result.authoritative_cost_microunits is None
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("total", [99, 101])
def test_all_known_categories_require_exact_total_even_when_partial(schema, total):
    result = inspect(schema, usage(availability="partial", total_input_tokens=total))
    assert result.reason_codes == ("PC_INPUT_ACCOUNTING",)
    assert result.classification == "contradictory"
    assert result.known_input_lower_bound is result.known_write_lower_bound is None
    assert result.reported_total_input_tokens == total
    assert result.accounting_basis == "quarantine"


@pytest.mark.parametrize(
    "availability,codes",
    [
        ("complete", ("PC_WRITE_ACCOUNTING",)),
        ("partial", ()),
    ],
)
def test_complete_vs_partial_write_breakdown_underfill(schema, availability, codes):
    result = inspect(
        schema,
        usage(
            availability=availability,
            cache_write_breakdown=[{"billing_class": "30m", "tokens": 4}],
        ),
    )
    assert result.reason_codes == codes


def test_simultaneous_contradictions_have_fixed_order_and_quarantine_pinned_cost(schema):
    value = usage(
        total_input_tokens=99,
        cache_write_breakdown=[
            {"billing_class": "30m", "tokens": 10},
            {"billing_class": "30m", "tokens": 1},
        ],
    )
    result = inspect(schema, value, pins(value, amount=23))
    assert result.reason_codes == (
        "PC_INPUT_ACCOUNTING",
        "PC_WRITE_CLASSES",
        "PC_WRITE_ACCOUNTING",
    )
    assert result.accounting_basis == "quarantine"
    assert result.known_input_lower_bound is result.known_write_lower_bound is None
    assert result.authoritative_cost_microunits is None
    assert result.reported_output_tokens == 7


@pytest.mark.parametrize(
    "total,codes",
    [
        (8, ("PC_INPUT_ACCOUNTING",)),
        (9, ()),
        (10, ()),
        (None, ()),
    ],
)
def test_unknown_write_uses_partial_breakdown_as_lower_bound(schema, total, codes):
    value = partial(
        uncached_input_tokens=2,
        cache_read_input_tokens=3,
        total_input_tokens=total,
        cache_write_breakdown=[{"billing_class": "provider_managed", "tokens": 4}],
    )
    result = inspect(schema, value)
    assert result.reason_codes == codes
    assert result.reported_total_input_tokens == total and result.reported_output_tokens is None
    assert result.known_input_lower_bound == (None if codes else 9)
    assert result.known_write_lower_bound == (None if codes else 4)
    assert result.accounting_basis == ("quarantine" if codes else "unavailable")


def test_unknown_reported_counts_never_become_zero_counters(schema):
    for availability in ("partial", "unavailable"):
        result = inspect(schema, partial(availability=availability))
        assert result.known_input_lower_bound == result.known_write_lower_bound == 0
        assert result.reported_total_input_tokens is result.reported_output_tokens is None
        assert result.authoritative_cost_microunits is None
        assert result.accounting_basis == "unavailable"


def test_zero_writes_empty_breakdown_and_partial_positive_writes(schema):
    value = usage(total_input_tokens=90, cache_write_input_tokens=0, cache_write_breakdown=[])
    assert inspect(schema, value).reason_codes == ()
    result = inspect(schema, partial(cache_write_input_tokens=10))
    assert result.reason_codes == () and result.known_write_lower_bound == 10
    duplicate = partial(
        cache_write_breakdown=[
            {"billing_class": "5m", "tokens": 0},
            {"billing_class": "5m", "tokens": 0},
        ]
    )
    assert inspect(schema, duplicate).reason_codes == ("PC_WRITE_CLASSES",)


def test_every_write_class_is_allowed_and_original_order_is_fingerprinted(schema):
    breakdown = [
        {"billing_class": name, "tokens": 2}
        for name in (
            "30m",
            "12h",
            "5m",
            "1h",
            "provider_managed",
        )
    ]
    first = inspect(schema, usage(cache_write_breakdown=breakdown))
    second = inspect(schema, usage(cache_write_breakdown=list(reversed(breakdown))))
    assert first.reason_codes == second.reason_codes == ()
    assert first.input_fingerprint != second.input_fingerprint


@pytest.mark.parametrize(
    "value",
    [
        partial(uncached_input_tokens=_MAX, cache_read_input_tokens=1),
        partial(
            cache_write_breakdown=[
                {"billing_class": "30m", "tokens": _MAX},
                {"billing_class": "1h", "tokens": 1},
            ]
        ),
        usage(
            cache_write_input_tokens=0,
            cache_write_breakdown=[
                {"billing_class": "30m", "tokens": _MAX},
                {"billing_class": "1h", "tokens": 1},
            ],
        ),
    ],
)
def test_arbitrary_precision_derived_overflow_is_not_an_ordinary_result(schema, value):
    with fails("overflow"):
        inspect(schema, value)


def test_exact_safe_integer_lower_bound_is_retained(schema):
    result = inspect(schema, partial(uncached_input_tokens=_MAX))
    assert result.known_input_lower_bound == _MAX


@pytest.mark.parametrize(
    "field,value",
    [
        ("availability", "estimated"),
        ("billing_basis", "request"),
        ("total_input_tokens", True),
        ("output_tokens", False),
        ("billed_cost_microunits", -1),
        ("provider_receipt_ref", None),
        ("cache_read_input_tokens", None),
        ("pricing_revision", ""),
        ("pricing_revision", "x" * 513),
        ("cache_write_breakdown", [{"billing_class": "unknown", "tokens": 0}]),
        ("cache_write_breakdown", [{"billing_class": "30m", "tokens": True}]),
        ("cache_write_breakdown", [{"billing_class": "30m", "tokens": 0, "extra": 1}]),
        ("cache_write_breakdown", [{"billing_class": "30m", "tokens": 0}] * 6),
        ("extra", "content-must-not-leak"),
    ],
)
def test_original_model_usage_schema_is_authoritative(schema, field, value):
    with fails("schema"):
        inspect(schema, usage(**{field: value}))


@pytest.mark.parametrize(
    "field",
    [
        "total_input_tokens",
        "uncached_input_tokens",
        "cache_read_input_tokens",
        "cache_write_input_tokens",
        "output_tokens",
        "billed_cost_microunits",
        "cache_write_breakdown",
    ],
)
def test_unavailable_rejects_every_counter_and_write_observation(schema, field):
    value = [{"billing_class": "30m", "tokens": 0}] if field == "cache_write_breakdown" else 0
    with fails("schema"):
        inspect(schema, partial(availability="unavailable", **{field: value}))


def test_all_public_fields_are_required(schema):
    value = usage()
    for field in value:
        with fails("schema"):
            inspect(schema, {key: item for key, item in value.items() if key != field})


@pytest.mark.parametrize("raw", [b"\xff", b"{", b'{"a":1,"a":2}', b"NaN", b"Infinity"])
def test_json_syntax_encoding_and_duplicate_members_are_fixed_errors(schema, raw):
    with fails("json"):
        inspect(schema, None, raw=raw)


def test_noncanonical_equivalent_json_is_refused(schema):
    value = usage()
    for raw in (
        json.dumps(value).encode(),
        b" " + canonical_json(value),
        canonical_json(value) + b"\n",
    ):
        with fails("canonical"):
            inspect(schema, value, raw=raw)
    raw = canonical_json(value).replace(b'"output_tokens":7', b'"output_tokens":7.0')
    with fails("canonical"):
        inspect(schema, value, raw=raw)


def test_byte_depth_and_node_envelopes_precede_schema_traversal(schema):
    for raw in (b"", b" " * 65_537, b"[" * 33 + b"0" + b"]" * 33, b"[" + b"0," * 100_000 + b"0]"):
        with fails("bounds"):
            inspect(schema, None, raw=raw)
    with fails("canonical"):
        inspect(schema, None, raw=b" " * 65_534 + b"{}")
    for raw in (b"0", b"[" * 32 + b"0" + b"]" * 32):
        with fails("schema"):
            inspect(schema, None, raw=raw)


@pytest.mark.parametrize("number", [b"9007199254740992", b"9" * 5000])
def test_out_of_range_original_integer_is_not_rounded(schema, number):
    raw = canonical_json(usage()).replace(b'"output_tokens":7', b'"output_tokens":' + number)
    with fails("bounds"):
        inspect(schema, None, raw=raw)


@pytest.mark.parametrize("changed", [b"", b"{}", b"x" * 1_493_392])
def test_schema_original_byte_pin_is_mandatory(schema, changed):
    with fails("schema"):
        inspect(changed, usage())


def test_external_schema_reference_cannot_be_supplied(schema):
    changed = schema.replace(b'"#/$defs/CacheWriteUsage"', b'"https://example.test/external"', 1)
    assert changed != schema
    with fails("schema"):
        inspect(changed, usage())


@pytest.mark.parametrize(
    "field,value",
    [
        ("usage_sha256", "b" * 64),
        ("provider_receipt_ref", "other-receipt"),
        ("billing_basis", "gpu_hour"),
        ("pricing_revision", "other-prices"),
        ("pricing_revision", None),
        ("authoritative_cost_microunits", 24),
    ],
)
def test_independent_receipt_correspondence_swaps_fail(schema, field, value):
    record = usage()
    with fails("pins"):
        inspect(schema, record, replace(pins(record, amount=23), **{field: value}))


def test_pins_need_nonnull_usage_reference_and_nonnull_matching_claimed_cost(schema):
    record = partial(provider_receipt_ref=None)
    receipt = replace(
        pins(usage()), usage_sha256=hashlib.sha256(canonical_json(record)).hexdigest()
    )
    with fails("pins"):
        inspect(schema, record, receipt)
    record = partial()
    with fails("pins"):
        inspect(schema, record, pins(record, amount=0))


@pytest.mark.parametrize(
    "availability,billing,amount,expected",
    [
        ("complete", "token", None, "requires_pinned_prices"),
        ("partial", "token", None, "unavailable"),
        ("complete", "gpu_hour", None, "capacity_owner"),
        ("partial", "gpu_hour", None, "capacity_owner"),
        ("partial", "token", 23, "authoritative_cost"),
        ("complete", "gpu_hour", 23, "authoritative_cost"),
        ("partial", "gpu_hour", 0, "authoritative_cost"),
    ],
)
def test_accounting_precedence_preserves_null_and_zero_cost(
    schema, availability, billing, amount, expected
):
    value = usage(
        availability=availability,
        billing_basis=billing,
        billed_cost_microunits=amount if amount is not None else 23,
    )
    result = inspect(schema, value, pins(value, amount=amount))
    assert result.accounting_basis == expected
    assert result.authoritative_cost_microunits == amount
    assert result.qualified_for_runtime is False


def test_complete_pricing_precondition_requires_both_price_identity_and_receipt(schema):
    value = usage(pricing_revision=None)
    assert inspect(schema, value, pins(value)).accounting_basis == "unavailable"
    assert inspect(schema, usage()).accounting_basis == "unavailable"
    value = partial(availability="unavailable", billing_basis="gpu_hour")
    assert inspect(schema, value).accounting_basis == "capacity_owner"


def test_exact_fingerprint_covers_all_receipt_fields_and_original_bytes(schema):
    value = usage()
    receipt = pins(value)
    raw = canonical_json(value)
    expected = {
        "version": 1,
        "kind": "model-usage-consistency-input-v1",
        "value": {
            "schema_sha256": _SCHEMA_SHA,
            "usage_sha256": hashlib.sha256(raw).hexdigest(),
            "usage_byte_count": len(raw),
            "receipt_pins": asdict(receipt),
        },
    }
    result = inspect(schema, value, receipt)
    assert result.input_fingerprint == hashlib.sha256(canonical_json(expected)).hexdigest()
    swapped = inspect(schema, value, replace(receipt, protected_receipt_sha256="b" * 64))
    assert swapped.classification == "consistent"  # The receipt's owner must authenticate it.
    assert swapped.input_fingerprint != result.input_fingerprint
    assert inspect(schema, value).input_fingerprint != result.input_fingerprint
    assert (
        inspect(schema, value, pins(value, amount=23)).input_fingerprint != result.input_fingerprint
    )


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("usage_sha256", "A" * 64, "bounds"),
        ("protected_receipt_sha256", "x", "bounds"),
        ("provider_receipt_ref", "", "bounds"),
        ("provider_receipt_ref", "x" * 513, "bounds"),
        ("pricing_revision", [], "type"),
        ("billing_basis", "other", "bounds"),
        ("authoritative_cost_microunits", True, "type"),
        ("authoritative_cost_microunits", _MAX + 1, "bounds"),
    ],
)
def test_receipt_exact_types_bounds_and_tampered_records_are_revalidated(
    schema, field, value, code
):
    receipt = pins(usage())
    with fails(code):
        replace(receipt, **{field: value})
    object.__setattr__(receipt, field, value)
    with fails(code):
        inspect(schema, usage(total_input_tokens=0), receipt)


def test_mutable_and_subclass_inputs_cannot_execute_caller_methods(schema):
    class EvilBytes(bytes):
        def __len__(self):
            raise AssertionError("caller method executed")

    for raw in (bytearray(b"{}"), memoryview(b"{}"), EvilBytes(b"{}")):
        with fails("type"):
            inspect(schema, None, raw=raw)
    with fails("type"):
        inspect(bytearray(schema), usage())
    with fails("type"):
        inspect(schema, usage(), {})
    with fails("type"):
        inspect(schema, usage(), object.__new__(UsageReceiptPins))


def test_cancel_before_parsing_during_collection_and_before_return(schema, monkeypatch):
    event = Event()
    event.set()
    with pytest.raises(RuntimeError, match="^usage_consistency_cancelled$"):
        inspect(b"bad schema", None, raw=b"not JSON", event=event)
    event.clear()
    original_is_set = Event.is_set
    reads = 0

    def cancel_during_walk(self):
        nonlocal reads
        reads += 1
        return reads >= 4 or original_is_set(self)

    with monkeypatch.context() as patch:
        patch.setattr(Event, "is_set", cancel_during_walk)
        with pytest.raises(RuntimeError, match="^usage_consistency_cancelled$"):
            inspect(schema, usage(), event=event)
    original_canonical = kernel.canonical_json

    def cancel_after_fingerprint(value):
        encoded = original_canonical(value)
        if type(value) is dict and value.get("kind") == "model-usage-consistency-input-v1":
            event.set()
        return encoded

    monkeypatch.setattr(kernel, "canonical_json", cancel_after_fingerprint)
    with pytest.raises(RuntimeError, match="^usage_consistency_cancelled$"):
        inspect(schema, usage(), event=event)


def test_immutable_sanitized_results_never_retain_mutable_usage(schema):
    value = usage()
    receipt = pins(value)
    result = inspect(schema, value, receipt)
    before = asdict(result)
    value["cache_write_breakdown"].clear()
    assert asdict(result) == before and type(result.reason_codes) is tuple
    for record in (receipt, result):
        assert not hasattr(record, "__dict__") and "receipt-one" not in repr(record)
        with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
            record.extra = "not allowed"
    with pytest.raises(FrozenInstanceError):
        result.qualified_for_runtime = True


def test_fixed_error_hides_schema_exception_content(schema):
    marker = "private-usage-content-must-not-leak"
    value = usage(extra=marker)
    with fails("schema") as caught:
        inspect(schema, value)
    assert marker not in "".join(traceback.format_exception(caught.value))
    assert caught.value.__suppress_context__ is True
