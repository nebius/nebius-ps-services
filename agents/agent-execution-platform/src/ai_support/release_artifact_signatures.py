"""Local release-issued artifact signatures composed with the original evidence owner."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from ai_support import _protected_key
from ai_support.contracts import canonical_json, strict_json
from ai_support.release_artifacts import _Payloads
from ai_support.release_evidence import verify_release_evidence

_MAX_REFERENCES = 256
_MAX_BUNDLE_BYTES = 1024**2
_MAX_SELECTED_BYTES = 16 * 1024**2


@dataclass(frozen=True, slots=True)
class ArtifactSignatureObservation:
    artifact_id: str
    evidence_index: int
    subject_sha256: str
    bundle_sha256: str


@dataclass(frozen=True, slots=True)
class VerifiedReleaseArtifactSignatures:
    release_id: str
    manifest_sha256: str
    trust_policy_sha256: str
    detached_signature_sha256: str
    manifest_bundle_sha256: str
    packaging_catalog_sha256: str
    deployment_catalog_sha256: str
    configuration_schema_sha256: str
    signer_identity: str
    public_key_spki_sha256: str
    manifest_verifier_sha256: str
    artifact_verifier_sha256: str | None
    verifier_version: str
    signatures: tuple[ArtifactSignatureObservation, ...]
    required_artifact_ids: tuple[str, ...]
    selected_reference_count: int
    selected_bundle_bytes: int
    unverified_upstream_signature_reference_count: int
    scope: str = field(default="local-release-artifact-signatures", init=False)
    evidence_authenticity_verified: bool = field(default=False, init=False)
    qualification_verified: bool = field(default=False, init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


def _document(value: object, cancel_event: threading.Event) -> dict:
    """Make a bounded strict canonical copy before original-owner admission."""
    try:
        if type(value) is not dict:
            raise ValueError("document")
        pending = [(value, 0)]
        count = 0
        characters = 0
        while pending:
            _protected_key.check_cancelled(cancel_event)
            item, depth = pending.pop()
            count += 1
            if depth > 32 or count > 100_000:
                raise ValueError("document")
            if type(item) is dict:
                if any(type(key) is not str for key in item):
                    raise ValueError("document")
                characters += sum(len(key) for key in item)
                if len(item) + len(pending) > 100_000:
                    raise ValueError("document")
                pending.extend((child, depth + 1) for child in item.values())
            elif type(item) is list:
                if len(item) + len(pending) > 100_000:
                    raise ValueError("document")
                pending.extend((child, depth + 1) for child in item)
            elif type(item) is str:
                characters += len(item)
            elif item is not None and type(item) not in {str, bool, int, float}:
                raise ValueError("document")
            if characters > 1024**2:
                raise ValueError("document")
        copied = strict_json(canonical_json(value))
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ValueError("artifact_signature_input") from None
    except RuntimeError as error:
        if str(error) == "verification_cancelled":
            raise
        # A concurrent dictionary mutation cannot produce an owned snapshot.
        raise ValueError("artifact_signature_input") from None
    _protected_key.check_cancelled(cancel_event)
    return copied


def _paths(value: object, cancel_event: threading.Event) -> dict[str, str]:
    if type(value) is not dict or len(value) > 2048:
        raise ValueError("artifact_signature_input")
    copied = {}
    try:
        for key, path in value.items():
            _protected_key.check_cancelled(cancel_event)
            if type(key) is not str or type(path) is not str:
                raise ValueError("artifact_signature_input")
            copied[key] = path
    except RuntimeError as error:
        if str(error) == "verification_cancelled":
            raise
        raise ValueError("artifact_signature_input") from None
    _protected_key.check_cancelled(cancel_event)
    return copied


def _guard(cancel_event: threading.Event, deadline: float) -> None:
    _protected_key.check_cancelled(cancel_event)
    if time.monotonic() >= deadline:
        raise RuntimeError("artifact_signature_deadline")


def _key(public_key_pem: bytes, expected_spki: str, cancel_event, deadline) -> bytes:
    _guard(cancel_event, deadline)
    try:
        normalized, actual_spki = _protected_key.public_key(public_key_pem)
        key = serialization.load_pem_public_key(normalized)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        _guard(cancel_event, deadline)
        raise ValueError("artifact_signature_trust_key") from None
    _guard(cancel_event, deadline)
    if actual_spki != expected_spki:
        raise ValueError("artifact_signature_trust_key")
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("artifact_signature_key_profile")
    return normalized


def _select(manifest: dict, payload_digests: tuple[str, ...], cancel_event, deadline):
    observed_payloads = set(payload_digests)
    selected = []
    required = []
    upstream_count = 0
    for artifact in manifest["artifacts"]:
        _guard(cancel_event, deadline)
        coverage = False
        for index, reference in enumerate(artifact["evidence"]):
            _guard(cancel_event, deadline)
            if reference["issuer"] == "upstream" and reference["kind"] in {
                "signature",
                "upstream_signature",
            }:
                upstream_count += 1
            if reference["kind"] != "signature" or reference["issuer"] != "release":
                continue
            if len(selected) >= _MAX_REFERENCES:
                raise ValueError("artifact_signature_limits")
            subject = reference["subject_digest"]
            if subject != artifact["digest"] or subject not in observed_payloads:
                raise ValueError("artifact_signature_subject")
            selected.append(
                ArtifactSignatureObservation(
                    artifact["artifact_id"], index, subject, reference["digest"]
                )
            )
            coverage = True
        if artifact["origin"] in {"first_party", "upstream_assembly"}:
            if not coverage:
                raise ValueError("artifact_signature_subject")
            required.append(artifact["artifact_id"])
    _guard(cancel_event, deadline)
    return tuple(selected), tuple(required), upstream_count


def _bundles(
    selected: tuple[ArtifactSignatureObservation, ...],
    evidence_root: Path,
    evidence_paths: dict[str, str],
    cancel_event: threading.Event,
    deadline: float,
) -> tuple[tuple[tuple[str, bytes], ...], int]:
    files = None
    bundles = []
    total = 0
    try:
        _guard(cancel_event, deadline)
        files = _Payloads(evidence_root, evidence_paths, cancel_event=cancel_event)
        files.deadline = deadline
        _guard(cancel_event, deadline)
        for reference in selected:
            _guard(cancel_event, deadline)
            remaining = _MAX_SELECTED_BYTES - total
            if remaining <= 0:
                raise ValueError("artifact_signature_limits")
            data = files.read(
                reference.bundle_sha256,
                bytes_limit=min(_MAX_BUNDLE_BYTES, remaining),
                cancel_event=cancel_event,
            )
            _guard(cancel_event, deadline)
            total += len(data)
            bundles.append((reference.subject_sha256, data))
    except (OSError, ValueError) as error:
        _guard(cancel_event, deadline)
        if str(error) == "artifact_signature_limits":
            raise
        if isinstance(error, ValueError) and str(error) == "payload_deadline":
            raise RuntimeError("artifact_signature_deadline") from None
        # The inherited bounded reader intentionally combines oversize and
        # unsafe file type/mode under payload_file. Do not add another reader or
        # stat authority to distinguish them. All such fresh-read refusals have
        # this one sanitized diagnostic; explicit exhausted budgets use limits.
        raise ValueError("artifact_signature_bundle_file") from None
    finally:
        if files is not None:
            try:
                os.close(files.root)
            except OSError:
                _guard(cancel_event, deadline)
                raise ValueError("artifact_signature_bundle_file") from None
    _guard(cancel_event, deadline)
    return tuple(bundles), total


def verify_release_artifact_signatures(
    *,
    raw_manifest: bytes,
    detached_signature,
    trust_policy,
    public_key_pem: bytes,
    bundle_bytes: bytes,
    cosign_executable: Path,
    packaging_catalog_bytes: bytes,
    deployment_catalog_bytes: bytes,
    configuration_schema_bytes: bytes,
    artifact_root: Path,
    payload_paths: dict[str, str],
    evidence_root: Path,
    evidence_paths: dict[str, str],
    cancel_event: threading.Event,
) -> VerifiedReleaseArtifactSignatures:
    _protected_key.check_cancelled(cancel_event)
    if any(
        type(value) is not bytes
        for value in (
            raw_manifest,
            public_key_pem,
            bundle_bytes,
            packaging_catalog_bytes,
            deployment_catalog_bytes,
            configuration_schema_bytes,
        )
    ):
        raise ValueError("artifact_signature_input")
    signature = _document(detached_signature, cancel_event)
    policy = _document(trust_policy, cancel_event)
    payload_map = _paths(payload_paths, cancel_event)
    evidence_map = _paths(evidence_paths, cancel_event)
    # The original owner is called exactly once, outside any added-phase error
    # wrapper. Its failures and live cleanup custody remain its own observations.
    evidence = verify_release_evidence(
        raw_manifest=raw_manifest,
        detached_signature=signature,
        trust_policy=policy,
        public_key_pem=public_key_pem,
        bundle_bytes=bundle_bytes,
        cosign_executable=cosign_executable,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        configuration_schema_bytes=configuration_schema_bytes,
        artifact_root=artifact_root,
        payload_paths=payload_map,
        evidence_root=evidence_root,
        evidence_paths=evidence_map,
        cancel_event=cancel_event,
    )
    deadline = time.monotonic() + 120.0
    _guard(cancel_event, deadline)
    inventory = evidence.artifacts.inventory
    authenticated = inventory.manifest
    manifest = strict_json(authenticated.manifest_bytes)
    _guard(cancel_event, deadline)
    public_pem = _key(public_key_pem, authenticated.public_key_spki_sha256, cancel_event, deadline)
    _guard(cancel_event, deadline)
    selected, required, upstream_count = _select(
        manifest, evidence.artifacts.payload_digests, cancel_event, deadline
    )
    artifact_verifier = None
    selected_bytes = 0
    if selected:
        bundles, selected_bytes = _bundles(
            selected, evidence_root, evidence_map, cancel_event, deadline
        )
        _guard(cancel_event, deadline)
        artifact_verifier = _protected_key.verify_digests(
            signatures=bundles,
            public_key_pem=public_pem,
            cosign_executable=cosign_executable,
            deadline_monotonic=deadline,
            cancel_event=cancel_event,
        )
        _guard(cancel_event, deadline)
        if artifact_verifier != authenticated.verifier_sha256:
            raise RuntimeError("artifact_signature_verifier_unavailable")
    result = VerifiedReleaseArtifactSignatures(
        release_id=authenticated.release_id,
        manifest_sha256=authenticated.manifest_sha256,
        trust_policy_sha256=authenticated.trust_policy_sha256,
        detached_signature_sha256=authenticated.detached_signature_sha256,
        manifest_bundle_sha256=authenticated.bundle_sha256,
        packaging_catalog_sha256=inventory.packaging_catalog_sha256,
        deployment_catalog_sha256=inventory.deployment_catalog_sha256,
        configuration_schema_sha256=inventory.configuration_schema_sha256,
        signer_identity=authenticated.signer_identity,
        public_key_spki_sha256=authenticated.public_key_spki_sha256,
        manifest_verifier_sha256=authenticated.verifier_sha256,
        artifact_verifier_sha256=artifact_verifier,
        verifier_version=authenticated.verifier_version,
        signatures=selected,
        required_artifact_ids=required,
        selected_reference_count=len(selected),
        selected_bundle_bytes=selected_bytes,
        unverified_upstream_signature_reference_count=upstream_count,
    )
    _guard(cancel_event, deadline)
    return result
