"""Correlate independent verification with the exact combined repository candidate."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from ai_support.repositories.results import _digest, _identity, _record, _validate_manifest
from ai_support.repositories.trees import TreeLimits, check_combined_changes


@dataclass(frozen=True, slots=True, repr=False)
class CombinedPins:
    """Independent observations supplied by the fenced integration owner.

    The owner authenticates the target mapping, lease, ordered result IDs
    and SHA-256 of their individually verified canonical records. Combined
    check evidence must identify the candidate observed in isolation.
    """

    manifest_digest: str
    repository_id: str
    target_id: str
    target_ref: str
    current_head: str
    current_tree: str
    lease_epoch: int
    observed_head: str
    observed_tree: str
    validated_head: str
    validated_tree: str
    validation_evidence_ids: tuple[str, ...]
    ordered_results: tuple[tuple[str, str], ...]


def _target(manifest: dict[str, Any], record: dict[str, Any], pins: CombinedPins) -> dict[str, Any]:
    _validate_manifest(manifest, pins.manifest_digest)
    _identity(pins.repository_id)
    _identity(pins.target_id)
    _identity(pins.target_ref)
    (entry,) = [
        item
        for item in manifest["entries"]
        if item["selection"]["repository_id"] == pins.repository_id
    ]
    selection = entry["selection"]
    if (
        selection["mode"] != "propose_changes"
        or selection["target_ref"] != pins.target_ref
        or record["repository_id"] != pins.repository_id
        or record["run_id"] != manifest["run_id"]
        or record["repository_manifest_id"] != manifest["repository_manifest_id"]
        or record["target_id"] != pins.target_id
        or record["base_commit"] != entry["base_commit"]
        or record["expected_previous_head"] != entry["target_commit"]
        or pins.current_head != entry["target_commit"]
        or type(pins.lease_epoch) is not int
        or record["lease_epoch"] != pins.lease_epoch
        or record["state"] != "integrating"
        or record["accepted_head"] is not None
    ):
        raise ValueError
    width = 40 if entry["object_format"] == "sha1" else 64
    for oid in (
        pins.current_head,
        pins.current_tree,
        pins.observed_head,
        pins.observed_tree,
        pins.validated_head,
        pins.validated_tree,
    ):
        _digest(oid, width)
    if (
        pins.observed_head == pins.current_head
        or pins.observed_head != pins.validated_head
        or pins.observed_tree != pins.validated_tree
        or type(pins.validation_evidence_ids) is not tuple
        or not pins.validation_evidence_ids
        or tuple(record["validation_evidence_ids"]) != pins.validation_evidence_ids
    ):
        raise ValueError
    for evidence in pins.validation_evidence_ids:
        _identity(evidence)
    return entry


def _verified_changes(
    pins: CombinedPins, record: dict[str, Any], results: tuple[bytes, ...], limits: TreeLimits
) -> list[tuple[str, list[str]]]:
    ids = record["ordered_result_ids"]
    if (
        type(results) is not tuple
        or type(pins.ordered_results) is not tuple
        or not ids
        or len(results) != len(ids)
        or len(ids) != len(pins.ordered_results)
    ):
        raise ValueError
    proposals: list[tuple[str, list[str]]] = []
    remaining = limits.max_entries
    checkouts: set[str] = set()
    receipts: set[str] = set()
    for identity, reference, raw in zip(ids, pins.ordered_results, results, strict=True):
        _identity(identity)
        if type(reference) is not tuple or len(reference) != 2 or type(raw) is not bytes:
            raise ValueError
        _identity(reference[0])
        _digest(reference[1])
        result = _record(raw, "RepositoryTaskResult")
        checkout = result["checkout_id"]
        receipt = result["writer_quiescence_receipt_id"]
        _identity(checkout)
        _identity(receipt)
        if (
            identity != reference[0]
            or hashlib.sha256(raw).hexdigest() != reference[1]
            or result["repository_id"] != record["repository_id"]
            or result["base_commit"] != record["base_commit"]
            or result["outcome"] != "change"
            or checkout in checkouts
            or receipt in receipts
        ):
            raise ValueError
        checkouts.add(checkout)
        receipts.add(receipt)
        remaining -= len(result["changed_paths"])
        if remaining < 0:
            raise ValueError
        _digest(result["proposed_commit"], len(record["base_commit"]))
        proposals.append((result["proposed_tree"], result["changed_paths"]))
    return proposals


def check_combined_tree(
    *,
    manifest: bytes,
    integration: bytes,
    results: tuple[bytes, ...],
    pins: CombinedPins,
    base_objects: dict[str, bytes],
    result_objects: tuple[dict[str, bytes], ...],
    previous_objects: dict[str, bytes],
    candidate_objects: dict[str, bytes],
    limits: TreeLimits,
) -> tuple[str, ...]:
    """Check independent, disjoint changes before the owner's final CAS.

    The prior tree is the observed target, which may differ from the source
    base. A caller must still recheck rights and the fence at the atomic write.
    """
    try:
        if type(pins) is not CombinedPins or type(limits) is not TreeLimits:
            raise ValueError
        record = _record(integration, "RepositoryIntegration")
        entry = _target(_record(manifest, "RepositoryManifest"), record, pins)
        proposals = _verified_changes(pins, record, results, limits)
        return check_combined_changes(
            object_format=entry["object_format"],
            base=(entry["base_tree"], base_objects),
            previous=(pins.current_tree, previous_objects),
            candidate=(pins.observed_tree, candidate_objects),
            results=proposals,
            result_objects=result_objects,
            limits=limits,
        )
    except (TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("Combined repository verification failed") from None
