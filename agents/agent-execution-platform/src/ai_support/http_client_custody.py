"""Retain one concrete asynchronous HTTP client cleanup task."""

import asyncio


class AsyncClientOwner:
    def __init__(self, client, *, cleanup_seconds):
        self.client, self.task, self.quiet = client, None, False
        self.cleanup_seconds = cleanup_seconds

    def __repr__(self):
        return "<PrivateAsyncClient>"

    async def close(self):
        """Boundedly observe one retained cleanup task; failure stays uncertain."""
        if self.quiet:
            return True
        if self.task is None:
            # A failed transport close may have detached unresolved connections.
            # Repeating whole-client cleanup cannot prove those owners stopped.
            pending = self.client.__aexit__(None, None, None)
            try:
                self.task = asyncio.create_task(pending)
            except BaseException:
                pending.close()
                return False
        until = asyncio.get_running_loop().time() + self.cleanup_seconds
        cancelled = False
        while not self.task.done():
            remaining = until - asyncio.get_running_loop().time()
            if remaining <= 0:
                return False
            try:
                await asyncio.wait((self.task,), timeout=remaining)
            except asyncio.CancelledError:
                cancelled = True
        try:
            self.task.result()
        except BaseException:
            return False
        self.quiet = True
        if cancelled:
            raise asyncio.CancelledError
        return True
