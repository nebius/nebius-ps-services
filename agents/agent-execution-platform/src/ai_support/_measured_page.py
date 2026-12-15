"""Exact canonical response accounting shared by history and evidence pages."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from ai_support.contracts import canonical_json


def measured_page(
    page: dict,
    measure: Callable[[bytes], int],
    check_time: Callable[[], object],
    *,
    profile: Literal["history", "artifact"],
) -> bytes | None:
    """Return only a fixed point over the complete envelope, including both counters."""
    size, tokens = {
        "history": ("output_bytes", "output_tokens"),
        "artifact": ("utf8_bytes", "tokens_used"),
    }[profile]
    page[size] = page[tokens] = 0
    for _ in range(8):
        raw = canonical_json(page)
        if len(raw) > 16384:
            return None
        count = measure(raw)
        check_time()
        if type(count) is not int or count < 1:
            raise ValueError("invalid_token_measurement")
        if count > 2000:
            return None
        if page[tokens] == count and page[size] == len(raw):
            return raw
        page[tokens], page[size] = count, len(raw)
    return None
