"""Closed immutable qualification records; decoding confers no authority."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, NoReturn

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_configurations.policy import candidate_digest, source_pins

PROFILE = "project-model-anonymous-synthetic-responses-v1"
MAX_EXECUTION_SECONDS = 60
MAX_QUALIFICATION_BYTES = 256 * 1024
MAX_INTEGER = 2**53 - 1
BLOCKING_CODES = frozenset(
    "qualification_" + suffix
    for suffix in (
        "input_mismatch",
        "unavailable",
        "scope_denied",
        "authority_changed",
        "recovery_changed",
        "grant_unavailable",
        "reservation_unavailable",
        "deadline_exceeded",
        "transport_failed",
        "response_invalid",
        "usage_unknown",
        "budget_exceeded",
        "effects_observed",
        "cleanup_unresolved",
        "evidence_mismatch",
        "revoked",
    )
)


def execution_remaining(
    *, deadline: datetime, claimed_at: datetime, execution_seconds: int
) -> float:
    """Check captured dispatch bounds; this pure limit check is not send authority."""
    now = datetime.now(UTC)
    if (
        type(execution_seconds) is not int
        or not 1 <= execution_seconds <= MAX_EXECUTION_SECONDS
        or type(deadline) is not datetime
        or type(claimed_at) is not datetime
        or deadline.utcoffset() != timedelta(0)
        or claimed_at.utcoffset() != timedelta(0)
        or claimed_at > now
        or not claimed_at < deadline <= claimed_at + timedelta(seconds=execution_seconds)
    ):
        raise ValueError("Qualification execution deadline rejected")
    remaining = (deadline - now).total_seconds()
    if not 0 < remaining <= execution_seconds:
        raise ValueError("Qualification execution deadline expired or exceeds captured duration")
    return remaining


def _reject() -> NoReturn:
    raise ValueError("Model qualification rejected")


def _object(value: Any, fields: str) -> dict[str, Any]:
    if type(value) is not dict or set(value) != set(fields.split()):
        _reject()
    return value


def _text(value: Any) -> str:
    if type(value) is not str or not 1 <= len(value) <= 512:
        _reject()
    if any(char == "\x00" or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        _reject()
    return value


def _sha(value: Any) -> str:
    if type(value) is not str or re.fullmatch("[0-9a-f]{64}", value) is None:
        _reject()
    return value


def _integer(value: Any, minimum: int = 1) -> int:
    if type(value) is not int or not minimum <= value <= MAX_INTEGER:
        _reject()
    return value


def _time(value: Any) -> datetime:
    _text(value)
    if not value.endswith(("Z", "+00:00")):
        _reject()
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        _reject()
    return result


def _hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def _scalars(value: Any) -> None:
    """JSON Schema's integral-float equivalence is not revision identity."""
    if isinstance(value, dict):
        for key, item in value.items():
            _text(key)
            _scalars(item)
    elif isinstance(value, list):
        for item in value:
            _scalars(item)
    elif isinstance(value, str):
        _text(value)
    elif type(value) is int:
        _integer(value, 0)
    elif value is not None and type(value) is not bool:
        _reject()


@dataclass(frozen=True)
class ModelQualification:
    """Detached historical bytes, not an authorization token or runtime grant."""

    canonical_bytes: bytes
    digest: str

    @property
    def record(self) -> dict[str, Any]:
        return strict_json(self.canonical_bytes, max_bytes=MAX_QUALIFICATION_BYTES)


def decode_model_qualification(raw: bytes) -> ModelQualification:
    """Validate the single selected record format and every internal identity join."""
    if type(raw) is not bytes or not raw or len(raw) > MAX_QUALIFICATION_BYTES:
        _reject()
    q = _object(
        strict_json(raw, max_bytes=MAX_QUALIFICATION_BYTES),
        "schema_version qualification_profile qualification_id operation_id deployment_id "
        "environment_id project_revision connection_revision selected base grant grant_sha256 "
        "fixture_manifest_sha256 target_scope_id reservation completion authority "
        "executor_transcript_sha256 independent_observations_sha256 verification_rule_profile "
        "verifier_implementation_sha256 status blocking_codes admitted_at started_at completed_at "
        "valid_until cleanup_status",
    )
    _scalars(q)
    if canonical_json(q) != raw or type(q["schema_version"]) is not int or q["schema_version"] != 1:
        _reject()
    if q["qualification_profile"] != PROFILE or q["verification_rule_profile"] != PROFILE:
        _reject()
    for name in (
        "qualification_id",
        "operation_id",
        "deployment_id",
        "environment_id",
        "target_scope_id",
    ):
        _text(q[name])
    for name in (
        "grant_sha256",
        "fixture_manifest_sha256",
        "executor_transcript_sha256",
        "independent_observations_sha256",
        "verifier_implementation_sha256",
    ):
        _sha(q[name])
    registry = ContractRegistry()
    p = _object(
        q["project_revision"],
        "tenant_id application_project_id environment_id "
        "configuration_id revision settings candidate_digest source_pins connection_id "
        "connection_revision requires_credentials_manage",
    )
    c = _object(
        q["connection_revision"],
        "tenant_id application_project_id connection_id revision "
        "settings candidate_digest credential_connection_id",
    )
    for record, definition in (
        (p["settings"], "ProjectModelSettings"),
        (p["source_pins"], "ProjectModelDraftSourcePins"),
        (c["settings"], "ModelConnectionSettings"),
    ):
        registry.validate(definition, record)
    if p["settings"]["deadline_seconds"] > MAX_EXECUTION_SECONDS:
        _reject()
    for name in ("revision", "connection_revision"):
        _integer(p[name])
    for name in (
        "tenant_id",
        "application_project_id",
        "environment_id",
        "configuration_id",
        "connection_id",
    ):
        _text(p[name])
    for name in (
        "tenant_id",
        "application_project_id",
        "connection_id",
        "credential_connection_id",
    ):
        _text(c[name])
    _integer(c["revision"])
    if type(p["requires_credentials_manage"]) is not bool:
        _reject()
    if (
        p["tenant_id"],
        p["application_project_id"],
        p["connection_id"],
        p["connection_revision"],
    ) != (c["tenant_id"], c["application_project_id"], c["connection_id"], c["revision"]):
        _reject()
    if (
        p["environment_id"] != q["environment_id"]
        or c["settings"]["environment_id"] != p["environment_id"]
        or c["settings"]["provider_profile_id"] != p["settings"]["provider_profile_id"]
        or c["settings"]["provider_metadata"]["kind"] != "self_hosted"
        or p["settings"]["connection_id"] != p["connection_id"]
        or p["source_pins"]["connection_revision"] != c["revision"]
        or p["settings"]["connection_grant_id"] is not None
        or c["candidate_digest"] != _hash(c["settings"])
    ):
        _reject()
    expected = candidate_digest(
        tenant=p["tenant_id"],
        project=p["application_project_id"],
        environment=p["environment_id"],
        settings=p["settings"],
        pins=p["source_pins"],
    )
    if p["candidate_digest"] != expected:
        _reject()
    selected = _object(
        q["selected"],
        "model_profile_digest provider_binding_digest "
        "authentication_profile_id authentication_profile_digest auth_profile credential_generation "
        "connection_grant_id connection_grant_revision wire_contract_id wire_contract_digest "
        "execution_policy_sha256 request_schema_sha256 event_schema_sha256 client_tool_manifest_sha256 "
        "runtime_digest runtime_lock_sha256",
    )
    for name, value in selected.items():
        if name.endswith(("_digest", "_sha256")):
            _sha(value)
    _text(selected["authentication_profile_id"])
    _text(selected["wire_contract_id"])
    if selected["auth_profile"] != "none" or any(
        selected[name] is not None
        for name in ("credential_generation", "connection_grant_id", "connection_grant_revision")
    ):
        _reject()
    base = _object(
        q["base"],
        "desired_revision profile_sha256 release_manifest_digest "
        "schema_sha256 import_receipt_sha256",
    )
    registry.validate("DesiredConfigurationRevision", base["desired_revision"])
    for name in (
        "profile_sha256",
        "release_manifest_digest",
        "schema_sha256",
        "import_receipt_sha256",
    ):
        _sha(base[name])
    pins = source_pins(
        {
            "approval_policy_sha256": p["source_pins"]["approval_policy_sha256"],
            "deployment_profile_sha256": base["profile_sha256"],
        },
        tenant=p["tenant_id"],
        project=p["application_project_id"],
        environment=p["environment_id"],
        settings=p["settings"],
        connection=(c["revision"], c["settings"], c["credential_connection_id"]),
        binding_digest=selected["provider_binding_digest"],
    )
    if pins != p["source_pins"]:
        _reject()
    grant = q["grant"]
    registry.validate("ConfigurationVerificationGrant", grant)
    desired = base["desired_revision"]
    if (
        q["grant_sha256"] != _hash(grant)
        or grant["deployment_id"] != q["deployment_id"]
        or grant["environment_id"] != q["environment_id"]
        or desired["environment_id"] != q["environment_id"]
        or grant["configuration_digest"] != desired["configuration_digest"]
        or grant["desired_generation"] != desired["generation"]
        or grant["release_manifest_digest"] != base["release_manifest_digest"]
        or p["tenant_id"] not in grant["allowed_tenant_ids"]
        or q["target_scope_id"] not in grant["allowed_target_scope_ids"]
    ):
        _reject()
    reservation = _object(
        q["reservation"],
        "deployment_id environment_id verification_id "
        "grant_sha256 reservation_id reservation_revision request_sha256",
    )
    _integer(reservation["reservation_revision"])
    _sha(reservation["request_sha256"])
    for name in ("deployment_id", "environment_id", "verification_id"):
        if reservation[name] != grant[name]:
            _reject()
    if (
        reservation["grant_sha256"] != q["grant_sha256"]
        or reservation["reservation_id"] != grant["budget"]["reservation_id"]
    ):
        _reject()
    completion = _object(
        q["completion"],
        "verification_id grant_sha256 reservation_id "
        "terminal_revision evidence_artifact_id evidence_sha256 transcript_sha256 status "
        "cleanup_status completed_at receipt_sha256",
    )
    for name in ("verification_id", "grant_sha256", "reservation_id"):
        if completion[name] != reservation[name]:
            _reject()
    _integer(completion["terminal_revision"])
    _text(completion["evidence_artifact_id"])
    for name in ("evidence_sha256", "transcript_sha256", "receipt_sha256"):
        _sha(completion[name])
    if completion["receipt_sha256"] != _hash(
        {k: v for k, v in completion.items() if k != "receipt_sha256"}
    ):
        _reject()
    if (
        completion["transcript_sha256"] != q["executor_transcript_sha256"]
        or completion["completed_at"] != q["completed_at"]
        or completion["status"] != q["status"]
        or completion["cleanup_status"] != "quiescent"
        or q["cleanup_status"] != "quiescent"
    ):
        _reject()
    expected_id = "pmq:" + _hash(
        {
            "profile": PROFILE,
            "operation_id": q["operation_id"],
            "completion_receipt_sha256": completion["receipt_sha256"],
        }
    )
    if q["qualification_id"] != expected_id:
        _reject()
    authority = _object(
        q["authority"],
        "principal_id principal_revision tenant_revision "
        "project_revision authentication_provider_id authentication_provider_revision recovery_generation",
    )
    for name in (
        "principal_revision",
        "tenant_revision",
        "project_revision",
        "authentication_provider_revision",
    ):
        _integer(authority[name], 0)
    _text(authority["principal_id"])
    _text(authority["authentication_provider_id"])
    _text(authority["recovery_generation"])
    if authority["recovery_generation"] != grant["recovery_generation"]:
        _reject()
    codes = q["blocking_codes"]
    if (
        type(codes) is not list
        or len(codes) > 16
        or any(v not in BLOCKING_CODES for v in codes)
        or codes != sorted(set(codes))
        or q["status"] not in ("succeeded", "failed", "blocked")
        or (q["status"] == "succeeded") != (not codes)
    ):
        _reject()
    expiry = min((grant["expires_at"], grant["budget"]["deadline"]), key=_time)
    if q["valid_until"] != expiry:
        _reject()
    if not (
        _time(q["admitted_at"])
        <= _time(q["started_at"])
        <= _time(q["completed_at"])
        < _time(expiry)
    ):
        _reject()
    return ModelQualification(raw, hashlib.sha256(raw).hexdigest())
