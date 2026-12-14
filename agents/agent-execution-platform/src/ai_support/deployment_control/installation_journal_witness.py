"""Finite version-bound journal effects; GET never grants a dispatch permission.

Safety assumes independently retained records and atomic provider conditional
writes. Versioning alone does not establish either property.
"""

from __future__ import annotations

from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.journal import ObjectVersion, digest, identity, scope_hash, text
from ai_support.local_operators.journal_storage import (
    RECORD_BYTES,
    StorageObservation,
    opaque,
    version,
)

from .installation_intent_state import require

PHASES = ("prepared", "pin_dispatched", "pin_observed", "genesis_dispatched", "complete")


@dataclass(frozen=True, slots=True, repr=False)
class _Record:
    phase: str
    pin_uid: str | None
    genesis_head: dict | None
    version_id: str
    etag: str


class _Witness:
    def __init__(self, originals, storage, gate, expires):
        self.originals, self.storage, self.gate, self.expires = originals, storage, gate, expires
        self.key = (
            originals.installation.value["witness"]["namespace"]
            + "/journal_initializations/"
            + scope_hash(originals.scope)
        )

    def raw(self, phase, pin_uid=None, genesis_head=None):
        require(phase in PHASES)
        require((pin_uid is None) == (phase in ("prepared", "pin_dispatched")))
        require((genesis_head is None) == (phase != "complete"))
        if pin_uid is not None:
            text(pin_uid)
        if genesis_head is not None:
            observed = ObjectVersion.parse(
                genesis_head, self.originals.binding.head_key(self.originals.scope)
            )
            require(
                observed.sha256 == digest(self.originals.genesis)
                and observed.bytes == len(self.originals.genesis)
            )
        value = self.originals.value
        raw = canonical_json(
            {
                "format": "aep.installation-journal-witness.v1",
                "original_authority_sha256": value["original_authority_sha256"],
                "journal_authority_sha256": digest(self.originals.raw),
                "identity": identity(self.originals.scope),
                "initialization_id": value["initialization_id"],
                "operation_id": value["operation_id"],
                "target": self.originals.installation.value["target"],
                "witness": self.originals.installation.value["witness"],
                "pin_sha256": digest(self.originals.pin),
                "genesis_sha256": digest(self.originals.genesis),
                "phase": phase,
                "pin_uid": pin_uid,
                "genesis_head": genesis_head,
                "installation": self.originals.locator(pin_uid, genesis_head)
                if phase == "complete"
                else None,
            }
        )
        require(len(raw) <= RECORD_BYTES)
        return raw

    def call(self, method, *args, effect=False, **kwargs):
        self.gate(effect=effect)
        result = method(*args, self.expires(), **kwargs)
        require(type(result) is StorageObservation and result.local_quiescent is True)
        self.gate(effect=effect)
        return result

    def ready(self):
        require(self.call(self.storage.versioning).state == "verified")

    def _exact(self, result, expected=None):
        require(result.state == "verified")
        version_id, etag = version(result.version_id), opaque(result.etag)
        exact = self.call(self.storage.get, self.key, version_id=version_id)
        require(exact.state == "verified" and exact.version_id == version_id and exact.etag == etag)
        require(result.raw is None or result.raw == exact.raw)
        value = strict_json(exact.raw, max_bytes=RECORD_BYTES)
        require(type(value) is dict)
        phase, pin_uid, genesis_head = value["phase"], value["pin_uid"], value["genesis_head"]
        require(exact.raw == self.raw(phase, pin_uid, genesis_head))
        require(expected is None or exact.raw == expected)
        return _Record(phase, pin_uid, genesis_head, version_id, etag)

    def read(self):
        current = self.call(self.storage.get, self.key)
        return self._exact(current) if current.state == "verified" else None

    def prepare(self):
        raw = self.raw("prepared")
        created = self.call(self.storage.put, self.key, raw, create=True, effect=True)
        if created.state == "verified":
            return self._exact(created, raw)
        # This read may recover a phase, never an effect's dispatch acknowledgement.
        found = self.read()
        require(found is not None)
        return found

    def transition(self, current, phase, *, pin_uid=None, genesis_head=None):
        require((current.phase, phase) in set(zip(PHASES, PHASES[1:], strict=False)))
        if current.pin_uid is not None:
            require(pin_uid == current.pin_uid)
        raw = self.raw(phase, pin_uid, genesis_head)
        written = self.call(self.storage.put, self.key, raw, etag=current.etag, effect=True)
        # A lost/ambiguous CAS is consumed. A subsequent GET cannot revive it.
        require(written.state == "verified")
        return self._exact(written, raw)
