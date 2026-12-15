"""Private Memory checks for owner-classified intentions and completed actions."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime

from ai_support.knowledge.lineage_closure import EvidenceRef, _validate_ref
from ai_support.memory.admission import (
    MemoryRecord,
    _choice,
    _id,
    _now_key,
    _owner,
    _record,
    _require,
    _sha,
    _time_key,
    _tuple,
)


@dataclass(frozen=True, slots=True, repr=False)
class EffectEvidence:
    receipt: MemoryRecord
    receipt_ref: EvidenceRef
    outcome: MemoryRecord
    outcome_ref: EvidenceRef
    observations: tuple[EvidenceRef, ...]


@dataclass(frozen=True, slots=True, repr=False)
class ActionClaim:
    """Trusted curation inputs. A model cannot classify or verify its own text."""

    memory_ref: EvidenceRef
    kind: str
    action_id: str
    effect_id: str | None
    request_digest: str
    criteria: tuple[str, ...]
    evidence: EffectEvidence | None


def _action_records(claim: ActionClaim, schema: dict) -> tuple[int, dict, dict]:
    _require(type(claim) is ActionClaim)
    _owner(_validate_ref, claim.memory_ref)
    _choice(claim.kind, ("intended", "completed"))
    _id(claim.action_id)
    if claim.effect_id is not None:
        _id(claim.effect_id)
    _sha(claim.request_digest)
    _tuple(claim.criteria, 100)
    for criterion in claim.criteria:
        _id(criterion)
    _require(len(set(claim.criteria)) == len(claim.criteria))
    proof = claim.evidence
    if proof is None:
        return 0, {}, {}
    _require(type(proof) is EffectEvidence)
    _tuple(proof.observations, 100)
    for ref in (proof.receipt_ref, proof.outcome_ref, *proof.observations):
        _owner(_validate_ref, ref)
    receipt = _record(proof.receipt, "EffectReceipt", schema)
    outcome = _record(proof.outcome, "ActionOutcome", schema)
    return len(proof.receipt.body) + len(proof.outcome.body), receipt, outcome


def _matches(record: MemoryRecord, digest: str) -> bool:
    return digest == record.sha256 == hashlib.sha256(record.body).hexdigest()


def _completed(
    claim: ActionClaim,
    receipt: dict,
    outcome: dict,
    authorized: set[EvidenceRef],
    valid_at: datetime,
    now: datetime,
) -> bool:
    """Check evidence correspondence after current access and historical membership."""
    proof = claim.evidence
    if proof is None or not claim.criteria or not proof.observations:
        return False
    refs = (proof.receipt_ref, proof.outcome_ref, *proof.observations)
    if (
        any(ref.domain != "application" or ref not in authorized for ref in refs)
        or len({ref.object_id for ref in refs}) != len(refs)
        or not _matches(proof.receipt, proof.receipt_ref.content_digest)
        or not _matches(proof.outcome, proof.outcome_ref.content_digest)
    ):
        return False
    if not (
        receipt["action_id"] == claim.action_id
        and receipt["effect_id"] == outcome["effect_id"] == claim.effect_id
        and receipt["request_digest"] == claim.request_digest
        and receipt["state"] == outcome["execution_state"] == "succeeded"
        and outcome["verification_status"] == "passed"
        and not outcome["cleanup_pending"]
        and receipt["verified_at"] is not None
        and (
            receipt["result_artifact_id"] is None
            or receipt["result_artifact_id"] in outcome["result_artifact_ids"]
        )
    ):
        return False
    submitted = _time_key(receipt["submitted_at"])
    latest = _now_key(min(valid_at, now))
    if (
        submitted != _time_key(outcome["submitted_at"])
        or not submitted <= _time_key(receipt["verified_at"]) <= latest
    ):
        return False
    reconciled = outcome["reconciled_at"]
    if outcome["reconciliation_status"] == "resolved":
        if reconciled is None or not submitted <= _time_key(reconciled) <= latest:
            return False
    elif outcome["reconciliation_status"] != "not_required" or reconciled is not None:
        return False
    checks = outcome["checks"]
    if len(checks) != len(claim.criteria) or {check["criterion_id"] for check in checks} != set(
        claim.criteria
    ):
        return False
    observations = {ref.object_id for ref in proof.observations}
    return all(
        check["verdict"] == "pass"
        and check["evidence_ids"]
        and set(check["evidence_ids"]) <= observations
        for check in checks
    )
