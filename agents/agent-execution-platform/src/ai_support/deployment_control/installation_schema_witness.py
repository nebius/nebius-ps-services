"""Fresh-schema dispatch phases in the independently retained original witness."""

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.journal import scope_hash
from ai_support.local_operators.journal_storage import RECORD_BYTES

from .installation_database_witness import _Witness
from .installation_intent_state import require


class _SchemaWitness(_Witness):
    def __init__(self, originals, payload_raw, journal):
        super().__init__(originals, payload_raw, journal)
        self.key = (
            originals.journal.installation.value["witness"]["namespace"]
            + "/"
            + originals.profile.witness_namespace("schema")
            + "/"
            + scope_hash(originals.journal.scope)
        )

    def raw(self, phase):
        require(phase in ("prepared", "sql_dispatched", "complete"))
        payload = strict_json(self.payload_raw)
        raw = canonical_json(
            {
                "format": self.originals.profile.format("schema-witness"),
                **self.originals.profile.extra_fields,
                "schema": payload["schema"],
                "database_origin": payload["origin"],
                "witness": self.originals.journal.installation.value["witness"],
                "phase": phase,
            }
        )
        require(len(raw) <= RECORD_BYTES)
        return raw
