"""Original-bound runtime journal purposes with concrete runtime SQL authority."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from time import monotonic

from ai_support.contracts import strict_json
from ai_support.local_operators.inputs import require
from ai_support.local_operators.journal import ObjectVersion, validate_head
from ai_support.local_operators.journal_transactions import validate_action
from ai_support.local_operators.runtime_journal_io import (
    RuntimeJournalChildOwner,
    RuntimeJournalObservation,
)

from .chart_preview import _private_directory
from .journal_owner import OriginalJournalCleanupPending, _FiniteJournalOwner, _ReadStorage
from .runtime_observation import _borrow_original_runtime


class _JournalOwner(_FiniteJournalOwner):
    def __init__(self, lineage, directory, cancel, expires, purpose):
        require(purpose in {"publication", "observation"})
        self._purpose = purpose
        super().__init__(lineage, cancel, expires)
        sql_directory = directory / (purpose + "-sql")
        sql_directory.mkdir(mode=0o700)
        self.sql = RuntimeJournalChildOwner(sql_directory)

    @property
    def purpose(self):
        return self._purpose

    async def call(self, action, **data):
        require(self._action_started)
        validate_action(action, data)
        require(
            action
            in (
                {"pin", "reserve", "settle"}
                if self.purpose == "publication"
                else {"pin", "observe", "sealed-source"}
            )
        )
        await self.fresh()
        end = min(self.end, monotonic() + (self.expires() - datetime.now(UTC)).total_seconds())
        observed = await self.threaded(
            self.sql.run,
            strict_json(self.lineage.payload_raw),
            action,
            data,
            self.lineage.inputs.password,
            self.lineage.originals.ca,
            end,
            self.stop,
        )
        require(type(observed) is RuntimeJournalObservation)
        if not observed.local_quiescent:
            raise OriginalJournalCleanupPending(self)
        self.local()
        require(observed.state == "completed" and observed.result is not None)
        return observed.result

    async def read_entry(self, reference, sequence):
        require(self.purpose == "observation" and self._action_started)
        return await self.threaded(
            self._read_entry, _ReadStorage(self), reference, sequence, self.expires()
        )

    async def prefix_head(self):
        require(self.purpose == "observation" and self._action_started)
        return await self.threaded(
            self._head_metadata, _ReadStorage(self), self.pin, self.expires()
        )

    async def prefix_genesis(self):
        require(self.purpose == "observation" and self._action_started)
        reference = ObjectVersion.parse(
            strict_json(self.lineage.locator_raw)["genesis_head"],
            self.binding.head_key(self.scope),
        )
        raw, _ = await self.exact(reference)
        require(raw == self.lineage.originals.journal.genesis)
        head = validate_head(raw, self.scope, self.binding, self.pin)
        require(head["phase"] == "publishing" and head["sequence"] == 0)
        return reference

    async def put(self, key, raw, *, etag=None, create=False):
        require(self.purpose == "publication" and self._action_started)
        await self.fresh()

        def write():
            self.local()
            return self.storage.put(key, raw, self.expires(), etag=etag, create=create)

        observed = await self.threaded(write)
        if not observed.local_quiescent:
            raise OriginalJournalCleanupPending(self)
        self.local()
        return observed


@asynccontextmanager
async def _original_journal(
    *,
    purpose,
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
    """Borrow originals for one fixed internal purpose; never accept callbacks."""
    _private_directory(private_directory)
    require(type(expires_at) is datetime and expires_at.tzinfo is not None)
    require(0 < (expires_at - datetime.now(UTC)).total_seconds() <= 420)
    lineage_directory = private_directory / "lineage"
    lineage_directory.mkdir(mode=0o700)
    async with _borrow_original_runtime(
        environment_root=environment_root,
        private_directory=lineage_directory,
        runtime=runtime,
        witness=witness,
        original_inputs=original_inputs,
        selection=selection,
        review_inputs=review_inputs,
        verifier=verifier,
        cancel_event=cancel_event,
        expires_at=expires_at,
    ) as (lineage, _):
        owner = _JournalOwner(lineage, private_directory, cancel_event, expires_at, purpose)
        try:
            await owner.fresh()
            yield owner
        finally:
            if not await owner.close():
                raise OriginalJournalCleanupPending(owner) from None


@asynccontextmanager
async def original_runtime_journal(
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
    """Authenticate originals, then expose exactly one finite publication action."""
    from ai_support.local_operators.runtime_journal import LocalJournalPublisher

    async with _original_journal(
        purpose="publication",
        environment_root=environment_root,
        private_directory=private_directory,
        runtime=runtime,
        witness=witness,
        original_inputs=original_inputs,
        selection=selection,
        review_inputs=review_inputs,
        verifier=verifier,
        cancel_event=cancel_event,
        expires_at=expires_at,
    ) as owner:
        yield LocalJournalPublisher(owner)


@asynccontextmanager
async def original_journal_observation(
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
    """Authenticate originals, then expose one finite read-only journal action."""
    from ai_support.local_operators.runtime_journal import LocalJournalObserver

    async with _original_journal(
        purpose="observation",
        environment_root=environment_root,
        private_directory=private_directory,
        runtime=runtime,
        witness=witness,
        original_inputs=original_inputs,
        selection=selection,
        review_inputs=review_inputs,
        verifier=verifier,
        cancel_event=cancel_event,
        expires_at=expires_at,
    ) as owner:
        yield LocalJournalObserver(owner)
