"""Authenticated original-lineage readback, never initialization or effect authority."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import monotonic

from ai_support._protected_key import check_cancelled
from ai_support.contracts import canonical_json
from ai_support.local_operators.journal import InstallationLocator, digest

from .chart_preview import _write
from .installation_authority import _join_originals
from .installation_database import _capture_originals, _DatabaseLineage, _sql_owner
from .installation_database_authority import _recheck, _recheck_records
from .installation_database_custody import InstallationDatabaseCleanupPending
from .installation_intent import ReservationObservation, observe_reserved_intent
from .installation_intent_state import require
from .installation_issuer import _CUSTODY, _custody, _joined
from .installation_journal_authority import _existing
from .installation_journal_custody import InstallationJournalCleanupPending
from .installation_originals import _source_digests, review_installation_originals
from .installation_target import observe_installation_target


class InstallationObservationError(ValueError):
    def __init__(self):
        super().__init__("installation_observation_unresolved")


@dataclass(frozen=True, slots=True, repr=False)
class OriginalInstallationObservation:
    """Nonsecret diagnostic result. No consumer may treat it as permission."""

    state: str
    operation_id: str
    implementation: str
    libpq_version: int


class _Observation(_DatabaseLineage):
    def __init__(self, *args, locator_raw, **kwargs):
        super().__init__(*args, **kwargs)
        self.locator_raw = locator_raw

    def before_effect(self):
        super().before_effect()
        require(_existing(self.originals.root) == self.locator_raw)


async def _review_original_lineage(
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
):
    """Authenticate retained originals without loading a SQL credential."""
    locator_raw = _existing(originals.root)
    require(locator_raw is not None)
    locator = InstallationLocator(locator_raw)
    authority = originals.journal.installation
    reviewed_directory = private_directory / "originals"
    reviewed_directory.mkdir(mode=0o700)
    reviewed = await _joined(
        review_installation_originals(
            original_inputs=original,
            selection=selection,
            review_inputs=review_inputs,
            verifier=verifier,
            private_directory=reviewed_directory,
            cancel_event=cancel_event,
        ),
        cancel_event,
        end,
    )
    expectation = {
        "schema_version": 1,
        **authority.value["target"],
        "deployment_id": originals.journal.scope.deployment_id,
        "environment_id": originals.journal.scope.environment_id,
        "expires_at": (datetime.now(UTC) + timedelta(seconds=min(55, end - monotonic()))).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
    }
    expectation_raw = canonical_json(expectation)
    target = await _joined(
        observe_installation_target(
            runtime, _write(private_directory, "target.json", expectation_raw)
        ),
        cancel_event,
        end,
    )
    require(target.expectation_sha256 == digest(expectation_raw))
    _join_originals(
        authority,
        reviewed,
        selection,
        review_inputs,
        target,
        _source_digests(original, selection, review_inputs, verifier),
    )
    _recheck_records(originals, runtime, witness)
    schema.recheck()
    local_cancel = Event()
    reservation = await _joined(
        asyncio.to_thread(
            observe_reserved_intent,
            authority.root,
            authority.key,
            cancel_event=local_cancel,
            witness=witness,
        ),
        cancel_event,
        min(end, monotonic() + (target.expires_at - datetime.now(UTC)).total_seconds()),
        local_cancel,
    )
    require(
        type(reservation) is ReservationObservation
        and reservation.outcome == "observed"
        and reservation.operation_id == authority.value["intent"]["operation_id"]
        and reservation.candidate_commit is not None
    )
    return locator, locator_raw


@asynccontextmanager
async def _borrow_original_custody(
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
    """Require existing originals without creating, advancing or repairing them.

    Private verification workspaces and transaction locks are owned local work.
    This is not a non-intervening observer of concurrent lock/contention criteria.
    Retain the concrete owner if cleanup remains uncertain.
    """
    consumer_error = None
    try:
        check_cancelled(cancel_event)
        require(type(expires_at) is datetime and expires_at.tzinfo is not None)
        remaining = (expires_at - datetime.now(UTC)).total_seconds()
        require(0 < remaining <= 420)
        end = monotonic() + remaining
        originals, original, selection, schema, captured = await _capture_originals(
            environment_root,
            private_directory,
            runtime,
            witness,
            original_inputs,
            selection,
            review_inputs,
            verifier,
            cancel_event,
            end,
            "application_db",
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
        _recheck(originals, runtime, witness)
        session = _Observation(
            originals,
            locator,
            runtime,
            witness,
            private_directory,
            cancel_event,
            end,
            schema=schema,
            captured=captured,
            locator_raw=locator_raw,
        )
        witness._acquire()
        try:
            sql_directory = private_directory / "sql"
            sql_directory.mkdir(mode=0o700)
            session.owners.sql = _sql_owner(sql_directory)
            await session.observe_external()
            try:
                yield session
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
        raise InstallationObservationError() from None


@asynccontextmanager
async def _borrow_original_lineage(**arguments):
    """Strict observation: authenticated custody alone cannot admit a consumer."""
    async with _borrow_original_custody(**arguments) as session:
        try:
            observed = await session.observe_database()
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
            raise InstallationObservationError() from None
        yield session, observed


async def observe_original_installation(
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
) -> OriginalInstallationObservation:
    """Return diagnostic evidence only after the actual lineage owners close."""
    async with _borrow_original_lineage(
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
        result = OriginalInstallationObservation(
            "observed",
            session.originals.value["operation_id"],
            observed.implementation,
            observed.libpq_version,
        )
    return result
