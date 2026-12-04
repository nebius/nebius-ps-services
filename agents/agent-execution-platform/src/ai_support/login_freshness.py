"""Pure sensitive-authentication predicates and deployment-owned recovery pin.

Callers supply verified OIDC claims and live, server-owned authority snapshots.
This module does not validate tokens, issue sessions or persist proofs. Load the
recovery pin once at process startup; neither proof operation rereads its file.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ai_support.contracts import ContractRegistry, strict_json

_WINDOW = timedelta(seconds=300)
_SKEW = timedelta(seconds=60)
_MAX_FILE_BYTES = 8192
_AUTHORITY_FIELDS = (
    "tenant_id",
    "principal_id",
    "session_id",
    "provider_id",
    "provider_revision",
    "authorization_revision",
    "recovery_generation",
)


class LoginContractError(ValueError):
    """A fixed, nonsecret freshness-policy rejection."""


def _require(condition: bool) -> None:
    if not condition:
        raise LoginContractError("Freshness policy rejected")


def _string(value: object, *, limit: int = 512) -> None:
    _require(type(value) is str and 0 < len(value) <= limit)


def _revision(value: object) -> None:
    _require(type(value) is int and value >= 0)


def _utc(value: object) -> datetime:
    if not isinstance(value, datetime):
        raise LoginContractError("Freshness policy rejected")
    try:
        _require(value.tzinfo is not None and value.utcoffset() == timedelta(0))
    except (ValueError, TypeError, OverflowError):
        raise LoginContractError("Freshness policy rejected") from None
    return value


@dataclass(frozen=True, slots=True)
class CurrentSession:
    """Live predecessor or successor authority, supplied by its session owner."""

    tenant_id: str
    principal_id: str
    session_id: str
    provider_id: str
    provider_revision: int
    authorization_revision: int
    recovery_generation: str
    issuer: str
    subject: str
    expires_at: datetime

    def __post_init__(self) -> None:
        _authority(self)


@dataclass(frozen=True, slots=True)
class ReauthenticationBinding:
    """Exact predecessor identity and authority captured by the transaction."""

    transaction_id: str
    tenant_id: str
    principal_id: str
    session_id: str
    provider_id: str
    provider_revision: int
    authorization_revision: int
    recovery_generation: str
    issuer: str
    subject: str
    transaction_started_at: datetime
    expires_at: datetime

    def __post_init__(self) -> None:
        _authority(self)
        _string(self.transaction_id)
        started = _utc(self.transaction_started_at)
        _require(timedelta(0) < self.expires_at - started <= _WINDOW)


@dataclass(frozen=True, slots=True)
class OidcEvidence:
    """Already verified signed identity and auth_time; never a raw token."""

    issuer: str
    subject: str
    auth_time: int

    def __post_init__(self) -> None:
        _string(self.issuer, limit=2048)
        _string(self.subject)
        _authenticated_at(self.auth_time)


@dataclass(frozen=True, slots=True)
class PinnedRecoveryGeneration:
    """An immutable value detached from the deployment-owned recovery file."""

    recovery_generation: str

    def __post_init__(self) -> None:
        _string(self.recovery_generation)


def _authority(value: CurrentSession | ReauthenticationBinding) -> None:
    for field in ("tenant_id", "principal_id", "session_id", "provider_id", "recovery_generation"):
        _string(getattr(value, field))
    _revision(value.provider_revision)
    _revision(value.authorization_revision)
    _string(value.issuer, limit=2048)
    _string(value.subject)
    _utc(value.expires_at)


def _authenticated_at(value: object) -> datetime:
    if type(value) is not int:
        raise LoginContractError("Freshness policy rejected")
    try:
        # Integer arithmetic avoids platform time_t limits and float rounding.
        return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(seconds=value)
    except (ValueError, OverflowError):
        raise LoginContractError("Freshness policy rejected") from None


def _file_identity(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_uid,
        info.st_gid,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _protected_file(info: os.stat_result) -> None:
    _require(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_uid in {0, os.geteuid()}
        and not info.st_mode & 0o022
        and 0 < info.st_size <= _MAX_FILE_BYTES
    )


def load_recovery_generation(path: Path) -> PinnedRecoveryGeneration:
    """Read a protected absolute file once; reject observed custody or byte drift."""
    _require(isinstance(path, Path) and path.is_absolute())
    try:
        initial = path.lstat()
        _protected_file(initial)
        # NONBLOCK prevents a replacement FIFO from blocking before fstat.
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            before = os.fstat(descriptor)
            _protected_file(before)
            _require(_file_identity(initial) == _file_identity(before))
            raw = bytearray()
            while len(raw) <= _MAX_FILE_BYTES:
                chunk = os.read(descriptor, _MAX_FILE_BYTES + 1 - len(raw))
                if not chunk:
                    break
                raw.extend(chunk)
            after = os.fstat(descriptor)
            bound = path.lstat()
            _protected_file(after)
            _protected_file(bound)
            _require(
                _file_identity(before) == _file_identity(after) == _file_identity(bound)
                and len(raw) == before.st_size
                and len(raw) <= _MAX_FILE_BYTES
            )
        finally:
            os.close(descriptor)
        value = strict_json(bytes(raw))
        _require(type(value) is dict and set(value) == {"recovery_generation"})
        return PinnedRecoveryGeneration(recovery_generation=value["recovery_generation"])
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        raise LoginContractError("Freshness policy rejected") from None


def _proof(value: object) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise LoginContractError("Freshness policy rejected")
    try:
        candidate = dict(value)
        ContractRegistry().validate("SensitiveAuthenticationProof", candidate)
        _require(candidate["purpose"] == "sensitive_reauthentication")
        _require(candidate["evidence_kind"] == "oidc_auth_time")
        _revision(candidate["provider_revision"])
        _revision(candidate["authorization_revision"])
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        raise LoginContractError("Freshness policy rejected") from None
    return candidate


def _proof_time(value: object) -> datetime:
    if type(value) is not str:
        raise LoginContractError("Freshness policy rejected")
    # Do not depend on optional JSON Schema format-checker packages, or allow
    # fromisoformat's broader syntax and silent sub-microsecond truncation.
    _require(
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
            r"(?:\.[0-9]{1,6})?(?:[Zz]|\+00:00)",
            value,
        )
        is not None
    )
    try:
        return _utc(datetime.fromisoformat(value.upper()))
    except (ValueError, TypeError, OverflowError):
        raise LoginContractError("Freshness policy rejected") from None


def make_oidc_proof(
    *,
    binding: ReauthenticationBinding,
    current: CurrentSession,
    evidence: OidcEvidence,
    recovery: PinnedRecoveryGeneration,
    proof_id: str,
    successor_session_id: str,
    successor_expires_at: datetime,
    verified_at: datetime,
) -> dict[str, Any]:
    """Construct metadata for an exact reauthentication and its live successor."""
    _require(type(binding) is ReauthenticationBinding and type(current) is CurrentSession)
    _require(type(evidence) is OidcEvidence and type(recovery) is PinnedRecoveryGeneration)
    binding.__post_init__()
    current.__post_init__()
    evidence.__post_init__()
    recovery.__post_init__()
    _string(proof_id)
    _string(successor_session_id)
    verified = _utc(verified_at)
    successor_expiry = _utc(successor_expires_at)
    _require(all(getattr(binding, field) == getattr(current, field) for field in _AUTHORITY_FIELDS))
    _require(binding.issuer == current.issuer == evidence.issuer)
    _require(binding.subject == current.subject == evidence.subject)
    _require(current.recovery_generation == recovery.recovery_generation)
    _require(successor_session_id != current.session_id)
    _require(binding.transaction_started_at <= verified < binding.expires_at)
    _require(verified < current.expires_at and verified < successor_expiry)
    authenticated = _authenticated_at(evidence.auth_time)
    _require(authenticated - binding.transaction_started_at >= -_SKEW)
    _require(-_SKEW <= verified - authenticated < _WINDOW)
    try:
        expires = min(authenticated + _WINDOW, verified + _WINDOW, successor_expiry)
    except OverflowError:
        raise LoginContractError("Freshness policy rejected") from None
    return _proof(
        {
            "proof_id": proof_id,
            "purpose": "sensitive_reauthentication",
            "transaction_id": binding.transaction_id,
            "principal_id": current.principal_id,
            "tenant_id": current.tenant_id,
            "session_id": successor_session_id,
            "evidence_kind": "oidc_auth_time",
            "provider_id": current.provider_id,
            "provider_revision": current.provider_revision,
            "authorization_revision": current.authorization_revision,
            "recovery_generation": recovery.recovery_generation,
            "transaction_started_at": binding.transaction_started_at.isoformat(),
            "authenticated_at": authenticated.isoformat(),
            "verified_at": verified.isoformat(),
            "expires_at": expires.isoformat(),
        }
    )


def require_current_proof(
    proof: object,
    *,
    current: CurrentSession,
    recovery: PinnedRecoveryGeneration,
    now: datetime,
) -> None:
    """Admit server-owned proof metadata only against current successor authority."""
    _require(type(current) is CurrentSession and type(recovery) is PinnedRecoveryGeneration)
    current.__post_init__()
    recovery.__post_init__()
    clock = _utc(now)
    candidate = _proof(proof)
    _require(all(candidate[field] == getattr(current, field) for field in _AUTHORITY_FIELDS))
    _require(current.recovery_generation == recovery.recovery_generation)
    started = _proof_time(candidate["transaction_started_at"])
    authenticated = _proof_time(candidate["authenticated_at"])
    verified = _proof_time(candidate["verified_at"])
    expires = _proof_time(candidate["expires_at"])
    _require(started <= verified <= clock < expires <= current.expires_at)
    _require(verified - started < _WINDOW)
    _require(authenticated.microsecond == 0)
    _require(authenticated - started >= -_SKEW)
    _require(-_SKEW <= verified - authenticated < _WINDOW)
    _require(clock - authenticated < _WINDOW)
    _require(expires - authenticated <= _WINDOW and expires - verified <= _WINDOW)
