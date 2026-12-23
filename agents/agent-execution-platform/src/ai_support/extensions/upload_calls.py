"""Join each blocking owner before exposing its result or honoring cancellation."""

from __future__ import annotations

import asyncio

from anyio import CancelScope
from starlette.concurrency import run_in_threadpool


class Calls:
    def __init__(self):
        self.cancelled = False

    async def run(self, function, *args, **kwargs):
        coroutine = run_in_threadpool(function, *args, **kwargs)
        try:
            task = asyncio.create_task(coroutine)
        except BaseException:
            coroutine.close()
            raise
        with CancelScope() as joining:
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    self.cancelled = True
                    # AnyIO delivers cancellation at every await until shielded.
                    # Direct Task.cancel() remains caught by the explicit join.
                    joining.shield = True
                except Exception:
                    if not task.done():
                        raise
                    break
        # The caller must first capture any committed claim/physical outcome,
        # then check cancellation at a point covered by its cleanup owner.
        return task.result()

    def check(self):
        if self.cancelled:
            raise asyncio.CancelledError
