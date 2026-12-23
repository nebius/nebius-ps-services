"""Pure candidate promotion proposals, without publication or serving authority."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, datetime, timedelta

from ai_support.contracts import canonical_json
from ai_support.knowledge.lineage_closure import (
    Context,
    EvidenceRef,
    ExternalCheck,
    LineageNode,
    _decimal,
    _key,
    _schema,
    _validate_lineage_closure,
    _validate_ref,
)
from ai_support.knowledge.temporal_evidence import (
    CutIndex,
    Interval,
    TemporalQuery,
    _classify_interval,
    _resolve_temporal,
)
from ai_support.memory.admission import (
    ExtractionBinding,
    MemoryRecord,
    _record,
    _time_key,
    _validate_extraction_binding,
)

_ERROR = "memory_curation_input"
_SHA = re.compile(r"[a-f0-9]{64}")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_WIRE = 1024 * 1024
_AGGREGATE = 16 * _WIRE


@dataclass(frozen=True, slots=True, repr=False)
class PromotionPolicy:
    policy_digest: str
    policy_evidence_ref: str
    policy_evidence_sha256: str
    kind: str
    claim_class: str
    require_verified: bool
    allow_unverified: bool
    require_designated_review: bool
    high_impact_ambiguous: bool
    applicability_at: datetime
    authority_expires_at: datetime


@dataclass(frozen=True, slots=True, repr=False)
class IndependentAssessment:
    assessment_id: str
    assessor_principal_id: str
    memory_sha256: str
    claim_sha256: str
    extraction_binding_digest: str
    policy_digest: str
    outcome: str
    assessed_at: datetime
    expires_at: datetime
    evidence_refs: tuple[EvidenceRef, ...]
    evidence_ref: str
    evidence_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class DesignatedReview:
    review_id: str
    reviewer_principal_id: str
    memory_sha256: str
    assessment_id: str
    policy_digest: str
    decision: str
    reviewed_at: datetime
    expires_at: datetime
    evidence_ref: str
    evidence_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class CurationSnapshot:
    snapshot_id: str
    snapshot_revision: int
    tenant_id: str
    application_project_id: str
    memory_id: str
    expected_revision_id: str
    expected_recorded_from_seq: int
    memory_sha256: str
    accepted_extraction_binding_digest: str
    extraction_output_evidence_ref: str
    extraction_output_evidence_sha256: str
    expected_lineage_id: str
    producer_principal_id: str
    curator_principal_id: str
    scope_binding: str
    audience: str
    permitted_scope_ids: tuple[str, ...]
    designated_reviewer_ids: tuple[str, ...]
    authorization_epoch: int
    recovery_generation: str
    evaluated_at: datetime
    expires_at: datetime
    current_authority: str
    freshness: str
    freshness_evidence_ref: str
    freshness_evidence_sha256: str
    conflicts: str
    conflict_evidence_ref: str
    conflict_evidence_sha256: str
    conflict_resolution_refs: tuple[EvidenceRef, ...]
    current_cut_id: str
    current_cut_manifest_sha256: str
    complete: bool
    owner_evidence_ref: str
    owner_evidence_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class PromotionProposal:
    tenant_id: str
    application_project_id: str
    memory_id: str
    expected_revision_id: str
    expected_recorded_from_seq: int
    original_memory: MemoryRecord
    target_status: str
    verification_status: str
    verified_at: datetime | None
    policy_digest: str
    lineage_id: str
    extraction_binding_digest: str
    current_closure_digest: str
    applicability_at: datetime
    current_cut_id: str
    current_cut_manifest_sha256: str
    authorization_epoch: int
    recovery_generation: str
    snapshot_id: str
    snapshot_revision: int
    fingerprint: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class MemoryCurationResult:
    code: str
    lineage_code: str | None
    temporal_code: str | None
    proposal: PromotionProposal | None
    fingerprint: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError(_ERROR)


def _owner(function, *args, **kwargs):
    """Translate only the actual dependencies' documented input diagnostics."""
    try:
        return function(*args, **kwargs)
    except ValueError as exc:
        if str(exc) not in (
            "memory_admission_input",
            "Invalid evidence lineage input",
            "temporal_evidence_input",
        ):
            raise
        raise ValueError(_ERROR) from None


def _id(value: str) -> None:
    _require(type(value) is str and 1 <= len(value) <= 512)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_ERROR) from None


def _sha(value: str) -> None:
    _require(type(value) is str and _SHA.fullmatch(value) is not None)


def _number(value: int, minimum: int = 0) -> None:
    _require(type(value) is int and value >= minimum)


def _utc(value: datetime) -> None:
    _require(type(value) is datetime and value.tzinfo is UTC and value.fold == 0)


def _choice(value: str, choices: tuple[str, ...]) -> None:
    _require(type(value) is str and value in choices)


def _tuple(value: tuple, limit: int, minimum: int = 0) -> None:
    _require(type(value) is tuple and minimum <= len(value) <= limit)


def _ids(value: tuple[str, ...], minimum: int = 0) -> None:
    _tuple(value, 100, minimum)
    for item in value:
        _id(item)
    _require(len(set(value)) == len(value))


def _refs(value: tuple[EvidenceRef, ...], minimum: int = 0) -> None:
    _tuple(value, 100, minimum)
    identities = set()
    for ref in value:
        _owner(_validate_ref, ref)
        identity = _key(ref)
        _require(identity not in identities)
        identities.add(identity)


def _policy(value: PromotionPolicy) -> None:
    _require(type(value) is PromotionPolicy)
    _sha(value.policy_digest)
    _id(value.policy_evidence_ref)
    _sha(value.policy_evidence_sha256)
    _choice(value.kind, ("episodic", "semantic", "procedural", "negative"))
    _choice(
        value.claim_class, ("episode", "resolution", "operational_fact", "decision", "relationship")
    )
    for name in (
        "require_verified",
        "allow_unverified",
        "require_designated_review",
        "high_impact_ambiguous",
    ):
        _require(type(getattr(value, name)) is bool)
    _utc(value.applicability_at)
    _utc(value.authority_expires_at)


def _assessment(value: IndependentAssessment) -> None:
    _require(type(value) is IndependentAssessment)
    for name in ("assessment_id", "assessor_principal_id", "evidence_ref"):
        _id(getattr(value, name))
    for name in (
        "memory_sha256",
        "claim_sha256",
        "extraction_binding_digest",
        "policy_digest",
        "evidence_sha256",
    ):
        _sha(getattr(value, name))
    _choice(value.outcome, ("supported", "unresolved", "refuted"))
    _utc(value.assessed_at)
    _utc(value.expires_at)
    _refs(value.evidence_refs, 1)


def _review(value: DesignatedReview | None) -> None:
    if value is None:
        return
    _require(type(value) is DesignatedReview)
    for name in ("review_id", "reviewer_principal_id", "assessment_id", "evidence_ref"):
        _id(getattr(value, name))
    for name in ("memory_sha256", "policy_digest", "evidence_sha256"):
        _sha(getattr(value, name))
    _choice(value.decision, ("approved", "rejected", "unavailable"))
    _utc(value.reviewed_at)
    _utc(value.expires_at)


def _snapshot(value: CurationSnapshot) -> None:
    _require(type(value) is CurationSnapshot)
    for name in (
        "snapshot_id",
        "tenant_id",
        "application_project_id",
        "memory_id",
        "expected_revision_id",
        "extraction_output_evidence_ref",
        "expected_lineage_id",
        "producer_principal_id",
        "curator_principal_id",
        "scope_binding",
        "audience",
        "recovery_generation",
        "freshness_evidence_ref",
        "conflict_evidence_ref",
        "current_cut_id",
        "owner_evidence_ref",
    ):
        _id(getattr(value, name))
    for name in (
        "memory_sha256",
        "accepted_extraction_binding_digest",
        "extraction_output_evidence_sha256",
        "freshness_evidence_sha256",
        "conflict_evidence_sha256",
        "current_cut_manifest_sha256",
        "owner_evidence_sha256",
    ):
        _sha(getattr(value, name))
    _number(value.snapshot_revision)
    _number(value.authorization_epoch)
    _number(value.expected_recorded_from_seq, 1)
    _ids(value.permitted_scope_ids, 1)
    _ids(value.designated_reviewer_ids)
    _utc(value.evaluated_at)
    _utc(value.expires_at)
    _choice(value.current_authority, ("allowed", "denied", "unavailable"))
    _choice(value.freshness, ("fresh", "stale", "unavailable"))
    _choice(value.conflicts, ("none", "resolved", "unresolved", "unavailable"))
    _refs(value.conflict_resolution_refs)
    _require(type(value.complete) is bool)
    _require(value.conflicts != "none" or not value.conflict_resolution_refs)
    _require(value.conflicts != "resolved" or bool(value.conflict_resolution_refs))


def _wire_budget(memory, binding, nodes, checks):
    """Reject oversized containers before walking their caller-owned contents."""
    _tuple(nodes, 4096)
    _tuple(checks, 4096)
    total = (
        len(memory.body)
        + sum(
            len(record.body) for record in (binding.submission, binding.manifest, binding.receipt)
        )
        + len(binding.job.payload_bytes)
    )
    if binding.producer.access_binding is not None:
        total += len(binding.producer.access_binding.body)
    _require(total <= _AGGREGATE)
    for node in nodes:
        _require(type(node) is LineageNode)
        _tuple(node.parents, 100)
    for check in checks:
        _require(type(check) is ExternalCheck)
        for raw in (check.request_bytes, check.decision_bytes):
            _require(type(raw) is bytes and 0 < len(raw) <= _WIRE)
            total += len(raw)
            _require(total <= _AGGREGATE)


def _instant(value: str | None) -> tuple[datetime | None, bool]:
    if value is None:
        return None, True
    seconds, fraction = _owner(_time_key, value)
    if len(fraction) > 6:
        return None, False
    try:
        return _EPOCH + timedelta(
            seconds=seconds, microseconds=int(fraction.ljust(6, "0") or "0")
        ), True
    except OverflowError:
        return None, False


def _interval(memory: dict) -> Interval | None:
    validity = memory["validity"]
    start, start_exact = _instant(validity["valid_from"])
    end, end_exact = _instant(validity["valid_to"])
    # Keep the imported interval's order invariant even if conversion is unavailable.
    if validity["valid_from"] is not None and validity["valid_to"] is not None:
        _require(
            _owner(_time_key, validity["valid_from"]) < _owner(_time_key, validity["valid_to"])
        )
    recorded_to = memory["recorded_to_seq"]
    _require(recorded_to is None or memory["recorded_from_seq"] < recorded_to)
    if not start_exact or not end_exact:
        return None
    return Interval(
        memory["revision_id"],
        memory["recorded_from_seq"],
        recorded_to,
        validity["precision"],
        start,
        end,
    )


def _set_projection(values):
    encoded = {canonical_json(_projection(value)) for value in values}
    return [json.loads(value) for value in sorted(encoded)]


def _projection(value):
    """Encode only values that have crossed all exact-type validation barriers."""
    cls = type(value)
    if value is None or cls is str or cls is bool:
        return value
    if cls is int:
        return ("-" if value < 0 else "") + _decimal(abs(value))
    if cls is bytes:
        return {"sha256": hashlib.sha256(value).hexdigest(), "length": _decimal(len(value))}
    if cls is datetime:
        delta = value - _EPOCH
        return _projection((delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds)
    if cls is tuple:
        return [_projection(item) for item in value]
    result = {item.name: _projection(getattr(value, item.name)) for item in fields(value)}
    if cls is LineageNode:
        result["parents"] = _set_projection(value.parents)
    elif cls is IndependentAssessment:
        result["evidence_refs"] = _set_projection(value.evidence_refs)
    elif cls is CurationSnapshot:
        for name in ("permitted_scope_ids", "designated_reviewer_ids"):
            result[name] = sorted(getattr(value, name), key=lambda item: item.encode("utf-8"))
        result["conflict_resolution_refs"] = _set_projection(value.conflict_resolution_refs)
    elif cls is ExtractionBinding:
        result["producer"]["permitted_scope_ids"] = sorted(
            value.producer.permitted_scope_ids, key=lambda item: item.encode("utf-8")
        )
        result["summaries"] = _set_projection(value.summaries)
        result["closure_refs"] = _set_projection(value.closure_refs)
    elif cls is CutIndex:
        unique = {cut.cut_id: cut for cut in value.cuts}
        result["cuts"] = [
            _projection(cut)
            for cut in sorted(
                unique.values(),
                key=lambda cut: (
                    cut.cut_id.encode("utf-8"),
                    cut.publication_sequence,
                    cut.observed_at,
                ),
            )
        ]
    return result


def _fingerprint(kind, value):
    return hashlib.sha256(canonical_json({"version": 1, "kind": kind, "value": value})).hexdigest()


def _identity_code(memory, parsed, binding, binding_valid, current, context, submission):
    if (
        not binding_valid
        or hashlib.sha256(memory.body).hexdigest() != memory.sha256
        or binding.producer.producer_principal_id != current.producer_principal_id
        or context.principal != current.curator_principal_id
        or context.scope_binding != current.scope_binding
        or context.audience != current.audience
        or context.domain != "memory"
        or context.purpose != "memory_curate"
        or context.recovery_generation != current.recovery_generation
        or context.authorization_epoch != current.authorization_epoch
    ):
        return "binding_mismatch"
    scope = (current.tenant_id, current.application_project_id)
    if (
        (parsed["tenant_id"], parsed["application_project_id"]) != scope
        or (binding.producer.tenant_id, binding.producer.application_project_id) != scope
        or (context.scope.tenant_id, context.scope.application_project_id) != scope
    ):
        return "scope_mismatch"
    if (
        parsed["memory_id"] != current.memory_id
        or parsed["revision_id"] != current.expected_revision_id
        or parsed["recorded_from_seq"] != current.expected_recorded_from_seq
        or memory.sha256 != current.memory_sha256
    ):
        return "head_changed"
    if parsed["status"] != "candidate" or parsed["verification_status"] == "refuted":
        return "candidate_state"
    if (
        parsed["scope_id"] != submission["requested_scope_id"]
        or parsed["scope_id"] not in current.permitted_scope_ids
    ):
        return "scope_denied"
    if parsed["lineage_id"] != current.expected_lineage_id:
        return "lineage_mismatch"
    if any(EvidenceRef(**ref) not in binding.closure_refs for ref in parsed["external_evidence"]):
        return "lineage_mismatch"
    for revision in parsed["evidence_revision_ids"]:
        identities = {_key(ref) for ref in binding.closure_refs if ref.revision_id == revision}
        if len(identities) != 1:
            return "lineage_mismatch"
    return None


def _current_code(current, policy, now):
    if not current.complete or current.evaluated_at != now:
        return "snapshot_unavailable"
    if current.current_authority == "denied":
        return "authority_denied"
    if current.current_authority == "unavailable":
        return "authority_unavailable"
    if now >= current.expires_at or now >= policy.authority_expires_at:
        return "expired"
    if current.freshness != "fresh":
        return "freshness_" + current.freshness
    if current.conflicts == "unresolved":
        return "conflict_unresolved"
    if current.conflicts == "unavailable":
        return "conflict_unavailable"
    return None


def _cut_code(index, current, now):
    cut = index.current_cut
    if (
        index.scope.tenant_id != current.tenant_id
        or index.scope.application_project_id != current.application_project_id
        or index.domain != "memory"
        or index.recovery_generation != current.recovery_generation
        or (
            cut is not None
            and (
                cut.cut_id != current.current_cut_id
                or cut.manifest_sha256 != current.current_cut_manifest_sha256
                or cut.authorization_epoch != current.authorization_epoch
                or cut.domain != "memory"
                or cut.tenant_id != current.tenant_id
                or cut.recovery_generation != current.recovery_generation
                or cut.observed_at > now
            )
        )
    ):
        return "cut_mismatch"
    return None


def _assessment_code(memory, parsed, binding, current, policy, assessment, now):
    if (
        parsed["kind"] != policy.kind
        or parsed["policy_digest"] != policy.policy_digest
        or policy.require_verified == policy.allow_unverified
        or (policy.claim_class == "resolution" and not policy.require_verified)
        or (policy.high_impact_ambiguous and not policy.require_designated_review)
    ):
        return "policy_mismatch"
    if (
        assessment.assessor_principal_id == current.producer_principal_id
        or assessment.memory_sha256 != memory.sha256
        or assessment.claim_sha256 != hashlib.sha256(parsed["claim"].encode("utf-8")).hexdigest()
        or assessment.extraction_binding_digest != binding.input_fingerprint
        or assessment.policy_digest != policy.policy_digest
        or assessment.assessed_at < binding.evaluated_at
    ):
        return "assessment_mismatch"
    if not assessment.assessed_at <= now < assessment.expires_at:
        return "assessment_expired"
    if assessment.outcome == "refuted":
        return "assessment_refuted"
    if assessment.outcome == "unresolved" and policy.require_verified:
        return "verification_required"
    return None


def _review_code(current, policy, assessment, review, now):
    if policy.require_designated_review and review is None:
        return "review_required"
    if review is None:
        return None
    if (
        not policy.require_designated_review
        or review.reviewer_principal_id not in current.designated_reviewer_ids
        or review.reviewer_principal_id == current.producer_principal_id
        or review.reviewer_principal_id == assessment.assessor_principal_id
        or review.memory_sha256 != current.memory_sha256
        or review.assessment_id != assessment.assessment_id
        or review.policy_digest != policy.policy_digest
    ):
        return "review_mismatch"
    if review.decision == "rejected":
        return "review_denied"
    if review.decision == "unavailable":
        return "review_unavailable"
    if not assessment.assessed_at <= review.reviewed_at <= now < review.expires_at:
        return "review_expired"
    return None


def _plan_memory_promotion(
    memory: MemoryRecord,
    binding: ExtractionBinding,
    current: CurationSnapshot,
    policy: PromotionPolicy,
    assessment: IndependentAssessment,
    review: DesignatedReview | None,
    nodes: tuple[LineageNode, ...],
    external_checks: tuple[ExternalCheck, ...],
    context: Context,
    cut_index: CutIndex,
    *,
    schema_bytes: bytes,
    now: datetime,
) -> MemoryCurationResult:
    """Compare trusted owner observations; never authenticate or publish them."""
    _utc(now)
    _snapshot(current)
    _policy(policy)
    _assessment(assessment)
    _review(review)
    schema = _owner(_schema, schema_bytes)
    parsed = _owner(_record, memory, "Memory", schema)
    _sha(parsed["policy_digest"])
    for ref in parsed["external_evidence"]:
        _owner(EvidenceRef, **ref)
    binding_valid = _owner(
        _validate_extraction_binding,
        binding,
        expected_digest=current.accepted_extraction_binding_digest,
        schema_bytes=schema_bytes,
    )
    _wire_budget(memory, binding, nodes, external_checks)
    manifest = json.loads(binding.manifest.body)
    submission = json.loads(binding.submission.body)
    roots = tuple(EvidenceRef(**ref) for ref in manifest["dependencies"])
    roots += assessment.evidence_refs + current.conflict_resolution_refs
    closure = _owner(
        _validate_lineage_closure,
        roots,
        nodes,
        external_checks,
        context,
        schema_bytes=schema_bytes,
    )
    resolved = _owner(
        _resolve_temporal,
        TemporalQuery("state_at_time", valid_at=policy.applicability_at),
        cut_index,
        now=now,
    )
    interval = _interval(parsed)
    temporal = None if interval is None else _owner(_classify_interval, interval, resolved)

    # The full validation barrier above runs even for an early ordinary denial.
    code = _identity_code(memory, parsed, binding, binding_valid, current, context, submission)
    lineage_code = temporal_code = None
    if code is None:
        code = _current_code(current, policy, now)
    if code is None and closure.code != "complete":
        code, lineage_code = "lineage_denied", closure.code
    if code is None:
        code = _cut_code(cut_index, current, now)
    if code is None and (resolved.resolution != "current_cut" or temporal is None):
        code = "temporal_unavailable"
        temporal_code = None if temporal is None else temporal.code
    if code is None and temporal.code != "exact":
        code, temporal_code = "temporal_denied", temporal.code
    if code is None:
        code = _assessment_code(memory, parsed, binding, current, policy, assessment, now)
    if code is None:
        code = _review_code(current, policy, assessment, review, now)
    proposal = None
    if code is None:
        verified = assessment.outcome == "supported"
        proposal = PromotionProposal(
            current.tenant_id,
            current.application_project_id,
            current.memory_id,
            current.expected_revision_id,
            current.expected_recorded_from_seq,
            MemoryRecord(memory.definition, memory.body, memory.sha256),
            "eligible",
            "verified" if verified else "unverified",
            assessment.assessed_at if verified else None,
            policy.policy_digest,
            current.expected_lineage_id,
            binding.input_fingerprint,
            closure.digest,
            policy.applicability_at,
            current.current_cut_id,
            current.current_cut_manifest_sha256,
            current.authorization_epoch,
            current.recovery_generation,
            current.snapshot_id,
            current.snapshot_revision,
            "",
        )
        projection = _projection(proposal)
        del projection["fingerprint"]
        proposal = replace(
            proposal, fingerprint=_fingerprint("memory-promotion-proposal-v1", projection)
        )
        code = "eligible"
    request = {
        "memory": _projection(memory),
        "binding": _projection(binding),
        "current": _projection(current),
        "policy": _projection(policy),
        "assessment": _projection(assessment),
        "review": _projection(review),
        "nodes": _set_projection(nodes),
        "external_checks": _set_projection(external_checks),
        "context": _projection(context),
        "cut_index": _projection(cut_index),
        "schema_bytes": _projection(schema_bytes),
        "now": _projection(now),
    }
    fingerprint = _fingerprint(
        "memory-curation-decision-v1",
        {
            "request": request,
            "accepted_binding_digest": current.accepted_extraction_binding_digest,
            "closure": _projection(closure),
            "resolved_temporal": _projection(resolved),
            "interval_result": _projection(temporal),
            "code": code,
            "lineage_code": lineage_code,
            "temporal_code": temporal_code,
            "proposal_fingerprint": None if proposal is None else proposal.fingerprint,
            "qualified_for_runtime": False,
        },
    )
    return MemoryCurationResult(code, lineage_code, temporal_code, proposal, fingerprint)
