"""Bind protected effect receipts to optional, already authorized observations.

The effects owner provides the receipt. Only the publication owner supplies a
sanitized view and committed custody pins. Neither input comes from a transcript.
"""

from dataclasses import dataclass
from typing import Literal

from ai_support.contracts import canonical_json
from ai_support.wire_time import instant_key

from .inputs import decode, digest, integer, public, require, scope_values, sha, text
from .observation_page import _READERS
from .records import WorkingStateScope


@dataclass(frozen=True, slots=True, repr=False)
class EffectOutcome:
    scope: WorkingStateScope
    receipt_id: str
    tool_name: str
    receipt: bytes
    receipt_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class ArtifactCustody:
    """Committed metadata and the storage owner's independent version observation."""

    metadata: bytes
    committed_sha256: str
    object_version: str
    content_sha256: str
    byte_count: int
    reference_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class AuthorizedView:
    scope: WorkingStateScope
    task_head_sha256: str
    receipt_sha256: str
    view: bytes
    view_sha256: str
    artifact: ArtifactCustody | None


@dataclass(frozen=True, slots=True, repr=False)
class PreparedOutcome:
    event: EffectOutcome
    disposition: Literal["suppressed", "reconcile", "recorded"]
    view: bytes | None = None
    metadata_sha256: str | None = None
    observation_id: str | None = None


def _receipt(event: EffectOutcome) -> dict:
    require(type(event) is EffectOutcome)
    scope_values(event.scope)
    text(event.tool_name)
    text(event.receipt_id)
    receipt = public("EffectReceipt", decode(event.receipt))
    require(sha(event.receipt) == digest(event.receipt_sha256), "input_binding_mismatch")
    for name in (
        "action_id",
        "effect_id",
        "remote_receipt_id",
        "result_artifact_id",
        "reservation_id",
    ):
        if receipt[name] is not None:
            text(receipt[name])
    require(receipt["state"] not in ("proposed", "approved"))
    return receipt


def _check_artifact(scope, artifact_id, evidence, proof):
    if artifact_id is None:
        require(not evidence and proof is None)
        return None
    require(type(proof) is ArtifactCustody and len(evidence) == 1)
    metadata = public("Artifact", decode(proof.metadata))
    ref = evidence[0]
    require(
        digest(proof.committed_sha256) == sha(proof.metadata)
        and digest(proof.reference_sha256) == sha(canonical_json(ref))
        and text(proof.object_version) == metadata["object_version"]
        and integer(proof.byte_count) == metadata["bytes"]
        and digest(proof.content_sha256) == metadata["sha256"] == ref["content_digest"]
        and ref["domain"] == "application"
        and ref["object_id"] == artifact_id == metadata["artifact_id"]
        and ref["tenant_id"] == scope.tenant_id == metadata["tenant_id"]
        and ref["application_project_id"]
        == scope.application_project_id
        == metadata["application_project_id"]
        and ref["recovery_generation"] == scope.recovery_generation
    )
    return proof.committed_sha256


def prepare_outcome(event: EffectOutcome, authorized: AuthorizedView | None) -> PreparedOutcome:
    """Invalid publication evidence withholds the view without dropping a valid receipt."""
    receipt = _receipt(event)
    state = receipt["state"]
    if state in ("submitted", "unknown", "reconciliation_required"):
        return PreparedOutcome(event, "reconcile")
    suppressed = PreparedOutcome(event, "suppressed")
    if authorized is None or event.tool_name in _READERS or state == "canceled":
        return suppressed
    try:
        require(type(authorized) is AuthorizedView)
        digest(authorized.task_head_sha256)
        require(scope_values(authorized.scope) == scope_values(event.scope))
        require(digest(authorized.receipt_sha256) == event.receipt_sha256)
        view = public("TaskObservationView", decode(authorized.view, 16384))
        require(digest(authorized.view_sha256) == sha(authorized.view))
        text(view["observation_id"])
        require(
            view["producer_receipt_id"] == event.receipt_id and view["tool_name"] == event.tool_name
        )
        require(
            view["outcome"]
            == {"succeeded": "completed", "failed": "failed", "denied": "denied"}[state]
        )
        observed = instant_key(view["observed_at"])
        if receipt["submitted_at"] is not None:
            require(instant_key(receipt["submitted_at"]) <= observed)
        metadata = _check_artifact(
            event.scope, receipt["result_artifact_id"], view["evidence"], authorized.artifact
        )
    except (ValueError, TypeError, OverflowError, RecursionError):
        return suppressed
    return PreparedOutcome(event, "recorded", authorized.view, metadata, view["observation_id"])
