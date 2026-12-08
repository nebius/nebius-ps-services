"""Extension quarantine identities; none represent validation or execution authority."""

from __future__ import annotations

from dataclasses import dataclass

MAX_BYTES = 50 * 1024 * 1024
TRANSFER_SECONDS = 600
QUALIFICATION_SECONDS = 300
EXPIRY_SECONDS = 24 * 60 * 60
IO_CHUNK_BYTES = 64 * 1024


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class UploadIntent:
    artifact_id: str
    sha256: str
    size_bytes: int
    scope_digest: str


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class Observation:
    version: str | None = None
    verified: bool = False
    absent: bool = False
    sent: bool | None = None
    local_quiescent: bool = False
