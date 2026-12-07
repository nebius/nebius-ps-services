"""Independent versioned dispatch witness; never installation issuance authority.

Safety requires atomic conditional writes and independently retained custody.
GET is not assumed current. Only a fresh successful dispatch CAS can permit send.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.journal_storage import (
    RECORD_BYTES,
    JournalStorage,
    StorageObservation,
    opaque,
    version,
)
from ai_support.local_operators.journal_storage import (
    key as storage_key,
)

from .installation_intent_state import IntentError, require


class WitnessConflict(IntentError):
    """An existing record binds a different command or location."""


class InstallationCleanupPending(RuntimeError):
    def __init__(self, owner):
        super().__init__("installation_cleanup_pending")
        self.owner = owner


@dataclass(frozen=True, slots=True, repr=False)
class _Version:
    phase: str
    version_id: str
    etag: str


class InstallationWitness:
    """Own the exact storage and Git children until cleanup has been established.

    Retain InstallationCleanupPending.owner and call its close() to finish only
    cleanup. A false result retains custody; it never authorizes another attempt.
    """

    def __init__(self, storage):
        require(type(storage) is JournalStorage)
        self._storage = storage
        self._git = None
        self._lock = Lock()
        self._active = False

    def __repr__(self):
        return "<PrivateInstallationWitness>"

    def _acquire(self):
        require(self._lock.acquire(blocking=False))
        self._active = True

    def close(self):
        """Join exactly owned work; retain both owners if cleanup is uncertain."""
        clean = True
        if self._git is not None:
            try:
                self._git.close()
                self._git = None
            except BaseException:
                clean = False
        try:
            clean = self._storage.close() is True and clean
        except BaseException:
            clean = False
        if clean and self._active:
            self._active = False
            self._lock.release()
        return clean

    def _location(self):
        """Inspect the actual retained storage binding without dispatch or authority."""
        storage = self._storage
        try:
            require(type(storage) is JournalStorage)
            storage.binding.validate()
            location = {
                name: getattr(storage.binding, name)
                for name in ("storage_binding_id", "endpoint_url", "region", "bucket", "namespace")
            }
            location["ca_sha256"] = hashlib.sha256(storage._ca).hexdigest()
            require(location["ca_sha256"] == storage._ca_sha256)
            return location
        except (ValueError, TypeError, KeyError, AttributeError, OSError):
            raise IntentError() from None

    def _bind(self, state, cancel):
        try:
            location = self._location()
            require(location == state.value["witness"])
            object_key = location["namespace"] + "/installation_reservations/" + state.key
            storage_key(object_key, location["namespace"])
            return _Session(self._storage, state, cancel, object_key)
        except (ValueError, TypeError, KeyError, AttributeError, OSError):
            raise IntentError() from None


class _Session:
    def __init__(self, storage, state, cancel, key):
        self.storage, self.state, self.cancel, self.key = storage, state, cancel, key
        self.expires = datetime.now(UTC) + timedelta(seconds=55)

    def _check(self):
        require(not self.cancel.is_set() and datetime.now(UTC) < self.expires)

    def _call(self, method, *args, **kwargs):
        self._check()
        try:
            result = method(*args, self.expires, **kwargs)
            require(type(result) is StorageObservation and result.local_quiescent is True)
            self._check()
            return result
        except (ValueError, TypeError, KeyError, OSError):
            raise IntentError() from None

    def ready(self):
        require(self._call(self.storage.versioning).state == "verified")

    def raw(self, candidate, phase):
        value = self.state.value
        raw = canonical_json(
            {
                "format": "aep.installation-reservation-witness.v1",
                "intent": value["intent"],
                "repository": value["repository"],
                "expected_head": value["expected_head"],
                "candidate_commit": candidate,
                "witness": value["witness"],
                "phase": phase,
            }
        )
        require(len(raw) <= RECORD_BYTES)
        return raw

    def _read_version(self, observation, candidate, expected_phase=None):
        try:
            version_id, etag = version(observation.version_id), opaque(observation.etag)
            exact = self._call(self.storage.get, self.key, version_id=version_id)
            if exact.state != "verified":
                return None
            require(exact.version_id == version_id and exact.etag == etag)
            require(observation.raw is None or observation.raw == exact.raw)
            value = strict_json(exact.raw, max_bytes=RECORD_BYTES)
            phase = value.get("phase") if type(value) is dict else None
            require(phase in {"prepared", "dispatched", "observed"})
            if exact.raw != self.raw(candidate, phase):
                raise WitnessConflict()
            require(expected_phase is None or phase == expected_phase)
            return _Version(phase, version_id, etag)
        except WitnessConflict:
            raise
        except (ValueError, TypeError, KeyError, RecursionError):
            raise IntentError() from None

    def read(self, candidate):
        current = self._call(self.storage.get, self.key)
        if current.state != "verified":
            return None
        return self._read_version(current, candidate)

    def prepare(self, candidate):
        created = self._call(
            self.storage.put, self.key, self.raw(candidate, "prepared"), create=True
        )
        if created.state == "verified":
            return self._read_version(created, candidate, "prepared")
        return self.read(candidate)

    def transition(self, current, candidate, phase):
        require((current.phase, phase) in {("prepared", "dispatched"), ("dispatched", "observed")})
        written = self._call(
            self.storage.put,
            self.key,
            self.raw(candidate, phase),
            etag=current.etag,
        )
        if written.state != "verified":
            return None
        return self._read_version(written, candidate, phase)
