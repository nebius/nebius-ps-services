"""One bounded immutable capture of the current packaged permission vocabulary."""

from ai_support.contracts import DATA, strict_json

_LIMIT = 1024 * 1024


def capture_current_catalog() -> bytes:
    """Capture the fixed current resource without canonicalizing its raw bytes."""
    try:
        with (DATA / "current-human-access.json").open("rb") as stream:
            raw = stream.read(_LIMIT + 1)
    except OSError:
        raise ValueError("human_access_catalog_resource") from None
    if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
        raise ValueError("human_access_catalog_bytes")
    try:
        value = strict_json(raw, max_bytes=_LIMIT)
        if type(value) is not dict:
            raise ValueError
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise ValueError("human_access_catalog_json") from None
    return raw
