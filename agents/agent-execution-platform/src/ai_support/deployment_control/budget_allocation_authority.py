"""Separate custodian purpose; verification never creates allocation authority."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from ai_support.contracts import canonical_json, strict_json

from .configuration_inputs import PublicationError, digest
from .installation_database_io import validate_payload
from .installation_intent_state import protected

_MIB = 1024**2
_MAX_INTEGER = 2**53 - 1
_FILE = "budget-allocation-authority.json"
_FIELDS = (
    "format",
    "purpose",
    "profile",
    "operation_id",
    "original_authority_sha256",
    "database_origin_sha256",
    "schema_origin_sha256",
    "installation_operation_id",
    "identity",
    "binding_sha256",
    "global_policy_sha256",
    "authority_id",
    "window_id",
    "window_start",
    "window_end",
    "review_sources",
)


class BudgetAllocationError(PublicationError):
    """Content-free diagnostic; never exposes protected purpose or originals."""


def _require(condition, code="budget_allocation_input"):
    if not condition:
        raise BudgetAllocationError(code)


def _closed(value, fields):
    _require(type(value) is dict and len(value) == len(fields))
    _require(all(type(key) is str for key in value) and set(value) == set(fields))
    return value


def _text(value, *, nul=False):
    _require(type(value) is str and 1 <= len(value) <= 512 and (nul or "\x00" not in value))
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        raise BudgetAllocationError("budget_allocation_input") from None
    return value


def _sha(value):
    _require(type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None)
    return value


def _nat(value, maximum=_MAX_INTEGER, minimum=0):
    _require(type(value) is int and minimum <= value <= maximum)
    return value


def _utc6(value):
    _require(
        type(value) is str
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", value)
        is not None
    )
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise BudgetAllocationError("budget_allocation_input") from None


def _decode(raw):
    _require(type(raw) is bytes and 0 < len(raw) <= _MIB)
    try:
        value = strict_json(raw)
        _require(canonical_json(value) == raw)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise BudgetAllocationError("budget_allocation_input") from None


def _purpose(raw):
    value = _closed(_decode(raw), _FIELDS)
    for name, expected in (
        ("format", "aep.installation-budget-allocation-authority.v1"),
        ("purpose", "configuration-verification-allocation-v1"),
        ("profile", "configuration-verification-only-v1"),
    ):
        _require(type(value[name]) is str and value[name] == expected)
    operation = value["operation_id"]
    _require(
        type(operation) is str
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", operation) is not None
    )
    installation = value["installation_operation_id"]
    _require(
        type(installation) is str
        and re.fullmatch(
            "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", installation
        )
        is not None
        and str(uuid.UUID(installation)) == installation
    )
    for key in _FIELDS:
        if key.endswith("_sha256"):
            _sha(value[key])
    for item in _closed(
        value["identity"], ("deployment_id", "environment_id", "recovery_generation")
    ).values():
        _text(item)
    for key in ("authority_id", "window_id"):
        _text(value[key])
    _require(_utc6(value["window_start"]) < _utc6(value["window_end"]), "budget_allocation_window")
    sources = value["review_sources"]
    _require(type(sources) is list and 1 <= len(sources) <= 256)
    previous = None
    for source in sources:
        _closed(source, ("source_environment_id", "repository_binding_id", "review_policy_digest"))
        key = canonical_json(
            [
                _text(source["source_environment_id"]),
                _text(source["repository_binding_id"], nul=True),
                _sha(source["review_policy_digest"]),
            ]
        )
        _require(previous is None or previous < key)
        previous = key
    return value


def _join(value, payload, original):
    _require(
        value["original_authority_sha256"] == digest(original.raw)
        and value["database_origin_sha256"] == digest(canonical_json(payload["origin"]))
        and value["schema_origin_sha256"] == digest(canonical_json(payload["schema"]["origin"]))
        and value["binding_sha256"] == digest(canonical_json(payload["binding"]))
        and value["identity"] == payload["origin"]["identity"]
        and value["installation_operation_id"] == original.value["intent"]["operation_id"]
        and value["operation_id"]
        not in (
            value["installation_operation_id"],
            payload["origin"]["operation_id"],
            payload["schema"]["origin"]["operation_id"],
        ),
        "budget_allocation_scope",
    )


@dataclass(frozen=True, slots=True, repr=False)
class _AllocationAuthority:
    _owner: object
    raw: bytes
    _payload: bytes
    _original: bytes
    _root_identity: tuple
    _file_identity: tuple

    @property
    def value(self):
        return _purpose(self.raw)

    def recheck(self):
        owner = self._owner
        _original_owner(owner)
        root = owner._lineage.originals.root
        _require(
            owner._identity(root, directory=True) == self._root_identity
            and owner._identity(root / _FILE) == self._file_identity
            and protected(root / _FILE, _MIB) == self.raw
            and owner._lineage.payload_raw == self._payload
            and owner._lineage.originals.journal.installation.raw == self._original,
            "budget_allocation_owner_unavailable",
        )
        _join(
            self.value,
            validate_payload(strict_json(self._payload)),
            owner._lineage.originals.journal.installation,
        )
        owner._local()
        _require(
            owner._identity(root, directory=True) == self._root_identity
            and owner._identity(root / _FILE) == self._file_identity,
            "budget_allocation_owner_unavailable",
        )

    def __reduce_ex__(self, protocol):
        raise TypeError("Allocation purpose custody cannot be serialized")


def _original_owner(owner):
    from .configuration_database import _ConfigurationDatabase

    _require(type(owner) is _ConfigurationDatabase, "budget_allocation_owner_unavailable")
    owner._local()


def _load(owner):
    """Only the exact active original owner selects the protected direct child."""
    _original_owner(owner)
    root = owner._lineage.originals.root
    root_identity = owner._identity(root, directory=True)
    file_identity = owner._identity(root / _FILE)
    raw = protected(root / _FILE, _MIB)
    value = _purpose(raw)
    payload = validate_payload(strict_json(owner._lineage.payload_raw))
    original = owner._lineage.originals.journal.installation
    _join(value, payload, original)
    result = _AllocationAuthority(
        owner, raw, owner._lineage.payload_raw, original.raw, root_identity, file_identity
    )
    result.recheck()
    return result
