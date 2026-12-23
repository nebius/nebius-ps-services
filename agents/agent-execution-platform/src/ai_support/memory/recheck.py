"""Recheck an exact extraction candidate against supplied current owner evidence."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import datetime

from ai_support.knowledge.lineage_closure import Context, EvidenceRef, ExternalCheck, LineageNode
from ai_support.memory.admission import (
    ExtractionBinding,
    ExtractionJob,
    ProducerInputBinding,
    _bind_memory_extraction,
    _fingerprint,
    _now_key,
    _time_key,
    _validate_extraction_binding,
)


@dataclass(frozen=True, slots=True, repr=False)
class ExtractionRecheck:
    code: str
    lineage_code: str | None
    fingerprint: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _decisions(
    checks: tuple[ExternalCheck, ...], reachable: frozenset[EvidenceRef]
) -> dict[str, dict]:
    # Both complete Lineage checks have already validated canonical wire bytes
    # and ruled out competing decisions for each reachable reference.
    selected = {}
    for check in set(checks):
        references = json.loads(check.request_bytes)["references"]
        if any(EvidenceRef(**ref) in reachable for ref in references):
            decision = json.loads(check.decision_bytes)
            selected[decision["request_digest"]] = decision
    return selected


def _foreign_code(
    binding: ExtractionBinding,
    original_checks: tuple[ExternalCheck, ...],
    current_checks: tuple[ExternalCheck, ...],
    now: datetime,
) -> str | None:
    reachable = frozenset(ref for ref in binding.closure_refs if ref.domain != "memory")
    previous = _decisions(original_checks, reachable)
    current = _decisions(current_checks, reachable)
    if previous.keys() != current.keys():
        return "lineage_changed"
    seen = {(item["issuer_id"], item["decision_id"]) for item in previous.values()}
    start, end = _now_key(binding.evaluated_at), _now_key(now)
    for key in sorted(current):
        old, new = previous[key], current[key]
        identity = new["issuer_id"], new["decision_id"]
        if identity in seen:
            return "external_reused"
        seen.add(identity)
        if _time_key(old["decided_at"]) > start or not start <= _time_key(new["decided_at"]) <= end:
            return "external_stale"
        if old["dependency_closure_digest"] != new["dependency_closure_digest"]:
            return "lineage_changed"
    return None


def _recheck_memory_extraction(
    binding: ExtractionBinding,
    *,
    expected_digest: str,
    producer: ProducerInputBinding,
    job: ExtractionJob,
    nodes: tuple[LineageNode, ...],
    original_checks: tuple[ExternalCheck, ...],
    external_checks: tuple[ExternalCheck, ...],
    context: Context,
    schema_bytes: bytes,
    now: datetime,
) -> ExtractionRecheck:
    """Compare two snapshots without returning a grant, payload or replacement binding."""
    historical = _validate_extraction_binding(
        binding, expected_digest=expected_digest, schema_bytes=schema_bytes
    )
    # Replay the original request against today's graph. This proves the edges
    # and manifests still match the pin even when the set of leaves is identical.
    replay = _bind_memory_extraction(
        binding.submission,
        binding.manifest,
        binding.receipt,
        binding.producer,
        binding.job,
        binding.summaries,
        nodes,
        original_checks,
        binding.context,
        schema_bytes=schema_bytes,
        now=binding.evaluated_at,
    )
    current = _bind_memory_extraction(
        binding.submission,
        binding.manifest,
        binding.receipt,
        producer,
        job,
        binding.summaries,
        nodes,
        external_checks,
        context,
        schema_bytes=schema_bytes,
        now=now,
    )

    def result(code: str, lineage_code: str | None = None) -> ExtractionRecheck:
        fingerprint = _fingerprint(
            "memory-extraction-recheck-v1",
            {
                "expected": expected_digest,
                "replay": replay.fingerprint,
                "current": current.fingerprint,
                "code": code,
                "lineage_code": lineage_code,
            },
        )
        return ExtractionRecheck(code, lineage_code, fingerprint)

    if not historical:
        return result("binding_changed")
    if now < binding.evaluated_at:
        return result("clock_regressed")
    if context.request_id == binding.context.request_id:
        return result("request_reused")
    if replace(context, request_id=binding.context.request_id) != binding.context:
        return result("context_changed")
    if current.binding is None:
        return result(current.code, current.lineage_code)
    if current.binding.producer != replace(binding.producer, evaluated_at=now):
        return result("producer_changed")
    if current.binding.job != binding.job:
        return result("job_changed")
    if replay.binding is None or replay.binding.input_fingerprint != expected_digest:
        return result("lineage_changed")
    return result(_foreign_code(binding, original_checks, external_checks, now) or "current")
