"""Private original reservation issuer rooted in independently retained custodian authority."""

from __future__ import annotations

import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import monotonic

from ai_support._protected_key import _CleanupPending, check_cancelled
from ai_support.configuration_review_reader import ReviewCleanupPending
from ai_support.contracts import canonical_json

from .chart_preview import _private_directory, _write
from .installation_authority import _join_originals, _load_authority, _recheck_authority
from .installation_git import GitCleanupPending
from .installation_intent import ReservationObservation, reserve_intent
from .installation_intent_state import _publish_initial, require
from .installation_originals import review_installation_originals
from .installation_target import InstallationTargetCleanupPending, observe_installation_target
from .installation_witness import InstallationCleanupPending


class InstallationIssuanceError(ValueError):
    def __init__(self):
        super().__init__("installation_issuance_rejected")


_CUSTODY = (
    _CleanupPending,
    ReviewCleanupPending,
    InstallationTargetCleanupPending,
    InstallationCleanupPending,
    GitCleanupPending,
)


def _custody(error):
    pending, seen = [error], set()
    while pending:
        value = pending.pop()
        if value is None or id(value) in seen:
            continue
        seen.add(id(value))
        if isinstance(value, _CUSTODY):
            raise value
        pending.extend((value.__cause__, value.__context__))


async def _joined(pending, cancel_event, deadline, local_cancel=None):
    """Join actual children; thread cancellation uses its owned event, never task.cancel."""
    try:
        task = asyncio.create_task(pending)
    except BaseException:
        pending.close()
        raise
    try:
        while not task.done():
            check_cancelled(cancel_event)
            require(monotonic() < deadline)
            await asyncio.sleep(0.025)
        check_cancelled(cancel_event)
        require(monotonic() < deadline)
        return task.result()
    finally:
        if not task.done():
            if local_cancel is None:
                task.cancel()
            else:
                local_cancel.set()
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
            except Exception:
                break
        if task.done() and not task.cancelled():
            _custody(task.exception())
        if cancelled:
            raise asyncio.CancelledError


def _publish_and_reserve(authority, runtime, witness, cancel, expires, deadline):
    check_cancelled(cancel)
    require(monotonic() < deadline and datetime.now(UTC) < expires)
    _recheck_authority(authority, runtime, witness)
    check_cancelled(cancel)
    require(monotonic() < deadline and datetime.now(UTC) < expires)
    _publish_initial(authority.root, authority.key, authority.state_raw)
    check_cancelled(cancel)
    require(monotonic() < deadline and datetime.now(UTC) < expires)
    return reserve_intent(authority.root, authority.key, cancel_event=cancel, witness=witness)


async def issue_installation_intent(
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
) -> ReservationObservation:
    """Issue only the custodian's fixed original, then consume its existing reservation.

    The caller owns the empty private workspace and must retain it while any
    returned cleanup owner is unresolved. This operation does not open admission.
    """
    try:
        check_cancelled(cancel_event)
        deadline = monotonic() + 300
        authority, original, selection, digests = _load_authority(
            environment_root, runtime, witness, original_inputs, selection, review_inputs, verifier
        )
        _private_directory(private_directory)
        originals_directory = private_directory / "originals"
        originals_directory.mkdir(mode=0o700)
        reviewed = await review_installation_originals(
            original_inputs=original,
            selection=selection,
            review_inputs=review_inputs,
            verifier=verifier,
            private_directory=originals_directory,
            cancel_event=cancel_event,
        )
        check_cancelled(cancel_event)
        value = authority.value
        expectation = {
            "schema_version": 1,
            **value["target"],
            "deployment_id": value["intent"]["deployment_id"],
            "environment_id": value["intent"]["environment_id"],
            "expires_at": (datetime.now(UTC) + timedelta(seconds=60)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
        }
        target_file = _write(private_directory, "target.json", canonical_json(expectation), 0o600)
        target = await _joined(
            observe_installation_target(runtime, target_file), cancel_event, deadline
        )
        require(
            target.expectation_sha256 == hashlib.sha256(canonical_json(expectation)).hexdigest()
        )
        _join_originals(authority, reviewed, selection, review_inputs, target, digests)
        check_cancelled(cancel_event)
        local_cancel = Event()
        return await _joined(
            asyncio.to_thread(
                _publish_and_reserve,
                authority,
                runtime,
                witness,
                local_cancel,
                target.expires_at,
                deadline,
            ),
            cancel_event,
            deadline,
            local_cancel,
        )
    except asyncio.CancelledError:
        raise
    except _CUSTODY:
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
        raise InstallationIssuanceError() from None
