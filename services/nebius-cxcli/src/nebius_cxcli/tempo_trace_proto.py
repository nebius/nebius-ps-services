"""Decode a protobuf Tempo trace into the OTLP JSON shape the delivery check reads.

The Nebius tracing reader answers trace lookups with `application/protobuf`
whatever the request accepts. Only the fields the check needs are decoded:
resource and span string attributes, and each span's trace ID and start time.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

_VARINT, _FIXED64, _BYTES, _FIXED32 = 0, 1, 2, 5
_MAX_DEPTH = 8


def _fields(data: bytes) -> Iterator[tuple[int, int, Any]]:
    """Yield (field number, wire type, value) for one protobuf message."""
    position, size = 0, len(data)
    while position < size:
        key = shift = 0
        while True:
            if position >= size or shift > 63:
                raise ValueError("truncated protobuf field key")
            byte = data[position]
            position += 1
            key |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                break
        number, wire_type = key >> 3, key & 7
        if wire_type == _VARINT:
            value = shift = 0
            while True:
                if position >= size or shift > 63:
                    raise ValueError("truncated protobuf varint")
                byte = data[position]
                position += 1
                value |= (byte & 0x7F) << shift
                shift += 7
                if not byte & 0x80:
                    break
            yield number, wire_type, value
        elif wire_type in (_FIXED64, _FIXED32):
            width = 8 if wire_type == _FIXED64 else 4
            if position + width > size:
                raise ValueError("truncated protobuf fixed value")
            yield number, wire_type, int.from_bytes(data[position : position + width], "little")
            position += width
        elif wire_type == _BYTES:
            length = shift = 0
            while True:
                if position >= size or shift > 63:
                    raise ValueError("truncated protobuf length")
                byte = data[position]
                position += 1
                length |= (byte & 0x7F) << shift
                shift += 7
                if not byte & 0x80:
                    break
            if position + length > size:
                raise ValueError("truncated protobuf bytes")
            yield number, wire_type, data[position : position + length]
            position += length
        else:
            raise ValueError("unsupported protobuf wire type")


def _attributes(messages: list[bytes]) -> list[dict[str, Any]]:
    """Decode repeated KeyValue messages, keeping string values only."""
    result = []
    for message in messages:
        key = value = None
        for number, wire_type, item in _fields(message):
            if number == 1 and wire_type == _BYTES:
                key = item.decode("utf-8")
            elif number == 2 and wire_type == _BYTES:
                for inner, inner_type, text in _fields(item):
                    if inner == 1 and inner_type == _BYTES:
                        value = text.decode("utf-8")
        if key is not None and value is not None:
            result.append({"key": key, "value": {"stringValue": value}})
    return result


def _span(message: bytes) -> dict[str, Any]:
    span: dict[str, Any] = {}
    attributes = []
    for number, wire_type, item in _fields(message):
        if number == 1 and wire_type == _BYTES:
            span["traceId"] = item.hex()
        elif number == 7 and wire_type == _FIXED64:
            span["startTimeUnixNano"] = str(item)
        elif number == 9 and wire_type == _BYTES:
            attributes.append(item)
    span["attributes"] = _attributes(attributes)
    return span


def _resource_spans(message: bytes) -> dict[str, Any]:
    resource_attributes: list[bytes] = []
    scope_spans = []
    for number, wire_type, item in _fields(message):
        if wire_type != _BYTES:
            continue
        if number == 1:
            resource_attributes.extend(
                value for inner, kind, value in _fields(item) if inner == 1 and kind == _BYTES
            )
        elif number == 2:
            scope_spans.append(
                {
                    "spans": [
                        _span(value)
                        for inner, kind, value in _fields(item)
                        if inner == 2 and kind == _BYTES
                    ]
                }
            )
    return {
        "resource": {"attributes": _attributes(resource_attributes)},
        "scopeSpans": scope_spans,
    }


def _is_resource_spans(message: bytes) -> bool:
    """A ResourceSpans holds a resource (1) and scope spans (2) but no nested batch list."""
    try:
        numbers = {number for number, wire_type, _ in _fields(message) if wire_type == _BYTES}
    except ValueError:
        return False
    return 2 in numbers


def decode_tempo_trace(data: bytes, _depth: int = 0) -> dict[str, Any]:
    """Return `{"batches": [...]}` for a Tempo trace, unwrapping the v2 response envelope."""
    if not data or _depth > _MAX_DEPTH:
        raise ValueError("not a Tempo trace")
    batches = [item for number, wire_type, item in _fields(data) if number == 1 and wire_type == 2]
    if not batches:
        raise ValueError("not a Tempo trace")
    if all(_is_resource_spans(item) for item in batches):
        return {"batches": [_resource_spans(item) for item in batches]}
    if len(batches) == 1:
        return decode_tempo_trace(batches[0], _depth + 1)
    raise ValueError("not a Tempo trace")
