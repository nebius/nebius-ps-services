"""Bound synchronous DNS work without equating waiter cancellation to completion."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock

import httpx


class ResolverPool:
    """One service-owned pool; submitted and running work share four slots."""

    CAPACITY = 4

    def __init__(self, resolver: Callable[[str], list[str]]):
        self._resolver = resolver
        self._executor = ThreadPoolExecutor(
            max_workers=self.CAPACITY, thread_name_prefix="aep-issuer-dns"
        )
        self._lock = Lock()
        self._pending: set[Future[list[str]]] = set()
        self._closed = False

    @property
    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    def _completed(self, future: Future[list[str]]) -> None:
        # This callback belongs to the concurrent Future, not its cancellable
        # asyncio wrapper. Running DNS therefore retains capacity after timeout.
        with self._lock:
            self._pending.discard(future)

    async def resolve(self, hostname: str) -> list[str]:
        with self._lock:
            if self._closed or len(self._pending) >= self.CAPACITY:
                raise httpx.PoolTimeout("Issuer resolver is unavailable")
            future = self._executor.submit(self._resolver, hostname)
            self._pending.add(future)
        # A completed future invokes callbacks synchronously: do not hold lock.
        future.add_done_callback(self._completed)
        try:
            return await asyncio.wrap_future(future)
        except OSError:
            raise httpx.ConnectError("Issuer resolution failed") from None

    def close(self) -> int:
        """Stop admission; report residual jobs without waiting for running DNS."""
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
        return self.pending_count
