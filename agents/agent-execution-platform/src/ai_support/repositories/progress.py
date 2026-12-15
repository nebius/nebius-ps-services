"""Project immutable repository outcomes independently of checkout custody."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from ai_support.repositories.results import _digest, _identity, _record, _validate_manifest


@dataclass(frozen=True, slots=True, repr=False)
class IntegrationObservation:
    """The owner supplies the original integration and its authenticated readback."""

    repository_id: str
    record: bytes
    record_sha256: str
    manifest_digest: str
    target_id: str
    target_ref: str
    lease_epoch: int
    accepted_head: str | None


@dataclass(frozen=True, slots=True, repr=False)
class CleanupProof:
    """Owner-verified receipts for one checkout attempt, including retained evidence."""

    removed_checkout_sha256: str
    quiescence_receipt_id: str
    removal_receipt_id: str
    retained_evidence_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class CheckoutObservation:
    repository_id: str
    checkout_id: str
    record: bytes
    proof: CleanupProof | None


@dataclass(frozen=True, slots=True, repr=False)
class RepositoryProgress:
    repository_id: str
    mode: str
    base_commit: str
    integration_state: str | None
    accepted_head: str | None
    held_checkouts: tuple[str, ...]


_INVALID = (ValueError, TypeError, RecursionError, OverflowError)


def _outcome(
    manifest: dict[str, Any], entry: dict[str, Any], observation: IntegrationObservation | None
) -> tuple[str | None, str | None]:
    selection = entry["selection"]
    if selection["mode"] == "inspect":
        return None, None
    unknown = ("reconciliation_required", None)
    if observation is None:
        return unknown
    try:
        record = _record(observation.record, "RepositoryIntegration")
        _digest(observation.record_sha256)
        _digest(observation.manifest_digest)
        _identity(observation.target_id)
        _identity(observation.target_ref)
        if (
            hashlib.sha256(observation.record).hexdigest() != observation.record_sha256
            or observation.manifest_digest != manifest["manifest_digest"]
            or record["repository_manifest_id"] != manifest["repository_manifest_id"]
            or record["run_id"] != manifest["run_id"]
            or record["repository_id"] != selection["repository_id"]
            or record["base_commit"] != entry["base_commit"]
            or record["expected_previous_head"] != entry["target_commit"]
            or record["target_id"] != observation.target_id
            or observation.target_ref != selection["target_ref"]
            or type(observation.lease_epoch) is not int
            or observation.lease_epoch != record["lease_epoch"]
        ):
            return unknown
        if record["state"] == "accepted":
            head = observation.accepted_head
            if head is None:
                return unknown
            _digest(head, len(entry["base_commit"]))
            if (
                record["accepted_head"] != head
                or head == entry["target_commit"]
                or not record["ordered_result_ids"]
                or not record["validation_evidence_ids"]
            ):
                return unknown
            for name in record["ordered_result_ids"] + record["validation_evidence_ids"]:
                _identity(name)
        elif record["accepted_head"] is not None or observation.accepted_head is not None:
            return unknown
        return record["state"], observation.accepted_head
    except _INVALID:
        return unknown


def _removed(
    manifest: dict[str, Any], entry: dict[str, Any], observation: CheckoutObservation | None
) -> bool:
    if observation is None or type(observation.proof) is not CleanupProof:
        return False
    proof = observation.proof
    try:
        checkout = _record(observation.record, "RepositoryCheckout")
        _digest(proof.removed_checkout_sha256)
        _digest(proof.retained_evidence_sha256)
        _identity(proof.quiescence_receipt_id)
        _identity(proof.removal_receipt_id)
        _identity(checkout["attempt_id"])
        _identity(checkout["execution_workspace_id"])
        return (
            checkout["cleanup_state"] == "removed"
            and checkout["checkout_id"] == observation.checkout_id
            and checkout["repository_id"] == entry["selection"]["repository_id"]
            and checkout["base_commit"] == entry["base_commit"]
            and checkout["base_tree"] == entry["base_tree"]
            and checkout["repository_manifest_id"] == manifest["repository_manifest_id"]
            and checkout["repository_manifest_digest"] == manifest["manifest_digest"]
            and all(
                checkout["binding"][key] == manifest[key]
                for key in ("tenant_id", "application_project_id", "run_id")
            )
            and hashlib.sha256(observation.record).hexdigest() == proof.removed_checkout_sha256
        )
    except _INVALID:
        return False


def _observations(
    entries: dict[str, dict[str, Any]],
    inventory: dict[str, tuple[str, ...]],
    integrations: tuple[IntegrationObservation, ...],
    checkouts: tuple[CheckoutObservation, ...],
) -> tuple[dict[str, IntegrationObservation], dict[str, CheckoutObservation]]:
    if (
        inventory.keys() != entries.keys()
        or type(integrations) is not tuple
        or len(integrations) > len(entries)
        or type(checkouts) is not tuple
    ):
        raise ValueError
    owners: dict[str, str] = {}
    for repository, assigned in inventory.items():
        _identity(repository)
        if type(assigned) is not tuple:
            raise ValueError
        for checkout in assigned:
            _identity(checkout)
            if checkout in owners:
                raise ValueError
            owners[checkout] = repository
    by_repository: dict[str, IntegrationObservation] = {}
    for item in integrations:
        if type(item) is not IntegrationObservation:
            raise ValueError
        _identity(item.repository_id)
        if (
            item.repository_id not in entries
            or item.repository_id in by_repository
            or entries[item.repository_id]["selection"]["mode"] == "inspect"
        ):
            raise ValueError
        by_repository[item.repository_id] = item
    by_checkout: dict[str, CheckoutObservation] = {}
    for observed in checkouts:
        if type(observed) is not CheckoutObservation:
            raise ValueError
        _identity(observed.repository_id)
        _identity(observed.checkout_id)
        if (
            observed.checkout_id in by_checkout
            or owners.get(observed.checkout_id) != observed.repository_id
        ):
            raise ValueError
        by_checkout[observed.checkout_id] = observed
    return by_repository, by_checkout


def repository_progress(
    *,
    manifest: bytes,
    manifest_digest: str,
    inventory: dict[str, tuple[str, ...]],
    integrations: tuple[IntegrationObservation, ...],
    checkouts: tuple[CheckoutObservation, ...],
) -> tuple[RepositoryProgress, ...]:
    """Read the controller's complete bounded inventory, including canceled attempts.

    Missing observations keep their individual holds. Missing or ambiguous
    ownership invalidates the inventory. This never releases reservations or
    decides whether publication is allowed.
    """
    try:
        source = _record(manifest, "RepositoryManifest")
        _validate_manifest(source, manifest_digest)
        entries = {entry["selection"]["repository_id"]: entry for entry in source["entries"]}
        if type(inventory) is not dict or len(inventory) != len(entries):
            raise ValueError
        inventory = inventory.copy()
        by_repository, by_checkout = _observations(entries, inventory, integrations, checkouts)
        rows = []
        for repo, entry in entries.items():
            state, head = _outcome(source, entry, by_repository.get(repo))
            held = tuple(
                key for key in inventory[repo] if not _removed(source, entry, by_checkout.get(key))
            )
            rows.append(
                RepositoryProgress(
                    repo, entry["selection"]["mode"], entry["base_commit"], state, head, held
                )
            )
        return tuple(rows)
    except _INVALID:
        raise ValueError("Invalid repository inventory") from None
