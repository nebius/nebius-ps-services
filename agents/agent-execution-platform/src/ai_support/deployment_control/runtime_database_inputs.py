"""Protected runtime credential inputs, never authenticated execution authority.

The custodian supplies the fixed files. This reader does not load migration
credentials, authenticate release artifacts, connect or grant a dependent effect.
"""

from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.journal import digest, shape

from .installation_database_authority import _DatabaseRecords, _load_records, _recheck_records
from .installation_database_io import validate_password
from .installation_intent_state import protected, require


@dataclass(frozen=True, slots=True, repr=False)
class _RuntimeDatabaseInputs:
    database: _DatabaseRecords
    raw: bytes
    password: bytes

    def __reduce_ex__(self, protocol):
        raise TypeError("Runtime database inputs cannot be serialized")

    def recheck(self, runtime, witness):
        _recheck_records(self.database, runtime, witness)
        root = self.database.root
        require(protected(root / "runtime-database-custody.json", 8192) == self.raw)
        # Never hash the credential or copy it into a diagnostic record.
        require(protected(root / "runtime-database-password", 4096) == self.password)


def _load(root, runtime, witness, original_inputs, selection, review_inputs, verifier):
    database, original, selection = _load_records(
        root, runtime, witness, original_inputs, selection, review_inputs, verifier
    )
    raw = protected(root / "runtime-database-custody.json", 8192)
    value = strict_json(raw, max_bytes=8192)
    shape(value, {"format", "database_authority_sha256", "profile_sha256", "runtime_secret_ref"})
    require(
        raw == canonical_json(value)
        and value["format"] == "aep.runtime-database-custody.v1"
        and value["database_authority_sha256"] == digest(database.raw)
        and value["profile_sha256"] == database.journal.scope.profile_sha256
        and value["runtime_secret_ref"] == strict_json(database.binding_raw)["runtime_secret_ref"]
    )
    password = protected(root / "runtime-database-password", 4096)
    validate_password(password)
    result = _RuntimeDatabaseInputs(database, raw, password)
    result.recheck(runtime, witness)
    return result, original, selection
