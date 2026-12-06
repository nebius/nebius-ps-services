"""Local evidence reference and byte binding, without issuer/qualification claims."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path

from ai_support import _protected_key
from ai_support.contracts import strict_json
from ai_support.release_artifacts import (
    VerifiedReleaseArtifacts,
    _Payloads,
    verify_release_artifacts,
)


@dataclass(frozen=True, slots=True)
class BoundReleaseEvidence:
    """Digest observations; not proof of an evidence issuer or its conclusions."""

    artifacts: VerifiedReleaseArtifacts
    evidence_digests: tuple[str, ...]
    reference_count: int
    evidence_bytes: int
    scope: str = "local-evidence-reference-bytes"
    evidence_authenticity_verified: bool = False
    qualification_verified: bool = False
    qualified_for_runtime: bool = False


def verify_release_evidence(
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
) -> BoundReleaseEvidence:
    """Bind all declared evidence files after real manifest/catalog/payload checks.

    Evidence remains opaque: the authenticated manifest endorses these byte
    references, but this function does not authenticate individual signatures,
    upstream issuers, qualification claims or their current policy applicability.
    """
    _protected_key.check_cancelled(cancel_event)
    artifacts = verify_release_artifacts(
        raw_manifest=raw_manifest,
        detached_signature=detached_signature,
        trust_policy=trust_policy,
        public_key_pem=public_key_pem,
        bundle_bytes=bundle_bytes,
        cosign_executable=cosign_executable,
        packaging_catalog_bytes=packaging_catalog_bytes,
        deployment_catalog_bytes=deployment_catalog_bytes,
        configuration_schema_bytes=configuration_schema_bytes,
        artifact_root=artifact_root,
        payload_paths=payload_paths,
        cancel_event=cancel_event,
    )
    manifest = strict_json(artifacts.inventory.manifest.manifest_bytes)
    digests = {manifest["sbom_digest"]}
    reference_count = 1
    for artifact in manifest["artifacts"]:
        _protected_key.check_cancelled(cancel_event)
        references = artifact["evidence"]
        if any(row["subject_digest"] != artifact["digest"] for row in references):
            raise ValueError("evidence_subject")
        required = {"license", "qualification"}
        if artifact["origin"] in {"first_party", "upstream_assembly"}:
            required |= {"signature", "sbom", "provenance", "vulnerability"}
        declared = {row["kind"] for row in references if row["issuer"] == "release"}
        if not required <= declared:
            raise ValueError("evidence_missing_kind")
        if any(
            row["kind"] == "upstream_signature" and row["issuer"] != "upstream"
            for row in references
        ):
            raise ValueError("evidence_issuer")
        if not any(
            row["kind"] == "license" and row["digest"] == artifact["license_manifest_digest"]
            for row in references
        ):
            raise ValueError("evidence_license")
        digests.update(row["digest"] for row in references)
        reference_count += len(references)
    files = None
    try:
        files = _Payloads(evidence_root, evidence_paths, cancel_event=cancel_event)
        for digest in sorted(digests):
            _protected_key.check_cancelled(cancel_event)
            files.read(digest, cancel_event=cancel_event)
        _protected_key.check_cancelled(cancel_event)
        return BoundReleaseEvidence(
            artifacts, tuple(sorted(files.sizes)), reference_count, files.total
        )
    except OSError as exc:
        raise ValueError("evidence_file") from exc
    finally:
        if files is not None:
            os.close(files.root)
