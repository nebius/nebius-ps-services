"""Pure accepted-ingestion correspondence, never model or memory authority."""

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
    Scope,
    _decimal,
    _schema,
    _sort_key,
    _validate_context,
    _validate_lineage_closure,
    _validate_ref,
    _wire,
)
from ai_support.wire_time import instant_key

_ERROR = "memory_admission_input"
_WIRE = 1024 * 1024
_AGGREGATE = 16 * _WIRE
_SHA = re.compile(r"[a-f0-9]{64}")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True, repr=False)
class MemoryRecord:
    definition: str
    body: bytes
    sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class ProducerInputBinding:
    tenant_id: str
    application_project_id: str
    producer_principal_id: str
    operation: str
    idempotency_key: str
    ingestion_id: str
    input_manifest_id: str
    input_digest: str
    submission_sha256: str
    manifest_sha256: str
    receipt_sha256: str
    origin: str
    origin_id: str
    origin_evidence_ref: str
    origin_evidence_sha256: str
    access_binding: MemoryRecord | None
    principal: str
    scope_binding: str
    audience: str
    permitted_scope_ids: tuple[str, ...]
    authorization_epoch: int
    recovery_generation: str
    evaluated_at: datetime
    expires_at: datetime
    state: str
    complete_inputs: bool


@dataclass(frozen=True, slots=True, repr=False)
class SummaryInput:
    revision_id: str
    ref: EvidenceRef


@dataclass(frozen=True, slots=True, repr=False)
class ExtractionJob:
    job_id: str
    ingestion_id: str
    authority_domain: str
    profile_digest: str
    model_binding_digest: str
    output_schema_digest: str
    prompt_digest: str
    input_digest: str
    payload_sha256: str
    payload_bytes: bytes
    measured_input_tokens: int
    tokenizer_digest: str
    measurement_evidence_ref: str
    measurement_evidence_sha256: str
    original_started_at: datetime
    original_deadline: datetime
    max_input_tokens: int
    max_output_tokens: int
    max_model_calls: int
    model_calls_consumed: int
    max_cost_microunits: int
    cost_consumed_microunits: int
    cost_held_microunits: int
    proposed_call_cost_microunits: int
    attempt_limit: int
    attempts_consumed: int
    dispatch_state: str
    tool_policy: str
    job_evidence_ref: str
    job_evidence_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class ExtractionBinding:
    submission: MemoryRecord
    manifest: MemoryRecord
    receipt: MemoryRecord
    producer: ProducerInputBinding
    job: ExtractionJob
    summaries: tuple[SummaryInput, ...]
    context: Context
    closure_digest: str
    closure_refs: tuple[EvidenceRef, ...]
    evaluated_at: datetime
    input_fingerprint: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class MemoryAdmissionResult:
    code: str
    lineage_code: str | None
    binding: ExtractionBinding | None
    fingerprint: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError(_ERROR)


def _owner(function, *args, **kwargs):
    """Translate only the accepted lineage owner's documented input error."""
    try:
        return function(*args, **kwargs)
    except ValueError as exc:
        if str(exc) != "Invalid evidence lineage input":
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


def _number(value: int, minimum: int = 0, maximum: int | None = None) -> None:
    _require(type(value) is int and value >= minimum)
    _require(maximum is None or value <= maximum)


def _utc(value: datetime) -> None:
    _require(type(value) is datetime and value.tzinfo is UTC and value.fold == 0)


def _tuple(value: tuple, limit: int) -> None:
    _require(type(value) is tuple and len(value) <= limit)


def _choice(value: str, choices: tuple[str, ...]) -> None:
    _require(type(value) is str and value in choices)


def _time_key(value: str) -> tuple[int, str]:
    try:
        return instant_key(value)
    except ValueError:
        raise ValueError(_ERROR) from None


def _now_key(value: datetime) -> tuple[int, str]:
    delta = value - _EPOCH
    return delta.days * 86400 + delta.seconds, str(value.microsecond).zfill(6).rstrip("0")


def _record(value: MemoryRecord, definition: str, schema: dict) -> dict:
    _require(type(value) is MemoryRecord and type(value.definition) is str)
    _require(value.definition == definition)
    _sha(value.sha256)
    _require(type(value.body) is bytes and 0 < len(value.body) <= _WIRE)
    parsed = _owner(_wire, value.body, definition, schema)
    if definition == "MemoryCandidateSubmission":
        for ref in parsed["evidence_references"]:
            _owner(EvidenceRef, **ref)
    elif definition == "MemoryInputManifest":
        _sha(parsed["input_digest"])
        _sha(parsed["selection_policy_digest"])
        _require(type(parsed["complete"]) is bool and parsed["complete"])
        for ref in parsed["dependencies"]:
            _owner(EvidenceRef, **ref)
    elif definition == "MemoryIngestionReceipt":
        _sha(parsed["input_digest"])
    elif definition == "MemoryAccessBinding":
        _time_key(parsed["expires_at"])
    return parsed


def _producer(value: ProducerInputBinding, schema: dict) -> dict | None:
    _require(type(value) is ProducerInputBinding)
    for name in (
        "tenant_id",
        "application_project_id",
        "producer_principal_id",
        "operation",
        "idempotency_key",
        "ingestion_id",
        "input_manifest_id",
        "origin_id",
        "origin_evidence_ref",
        "principal",
        "scope_binding",
        "audience",
        "recovery_generation",
    ):
        _id(getattr(value, name))
    for name in (
        "input_digest",
        "submission_sha256",
        "manifest_sha256",
        "receipt_sha256",
        "origin_evidence_sha256",
    ):
        _sha(getattr(value, name))
    _choice(value.origin, ("committed_event", "external_submission"))
    _choice(value.state, ("allowed", "denied", "unavailable"))
    _require(type(value.complete_inputs) is bool)
    _number(value.authorization_epoch)
    _utc(value.evaluated_at)
    _utc(value.expires_at)
    _tuple(value.permitted_scope_ids, 100)
    _require(bool(value.permitted_scope_ids))
    for item in value.permitted_scope_ids:
        _id(item)
    _require(len(set(value.permitted_scope_ids)) == len(value.permitted_scope_ids))
    if value.access_binding is not None:
        return _record(value.access_binding, "MemoryAccessBinding", schema)
    return None


def _job(value: ExtractionJob) -> None:
    _require(type(value) is ExtractionJob)
    for name in ("job_id", "ingestion_id", "measurement_evidence_ref", "job_evidence_ref"):
        _id(getattr(value, name))
    for name in (
        "profile_digest",
        "model_binding_digest",
        "output_schema_digest",
        "prompt_digest",
        "input_digest",
        "payload_sha256",
        "tokenizer_digest",
        "measurement_evidence_sha256",
        "job_evidence_sha256",
    ):
        _sha(getattr(value, name))
    _choice(value.authority_domain, ("memory",))
    _choice(value.tool_policy, ("no_tools",))
    _choice(value.dispatch_state, ("ready", "unresolved", "closed"))
    _require(type(value.payload_bytes) is bytes and len(value.payload_bytes) <= _WIRE)
    _utc(value.original_started_at)
    _utc(value.original_deadline)
    _require(
        timedelta(0)
        <= value.original_deadline - value.original_started_at
        <= timedelta(milliseconds=300000)
    )
    _number(value.measured_input_tokens, 0, 1_000_000)
    _number(value.max_input_tokens, 1, 1_000_000)
    _number(value.max_output_tokens, 1, 1_000_000)
    _number(value.max_model_calls, 1, 1000)
    _number(value.model_calls_consumed, 0, value.max_model_calls)
    _number(value.attempt_limit, 1, 1000)
    _number(value.attempts_consumed, 0, value.attempt_limit)
    _number(value.max_cost_microunits, 1)
    _number(value.cost_consumed_microunits, 0, value.max_cost_microunits)
    _number(value.cost_held_microunits, 0, value.max_cost_microunits)
    _number(value.proposed_call_cost_microunits, 1)


def _summaries(value: tuple[SummaryInput, ...]) -> None:
    _tuple(value, 100)
    identities = set()
    for summary in value:
        _require(type(summary) is SummaryInput)
        _id(summary.revision_id)
        _owner(_validate_ref, summary.ref)
        key = (summary.revision_id, *_sort_key(summary.ref)[:6])
        _require(key not in identities)
        identities.add(key)


def _base(submission, manifest, receipt, producer, job, summaries, context, schema_bytes, now):
    schema = _owner(_schema, schema_bytes)
    s = _record(submission, "MemoryCandidateSubmission", schema)
    m = _record(manifest, "MemoryInputManifest", schema)
    r = _record(receipt, "MemoryIngestionReceipt", schema)
    access = _producer(producer, schema)
    _job(job)
    _summaries(summaries)
    _owner(_validate_context, context)
    _require(type(context.scope) is Scope)
    _utc(now)
    wire_size = (
        len(submission.body) + len(manifest.body) + len(receipt.body) + len(job.payload_bytes)
    )
    if producer.access_binding is not None:
        wire_size += len(producer.access_binding.body)
    _require(wire_size <= _AGGREGATE)
    return s, m, r, access, wire_size


def _graph(nodes, checks, wire_size):
    _tuple(nodes, 4096)
    _tuple(checks, 4096)
    for node in nodes:
        _require(type(node) is LineageNode)
        _tuple(node.parents, 100)
    for check in checks:
        _require(type(check) is ExternalCheck)
        for raw in (check.request_bytes, check.decision_bytes):
            _require(type(raw) is bytes and 0 < len(raw) <= _WIRE)
            wire_size += len(raw)
            _require(wire_size <= _AGGREGATE)


def _projection(value):
    """Only validated immutable values reach this deterministic encoder."""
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
    if cls is ProducerInputBinding:
        result["permitted_scope_ids"] = sorted(value.permitted_scope_ids, key=lambda x: x.encode())
    elif cls is LineageNode:
        result["parents"] = _set_projection(value.parents)
    return result


def _set_projection(items):
    encoded = {canonical_json(_projection(item)) for item in items}
    return [json.loads(item) for item in sorted(encoded)]


def _summary_order(value: SummaryInput):
    return value.revision_id.encode("utf-8"), _sort_key(value.ref)


def _fingerprint(kind: str, value: dict) -> str:
    return hashlib.sha256(canonical_json({"version": 1, "kind": kind, "value": value})).hexdigest()


def _binding_digest(binding: ExtractionBinding) -> str:
    projected = _projection(binding)
    del projected["input_fingerprint"]
    projected["summaries"] = [
        _projection(item) for item in sorted(binding.summaries, key=_summary_order)
    ]
    return _fingerprint("memory-extraction-input-v1", projected)


def _detach(value):
    cls = type(value)
    if cls is tuple:
        return tuple(_detach(item) for item in value)
    if cls is bytes or cls is str or cls is int or cls is bool or cls is datetime or value is None:
        return value
    return cls(
        **{item.name: _detach(getattr(value, item.name)) for item in fields(value) if item.init}
    )


def _identity_code(submission, manifest, receipt, producer, job, summaries, context, now, parsed):
    s, m, r, access, _ = parsed
    scope = (context.scope.tenant_id, context.scope.application_project_id)
    if any((value["tenant_id"], value["application_project_id"]) != scope for value in (m, r)):
        return "scope_mismatch"
    if (producer.tenant_id, producer.application_project_id) != scope:
        return "scope_mismatch"
    if access is not None and (access["tenant_id"], access["application_project_id"]) != scope:
        return "scope_mismatch"
    pins = (
        (submission, producer.submission_sha256),
        (manifest, producer.manifest_sha256),
        (receipt, producer.receipt_sha256),
    )
    if any(
        record.sha256 != hashlib.sha256(record.body).hexdigest() or record.sha256 != pin
        for record, pin in pins
    ):
        return "binding_mismatch"
    if (
        producer.access_binding is not None
        and producer.access_binding.sha256
        != hashlib.sha256(producer.access_binding.body).hexdigest()
    ):
        return "binding_mismatch"
    if not (
        producer.ingestion_id == m["ingestion_id"] == r["ingestion_id"]
        and producer.input_manifest_id == m["manifest_id"] == r["input_manifest_id"]
        and producer.producer_principal_id == r["producer_principal_id"]
        and producer.input_digest == m["input_digest"] == r["input_digest"]
        and producer.principal == context.principal
        and producer.scope_binding == context.scope_binding
        and producer.audience == context.audience
        and producer.authorization_epoch == context.authorization_epoch
        and producer.recovery_generation == context.recovery_generation
        and producer.evaluated_at == now
        and context.domain == "memory"
        and context.purpose == "memory_extract"
    ):
        return "binding_mismatch"
    if producer.origin == "committed_event" and access is not None:
        return "binding_mismatch"
    if producer.origin == "external_submission" and (
        access is None
        or not (
            access["principal_id"] == producer.producer_principal_id
            and access["audience"] == producer.audience
            and access["authorization_epoch"] == producer.authorization_epoch
            and access["server_id"] == "support-memory-submit"
            and set(access["capabilities"]) == {"memory:submit"}
        )
    ):
        return "binding_mismatch"
    roots = tuple(EvidenceRef(**item) for item in m["dependencies"])
    if any(EvidenceRef(**item) not in roots for item in s["evidence_references"]):
        return "binding_mismatch"
    if r["processing_status"] not in ("queued", "extracting"):
        return "receipt_state"
    if producer.state == "denied":
        return "authority_denied"
    if producer.state == "unavailable":
        return "authority_unavailable"
    if now >= producer.expires_at or (
        access is not None and _now_key(now) >= _time_key(access["expires_at"])
    ):
        return "expired"
    requested = s["requested_scope_id"]
    if requested not in producer.permitted_scope_ids or (
        access is not None and requested not in access["scope_ids"]
    ):
        return "scope_denied"
    if not producer.complete_inputs:
        return "inputs_incomplete"
    previous = m["previous_summary_revision_ids"]
    if len(set(previous)) != len(previous) or len(summaries) != len(previous):
        return "summary_mismatch"
    for summary in summaries:
        if (
            summary.revision_id != summary.ref.revision_id
            or summary.ref.domain != "memory"
            or summary.ref not in roots
        ):
            return "summary_mismatch"
    if any(sum(item.revision_id == revision for item in summaries) != 1 for revision in previous):
        return "summary_mismatch"
    return None


def _job_code(job: ExtractionJob, producer: ProducerInputBinding, now: datetime) -> str | None:
    if hashlib.sha256(job.payload_bytes).hexdigest() != job.payload_sha256:
        return "payload_mismatch"
    if job.ingestion_id != producer.ingestion_id or job.input_digest != producer.input_digest:
        return "job_mismatch"
    if not job.original_started_at <= now < job.original_deadline:
        return "deadline"
    if job.measured_input_tokens > job.max_input_tokens:
        return "token_limit"
    if job.model_calls_consumed == job.max_model_calls:
        return "call_limit"
    if job.attempts_consumed == job.attempt_limit:
        return "attempt_limit"
    if (
        job.cost_consumed_microunits + job.cost_held_microunits + job.proposed_call_cost_microunits
        > job.max_cost_microunits
    ):
        return "cost_limit"
    if job.dispatch_state == "unresolved":
        return "dispatch_unresolved"
    if job.dispatch_state == "closed":
        return "job_closed"
    return None


def _bind_memory_extraction(
    submission: MemoryRecord,
    manifest: MemoryRecord,
    receipt: MemoryRecord,
    producer: ProducerInputBinding,
    job: ExtractionJob,
    summaries: tuple[SummaryInput, ...],
    nodes: tuple[LineageNode, ...],
    external_checks: tuple[ExternalCheck, ...],
    context: Context,
    *,
    schema_bytes: bytes,
    now: datetime,
) -> MemoryAdmissionResult:
    parsed = _base(
        submission, manifest, receipt, producer, job, summaries, context, schema_bytes, now
    )
    _graph(nodes, external_checks, parsed[4])
    roots = tuple(EvidenceRef(**item) for item in parsed[1]["dependencies"])
    closure = _owner(
        _validate_lineage_closure, roots, nodes, external_checks, context, schema_bytes=schema_bytes
    )
    code = _identity_code(
        submission, manifest, receipt, producer, job, summaries, context, now, parsed
    )
    lineage_code = None
    if code is None and closure.code != "complete":
        code, lineage_code = "lineage_denied", closure.code
    if code is None:
        code = _job_code(job, producer, now)
    binding = None
    if code is None:
        producer_copy = replace(
            _detach(producer),
            permitted_scope_ids=tuple(
                sorted(producer.permitted_scope_ids, key=lambda x: x.encode())
            ),
        )
        binding = ExtractionBinding(
            _detach(submission),
            _detach(manifest),
            _detach(receipt),
            producer_copy,
            _detach(job),
            tuple(_detach(item) for item in sorted(summaries, key=_summary_order)),
            _detach(context),
            closure.digest,
            _detach(closure.refs),
            now,
            "",
        )
        binding = replace(binding, input_fingerprint=_binding_digest(binding))
        code = "bound"
    request = {
        "submission": _projection(submission),
        "manifest": _projection(manifest),
        "receipt": _projection(receipt),
        "producer": _projection(producer),
        "job": _projection(job),
        "summaries": [_projection(item) for item in sorted(summaries, key=_summary_order)],
        "nodes": _set_projection(nodes),
        "external_checks": _set_projection(external_checks),
        "context": _projection(context),
        "schema_bytes": _projection(schema_bytes),
        "now": _projection(now),
    }
    fingerprint = _fingerprint(
        "memory-extraction-decision-v1",
        {
            "request": request,
            "code": code,
            "lineage_code": lineage_code,
            "binding_digest": None if binding is None else binding.input_fingerprint,
            "qualified_for_runtime": False,
        },
    )
    return MemoryAdmissionResult(code, lineage_code, binding, fingerprint)


def _validate_extraction_binding(
    binding: ExtractionBinding,
    *,
    expected_digest: str,
    schema_bytes: bytes,
) -> bool:
    _require(type(binding) is ExtractionBinding)
    _sha(expected_digest)
    _sha(binding.input_fingerprint)
    _sha(binding.closure_digest)
    _require(type(binding.qualified_for_runtime) is bool and binding.qualified_for_runtime is False)
    parsed = _base(
        binding.submission,
        binding.manifest,
        binding.receipt,
        binding.producer,
        binding.job,
        binding.summaries,
        binding.context,
        schema_bytes,
        binding.evaluated_at,
    )
    _tuple(binding.closure_refs, 4096)
    identities = set()
    for ref in binding.closure_refs:
        _owner(_validate_ref, ref)
        identity = _sort_key(ref)[:6]
        _require(identity not in identities)
        identities.add(identity)
    if binding.closure_refs != tuple(sorted(binding.closure_refs, key=_sort_key)):
        return False
    if binding.input_fingerprint != expected_digest or _binding_digest(binding) != expected_digest:
        return False
    if (
        _identity_code(
            binding.submission,
            binding.manifest,
            binding.receipt,
            binding.producer,
            binding.job,
            binding.summaries,
            binding.context,
            binding.evaluated_at,
            parsed,
        )
        is not None
    ):
        return False
    if _job_code(binding.job, binding.producer, binding.evaluated_at) is not None:
        return False
    roots = tuple(EvidenceRef(**item) for item in parsed[1]["dependencies"])
    if any(root not in binding.closure_refs for root in roots):
        return False
    for ref in binding.closure_refs:
        if (ref.tenant_id, ref.application_project_id) != (
            binding.context.scope.tenant_id,
            binding.context.scope.application_project_id,
        ):
            return False
        if ref.domain == "memory" and (
            ref.authorization_epoch != binding.context.authorization_epoch
            or ref.recovery_generation != binding.context.recovery_generation
        ):
            return False
    return True
