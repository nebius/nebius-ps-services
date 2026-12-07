"""Original application database initialization under a separately retained dispatch witness."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from time import monotonic

from ai_support._protected_key import check_cancelled
from ai_support.contracts import strict_json
from ai_support.local_operators.journal import InstallationLocator, ObjectVersion

from .chart_preview import _private_directory
from .installation_database_authority import _load, _recheck
from .installation_database_custody import InstallationDatabaseCleanupPending, _DatabaseOwners
from .installation_database_witness import _Witness
from .installation_intent_state import require
from .installation_issuer import _CUSTODY, _custody, _joined
from .installation_journal import _Initialization, _initialize_installation_journal_by
from .installation_journal_custody import InstallationJournalCleanupPending


class InstallationDatabaseError(ValueError):
    def __init__(self):
        super().__init__("installation_database_unresolved")


@dataclass(frozen=True, slots=True, repr=False)
class OriginalDatabaseObservation:
    state: str
    operation_id: str
    implementation: str
    libpq_version: int


def _sql_owner(directory):
    from .installation_database_io import DatabaseChildOwner

    return DatabaseChildOwner(directory)


def _sql_observation(value):
    from .installation_database_io import DatabaseObservation

    require(type(value) is DatabaseObservation)
    return value


class _DatabaseInitialization:
    def __init__(self, originals, locator, runtime, witness, directory, cancel, end):
        self.originals = originals
        self.payload_raw = originals.payload(locator)
        self.journal = _Initialization(originals.journal, runtime, witness, directory, cancel, end)
        self.journal.owners = _DatabaseOwners(witness)
        self.owners = self.journal.owners
        self.record = _Witness(originals, self.payload_raw, self.journal)
        self.runtime, self.witness, self.end = runtime, witness, end
        self.journal.pin_uid = locator.values()["pin_uid"]
        self.journal.genesis_head = locator.values()["genesis_head"]

    def before_effect(self):
        _recheck(self.originals, self.runtime, self.witness)
        self.journal.gate(effect=True)

    async def readback(self, *, current_genesis=False):
        """Recheck completed lineage. Namespace observations detect, not atomically fence."""
        journal = self.journal
        await journal.target_observation()
        await _joined(journal.pin(), journal.cancel, self.end)
        await journal.threaded(journal.exact_genesis)
        completed = await journal.threaded(journal.record.read)
        require(completed is not None and completed.phase == "complete")
        require(
            completed.pin_uid == journal.pin_uid and completed.genesis_head == journal.genesis_head
        )
        if current_genesis:
            await journal.threaded(self.current_genesis)
        await journal.target_observation()
        self.before_effect()

    def current_genesis(self):
        journal = self.journal
        expected = ObjectVersion.parse(
            journal.genesis_head,
            self.originals.journal.binding.head_key(self.originals.journal.scope),
        )
        current = journal.record.call(self.owners.storage.get, expected.key)
        require(
            current.state == "verified"
            and current.version_id == expected.version_id
            and current.raw == self.originals.journal.genesis
        )
        exact = journal.record.call(
            self.owners.storage.get, expected.key, version_id=expected.version_id
        )
        require(
            exact.state == "verified"
            and exact.version_id == expected.version_id
            and exact.raw == current.raw
        )

    def transition(self, current, phase):
        self.before_effect()
        return self.record.transition(current, phase)

    def sql(self, mode):
        self.before_effect()
        sql_end = min(
            self.end,
            monotonic() + (self.journal.target.expires_at - datetime.now(UTC)).total_seconds(),
        )
        require(monotonic() < sql_end)
        observed = _sql_observation(
            self.owners.sql.run(
                mode,
                strict_json(self.payload_raw),
                self.originals.password,
                self.originals.ca,
                sql_end,
                self.journal.stop,
            )
        )
        if observed.local_quiescent is not True:
            raise InstallationDatabaseCleanupPending(self.owners)
        self.journal.gate()
        return observed

    async def run(self):
        journal = self.journal
        await journal.target_observation()
        self.before_effect()
        journal.custody = self.owners.http(
            self.runtime, self.originals.journal.ca, journal.request_gate
        )
        await self.owners.resolver._client.__aenter__()
        await journal.borrow()
        await journal.threaded(journal.record.ready)
        await self.readback()
        current = await journal.threaded(self.record.read)
        if current is None:
            self.before_effect()
            current = await journal.threaded(self.record.prepare)
        if current.phase == "prepared":
            await self.readback(current_genesis=True)
            preflight = await journal.threaded(self.sql, "preflight")
            require(preflight.state == "absent")
            await self.readback(current_genesis=True)
            current = await journal.threaded(self.transition, current, "sql_dispatched")
            # Only this invocation's acknowledged CAS reaches the single create.
            # A completed/lost create reply is followed only by exact observation.
            await journal.threaded(self.sql, "create")
        require(current.phase in ("sql_dispatched", "complete"))
        observed = await journal.threaded(self.sql, "observe")
        require(observed.state == "present")
        require(observed.implementation == "binary")
        require(type(observed.libpq_version) is int and 180000 <= observed.libpq_version < 190000)
        await self.readback()
        if current.phase == "sql_dispatched":
            await journal.threaded(self.transition, current, "complete")
        return OriginalDatabaseObservation(
            "present",
            self.originals.value["operation_id"],
            observed.implementation,
            observed.libpq_version,
        )


async def initialize_original_database(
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
) -> OriginalDatabaseObservation:
    """Create only the fixed original anchor/attachment, never enrollment or opening.

    The caller retains its protected workspace and all concrete cleanup owners
    while any outcome is unresolved. No durable local success record is accepted.
    """
    try:
        check_cancelled(cancel_event)
        end = monotonic() + 420
        originals, original, selection = _load(
            environment_root, runtime, witness, original_inputs, selection, review_inputs, verifier
        )
        _private_directory(private_directory)
        journal_directory = private_directory / "journal"
        journal_directory.mkdir(mode=0o700)
        # Await the real public journal initializer under its tighter internal
        # deadline context. Do not wrap cleanup errors in the issuer's join helper.
        locator = await _initialize_installation_journal_by(
            end,
            environment_root=environment_root,
            private_directory=journal_directory,
            runtime=runtime,
            witness=witness,
            original_inputs=original,
            selection=selection,
            review_inputs=review_inputs,
            verifier=verifier,
            cancel_event=cancel_event,
        )
        require(type(locator) is InstallationLocator)
        _recheck(originals, runtime, witness)
        check_cancelled(cancel_event)
        require(monotonic() < end)
        session = _DatabaseInitialization(
            originals, locator, runtime, witness, private_directory, cancel_event, end
        )
        witness._acquire()
        try:
            sql_directory = private_directory / "sql"
            sql_directory.mkdir(mode=0o700)
            session.owners.sql = _sql_owner(sql_directory)
            result = await session.run()
        except BaseException as error:
            session.journal.stop.set()
            session.owners.retain(error)
            raise
        finally:
            if not await session.owners.close():
                raise InstallationDatabaseCleanupPending(session.owners) from None
        # Cleanup cannot extend either the lifecycle or its final target observation.
        session.before_effect()
        return result
    except (
        asyncio.CancelledError,
        InstallationDatabaseCleanupPending,
        InstallationJournalCleanupPending,
        *_CUSTODY,
    ):
        raise
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OSError,
        RuntimeError,
        RecursionError,
    ) as error:
        _custody(error)
        raise InstallationDatabaseError() from None
