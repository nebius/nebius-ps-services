"""Closed private inputs and exclusive protected enrollment disclosure."""

from __future__ import annotations

import hashlib
import os
import re
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.login_freshness import PinnedRecoveryGeneration

POLICY = "local-operator-v1"
FACTOR_BYTES = 16_384
PROFILE_BYTES = 1_048_576
CHALLENGE_SECONDS = 300
SESSION_SECONDS = 3600
IDLE_SECONDS = 900
BOOTSTRAP_SECONDS = 900
MAX_ATTEMPTS = 5
MAX_IP_ATTEMPTS = 20
MAX_CHALLENGES = 1024
MAX_BUCKETS = 4096
MAX_REVISION = 9_007_199_254_740_991


class LocalOperatorError(ValueError):
    """Only fixed, nonsecret diagnostics cross the private boundary."""


def require(condition: object) -> None:
    if not condition:
        raise LocalOperatorError("Local operator request rejected")


def text(value: object, maximum: int = 512) -> str:
    if not (type(value) is str and 1 <= len(value) <= maximum and "\x00" not in value):
        raise LocalOperatorError("Local operator request rejected")
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        raise LocalOperatorError("Local operator request rejected") from None
    return value


def revision(value: object, *, zero: bool = False) -> int:
    if not (type(value) is int and (0 if zero else 1) <= value <= MAX_REVISION):
        raise LocalOperatorError("Local operator request rejected")
    return value


def timestamp(value: object) -> datetime:
    if not (type(value) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value)):
        raise LocalOperatorError("Local operator request rejected")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise LocalOperatorError("Local operator time rejected") from None


def closed(raw: bytes, fields: set[str], limit: int = FACTOR_BYTES) -> dict:
    require(type(raw) is bytes and 0 < len(raw) <= limit)
    try:
        value = strict_json(raw, max_bytes=limit)
        require(type(value) is dict and set(value) == fields)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise LocalOperatorError("Local operator input rejected") from None


@dataclass(frozen=True, slots=True)
class RuntimeScope:
    deployment_id: str
    environment_id: str
    recovery_generation: str
    profile_sha256: str
    namespace: str

    @classmethod
    def from_profile(
        cls, raw: bytes, deployment: str, environment: str, recovery: PinnedRecoveryGeneration
    ):
        scope, _ = _profile_scope(raw, deployment, environment, recovery)
        return scope

    def key(self) -> tuple[str, str]:
        return self.deployment_id, self.environment_id


@dataclass(frozen=True, slots=True)
class EnrollmentInputs:
    scope: RuntimeScope
    bootstrap_name: str
    bootstrap_key: str
    bootstrap_consumer: str

    @classmethod
    def from_profile(
        cls, raw: bytes, deployment: str, environment: str, recovery: PinnedRecoveryGeneration
    ):
        scope, profile = _profile_scope(raw, deployment, environment, recovery)
        ref = profile["spec"]["human_access"]["bootstrap_secret_ref"]
        require(type(ref) is dict)
        return cls(scope, ref["secret_name"], ref["key"], ref["consumer_id"])


def _profile_scope(raw, deployment, environment, recovery):
    """One full profile boundary; bootstrap presence belongs only to enrollment."""
    require(type(raw) is bytes and 0 < len(raw) <= PROFILE_BYTES)
    text(deployment)
    text(environment)
    require(isinstance(recovery, PinnedRecoveryGeneration))
    try:
        profile = strict_json(raw, max_bytes=PROFILE_BYTES)
        ContractRegistry().validate("DeploymentProfile", profile)
        require(profile["metadata"]["name"] == deployment)
        refs = profile["spec"]["configuration_repositories"]
        require(any(row["environment_id"] == environment for row in refs))
        require(len({row["binding_id"] for row in refs}) == len(refs))
        ref = profile["spec"]["human_access"]["bootstrap_secret_ref"]
        require(ref is None or type(ref) is dict and ref["namespace_ref"] == "control")
        scope = RuntimeScope(
            deployment,
            environment,
            recovery.recovery_generation,
            hashlib.sha256(raw).hexdigest(),
            profile["spec"]["namespace_bindings"]["control"],
        )
        return scope, profile
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise LocalOperatorError("Local operator scope rejected") from None


def bootstrap(raw: bytes, scope: RuntimeScope, now: datetime) -> dict:
    value = closed(
        raw,
        {
            "format",
            "bootstrap_id",
            "deployment_id",
            "environment_id",
            "recovery_generation",
            "expires_at",
            "enrollment_grant",
        },
    )
    require(value["format"] == "aep.local-bootstrap.v1")
    text(value["bootstrap_id"])
    require(
        (value["deployment_id"], value["environment_id"], value["recovery_generation"])
        == (*scope.key(), scope.recovery_generation)
    )
    require(
        type(value["enrollment_grant"]) is str
        and re.fullmatch(r"[a-f0-9]{64}", value["enrollment_grant"])
    )
    expiry = timestamp(value["expires_at"])
    require(now.tzinfo is not None and 0 < (expiry - now).total_seconds() <= BOOTSTRAP_SECONDS)
    return value


@contextmanager
def parent_descriptor(path: Path):
    """Walk from root without following any parent symlink; no hostile-renamer claim."""
    require(isinstance(path, Path) and path.is_absolute() and path.name not in ("", ".", ".."))
    require(".." not in path.parts)
    descriptor = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor, path.name
    except OSError:
        raise LocalOperatorError("Protected local operator path rejected") from None
    finally:
        os.close(descriptor)


def protected_read(path: Path, limit: int = FACTOR_BYTES) -> bytes:
    try:
        with parent_descriptor(path) as (parent, name):
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                before = os.fstat(fd)
                require(
                    stat.S_ISREG(before.st_mode)
                    and before.st_uid == os.geteuid()
                    and before.st_nlink == 1
                    and not before.st_mode & 0o077
                    and 0 < before.st_size <= limit
                )
                with os.fdopen(os.dup(fd), "rb") as source:
                    raw = source.read(limit + 1)
                after = os.fstat(fd)
                bound = os.stat(name, dir_fd=parent, follow_symlinks=False)

                def identity(info):
                    return (
                        info.st_dev,
                        info.st_ino,
                        info.st_size,
                        info.st_mtime_ns,
                        info.st_ctime_ns,
                        info.st_mode,
                        info.st_nlink,
                    )

                require(
                    identity(before) == identity(after) == identity(bound)
                    and len(raw) == before.st_size
                )
                return raw
            finally:
                os.close(fd)
    except OSError:
        raise LocalOperatorError("Protected local operator input rejected") from None


def output_preflight(path: Path) -> None:
    with parent_descriptor(path) as (parent, name):
        info = os.fstat(parent)
        require(info.st_uid == os.geteuid() and not info.st_mode & 0o077)
        try:
            os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return
        require(False)


def disclose(path: Path, document: dict) -> None:
    """Caller MUST commit its single disclosure claim before calling this function."""
    raw = canonical_json(document)
    require(len(raw) <= FACTOR_BYTES)
    output_preflight(path)
    try:
        with parent_descriptor(path) as (parent, name):
            fd = os.open(
                name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent
            )
            with os.fdopen(fd, "wb") as destination:
                destination.write(raw)
                destination.flush()
                os.fsync(destination.fileno())
            os.fsync(parent)
    except OSError:
        # A partial or fully written file is retained; it must never be redisclosed.
        raise LocalOperatorError("Protected enrollment output is uncertain") from None


def utc_now() -> datetime:
    return datetime.now(UTC)
