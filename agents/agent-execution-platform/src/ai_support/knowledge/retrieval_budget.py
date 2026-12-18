"""Check owner-supplied admission and reservation records before local ranking.

The API still owns live lookup, cumulative reservations and atomic settlement.
Neither well-formed records nor their digests authenticate a caller.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from ai_support.contracts import ContractRegistry, canonical_json, strict_json

from .retrieval_fusion import Budget, RetrievalFusionError, Scope, _digest, _integer, _require, _utc


def _record(registry: ContractRegistry, name: str, raw: bytes) -> dict:
    _require(type(raw) is bytes)
    try:
        value = strict_json(raw, max_bytes=65536, max_nodes=64)
        registry.validate(name, value)
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise RetrievalFusionError("retrieval_fusion_input") from None
    return value


def _time(value: str) -> datetime:
    # The schema permits finer precision. Never truncate a deadline or origin.
    _require(re.search(r"\.\d{7}", value) is None)
    try:
        instant = datetime.fromisoformat(value)
        _require(instant.tzinfo is not None)
        return instant.astimezone(UTC)
    except (ValueError, OverflowError):
        raise RetrievalFusionError("retrieval_fusion_input") from None


def budget_from_receipt(
    admission: bytes,
    receipt: bytes,
    *,
    scope: Scope,
    admission_digest: str,
    allocation_digest: str,
    scope_digest: str,
    tokenizer_digest: str,
    prior_tokens: int,
    prior_work_units: int,
    refill_used: bool,
    now: datetime,
) -> Budget:
    """Project a reserved allocation onto the private fusion budget.

    Pins and cumulative usage come from the same trusted owner and allocation.
    The two views of consumption overlap. Keep the higher observation in each
    dimension and refuse exhausted reservations, including on a retry.
    """
    _require(type(scope) is Scope and type(refill_used) is bool)
    _utc(now)
    for pin in (admission_digest, allocation_digest, scope_digest, tokenizer_digest):
        _digest(pin)
    _integer(prior_tokens, 0)
    _integer(prior_work_units, 0)
    registry = ContractRegistry()
    parent = _record(registry, "ContextAssemblyAdmission", admission)
    current = _record(registry, "RetrievalAllocationReceipt", receipt)
    _require(current["state"] == "reserved")
    allocation = current["allocation"]

    # Integral floats satisfy JSON Schema but collapse to integers under JCS.
    for row, names in (
        (parent, ("token_limit", "work_limit", "authorization_revision")),
        (allocation, ("max_tokens", "max_work_units", "attempt_ordinal")),
        (current, ("observed_tokens", "observed_work_units")),
    ):
        for field in names:
            _integer(row[field], 0)
    _require(
        sha256(canonical_json(parent)).hexdigest() == admission_digest
        and sha256(canonical_json(allocation)).hexdigest() == allocation_digest
        and parent["tenant_id"] == scope.tenant_id
        and parent["application_project_id"] == scope.application_project_id
        and parent["tokenizer_profile_digest"] == tokenizer_digest
        and allocation["assembly_id"] == parent["assembly_id"]
        and allocation["scope_digest"] == scope_digest
    )
    start = _time(parent["admitted_at"])
    deadline = _time(allocation["deadline_at"])
    end = _time(parent["deadline_at"])
    _require(start <= now < deadline <= end and end - start <= timedelta(seconds=3))

    tokens = max(prior_tokens, current["observed_tokens"])
    work = max(prior_work_units, current["observed_work_units"])
    _require(
        tokens < allocation["max_tokens"] <= parent["token_limit"]
        and work < allocation["max_work_units"] <= parent["work_limit"]
    )
    return Budget(
        assembly_id=parent["assembly_id"],
        allocation_id=allocation["allocation_id"],
        scope=scope,
        admission_digest=admission_digest,
        allocation_digest=allocation_digest,
        scope_digest=scope_digest,
        tokenizer_digest=tokenizer_digest,
        authorization_revision=parent["authorization_revision"],
        original_started_at=start,
        original_deadline=deadline,
        consumed_work_units=work,
        max_tokens=allocation["max_tokens"] - tokens,
        max_work_units=allocation["max_work_units"],
        attempt_ordinal=allocation["attempt_ordinal"],
        refill_used=refill_used,
    )
