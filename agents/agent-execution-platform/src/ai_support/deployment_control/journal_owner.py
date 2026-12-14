"""Finite original journal lifetime and cleanup, without SQL or role selection."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic

from ai_support._protected_key import check_cancelled
from ai_support.contracts import strict_json
from ai_support.local_operators.inputs import require
from ai_support.local_operators.journal import JournalReader, _binding_from_material

from .installation_database_custody import InstallationDatabaseCleanupPending
from .installation_issuer import _joined


class OriginalJournalCleanupPending(InstallationDatabaseCleanupPending):
    def __init__(self, owner):
        RuntimeError.__init__(self, "original_runtime_journal_cleanup_unconfirmed")
        self.owner = owner


class _ReadStorage:
    """Recheck the concrete owner at each actual synchronous GET boundary."""

    def __init__(self, owner):
        self.owner = owner

    def get(self, key, expires, *, version_id=None):
        self.owner.local()
        return self.owner.storage.get(key, self.owner.expires(), version_id=version_id)


class _FiniteJournalOwner(JournalReader):
    def __init__(self, lineage, cancel, expires):
        self.lineage = lineage
        original = lineage.originals.journal
        self.scope, self.binding = original.scope, original.binding
        self.pin = strict_json(original.pin)
        self.storage = lineage.journal.owners.storage
        require(self.storage is not None)
        self.cancel, self.stop = cancel, Event()
        self.expiry = min(expires, datetime.now(UTC) + timedelta(seconds=60))
        self.end = min(lineage.end, monotonic() + (self.expiry - datetime.now(UTC)).total_seconds())
        # Borrowed readback/witness work shares this tighter action lifetime.
        lineage.end = lineage.journal.end = self.end
        self.active, self._action_started = True, False
        self._workers = set()
        self._sql_close = None
        self._refresh_lock = asyncio.Lock()

    def __repr__(self):
        return "<PrivateOriginalJournalOwner>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Journal owners cannot be serialized")

    def local(self):
        require(self.active)
        check_cancelled(self.cancel)
        check_cancelled(self.stop)
        require(monotonic() < self.end and datetime.now(UTC) < self.expiry)
        self.lineage.before_effect()

    def expires(self):
        self.local()
        return min(self.expiry, self.lineage.journal.target.expires_at)

    async def fresh(self):
        async with self._refresh_lock:
            self.local()
            async with asyncio.timeout(max(0, self.end - monotonic())):
                await self.lineage.readback()
                await self.lineage.journal.threaded(self.lineage.completed)
                self.local()
                values = self.binding.values()
                ref = values["credential_secret_ref"]
                async with self.lineage.journal.custody.observe(
                    ref["secret_name"], ref["key"], expected_uid=values["credential_secret_uid"]
                ) as material:
                    require(_binding_from_material(self.binding, material) == self.storage.binding)
                self.local()

    def begin_action(self):
        self.local()
        require(not self._action_started)
        self._action_started = True

    def quiet(self):
        return not self._workers and not self.sql._pending and not self.storage._children._unreaped

    async def threaded(self, operation, *args, **kwargs):
        async def work():
            task = asyncio.current_task()
            self._workers.add(task)
            try:

                def invoke():
                    self.local()
                    return operation(*args, **kwargs)

                return await asyncio.to_thread(invoke)
            finally:
                self._workers.remove(task)

        # A cancellation sets our stop event and joins this actual thread future.
        # It never cancels an awaiter while leaving an SDK invocation unowned.
        return await _joined(work(), self.cancel, self.end, self.stop)

    async def head(self):
        return await self.threaded(self._head, _ReadStorage(self), self.pin, self.expires())

    async def exact(self, reference):
        return await self.threaded(self._exact, _ReadStorage(self), reference, self.expires())

    async def current(self, key):
        return await self.threaded(_ReadStorage(self).get, key, self.expires())

    async def close(self):
        self.active = False
        self.stop.set()
        cancelled = False
        # Normally _joined has already joined every worker. Keep custody if a
        # concurrent cleanup caller arrives while a bounded operation is active.
        for task in tuple(self._workers):
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=5)
            except asyncio.CancelledError:
                cancelled = True
            except TimeoutError:
                if not task.done():
                    return False
            except Exception:
                pass
        if self._workers:
            return False
        if self._sql_close is None:
            self._sql_close = asyncio.create_task(asyncio.to_thread(self.sql.close))
        try:
            await asyncio.wait_for(asyncio.shield(self._sql_close), timeout=5)
        except asyncio.CancelledError:
            cancelled = True
            if not self._sql_close.done():
                return False
        except Exception:
            return False
        if self._sql_close.cancelled() or self._sql_close.exception() is not None:
            return False
        quiet = self._sql_close.result()
        if quiet is False:
            self._sql_close = None
        if cancelled and quiet:
            raise asyncio.CancelledError
        return quiet is True
