"""Arithmetic over canonical ModelUsage evidence. No authorization or settlement."""

from __future__ import annotations

from typing import cast

from ai_support.prompt_cache_contracts import validate_cache_contract
from ai_support.prompt_cache_types import ModelUsage

_MAX = 2**53 - 1


def check_model_usage(value: object) -> tuple[ModelUsage, int | None]:
    """Validate disjoint counters and return a detached record and input lower bound.

    The authoritative total wins when present. Missing categories stay unknown.
    A partial class breakdown contributes only if no aggregate write count exists.
    """
    record = validate_cache_contract("ModelUsage", value)
    total = record["total_input_tokens"]
    uncached = record["uncached_input_tokens"]
    read = record["cache_read_input_tokens"]
    written = record["cache_write_input_tokens"]
    for amount in (
        total,
        uncached,
        read,
        written,
        record["output_tokens"],
        record["billed_cost_microunits"],
    ):
        if amount is not None and type(amount) is not int:
            raise ValueError("Invalid usage counter")

    classes = {}
    for row in record["cache_write_breakdown"]:
        key = row["billing_class"]
        if key in classes or type(row["tokens"]) is not int:
            raise ValueError("Invalid cache write breakdown")
        classes[key] = row["tokens"]
    subtotal = sum(classes.values()) if classes else None
    if written is not None and (subtotal or 0) > written:
        raise ValueError("Cache writes exceed aggregate")
    if record["availability"] == "complete" and (subtotal or 0) != written:
        raise ValueError("Incomplete cache write breakdown")

    categories = (uncached, read, written)
    contributions = (uncached, read, written if written is not None else subtotal)
    known = [count for count in contributions if count is not None]
    floor = sum(known)
    if floor > _MAX or (
        total is not None and (floor > total or (None not in categories and floor != total))
    ):
        raise ValueError("Contradictory input token counts")
    return cast(ModelUsage, record), total if total is not None else (floor if known else None)
