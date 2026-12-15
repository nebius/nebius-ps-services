"""Pure cleanup evidence joins; never cleanup, authority, or reservation release."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta, timezone
from threading import Event

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable

from ai_support.contracts import canonical_json, strict_json

_UINT = 9_007_199_254_740_991
_SCHEMA_SIZE = 1_493_392
_SCHEMA_SHA = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:[Zz]|\+00:00)\Z", re.ASCII
)
_KINDS = (
    "service_account",
    "group",
    "membership",
    "access_permit",
    "authorized_key",
    "role",
    "role_binding",
)
_ROLES = (
    "admission",
    "authority",
    "provider_profile",
    "creation",
    "ownership",
    "removal",
    "work",
    "service_receipt",
)
_OPERATIONS = ("read_original_receipts", "stop_owned_work", "remove_owned_grants")
_REASONS = (
    "scope_mismatch",
    "original_digest_mismatch",
    "recovery_mismatch",
    "effect_identity_conflict",
    "authority_denied",
    "authority_unavailable",
    "authority_expired",
    "authority_scope_mismatch",
    "protected_freeze",
    "admission_not_closed",
    "roster_mismatch",
    "roster_lineage_mismatch",
    "provisioning_incomplete",
    "provider_profile_unavailable",
    "provider_profile_unsupported",
    "resource_id_collision",
    "grant_set_mismatch",
    "creation_unproven",
    "preexisting_grant",
    "ownership_changed",
    "ownership_unknown",
    "observation_expired",
    "removal_pending",
    "removal_unknown",
    "removal_conflict",
    "work_set_mismatch",
    "work_identity_mismatch",
    "work_running",
    "work_unknown",
    "descendants_unproven",
    "remote_outcome_unknown",
    "service_receipt_pending",
    "service_receipt_unknown",
    "service_receipt_conflict",
    "lease_claim_unproven",
)
_PENDING = {"removal_pending", "work_running", "service_receipt_pending"}


@dataclass(frozen=True, slots=True, repr=False)
class OwnerReceiptPin:
    role: str
    owner_id: str
    issuer_principal_id: str
    record_id: str
    record_revision: int
    record_sha256: str
    authentication_receipt_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class TrustedCleanupRead:
    evaluation_id: str
    tenant_id: str
    application_project_id: str
    cleanup_id: str
    current_recovery_generation: str
    transaction_id: str
    observed_at: datetime
    valid_until: datetime
    original_lease_sha256: str
    cleanup_intent_sha256: str
    service_intent_sha256: str
    pins: tuple[OwnerReceiptPin, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CleanupAuthorityRecord:
    evidence_pin: OwnerReceiptPin
    cleanup_id: str
    service_owner_id: str
    action_id: str
    service_intent_sha256: str
    request_digest: str
    cleanup_plan_digest: str
    authorization_decision_id: str
    policy_digest: str
    audience_id: str
    reservation_id: str
    recovery_generation: str
    status: str
    valid_after: datetime
    expires_at: datetime
    operations: tuple[str, ...]
    tenant_fence: str
    installation_fence: str
    security_fence: str
    outbound_fence: str
    recovery_fence: str


@dataclass(frozen=True, slots=True, repr=False)
class ReservationPin:
    kind: str
    owner_id: str
    reservation_id: str
    admission_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class OwnedWorkEntry:
    owned_remote_work_id: str
    admission_sequence: int
    relationship: str
    parent_work_id: str | None
    owning_lease_id: str
    binding_json: bytes
    manifest_id: str
    manifest_digest: str
    executor_identity_id: str
    admitted_operation_id: str
    attempt_id: str
    admission_receipt_sha256: str
    controller_id: str
    observer_principal_id: str
    controller_profile_sha256: str
    execution_kind: str
    provider: str | None
    containment_id: str
    immutable_generation: str
    resource_owner_id: str
    reservations: tuple[ReservationPin, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CreationAttempt:
    attempt_id: str
    admission_sequence: int
    creation_action_id: str
    request_digest: str
    effect_receipt_json: bytes | None
    provider: str
    outcome: str
    resource_ids: tuple[str, ...]
    original_observation_sha256: str
    reservations: tuple[ReservationPin, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CleanupAdmissionSnapshot:
    evidence_pin: OwnerReceiptPin
    cleanup_id: str
    root_lease_id: str
    lease_sha256: str
    root_binding_sha256: str
    manifest_id: str
    manifest_digest: str
    executor_identity_id: str
    root_revocation_generation: int
    recovery_generation: str
    admission_revision: int
    fence_id: str
    fence_sha256: str
    fenced_at: datetime
    ordinary_admission: str
    child_admission: str
    provisioning_admission: str
    jobs: tuple[OwnedWorkEntry, ...]
    creation_attempts: tuple[CreationAttempt, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CleanupProviderProfile:
    evidence_pin: OwnerReceiptPin
    provider: str
    profile_id: str
    profile_sha256: str
    qualification_receipt_sha256: str
    status: str
    supported_resource_kinds: tuple[str, ...]
    identity_mode: str
    observed_at: datetime
    valid_until: datetime


@dataclass(frozen=True, slots=True, repr=False)
class GrantCreationObservation:
    evidence_pin: OwnerReceiptPin
    grant_sha256: str
    lease_sha256: str
    root_binding_sha256: str
    manifest_digest: str
    executor_identity_id: str
    attempt_id: str
    creation_action_id: str
    creation_request_digest: str
    creation_effect_id: str
    creation_effect_receipt_sha256: str
    provider: str
    provider_profile_sha256: str
    resource_id: str
    resource_kind: str
    principal_id: str
    group_id: str | None
    provider_receipt_id: str
    provider_receipt_sha256: str
    ownership_digest: str
    incarnation_id: str | None
    origin: str
    initial_cleanup_plan_digest: str
    initial_removal_authorization_sha256: str | None


@dataclass(frozen=True, slots=True, repr=False)
class GrantOwnershipObservation:
    evidence_pin: OwnerReceiptPin
    grant_sha256: str
    creation_record_sha256: str
    provider: str
    provider_profile_sha256: str
    resource_id: str
    checked_incarnation_id: str | None
    observed_ownership_digest: str | None
    state: str
    provider_observation_sha256: str
    observed_at: datetime
    valid_until: datetime


@dataclass(frozen=True, slots=True, repr=False)
class GrantRemovalObservation:
    evidence_pin: OwnerReceiptPin
    grant_sha256: str
    creation_record_sha256: str
    cleanup_id: str
    service_owner_id: str
    cleanup_action_id: str
    cleanup_request_digest: str
    provider: str
    provider_profile_sha256: str
    resource_id: str
    incarnation_id: str
    removal_receipt_id: str
    removal_receipt_sha256: str
    state: str
    absence_observation_sha256: str | None
    observed_at: datetime
    valid_until: datetime


@dataclass(frozen=True, slots=True, repr=False)
class GrantEvidence:
    resource_id: str
    creation: GrantCreationObservation | None
    ownership: GrantOwnershipObservation | None
    removal: GrantRemovalObservation | None


@dataclass(frozen=True, slots=True, repr=False)
class WorkObservation:
    evidence_pin: OwnerReceiptPin
    owned_remote_work_id: str
    entry_sha256: str
    admission_receipt_sha256: str
    admitted_operation_id: str
    attempt_id: str
    controller_id: str
    controller_profile_sha256: str
    containment_id: str
    immutable_generation: str
    state: str
    descendants: str
    execution_proof_sha256: str | None
    descendant_proof_sha256: str | None
    stop_receipt_sha256: str | None
    remote_outcome: str
    reconciliation_receipt_sha256: str | None
    observed_at: datetime
    valid_until: datetime


@dataclass(frozen=True, slots=True, repr=False)
class CleanupServiceReceipt:
    evidence_pin: OwnerReceiptPin
    effect_receipt_json: bytes


@dataclass(frozen=True, slots=True, repr=False)
class GrantCandidateRow:
    resource_id: str
    grant_sha256: str
    creation_join: str
    ownership_join: str
    removal_join: str


@dataclass(frozen=True, slots=True, repr=False)
class WorkCandidateRow:
    owned_remote_work_id: str
    entry_sha256: str
    execution_join: str
    descendant_join: str
    remote_outcome_join: str


@dataclass(frozen=True, slots=True, repr=False)
class CleanupCandidate:
    code: str
    reason_codes: tuple[str, ...]
    cleanup_id: str
    original_lease_sha256: str
    input_fingerprint: str
    service_effect_key_sha256: str
    authority_join: str
    dispatch_denial_join: str
    work_join: str
    provider_removal_join: str
    service_receipt_join: str
    grant_rows: tuple[GrantCandidateRow, ...]
    work_rows: tuple[WorkCandidateRow, ...]
    unresolved_creation_attempt_ids: tuple[str, ...]
    held_reservations: tuple[ReservationPin, ...]
    cleanup_service_reservation_id: str
    qualified_for_runtime: bool = field(default=False, init=False)
    effect_authorized: bool = field(default=False, init=False)


_RECORDS = {
    cls.__name__: cls
    for cls in (
        OwnerReceiptPin,
        TrustedCleanupRead,
        CleanupAuthorityRecord,
        ReservationPin,
        OwnedWorkEntry,
        CreationAttempt,
        CleanupAdmissionSnapshot,
        CleanupProviderProfile,
        GrantCreationObservation,
        GrantOwnershipObservation,
        GrantRemovalObservation,
        GrantEvidence,
        WorkObservation,
        CleanupServiceReceipt,
    )
}
_TUPLES = {
    "pins": (OwnerReceiptPin, 0, 354),
    "jobs": (OwnedWorkEntry, 0, 50),
    "creation_attempts": (CreationAttempt, 0, 100),
    "reservations": (ReservationPin, 1, 8),
    "resource_ids": (str, 0, 100),
    "operations": (str, 0, 3),
    "supported_resource_kinds": (str, 0, 7),
}
_ENUMS = {
    (OwnerReceiptPin, "role"): _ROLES,
    (ReservationPin, "kind"): ("resource", "spend"),
    (OwnedWorkEntry, "relationship"): ("root", "same_task_descendant", "child_task"),
    (OwnedWorkEntry, "execution_kind"): ("local", "provider"),
    (CreationAttempt, "outcome"): ("resources_known", "proven_not_created", "unknown"),
    (CleanupAuthorityRecord, "status"): ("approved", "denied", "revoked", "unavailable"),
    (CleanupProviderProfile, "status"): ("qualified", "unavailable", "revoked"),
    (GrantCreationObservation, "resource_kind"): _KINDS,
    (GrantCreationObservation, "origin"): ("created_for_lease", "preexisting", "unknown"),
    (GrantOwnershipObservation, "state"): (
        "present_owned",
        "absent_original",
        "foreign_or_changed",
        "unknown",
    ),
    (GrantRemovalObservation, "state"): ("removed", "present", "unknown"),
    (WorkObservation, "state"): ("running", "quiescent", "proven_not_started", "unknown"),
    (WorkObservation, "descendants"): ("running", "quiescent", "proven_none", "unknown"),
    (WorkObservation, "remote_outcome"): (
        "succeeded",
        "failed",
        "proven_not_started",
        "not_applicable",
        "unknown",
    ),
}
_EVIDENCE = {
    CleanupAdmissionSnapshot: ("admission", "cleanup-admission-snapshot-v1"),
    CleanupAuthorityRecord: ("authority", "cleanup-authority-record-v1"),
    CleanupProviderProfile: ("provider_profile", "cleanup-provider-profile-v1"),
    GrantCreationObservation: ("creation", "cleanup-grant-creation-v1"),
    GrantOwnershipObservation: ("ownership", "cleanup-grant-ownership-v1"),
    GrantRemovalObservation: ("removal", "cleanup-grant-removal-v1"),
    WorkObservation: ("work", "cleanup-work-observation-v1"),
    CleanupServiceReceipt: ("service_receipt", "cleanup-service-receipt-v1"),
}


def _fail(code):
    raise ValueError("cleanup_candidate_" + code) from None


def _cancel(event):
    if type(event) is not Event:
        _fail("type")
    if event.is_set():
        raise RuntimeError("cleanup_candidate_cancelled")


def _utc(value):
    if type(value) is not datetime:
        _fail("type")
    if type(value.tzinfo) is not timezone or value.utcoffset() != timedelta(0) or value.fold:
        _fail("time")
    return value


def _timestamp(value):
    if not _TIMESTAMP.fullmatch(value):
        _fail("time")
    try:
        return _utc(datetime.fromisoformat(value[:-1] + "Z" if value.endswith("z") else value))
    except ValueError:
        _fail("time")


def _string(value, *, maximum=512, sha=False):
    if type(value) is not str:
        _fail("type")
    if not 1 <= len(value) <= maximum or sha and _SHA.fullmatch(value) is None:
        _fail("bounds")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        _fail("bounds")


def _tuple(value, cls, minimum, maximum, event):
    if type(value) is not tuple:
        _fail("type")
    if not minimum <= len(value) <= maximum:
        _fail("bounds")
    for item in value:
        _cancel(event)
        if cls is str:
            _string(item)
        else:
            _record(item, cls, event)


def _record(record, cls, event):
    if type(record) is not cls:
        _fail("type")
    for spec in fields(cls):
        _cancel(event)
        try:
            value = getattr(record, spec.name)
        except AttributeError:
            _fail("type")
        kind = spec.type
        if kind.endswith(" | None"):
            if value is None:
                continue
            kind = kind[:-7]
        if kind == "str":
            _string(
                value,
                maximum=128 if spec.name == "provider" else 512,
                sha=spec.name.endswith(("sha256", "digest")),
            )
            choices = _ENUMS.get((cls, spec.name))
            if cls is CleanupAuthorityRecord and spec.name.endswith("_fence"):
                choices = ("clear", "deny", "unknown")
            if cls is CleanupAdmissionSnapshot and spec.name.endswith("_admission"):
                choices = ("closed", "open", "unknown")
            if choices is not None and value not in choices:
                _fail("bounds")
        elif kind == "int":
            if type(value) is not int:
                _fail("type")
            if not 0 <= value <= _UINT:
                _fail("bounds")
        elif kind == "datetime":
            _utc(value)
        elif kind == "bytes":
            if type(value) is not bytes:
                _fail("type")
            if not 1 <= len(value) <= 16_384:
                _fail("bounds")
        elif kind.startswith("tuple["):
            _tuple(value, *_TUPLES[spec.name], event)
        else:
            _record(value, _RECORDS[kind], event)


def _project(value, event, *, omit_pin=False):
    _cancel(event)
    if value is None or type(value) is str or type(value) is int:
        return value
    if type(value) is bytes:
        return {"sha256": hashlib.sha256(value).hexdigest(), "byte_count": len(value)}
    if type(value) is datetime:
        return (
            f"{value.year:04d}-{value.month:02d}-{value.day:02d}T{value.hour:02d}:"
            f"{value.minute:02d}:{value.second:02d}.{value.microsecond:06d}Z"
        )
    if type(value) is tuple:
        return [_project(item, event) for item in value]
    return {
        spec.name: _project(getattr(value, spec.name), event)
        for spec in fields(type(value))
        if not (omit_pin and spec.name == "evidence_pin")
    }


def _fingerprint(kind, value):
    return hashlib.sha256(canonical_json({"version": 1, "kind": kind, "value": value})).hexdigest()


def _record_digest(record, event):
    return _fingerprint(_EVIDENCE[type(record)][1], _project(record, event, omit_pin=True))


def _parse(raw, limit):
    if type(raw) is not bytes:
        _fail("type")
    if not 1 <= len(raw) <= limit:
        _fail("bounds")
    try:
        return strict_json(raw, max_bytes=limit, max_nodes=100_000)
    except (UnicodeError, json.JSONDecodeError):
        _fail("json")
    except RecursionError:
        _fail("bounds")
    except ValueError as exc:
        if str(exc) in ("Duplicate JSON member", "Nonfinite JSON") or isinstance(
            exc.__cause__, UnicodeError
        ):
            _fail("json")
        _fail("bounds")


def _schema(raw, event):
    if type(raw) is not bytes:
        _fail("type")
    if len(raw) != _SCHEMA_SIZE or hashlib.sha256(raw).hexdigest() != _SCHEMA_SHA:
        _fail("schema")
    schema = _parse(raw, _SCHEMA_SIZE)
    pending = [schema]
    while pending:
        _cancel(event)
        item = pending.pop()
        if type(item) is dict:
            for name in ("$ref", "$dynamicRef"):
                if name in item and (type(item[name]) is not str or not item[name].startswith("#")):
                    _fail("schema")
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
    return schema


def _public_scalars(value, definition, schema, validator, event):
    """Tighten scalar identity within this exact frozen public-schema closure.

    JSON Schema considers integral floats integers and its regex ``$`` accepts
    a final newline. The cleanup profile instead requires exact UInt and SHA
    scalars. Structure, conditions, enums and formats remain schema-owned.
    """
    pending = [(value, schema["$defs"][definition])]
    visited = 0
    scalar_types = {"string": str, "integer": int, "boolean": bool, "null": type(None)}
    while pending:
        _cancel(event)
        item, rule = pending.pop()
        visited += 1
        if visited > 100_000:
            _fail("bounds")
        if "$ref" in rule:
            reference = rule["$ref"]
            if not reference.startswith("#/$defs/"):
                _fail("schema")
            pending.append((item, schema["$defs"][reference.removeprefix("#/$defs/")]))
        if "anyOf" in rule:
            # Every union in the admitted frozen definitions is one declared
            # scalar plus null. Select by nullness, not permissive validation,
            # so a wrong scalar class cannot skip the exact-class diagnostic.
            alternatives = rule["anyOf"]
            nonnull = [branch for branch in alternatives if branch.get("type") != "null"]
            nullable = [branch for branch in alternatives if branch.get("type") == "null"]
            if len(nonnull) != 1 or len(nullable) != 1 or len(alternatives) != 2:
                _fail("schema")
            pending.append((item, nullable[0] if item is None else nonnull[0]))
        pending.extend((item, branch) for branch in rule.get("allOf", ()))
        if "if" in rule:
            selected = "then" if validator.evolve(schema=rule["if"]).is_valid(item) else "else"
            if selected in rule:
                pending.append((item, rule[selected]))
        kind = rule.get("type")
        if kind in scalar_types and type(item) is not scalar_types[kind]:
            _fail("type")
        if "const" in rule and type(item) is not type(rule["const"]):
            _fail("type")
        if "enum" in rule and type(item) is not str:
            # All enums in this pinned closure are string-valued.
            _fail("type")
        if kind == "integer" and not 0 <= item <= _UINT:
            _fail("bounds")
        if kind == "string":
            if rule.get("pattern") == "^[a-f0-9]{64}$":
                _string(item, sha=True)
            elif "maxLength" in rule:
                _string(item, maximum=rule["maxLength"])
        if kind == "object" and type(item) is not dict:
            _fail("type")
        if kind == "array" and type(item) is not list:
            _fail("type")
        if type(item) is dict:
            properties = rule.get("properties", {})
            pending.extend(
                (child, properties[name]) for name, child in item.items() if name in properties
            )
        elif type(item) is list:
            if "items" in rule:
                pending.extend((child, rule["items"]) for child in item)
            if "contains" in rule:
                pending.extend(
                    (child, rule["contains"])
                    for child in item
                    if validator.evolve(schema=rule["contains"]).is_valid(child)
                )


def _document(raw, limit, definition, schema, event):
    _cancel(event)
    value = _parse(raw, limit)
    if canonical_json(value) != raw:
        _fail("canonical")
    validator = Draft202012Validator(
        {"$ref": "#/$defs/" + definition, "$defs": schema["$defs"]},
        registry=Registry(),
        format_checker=FormatChecker(),
    )
    try:
        _public_scalars(value, definition, schema, validator, event)
        validator.validate(value)
    except (ValidationError, Unresolvable):
        _fail("schema")
    _cancel(event)
    return value


def _pin_key(pin):
    return pin.role, pin.owner_id, pin.record_id, pin.record_revision


def _reservation_key(pin):
    return pin.kind, pin.owner_id, pin.reservation_id


def _ordered(rows, identity):
    ids = [getattr(row, identity) for row in rows]
    sequences = [row.admission_sequence for row in rows]
    if len(ids) != len(set(ids)) or sequences != sorted(set(sequences)):
        _fail("graph")


def _window(record, now):
    if record.observed_at >= record.valid_until or record.observed_at > now:
        _fail("time")


def _effect_times(effect, now):
    submitted = _timestamp(effect["submitted_at"]) if effect["submitted_at"] is not None else None
    verified = _timestamp(effect["verified_at"]) if effect["verified_at"] is not None else None
    if (
        (submitted is not None and submitted > now)
        or (verified is not None and verified > now)
        or (submitted is not None and verified is not None and verified < submitted)
    ):
        _fail("time")


def _validate_inputs(
    lease_json,
    cleanup_intent_json,
    service_intent_json,
    admission,
    provider_profile,
    grants,
    work_observations,
    authority,
    service_receipt,
    trusted_read,
    schema_bytes,
    now,
    event,
):
    _cancel(event)
    schema = _schema(schema_bytes, event)
    _utc(now)
    for record, cls in (
        (admission, CleanupAdmissionSnapshot),
        (authority, CleanupAuthorityRecord),
        (trusted_read, TrustedCleanupRead),
    ):
        _record(record, cls, event)
    if provider_profile is not None:
        _record(provider_profile, CleanupProviderProfile, event)
    if service_receipt is not None:
        _record(service_receipt, CleanupServiceReceipt, event)
    _tuple(grants, GrantEvidence, 0, 100, event)
    _tuple(work_observations, WorkObservation, 0, 50, event)
    if len({row.resource_id for row in grants}) != len(grants) or len(
        {row.owned_remote_work_id for row in work_observations}
    ) != len(work_observations):
        _fail("bounds")
    for values, order in (
        (authority.operations, _OPERATIONS),
        (provider_profile.supported_resource_kinds if provider_profile else (), _KINDS),
    ):
        if values != tuple(item for item in order if item in values):
            _fail("bounds")
    lease = _document(lease_json, 1_048_576, "TaskAccessLease", schema, event)
    intent = _document(cleanup_intent_json, 131_072, "TaskAccessCleanupIntent", schema, event)
    service = _document(service_intent_json, 16_384, "ServiceEffectIntent", schema, event)
    root_binding_json = canonical_json(lease["binding"])
    _document(root_binding_json, 16_384, "Binding", schema, event)
    expires, service_expires = _timestamp(intent["expires_at"]), _timestamp(service["expires_at"])
    if (
        trusted_read.observed_at != now
        or authority.valid_after >= authority.expires_at
        or admission.fenced_at > now
        or service_expires > expires
    ):
        _fail("time")
    _window(trusted_read, now)
    if provider_profile is not None:
        _window(provider_profile, now)
    _ordered(admission.jobs, "owned_remote_work_id")
    _ordered(admission.creation_attempts, "attempt_id")
    bindings, by_job, held = {}, {}, {}
    for job in admission.jobs:
        _cancel(event)
        if (job.relationship == "root" and job.parent_work_id is not None) or (
            job.relationship != "root" and job.parent_work_id not in by_job
        ):
            _fail("graph")
        if (job.execution_kind == "local") != (job.provider is None):
            _fail("bounds")
        bindings[job.owned_remote_work_id] = _document(
            job.binding_json, 16_384, "Binding", schema, event
        )
        by_job[job.owned_remote_work_id] = job
        if not any(
            pin.kind == "resource" and pin.owner_id == job.resource_owner_id
            for pin in job.reservations
        ):
            _fail("reservation_conflict")
    effects = {}
    if sum(len(attempt.resource_ids) for attempt in admission.creation_attempts) > 100:
        _fail("bounds")
    for owner in (*admission.jobs, *admission.creation_attempts):
        _cancel(event)
        keys = [_reservation_key(pin) for pin in owner.reservations]
        if keys != sorted(set(keys)):
            _fail("reservation_conflict")
        for pin in owner.reservations:
            key = _reservation_key(pin)
            if key in held and held[key].admission_sha256 != pin.admission_sha256:
                _fail("reservation_conflict")
            held[key] = pin
    for attempt in admission.creation_attempts:
        if len(set(attempt.resource_ids)) != len(attempt.resource_ids):
            _fail("bounds")
        if attempt.effect_receipt_json is not None:
            effect = _document(attempt.effect_receipt_json, 16_384, "EffectReceipt", schema, event)
            _effect_times(effect, now)
            if effect["reservation_id"] is not None and effect["reservation_id"] not in {
                pin.reservation_id for pin in attempt.reservations
            }:
                _fail("reservation_conflict")
            effects[attempt.attempt_id] = effect
    receipt = None
    if service_receipt is not None:
        receipt = _document(
            service_receipt.effect_receipt_json, 16_384, "EffectReceipt", schema, event
        )
        _effect_times(receipt, now)
        if (
            receipt["reservation_id"] is not None
            and receipt["reservation_id"] != service["reservation_id"]
        ):
            _fail("reservation_conflict")
    evidence = [admission, authority]
    if provider_profile is not None:
        evidence.append(provider_profile)
    for row in grants:
        for record in (row.creation, row.ownership, row.removal):
            if record is not None:
                evidence.append(record)
        for record in (row.ownership, row.removal):
            if record is not None:
                _window(record, now)
    for observation in work_observations:
        _window(observation, now)
        evidence.append(observation)
    if service_receipt is not None:
        evidence.append(service_receipt)
    keys = [_pin_key(pin) for pin in trusted_read.pins]
    if len(set(keys)) != len(keys):
        _fail("receipt_pin")
    pinned, used = dict(zip(keys, trusted_read.pins, strict=True)), set()
    for record in evidence:
        _cancel(event)
        pin = record.evidence_pin
        key = _pin_key(pin)
        if (
            key in used
            or pinned.get(key) != pin
            or pin.role != _EVIDENCE[type(record)][0]
            or pin.record_sha256 != _record_digest(record, event)
        ):
            _fail("receipt_pin")
        used.add(key)
    if (
        used != set(pinned)
        or admission.evidence_pin.record_revision != admission.admission_revision
    ):
        _fail("receipt_pin")
    if provider_profile is not None:
        expected_owner = (
            provider_profile.evidence_pin.owner_id,
            provider_profile.evidence_pin.issuer_principal_id,
        )
        for row in grants:
            for record in (row.creation, row.ownership, row.removal):
                if (
                    record is not None
                    and (record.evidence_pin.owner_id, record.evidence_pin.issuer_principal_id)
                    != expected_owner
                ):
                    _fail("receipt_pin")
    for observation in work_observations:
        entry = by_job.get(observation.owned_remote_work_id)
        if entry is not None and (
            observation.evidence_pin.owner_id != entry.controller_id
            or observation.evidence_pin.issuer_principal_id != entry.observer_principal_id
        ):
            _fail("receipt_pin")
    raw_values = (lease_json, cleanup_intent_json, service_intent_json)
    private_values = {
        "admission": admission,
        "provider_profile": provider_profile,
        "grants": grants,
        "work_observations": work_observations,
        "authority": authority,
        "service_receipt": service_receipt,
        "trusted_read": trusted_read,
        "now": now,
    }
    projection = {
        "schema_sha256": _SCHEMA_SHA,
        **{key: _project(value, event) for key, value in private_values.items()},
        **{
            key: _project(value, event)
            for key, value in zip(
                ("lease_json", "cleanup_intent_json", "service_intent_json"),
                raw_values,
                strict=True,
            )
        },
    }
    original_bytes = sum(map(len, raw_values)) + sum(
        len(job.binding_json) for job in admission.jobs
    )
    original_bytes += sum(
        len(attempt.effect_receipt_json)
        for attempt in admission.creation_attempts
        if attempt.effect_receipt_json is not None
    )
    original_bytes += len(service_receipt.effect_receipt_json) if service_receipt else 0
    if original_bytes + len(canonical_json(projection)) > 8_388_608:
        _fail("bounds")
    return {
        "lease": lease,
        "intent": intent,
        "service": service,
        "bindings": bindings,
        "root_binding_sha": hashlib.sha256(root_binding_json).hexdigest(),
        "effects": effects,
        "receipt": receipt,
        "expires": expires,
        "service_expires": service_expires,
        "held": tuple(held[key] for key in sorted(held)),
        "projection": projection,
    }


def _original_joins(context, admission, authority, read, now, reasons):
    lease, intent, service = (context[name] for name in ("lease", "intent", "service"))
    binding = lease["binding"]
    projection = context["projection"]
    if (
        len({binding["tenant_id"], intent["tenant_id"], service["tenant_id"], read.tenant_id}) != 1
        or len(
            {
                binding["application_project_id"],
                intent["application_project_id"],
                service["application_project_id"],
                read.application_project_id,
            }
        )
        != 1
        or len({intent["cleanup_id"], admission.cleanup_id, authority.cleanup_id, read.cleanup_id})
        != 1
        or len({lease["lease_id"], intent["lease_id"], admission.root_lease_id}) != 1
        or lease["cleanup_intent_id"] not in (None, intent["cleanup_id"])
        or admission.root_binding_sha256 != context["root_binding_sha"]
    ):
        reasons.add("scope_mismatch")
    if (
        read.original_lease_sha256 != projection["lease_json"]["sha256"]
        or read.cleanup_intent_sha256 != projection["cleanup_intent_json"]["sha256"]
        or read.service_intent_sha256 != projection["service_intent_json"]["sha256"]
        or intent["lease_digest"] != projection["lease_json"]["sha256"]
    ):
        reasons.add("original_digest_mismatch")
    if (
        len(
            {
                binding["recovery_generation"],
                intent["recovery_generation"],
                service["recovery_generation"],
                read.current_recovery_generation,
                admission.recovery_generation,
                authority.recovery_generation,
            }
        )
        != 1
    ):
        reasons.add("recovery_mismatch")
    if (
        service["owner_kind"] != "task_access_cleanup"
        or service["operation"] != "task_access_cleanup"
        or service["owner_id"] != intent["cleanup_id"]
        or authority.service_owner_id != service["owner_id"]
        or authority.action_id != service["action_id"]
        or authority.request_digest != service["request_digest"]
    ):
        reasons.add("effect_identity_conflict")
    if authority.status in ("denied", "revoked"):
        reasons.add("authority_denied")
    if authority.status == "unavailable":
        reasons.add("authority_unavailable")
    if (
        not authority.valid_after
        <= now
        < min(
            authority.expires_at, read.valid_until, context["expires"], context["service_expires"]
        )
    ):
        reasons.add("authority_expired")
    operations = tuple(
        name
        for name, needed in zip(
            _OPERATIONS,
            (True, bool(intent["owned_remote_work_ids"]), bool(intent["owned_grant_ids"])),
            strict=True,
        )
        if needed
    )
    if (
        authority.service_intent_sha256 != projection["service_intent_json"]["sha256"]
        or authority.cleanup_plan_digest != intent["cleanup_plan_digest"]
        or authority.authorization_decision_id != intent["authorization_decision_id"]
        or any(
            getattr(authority, name) != service[name]
            for name in (
                "authorization_decision_id",
                "policy_digest",
                "audience_id",
                "reservation_id",
            )
        )
        or authority.operations != operations
    ):
        reasons.add("authority_scope_mismatch")
    if any(
        getattr(authority, name + "_fence") != "clear"
        for name in ("tenant", "installation", "security", "outbound", "recovery")
    ):
        reasons.add("protected_freeze")
    admission_identity = (
        admission.lease_sha256 == projection["lease_json"]["sha256"]
        and admission.root_revocation_generation == lease["revocation_generation"]
        and all(
            getattr(admission, name) == lease[name]
            for name in ("manifest_id", "manifest_digest", "executor_identity_id")
        )
    )
    job_ids = {job.owned_remote_work_id for job in admission.jobs}
    if not admission_identity or job_ids != set(intent["owned_remote_work_ids"]):
        reasons.add("roster_mismatch")
    admissions = (
        admission.ordinary_admission,
        admission.child_admission,
        admission.provisioning_admission,
    )
    if admissions != ("closed",) * 3:
        reasons.add("admission_not_closed")
    dispatch = (
        "matched"
        if admissions == ("closed",) * 3
        else "open"
        if "open" in admissions
        else "unknown"
    )
    jobs = {job.owned_remote_work_id: job for job in admission.jobs}
    for job in admission.jobs:
        child = context["bindings"][job.owned_remote_work_id]
        common = all(
            child[name] == binding[name]
            for name in (
                "tenant_id",
                "application_project_id",
                "case_id",
                "generation",
                "recovery_generation",
            )
        )
        if child["recovery_generation"] != binding["recovery_generation"]:
            reasons.add("recovery_mismatch")
        if job.relationship == "root":
            same = (
                child == binding
                and job.owning_lease_id == lease["lease_id"]
                and all(
                    getattr(job, name) == lease[name]
                    for name in ("manifest_id", "manifest_digest", "executor_identity_id")
                )
            )
        else:
            parent = jobs[job.parent_work_id]
            parent_binding = context["bindings"][parent.owned_remote_work_id]
            if job.relationship == "same_task_descendant":
                same = job.binding_json == parent.binding_json and all(
                    getattr(job, name) == getattr(parent, name)
                    for name in (
                        "owning_lease_id",
                        "manifest_id",
                        "manifest_digest",
                        "executor_identity_id",
                    )
                )
            else:
                same = (
                    child["task_id"] != parent_binding["task_id"]
                    and job.owning_lease_id != parent.owning_lease_id
                )
        if not common or not same:
            reasons.add("roster_lineage_mismatch")
    return dispatch


def _provider_and_attempts(context, admission, profile, grants, now, reasons):
    originals = context["lease"]["owned_grants"]
    providers = {grant["provider"] for grant in originals} | {
        item.provider for item in admission.creation_attempts
    }
    providers.update(item.provider for item in admission.jobs if item.execution_kind == "provider")
    for row in grants:
        providers.update(
            record.provider
            for record in (row.creation, row.ownership, row.removal)
            if record is not None
        )
    profile_ok = True
    if profile is None:
        profile_ok = not providers
        if providers:
            reasons.add("provider_profile_unavailable")
    else:
        if profile.status != "qualified" or now >= profile.valid_until:
            reasons.add("provider_profile_unavailable")
            profile_ok = False
        if now >= profile.valid_until:
            reasons.add("observation_expired")
        if (
            len(providers) > 1
            or providers - {profile.provider}
            or profile.identity_mode != "exact_original_incarnation"
            or any(
                grant["resource_kind"] not in profile.supported_resource_kinds
                for grant in originals
            )
            or any(
                record.provider_profile_sha256 != profile.profile_sha256
                for row in grants
                for record in (row.creation, row.ownership, row.removal)
                if record is not None
            )
        ):
            reasons.add("provider_profile_unsupported")
            profile_ok = False
    if len(providers) > 1:
        reasons.add("provider_profile_unsupported")
        profile_ok = False
    counts = Counter(grant["resource_id"] for grant in originals)
    collisions = {identity for identity, count in counts.items() if count > 1}
    if collisions:
        reasons.add("resource_id_collision")
    grant_ids = set(counts)
    if grant_ids != set(context["intent"]["owned_grant_ids"]) or grant_ids != {
        row.resource_id for row in grants
    }:
        reasons.add("grant_set_mismatch")
    created = Counter(
        resource for attempt in admission.creation_attempts for resource in attempt.resource_ids
    )
    unresolved = []
    for attempt in admission.creation_attempts:
        effect = context["effects"].get(attempt.attempt_id)
        bad = effect is None or attempt.outcome == "unknown"
        if effect is not None and (
            effect["action_id"] != attempt.creation_action_id
            or effect["request_digest"] != attempt.request_digest
        ):
            reasons.add("effect_identity_conflict")
            bad = True
        if attempt.outcome == "resources_known" and (
            not attempt.resource_ids or effect is None or effect["state"] != "succeeded"
        ):
            bad = True
        if attempt.outcome == "proven_not_created" and attempt.resource_ids:
            bad = True
        if any(created[resource] > 1 for resource in attempt.resource_ids):
            bad = True
        if bad:
            unresolved.append(attempt.attempt_id)
    if unresolved or set(created) != grant_ids or any(count > 1 for count in created.values()):
        reasons.add("provisioning_incomplete")
    return profile_ok, collisions, tuple(unresolved)


def _grant_rows(context, admission, profile_ok, collisions, grants, now, event, reasons):
    evidence = {row.resource_id: row for row in grants}
    attempts = {item.attempt_id: item for item in admission.creation_attempts}
    lease, intent, service = (context[name] for name in ("lease", "intent", "service"))
    rows = []
    for grant in lease["owned_grants"]:
        _cancel(event)
        identity = grant["resource_id"]
        grant_sha = hashlib.sha256(canonical_json(grant)).hexdigest()
        row = evidence.get(identity)
        creation, ownership, removal = (
            (row.creation, row.ownership, row.removal) if row else (None, None, None)
        )
        creation_join, ownership_join, removal_join = (
            "unknown",
            "unknown",
            "pending" if row else "unknown",
        )
        c_ok = False
        if creation is not None:
            attempt = attempts.get(creation.attempt_id)
            effect = context["effects"].get(creation.attempt_id)
            if creation.creation_action_id != grant["creation_action_id"] or (
                attempt is not None
                and (
                    creation.creation_action_id != attempt.creation_action_id
                    or creation.creation_request_digest != attempt.request_digest
                )
            ):
                reasons.add("effect_identity_conflict")
            c_ok = bool(
                profile_ok
                and identity not in collisions
                and attempt is not None
                and effect is not None
                and identity in attempt.resource_ids
                and attempt.outcome != "proven_not_created"
                and creation.provider == attempt.provider
                and creation.grant_sha256 == grant_sha
                and creation.lease_sha256 == context["projection"]["lease_json"]["sha256"]
                and creation.root_binding_sha256 == context["root_binding_sha"]
                and creation.manifest_digest == lease["manifest_digest"]
                and creation.executor_identity_id == lease["executor_identity_id"]
                and all(
                    getattr(creation, name) == grant[name]
                    for name in (
                        "provider",
                        "resource_kind",
                        "resource_id",
                        "principal_id",
                        "group_id",
                        "creation_action_id",
                        "ownership_digest",
                        "provider_receipt_id",
                    )
                )
                and creation.creation_action_id == attempt.creation_action_id == effect["action_id"]
                and creation.creation_request_digest
                == attempt.request_digest
                == effect["request_digest"]
                and creation.creation_effect_id == effect["effect_id"]
                and creation.creation_effect_receipt_sha256
                == hashlib.sha256(attempt.effect_receipt_json).hexdigest()
                and creation.initial_cleanup_plan_digest == intent["cleanup_plan_digest"]
            )
            if creation.origin == "preexisting":
                reasons.add("preexisting_grant")
                creation_join = "preexisting"
            elif (
                c_ok
                and creation.origin == "created_for_lease"
                and creation.incarnation_id is not None
                and creation.initial_removal_authorization_sha256 is not None
            ):
                creation_join = "matched"
        if creation_join != "matched":
            reasons.add("creation_unproven")
        creation_digest = _record_digest(creation, event) if creation else None
        if ownership is not None:
            current = now < ownership.valid_until
            identity_ok = bool(
                creation_join == "matched"
                and ownership.grant_sha256 == grant_sha
                and ownership.creation_record_sha256 == creation_digest
                and ownership.provider == creation.provider
                and ownership.resource_id == identity
                and ownership.provider_profile_sha256 == creation.provider_profile_sha256
                and ownership.checked_incarnation_id == creation.incarnation_id
            )
            digest_ok = bool(
                creation
                and ownership.observed_ownership_digest in (None, creation.ownership_digest)
            )
            if not current:
                reasons.add("observation_expired")
            elif ownership.state == "foreign_or_changed" or (
                creation_join == "matched" and (not identity_ok or not digest_ok)
            ):
                ownership_join = "foreign_or_changed"
                reasons.add("ownership_changed")
            elif (
                identity_ok
                and ownership.state == "present_owned"
                and ownership.observed_ownership_digest == creation.ownership_digest
            ):
                ownership_join = "present_owned"
            elif identity_ok and digest_ok and ownership.state == "absent_original":
                ownership_join = "absent_original"
        if ownership_join == "unknown":
            reasons.add("ownership_unknown")
        if removal is None:
            reasons.add("removal_pending")
        else:
            if (
                removal.cleanup_action_id != service["action_id"]
                or removal.cleanup_request_digest != service["request_digest"]
                or removal.service_owner_id != service["owner_id"]
            ):
                reasons.add("effect_identity_conflict")
            r_ok = bool(
                creation_join == "matched"
                and removal.grant_sha256 == grant_sha
                and removal.creation_record_sha256 == creation_digest
                and removal.cleanup_id == intent["cleanup_id"]
                and removal.service_owner_id == service["owner_id"]
                and removal.cleanup_action_id == service["action_id"]
                and removal.cleanup_request_digest == service["request_digest"]
                and removal.provider == creation.provider
                and removal.resource_id == identity
                and removal.provider_profile_sha256 == creation.provider_profile_sha256
                and removal.incarnation_id == creation.incarnation_id
            )
            if now >= removal.valid_until:
                reasons.update(("observation_expired", "removal_unknown"))
                removal_join = "unknown"
            elif removal.state == "unknown":
                reasons.add("removal_unknown")
                removal_join = "unknown"
            elif removal.state == "removed":
                if (
                    r_ok
                    and ownership_join == "absent_original"
                    and removal.absence_observation_sha256 is not None
                ):
                    removal_join = "matched"
                else:
                    reasons.add("removal_conflict")
                    removal_join = "unknown"
            elif r_ok:
                reasons.add("removal_pending")
                removal_join = "pending"
            else:
                reasons.add("removal_unknown")
                removal_join = "unknown"
        if identity in collisions:
            creation_join = ownership_join = removal_join = "unknown"
        rows.append(
            GrantCandidateRow(identity, grant_sha, creation_join, ownership_join, removal_join)
        )
    return tuple(rows)


def _work_rows(context, admission, observations, now, event, reasons):
    observed = {item.owned_remote_work_id: item for item in observations}
    entries = {item.owned_remote_work_id: item for item in admission.jobs}
    if set(observed) != set(entries):
        reasons.add("work_set_mismatch")
    rows = {}
    for entry in admission.jobs:
        _cancel(event)
        digest = _fingerprint("cleanup-owned-work-entry-v1", _project(entry, event))
        observation = observed.get(entry.owned_remote_work_id)
        execution = descendant = remote = "unknown"
        identity_ok = False
        if observation is not None:
            identity_ok = observation.entry_sha256 == digest and all(
                getattr(observation, name) == getattr(entry, name)
                for name in (
                    "admission_receipt_sha256",
                    "admitted_operation_id",
                    "attempt_id",
                    "controller_id",
                    "controller_profile_sha256",
                    "containment_id",
                    "immutable_generation",
                )
            )
            if not identity_ok:
                reasons.add("work_identity_mismatch")
            if now >= observation.valid_until:
                reasons.add("observation_expired")
            elif identity_ok:
                if observation.state == "running":
                    execution = "running"
                elif (
                    observation.state in ("quiescent", "proven_not_started")
                    and observation.execution_proof_sha256 is not None
                ):
                    execution = "matched"
                if (
                    observation.descendants in ("quiescent", "proven_none")
                    and observation.descendant_proof_sha256 is not None
                ):
                    descendant = "matched"
                if (
                    entry.execution_kind == "local"
                    and observation.remote_outcome == "not_applicable"
                    or observation.remote_outcome in ("succeeded", "failed", "proven_not_started")
                    and observation.reconciliation_receipt_sha256 is not None
                ):
                    remote = "matched"
        rows[entry.owned_remote_work_id] = WorkCandidateRow(
            entry.owned_remote_work_id, digest, execution, descendant, remote
        )
    # Later entries can only descend from earlier entries. Walk backwards so a
    # child's incomplete complete-descendant proof propagates to its ancestors.
    for entry in reversed(admission.jobs):
        _cancel(event)
        observation = observed.get(entry.owned_remote_work_id)
        row = rows[entry.owned_remote_work_id]
        children = [
            child for child in admission.jobs if child.parent_work_id == entry.owned_remote_work_id
        ]
        descendant = row.descendant_join
        if observation is not None:
            if observation.descendants == "proven_none" and children:
                descendant = "unknown"
            for child in children:
                _cancel(event)
                child_row, child_observation = (
                    rows[child.owned_remote_work_id],
                    observed.get(child.owned_remote_work_id),
                )
                if (
                    child_row.execution_join != "matched"
                    or child_row.descendant_join != "matched"
                    or observation.state == "proven_not_started"
                    and (
                        child_observation is None or child_observation.state != "proven_not_started"
                    )
                ):
                    descendant = "unknown"
        rows[entry.owned_remote_work_id] = WorkCandidateRow(
            row.owned_remote_work_id,
            row.entry_sha256,
            row.execution_join,
            descendant,
            row.remote_outcome_join,
        )
    for row in rows.values():
        if row.execution_join == "running":
            reasons.add("work_running")
        elif row.execution_join == "unknown":
            reasons.add("work_unknown")
        if row.descendant_join == "unknown":
            reasons.add("descendants_unproven")
        if row.remote_outcome_join == "unknown":
            reasons.add("remote_outcome_unknown")
    return tuple(rows[entry.owned_remote_work_id] for entry in admission.jobs)


def _service_join(context, reasons):
    receipt, service, lease = (context[name] for name in ("receipt", "service", "lease"))
    if receipt is None:
        reasons.add("service_receipt_pending")
        return "pending"
    if (
        receipt["action_id"] != service["action_id"]
        or receipt["request_digest"] != service["request_digest"]
    ):
        reasons.add("effect_identity_conflict")
        reasons.add("service_receipt_conflict")
        return "unknown"
    if lease["cleanup_receipt_id"] not in (None, receipt["effect_id"]) or receipt["state"] in (
        "failed",
        "denied",
        "canceled",
    ):
        reasons.add("service_receipt_conflict")
        return "unknown"
    if receipt["state"] in ("unknown", "reconciliation_required"):
        reasons.add("service_receipt_unknown")
        return "unknown"
    if receipt["state"] != "succeeded":
        reasons.add("service_receipt_pending")
        return "pending"
    return "matched"


def _inspect_task_access_cleanup(
    *,
    lease_json: bytes,
    cleanup_intent_json: bytes,
    service_intent_json: bytes,
    admission: CleanupAdmissionSnapshot,
    provider_profile: CleanupProviderProfile | None,
    grants: tuple[GrantEvidence, ...],
    work_observations: tuple[WorkObservation, ...],
    authority: CleanupAuthorityRecord,
    service_receipt: CleanupServiceReceipt | None,
    trusted_read: TrustedCleanupRead,
    schema_bytes: bytes,
    now: datetime,
    cancel_event: Event,
) -> CleanupCandidate:
    context = _validate_inputs(
        lease_json,
        cleanup_intent_json,
        service_intent_json,
        admission,
        provider_profile,
        grants,
        work_observations,
        authority,
        service_receipt,
        trusted_read,
        schema_bytes,
        now,
        cancel_event,
    )
    reasons = set()
    dispatch = _original_joins(context, admission, authority, trusted_read, now, reasons)
    profile_ok, collisions, unresolved = _provider_and_attempts(
        context, admission, provider_profile, grants, now, reasons
    )
    grant_rows = _grant_rows(
        context, admission, profile_ok, collisions, grants, now, cancel_event, reasons
    )
    work_rows = _work_rows(context, admission, work_observations, now, cancel_event, reasons)
    service_join = _service_join(context, reasons)
    complete = dispatch == "matched" and not reasons.intersection(
        {
            "scope_mismatch",
            "original_digest_mismatch",
            "recovery_mismatch",
            "roster_mismatch",
            "roster_lineage_mismatch",
            "provisioning_incomplete",
        }
    )
    work_join = "matched"
    if (
        not complete
        or "work_set_mismatch" in reasons
        or any(
            row.execution_join == "unknown"
            or row.descendant_join == "unknown"
            or row.remote_outcome_join == "unknown"
            for row in work_rows
        )
    ):
        work_join = "unknown"
    elif any(row.execution_join == "running" for row in work_rows):
        work_join = "pending"
    provider_join = "matched"
    if (
        not complete
        or not profile_ok
        or reasons.intersection({"grant_set_mismatch", "resource_id_collision"})
        or any(
            row.creation_join != "matched"
            or row.ownership_join in ("unknown", "foreign_or_changed")
            or row.removal_join == "unknown"
            for row in grant_rows
        )
    ):
        provider_join = "unknown"
    elif any(row.removal_join == "pending" for row in grant_rows):
        provider_join = "pending"
    lease = context["lease"]
    if (
        lease["dispatch_denied"]
        and dispatch != "matched"
        or lease["remote_work_quiescent"]
        and work_join != "matched"
        or lease["provider_grants_removed"]
        and provider_join != "matched"
        or any(
            grant["removal_verified"] and row.removal_join != "matched"
            for grant, row in zip(lease["owned_grants"], grant_rows, strict=True)
        )
    ):
        reasons.add("lease_claim_unproven")
    denied = bool(reasons.intersection(_REASONS[:9]))
    authority_join = (
        "unavailable" if "authority_unavailable" in reasons else "denied" if denied else "matched"
    )
    code = (
        "denied"
        if denied
        else "reconciliation_required"
        if reasons - _PENDING
        else "cleanup_pending"
        if reasons
        else "evidence_joined"
    )
    service = context["service"]
    effect_key = _fingerprint(
        "task-access-cleanup-effect-key-v1",
        {
            name: service[name]
            for name in ("owner_kind", "owner_id", "operation", "action_id", "request_digest")
        },
    )
    result = CleanupCandidate(
        code,
        tuple(reason for reason in _REASONS if reason in reasons),
        context["intent"]["cleanup_id"],
        hashlib.sha256(lease_json).hexdigest(),
        _fingerprint("task-access-cleanup-input-v1", context["projection"]),
        effect_key,
        authority_join,
        dispatch,
        work_join,
        provider_join,
        service_join,
        grant_rows,
        work_rows,
        unresolved,
        context["held"],
        service["reservation_id"],
    )
    _cancel(cancel_event)
    return result
