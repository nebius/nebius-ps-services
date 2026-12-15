"""Private upload observations and the explicit, release-owned local text profile.

These records confer no authorization, capacity, dispatch claim or DB transition.
The workspace API owns those decisions and every spool descriptor's lifetime.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Literal

MIB = 1024 * 1024
PROFILE_ID = "private-text-v1"
MEDIA_TYPES = ("text/plain", "text/markdown")
CLASSIFICATION = "evidence"
MAX_UPLOAD_BYTES = 100 * MIB
MAX_MANIFEST_BYTES = 4 * MIB
MAX_MANIFEST_ENTRIES = 10_000
MAX_RETAINED_REVISIONS = 1_000
MAX_OUTSTANDING_UPLOADS = 4
ADMISSION_SECONDS = 3_600
TRANSFER_SECONDS = 600
TRANSFER_SLOTS = 2
SPOOL_BYTES = 200 * MIB
ORPHAN_GRACE_SECONDS = 3_600
GC_BATCH_OBJECTS = 32
GC_SECONDS = 60
SDK_CONNECT_SECONDS = 5
SDK_READ_SECONDS = 30
SCAN_SLOTS = 1
SCAN_CPUS = 1
SCAN_MEMORY_BYTES = 128 * MIB
SCAN_PIDS = 16
SCAN_SECONDS = 60
SCAN_RESULT_BYTES = 4_096
IO_CHUNK_BYTES = 64 * 1024

# Only ASCII strings, integral numbers and arrays: this encoding equals RFC 8785.
# No caller can mutate the profile or treat a supplied policy as new authority.
PROFILE = MappingProxyType(
    {
        "id": PROFILE_ID,
        "media_types": MEDIA_TYPES,
        "classification": CLASSIFICATION,
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "max_manifest_bytes": MAX_MANIFEST_BYTES,
        "max_manifest_entries": MAX_MANIFEST_ENTRIES,
        "max_retained_revisions": MAX_RETAINED_REVISIONS,
        "max_outstanding_uploads": MAX_OUTSTANDING_UPLOADS,
        "admission_seconds": ADMISSION_SECONDS,
        "transfer_seconds": TRANSFER_SECONDS,
        "transfer_slots": TRANSFER_SLOTS,
        "spool_bytes": SPOOL_BYTES,
        "orphan_grace_seconds": ORPHAN_GRACE_SECONDS,
        "gc_batch_objects": GC_BATCH_OBJECTS,
        "gc_seconds": GC_SECONDS,
        "sdk_connect_seconds": SDK_CONNECT_SECONDS,
        "sdk_read_seconds": SDK_READ_SECONDS,
        "scan_slots": SCAN_SLOTS,
        "scan_cpus": SCAN_CPUS,
        "scan_memory_bytes": SCAN_MEMORY_BYTES,
        "scan_pids": SCAN_PIDS,
        "scan_seconds": SCAN_SECONDS,
        "scan_result_bytes": SCAN_RESULT_BYTES,
        "io_chunk_bytes": IO_CHUNK_BYTES,
        "committed_retention": "retain_until_authorized_purge",
    }
)
PROFILE_DIGEST = hashlib.sha256(
    json.dumps(dict(PROFILE), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
).hexdigest()

MediaType = Literal["text/plain", "text/markdown"]


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class WriteIntent:
    storage_binding_id: str
    object_id: str
    operation_id: str
    intent_digest: str
    expected_sha256: str
    expected_bytes: int
    media_type: MediaType


def valid_provider_version(value: object) -> bool:
    return (
        type(value) is str
        and 1 <= len(value) <= 1024
        and value != "null"
        and all(33 <= ord(c) <= 126 for c in value)
    )


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class StorageVersion:
    storage_binding_id: str
    object_id: str
    provider_version_id: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class VerifiedCustody:
    version: StorageVersion
    operation_id: str
    intent_digest: str
    sha256: str
    bytes: int
    media_type: MediaType

    @classmethod
    def from_record(cls, value):
        return cls(**{**value, "version": StorageVersion(**value["version"])})


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class PutObservation:
    state: Literal["candidate", "unknown", "rejected"]
    local_quiescent: bool = False
    # False is a proven local refusal before send; None is an uncertain effect.
    dispatched: bool | None = None
    version: StorageVersion | None = None
    blocking_code: str | None = None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class CustodyObservation:
    """No result proves writer quiescence or releases a reservation.

    For verified reads the destination is still API-owned and writable. The API
    seals/reopens it before constructing VerifiedSpool. Failed reads may leave
    partial bytes; cleanup remains with the API.
    """

    state: Literal["verified", "unknown", "ambiguous", "mismatch", "unavailable"]
    local_quiescent: bool = False
    custody: VerifiedCustody | None = None
    blocking_code: str | None = None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class DeleteObservation:
    state: Literal["absent", "unknown", "still_present"]
    local_quiescent: bool = False
    blocking_code: str | None = None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ScanIntent:
    scan_id: str
    engine_binding_id: str
    custody_identity: str
    input_binding_digest: str
    expected_sha256: str
    expected_bytes: int
    media_type: MediaType
    policy_digest: str
    scanner_profile_digest: str
    image_digest: str
    deadline: datetime

    @classmethod
    def from_record(cls, value):
        return cls(**{**value, "deadline": datetime.fromisoformat(value["deadline"])})


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ScanHandle:
    engine_identity: str
    scan_id: str
    runtime_identity: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ScanStart:
    handle: ScanHandle | None
    # True acknowledges create/start; False proves local no-send; None is unknown.
    dispatched: bool | None
    local_quiescent: bool = False


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ScanObservation:
    scan_id: str
    engine_identity: str
    runtime_identity: str | None
    phase: Literal["absent", "created", "running", "exited", "unknown"]
    verdict: Literal["accepted", "blocked"] | None
    input_binding_digest: str
    actual_sha256: str | None
    actual_bytes: int | None
    policy_digest: str
    scanner_profile_digest: str
    blocking_code: str | None
    quiescent: bool


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class ScanCleanup:
    scan_id: str
    engine_identity: str
    runtime_identity: str | None
    cleaned: bool
    quiescent: bool
    blocking_code: str | None
