"""Interpret a trusted Memory inbox lookup without admitting work or issuing a receipt."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime

from ai_support.contracts import canonical_json
from ai_support.knowledge.lineage_closure import Context, _schema, _validate_context
from ai_support.memory.admission import (
    _WIRE,
    MemoryRecord,
    _choice,
    _detach,
    _fingerprint,
    _id,
    _now_key,
    _number,
    _owner,
    _projection,
    _record,
    _require,
    _sha,
    _time_key,
    _utc,
)

_OPERATION = "submit_memory_candidate"
_TARGET = "/internal/v1/memory/candidates"
_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}")
_STATUS_ID = re.compile(r"[A-Za-z0-9_-]{1,512}")


@dataclass(frozen=True, slots=True, repr=False)
class SubmissionKey:
    tenant_id: str
    application_project_id: str
    producer_principal_id: str
    operation: str
    target: str
    key: str


@dataclass(frozen=True, slots=True, repr=False)
class SubmissionRequest:
    key: SubmissionKey
    body: bytes
    request_digest: str


@dataclass(frozen=True, slots=True, repr=False)
class SavedResponse:
    key: SubmissionKey
    request_digest: str
    receipt: MemoryRecord
    expires_at: datetime
    retry_after_seconds: int


@dataclass(frozen=True, slots=True, repr=False)
class ReceiptLookup:
    """Exact server-owned result under the admission lock and current receipt policy."""

    key: SubmissionKey
    context: Context
    observed_at: datetime
    state: str
    receipt_allowed: bool
    response: SavedResponse | None
    # Supplied independently by the trusted admission owner, never by the tool.
    expected_response_digest: str | None


@dataclass(frozen=True, slots=True, repr=False)
class IngestionLookup:
    """Current receipt-owner observation, independent of the automatic retry window."""

    context: Context
    observed_at: datetime
    ingestion_id: str
    receipt_allowed: bool
    original: MemoryRecord | None
    expected_original_digest: str | None
    current: MemoryRecord | None
    expected_current_digest: str | None


@dataclass(frozen=True, slots=True, repr=False)
class SubmissionDecision:
    code: str
    receipt: MemoryRecord | None = None
    location: str | None = None
    expires_at: datetime | None = None
    retry_after_seconds: int | None = None
    qualified_for_runtime: bool = field(default=False, init=False)


def _key(value: SubmissionKey) -> None:
    _require(type(value) is SubmissionKey)
    for ident in (value.tenant_id, value.application_project_id, value.producer_principal_id):
        _id(ident)
    _choice(value.operation, (_OPERATION,))
    _choice(value.target, (_TARGET,))
    _require(type(value.key) is str and _KEY.fullmatch(value.key) is not None)


def _digest(candidate: dict) -> str:
    # Same HTTP request projection as Domain.lookup_admission. Memory owns the
    # additional project key, its own ledger and its separate producer digest.
    request = {"operation": _OPERATION, "target": _TARGET, "body": candidate}
    return hashlib.sha256(canonical_json(request)).hexdigest()


def _submission_request(
    tool: MemoryRecord,
    *,
    tenant_id: str,
    application_project_id: str,
    producer_principal_id: str,
    schema_bytes: bytes,
) -> SubmissionRequest:
    schema = _owner(_schema, schema_bytes)
    parsed = _record(tool, "MemorySubmissionToolInput", schema)
    _require(hashlib.sha256(tool.body).hexdigest() == tool.sha256)
    key = SubmissionKey(
        tenant_id,
        application_project_id,
        producer_principal_id,
        _OPERATION,
        _TARGET,
        parsed["idempotency_key"],
    )
    _key(key)
    candidate = parsed["candidate"]
    return SubmissionRequest(key, canonical_json(candidate), _digest(candidate))


def _contributor_grant(
    access: MemoryRecord,
    expected_access_digest: str,
    context: Context,
    purpose: str,
    schema: dict,
    now: datetime,
) -> dict | None:
    _sha(expected_access_digest)
    grant = _record(access, "MemoryAccessBinding", schema)
    if (
        access.sha256 == expected_access_digest == hashlib.sha256(access.body).hexdigest()
        and grant["server_id"] == "support-memory-submit"
        and grant["capabilities"] == ["memory:submit"]
        and grant["tenant_id"] == context.scope.tenant_id
        and grant["application_project_id"] == context.scope.application_project_id
        and grant["principal_id"] == context.principal
        and grant["audience"] == context.audience
        and grant["authorization_epoch"] == context.authorization_epoch
        and context.domain == "memory"
        and context.purpose == purpose
        and _now_key(now) < _time_key(grant["expires_at"])
    ):
        return grant
    return None


def _initial_receipt(
    receipt: MemoryRecord,
    schema: dict,
    now: datetime,
    tenant_id: str,
    project_id: str,
    producer_id: str,
) -> dict | None:
    data = _record(receipt, "MemoryIngestionReceipt", schema)
    if (
        receipt.sha256 == hashlib.sha256(receipt.body).hexdigest()
        and data["tenant_id"] == tenant_id
        and data["application_project_id"] == project_id
        and data["producer_principal_id"] == producer_id
        and _STATUS_ID.fullmatch(data["ingestion_id"]) is not None
        and data["processing_status"] == "queued"
        and not data["memory_revision_ids"]
        and _time_key(data["received_at"]) <= _time_key(data["updated_at"]) <= _now_key(now)
    ):
        return data
    return None


def _response_digest(response: SavedResponse) -> str:
    return _fingerprint("memory-submission-response-v1", _projection(response))


def _replay(
    request: SubmissionRequest,
    response: SavedResponse,
    expected_digest: str,
    schema: dict,
    now: datetime,
) -> SubmissionDecision:
    _require(type(response) is SavedResponse)
    _key(response.key)
    _sha(expected_digest)
    _sha(response.request_digest)
    _utc(response.expires_at)
    _number(response.retry_after_seconds)
    key = request.key
    data = _initial_receipt(
        response.receipt,
        schema,
        now,
        key.tenant_id,
        key.application_project_id,
        key.producer_principal_id,
    )
    if (
        data is None
        or response.key != key
        or _response_digest(response) != expected_digest
        or _time_key(data["updated_at"]) >= _now_key(response.expires_at)
    ):
        return SubmissionDecision("unresolved")
    if request.request_digest != response.request_digest:
        return SubmissionDecision("conflict")
    location = "/internal/v1/memory/ingestions/" + data["ingestion_id"]
    if response.expires_at <= now:
        return SubmissionDecision("expired", location=location)
    return SubmissionDecision(
        "replay",
        _detach(response.receipt),
        location,
        response.expires_at,
        response.retry_after_seconds,
    )


def _resolve_submission(
    request: SubmissionRequest,
    lookup: ReceiptLookup,
    *,
    access: MemoryRecord,
    expected_access_digest: str,
    context: Context,
    schema_bytes: bytes,
    now: datetime,
) -> SubmissionDecision:
    """Resolve prior receipt rights before considering a new target or its evidence."""
    _utc(now)
    _owner(_validate_context, context)
    _require(type(request) is SubmissionRequest and type(lookup) is ReceiptLookup)
    key = request.key
    _key(key)
    _key(lookup.key)
    _sha(request.request_digest)
    _owner(_validate_context, lookup.context)
    _utc(lookup.observed_at)
    _choice(lookup.state, ("absent", "committed", "purged", "unresolved"))
    _require(type(lookup.receipt_allowed) is bool)
    schema = _owner(_schema, schema_bytes)
    grant = _contributor_grant(access, expected_access_digest, context, key.operation, schema, now)
    if (
        grant is None
        or context.scope.tenant_id != key.tenant_id
        or context.scope.application_project_id != key.application_project_id
        or context.principal != key.producer_principal_id
    ):
        return SubmissionDecision("access_denied")
    _require(type(request.body) is bytes and len(request.body) <= _WIRE)
    original = MemoryRecord(
        "MemoryCandidateSubmission", request.body, hashlib.sha256(request.body).hexdigest()
    )
    candidate = _record(original, "MemoryCandidateSubmission", schema)
    if (
        _digest(candidate) != request.request_digest
        or lookup.key != key
        or lookup.observed_at != now
        or lookup.context != context
    ):
        return SubmissionDecision("unresolved")
    if lookup.state == "committed":
        if not lookup.receipt_allowed:
            return SubmissionDecision("receipt_denied")
        if lookup.response is None or lookup.expected_response_digest is None:
            return SubmissionDecision("unresolved")
        return _replay(request, lookup.response, lookup.expected_response_digest, schema, now)
    if (
        lookup.state != "absent"
        or lookup.response is not None
        or lookup.expected_response_digest is not None
    ):
        return SubmissionDecision("unresolved")
    if candidate["requested_scope_id"] not in grant["scope_ids"] or any(
        ref["tenant_id"] != key.tenant_id
        or ref["application_project_id"] != key.application_project_id
        for ref in candidate["evidence_references"]
    ):
        return SubmissionDecision("submission_denied")
    return SubmissionDecision("needs_admission")


def _ingestion_status(
    tool: MemoryRecord,
    lookup: IngestionLookup,
    *,
    access: MemoryRecord,
    expected_access_digest: str,
    context: Context,
    schema_bytes: bytes,
    now: datetime,
) -> SubmissionDecision:
    """Interpret authorized polling without exposing evidence or renewing admission."""
    _utc(now)
    _owner(_validate_context, context)
    _require(type(lookup) is IngestionLookup)
    _owner(_validate_context, lookup.context)
    _utc(lookup.observed_at)
    _id(lookup.ingestion_id)
    _require(type(lookup.receipt_allowed) is bool)
    schema = _owner(_schema, schema_bytes)
    grant = _contributor_grant(
        access, expected_access_digest, context, "get_ingestion_status", schema, now
    )
    if grant is None:
        return SubmissionDecision("access_denied")
    request = _record(tool, "MemoryResourceRequest", schema)
    _require(tool.sha256 == hashlib.sha256(tool.body).hexdigest())
    _require(_STATUS_ID.fullmatch(request["id"]) is not None)
    if (
        lookup.context != context
        or lookup.observed_at != now
        or lookup.ingestion_id != request["id"]
    ):
        return SubmissionDecision("unresolved")
    if not lookup.receipt_allowed:
        return SubmissionDecision("receipt_denied")
    if (
        lookup.original is None
        or lookup.current is None
        or lookup.expected_original_digest is None
        or lookup.expected_current_digest is None
    ):
        return SubmissionDecision("unresolved")
    _sha(lookup.expected_original_digest)
    _sha(lookup.expected_current_digest)
    original = _initial_receipt(
        lookup.original,
        schema,
        now,
        context.scope.tenant_id,
        context.scope.application_project_id,
        context.principal,
    )
    current = _record(lookup.current, "MemoryIngestionReceipt", schema)
    fixed = (
        "ingestion_id",
        "tenant_id",
        "application_project_id",
        "producer_principal_id",
        "input_manifest_id",
        "input_digest",
        "received_at",
    )
    if (
        original is None
        or lookup.original.sha256 != lookup.expected_original_digest
        or lookup.current.sha256 != lookup.expected_current_digest
        or lookup.current.sha256 != hashlib.sha256(lookup.current.body).hexdigest()
        or original["ingestion_id"] != request["id"]
        or any(current[name] != original[name] for name in fixed)
        or not _time_key(original["updated_at"])
        <= _time_key(current["updated_at"])
        <= _now_key(now)
        or (
            current["processing_status"] == "completed"
            and "pending" in current["readiness"].values()
        )
    ):
        return SubmissionDecision("unresolved")
    return SubmissionDecision("status", _detach(lookup.current))
