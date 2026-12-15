"""Compare a repository result to independent controller and importer observations.

This is a pure check for the verification owner. It never obtains a lease,
asserts a writer has exited, changes a target or releases resource custody.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.repositories.trees import TreeLimits, check_tree_changes

_REGISTRY = ContractRegistry()
_HEX = re.compile(r"[0-9a-f]+")


@dataclass(frozen=True, slots=True, repr=False)
class AttemptPins:
    """Trusted observations for one authorized repository within one assignment.

    The controller pins complete assignment and checkout records, including
    the admitted claims. The independent verifier supplies observed Git IDs
    and authenticated artifact, check and quiescence references for that
    exact checkout. These are never taken from the submitted result.
    """

    environment_id: str
    repository_id: str
    attempt_id: str
    current_binding: bytes
    manifest_digest: str
    assignment_sha256: str
    checkout_sha256: str
    quiescence_receipt_id: str
    artifact_digest: str
    validation_evidence_ids: tuple[str, ...]
    observed_commit: str
    observed_tree: str


def _record(raw: bytes, schema: str) -> dict[str, Any]:
    if type(raw) is not bytes:
        raise ValueError
    value = strict_json(raw)
    if type(value) is not dict or canonical_json(value) != raw:
        raise ValueError
    _REGISTRY.validate(schema, value)
    return value


def _digest(value: str, width: int = 64) -> None:
    if (
        type(value) is not str
        or len(value) != width
        or not _HEX.fullmatch(value)
        or not int(value, 16)
    ):
        raise ValueError


def _identity(value: str) -> None:
    if type(value) is not str or not 1 <= len(value) <= 512 or not value.strip():
        raise ValueError


def _validate_manifest(manifest: dict[str, Any], expected_digest: str) -> None:
    _digest(expected_digest)
    calculated = hashlib.sha256(
        canonical_json({k: v for k, v in manifest.items() if k != "manifest_digest"})
    ).hexdigest()
    if calculated != expected_digest or manifest["manifest_digest"] != calculated:
        raise ValueError
    for entry in manifest["entries"]:
        width = 40 if entry["object_format"] == "sha1" else 64
        _digest(entry["base_commit"], width)
        _digest(entry["base_tree"], width)
        if entry["selection"]["mode"] == "propose_changes":
            _digest(entry["target_commit"], width)


def _entry(manifest: dict[str, Any], pins: AttemptPins, binding: dict[str, Any]) -> dict[str, Any]:
    _validate_manifest(manifest, pins.manifest_digest)
    if manifest["environment_id"] != pins.environment_id or any(
        manifest[key] != binding[key] for key in ("tenant_id", "application_project_id", "run_id")
    ):
        raise ValueError
    (entry,) = [
        item
        for item in manifest["entries"]
        if item["selection"]["repository_id"] == pins.repository_id
    ]
    return entry


def _check_attempt(
    pins: AttemptPins,
    manifest: dict[str, Any],
    assignment: dict[str, Any],
    checkout: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    binding = _record(pins.current_binding, "Binding")
    for name in (
        pins.environment_id,
        pins.repository_id,
        pins.attempt_id,
        pins.quiescence_receipt_id,
        checkout["checkout_id"],
        manifest["repository_manifest_id"],
    ):
        _identity(name)
    if (
        type(pins.validation_evidence_ids) is not tuple
        or not 1 <= len(pins.validation_evidence_ids) <= 100
    ):
        raise ValueError
    for evidence in pins.validation_evidence_ids:
        _identity(evidence)
    _digest(pins.artifact_digest)
    _digest(assignment["assignment_digest"])
    entry = _entry(manifest, pins, binding)
    width = 40 if entry["object_format"] == "sha1" else 64
    for oid in (pins.observed_commit, pins.observed_tree):
        _digest(oid, width)
    if (
        assignment["binding"] != binding
        or checkout["binding"] != binding
        or checkout["attempt_id"] != pins.attempt_id
        or checkout["checkout_id"] != result["checkout_id"]
        or checkout["repository_id"] != pins.repository_id
        or result["repository_id"] != pins.repository_id
        or checkout["repository_manifest_digest"] != pins.manifest_digest
        or checkout["repository_manifest_id"] != manifest["repository_manifest_id"]
        or assignment["repository_manifest_id"] != manifest["repository_manifest_id"]
        or checkout["assignment_digest"] != assignment["assignment_digest"]
        or result["assignment_digest"] != assignment["assignment_digest"]
        or checkout["base_commit"] != entry["base_commit"]
        or checkout["base_tree"] != entry["base_tree"]
        or result["base_commit"] != entry["base_commit"]
        or result["writer_quiescence_receipt_id"] != pins.quiescence_receipt_id
        or result["artifact_digest"] != pins.artifact_digest
        or tuple(result["validation_evidence_ids"]) != pins.validation_evidence_ids
    ):
        raise ValueError
    if result["outcome"] == "change":
        if (
            entry["selection"]["mode"] != "propose_changes"
            or result["proposed_commit"] != pins.observed_commit
            or result["proposed_tree"] != pins.observed_tree
            or pins.observed_commit == entry["base_commit"]
            or pins.observed_tree == entry["base_tree"]
        ):
            raise ValueError
    elif pins.observed_commit != entry["base_commit"] or pins.observed_tree != entry["base_tree"]:
        raise ValueError
    return entry


def check_repository_result(
    *,
    manifest: bytes,
    assignment: bytes,
    checkout: bytes,
    result: bytes,
    pins: AttemptPins,
    base_objects: dict[str, bytes],
    observed_objects: dict[str, bytes],
    limits: TreeLimits,
) -> tuple[str, ...]:
    """Return the checked file names for the owner's independent verification."""
    try:
        if type(pins) is not AttemptPins:
            raise ValueError
        assigned = _record(assignment, "TaskAssignment")
        attempt = _record(checkout, "RepositoryCheckout")
        submitted = _record(result, "RepositoryTaskResult")
        if (
            type(pins.assignment_sha256) is not str
            or type(pins.checkout_sha256) is not str
            or hashlib.sha256(assignment).hexdigest() != pins.assignment_sha256
            or hashlib.sha256(checkout).hexdigest() != pins.checkout_sha256
        ):
            raise ValueError
        entry = _check_attempt(
            pins, _record(manifest, "RepositoryManifest"), assigned, attempt, submitted
        )
        return check_tree_changes(
            object_format=entry["object_format"],
            base_tree=entry["base_tree"],
            base_objects=base_objects,
            proposed_tree=pins.observed_tree,
            proposed_objects=observed_objects,
            changed_paths=submitted["changed_paths"],
            write_claims=assigned["write_claims"],
            limits=limits,
        )
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("Repository result rejected") from None
