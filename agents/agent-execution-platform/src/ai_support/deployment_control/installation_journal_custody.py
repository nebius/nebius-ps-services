"""Concrete journal HTTP/SDK custody, including uncertain cleanup retention."""

from __future__ import annotations

import asyncio
from contextlib import suppress

import httpx

from ai_support.http_client_custody import AsyncClientOwner
from ai_support.local_operators.custody import _CUSTODY_IO_TIMEOUT, LocalCustody

from .installation_target import InstallationTargetCleanupPending
from .kubernetes_ownership import _tls_bytes


class InstallationJournalCleanupPending(RuntimeError):
    def __init__(self, owner):
        super().__init__("installation_journal_cleanup_unconfirmed")
        self.owner = owner


class _Resolver:
    """Private LocalCustody adapter. Never reopen CA through the OIDC resolver."""

    def __init__(self, runtime, ca, request_gate):
        self._config, self._closed = runtime, False
        self._gate = request_gate
        self._client = httpx.AsyncClient(
            verify=_tls_bytes(ca),
            timeout=3,
            follow_redirects=False,
            trust_env=False,
            event_hooks={"request": [self._admit]},
        )

    async def _admit(self, request):
        budget = request.extensions.pop(_CUSTODY_IO_TIMEOUT)
        if type(budget) is not asyncio.Timeout:
            raise ValueError("installation_custody_request_budget")
        # Original admission owns its fixed operation deadline and actual nested
        # cleanup. The three-second Secret I/O budget starts only after admission.
        # Remove the private carrier before handing the request to the transport.
        budget.reschedule(None)
        try:
            await self._gate(request)
        finally:
            budget.reschedule(asyncio.get_running_loop().time() + 3)


class _Owners:
    def __init__(self, witness):
        self.witness = witness
        self.resolver = self.client = self.storage = None
        self._storage_close = None
        self._witness_close = None
        self.target_owners = []
        self.failures = []

    def __repr__(self):
        return "<PrivateInstallationJournalOwners>"

    def http(self, runtime, ca, request_gate):
        self.resolver = _Resolver(runtime, ca, request_gate)
        self.client = AsyncClientOwner(self.resolver._client, cleanup_seconds=5)
        return LocalCustody(self.resolver)

    def retain(self, error):
        """Compose actual nested observers before outer cleanup can replace errors."""
        pending, seen = [error], set()
        while pending:
            value = pending.pop()
            if value is None or id(value) in seen:
                continue
            seen.add(id(value))
            if isinstance(
                value, (InstallationTargetCleanupPending, InstallationJournalCleanupPending)
            ):
                self.failures.append(value)
                if value.owner is not self and all(
                    value.owner is not owner for owner in self.target_owners
                ):
                    self.target_owners.append(value.owner)
            pending.extend((value.__cause__, value.__context__))

    async def _close_thread(self, attribute, operation):
        task = getattr(self, attribute)
        if task is None or (
            task.done()
            and not task.cancelled()
            and task.exception() is None
            and task.result() is False
        ):
            task = asyncio.create_task(asyncio.to_thread(operation))
            setattr(self, attribute, task)
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
            except BaseException:
                break
        clean = False
        if not task.cancelled():
            with suppress(BaseException):
                clean = task.result() is True
        return clean, cancelled

    async def close(self):
        """Only cleanup; HTTP retains one original task even after completed failure."""
        cancelled, clean = False, True
        if self.resolver is not None:
            self.resolver._closed = True
        if self.client is not None:
            try:
                clean = await self.client.close()
            except asyncio.CancelledError:
                cancelled = True
                clean = self.client.quiet
        for owner in self.target_owners:
            try:
                quiet = await owner.close()
            except asyncio.CancelledError:
                cancelled = True
                quiet = owner.quiet if isinstance(owner, AsyncClientOwner) else False
            except BaseException:
                quiet = False
            clean = quiet is True and clean
        if self.storage is not None:
            quiet, interrupted = await self._close_thread("_storage_close", self.storage.close)
            clean, cancelled = quiet and clean, interrupted or cancelled
        quiet, interrupted = await self._close_thread("_witness_close", self.witness.close)
        clean, cancelled = quiet and clean, interrupted or cancelled
        if cancelled and clean:
            raise asyncio.CancelledError
        return clean
