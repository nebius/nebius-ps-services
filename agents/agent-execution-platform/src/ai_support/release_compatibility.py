"""Authenticated compatibility-record bindings, without qualification authority."""

from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from ai_support import _protected_key
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.release_artifacts import _Payloads
from ai_support.release_evidence import BoundReleaseEvidence, verify_release_evidence
from ai_support.release_manifest import VerifiedManifest, verify_release_manifest

_MANIFEST_BYTES = 1024**2
_SMALL_BYTES = 16 * 1024
_HISTORY_BYTES = 16 * 1024**2
_HISTORY_COUNT = 32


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
    historical_manifests: tuple[VerifiedManifest, ...]
    upgrade_edge_bytes: tuple[bytes, ...]
    scope: str = "compatibility-record-reference-bytes-and-history-authentication"
    evidence_authenticity_verified: bool = False
    compatibility_qualified: bool = False
    predecessor_manifests_verified: bool = False
    qualified_for_runtime: bool = False


def _input_bytes(value, limit):
    if type(value) is not bytes or len(value) > limit:
        raise ValueError("compatibility_input_bytes")
    return value


def _document(value, limit):
    """Bound concrete JSON before copying; repeat bounds while detaching it."""

    def inspect(copying):
        remaining, nodes = limit, 0

        def consume(size):
            nonlocal remaining
            remaining -= size
            if remaining < 0:
                raise ValueError

        def visit(item, depth):
            nonlocal nodes
            nodes += 1
            if depth > 32 or nodes > 100000:
                raise ValueError
            if type(item) is dict:
                if len(item) > 100000:
                    raise ValueError
                consume(2 + max(0, len(item) - 1))
                mapping = {} if copying else None
                for key, child in item.items():
                    if type(key) is not str:
                        raise ValueError
                    visit(key, depth + 1)
                    consume(1)
                    detached = visit(child, depth + 1)
                    if copying:
                        mapping[key] = detached
                return mapping
            if type(item) is list:
                if len(item) > 100000:
                    raise ValueError
                consume(2 + max(0, len(item) - 1))
                sequence = [] if copying else None
                for child in item:
                    detached = visit(child, depth + 1)
                    if copying:
                        sequence.append(detached)
                return sequence
            if type(item) not in (str, int, float, bool, type(None)):
                raise ValueError
            if type(item) is str and len(item) > remaining:
                raise ValueError
            if type(item) is int and item.bit_length() > 54:
                raise ValueError
            consume(len(canonical_json(item)))
            return item

        return visit(value, 0)

    try:
        if type(value) is not dict:
            raise ValueError
        inspect(False)
        detached = inspect(True)
        encoded = canonical_json(detached)
        if len(encoded) > limit:
            raise ValueError
    except (ValueError, TypeError, RuntimeError, RecursionError, UnicodeError):
        raise ValueError("compatibility_input_json") from None
    return detached, encoded


def _historical_inputs(value, *, cancel_event: threading.Event):
    _protected_key.check_cancelled(cancel_event)
    if type(value) is not dict or len(value) > _HISTORY_COUNT:
        raise ValueError("compatibility_history_inputs")
    snapshots, total = {}, 0
    fields = {"raw_manifest", "detached_signature", "public_key_pem", "bundle_bytes"}
    try:
        for identity, supplied in value.items():
            _protected_key.check_cancelled(cancel_event)
            if (
                type(identity) is not str
                or len(identity) != 64
                or any(character not in "0123456789abcdef" for character in identity)
                or type(supplied) is not dict
                or len(supplied) != 4
                or any(type(field) is not str for field in supplied)
                or set(supplied) != fields
            ):
                raise ValueError("compatibility_history_inputs")
            raw = _input_bytes(supplied["raw_manifest"], _MANIFEST_BYTES)
            bundle = _input_bytes(supplied["bundle_bytes"], _MANIFEST_BYTES)
            key = _input_bytes(supplied["public_key_pem"], _SMALL_BYTES)
            signature, encoded = _document(supplied["detached_signature"], _SMALL_BYTES)
            total += len(raw) + len(bundle) + len(key) + len(encoded)
            if total > _HISTORY_BYTES:
                raise ValueError("compatibility_history_bytes")
            if hashlib.sha256(raw).hexdigest() != identity:
                raise ValueError("compatibility_history_digest")
            snapshots[identity] = dict(
                raw_manifest=raw,
                bundle_bytes=bundle,
                public_key_pem=key,
                detached_signature=signature,
            )
    except (KeyError, RuntimeError):
        _protected_key.check_cancelled(cancel_event)
        raise ValueError("compatibility_history_inputs") from None
    _protected_key.check_cancelled(cancel_event)
    return snapshots


def _version(value):
    if type(value) is not int or not 1 <= value <= 2**53 - 1:
        raise ValueError("compatibility_history_version")
    return value


def _interval(manifest):
    low = _version(manifest["minimum_supported_data_version"])
    high = _version(manifest["maximum_supported_data_version"])
    if low > high:
        raise ValueError("compatibility_history_interval")
    return low, high


def _verify_histories(
    manifest, current_digest, inputs, policy, executable, *, cancel_event: threading.Event
):
    _protected_key.check_cancelled(cancel_event)
    current_low, current_high = _interval(manifest)
    required, identities = set(), set()
    for edge in manifest["upgrade_edges"]:
        _protected_key.check_cancelled(cancel_event)
        source, target = _version(edge["from_data_version"]), _version(edge["to_data_version"])
        identity = edge["from_release_manifest_digest"], source
        if identity in identities:
            raise ValueError("compatibility_history_edge_identity")
        identities.add(identity)
        if source > target or not current_low <= target <= current_high:
            raise ValueError("compatibility_history_interval")
        required.add(identity[0])
        required.update(edge["compatible_build_manifest_digests"])
        if len(required) > _HISTORY_COUNT:
            raise ValueError("compatibility_history_inputs")
    if current_digest in required:
        raise ValueError("compatibility_history_self_reference")
    if required != inputs.keys():
        raise ValueError("compatibility_history_set")
    observations, intervals = [], {}
    for identity in sorted(required):
        _protected_key.check_cancelled(cancel_event)
        observed = verify_release_manifest(
            **inputs[identity],
            trust_policy=policy,
            cosign_executable=executable,
            cancel_event=cancel_event,
        )
        observations.append(observed)
        intervals[identity] = _interval(strict_json(observed.manifest_bytes))
    for edge in manifest["upgrade_edges"]:
        _protected_key.check_cancelled(cancel_event)
        source, target = edge["from_data_version"], edge["to_data_version"]
        low, high = intervals[edge["from_release_manifest_digest"]]
        if not low <= source <= high or (
            edge["rollback_policy"] == "binary_only" and not low <= target <= high
        ):
            raise ValueError("compatibility_history_interval")
        for identity in edge["compatible_build_manifest_digests"]:
            _protected_key.check_cancelled(cancel_event)
            low, high = intervals[identity]
            if not low <= target <= high:
                raise ValueError("compatibility_history_interval")
    _protected_key.check_cancelled(cancel_event)
    return tuple(observations), tuple(_bytes(edge) for edge in manifest["upgrade_edges"])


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
    historical_manifest_inputs: dict[str, dict],
    cancel_event: threading.Event,
) -> BoundReleaseCompatibility:
    """Bind exact record/catalog/qualification bytes through manifest authentication.

    Trust is independently supplied to the canonical manifest verifier. This
    function never accepts a prior verification record or asserted passing gate.
    Historical signatures use the same independent policy snapshot, exactly one hop.
    """
    _protected_key.check_cancelled(cancel_event)
    raw_manifest = _input_bytes(raw_manifest, _MANIFEST_BYTES)
    public_key_pem = _input_bytes(public_key_pem, _SMALL_BYTES)
    bundle_bytes = _input_bytes(bundle_bytes, _MANIFEST_BYTES)
    detached_signature, _ = _document(detached_signature, _SMALL_BYTES)
    trust_policy, _ = _document(trust_policy, _MANIFEST_BYTES)
    histories = _historical_inputs(historical_manifest_inputs, cancel_event=cancel_event)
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
        cancel_event=cancel_event,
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
        _protected_key.check_cancelled(cancel_event)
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
        _protected_key.check_cancelled(cancel_event)
        if set(check["acceptance_ids"]) != gates[check["gate_id"]]:
            raise ValueError("compatibility_acceptance_coverage")
        for row in check["evidence_refs"]:
            _protected_key.check_cancelled(cancel_event)
            if row["subject_digest"] != subject_digest:
                raise ValueError("compatibility_evidence_subject")
            if row["url"] in references and references[row["url"]] != row["digest"]:
                raise ValueError("compatibility_evidence_identity")
            references[row["url"]] = row["digest"]
    if any(row["qualification_ref"] not in references for row in manifest["upgrade_edges"]):
        raise ValueError("compatibility_upgrade_reference")
    historical, edges = _verify_histories(
        manifest,
        evidence.artifacts.inventory.manifest.manifest_sha256,
        histories,
        trust_policy,
        cosign_executable,
        cancel_event=cancel_event,
    )
    files = None
    try:
        if references:
            files = _Payloads(evidence_root, evidence_paths, cancel_event=cancel_event)
            for digest in sorted(set(references.values())):
                _protected_key.check_cancelled(cancel_event)
                files.read(digest, cancel_event=cancel_event)
        _protected_key.check_cancelled(cancel_event)
        return BoundReleaseCompatibility(
            evidence,
            record_digest,
            subject_digest,
            catalog_digests[0],
            catalog_digests[1],
            tuple(sorted((row["gate_id"], row["result"]) for row in checks)),
            tuple(sorted(set(references.values()))),
            historical,
            edges,
            predecessor_manifests_verified=bool(historical),
        )
    except OSError as exc:
        raise ValueError("compatibility_evidence_file") from exc
    finally:
        if files is not None:
            os.close(files.root)
