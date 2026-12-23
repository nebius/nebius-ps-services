"""Exact UTC ordering of bounded RFC 3339 evidence timestamps."""

import re
from datetime import UTC, datetime

_PUBLIC_TIME = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2})"
    r"(?:\.([0-9]+))?([Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def instant_key(value: str) -> tuple[int, str]:
    """Compare complete public RFC3339 fractions without rounding their bytes."""
    match = _PUBLIC_TIME.fullmatch(value)
    if match is None:
        raise ValueError("Invalid evidence timestamp")
    zone = "+00:00" if match[3] in ("Z", "z") else match[3]
    try:
        local = datetime.fromisoformat(match[1] + zone)
    except ValueError:
        raise ValueError("Invalid evidence timestamp") from None
    # Compute UTC coordinates without overflowing year 1/9999 at an offset.
    delta = local - _EPOCH
    return delta.days * 86400 + delta.seconds, (match[2] or "").rstrip("0")
