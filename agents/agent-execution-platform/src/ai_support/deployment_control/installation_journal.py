"""Private original journal initialization; neither enrollment nor admission opening."""

from __future__ import annotations

import asyncio
import math
from contextvars import ContextVar
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import monotonic

from ai_support._protected_key import check_cancelled
from ai_support.contracts import canonical_json
from ai_support.local_operators.journal import (
    InstallationLocator,
    ObjectVersion,
    _storage_from_material,
    digest,
    pin_name,
)
from ai_support.local_operators.journal_storage import StorageObservation, version

from .chart_preview import _private_directory, _write
from .installation_intent import ReservationObservation
from .installation_intent_state import require
from .installation_issuer import _CUSTODY, _custody, _joined, issue_installation_intent
from .installation_journal_authority import _existing, _load, _publish, _recheck
from .installation_journal_custody import InstallationJournalCleanupPending, _Owners
from .installation_journal_witness import _Witness
from .installation_target import observe_installation_target

_PARENT_DEADLINE = ContextVar("installation_journal_parent_deadline", default=None)


async def _initialize_installation_journal_by(end, **arguments):
    """Compose the actual initializer under a tighter owning lifecycle deadline."""
    require(type(end) is float and math.isfinite(end) and monotonic() < end)
    parent = _PARENT_DEADLINE.get()
    token = _PARENT_DEADLINE.set(min(parent, end) if parent is not None else end)
    try:
        return await initialize_installation_journal(**arguments)
    finally:
        _PARENT_DEADLINE.reset(token)


class InstallationJournalError(ValueError):
    def __init__(self):
        super().__init__("installation_journal_unresolved")


class _Initialization:
    def __init__(self, originals, runtime, witness, directory, cancel, end):
        self.originals, self.runtime, self.witness = originals, runtime, witness
        self.directory, self.cancel, self.end = directory, cancel, end
        self.stop = Event()
        self.target = None
        self.observations = 0
        self.pin_uid = self.genesis_head = None
        self.owners = _Owners(witness)
        self.custody = None
        self.record = _Witness(originals, witness._storage, self.gate, self.expires)

    def gate(self, *, effect=False):
        check_cancelled(self.cancel)
        check_cancelled(self.stop)
        require(monotonic() < self.end)
        if effect:
            require(self.target is not None and datetime.now(UTC) < self.target.expires_at)

    def expires(self):
        self.gate()
        end = datetime.now(UTC) + timedelta(seconds=min(55, self.end - monotonic()))
        return min(end, self.target.expires_at) if self.target is not None else end

    async def request_gate(self, request):
        # This runs after LocalCustody has read the token and built the request.
        # It is owned by this initializer, never a caller-supplied verifier.
        if request.method == "POST":
            _recheck(self.originals, self.runtime, self.witness)
        self.gate(effect=request.method == "POST")

    async def threaded(self, operation, *args, **kwargs):
        return await _joined(
            asyncio.to_thread(operation, *args, **kwargs), self.cancel, self.end, self.stop
        )

    async def target_observation(self):
        self.gate()
        expectation = {
            "schema_version": 1,
            **self.originals.installation.value["target"],
            "deployment_id": self.originals.scope.deployment_id,
            "environment_id": self.originals.scope.environment_id,
            "expires_at": (
                datetime.now(UTC) + timedelta(seconds=min(55, self.end - monotonic()))
            ).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        self.observations += 1
        path = _write(
            self.directory, f"target-{self.observations}.json", canonical_json(expectation)
        )
        self.target = await _joined(
            observe_installation_target(self.runtime, path), self.cancel, self.end
        )
        require(self.target.expectation_sha256 == digest(canonical_json(expectation)))
        self.gate(effect=True)

    def before_effect(self):
        _recheck(self.originals, self.runtime, self.witness)
        self.gate(effect=True)

    async def pin(self, *, create=False):
        self.gate(effect=create)
        duration = self.end - monotonic()
        if create:
            duration = min(duration, (self.target.expires_at - datetime.now(UTC)).total_seconds())
        async with asyncio.timeout(max(0, duration)):
            async with self.custody.observe(
                pin_name(self.originals.scope),
                "initialization.json",
                expected_uid=None if create else self.pin_uid,
                create=self.originals.pin if create else None,
            ) as material:
                require(material.reveal() == self.originals.pin)
                # Preserve the original reply identity INSIDE the operation,
                # before _joined may propagate cancellation after its completion.
                if create:
                    self.pin_uid = material.uid
                else:
                    require(material.uid == self.pin_uid)
        self.gate(effect=create)

    async def borrow(self):
        values = self.originals.binding.values()
        ref = values["credential_secret_ref"]
        self.gate()
        async with self.custody.observe(
            ref["secret_name"], ref["key"], expected_uid=values["credential_secret_uid"]
        ) as material:
            self.owners.storage = _storage_from_material(
                self.originals.binding, material, self.originals.storage_ca
            )
        require(
            (await self.threaded(self.record.call, self.owners.storage.versioning)).state
            == "verified"
        )

    def create_genesis(self):
        self.before_effect()
        result = self.owners.storage.put(
            self.originals.binding.head_key(self.originals.scope),
            self.originals.genesis,
            self.expires(),
            create=True,
        )
        require(
            type(result) is StorageObservation
            and result.local_quiescent is True
            and result.state == "verified"
        )
        self.genesis_head = asdict(
            ObjectVersion(
                self.originals.binding.head_key(self.originals.scope),
                version(result.version_id),
                digest(self.originals.genesis),
                len(self.originals.genesis),
            )
        )
        self.gate(effect=True)

    def exact_genesis(self):
        reference = ObjectVersion.parse(
            self.genesis_head, self.originals.binding.head_key(self.originals.scope)
        )
        observed = self.record.call(
            self.owners.storage.get, reference.key, version_id=reference.version_id
        )
        require(
            observed.state == "verified"
            and observed.version_id == reference.version_id
            and observed.raw == self.originals.genesis
        )

    def transition(self, current, phase, **kwargs):
        self.before_effect()
        return self.record.transition(current, phase, **kwargs)

    async def run(self):
        await self.target_observation()
        self.before_effect()
        self.custody = self.owners.http(self.runtime, self.originals.ca, self.request_gate)
        await self.owners.resolver._client.__aenter__()
        await self.borrow()
        await self.threaded(self.record.ready)
        current = await self.threaded(self.record.read)
        if _existing(self.originals.root) is not None:
            require(current is not None and current.phase == "complete")
        if current is None:
            self.before_effect()
            current = await self.threaded(self.record.prepare)
        if current.phase == "prepared":
            current = await self.threaded(self.transition, current, "pin_dispatched")
            self.before_effect()
            await _joined(self.pin(create=True), self.cancel, self.end)
            await _joined(self.pin(), self.cancel, self.end)
            await self.target_observation()
            current = await self.threaded(
                self.transition, current, "pin_observed", pin_uid=self.pin_uid
            )
        elif current.phase in ("pin_dispatched", "genesis_dispatched"):
            raise InstallationJournalError()
        self.pin_uid = current.pin_uid
        if current.phase == "pin_observed":
            await _joined(self.pin(), self.cancel, self.end)
            await self.target_observation()
            current = await self.threaded(
                self.transition, current, "genesis_dispatched", pin_uid=self.pin_uid
            )
            await self.threaded(self.create_genesis)
            await self.threaded(self.exact_genesis)
            await self.target_observation()
            current = await self.threaded(
                self.transition,
                current,
                "complete",
                pin_uid=self.pin_uid,
                genesis_head=self.genesis_head,
            )
        require(current.phase == "complete")
        self.pin_uid, self.genesis_head = current.pin_uid, current.genesis_head
        # Complete replay uses independently retained original identities, never
        # the latest matching resources or a recovered dispatched permission.
        await self.target_observation()
        await _joined(self.pin(), self.cancel, self.end)
        await self.threaded(self.exact_genesis)
        await self.target_observation()
        self.before_effect()
        locator = self.originals.locator(self.pin_uid, self.genesis_head)
        return locator


async def initialize_installation_journal(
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
) -> InstallationLocator:
    """Consume the fixed original issuer and initialize once under separate witness CAS.

    The custodian owns the fixed originals. A returned locator grants no enrollment
    or opening. Retain any cleanup exception's concrete owner and private workspace.
    """
    session = None
    try:
        check_cancelled(cancel_event)
        end = monotonic() + 420
        parent = _PARENT_DEADLINE.get()
        if parent is not None:
            end = min(parent, end)
        require(monotonic() < end)
        originals, original, selection = _load(
            environment_root, runtime, witness, original_inputs, selection, review_inputs, verifier
        )
        _private_directory(private_directory)
        issuer_directory = private_directory / "issuer"
        issuer_directory.mkdir(mode=0o700)
        reservation = await _joined(
            issue_installation_intent(
                environment_root=environment_root,
                private_directory=issuer_directory,
                runtime=runtime,
                witness=witness,
                original_inputs=original,
                selection=selection,
                review_inputs=review_inputs,
                verifier=verifier,
                cancel_event=cancel_event,
            ),
            cancel_event,
            end,
        )
        require(type(reservation) is ReservationObservation and reservation.outcome == "observed")
        require(reservation.operation_id == originals.installation.value["intent"]["operation_id"])
        _recheck(originals, runtime, witness)
        session = _Initialization(originals, runtime, witness, private_directory, cancel_event, end)
        witness._acquire()
        try:
            locator = await session.run()
        except BaseException as error:
            session.stop.set()
            session.owners.retain(error)
            raise
        finally:
            if not await session.owners.close():
                raise InstallationJournalCleanupPending(session.owners) from None
        # Cleanup can consume freshness. No locator is published while an owner
        # is uncertain, or after the final observation/deadline has expired.
        session.before_effect()
        return InstallationLocator(_publish(originals, locator))
    except (asyncio.CancelledError, InstallationJournalCleanupPending, *_CUSTODY):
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
        raise InstallationJournalError() from None
