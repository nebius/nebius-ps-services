"""Separate once-only SQL dispatch under the original retained witness location."""

from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.journal import scope_hash
from ai_support.local_operators.journal_storage import RECORD_BYTES, opaque, version

from .installation_intent_state import require


@dataclass(frozen=True, slots=True, repr=False)
class _Record:
    phase: str
    version_id: str
    etag: str


class _Witness:
    def __init__(self, originals, payload_raw, journal):
        self.originals, self.payload_raw, self.journal = originals, payload_raw, journal
        self.storage = journal.witness._storage
        self.key = (
            originals.journal.installation.value["witness"]["namespace"]
            + "/"
            + originals.profile.witness_namespace("database")
            + "/"
            + scope_hash(originals.journal.scope)
        )

    def raw(self, phase):
        require(phase in ("prepared", "sql_dispatched", "complete"))
        payload = strict_json(self.payload_raw)
        raw = canonical_json(
            {
                "format": self.originals.profile.format("database-witness"),
                **self.originals.profile.extra_fields,
                "origin": payload["origin"],
                "pin_record": payload["pin_record"],
                "witness": self.originals.journal.installation.value["witness"],
                "phase": phase,
            }
        )
        require(len(raw) <= RECORD_BYTES)
        return raw

    def _exact(self, observation, expected=None):
        require(observation.state == "verified")
        vid, etag = version(observation.version_id), opaque(observation.etag)
        exact = self.journal.record.call(self.storage.get, self.key, version_id=vid)
        require(exact.state == "verified" and exact.version_id == vid and exact.etag == etag)
        require(observation.raw is None or observation.raw == exact.raw)
        value = strict_json(exact.raw, max_bytes=RECORD_BYTES)
        require(type(value) is dict and exact.raw == self.raw(value["phase"]))
        require(expected is None or exact.raw == expected)
        return _Record(value["phase"], vid, etag)

    def read(self):
        current = self.journal.record.call(self.storage.get, self.key)
        return self._exact(current) if current.state == "verified" else None

    def prepare(self):
        raw = self.raw("prepared")
        result = self.journal.record.call(self.storage.put, self.key, raw, create=True, effect=True)
        if result.state == "verified":
            return self._exact(result, raw)
        # A conditional prepare can reconcile a retained phase, never a dispatch permit.
        current = self.read()
        require(current is not None)
        return current

    def transition(self, current, phase):
        require(
            (current.phase, phase)
            in {("prepared", "sql_dispatched"), ("sql_dispatched", "complete")}
        )
        raw = self.raw(phase)
        result = self.journal.record.call(
            self.storage.put, self.key, raw, etag=current.etag, effect=True
        )
        require(result.state == "verified")
        return self._exact(result, raw)
