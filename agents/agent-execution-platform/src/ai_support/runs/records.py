"""Inert Run control records and closed canonical codecs, without owner or IO checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from ai_support.contracts import canonical_json, strict_json

_MAX_BYTES = 65536
_MAX_INTEGER = 9007199254740991
_AUTHORIZATION_REASONS = (
    "identity_expired",
    "permission_removed",
    "identity_suspended",
    "provider_changed",
    "recovery_required",
)
_REJECTION_REASONS = (
    "authority_denied",
    "authority_unavailable",
    "selection_stale",
    "reconciliation_incomplete",
    "capacity_unavailable",
    "binding_stale",
)
_EXPIRY_REASONS = ("command_deadline_expired", "identity_lease_expired")


@dataclass(frozen=True, slots=True, repr=False)
class RunLeaseTarget:
    schema_version: int
    task_id: str
    execution_epoch: int
    lease_id: str
    lease_revision: int
    expected_renewal_revision: int
    expected_lease_sha256: str

    def __repr__(self) -> str:
        return "RunLeaseTarget()"


@dataclass(frozen=True, slots=True, repr=False)
class RunFenceOriginal:
    schema_version: int
    tenant_id: str
    application_project_id: str
    run_id: str
    request_id: str
    expected_head_revision: int
    expected_cancellation_generation: int
    expected_authorization_revision: int | None
    kind: str
    authorization_reason: str | None
    lease_target: RunLeaseTarget | None
    cause_original_id: str | None
    cause_original_sha256: str | None

    def __repr__(self) -> str:
        return "RunFenceOriginal()"


@dataclass(frozen=True, slots=True, repr=False)
class RunLeaseRenewalOriginal:
    schema_version: int
    tenant_id: str
    application_project_id: str
    run_id: str
    request_id: str
    task_id: str
    execution_epoch: int
    expected_head_revision: int
    expected_renewal_revision: int
    expected_lease_sha256: str
    binding_sha256: str
    lease_id: str
    lease_revision: int
    controller_original_id: str
    controller_original_sha256: str
    controller_fence: int
    authority_original_id: str
    authority_original_sha256: str
    resource_generation: int
    renewed_expires_at: str
    reservation_original_ids: tuple[str, ...]
    budget_envelope_ids: tuple[str, ...]

    def __repr__(self) -> str:
        return "RunLeaseRenewalOriginal()"


@dataclass(frozen=True, slots=True, repr=False)
class RunResumeOutcomeOriginal:
    schema_version: int
    tenant_id: str
    application_project_id: str
    run_id: str
    request_id: str
    command_id: str
    expected_head_revision: int
    authorization_block_revision: int
    claim_input_sha256: str
    authority_reference_sha256: str
    observed_cancellation_generation: int
    outcome: str
    reason: str | None
    successor_task_id: str | None
    successor_epoch: int | None
    successor_epoch_original_sha256: str | None
    successor_lease_sha256: str | None
    checkpoint_original_id: str | None
    quiescence_original_id: str | None
    reconciliation_original_ids: tuple[str, ...]

    def __repr__(self) -> str:
        return "RunResumeOutcomeOriginal()"


_TARGET_FIELDS = (
    "schema_version",
    "task_id",
    "execution_epoch",
    "lease_id",
    "lease_revision",
    "expected_renewal_revision",
    "expected_lease_sha256",
)
_FENCE_FIELDS = (
    "schema_version",
    "tenant_id",
    "application_project_id",
    "run_id",
    "request_id",
    "expected_head_revision",
    "expected_cancellation_generation",
    "expected_authorization_revision",
    "kind",
    "authorization_reason",
    "lease_target",
    "cause_original_id",
    "cause_original_sha256",
)
_RENEWAL_FIELDS = (
    "schema_version",
    "tenant_id",
    "application_project_id",
    "run_id",
    "request_id",
    "task_id",
    "execution_epoch",
    "expected_head_revision",
    "expected_renewal_revision",
    "expected_lease_sha256",
    "binding_sha256",
    "lease_id",
    "lease_revision",
    "controller_original_id",
    "controller_original_sha256",
    "controller_fence",
    "authority_original_id",
    "authority_original_sha256",
    "resource_generation",
    "renewed_expires_at",
    "reservation_original_ids",
    "budget_envelope_ids",
)
_OUTCOME_FIELDS = (
    "schema_version",
    "tenant_id",
    "application_project_id",
    "run_id",
    "request_id",
    "command_id",
    "expected_head_revision",
    "authorization_block_revision",
    "claim_input_sha256",
    "authority_reference_sha256",
    "observed_cancellation_generation",
    "outcome",
    "reason",
    "successor_task_id",
    "successor_epoch",
    "successor_epoch_original_sha256",
    "successor_lease_sha256",
    "checkpoint_original_id",
    "quiescence_original_id",
    "reconciliation_original_ids",
)


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("run_owner_input")


def _integer(value: object, minimum: int = 1, maximum: int = _MAX_INTEGER) -> int:
    _require(type(value) is int)
    _require(minimum <= value <= maximum)
    return value


def _identifier(value: object, *, request: bool = False) -> str:
    _require(type(value) is str)
    _require(1 <= len(value) <= (128 if request else 512) and "\x00" not in value)
    encoded = value.encode("utf-8", errors="strict")
    if request:
        _require(len(encoded) <= 128)
    return value


def _digest(value: object) -> str:
    _require(type(value) is str)
    _require(len(value) == 64 and re.fullmatch(r"[a-f0-9]{64}", value) is not None)
    return value


def _utc(value: object) -> str:
    _require(type(value) is str)
    _require(
        len(value) == 27
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", value)
        is not None
    )
    datetime(
        int(value[:4]),
        int(value[5:7]),
        int(value[8:10]),
        int(value[11:13]),
        int(value[14:16]),
        int(value[17:19]),
        int(value[20:26]),
    )
    return value


def _ids(value: object, *, minimum: int = 0) -> tuple[str, ...]:
    _require(type(value) is tuple)
    _require(minimum <= len(value) <= 64)
    previous = None
    for item in value:
        _identifier(item)
        if previous is not None:
            _require(previous < item)
        previous = item
    return value


def _enum(value: object, choices: tuple[str, ...]) -> str:
    _require(type(value) is str)
    _require(value in choices)
    return value


def _target_projection(record: RunLeaseTarget) -> dict:
    _require(type(record) is RunLeaseTarget)
    return {
        "schema_version": _integer(record.schema_version, 1, 1),
        "task_id": _identifier(record.task_id),
        "execution_epoch": _integer(record.execution_epoch),
        "lease_id": _identifier(record.lease_id),
        "lease_revision": _integer(record.lease_revision),
        "expected_renewal_revision": _integer(record.expected_renewal_revision),
        "expected_lease_sha256": _digest(record.expected_lease_sha256),
    }


def _fence_projection(record: RunFenceOriginal) -> dict:
    data = {
        "schema_version": _integer(record.schema_version, 1, 1),
        "tenant_id": _identifier(record.tenant_id),
        "application_project_id": _identifier(record.application_project_id),
        "run_id": _identifier(record.run_id),
        "request_id": _identifier(record.request_id, request=True),
        "expected_head_revision": _integer(record.expected_head_revision),
        "expected_cancellation_generation": _integer(record.expected_cancellation_generation, 0),
        "expected_authorization_revision": None
        if record.expected_authorization_revision is None
        else _integer(record.expected_authorization_revision, 0),
        "kind": _enum(
            record.kind,
            (
                "lease_expired",
                "lease_lost",
                "controller_replaced",
                "authorization_block",
            ),
        ),
        "authorization_reason": None
        if record.authorization_reason is None
        else _enum(record.authorization_reason, _AUTHORIZATION_REASONS),
        "lease_target": None
        if record.lease_target is None
        else _target_projection(record.lease_target),
        "cause_original_id": None
        if record.cause_original_id is None
        else _identifier(record.cause_original_id),
        "cause_original_sha256": None
        if record.cause_original_sha256 is None
        else _digest(record.cause_original_sha256),
    }
    authorization = data["kind"] == "authorization_block"
    expired = data["kind"] == "lease_expired"
    _require((data["authorization_reason"] is not None) == authorization)
    _require((data["lease_target"] is None) == authorization)
    _require((data["cause_original_id"] is None) == expired)
    _require((data["cause_original_sha256"] is None) == expired)
    if authorization:
        _require(data["expected_authorization_revision"] is not None)
    return data


def _renewal_projection(record: RunLeaseRenewalOriginal) -> dict:
    return {
        "schema_version": _integer(record.schema_version, 1, 1),
        "tenant_id": _identifier(record.tenant_id),
        "application_project_id": _identifier(record.application_project_id),
        "run_id": _identifier(record.run_id),
        "request_id": _identifier(record.request_id, request=True),
        "task_id": _identifier(record.task_id),
        "execution_epoch": _integer(record.execution_epoch),
        "expected_head_revision": _integer(record.expected_head_revision),
        "expected_renewal_revision": _integer(record.expected_renewal_revision),
        "expected_lease_sha256": _digest(record.expected_lease_sha256),
        "binding_sha256": _digest(record.binding_sha256),
        "lease_id": _identifier(record.lease_id),
        "lease_revision": _integer(record.lease_revision),
        "controller_original_id": _identifier(record.controller_original_id),
        "controller_original_sha256": _digest(record.controller_original_sha256),
        "controller_fence": _integer(record.controller_fence),
        "authority_original_id": _identifier(record.authority_original_id),
        "authority_original_sha256": _digest(record.authority_original_sha256),
        "resource_generation": _integer(record.resource_generation),
        "renewed_expires_at": _utc(record.renewed_expires_at),
        "reservation_original_ids": _ids(record.reservation_original_ids, minimum=1),
        "budget_envelope_ids": _ids(record.budget_envelope_ids, minimum=1),
    }


def _outcome_projection(record: RunResumeOutcomeOriginal) -> dict:
    data = {
        "schema_version": _integer(record.schema_version, 1, 1),
        "tenant_id": _identifier(record.tenant_id),
        "application_project_id": _identifier(record.application_project_id),
        "run_id": _identifier(record.run_id),
        "request_id": _identifier(record.request_id, request=True),
        "command_id": _identifier(record.command_id),
        "expected_head_revision": _integer(record.expected_head_revision),
        "authorization_block_revision": _integer(record.authorization_block_revision, 0),
        "claim_input_sha256": _digest(record.claim_input_sha256),
        "authority_reference_sha256": _digest(record.authority_reference_sha256),
        "observed_cancellation_generation": _integer(record.observed_cancellation_generation, 0),
        "outcome": _enum(record.outcome, ("applied", "rejected", "expired", "canceled")),
        "reason": None
        if record.reason is None
        else _enum(record.reason, (*_REJECTION_REASONS, *_EXPIRY_REASONS, "cancellation_won")),
        "successor_task_id": None
        if record.successor_task_id is None
        else _identifier(record.successor_task_id),
        "successor_epoch": None
        if record.successor_epoch is None
        else _integer(record.successor_epoch),
        "successor_epoch_original_sha256": None
        if record.successor_epoch_original_sha256 is None
        else _digest(record.successor_epoch_original_sha256),
        "successor_lease_sha256": None
        if record.successor_lease_sha256 is None
        else _digest(record.successor_lease_sha256),
        "checkpoint_original_id": None
        if record.checkpoint_original_id is None
        else _identifier(record.checkpoint_original_id),
        "quiescence_original_id": None
        if record.quiescence_original_id is None
        else _identifier(record.quiescence_original_id),
        "reconciliation_original_ids": _ids(record.reconciliation_original_ids),
    }
    applied = data["outcome"] == "applied"
    if applied:
        _require(data["reason"] is None)
    elif data["outcome"] == "rejected":
        _require(data["reason"] in _REJECTION_REASONS)
    elif data["outcome"] == "expired":
        _require(data["reason"] in _EXPIRY_REASONS)
    else:
        _require(data["reason"] == "cancellation_won")
    for key in (
        "successor_task_id",
        "successor_epoch",
        "successor_epoch_original_sha256",
        "successor_lease_sha256",
        "checkpoint_original_id",
        "quiescence_original_id",
    ):
        _require((data[key] is not None) == applied)
    _require(bool(data["reconciliation_original_ids"]) == applied)
    return data


def _projection(record: object) -> dict:
    # Identity checks must not invoke an untrusted metaclass's equality or hash.
    if type(record) is RunLeaseTarget:
        return _target_projection(record)
    if type(record) is RunFenceOriginal:
        return _fence_projection(record)
    if type(record) is RunLeaseRenewalOriginal:
        return _renewal_projection(record)
    if type(record) is RunResumeOutcomeOriginal:
        return _outcome_projection(record)
    raise ValueError("run_owner_input")


def _closed(value: object, fields: tuple[str, ...]) -> dict:
    _require(type(value) is dict)
    _require(len(value) == len(fields))
    _require(all(type(key) is str for key in value))
    _require(set(value) == set(fields))
    return value


def _wire_ids(value: object) -> tuple:
    _require(type(value) is list)
    _require(len(value) <= 64)
    return tuple(value)


def _decode_run_control(
    kind: str,
    raw: bytes,
) -> RunLeaseTarget | RunFenceOriginal | RunLeaseRenewalOriginal | RunResumeOutcomeOriginal:
    """Decode supplied canonical data; authenticate no original or current state."""
    _require(type(kind) is str)
    _require(type(raw) is bytes)
    _require(
        kind
        in (
            "RunLeaseTarget",
            "RunFenceOriginal",
            "RunLeaseRenewalOriginal",
            "RunResumeOutcomeOriginal",
        )
    )
    _require(len(raw) <= _MAX_BYTES)
    try:
        data = strict_json(raw, max_bytes=_MAX_BYTES)
        _require(canonical_json(data) == raw)
        if kind == "RunLeaseTarget":
            record = RunLeaseTarget(**_closed(data, _TARGET_FIELDS))
        elif kind == "RunFenceOriginal":
            data = _closed(data, _FENCE_FIELDS)
            if data["lease_target"] is not None:
                data["lease_target"] = RunLeaseTarget(
                    **_closed(data["lease_target"], _TARGET_FIELDS)
                )
            record = RunFenceOriginal(**data)
        elif kind == "RunLeaseRenewalOriginal":
            data = _closed(data, _RENEWAL_FIELDS)
            data["reservation_original_ids"] = _wire_ids(data["reservation_original_ids"])
            data["budget_envelope_ids"] = _wire_ids(data["budget_envelope_ids"])
            record = RunLeaseRenewalOriginal(**data)
        else:
            data = _closed(data, _OUTCOME_FIELDS)
            data["reconciliation_original_ids"] = _wire_ids(data["reconciliation_original_ids"])
            record = RunResumeOutcomeOriginal(**data)
        _projection(record)
        return record
    except (ValueError, TypeError, RecursionError):
        raise ValueError("run_owner_input") from None


def _encode_run_control(
    record: RunLeaseTarget | RunFenceOriginal | RunLeaseRenewalOriginal | RunResumeOutcomeOriginal,
) -> bytes:
    """Revalidate inert native fields and encode only the fixed private projection."""
    try:
        raw = canonical_json(_projection(record))
        _require(len(raw) <= _MAX_BYTES)
        return raw
    except (ValueError, TypeError, AttributeError):
        raise ValueError("run_owner_input") from None
