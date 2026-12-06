"""Authenticated compatibility-record bindings, without qualification authority."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from ai_support.contracts import ContractRegistry, strict_json
from ai_support.release_artifacts import _Payloads
from ai_support.release_evidence import BoundReleaseEvidence, verify_release_evidence


@dataclass(frozen=True, slots=True)
class BoundReleaseCompatibility:
    """Declared results and byte observations; never actual passing gates."""

    evidence: BoundReleaseEvidence
    record_sha256: str
    subject_sha256: str
    acceptance_catalog_sha256: str
    compatibility_catalog_sha256: str
    declared_results: tuple[tuple[str, str], ...]
    qualification_evidence_digests: tuple[str, ...]
    scope: str = "compatibility-record-and-reference-bytes"
    evidence_authenticity_verified: bool = False
    compatibility_qualified: bool = False
    predecessor_manifests_verified: bool = False
    qualified_for_runtime: bool = False


def _bytes(value):
    # This encoding is the explicit compatibility contract, not RFC 8785.
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _subject(manifest):
    subject = {
        key: manifest[key]
        for key in (
            "configuration_schema_digest",
            "packaging_catalog_digest",
            "deployment_catalog_digest",
            "minimum_supported_data_version",
            "maximum_supported_data_version",
            "platforms",
        )
    }
    subject["selected_workload_ids"] = sorted(manifest["selected_workload_ids"])
    subject["artifacts"] = [
        {key: value for key, value in row.items() if key not in {"repository", "evidence"}}
        for row in sorted(manifest["artifacts"], key=lambda row: row["artifact_id"])
    ]
    subject["upgrade_edges"] = [
        {key: value for key, value in row.items() if key != "qualification_ref"}
        for row in manifest["upgrade_edges"]
    ]
    return subject


def _ids(values, limit):
    if (
        type(values) is not list
        or not 0 < len(values) <= limit
        or any(type(value) is not str or not 0 < len(value) <= 512 for value in values)
        or len(set(values)) != len(values)
    ):
        raise ValueError("compatibility_catalog_shape")
    return set(values)


def _catalogs(acceptance, compatibility):
    try:
        if (
            type(acceptance["schema_version"]) is not int
            or acceptance["schema_version"] != 1
            or type(compatibility["schema_version"]) is not int
            or compatibility["schema_version"] != 1
        ):
            raise ValueError("compatibility_catalog_shape")
        tests = acceptance["tests"]
        gates = compatibility["gates"]
        if type(tests) is not list or type(gates) is not list:
            raise ValueError("compatibility_catalog_shape")
        accepted = _ids([row["id"] for row in tests], 5000)
        _ids([row["id"] for row in gates], 200)
        result = {row["id"]: _ids(row["acceptance_ids"], 500) for row in gates}
        if any(not ids <= accepted for ids in result.values()):
            raise ValueError("compatibility_catalog_reference")
        return result
    except (KeyError, TypeError):
        raise ValueError("compatibility_catalog_shape") from None


def verify_release_compatibility(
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
    raw_record: bytes,
    acceptance_catalog_bytes: bytes,
    compatibility_catalog_bytes: bytes,
) -> BoundReleaseCompatibility:
    """Bind exact record/catalog/qualification bytes through manifest authentication.

    Trust is independently supplied to the canonical manifest verifier. This
    function never accepts a prior verification record or asserted passing gate.
    Upgrade predecessor pins are bound, not authenticated as separate releases.
    """
    evidence = verify_release_evidence(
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
        evidence_root=evidence_root,
        evidence_paths=evidence_paths,
    )
    manifest = strict_json(evidence.artifacts.inventory.manifest.manifest_bytes)
    reference = manifest["compatibility_record"]
    if type(raw_record) is not bytes or not 0 < len(raw_record) <= 1024**2:
        raise ValueError("compatibility_record_bytes")
    record_digest = hashlib.sha256(raw_record).hexdigest()
    if record_digest != reference["digest"]:
        raise ValueError("compatibility_record_digest")
    record = strict_json(raw_record)
    registry = ContractRegistry()
    registry.validate("ReleaseCompatibilityRecord", record)
    if raw_record != _bytes(record):
        raise ValueError("compatibility_record_encoding")
    if record["record_id"] != reference["record_id"]:
        raise ValueError("compatibility_record_identity")
    expected = _subject(manifest)
    registry.validate("ReleaseCompatibilitySubject", expected)
    subject_digest = hashlib.sha256(_bytes(expected)).hexdigest()
    if (
        _bytes(record["subject"]) != _bytes(expected)
        or subject_digest != reference["subject_digest"]
    ):
        raise ValueError("compatibility_subject")
    catalog_values, catalog_digests = [], []
    for name, content in (
        ("acceptance_catalog", acceptance_catalog_bytes),
        ("compatibility_catalog", compatibility_catalog_bytes),
    ):
        if type(content) is not bytes or not 0 < len(content) <= 1024**2:
            raise ValueError("compatibility_catalog_bytes")
        digest = hashlib.sha256(content).hexdigest()
        if digest != record[name + "_digest"]:
            raise ValueError("compatibility_catalog_digest")
        catalog_digests.append(digest)
        catalog_values.append(strict_json(content))
    gates = _catalogs(*catalog_values)
    checks = record["checks"]
    if (
        len({row["gate_id"] for row in checks}) != len(checks)
        or {row["gate_id"] for row in checks} != gates.keys()
    ):
        raise ValueError("compatibility_gate_coverage")
    references: dict[str, str] = {}
    for check in checks:
        if set(check["acceptance_ids"]) != gates[check["gate_id"]]:
            raise ValueError("compatibility_acceptance_coverage")
        for row in check["evidence_refs"]:
            if row["subject_digest"] != subject_digest:
                raise ValueError("compatibility_evidence_subject")
            if row["url"] in references and references[row["url"]] != row["digest"]:
                raise ValueError("compatibility_evidence_identity")
            references[row["url"]] = row["digest"]
    if any(row["qualification_ref"] not in references for row in manifest["upgrade_edges"]):
        raise ValueError("compatibility_upgrade_reference")
    files = None
    try:
        if references:
            files = _Payloads(evidence_root, evidence_paths)
            for digest in sorted(set(references.values())):
                files.read(digest)
        return BoundReleaseCompatibility(
            evidence=evidence,
            record_sha256=record_digest,
            subject_sha256=subject_digest,
            acceptance_catalog_sha256=catalog_digests[0],
            compatibility_catalog_sha256=catalog_digests[1],
            declared_results=tuple(sorted((row["gate_id"], row["result"]) for row in checks)),
            qualification_evidence_digests=tuple(sorted(set(references.values()))),
        )
    except OSError as exc:
        raise ValueError("compatibility_evidence_file") from exc
    finally:
        if files is not None:
            os.close(files.root)
