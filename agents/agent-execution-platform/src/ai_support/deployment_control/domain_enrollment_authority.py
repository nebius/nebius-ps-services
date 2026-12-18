"""Closed protected-purpose grammar. Parsing alone never establishes custody."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain_budgets.enrollment_records import (
    DOMAINS,
    closed,
    decode,
    digest,
    require,
    sha,
    text,
    utc6,
)

AUTHORITY_FIELDS = (
    "format",
    "purpose",
    "domain",
    "enrollment_id",
    "authority_id",
    "identity",
    "installation_operation_id",
    "original_authority_sha256",
    "database_origin_sha256",
    "schema_origin_sha256",
    "journal_pin_sha256",
    "binding_sha256",
    "global_policy_sha256",
    "window_id",
    "window_start",
    "window_end",
)
FILES = {
    "application_db": "application-domain-enrollment-authority.json",
    "knowledge_db": "knowledge-domain-enrollment-authority.json",
    "memory_db": "memory-domain-enrollment-authority.json",
}


def parse_authority(raw):
    """Validate detached bytes; callers must not treat the result as permission."""
    value = closed(decode(raw), AUTHORITY_FIELDS)
    require(value["format"] == "aep.installation-domain-enrollment-authority.v1")
    require(value["purpose"] == "configuration-verification-allocation-v1")
    require(type(value["domain"]) is str and value["domain"] in DOMAINS)
    for key in ("enrollment_id", "authority_id", "window_id"):
        text(value[key])
    for item in closed(
        value["identity"], ("deployment_id", "environment_id", "recovery_generation")
    ).values():
        text(item)
    for key in AUTHORITY_FIELDS:
        if key.endswith("_sha256"):
            sha(value[key])
    operation = value["installation_operation_id"]
    require(
        type(operation) is str
        and re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", operation)
        is not None
    )
    require(str(uuid.UUID(operation)) == operation)
    require(utc6(value["window_start"]) < utc6(value["window_end"]))
    return value


@dataclass(frozen=True, slots=True, repr=False)
class EnrollmentAuthorityRecord:
    """Immutable detached syntax record, explicitly not an authenticated owner."""

    canonical_bytes: bytes

    def __post_init__(self):
        parse_authority(self.canonical_bytes)

    @property
    def record(self):
        return parse_authority(self.canonical_bytes)

    @property
    def digest(self):
        return digest(self.canonical_bytes)


def _original_owner(owner):
    from .domain_enrollment import _DomainEnrollmentOwner
    from .installation_database_authority import _DatabaseOriginals

    require(type(owner) is _DomainEnrollmentOwner, "domain_enrollment_owner_unavailable")
    owner._local()
    require(
        type(owner._lineage.originals) is _DatabaseOriginals, "domain_enrollment_owner_unavailable"
    )


def _join(record, owner):
    from .installation_database_io import validate_payload

    _original_owner(owner)
    value = record.record
    lineage = owner._lineage
    originals = lineage.originals
    payload = validate_payload(strict_json(lineage.payload_raw))
    require(canonical_json(payload) == lineage.payload_raw, "domain_enrollment_scope")
    pin_record = payload["pin_record"]
    require(
        canonical_json(pin_record["pin"]) == originals.journal.pin
        and canonical_json(pin_record["installation"]) == lineage.locator_raw,
        "domain_enrollment_scope",
    )
    initial = originals.journal.installation
    require(
        value["domain"] == originals.profile.domain == payload["binding"]["database_name"]
        and value["identity"] == payload["origin"]["identity"]
        and value["installation_operation_id"] == initial.value["intent"]["operation_id"]
        and value["original_authority_sha256"] == digest(initial.raw)
        and value["database_origin_sha256"] == digest(canonical_json(payload["origin"]))
        and value["schema_origin_sha256"] == digest(canonical_json(payload["schema"]["origin"]))
        and value["journal_pin_sha256"] == digest(canonical_json(pin_record))
        and value["binding_sha256"] == digest(canonical_json(payload["binding"])),
        "domain_enrollment_scope",
    )


@dataclass(frozen=True, slots=True, repr=False)
class _EnrollmentAuthority:
    _owner: object
    record: EnrollmentAuthorityRecord
    _payload: bytes
    _original: bytes
    _root_identity: tuple
    _file_identity: tuple

    def recheck(self):
        from .installation_intent_state import protected

        owner = self._owner
        _original_owner(owner)
        root = owner._lineage.originals.root
        file = root / FILES[owner._lineage.originals.profile.domain]
        require(
            owner._identity(root, directory=True) == self._root_identity
            and owner._identity(file) == self._file_identity
            and protected(file, 16384) == self.record.canonical_bytes
            and owner._lineage.payload_raw == self._payload
            and owner._lineage.originals.journal.installation.raw == self._original,
            "domain_enrollment_owner_unavailable",
        )
        _join(self.record, owner)
        owner._local()
        require(
            owner._identity(root, directory=True) == self._root_identity
            and owner._identity(file) == self._file_identity,
            "domain_enrollment_owner_unavailable",
        )

    def __reduce_ex__(self, protocol):
        raise TypeError("Enrollment purpose custody cannot be serialized")


def _load(owner):
    """Only the exact active owner selects and rereads its fixed protected child."""
    from .installation_intent_state import protected

    _original_owner(owner)
    root = owner._lineage.originals.root
    file = root / FILES[owner._lineage.originals.profile.domain]
    root_identity = owner._identity(root, directory=True)
    file_identity = owner._identity(file)
    record = EnrollmentAuthorityRecord(protected(file, 16384))
    _join(record, owner)
    authority = _EnrollmentAuthority(
        owner,
        record,
        owner._lineage.payload_raw,
        owner._lineage.originals.journal.installation.raw,
        root_identity,
        file_identity,
    )
    authority.recheck()
    return authority
