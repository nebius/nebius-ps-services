"""Closed platform activation input; no session, receipt or publication authority."""

from typing import Any

from fastapi import HTTPException

from ai_support.contracts import canonical_json
from ai_support.federation_drafts.activation import command as tenant_activation_command

_FIELDS = frozenset({"expected_revision", "expected_active_revision", "test_receipt_id", "reason"})
_WHITESPACE = frozenset(
    "\u0009\u000a\u000b\u000c\u000d\u0020\u0085\u00a0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)


def decode_platform_federation_activate(value: object) -> dict[str, Any]:
    """Return detached exact text; the eventual caller still owns all authorization."""
    if type(value) is not dict or value.keys() != _FIELDS:
        raise ValueError("Platform federation activation rejected")
    reason = value["reason"]
    if (
        type(reason) is not str
        or not 1 <= len(reason) <= 512
        or "\x00" in reason
        or any(0xD800 <= ord(char) <= 0xDFFF for char in reason)
        or all(char in _WHITESPACE for char in reason)
    ):
        raise ValueError("Platform federation activation rejected")
    result = dict(value)
    try:
        tenant_activation_command({key: result[key] for key in _FIELDS - {"reason"}})
        canonical_json(result)
    except (HTTPException, ValueError, TypeError, UnicodeError):
        raise ValueError("Platform federation activation rejected") from None
    return result
