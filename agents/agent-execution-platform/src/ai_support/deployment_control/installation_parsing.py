"""Bounded render parsing and exact quantities; no target observation or apply authority."""

from __future__ import annotations

import re
from decimal import Decimal

import yaml

from ai_support.contracts import canonical_json
from ai_support.release_archives import _ChartLoader

_LIMIT = 16 * 1024**2


def parse_render(raw: bytes, *, expected_count: int) -> tuple[dict, ...]:
    if type(expected_count) is not int or not 1 <= expected_count <= 5000:
        raise ValueError("installation_render_count")
    if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
        raise ValueError("installation_render_limit")
    depth = count = 0
    for index, event in enumerate(yaml.parse(raw, Loader=_ChartLoader)):
        if (
            index >= 100000
            or isinstance(event, yaml.AliasEvent)
            or getattr(event, "anchor", None) is not None
        ):
            raise ValueError("installation_render_limit")
        if isinstance(event, yaml.DocumentStartEvent):
            count += 1
        if isinstance(event, (yaml.MappingStartEvent, yaml.SequenceStartEvent)):
            depth += 1
        elif isinstance(event, (yaml.MappingEndEvent, yaml.SequenceEndEvent)):
            depth -= 1
        if depth > 32 or count > expected_count:
            raise ValueError("installation_render_limit")
    objects = tuple(yaml.load_all(raw, Loader=_ChartLoader))
    if len(objects) != expected_count or any(type(value) is not dict for value in objects):
        raise ValueError("installation_render_count")
    # Reject non-JSON scalar extensions and non-finite values before comparison.
    canonical_json(list(objects))
    return objects


def parse_quantity(value: object) -> Decimal:
    if type(value) is not str or len(value) > 96:
        raise ValueError("installation_quantity")
    match = re.fullmatch(
        r"([+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))((?:[eE][+-]?[0-9]{1,3})|(?:[KMGTPE]i)|[numkKMGTPE]?)",
        value,
    )
    if match is None:
        raise ValueError("installation_quantity")
    number, suffix = match.groups()
    decimal = {
        "": 0,
        "n": -9,
        "u": -6,
        "m": -3,
        "k": 3,
        "K": 3,
        "M": 6,
        "G": 9,
        "T": 12,
        "P": 15,
        "E": 18,
    }
    if suffix in decimal:
        exponent, base = decimal[suffix], 10
    elif suffix.endswith("i"):
        exponent, base = ("KMGTPE".index(suffix[0]) + 1) * 10, 2
    else:
        exponent, base = int(suffix[1:]), 10
    # The finite input bound and integer exponent avoid float/rounding equality.
    from decimal import localcontext

    with localcontext() as context:
        context.prec = 1024
        return Decimal(number) * (Decimal(base) ** exponent)
