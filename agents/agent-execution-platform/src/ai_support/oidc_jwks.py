"""Bounded callback-only JWKS retention for one asyncio event loop.

Callers approve the exact profile/endpoint and enforce transport deadlines and
response-size limits. This cache validates the key-set envelope; signature and
algorithm qualification remain with the token verifier. No network is opened.
"""

from __future__ import annotations

import asyncio
import copy
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

MAX_ENTRIES = 64
MAX_KEYS = 32
TTL_SECONDS = 300.0
COOLDOWN_SECONDS = 30.0

type Document = dict[str, Any]
type Fetch = Callable[[], Awaitable[object]]


@dataclass
class _Entry:
    document: Document | None = None
    kids: frozenset[str] = field(default_factory=frozenset)
    expires_at: float = 0.0
    retry_at: float = 0.0
    task: asyncio.Task[None] | None = None

    def pending(self) -> bool:
        return self.task is not None and not self.task.done()


def _valid_kid(kid: object) -> bool:
    return isinstance(kid, str) and 1 <= len(kid) <= 512


def _document(value: object) -> tuple[Document, frozenset[str]]:
    if not isinstance(value, dict):
        raise ValueError("Invalid JWKS document")
    keys = value.get("keys")
    if not isinstance(keys, list) or not 1 <= len(keys) <= MAX_KEYS:
        raise ValueError("Invalid JWKS key count")
    kids: set[str] = set()
    for key in keys:
        if not isinstance(key, dict):
            raise ValueError("Invalid JWKS key")
        kid = key.get("kid")
        if not isinstance(kid, str) or not _valid_kid(kid) or kid in kids:
            raise ValueError("Invalid or ambiguous JWKS key identity")
        kids.add(kid)
    return copy.deepcopy(value), frozenset(kids)


class JWKSCache:
    """Retain at most 64 pending, positive or negative identity records.

    TTL starts on successful completion. Every completed attempt, including a
    failure, protects its record from refresh and eviction for 30 seconds.
    Pending work always owns its slot, even after all waiters are cancelled.
    """

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._entries: dict[tuple[str, str], _Entry] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._closed = False
        self._closing: asyncio.Task[None] | None = None

    def _bind_loop(self) -> None:
        loop = asyncio.get_running_loop()
        if self._loop is None:
            self._loop = loop
        elif self._loop is not loop:
            raise ValueError("JWKS cache belongs to another event loop")

    async def get(
        self,
        *,
        profile_digest: str,
        endpoint: str,
        kid: str,
        fetch: Fetch,
    ) -> Document:
        """Return a detached fresh key set containing the exact requested kid.

        Waiter cancellation never cancels the owned callback. A refresh first
        invalidates the previous document, so failures cannot expose old keys.
        """
        self._bind_loop()
        if self._closed:
            raise ValueError("JWKS cache is closed")
        if (
            not isinstance(profile_digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", profile_digest) is None
            or not isinstance(endpoint, str)
            or not endpoint
            or not _valid_kid(kid)
        ):
            raise ValueError("Invalid JWKS lookup identity")

        identity = (profile_digest, endpoint)
        now = self._clock()
        entry = self._entries.get(identity)
        if entry is None:
            if len(self._entries) >= MAX_ENTRIES:
                victim = next(
                    (
                        key
                        for key, candidate in self._entries.items()
                        if not candidate.pending() and now >= candidate.retry_at
                    ),
                    None,
                )
                if victim is None:
                    raise ValueError("JWKS cache is saturated")
                del self._entries[victim]
            entry = _Entry()
            self._entries[identity] = entry

        # No await occurs during admission or assignment of the shared owner.
        # Therefore every concurrent caller sees the same task on this loop.
        if not entry.pending():
            if entry.document is not None and now < entry.expires_at and kid in entry.kids:
                return copy.deepcopy(entry.document)
            if now < entry.retry_at:
                raise ValueError("JWKS refresh is cooling down")
            entry.document = None
            entry.kids = frozenset()
            entry.expires_at = 0.0
            entry.retry_at = now + COOLDOWN_SECONDS
            entry.task = asyncio.create_task(self._refresh(entry, fetch))

        task = entry.task
        assert task is not None
        await asyncio.shield(task)
        # Recheck at use, not only at fetch completion. A newer refresh, close,
        # eviction or a delayed waiter must not accept superseded evidence.
        if (
            self._closed
            or self._entries.get(identity) is not entry
            or entry.pending()
            or entry.document is None
            or self._clock() >= entry.expires_at
            or kid not in entry.kids
        ):
            raise ValueError("Fresh JWKS key unavailable")
        return copy.deepcopy(entry.document)

    async def _refresh(self, entry: _Entry, fetch: Fetch) -> None:
        try:
            document, kids = _document(await fetch())
            if not self._closed:
                entry.document = document
                entry.kids = kids
                entry.expires_at = self._clock() + TTL_SECONDS
        except (Exception, asyncio.CancelledError):
            # The record, not an exception containing transport details, holds
            # the negative result. Orphaned fetches never leak task exceptions.
            entry.document = None
            entry.kids = frozenset()
            entry.expires_at = 0.0
        finally:
            entry.retry_at = self._clock() + COOLDOWN_SECONDS

    async def close(self) -> None:
        """Reject admission and reconcile all owned callbacks before returning.

        A callback that defers cancellation keeps shutdown pending. Cancelling
        a close waiter leaves the shared shutdown task available to await again.
        """
        self._bind_loop()
        if self._closing is None:
            self._closed = True
            tasks = tuple(entry.task for entry in self._entries.values() if entry.pending())
            self._closing = asyncio.create_task(self._drain(tasks))
        await asyncio.shield(self._closing)

    async def _drain(self, tasks: tuple[asyncio.Task[None] | None, ...]) -> None:
        owned = [task for task in tasks if task is not None]
        for task in owned:
            task.cancel()
        await asyncio.gather(*owned, return_exceptions=True)
        self._entries.clear()
