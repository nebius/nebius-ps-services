"""Canonical output for size-limited requests with prevalidated fields."""

from io import BytesIO

import rfc8785


class _BoundedBuffer(BytesIO):
    def __init__(self, limit: int, label: str) -> None:
        super().__init__()
        self.limit = limit
        self.label = label

    def write(self, data, /):
        if len(data) > self.limit - self.tell():
            raise ValueError(f"{self.label} exceeds limit")
        return super().write(data)


def bounded_canonical_json(value, *, limit: int, label: str) -> bytes:
    """Use the same JCS encoder as canonical_json, stopping at the first excess write."""
    with _BoundedBuffer(limit, label) as sink:
        try:
            rfc8785.dump(value, sink)
        except (rfc8785.CanonicalizationError, TypeError, UnicodeError) as exc:
            raise ValueError("Unsupported canonical JSON") from exc
        return sink.getvalue()
