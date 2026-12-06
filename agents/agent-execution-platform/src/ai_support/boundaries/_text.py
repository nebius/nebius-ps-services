"""Shared pure secret-text rules; no extraction, output or authority claims."""

from __future__ import annotations

import re

_SECRET = re.compile(
    r"""(?ix)(?<![\w])(?:api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|passwd|client[_-]?secret|secret[_-]?key)["']?\s*[:=]\s*["']?([^\s,"';}\r\n]+)"""
)
_PRIVATE_KEY = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")


def contains_secret(text: str) -> bool:
    """Apply the existing boundary scanner's markers and reference exceptions."""
    if _PRIVATE_KEY.search(text):
        return True
    for match in _SECRET.finditer(text):
        value = match.group(1)
        reference = value.startswith(("<", "${", "secret:", "secret://"))
        if not reference and value.lower() not in {"null", "none", "placeholder"}:
            return True
    return False
