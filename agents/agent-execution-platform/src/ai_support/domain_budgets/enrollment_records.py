"""Closed enrollment records and finite accounting; data is never custody authority."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime

from ai_support.contracts import canonical_json, strict_json

RECORD_BYTES = 16 * 1024
HEAD_BYTES = 32 * 1024
MAX_BYTES = 64 * 1024**2
MAX_ROWS = 4096
MAX_INTEGER = 2**53 - 1
CLOSE_ROWS = 2
CLOSE_BYTES = 96 * 1024
DOMAINS = ("application_db", "knowledge_db", "memory_db")
COMMAND_FIELDS = (
    "schema_version",
    "action",
    "operation_id",
    "enrollment_id",
    "expected_revision",
    "expected_fence",
    "authority_sha256",
)


class EnrollmentError(ValueError):
    """A fixed diagnostic without protected input content."""

    def __init__(self, code="domain_enrollment_input"):
        super().__init__(code)


def require(value, code="domain_enrollment_input"):
    if not value:
        raise EnrollmentError(code)


def closed(value, fields):
    require(type(value) is dict and all(type(k) is str for k in value))
    require(set(value) == set(fields))
    return value


def text(value):
    require(type(value) is str and 1 <= len(value) <= 512 and "\x00" not in value)
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        raise EnrollmentError() from None
    return value


def natural(value, maximum=MAX_INTEGER):
    require(type(value) is int and 0 <= value <= maximum)
    return value


def sha(value):
    require(type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None)
    return value


def utc6(value):
    require(
        type(value) is str
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", value)
        is not None
    )
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise EnrollmentError() from None


def operation_id(value):
    require(
        type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value) is not None
    )
    return value


def digest(raw):
    require(type(raw) is bytes)
    return hashlib.sha256(raw).hexdigest()


def decode(raw, maximum=RECORD_BYTES):
    require(type(raw) is bytes and 0 < len(raw) <= maximum)
    try:
        value = strict_json(raw, max_bytes=maximum)
        require(canonical_json(value) == raw)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise EnrollmentError() from None


def encode(value, maximum=RECORD_BYTES):
    try:
        raw = canonical_json(value)
        require(0 < len(raw) <= maximum)
        return raw
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise EnrollmentError() from None


@dataclass(frozen=True, slots=True, repr=False)
class EnrollmentCommand:
    """Immutable command bytes; a parsed command does not authorize execution."""

    canonical_bytes: bytes

    def __post_init__(self):
        value = closed(decode(self.canonical_bytes), COMMAND_FIELDS)
        require(type(value["schema_version"]) is int and value["schema_version"] == 1)
        require(type(value["action"]) is str and value["action"] in ("enroll", "close"))
        operation_id(value["operation_id"])
        text(value["enrollment_id"])
        sha(value["authority_sha256"])
        revision, fence = (natural(value[k]) for k in ("expected_revision", "expected_fence"))
        require(
            (revision == fence == 0) if value["action"] == "enroll" else revision > 0 and fence > 0
        )

    @property
    def record(self):
        return decode(self.canonical_bytes)

    @property
    def digest(self):
        return digest(self.canonical_bytes)


@dataclass(frozen=True, slots=True)
class Capacity:
    """Conservative complete source, metadata and future costs, never a source proof."""

    source_rows: int
    source_bytes: int
    metadata_rows: int = 0
    metadata_bytes: int = 0
    reserved_rows: int = 0
    reserved_bytes: int = 0

    def __post_init__(self):
        for value in (self.source_rows, self.metadata_rows, self.reserved_rows):
            natural(value, MAX_ROWS)
        for value in (self.source_bytes, self.metadata_bytes, self.reserved_bytes):
            natural(value, MAX_BYTES)
        require(self.rows <= MAX_ROWS and self.bytes <= MAX_BYTES, "domain_enrollment_capacity")

    @property
    def rows(self):
        return self.source_rows + self.metadata_rows + self.reserved_rows

    @property
    def bytes(self):
        return self.source_bytes + self.metadata_bytes + self.reserved_bytes

    def admit(self, *, rows, bytes_, future_rows=0, future_bytes=0):
        """New aliases, tails and liabilities consume ordinary spare capacity."""
        for number in (rows, bytes_, future_rows, future_bytes):
            natural(number)
        return Capacity(
            self.source_rows,
            self.source_bytes,
            self.metadata_rows + rows,
            self.metadata_bytes + bytes_,
            self.reserved_rows + future_rows,
            self.reserved_bytes + future_bytes,
        )

    def consume(self, *, reserved_rows, reserved_bytes, rows, bytes_):
        """Consume only an authenticated owner's particular terminal reservation."""
        for number in (reserved_rows, reserved_bytes, rows, bytes_):
            natural(number)
        require(
            rows <= reserved_rows <= self.reserved_rows
            and bytes_ <= reserved_bytes <= self.reserved_bytes,
            "domain_enrollment_capacity",
        )
        return Capacity(
            self.source_rows,
            self.source_bytes,
            self.metadata_rows + rows,
            self.metadata_bytes + bytes_,
            self.reserved_rows - reserved_rows,
            self.reserved_bytes - reserved_bytes,
        )


def remaining_c10_tails(state, revoked):
    """Tail reservation arithmetic only; it neither authenticates nor adopts a grant."""
    require(type(state) is str and state in ("issued", "held", "claimed", "unknown", "completed"))
    require(type(revoked) is bool)
    return {"issued": 4, "held": 3, "claimed": 2, "unknown": 1, "completed": 0}[state] + (
        not revoked
    )


def reserve_c10(capacity, *, state, revoked, completion_rows, completion_bytes, initial_tail_bytes):
    """Preserve the existing completion-growth cost and every possible future tail."""
    require(type(capacity) is Capacity)
    natural(completion_rows, MAX_ROWS)
    natural(completion_bytes, MAX_BYTES)
    natural(initial_tail_bytes, RECORD_BYTES)
    require(initial_tail_bytes > 0)
    tails = remaining_c10_tails(state, revoked)
    return capacity.admit(
        rows=1,
        bytes_=initial_tail_bytes,
        future_rows=completion_rows + tails,
        future_bytes=completion_bytes + tails * RECORD_BYTES,
    )
