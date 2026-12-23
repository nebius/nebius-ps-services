"""Pure correspondence and arithmetic checks over original provider usage.

Receipt pins are owner assertions, never receipt authentication or permission
to price, settle, release a reservation, or infer a no-charge outcome.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from threading import Event

from jsonschema import Draft202012Validator, ValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from ai_support.contracts import canonical_json, strict_json

_UINT = 9_007_199_254_740_991
_USAGE_BYTES = 65_536
_NODES = 100_000
_SCHEMA_BYTES = 1_493_392
_SCHEMA_SHA = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_COUNTERS = (
    "total_input_tokens",
    "uncached_input_tokens",
    "cache_read_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "billed_cost_microunits",
)


def _fail(code: str) -> None:
    raise ValueError("usage_consistency_" + code) from None


def _cancel(event: Event) -> None:
    if type(event) is not Event:
        _fail("type")
    if event.is_set():
        raise RuntimeError("usage_consistency_cancelled")


def _identifier(value: str, *, sha: bool = False) -> None:
    if type(value) is not str:
        _fail("type")
    if not 1 <= len(value) <= 512 or (sha and _SHA.fullmatch(value) is None):
        _fail("bounds")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        _fail("bounds")


def _uint(value: int | None) -> None:
    if value is not None:
        if type(value) is not int:
            _fail("type")
        if not 0 <= value <= _UINT:
            _fail("bounds")


@dataclass(frozen=True, slots=True, repr=False)
class UsageReceiptPins:
    usage_sha256: str
    provider_receipt_ref: str
    protected_receipt_sha256: str
    pricing_revision: str | None
    billing_basis: str
    authoritative_cost_microunits: int | None

    def __post_init__(self) -> None:
        _validate_pins(self)


def _validate_pins(pins: UsageReceiptPins) -> None:
    if type(pins) is not UsageReceiptPins:
        _fail("type")
    try:
        _identifier(pins.usage_sha256, sha=True)
        _identifier(pins.provider_receipt_ref)
        _identifier(pins.protected_receipt_sha256, sha=True)
        if pins.pricing_revision is not None:
            _identifier(pins.pricing_revision)
        if type(pins.billing_basis) is not str:
            _fail("type")
        if pins.billing_basis not in ("token", "gpu_hour"):
            _fail("bounds")
        _uint(pins.authoritative_cost_microunits)
    except AttributeError:
        _fail("type")


@dataclass(frozen=True, slots=True, repr=False)
class UsageConsistencyCandidate:
    usage_sha256: str
    input_fingerprint: str
    classification: str
    reason_codes: tuple[str, ...]
    known_input_lower_bound: int | None
    known_write_lower_bound: int | None
    reported_total_input_tokens: int | None
    reported_output_tokens: int | None
    accounting_basis: str
    authoritative_cost_microunits: int | None
    qualified_for_runtime: bool = field(default=False, init=False)


def _parse(content: bytes, *, max_bytes: int):
    try:
        return strict_json(content, max_bytes=max_bytes, max_nodes=_NODES)
    except (UnicodeError, json.JSONDecodeError):
        _fail("json")
    except RecursionError:
        _fail("bounds")
    except ValueError as exc:
        # These fixed diagnostics belong to the existing strict JSON owner.
        # Other value failures are structure/number bounds, including Python's
        # integer-digit guard before canonicalization can reject an unsafe int.
        if str(exc) in ("Duplicate JSON member", "Nonfinite JSON") or isinstance(
            exc.__cause__, UnicodeError
        ):
            _fail("json")
        _fail("bounds")


def _schema(schema_bytes: bytes, event: Event):
    if type(schema_bytes) is not bytes:
        _fail("type")
    if (
        len(schema_bytes) != _SCHEMA_BYTES
        or hashlib.sha256(schema_bytes).hexdigest() != _SCHEMA_SHA
    ):
        _fail("schema")
    schema = _parse(schema_bytes, max_bytes=_SCHEMA_BYTES)
    pending = [schema]
    while pending:
        _cancel(event)
        item = pending.pop()
        if type(item) is dict:
            for key in ("$ref", "$dynamicRef"):
                if key in item and (type(item[key]) is not str or not item[key].startswith("#")):
                    _fail("schema")
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
    return Draft202012Validator(
        {"$ref": "#/$defs/ModelUsage", "$defs": schema["$defs"]}, registry=Registry()
    )


def _pins_projection(pins: UsageReceiptPins | None):
    if pins is None:
        return None
    return {
        "usage_sha256": pins.usage_sha256,
        "provider_receipt_ref": pins.provider_receipt_ref,
        "protected_receipt_sha256": pins.protected_receipt_sha256,
        "pricing_revision": pins.pricing_revision,
        "billing_basis": pins.billing_basis,
        "authoritative_cost_microunits": pins.authoritative_cost_microunits,
    }


def _checked_sum(values) -> int:
    total = sum(value for value in values if value is not None)
    if total > _UINT:
        _fail("overflow")
    return total


def _inspect_model_usage(
    *,
    usage_json: bytes,
    receipt_pins: UsageReceiptPins | None,
    schema_bytes: bytes,
    cancel_event: Event,
) -> UsageConsistencyCandidate:
    _cancel(cancel_event)
    validator = _schema(schema_bytes, cancel_event)
    if type(usage_json) is not bytes or (
        receipt_pins is not None and type(receipt_pins) is not UsageReceiptPins
    ):
        _fail("type")
    if not 1 <= len(usage_json) <= _USAGE_BYTES:
        _fail("bounds")
    _cancel(cancel_event)
    usage = _parse(usage_json, max_bytes=_USAGE_BYTES)
    if canonical_json(usage) != usage_json:
        _fail("canonical")
    _cancel(cancel_event)
    try:
        validator.validate(usage)
    except (ValidationError, Unresolvable):
        _fail("schema")
    # Revalidate exact counter types after the original schema. JSON Schema
    # integers may include integral floats; original canonical bytes cannot.
    for name in _COUNTERS:
        _cancel(cancel_event)
        _uint(usage[name])
    if receipt_pins is not None:
        _validate_pins(receipt_pins)
    usage_sha = hashlib.sha256(usage_json).hexdigest()
    if receipt_pins is not None and (
        receipt_pins.usage_sha256 != usage_sha
        or receipt_pins.provider_receipt_ref != usage["provider_receipt_ref"]
        or receipt_pins.pricing_revision != usage["pricing_revision"]
        or receipt_pins.billing_basis != usage["billing_basis"]
        or (
            receipt_pins.authoritative_cost_microunits is not None
            and receipt_pins.authoritative_cost_microunits != usage["billed_cost_microunits"]
        )
    ):
        _fail("pins")
    classes, writes = [], []
    for entry in usage["cache_write_breakdown"]:
        _cancel(cancel_event)
        _uint(entry["tokens"])
        classes.append(entry["billing_class"])
        writes.append(entry["tokens"])
    subtotal = _checked_sum(writes)
    uncached, read, write = (usage[name] for name in _COUNTERS[1:4])
    total = usage["total_input_tokens"]
    write_bound = write if write is not None else subtotal
    input_bound = _checked_sum((uncached, read, write_bound))
    reasons = []
    if total is not None and (
        input_bound > total
        or (all(value is not None for value in (uncached, read, write)) and input_bound != total)
    ):
        reasons.append("PC_INPUT_ACCOUNTING")
    if len(set(classes)) != len(classes):
        reasons.append("PC_WRITE_CLASSES")
    if write is not None and (
        subtotal > write or (usage["availability"] == "complete" and subtotal != write)
    ):
        reasons.append("PC_WRITE_ACCOUNTING")
    amount = receipt_pins.authoritative_cost_microunits if receipt_pins else None
    if reasons:
        basis, amount = "quarantine", None
    elif amount is not None:
        basis = "authoritative_cost"
    elif usage["billing_basis"] == "gpu_hour":
        basis = "capacity_owner"
    elif (
        usage["availability"] == "complete"
        and usage["pricing_revision"] is not None
        and receipt_pins is not None
    ):
        basis = "requires_pinned_prices"
    else:
        basis = "unavailable"
    fingerprint = hashlib.sha256(
        canonical_json(
            {
                "version": 1,
                "kind": "model-usage-consistency-input-v1",
                "value": {
                    "schema_sha256": _SCHEMA_SHA,
                    "usage_sha256": usage_sha,
                    "usage_byte_count": len(usage_json),
                    "receipt_pins": _pins_projection(receipt_pins),
                },
            }
        )
    ).hexdigest()
    _cancel(cancel_event)
    return UsageConsistencyCandidate(
        usage_sha,
        fingerprint,
        "contradictory" if reasons else "consistent",
        tuple(reasons),
        None if reasons else input_bound,
        None if reasons else write_bound,
        total,
        usage["output_tokens"],
        basis,
        amount,
    )
