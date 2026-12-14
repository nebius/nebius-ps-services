"""Original local binding-key custody; no enrollment or authentication admission."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import monotonic

from ai_support._protected_key import check_cancelled
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.local_operators.journal import digest, shape, text

from .chart_preview import _private_directory, _write
from .installation_authority import _join_originals, _load_authority, _recheck_authority
from .installation_intent import ReservationObservation, observe_reserved_intent
from .installation_intent_state import protected, require
from .installation_issuer import _CUSTODY, _custody, _joined
from .installation_journal_custody import InstallationJournalCleanupPending
from .installation_local_key_custody import LocalKeyOwners
from .installation_originals import review_installation_originals
from .installation_target import observe_installation_target


class OriginalLocalKeyError(ValueError):
    def __init__(self):
        super().__init__("original_local_key_unresolved")


class OriginalLocalKeyCleanupPending(RuntimeError):
    def __init__(self, owner):
        super().__init__("original_local_key_cleanup_unconfirmed")
        self.owner = owner


def _binding(authority, profile_raw):
    profile = strict_json(profile_raw)
    ContractRegistry().validate("DeploymentProfile", profile)
    reference = profile["spec"]["human_access"]["local_binding_key_ref"]
    ContractRegistry().validate("SecretRef", reference)
    require(
        reference["namespace_ref"] == "control"
        and reference["consumer_id"] == "local-authentication"
        and profile["metadata"]["name"] == authority.value["intent"]["deployment_id"]
        and profile["spec"]["namespace_bindings"]["control"]
        == authority.value["intent"]["control_namespace"]
    )
    raw = protected(authority.root / "local-key-authority.json", 8192)
    value = strict_json(raw, max_bytes=8192)
    shape(
        value,
        {"format", "original_authority_sha256", "profile_sha256", "secret_ref", "secret_uid"},
    )
    require(
        raw == canonical_json(value)
        and value["format"] == "aep.original-local-key-authority.v1"
        and value["original_authority_sha256"] == digest(authority.raw)
        and value["profile_sha256"] == digest(profile_raw)
        and value["secret_ref"] == reference
    )
    text(value["secret_uid"])
    return raw, value


class OriginalLocalKey:
    """A live scoped HMAC handle, not raw material or a durable permission receipt."""

    __slots__ = ("_owner", "_raw")

    def __init__(self, owner, raw):
        require(type(owner) is _KeySession and type(raw) is bytes and len(raw) == 32)
        self._owner, self._raw = owner, raw

    @property
    def scope(self):
        return self._owner.scope

    def bind(self, purpose, value):
        try:
            self._owner.live()
            require(self._raw is not None)
            return hmac.new(
                self._raw,
                canonical_json(["aep.local.v1", *self.scope, purpose, value]),
                hashlib.sha256,
            ).hexdigest()
        except Exception as error:
            self._owner.invalidate()
            _raise(error)

    async def refresh(self):
        """Reread exact custody within the original deadline; never extend it."""
        if self._raw is None:
            raise OriginalLocalKeyError()
        await self._owner.refresh()

    def __repr__(self):
        return "<OriginalLocalKey redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Original local key cannot be serialized")


class _KeySession:
    def __init__(self, authority, runtime, witness, directory, cancel, expires, end):
        self.authority, self.runtime, self.witness = authority, runtime, witness
        self.directory, self.cancel, self.expires, self.end = directory, cancel, expires, end
        intent = authority.value["intent"]
        self.scope = intent["deployment_id"], intent["environment_id"]
        self.owners = LocalKeyOwners()
        self.key = self.custody = self.binding = self.binding_raw = None
        self.target_expiry = None
        self.observations = 0
        self.closed = False
        self.usable = False
        self.lock = asyncio.Lock()

    def __repr__(self):
        return "<PrivateOriginalLocalKeySession>"

    def local(self):
        check_cancelled(self.cancel)
        require(monotonic() < self.end and datetime.now(UTC) < self.expires)
        _recheck_authority(self.authority, self.runtime, self.witness)
        if self.binding_raw is not None:
            require(
                protected(self.authority.root / "local-key-authority.json", 8192)
                == self.binding_raw
            )

    def target_live(self):
        self.local()
        require(
            not self.closed
            and self.target_expiry is not None
            and datetime.now(UTC) < self.target_expiry
        )

    def live(self):
        self.target_live()
        require(self.usable)

    async def request_gate(self, request):
        self.target_live()
        require(request.method == "GET")

    async def target(self):
        self.local()
        require(not self.closed and self.observations < 128)
        self.observations += 1
        expected = canonical_json(
            {
                "schema_version": 1,
                **self.authority.value["target"],
                "deployment_id": self.scope[0],
                "environment_id": self.scope[1],
                "expires_at": min(self.expires, datetime.now(UTC) + timedelta(seconds=55)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            }
        )
        path = _write(self.directory, f"target-{self.observations}.json", expected)
        observed = await _joined(
            observe_installation_target(self.runtime, path), self.cancel, self.end
        )
        require(observed.expectation_sha256 == digest(expected))
        self.local()
        self.target_expiry = observed.expires_at
        return observed

    def invalidate(self):
        self.closed = True
        self.usable = False
        self.target_expiry = None
        if self.key is not None:
            self.key._raw = None

    async def refresh(self):
        try:
            async with self.lock:
                self.local()
                require(not self.closed)
                self.usable = False
                self.target_expiry = None
                await self.target()
                ref = self.binding["secret_ref"]
                async with self.custody.observe(
                    ref["secret_name"], ref["key"], expected_uid=self.binding["secret_uid"]
                ) as material:
                    raw = material.reveal()
                    require(type(raw) is bytes and len(raw) == 32)
                    if self.key is not None:
                        require(hmac.compare_digest(raw, self.key._raw))
                    await self.target()
                    self.target_live()
                    if self.key is None:
                        self.key = OriginalLocalKey(self, raw)
                    self.usable = True
        except BaseException as error:
            self.invalidate()
            self.owners.retain(error)
            _raise(error)


def _raise(error):
    if not isinstance(error, Exception) and not isinstance(error, asyncio.CancelledError):
        raise error
    if isinstance(
        error,
        (
            asyncio.CancelledError,
            OriginalLocalKeyCleanupPending,
            InstallationJournalCleanupPending,
            *_CUSTODY,
        ),
    ):
        raise error
    _custody(error)
    raise OriginalLocalKeyError() from None


@asynccontextmanager
async def borrow_original_local_key(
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
    """Authenticate original key custody, independently of any observer receipt.

    The caller still owns operation admission and transaction/effect guards.
    Remote readbacks detect drift; they cannot fence subsequent effects atomically.
    """
    session = None
    try:
        check_cancelled(cancel_event)
        require(type(expires_at) is datetime and expires_at.tzinfo is not None)
        remaining = (expires_at - datetime.now(UTC)).total_seconds()
        require(0 < remaining <= 420)
        end = monotonic() + remaining
        _private_directory(private_directory)
        authority, original, selection, digests = _load_authority(
            environment_root, runtime, witness, original_inputs, selection, review_inputs, verifier
        )
        session = _KeySession(
            authority, runtime, witness, private_directory, cancel_event, expires_at, end
        )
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
        target = await session.target()
        _join_originals(authority, reviewed, selection, review_inputs, target, digests)
        session.binding_raw, session.binding = _binding(authority, reviewed.content.profile)
        session.target_live()
        stop = Event()
        reservation = await _joined(
            asyncio.to_thread(
                observe_reserved_intent,
                authority.root,
                authority.key,
                cancel_event=stop,
                witness=witness,
            ),
            cancel_event,
            min(end, monotonic() + (session.target_expiry - datetime.now(UTC)).total_seconds()),
            stop,
        )
        require(
            type(reservation) is ReservationObservation
            and reservation.outcome == "observed"
            and reservation.operation_id == authority.value["intent"]["operation_id"]
            and reservation.candidate_commit is not None
        )
        session.target_live()
        ca = protected(runtime.ca_file, 65536)
        require(digest(ca) == authority.value["target"]["ca_sha256"])
        session.custody = session.owners.http(runtime, ca, session.request_gate)
        await session.owners.resolver._client.__aenter__()
        await session.refresh()
    except BaseException as error:
        if session is not None:
            session.invalidate()
            session.owners.retain(error)
            if not await session.owners.close():
                raise OriginalLocalKeyCleanupPending(session.owners) from None
        _raise(error)
    consumer_failed = False
    try:
        yield session.key
    except BaseException:
        consumer_failed = True
        raise
    finally:
        session.invalidate()
        if not await session.owners.close():
            raise OriginalLocalKeyCleanupPending(session.owners) from None
        if not consumer_failed:
            try:
                session.local()
            except Exception as error:
                _raise(error)
