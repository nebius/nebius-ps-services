"""Exact-byte manifest authentication with a pinned, local protected-key verifier.

No artifact downloads, evidence qualification, desired-state import or activation.
Trust policy and public key provenance belong to the independent caller boundary.
"""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from pathlib import Path

from ai_support import _protected_key
from ai_support._protected_key import COSIGN_VERSION
from ai_support.contracts import ContractRegistry, canonical_json, strict_json


@dataclass(frozen=True, slots=True)
class VerifiedManifest:
    """Immutable observations, not a deserializable grant or activation token."""

    manifest_bytes: bytes
    manifest_sha256: str
    release_id: str
    signer_identity: str
    public_key_spki_sha256: str
    trust_policy_sha256: str
    detached_signature_sha256: str
    bundle_sha256: str
    verifier_sha256: str
    verifier_version: str = COSIGN_VERSION
    qualified_for_runtime: bool = False


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def verify_release_manifest(
    *,
    raw_manifest: bytes,
    detached_signature,
    trust_policy,
    public_key_pem: bytes,
    bundle_bytes: bytes,
    cosign_executable: Path,
    cancel_event: threading.Event,
) -> VerifiedManifest:
    """Authenticate these exact manifest bytes against independently supplied trust.

    The bundle locator is metadata only; its bytes must be supplied locally and
    match the detached digest. This does not verify referenced artifacts/evidence.
    Consumers must call this verifier, never accept caller-constructed records.
    """
    _protected_key.check_cancelled(cancel_event)
    if (
        type(raw_manifest) is not bytes
        or type(bundle_bytes) is not bytes
        or len(bundle_bytes) > 1024 * 1024
    ):
        raise ValueError("release_bytes")
    registry = ContractRegistry()
    try:
        manifest = strict_json(raw_manifest)
        registry.validate("ReleaseManifest", manifest)
        registry.validate("ReleaseSignature", detached_signature)
        registry.validate("ReleaseTrustPolicy", trust_policy)
        signature = strict_json(canonical_json(detached_signature))
        policy = strict_json(canonical_json(trust_policy))
    except (ValueError, TypeError, RecursionError):
        raise ValueError("release_schema") from None
    artifact_ids = [row["artifact_id"] for row in manifest["artifacts"]]
    if (
        len(artifact_ids) != len(set(artifact_ids))
        or manifest["minimum_supported_data_version"] > manifest["maximum_supported_data_version"]
    ):
        raise ValueError("release_schema")
    manifest_digest = _sha256(raw_manifest)
    bundle_digest = _sha256(bundle_bytes)
    if (
        signature["manifest_digest"] != manifest_digest
        or signature["bundle_digest"] != bundle_digest
        or signature["signer_identity"] != manifest["signer_identity"]
    ):
        raise ValueError("release_binding")
    try:
        public_pem, key_digest = _protected_key.public_key(public_key_pem)
    except ValueError:
        raise ValueError("release_trust_key") from None
    if not any(
        row["signer_identity"] == signature["signer_identity"]
        and row["public_key_digest"] == key_digest
        for row in policy["trusted_keys"]
    ):
        raise ValueError("release_trust_policy")
    try:
        tool_digest = _protected_key.verify_blob(
            cancel_event=cancel_event,
            raw_blob=raw_manifest,
            bundle_bytes=bundle_bytes,
            public_pem=public_pem,
            key_digest=key_digest,
            cosign_executable=cosign_executable,
        )
    except _protected_key._CleanupPending:
        # Preserve the original handle and retained directory for cleanup custody.
        raise
    except ValueError as error:
        raise ValueError("release_" + str(error)) from None
    except RuntimeError:
        raise RuntimeError("release_verifier_unavailable") from None
    _protected_key.check_cancelled(cancel_event)
    return VerifiedManifest(
        manifest_bytes=raw_manifest,
        manifest_sha256=manifest_digest,
        release_id=manifest["release_id"],
        signer_identity=signature["signer_identity"],
        public_key_spki_sha256=key_digest,
        trust_policy_sha256=_sha256(canonical_json(policy)),
        detached_signature_sha256=_sha256(canonical_json(signature)),
        bundle_sha256=bundle_digest,
        verifier_sha256=tool_digest,
    )
