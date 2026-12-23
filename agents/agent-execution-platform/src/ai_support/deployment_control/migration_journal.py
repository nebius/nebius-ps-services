"""Original-bound migration journal admission, fixed SQL actions and custody."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from time import monotonic

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.inputs import require
from ai_support.local_operators.migration_journal_io import (
    MigrationJournalChildOwner,
    MigrationJournalObservation,
)
from ai_support.local_operators.migration_journal_transactions import validate_action

from .chart_preview import _private_directory
from .installation_observation import _borrow_original_custody, _borrow_original_lineage
from .journal_owner import OriginalJournalCleanupPending, _FiniteJournalOwner


class _MigrationJournalOwner(_FiniteJournalOwner):
    def __init__(self, lineage, directory, cancel, expires, purpose):
        require(purpose in {"attachment", "freeze", "seal", "seal-observation"})
        self._purpose = purpose
        super().__init__(lineage, cancel, expires)
        sql_directory = directory / (purpose + "-sql")
        sql_directory.mkdir(mode=0o700)
        self.sql = MigrationJournalChildOwner(sql_directory)
        self._attachment_attempted = self._reservation_attempted = False
        self._freeze_dispatched = False
        self._seal_attempted = False
        self._reserved = None

    @property
    def purpose(self):
        return self._purpose

    async def _call(self, action, data):
        validate_action(action, data)
        await self.fresh()
        end = min(self.end, monotonic() + (self.expires() - datetime.now(UTC)).total_seconds())
        observed = await self.threaded(
            self.sql.run,
            strict_json(self.lineage.payload_raw),
            action,
            data,
            self.lineage.originals.password,
            self.lineage.originals.ca,
            end,
            self.stop,
        )
        require(type(observed) is MigrationJournalObservation)
        if not observed.local_quiescent:
            raise OriginalJournalCleanupPending(self)
        self.local()
        require(observed.state == "completed" and observed.result is not None)
        return observed.result

    async def admit_attachment(self):
        require(self.purpose == "attachment" and not self._action_started)
        await self._call("attachment-admit", {})

    async def call(self, action, **data):
        require(self._action_started)
        require(
            action
            in {
                "attachment": {"attach", "pin"},
                "freeze": {"pin", "reserve", "settle"},
                "seal": {"seal", "seal-observe"},
                "seal-observation": {"seal-observe"},
            }[self.purpose]
        )
        if action == "seal":
            require(not self._seal_attempted)
            self._seal_attempted = True
        if action == "attach":
            require(not self._attachment_attempted)
            self._attachment_attempted = True
        elif action == "reserve":
            require(not self._reservation_attempted)
            self._reservation_attempted = True
        elif action == "settle":
            require(self._freeze_dispatched and self._reserved is not None)
            reserved = strict_json(self._reserved)
            require(
                data["operation_id"] == reserved["operation_id"]
                and data["request"] == reserved["request"]
            )
        result = await self._call(action, data)
        if action == "reserve":
            self._reserved = canonical_json(result)
        return result

    async def freeze_head(self):
        """One exact conditional head PUT derived only from acknowledged reservation."""
        require(self.purpose == "freeze" and self._action_started)
        require(self._reserved is not None and not self._freeze_dispatched)
        self._freeze_dispatched = True
        request = strict_json(self._reserved)["request"]
        await self.fresh()

        def write():
            self.local()
            return self.storage.put(
                self.binding.head_key(self.scope),
                canonical_json(request["head"]),
                self.expires(),
                etag=request["predecessor"]["etag"],
            )

        observed = await self.threaded(write)
        if not observed.local_quiescent:
            raise OriginalJournalCleanupPending(self)
        self.local()
        return observed


@asynccontextmanager
async def _original_migration_journal(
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
    _private_directory(private_directory)
    require(purpose in {"attachment", "freeze", "seal", "seal-observation"})
    require(type(expires_at) is datetime and expires_at.tzinfo is not None)
    require(0 < (expires_at - datetime.now(UTC)).total_seconds() <= 420)
    lineage_directory = private_directory / "lineage"
    lineage_directory.mkdir(mode=0o700)
    borrow = _borrow_original_lineage if purpose == "freeze" else _borrow_original_custody
    async with borrow(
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
    ) as borrowed:
        lineage = borrowed[0] if purpose == "freeze" else borrowed
        owner = _MigrationJournalOwner(
            lineage, private_directory, cancel_event, expires_at, purpose
        )
        try:
            if purpose == "attachment":
                await owner.admit_attachment()
            else:
                await owner.fresh()
            yield owner
        finally:
            if not await owner.close():
                raise OriginalJournalCleanupPending(owner) from None


@asynccontextmanager
async def original_journal_attachment(**arguments):
    """Attach only the original secondary pin; never manufacture original authority."""
    from ai_support.local_operators.migration_journal import LocalJournalAttachment

    async with _original_migration_journal(purpose="attachment", **arguments) as owner:
        yield LocalJournalAttachment(owner)


@asynccontextmanager
async def original_journal_freeze(**arguments):
    """Require the existing original pin, then expose one finite freeze action."""
    from ai_support.local_operators.migration_journal import LocalJournalFreeze

    async with _original_migration_journal(purpose="freeze", **arguments) as owner:
        yield LocalJournalFreeze(owner)


@asynccontextmanager
async def original_mutation_seal(**arguments):
    """One irreversible local source seal, then independent persisted readback."""
    from ai_support.local_operators.mutation_seal import LocalMutationSeal

    async with _original_migration_journal(purpose="seal", **arguments) as owner:
        yield LocalMutationSeal(owner)


@asynccontextmanager
async def original_mutation_seal_observation(**arguments):
    """Read an existing original anchor; never create or repair a seal."""
    from ai_support.local_operators.mutation_seal import LocalMutationSealObservation

    async with _original_migration_journal(purpose="seal-observation", **arguments) as owner:
        yield LocalMutationSealObservation(owner)
