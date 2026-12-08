"""Authenticate original installation lineage using only the runtime SQL login."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import monotonic

from ai_support._protected_key import check_cancelled
from ai_support.contracts import strict_json

from .installation_database import _capture_schema, _DatabaseLineage, _sql_observation
from .installation_database_custody import InstallationDatabaseCleanupPending
from .installation_intent_state import require
from .installation_issuer import _CUSTODY, _custody
from .installation_journal_authority import _existing
from .installation_journal_custody import InstallationJournalCleanupPending
from .installation_observation import _review_original_lineage
from .runtime_database_inputs import _load
from .runtime_database_io import RuntimeDatabaseChildOwner


class RuntimeObservationError(ValueError):
    def __init__(self):
        super().__init__("runtime_observation_unresolved")


@dataclass(frozen=True, slots=True, repr=False)
class OriginalRuntimeObservation:
    """Nonsecret diagnostic result, never authority for a subsequent operation."""

    state: str
    operation_id: str
    implementation: str
    libpq_version: int


class _RuntimeOriginal(_DatabaseLineage):
    def __init__(self, *args, inputs, locator_raw, **kwargs):
        super().__init__(*args, **kwargs)
        self.inputs, self.locator_raw = inputs, locator_raw
        self.active = True

    def __repr__(self):
        return "<PrivateRuntimeOriginal>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Runtime original owners cannot be serialized")

    def before_effect(self):
        require(self.active)
        self.inputs.recheck(self.runtime, self.witness)
        self.schema.recheck()
        require(_existing(self.originals.root) == self.locator_raw)
        self.journal.gate(effect=True)

    def observe_sql(self):
        self.before_effect()
        self.completed()
        sql_end = min(
            self.end,
            monotonic() + (self.journal.target.expires_at - datetime.now(UTC)).total_seconds(),
        )
        require(monotonic() < sql_end)
        observed = _sql_observation(
            self.owners.sql.run(
                strict_json(self.payload_raw),
                self.inputs.password,
                self.originals.ca,
                sql_end,
                self.journal.stop,
            )
        )
        if observed.local_quiescent is not True:
            raise InstallationDatabaseCleanupPending(self.owners)
        self.before_effect()
        return observed


@asynccontextmanager
async def _borrow_original_runtime(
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
    """Retain the concrete owner; no initializer or installer SQL credential path."""
    consumer_error = None
    try:
        check_cancelled(cancel_event)
        require(type(expires_at) is datetime and expires_at.tzinfo is not None)
        remaining = (expires_at - datetime.now(UTC)).total_seconds()
        require(0 < remaining <= 420)
        end = monotonic() + remaining
        inputs, original, selection = _load(
            environment_root, runtime, witness, original_inputs, selection, review_inputs, verifier
        )
        originals = inputs.database
        schema, captured = await _capture_schema(
            originals, original, selection, private_directory, verifier, cancel_event, end
        )
        locator, locator_raw = await _review_original_lineage(
            originals,
            original,
            selection,
            schema,
            private_directory,
            runtime,
            witness,
            review_inputs,
            verifier,
            cancel_event,
            end,
        )
        inputs.recheck(runtime, witness)
        session = _RuntimeOriginal(
            originals,
            locator,
            runtime,
            witness,
            private_directory,
            cancel_event,
            end,
            schema=schema,
            captured=captured,
            inputs=inputs,
            locator_raw=locator_raw,
        )
        witness._acquire()
        try:
            try:
                sql_directory = private_directory / "sql"
                sql_directory.mkdir(mode=0o700)
                session.owners.sql = RuntimeDatabaseChildOwner(sql_directory)
                observed = await session.observe()
                session.before_effect()
                try:
                    yield session, observed
                except BaseException as error:
                    consumer_error = error
                    raise
            except BaseException as error:
                session.journal.stop.set()
                session.owners.retain(error)
                raise
            finally:
                if not await session.owners.close():
                    raise InstallationDatabaseCleanupPending(session.owners) from None
            session.before_effect()
        finally:
            session.active = False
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
        if error is consumer_error:
            raise
        _custody(error)
        raise RuntimeObservationError() from None


async def observe_original_runtime(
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
) -> OriginalRuntimeObservation:
    """Return diagnostic readback only after every actual local owner closes."""
    async with _borrow_original_runtime(
        environment_root=environment_root,
        private_directory=private_directory,
        runtime=runtime,
        witness=witness,
        original_inputs=original_inputs,
        selection=selection,
        review_inputs=review_inputs,
        verifier=verifier,
        cancel_event=cancel_event,
        expires_at=datetime.now(UTC) + timedelta(seconds=420),
    ) as (session, observed):
        result = OriginalRuntimeObservation(
            "observed",
            session.originals.value["operation_id"],
            observed.implementation,
            observed.libpq_version,
        )
    return result
