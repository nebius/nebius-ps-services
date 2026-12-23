"""Private fixed-snapshot windows for already authenticated observation readers.

Only the owner supplies the scope, clock, publication head and key. A cursor
locates a scan. It grants no access to an observation or its evidence.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from ai_support.contracts import canonical_json, strict_json
from ai_support.security import seal, unseal

from .inputs import closed, digest, integer, require, scope_values, sha, text
from .records import WorkingStateError, WorkingStateScope

_PURPOSE = "task-observations-v1"


def _instant(value: datetime) -> datetime:
    require(type(value) is datetime and value.tzinfo is UTC and value.fold == 0)
    return value


def _timestamp(raw: str) -> datetime:
    value = _instant(datetime.fromisoformat(text(raw)))
    require(raw == value.isoformat(timespec="microseconds"))
    return value


def _secret(value: bytes) -> None:
    require(type(value) is bytes and len(value) == 32, "authority_unavailable")


def _sequence(value: str) -> int:
    require(type(value) is str and re.fullmatch("[0-9a-f]{16}", value) is not None)
    return integer(int(value, 16), 1)


def _request(raw: bytes) -> dict:
    require(type(raw) is bytes)
    try:
        value = strict_json(raw, max_bytes=16384, max_nodes=3)
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise WorkingStateError("shape_rejected") from None
    require(type(value) is dict and value.keys() <= {"limit", "cursor"})
    if "cursor" in value:
        text(value["cursor"], 2048, private=True)
    return value


@dataclass(frozen=True, slots=True, repr=False)
class ObservationWindow:
    """Internal positions are scan progress, never fields in a public view."""

    binding: str
    limit: int
    high_water: int
    after: int
    opened_at: datetime
    expires_at: datetime

    def __post_init__(self) -> None:
        digest(self.binding)
        integer(self.limit, 1, 50)
        integer(self.after, 0, integer(self.high_water))
        require(_instant(self.opened_at) < _instant(self.expires_at))

    def next_cursor(self, scanned_through: int, *, secret: bytes, now: datetime) -> str | None:
        """Include evaluated hidden rows. Never advance over an undelivered visible item."""
        _secret(secret)
        require(self.opened_at <= _instant(now) < self.expires_at, "authority_unavailable")
        integer(scanned_through, self.after, self.high_water)
        if scanned_through == self.high_water:
            return None
        require(scanned_through > self.after)
        # Fixed widths keep the encrypted length independent of sequence digits.
        return seal(
            secret,
            _PURPOSE,
            {
                "scope": self.binding,
                "head": f"{self.high_water:016x}",
                "after": f"{scanned_through:016x}",
                "issued": now.isoformat(timespec="microseconds"),
                "expires": self.expires_at.isoformat(timespec="microseconds"),
            },
        ).rstrip("=")


@dataclass(frozen=True, slots=True, repr=False)
class ObservationReader:
    """Current owner facts. Always resolve them again before opening a page."""

    scope: WorkingStateScope
    authorization_revision: int
    filter_digest: str
    expires_at: datetime

    def binding(self) -> str:
        return sha(
            canonical_json(
                {
                    "scope": list(scope_values(self.scope)),
                    "authorization_revision": integer(self.authorization_revision),
                    "filters": digest(self.filter_digest),
                }
            )
        )

    def open_page(
        self, raw: bytes, *, secret: bytes, now: datetime, committed_high_water: int
    ) -> ObservationWindow:
        _secret(secret)
        require(_instant(now) < _instant(self.expires_at), "authority_unavailable")
        binding = self.binding()
        head = integer(committed_high_water)
        request = _request(raw)
        limit = integer(request.get("limit", 20), 1, 50)
        if "cursor" not in request:
            return ObservationWindow(binding, limit, head, 0, now, self.expires_at)

        token = request["cursor"]
        try:
            padded = token + "=" * (-len(token) % 4)
            require(base64.urlsafe_b64encode(base64.urlsafe_b64decode(padded)).decode() == padded)
            value = closed(
                unseal(secret, _PURPOSE, padded), {"scope", "head", "after", "issued", "expires"}
            )
            require(value["scope"] == binding)
            high = _sequence(value["head"])
            after = _sequence(value["after"])
            require(after < high <= head)
            expires = _timestamp(value["expires"])
            require(_timestamp(value["issued"]) <= now < expires)
        except (ValueError, TypeError, OverflowError, RecursionError):
            raise WorkingStateError("shape_rejected") from None
        return ObservationWindow(binding, limit, high, after, now, min(expires, self.expires_at))
