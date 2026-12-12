"""Inert human-lease records; validation supplies no original or current authority."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from zoneinfo import ZoneInfo

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_MAX_REVISION = 9007199254740991
_MAX_BYTES = 32768
_MAX_NODES = 64
_LEASE_INTERVAL = timedelta(seconds=3600)
_ERROR_CODES = frozenset(
    {"invalid_argument", "unavailable", "expired", "capacity_exhausted", "source_conflict"}
)
_ORIGINAL_FIELDS = (
    "tenant_id",
    "user_id",
    "lease_id",
    "identity_provider_id",
    "provider_revision",
    "authorization_revision",
    "recovery_generation",
    "validated_at",
    "expires_at",
)
_EVENT_FIELDS = (
    "schema_version",
    "tenant_id",
    "event_id",
    "operation",
    "lease_id",
    "user_id",
    "lease_sha256",
    "occurred_at",
    "source_transaction_hash",
    "recovery_generation",
)
_WIRE_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")


class HumanLeaseError(ValueError):
    """Fixed diagnostics shared with the later SQL owner, without source values."""

    def __init__(self, code: str):
        if type(code) is not str or code not in _ERROR_CODES:
            raise ValueError("Invalid human lease diagnostic")
        self.code = code
        super().__init__(code)


def _require(condition):
    if not condition:
        raise HumanLeaseError("invalid_argument")


class _Record:
    __slots__ = ()

    def __new__(cls, *args, **kwargs):
        raise HumanLeaseError("invalid_argument")

    def __repr__(self):
        return "<" + type(self).__name__ + ">"


@dataclass(frozen=True, slots=True, init=False, repr=False)
class LeaseCustody(_Record):
    tenant_id: str
    lease_id: str
    user_id: str
    source_session_hash: str
    source_transaction_hash: str
    source_purpose: str
    principal_binding_sha256: str
    identity_provider_id: str
    provider_revision: int
    authorization_revision: int
    recovery_generation: str
    validated_at: datetime
    expires_at: datetime
    original_id_token_expires_at: datetime
    wire_bytes: bytes
    wire_sha256: str


@dataclass(frozen=True, slots=True, init=False, repr=False)
class LeaseRevocationFloor(_Record):
    tenant_id: str
    user_id: str
    minimum_authorization_revision: int
    source_event_id: str | None
    tenant_authorization_revision: int


@dataclass(frozen=True, slots=True, init=False, repr=False)
class LeaseBudget(_Record):
    tenant_id: str
    original_count: int
    charged_bytes: int


@dataclass(frozen=True, slots=True, init=False, repr=False)
class LeasePublicationEvent(_Record):
    schema_version: int
    tenant_id: str
    event_id: str
    operation: str
    lease_id: str
    user_id: str
    lease_sha256: str
    occurred_at: str
    source_transaction_hash: str
    recovery_generation: str


@dataclass(frozen=True, slots=True, init=False, repr=False)
class HumanLeaseSqlSnapshot(_Record):
    schema_version: int
    original_bytes: bytes | None
    original_sha256: str | None
    observed_at: datetime
    current_principal_authorization_revision: int | None
    principal_access_state: str | None
    provider_state: str | None
    current_provider_revision: int | None
    current_recovery_generation: str | None
    minimum_authorization_revision: int | None
    revocation_event_id: str | None
    sql_status: str
    reason_code: str | None

    @property
    def runtime_qualified(self) -> bool:
        return False


def _record(cls, values):
    # Only factories reach this with closed, validated immutable native values.
    record = object.__new__(cls)
    for name, value in zip(cls.__dataclass_fields__, values, strict=True):
        object.__setattr__(record, name, value)
    return record


def _row(value, count):
    _require(type(value) is tuple)
    _require(len(value) == count)
    return value


def _text(value):
    _require(type(value) is str)
    _require(1 <= len(value) <= 512 and "\0" not in value)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise HumanLeaseError("invalid_argument") from None
    return value


def _hex(value, width=64):
    _require(type(value) is str)
    _require(len(value) == width and re.fullmatch(r"[0-9a-f]+", value) is not None)
    return value


def _integer(value, maximum=_MAX_REVISION):
    _require(type(value) is int)
    _require(0 <= value <= maximum)
    return value


def _enum(value, choices):
    _text(value)
    _require(value in choices)
    return value


def _instant(value):
    _require(type(value) is datetime)
    zone = value.tzinfo
    if type(zone) is ZoneInfo:
        _require(type(zone.key) is str and zone.key in ("UTC", "Etc/UTC"))
    else:
        _require(type(zone) is timezone)
    # Only exact native UTC implementations reach offset lookup, never user hooks.
    _require(value.utcoffset() == timedelta(0))
    return value.replace(tzinfo=UTC, fold=0)


def _wire_instant(value):
    _require(type(value) is str)
    _require(len(value) == 27 and _WIRE_TIME.fullmatch(value) is not None)
    try:
        return datetime(
            int(value[:4]),
            int(value[5:7]),
            int(value[8:10]),
            int(value[11:13]),
            int(value[14:16]),
            int(value[17:19]),
            int(value[20:26]),
            tzinfo=UTC,
        )
    except ValueError:
        raise HumanLeaseError("invalid_argument") from None


def _decode(raw):
    _require(type(raw) is bytes)
    _require(1 <= len(raw) <= _MAX_BYTES)
    try:
        value = strict_json(raw, max_bytes=_MAX_BYTES, max_nodes=_MAX_NODES)
        _require(type(value) is dict and canonical_json(value) == raw)
        return value
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise HumanLeaseError("invalid_argument") from None


def _closed(value, fields):
    _require(set(value) == set(fields))


def _registry(value):
    _require(type(value) is ContractRegistry)


def _original(raw, registry):
    _registry(registry)
    value = _decode(raw)
    _closed(value, _ORIGINAL_FIELDS)
    for name in ("tenant_id", "user_id", "identity_provider_id", "recovery_generation"):
        _text(value[name])
    _hex(value["lease_id"], 32)
    _integer(value["provider_revision"])
    _integer(value["authorization_revision"])
    start = _wire_instant(value["validated_at"])
    end = _wire_instant(value["expires_at"])
    _require(start < end and end - start <= _LEASE_INTERVAL)
    try:
        ContractRegistry.validate(registry, "HumanIdentityLease", value)
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        raise HumanLeaseError("invalid_argument") from None
    return value, start, end


def _validate_original(raw: bytes, *, registry: ContractRegistry) -> bytes:
    _original(raw, registry)
    return raw


def _custody_from_row(row: tuple, *, registry: ContractRegistry) -> LeaseCustody:
    _registry(registry)
    _row(row, 16)
    for index in (0, 2, 7, 10):
        _text(row[index])
    _hex(row[1], 32)
    for index in (3, 4, 6, 15):
        _hex(row[index])
    _enum(row[5], ("login", "sensitive_reauthentication"))
    for index in (8, 9):
        _integer(row[index])
    instants = tuple(_instant(row[index]) for index in (11, 12, 13))
    original, start, end = _original(row[14], registry)
    _require(sha256(row[14]).hexdigest() == row[15])
    _require(start == row[11] and end == row[12])
    for name, index in (
        ("tenant_id", 0),
        ("user_id", 2),
        ("lease_id", 1),
        ("identity_provider_id", 7),
        ("provider_revision", 8),
        ("authorization_revision", 9),
        ("recovery_generation", 10),
    ):
        _require(original[name] == row[index])
    _require(row[13].microsecond == 0 and end <= row[13])
    return _record(LeaseCustody, row[:11] + instants + row[14:])


def _floor_from_row(row: tuple) -> LeaseRevocationFloor:
    _row(row, 5)
    _text(row[0])
    _text(row[1])
    _integer(row[2])
    _integer(row[4])
    if row[3] is not None:
        _text(row[3])
    _require(
        (row[2] == 0 and row[3] is None and row[4] == 0)
        or (row[2] > 0 and row[3] is not None and row[4] > 0)
    )
    return _record(LeaseRevocationFloor, row)


def _budget_from_row(row: tuple) -> LeaseBudget:
    _row(row, 3)
    _text(row[0])
    _integer(row[1], 4096)
    _integer(row[2], 67108864)
    _require((row[1] == 0) == (row[2] == 0))
    return _record(LeaseBudget, row)


def _publication_event_from_record(raw: bytes) -> LeasePublicationEvent:
    value = _decode(raw)
    _closed(value, _EVENT_FIELDS)
    _integer(value["schema_version"], 1)
    _require(value["schema_version"] == 1)
    for name in ("tenant_id", "user_id", "recovery_generation"):
        _text(value[name])
    for name in ("event_id", "lease_id"):
        _hex(value[name], 32)
    _enum(value["operation"], ("human_identity_lease_issued",))
    _require(value["event_id"] == value["lease_id"])
    for name in ("lease_sha256", "source_transaction_hash"):
        _hex(value[name])
    _wire_instant(value["occurred_at"])
    return _record(LeasePublicationEvent, tuple(value[name] for name in _EVENT_FIELDS))


def _snapshot_from_fields(values: tuple, *, registry: ContractRegistry) -> HumanLeaseSqlSnapshot:
    _registry(registry)
    _row(values, 13)
    _integer(values[0], 1)
    _require(values[0] == 1)
    observed_at = _instant(values[3])
    if values[1] is not None:
        _validate_original(values[1], registry=registry)
    if values[2] is not None:
        _hex(values[2])
    _require((values[1] is None) == (values[2] is None))
    if values[1] is not None:
        _require(sha256(values[1]).hexdigest() == values[2])
    for index in (4, 7, 9):
        if values[index] is not None:
            _integer(values[index])
    if values[5] is not None:
        _enum(values[5], ("active", "awaiting_assignment", "suspended"))
    if values[6] is not None:
        _enum(values[6], ("draft", "tested", "active", "disabled", "retired"))
    for index in (8, 10):
        if values[index] is not None:
            _text(values[index])
    status = _enum(values[11], ("current", "expired", "revoked", "unavailable"))
    reason = values[12]
    if reason is not None:
        _enum(
            reason,
            (
                "missing_original",
                "invalid_original",
                "missing_current",
                "expired",
                "provider_changed",
                "identity_suspended",
                "recovery_required",
                "explicit_revocation",
                "revision_regression",
                "inconsistent_denial",
            ),
        )
    if status == "unavailable" and reason in ("missing_original", "invalid_original"):
        _require(values[1] is None and all(value is None for value in values[4:11]))
    elif status == "unavailable" and reason in ("missing_current", "inconsistent_denial"):
        _require(values[1] is not None and all(value is None for value in values[4:11]))
    else:
        _require(values[1] is not None and all(value is not None for value in values[4:10]))
        _require(
            (status == "current" and reason is None)
            or (status == "expired" and reason == "expired")
            or (status == "unavailable" and reason == "revision_regression")
            or (
                status == "revoked"
                and reason
                in (
                    "provider_changed",
                    "identity_suspended",
                    "recovery_required",
                    "explicit_revocation",
                )
            )
        )
    return _record(HumanLeaseSqlSnapshot, values[:3] + (observed_at,) + values[4:])
