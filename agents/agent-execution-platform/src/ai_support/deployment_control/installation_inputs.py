"""Bounded original-input carriers and local file identity; no verification or effects."""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass, fields
from pathlib import Path

from ai_support.deployment_control.inputs import identity

MAX_BYTES = 1024**2


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True, repr=False)
class InstallationHistoryInput:
    raw_manifest: bytes
    detached_signature: bytes
    public_key_pem: bytes
    bundle_bytes: bytes


@dataclass(frozen=True, slots=True, repr=False)
class InstallationOriginalInputs:
    """Original immutable bytes and exact local file maps, never verified records.

    Trust policy and detached-signature fields contain their original JSON bytes.
    File maps and histories are tuples; the boundary rejects mutable substitutes.
    """

    raw_registry: bytes
    artifact_bytes_by_id: tuple[tuple[str, bytes], ...]
    workload_identity_artifact_bytes_by_id: tuple[tuple[str, bytes], ...]
    raw_permission_catalog: bytes
    raw_tenant_budget_policy: bytes
    raw_global_budget_policy: bytes
    raw_revision: bytes
    raw_payload: bytes
    configuration_trust_policy: bytes
    configuration_signer_identity: str
    configuration_public_key_pem: bytes
    configuration_bundle_bytes: bytes
    expected_repository_binding_id: str
    expected_environment_id: str
    expected_deployment_id: str
    raw_manifest: bytes
    release_signature: bytes
    release_trust_policy: bytes
    release_public_key_pem: bytes
    release_bundle_bytes: bytes
    packaging_catalog_bytes: bytes
    deployment_catalog_bytes: bytes
    artifact_root: Path
    payload_paths: tuple[tuple[str, str], ...]
    evidence_root: Path
    evidence_paths: tuple[tuple[str, str], ...]
    raw_record: bytes
    acceptance_catalog_bytes: bytes
    compatibility_catalog_bytes: bytes
    historical_manifest_inputs: tuple[tuple[str, InstallationHistoryInput], ...]
    raw_plan: bytes


@dataclass(frozen=True, slots=True, repr=False)
class InstallationVerifier:
    cosign_path: Path
    cosign_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class InstallationReviewInputs:
    """Original reader inputs; credentials are transient and never result fields."""

    raw_policy: bytes
    raw_repository_binding: bytes
    raw_service_binding: bytes
    raw_reader_secret_ref: bytes
    raw_expected_review_scope: bytes
    tls_ca_pem: bytes
    reader_credential: bytes
    expected_repository_binding_id: str
    expected_environment_id: str
    expected_deployment_id: str
    review_request_id: str
    application_directory: str
    expected_tls_ca_sha256: str
    prior_desired_commit_sha: str | None
    review_evidence_id: str


def _pairs(value, value_type, maximum=2048) -> dict:
    if type(value) is not tuple or len(value) > maximum:
        raise ValueError("installation_input_map")
    result = {}
    for row in value:
        if (
            type(row) is not tuple
            or len(row) != 2
            or type(row[0]) is not str
            or not 0 < len(row[0]) <= 4096
            or row[0] in result
            or type(row[1]) is not value_type
        ):
            raise ValueError("installation_input_map")
        if value_type is str and not 0 < len(row[1].encode("utf-8", "strict")) <= 4096:
            raise ValueError("installation_input_map")
        result[row[0]] = row[1]
    return result


def _capture(original: InstallationOriginalInputs) -> InstallationOriginalInputs:
    if type(original) is not InstallationOriginalInputs:
        raise ValueError("installation_original_inputs")
    total = 0
    for field in fields(original):
        value = getattr(original, field.name)
        if field.type == "bytes":
            if type(value) is not bytes or not 0 < len(value) <= MAX_BYTES:
                raise ValueError("installation_original_bytes")
            total += len(value)
        elif field.type == "str":
            identity(value)
        elif field.type == "Path" and (not isinstance(value, Path) or not value.is_absolute()):
            raise ValueError("installation_original_path")
    if total > 16 * MAX_BYTES:
        raise ValueError("installation_original_bytes")
    for collection in (
        original.artifact_bytes_by_id,
        original.workload_identity_artifact_bytes_by_id,
    ):
        artifacts = _pairs(collection, bytes, 120)
        if (
            any(not 0 < len(value) <= MAX_BYTES for value in artifacts.values())
            or sum(map(len, artifacts.values())) > 16 * MAX_BYTES
        ):
            raise ValueError("installation_original_bytes")
    _pairs(original.payload_paths, str)
    _pairs(original.evidence_paths, str)
    histories = _pairs(original.historical_manifest_inputs, InstallationHistoryInput, 32)
    for digest, history in histories.items():
        if digest != _digest(history.raw_manifest):
            raise ValueError("installation_history")
        for field in fields(history):
            value = getattr(history, field.name)
            if type(value) is not bytes or not 0 < len(value) <= MAX_BYTES:
                raise ValueError("installation_history")
    return original


def _read_regular(path: Path, limit: int) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= limit:
            raise ValueError("installation_file")
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        named = path.lstat()

    def pin(info):
        return (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )

    if len(raw) != before.st_size or pin(before) != pin(after) or pin(after) != pin(named):
        raise ValueError("installation_file_changed")
    return raw
