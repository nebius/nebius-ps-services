"""Original-bound runtime authentication lifetime; no installer authority."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from time import monotonic

from ai_support._protected_key import check_cancelled
from ai_support.contracts import strict_json
from ai_support.local_operators.common import ArgonPool, CapacityRefused
from ai_support.local_operators.inputs import require
from ai_support.local_operators.runtime_transaction_io import (
    RuntimeAuthenticationChildOwner,
    RuntimeAuthenticationObservation,
)
from ai_support.local_operators.runtime_transactions import validate_action

from .chart_preview import _private_directory
from .installation_database_custody import InstallationDatabaseCleanupPending
from .installation_issuer import _joined
from .installation_local_key import borrow_original_local_key
from .installation_local_key_custody import LocalKeyOwners
from .runtime_observation import _borrow_original_runtime


class OriginalAuthenticationCleanupPending(InstallationDatabaseCleanupPending):
    def __init__(self, owner):
        RuntimeError.__init__(self, "original_local_authentication_cleanup_unconfirmed")
        self.owner = owner


class _AuthenticationOwner:
    """Own SQL, factor HTTP and Argon work; borrow the retained lineage/key."""

    def __init__(self, lineage, key, directory, cancel, expires):
        original = lineage.originals.journal
        require(
            key.scope == original.scope.key()
            and key._owner.authority.raw == original.installation.raw
            and key._owner.binding["profile_sha256"] == original.scope.profile_sha256
        )
        self.lineage, self.key = lineage, key
        self.scope, self.profile = original.scope, strict_json(original.profile)
        self.cancel, self.expires = cancel, expires
        self.end = min(lineage.end, key._owner.end)
        self.stop = Event()
        self.active = True
        self._action_started = False
        self.http = LocalKeyOwners()
        self.custody = None
        self.argon = None
        self._sql_close = self._argon_close = None
        self._refresh_lock = asyncio.Lock()
        sql_directory = directory / "sql"
        sql_directory.mkdir(mode=0o700)
        self.sql = RuntimeAuthenticationChildOwner(sql_directory)

    def __repr__(self):
        return "<PrivateOriginalLocalAuthenticationOwner>"

    def local(self):
        require(self.active)
        check_cancelled(self.cancel)
        check_cancelled(self.stop)
        require(monotonic() < self.end and datetime.now(UTC) < self.expires)
        self.key._owner.live()
        self.lineage.before_effect()

    async def fresh(self):
        async with self._refresh_lock:
            require(self.active)
            check_cancelled(self.cancel)
            check_cancelled(self.stop)
            require(monotonic() < self.end and datetime.now(UTC) < self.expires)
            await self.key.refresh()
            await self.lineage.readback()
            await self.lineage.journal.threaded(self.lineage.completed)
            self.local()

    async def request_gate(self, request):
        require(request.method == "GET")
        # Actual factor-request boundary, after token acquisition/request construction.
        await self.fresh()
        self.local()

    async def open(self):
        await self.fresh()
        self.custody = self.http.http(
            self.lineage.runtime, self.lineage.originals.journal.ca, self.request_gate
        )
        await self.http.resolver._client.__aenter__()
        self.argon = ArgonPool()

    def begin_action(self):
        self.local()
        require(not self._action_started)
        self._action_started = True

    async def call(self, action, **data):
        require(self._action_started)
        validate_action(action, data)
        try:
            await self.fresh()
            target = min(self.key._owner.target_expiry, self.lineage.journal.target.expires_at)
            end = min(self.end, monotonic() + (target - datetime.now(UTC)).total_seconds())
            self.local()
            observed = await _joined(
                asyncio.to_thread(
                    self.sql.run,
                    strict_json(self.lineage.payload_raw),
                    action,
                    data,
                    self.lineage.inputs.password,
                    self.lineage.originals.ca,
                    end,
                    self.stop,
                ),
                self.cancel,
                end,
                self.stop,
            )
            require(type(observed) is RuntimeAuthenticationObservation)
            if not observed.local_quiescent:
                raise OriginalAuthenticationCleanupPending(self)
            self.local()
            if observed.state == "capacity":
                raise CapacityRefused("Local authentication capacity unavailable")
            require(observed.state == "completed" and observed.result is not None)
            return observed.result
        except BaseException:
            self.stop.set()
            raise

    async def factor(self, function, *args):
        self.local()
        result = await _joined(self.argon.run(function, *args), self.cancel, self.end)
        self.local()
        return result

    async def _close_thread(self, field, operation):
        task = getattr(self, field)
        if task is None:
            task = asyncio.create_task(asyncio.to_thread(operation))
            setattr(self, field, task)
        cancelled = False
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=5)
        except asyncio.CancelledError:
            cancelled = True
            if not task.done():
                return False, cancelled
        except TimeoutError:
            if not task.done():
                return False, cancelled
        except BaseException:
            return False, cancelled
        if task.cancelled() or task.exception() is not None:
            return False, cancelled
        value = task.result()
        # SQL close can need another cleanup-only attempt after releasing its lock.
        if value is False:
            setattr(self, field, None)
            return False, cancelled
        return value is True or value is None, cancelled

    async def close(self):
        self.active = False
        self.stop.set()
        clean, cancelled = await self._close_thread("_sql_close", self.sql.close)
        if self.argon is not None:
            quiet, interrupted = await self._close_thread("_argon_close", self.argon.close)
            clean, cancelled = quiet and clean, interrupted or cancelled
        try:
            clean = await self.http.close() and clean
        except asyncio.CancelledError:
            # LocalKeyOwners raises cancellation only after all HTTP owners are quiet.
            cancelled = True
        except BaseException:
            clean = False
        if cancelled and clean:
            raise asyncio.CancelledError
        return clean


@asynccontextmanager
async def original_local_authentication(
    *,
    environment_root: Path,
    private_directory: Path,
    runtime,
    witness,
    original_inputs,
    selection,
    review_inputs,
    verifier,
    cancel_event: Event,
    expires_at: datetime,
):
    """Every runtime action enters here; a row identifier grants no admission."""
    from ai_support.local_operators.authentication import LocalAuthentication

    _private_directory(private_directory)
    require(type(expires_at) is datetime and expires_at.tzinfo is not None)
    require(0 < (expires_at - datetime.now(UTC)).total_seconds() <= 420)
    key_directory, lineage_directory = private_directory / "key", private_directory / "lineage"
    key_directory.mkdir(mode=0o700)
    lineage_directory.mkdir(mode=0o700)
    common = dict(
        environment_root=environment_root,
        runtime=runtime,
        witness=witness,
        original_inputs=original_inputs,
        selection=selection,
        review_inputs=review_inputs,
        verifier=verifier,
        cancel_event=cancel_event,
        expires_at=expires_at,
    )
    async with (
        borrow_original_local_key(private_directory=key_directory, **common) as key,
        _borrow_original_runtime(private_directory=lineage_directory, **common) as (lineage, _),
    ):
        owner = _AuthenticationOwner(lineage, key, private_directory, cancel_event, expires_at)
        try:
            await owner.open()
            yield LocalAuthentication(owner)
        finally:
            if not await owner.close():
                raise OriginalAuthenticationCleanupPending(owner) from None
