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

from .installation_domain_profiles import (
    DATABASE_AUTHORITY_FIELDS,
    PROFILES,
    SCHEMA_AUTHORITY_FIELDS,
    domain_profile,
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

    @property
    def profile(self):
        return domain_profile(self.value.get("domain", "application_db"))

    def payload(self, locator):
        require(type(locator) is InstallationLocator)
        installation = locator.values()
        require(locator.raw == canonical_json(installation))
        require(
            installation
            == self.journal.locator(installation["pin_uid"], installation["genesis_head"])
        )
        origin = {
            "format": self.profile.format("database-origin"),
            **self.profile.extra_fields,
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


def _load_records(
    root,
    runtime,
    witness,
    original_inputs,
    selection,
    review_inputs,
    verifier,
    *,
    domain="application_db",
):
    """Capture nonsecret records only; signed review and effect admission are separate."""
    from .installation_database_io import validate_target

    journal, original, selection = _load_journal(
        root, runtime, witness, original_inputs, selection, review_inputs, verifier
    )
    profile = domain_profile(domain)
    raw = protected(root / profile.file("database-authority"))
    value = strict_json(raw)
    shape(
        value,
        {
            "format",
            *profile.extra_fields,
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
        value["format"] == profile.format("database-authority")
        and raw == canonical_json(value)
        and all(value[key] == expected for key, expected in profile.extra_fields.items())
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
        strict_json(journal.profile)["spec"]["domain_databases"][profile.key]
    )
    require(binding["database_name"] == profile.domain)
    binding_raw = canonical_json(binding)
    require(sha(value["binding_sha256"]) == digest(binding_raw))
    require(validate_target(value["target"]) == value["target"])
    ca = protected(root / profile.file("database-ca"), 65536)
    require(digest(ca) == value["target"]["ca_sha256"])
    _tls_bytes(ca)
    result = _DatabaseRecords(journal, raw, binding_raw, ca)
    _recheck_records(result, runtime, witness)
    return result, original, selection


def _recheck_records(originals, runtime, witness):
    _recheck_journal(originals.journal, runtime, witness)
    require(
        protected(originals.root / originals.profile.file("database-authority")) == originals.raw
    )
    require(
        protected(originals.root / originals.profile.file("database-ca"), 65536) == originals.ca
    )
    _operation_scope(originals)


def _operation_scope(originals):
    """Check genuine available originals; never assert cross-workspace uniqueness."""
    journal = originals.journal
    operations = [
        journal.value["operation_id"],
        journal.installation.value["intent"]["operation_id"],
    ]
    bindings = strict_json(journal.profile)["spec"]["domain_databases"]
    for profile in PROFILES.values():
        database_raw = None
        for kind, fields in (
            ("database-authority", DATABASE_AUTHORITY_FIELDS),
            ("schema-authority", SCHEMA_AUTHORITY_FIELDS),
        ):
            path = originals.root / profile.file(kind)
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            raw = protected(path)
            value = strict_json(raw)
            shape(value, set(fields) | set(profile.extra_fields))
            require(raw == canonical_json(value) and value["format"] == profile.format(kind))
            require(all(value[key] == expected for key, expected in profile.extra_fields.items()))
            text(value["operation_id"])
            for key in value:
                if key.endswith("_sha256"):
                    sha(value[key])
            operations.append(value["operation_id"])
            if kind == "database-authority":
                database_raw = raw
                binding = validate_binding(bindings[profile.key])
                require(binding["database_name"] == profile.domain)
                require(value["original_authority_sha256"] == digest(journal.installation.raw))
                require(value["journal_authority_sha256"] == digest(journal.raw))
                require(value["identity"] == identity(journal.scope))
                require(value["profile_sha256"] == digest(journal.profile))
                require(value["binding_sha256"] == digest(canonical_json(binding)))
            else:
                require(database_raw is not None)
                require(value["database_authority_sha256"] == digest(database_raw))
                require(
                    value["release_manifest_sha256"]
                    == journal.installation.value["intent"]["release_sha256"]
                )
    require(len(operations) == len(set(operations)))


def _load(
    root,
    runtime,
    witness,
    original_inputs,
    selection,
    review_inputs,
    verifier,
    *,
    domain="application_db",
):
    from .installation_database_io import validate_password

    records, original, selection = _load_records(
        root, runtime, witness, original_inputs, selection, review_inputs, verifier, domain=domain
    )
    password = protected(root / records.profile.file("database-password"), 4096)
    validate_password(password)
    result = _DatabaseOriginals(
        records.journal, records.raw, records.binding_raw, records.ca, password
    )
    _recheck(result, runtime, witness)
    return result, original, selection


def _recheck(originals, runtime, witness):
    _recheck_records(originals, runtime, witness)
    # The transient credential is compared directly, never hashed or serialized.
    require(
        protected(originals.root / originals.profile.file("database-password"), 4096)
        == originals.password
    )
