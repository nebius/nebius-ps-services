"""Fixed original database custody and immutable nonsecret SQL provenance."""

from __future__ import annotations

from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.binding import validate_binding
from ai_support.local_operators.journal import (
    InstallationLocator,
    digest,
    identity,
    sha,
    shape,
    text,
)

from .installation_intent_state import protected, require
from .installation_journal_authority import _load as _load_journal
from .installation_journal_authority import _recheck as _recheck_journal
from .kubernetes_ownership import _tls_bytes


@dataclass(frozen=True, slots=True, repr=False)
class _DatabaseRecords:
    journal: object
    raw: bytes
    binding_raw: bytes
    ca: bytes

    @property
    def root(self):
        return self.journal.root

    @property
    def value(self):
        return strict_json(self.raw)

    def payload(self, locator):
        require(type(locator) is InstallationLocator)
        installation = locator.values()
        require(locator.raw == canonical_json(installation))
        require(
            installation
            == self.journal.locator(installation["pin_uid"], installation["genesis_head"])
        )
        origin = {
            "format": "aep.installation-database-origin.v1",
            "original_authority_sha256": self.value["original_authority_sha256"],
            "journal_authority_sha256": self.value["journal_authority_sha256"],
            "database_authority_sha256": digest(self.raw),
            "identity": identity(self.journal.scope),
            "operation_id": self.value["operation_id"],
            "profile_sha256": self.value["profile_sha256"],
            "binding_sha256": self.value["binding_sha256"],
            "target": self.value["target"],
            "original_target": self.journal.installation.value["target"],
            "installation": installation,
        }
        return canonical_json(
            {
                "binding": strict_json(self.binding_raw),
                "target": self.value["target"],
                "origin": origin,
                "pin_record": {"pin": strict_json(self.journal.pin), "installation": installation},
            }
        )


@dataclass(frozen=True, slots=True, repr=False)
class _DatabaseOriginals(_DatabaseRecords):
    password: bytes


def _load_records(root, runtime, witness, original_inputs, selection, review_inputs, verifier):
    """Capture nonsecret records only; signed review and effect admission are separate."""
    from .installation_database_io import validate_target

    journal, original, selection = _load_journal(
        root, runtime, witness, original_inputs, selection, review_inputs, verifier
    )
    raw = protected(root / "database-authority.json")
    value = strict_json(raw)
    shape(
        value,
        {
            "format",
            "original_authority_sha256",
            "journal_authority_sha256",
            "identity",
            "operation_id",
            "profile_sha256",
            "binding_sha256",
            "target",
        },
    )
    require(
        value["format"] == "aep.installation-database-authority.v1" and raw == canonical_json(value)
    )
    require(sha(value["original_authority_sha256"]) == digest(journal.installation.raw))
    require(sha(value["journal_authority_sha256"]) == digest(journal.raw))
    require(value["identity"] == identity(journal.scope))
    text(value["operation_id"])
    require(
        value["operation_id"]
        not in (journal.value["operation_id"], journal.installation.value["intent"]["operation_id"])
    )
    require(sha(value["profile_sha256"]) == digest(journal.profile))
    binding = validate_binding(
        strict_json(journal.profile)["spec"]["domain_databases"]["application"]
    )
    require(binding["database_name"] == "application_db")
    binding_raw = canonical_json(binding)
    require(sha(value["binding_sha256"]) == digest(binding_raw))
    require(validate_target(value["target"]) == value["target"])
    ca = protected(root / "database-ca.pem", 65536)
    require(digest(ca) == value["target"]["ca_sha256"])
    _tls_bytes(ca)
    result = _DatabaseRecords(journal, raw, binding_raw, ca)
    _recheck_records(result, runtime, witness)
    return result, original, selection


def _recheck_records(originals, runtime, witness):
    _recheck_journal(originals.journal, runtime, witness)
    require(protected(originals.root / "database-authority.json") == originals.raw)
    require(protected(originals.root / "database-ca.pem", 65536) == originals.ca)


def _load(root, runtime, witness, original_inputs, selection, review_inputs, verifier):
    from .installation_database_io import validate_password

    records, original, selection = _load_records(
        root, runtime, witness, original_inputs, selection, review_inputs, verifier
    )
    password = protected(root / "database-password", 4096)
    validate_password(password)
    result = _DatabaseOriginals(
        records.journal, records.raw, records.binding_raw, records.ca, password
    )
    _recheck(result, runtime, witness)
    return result, original, selection


def _recheck(originals, runtime, witness):
    _recheck_records(originals, runtime, witness)
    # The transient credential is compared directly, never hashed or serialized.
    require(protected(originals.root / "database-password", 4096) == originals.password)
