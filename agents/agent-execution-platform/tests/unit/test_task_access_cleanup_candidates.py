"""Hand-built owner snapshots; fixtures never perform or authenticate cleanup."""

from __future__ import annotations

import hashlib
import json
import traceback
from dataclasses import FrozenInstanceError, asdict, fields, is_dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from threading import Event

import pytest

from ai_support.contracts import canonical_json
from ai_support.task_permissions import cleanup_candidates as kernel
from ai_support.task_permissions.cleanup_candidates import (
    CleanupAdmissionSnapshot,
    CleanupAuthorityRecord,
    CleanupProviderProfile,
    CleanupServiceReceipt,
    CreationAttempt,
    GrantCreationObservation,
    GrantEvidence,
    GrantOwnershipObservation,
    GrantRemovalObservation,
    OwnedWorkEntry,
    OwnerReceiptPin,
    ReservationPin,
    TrustedCleanupRead,
    WorkObservation,
    _inspect_task_access_cleanup,
)

_NOW = datetime(2026, 12, 1, tzinfo=UTC)
_PAST = _NOW - timedelta(minutes=1)
_FUTURE = _NOW + timedelta(minutes=10)
_SHA = "a" * 64
_OTHER = "b" * 64
_KINDS = (
    "service_account",
    "group",
    "membership",
    "access_permit",
    "authorized_key",
    "role",
    "role_binding",
)
_DIGEST_KINDS = {
    CleanupAdmissionSnapshot: "cleanup-admission-snapshot-v1",
    CleanupAuthorityRecord: "cleanup-authority-record-v1",
    CleanupProviderProfile: "cleanup-provider-profile-v1",
    GrantCreationObservation: "cleanup-grant-creation-v1",
    GrantOwnershipObservation: "cleanup-grant-ownership-v1",
    GrantRemovalObservation: "cleanup-grant-removal-v1",
    WorkObservation: "cleanup-work-observation-v1",
    CleanupServiceReceipt: "cleanup-service-receipt-v1",
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def projection(value):
    if is_dataclass(value):
        return projection(asdict(value))
    if isinstance(value, dict):
        return {key: projection(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [projection(item) for item in value]
    if isinstance(value, bytes):
        return {"sha256": sha(value), "byte_count": len(value)}
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return value


def fingerprint(kind, value):
    return sha(canonical_json({"version": 1, "kind": kind, "value": projection(value)}))


def record_digest(record):
    value = asdict(record)
    del value["evidence_pin"]
    return fingerprint(_DIGEST_KINDS[type(record)], value)


def pin(role, record_id, *, owner="owner", issuer="issuer", revision=1):
    return OwnerReceiptPin(role, owner, issuer, record_id, revision, _SHA, _OTHER)


def seal(record):
    return replace(
        record, evidence_pin=replace(record.evidence_pin, record_sha256=record_digest(record))
    )


def publish(data):
    """Pin changed records explicitly; do not repair their correspondence fields."""
    data = dict(data)
    for name in ("admission", "authority", "provider_profile", "service_receipt"):
        if data[name] is not None:
            data[name] = seal(data[name])
    data["grants"] = tuple(
        replace(
            row,
            **{
                name: seal(getattr(row, name)) if getattr(row, name) is not None else None
                for name in ("creation", "ownership", "removal")
            },
        )
        for row in data["grants"]
    )
    data["work_observations"] = tuple(seal(row) for row in data["work_observations"])
    records = [data["admission"], data["authority"]]
    if data["provider_profile"]:
        records.append(data["provider_profile"])
    records.extend(
        record
        for row in data["grants"]
        for record in (row.creation, row.ownership, row.removal)
        if record is not None
    )
    records.extend(data["work_observations"])
    if data["service_receipt"]:
        records.append(data["service_receipt"])
    data["trusted_read"] = replace(
        data["trusted_read"], pins=tuple(record.evidence_pin for record in records)
    )
    return data


def binding(**changes):
    return {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "case_id": "case",
        "generation": 1,
        "task_id": "task",
        "objective_revision": 1,
        "execution_epoch": 1,
        "recovery_generation": "recovery",
        "principal_id": "principal",
        "audience_id": "audience",
        "project_authorization_revision": 1,
        "run_id": "run",
        **changes,
    }


def effect(action, request, *, identity="effect", reservation="spend", state="succeeded"):
    return canonical_json(
        {
            "effect_id": identity,
            "action_id": action,
            "request_digest": request,
            "state": state,
            "remote_receipt_id": "batch-remote-receipt",
            "reservation_id": reservation,
            "submitted_at": "2026-11-30T23:59:00Z",
            "verified_at": "2026-12-01T00:00:00Z",
            "result_artifact_id": None,
        }
    )


@pytest.fixture(scope="module")
def schema():
    raw = (Path(__file__).parents[2] / "docs/contracts/schemas/domain.schema.json").read_bytes()
    assert len(raw) == 1_493_392
    assert sha(raw) == "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
    return raw


def fixture(schema, *, grant_count=1, job_count=3, attempt_count=1):
    root_binding = binding()
    raw_binding = canonical_json(root_binding)
    original_grants = [
        {
            "provider": "adapter",
            "resource_kind": "group",
            "resource_id": f"g{i}",
            "principal_id": "principal",
            "group_id": "group",
            "creation_action_id": "create",
            "ownership_digest": _SHA,
            "provider_receipt_id": f"provider-receipt-{i}",
            "removal_verified": False,
        }
        for i in range(grant_count)
    ]
    approval = {
        "approval_id": "approval",
        "purpose": "task_authorization",
        "manifest_digest": _SHA,
        "assessment_digest": _SHA,
        "decision_digest": _SHA,
        "approver_principal_id": "approver",
        "authentication_evidence_id": "authentication",
        "authority_evidence_id": "authority",
        "separation_of_duties_satisfied": True,
        "approved_action_ids": [],
        "decided_at": "2026-11-01T00:00:00Z",
        "expires_at": "2026-11-02T00:00:00Z",
    }
    lease = {
        "lease_id": "lease",
        "binding": root_binding,
        "agent_instance_id": "agent",
        "manifest_id": "manifest",
        "manifest_digest": _SHA,
        "assessment_id": "assessment",
        "executor_identity_id": "executor",
        "approval_bindings": [approval],
        "status": "cleanup_pending",
        "owned_grants": original_grants,
        "provisioning_verified": False,
        "expires_at": "2026-11-02T00:00:00Z",
        "revocation_generation": 2,
        "dispatch_denied": False,
        "remote_work_quiescent": False,
        "provider_grants_removed": False,
        "cleanup_intent_id": "cleanup",
        "cleanup_receipt_id": "cleanup-effect",
    }
    lease_json = canonical_json(lease)
    intent = {
        "cleanup_id": "cleanup",
        "tenant_id": "tenant",
        "application_project_id": "project",
        "lease_id": "lease",
        "lease_digest": sha(lease_json),
        "owned_grant_ids": [item["resource_id"] for item in original_grants],
        "owned_remote_work_ids": [f"job{i}" for i in range(job_count)],
        "cleanup_plan_digest": _SHA,
        "authorization_decision_id": "cleanup-decision",
        "recovery_generation": "recovery",
        "expires_at": "2026-12-01T00:10:00Z",
    }
    intent_json = canonical_json(intent)
    service = {
        "action_id": "cleanup-action",
        "tenant_id": "tenant",
        "application_project_id": "project",
        "owner_kind": "task_access_cleanup",
        "owner_id": "cleanup",
        "operation": "task_access_cleanup",
        "destination_binding_id": "destination",
        "payload_manifest_id": "payload",
        "request_digest": _OTHER,
        "policy_digest": _SHA,
        "authorization_decision_id": "cleanup-decision",
        "audience_id": "audience",
        "reservation_id": "cleanup-reservation",
        "recovery_generation": "recovery",
        "expires_at": "2026-12-01T00:09:00Z",
    }
    service_json = canonical_json(service)
    resource_pin = ReservationPin("resource", "resource-owner", "resource-reservation", _SHA)
    spend_pin = ReservationPin("spend", "spend-owner", "spend", _SHA)
    jobs = []
    for i in range(job_count):
        relationship = (
            "root" if i == 0 or i > 2 else "same_task_descendant" if i == 1 else "child_task"
        )
        child = relationship == "child_task"
        jobs.append(
            OwnedWorkEntry(
                f"job{i}",
                i,
                relationship,
                None if relationship == "root" else f"job{i - 1}",
                "child-lease" if child else "lease",
                canonical_json(
                    binding(task_id="child-task", execution_epoch=9, principal_id="child-principal")
                )
                if child
                else raw_binding,
                "child-manifest" if child else "manifest",
                _SHA,
                "child-executor" if child else "executor",
                f"operation{i}",
                f"work-attempt{i}",
                _SHA,
                "controller",
                "observer",
                _SHA,
                "local",
                None,
                f"containment{i}",
                "incarnation",
                "resource-owner",
                (resource_pin,),
            )
        )
    attempts = tuple(
        CreationAttempt(
            f"attempt{i}",
            i,
            "create",
            _SHA,
            effect("create", _SHA, identity=f"creation-effect{i}"),
            "adapter",
            "resources_known" if i == 0 and grant_count else "proven_not_created",
            tuple(item["resource_id"] for item in original_grants) if i == 0 else (),
            _SHA,
            (spend_pin,),
        )
        for i in range(attempt_count)
    )
    admission = CleanupAdmissionSnapshot(
        pin("admission", "admission", revision=7),
        "cleanup",
        "lease",
        sha(lease_json),
        sha(raw_binding),
        "manifest",
        _SHA,
        "executor",
        2,
        "recovery",
        7,
        "fence",
        _SHA,
        _PAST,
        "closed",
        "closed",
        "closed",
        tuple(jobs),
        attempts,
    )
    operations = (
        ("read_original_receipts",)
        + (("stop_owned_work",) if job_count else ())
        + (("remove_owned_grants",) if grant_count else ())
    )
    authority = CleanupAuthorityRecord(
        pin("authority", "authority"),
        "cleanup",
        "cleanup",
        "cleanup-action",
        sha(service_json),
        _OTHER,
        _SHA,
        "cleanup-decision",
        _SHA,
        "audience",
        "cleanup-reservation",
        "recovery",
        "approved",
        _PAST,
        _FUTURE,
        operations,
        "clear",
        "clear",
        "clear",
        "clear",
        "clear",
    )
    profile = (
        CleanupProviderProfile(
            pin("provider_profile", "profile", owner="provider-owner", issuer="provider-observer"),
            "adapter",
            "profile",
            _SHA,
            _SHA,
            "qualified",
            _KINDS,
            "exact_original_incarnation",
            _PAST,
            _FUTURE,
        )
        if grant_count or attempt_count
        else None
    )
    grants = []
    for i, original in enumerate(original_grants):
        grant_sha = sha(canonical_json(original))
        creation = seal(
            GrantCreationObservation(
                pin("creation", f"creation{i}", owner="provider-owner", issuer="provider-observer"),
                grant_sha,
                sha(lease_json),
                sha(raw_binding),
                _SHA,
                "executor",
                "attempt0",
                "create",
                _SHA,
                "creation-effect0",
                sha(attempts[0].effect_receipt_json),
                "adapter",
                _SHA,
                f"g{i}",
                "group",
                "principal",
                "group",
                f"provider-receipt-{i}",
                _SHA,
                _SHA,
                f"incarnation{i}",
                "created_for_lease",
                _SHA,
                _SHA,
            )
        )
        ownership = GrantOwnershipObservation(
            pin("ownership", f"ownership{i}", owner="provider-owner", issuer="provider-observer"),
            grant_sha,
            record_digest(creation),
            "adapter",
            _SHA,
            f"g{i}",
            f"incarnation{i}",
            None,
            "absent_original",
            _SHA,
            _PAST,
            _FUTURE,
        )
        removal = GrantRemovalObservation(
            pin("removal", f"removal{i}", owner="provider-owner", issuer="provider-observer"),
            grant_sha,
            record_digest(creation),
            "cleanup",
            "cleanup",
            "cleanup-action",
            _OTHER,
            "adapter",
            _SHA,
            f"g{i}",
            f"incarnation{i}",
            f"removal{i}",
            _SHA,
            "removed",
            _SHA,
            _PAST,
            _FUTURE,
        )
        grants.append(GrantEvidence(f"g{i}", creation, ownership, removal))
    observations = tuple(
        WorkObservation(
            pin("work", f"work{i}", owner="controller", issuer="observer"),
            job.owned_remote_work_id,
            fingerprint("cleanup-owned-work-entry-v1", job),
            _SHA,
            job.admitted_operation_id,
            job.attempt_id,
            "controller",
            _SHA,
            job.containment_id,
            job.immutable_generation,
            "quiescent",
            "quiescent"
            if any(child.parent_work_id == job.owned_remote_work_id for child in jobs)
            else "proven_none",
            _SHA,
            _SHA,
            None,
            "not_applicable",
            None,
            _PAST,
            _FUTURE,
        )
        for i, job in enumerate(jobs)
    )
    receipt = CleanupServiceReceipt(
        pin("service_receipt", "service"),
        effect(
            "cleanup-action", _OTHER, identity="cleanup-effect", reservation="cleanup-reservation"
        ),
    )
    read = TrustedCleanupRead(
        "evaluation",
        "tenant",
        "project",
        "cleanup",
        "recovery",
        "transaction",
        _NOW,
        _FUTURE,
        sha(lease_json),
        sha(intent_json),
        sha(service_json),
        (),
    )
    return publish(
        {
            "lease_json": lease_json,
            "cleanup_intent_json": intent_json,
            "service_intent_json": service_json,
            "admission": admission,
            "provider_profile": profile,
            "grants": tuple(grants),
            "work_observations": observations,
            "authority": authority,
            "service_receipt": receipt,
            "trusted_read": read,
            "schema_bytes": schema,
            "now": _NOW,
            "cancel_event": Event(),
        }
    )


def inspect(data):
    return _inspect_task_access_cleanup(**data)


def change_grant(data, field, **changes):
    row = data["grants"][0]
    changed = replace(row, **{field: replace(getattr(row, field), **changes)})
    return publish({**data, "grants": (changed, *data["grants"][1:])})


def change_work(data, index=0, **changes):
    rows = list(data["work_observations"])
    rows[index] = replace(rows[index], **changes)
    return publish({**data, "work_observations": tuple(rows)})


def fails(code):
    return pytest.raises(ValueError, match="^cleanup_candidate_" + code + "$")


def rebind_lease(data, lease):
    """Explicitly retain a different original fixture and refresh its dependent pins."""
    raw = canonical_json(lease)
    intent = json.loads(data["cleanup_intent_json"])
    intent["lease_digest"] = sha(raw)
    intent_raw = canonical_json(intent)
    originals = {grant["resource_id"]: grant for grant in lease["owned_grants"]}
    rows = []
    for row in data["grants"]:
        if row.resource_id not in originals:
            rows.append(row)
            continue
        grant_sha = sha(canonical_json(originals[row.resource_id]))
        creation = (
            seal(replace(row.creation, lease_sha256=sha(raw), grant_sha256=grant_sha))
            if row.creation
            else None
        )
        ownership = (
            replace(
                row.ownership,
                grant_sha256=grant_sha,
                creation_record_sha256=record_digest(creation),
            )
            if row.ownership and creation
            else row.ownership
        )
        removal = (
            replace(
                row.removal, grant_sha256=grant_sha, creation_record_sha256=record_digest(creation)
            )
            if row.removal and creation
            else row.removal
        )
        rows.append(replace(row, creation=creation, ownership=ownership, removal=removal))
    return publish(
        {
            **data,
            "lease_json": raw,
            "cleanup_intent_json": intent_raw,
            "admission": replace(data["admission"], lease_sha256=sha(raw)),
            "grants": tuple(rows),
            "trusted_read": replace(
                data["trusted_read"],
                original_lease_sha256=sha(raw),
                cleanup_intent_sha256=sha(intent_raw),
            ),
        }
    )


def test_complete_original_receipts_join_independent_dimensions_and_exact_fingerprints(schema):
    data = fixture(schema)
    result = inspect(data)
    assert result.code == "evidence_joined" and result.reason_codes == ()
    assert (
        result.authority_join,
        result.dispatch_denial_join,
        result.work_join,
        result.provider_removal_join,
        result.service_receipt_join,
    ) == ("matched",) * 5
    assert result.cleanup_id == "cleanup" and result.original_lease_sha256 == sha(
        data["lease_json"]
    )
    assert result.grant_rows[0].creation_join == result.grant_rows[0].removal_join == "matched"
    assert result.grant_rows[0].ownership_join == "absent_original"
    assert [row.owned_remote_work_id for row in result.work_rows] == ["job0", "job1", "job2"]
    assert result.work_rows[2].entry_sha256 == fingerprint(
        "cleanup-owned-work-entry-v1", data["admission"].jobs[2]
    )
    expected = {
        key: value for key, value in data.items() if key not in ("schema_bytes", "cancel_event")
    }
    expected["schema_sha256"] = sha(schema)
    assert result.input_fingerprint == fingerprint("task-access-cleanup-input-v1", expected)
    service = json.loads(data["service_intent_json"])
    expected_key = {
        key: service[key]
        for key in ("owner_kind", "owner_id", "operation", "action_id", "request_digest")
    }
    assert result.service_effect_key_sha256 == fingerprint(
        "task-access-cleanup-effect-key-v1", expected_key
    )
    assert [pin.kind for pin in result.held_reservations] == ["resource", "spend"]
    assert result.cleanup_service_reservation_id == "cleanup-reservation"
    assert result.qualified_for_runtime is result.effect_authorized is False


def test_authenticated_empty_cleanup_needs_no_provider_and_still_needs_service_owner(schema):
    data = fixture(schema, grant_count=0, job_count=0, attempt_count=0)
    result = inspect(data)
    assert (
        result.code == "evidence_joined"
        and result.work_join == result.provider_removal_join == "matched"
    )
    assert result.held_reservations == () and result.grant_rows == result.work_rows == ()
    pending = inspect(publish({**data, "service_receipt": None}))
    assert pending.code == "cleanup_pending" and pending.service_receipt_join == "pending"
    with fails("receipt_pin"):
        inspect({**data, "trusted_read": replace(data["trusted_read"], pins=())})


@pytest.mark.parametrize(
    "field", ["ordinary_admission", "child_admission", "provisioning_admission"]
)
@pytest.mark.parametrize("state", ["open", "unknown"])
def test_every_admission_path_must_be_closed_even_for_empty_dimensions(schema, field, state):
    data = fixture(schema, grant_count=0, job_count=0, attempt_count=0)
    result = inspect(publish({**data, "admission": replace(data["admission"], **{field: state})}))
    assert "admission_not_closed" in result.reason_codes
    assert result.dispatch_denial_join == state
    assert result.work_join == result.provider_removal_join == "unknown"


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("status", "revoked", "provider_profile_unavailable"),
        ("provider", "other", "provider_profile_unsupported"),
        ("identity_mode", "resource_name", "provider_profile_unsupported"),
        ("supported_resource_kinds", ("role",), "provider_profile_unsupported"),
        ("valid_until", _NOW, "observation_expired"),
    ],
)
def test_provider_qualification_and_currentness_cannot_be_inferred(schema, field, value, reason):
    data = fixture(schema)
    result = inspect(
        publish({**data, "provider_profile": replace(data["provider_profile"], **{field: value})})
    )
    assert reason in result.reason_codes and result.provider_removal_join == "unknown"
    assert result.grant_rows[0].creation_join == "unknown"


def test_missing_profile_and_multiple_provider_evidence_do_not_choose_a_namespace(schema):
    data = fixture(schema)
    assert (
        "provider_profile_unavailable"
        in inspect(publish({**data, "provider_profile": None})).reason_codes
    )
    result = inspect(change_grant(data, "ownership", provider="other"))
    assert "provider_profile_unsupported" in result.reason_codes


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("origin", "preexisting", "preexisting_grant"),
        ("origin", "unknown", "creation_unproven"),
        ("incarnation_id", None, "creation_unproven"),
        ("initial_removal_authorization_sha256", None, "creation_unproven"),
        ("principal_id", "foreign", "creation_unproven"),
        ("group_id", "foreign", "creation_unproven"),
        ("manifest_digest", _OTHER, "creation_unproven"),
        ("executor_identity_id", "foreign", "creation_unproven"),
        ("root_binding_sha256", _OTHER, "creation_unproven"),
        ("provider_receipt_id", "wrong", "creation_unproven"),
        ("creation_effect_receipt_sha256", _OTHER, "creation_unproven"),
        ("creation_action_id", "replacement", "effect_identity_conflict"),
        ("creation_request_digest", _OTHER, "effect_identity_conflict"),
    ],
)
def test_original_creation_correspondence_is_complete(schema, field, value, reason):
    result = inspect(change_grant(fixture(schema), "creation", **{field: value}))
    assert reason in result.reason_codes and result.provider_removal_join == "unknown"


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("checked_incarnation_id", "reused-name-new-incarnation", "ownership_changed"),
        ("observed_ownership_digest", _OTHER, "ownership_changed"),
        ("state", "foreign_or_changed", "ownership_changed"),
        ("state", "unknown", "ownership_unknown"),
        ("valid_until", _NOW, "observation_expired"),
    ],
)
def test_current_ownership_refuses_foreign_edits_reuse_and_expiry(schema, field, value, reason):
    result = inspect(change_grant(fixture(schema), "ownership", **{field: value}))
    assert reason in result.reason_codes and result.grant_rows[0].removal_join == "unknown"


def test_absence_without_removal_receipt_remains_pending_and_present_conflicts_with_removed(schema):
    data = fixture(schema)
    row = replace(data["grants"][0], removal=None)
    result = inspect(publish({**data, "grants": (row,)}))
    assert result.code == "cleanup_pending" and result.provider_removal_join == "pending"
    result = inspect(
        change_grant(data, "ownership", state="present_owned", observed_ownership_digest=_SHA)
    )
    assert "removal_conflict" in result.reason_codes and result.provider_removal_join == "unknown"
    pending = change_grant(data, "ownership", state="present_owned", observed_ownership_digest=_SHA)
    pending = change_grant(pending, "removal", state="present", absence_observation_sha256=None)
    assert inspect(pending).provider_removal_join == "pending"


def test_one_creation_action_can_produce_multiple_grants(schema):
    result = inspect(fixture(schema, grant_count=2))
    assert result.code == "evidence_joined" and len(result.grant_rows) == 2


@pytest.mark.parametrize("missing", [False, True])
def test_unknown_creation_keeps_known_resources_and_all_reservations_held(schema, missing):
    data = fixture(schema)
    attempt = replace(
        data["admission"].creation_attempts[0],
        outcome="unknown",
        effect_receipt_json=None
        if missing
        else data["admission"].creation_attempts[0].effect_receipt_json,
    )
    result = inspect(
        publish({**data, "admission": replace(data["admission"], creation_attempts=(attempt,))})
    )
    assert result.code == "reconciliation_required" and result.unresolved_creation_attempt_ids == (
        "attempt0",
    )
    assert result.provider_removal_join == "unknown" and len(result.held_reservations) == 2
    assert "provisioning_incomplete" in result.reason_codes


def test_unknown_provisioning_with_no_known_ids_does_not_join_empty_cleanup(schema):
    data = fixture(schema, grant_count=0, job_count=0)
    attempt = replace(
        data["admission"].creation_attempts[0], outcome="unknown", effect_receipt_json=None
    )
    data = publish({**data, "admission": replace(data["admission"], creation_attempts=(attempt,))})
    result = inspect(data)
    assert result.provider_removal_join == result.work_join == "unknown"
    assert result.unresolved_creation_attempt_ids == ("attempt0",)
    assert result.held_reservations[0].kind == "spend"


@pytest.mark.parametrize(
    "field,value",
    [
        ("state", "running"),
        ("state", "unknown"),
        ("execution_proof_sha256", None),
        ("descendant_proof_sha256", None),
        ("descendants", "unknown"),
    ],
)
def test_parent_exit_does_not_hide_child_or_descendant_uncertainty(schema, field, value):
    result = inspect(change_work(fixture(schema), index=2, **{field: value}))
    assert result.work_join != "matched" and "descendants_unproven" in result.reason_codes
    assert result.provider_removal_join == "matched"


def test_naturally_completed_failed_remote_work_needs_original_reconciliation(schema):
    data = fixture(schema, job_count=1)
    job = replace(data["admission"].jobs[0], execution_kind="provider", provider="adapter")
    observation = replace(
        data["work_observations"][0],
        entry_sha256=fingerprint("cleanup-owned-work-entry-v1", job),
        remote_outcome="failed",
        reconciliation_receipt_sha256=_SHA,
    )
    data = publish(
        {
            **data,
            "admission": replace(data["admission"], jobs=(job,)),
            "work_observations": (observation,),
        }
    )
    assert inspect(data).work_join == "matched"
    assert observation.stop_receipt_sha256 is None
    for changes in (
        {"remote_outcome": "unknown"},
        {"reconciliation_receipt_sha256": None},
        {"remote_outcome": "not_applicable"},
    ):
        result = inspect(change_work(data, **changes))
        assert result.work_join == "unknown" and "remote_outcome_unknown" in result.reason_codes


def test_not_started_parent_requires_every_admitted_descendant_not_started(schema):
    data = fixture(schema)
    changed = change_work(data, state="proven_not_started")
    assert "descendants_unproven" in inspect(changed).reason_codes
    changed = change_work(changed, index=1, state="proven_not_started")
    changed = change_work(changed, index=2, state="proven_not_started")
    assert inspect(changed).work_join == "matched"
    assert (
        "descendants_unproven" in inspect(change_work(data, descendants="proven_none")).reason_codes
    )


@pytest.mark.parametrize(
    "mutation", ["missing_parent", "duplicate_id", "duplicate_sequence", "out_of_order", "cycle"]
)
def test_admission_graph_requires_original_earlier_parents(schema, mutation):
    data = fixture(schema)
    jobs = list(data["admission"].jobs)
    if mutation == "missing_parent":
        jobs[1] = replace(jobs[1], parent_work_id="missing")
    elif mutation == "duplicate_id":
        jobs[1] = replace(jobs[1], owned_remote_work_id="job0")
    elif mutation == "duplicate_sequence":
        jobs[1] = replace(jobs[1], admission_sequence=0)
    elif mutation == "out_of_order":
        jobs.reverse()
    else:
        jobs[1] = replace(jobs[1], parent_work_id="job2")
    with fails("graph"):
        inspect(publish({**data, "admission": replace(data["admission"], jobs=tuple(jobs))}))


def test_child_binding_has_own_task_and_lease_but_preserves_root_fence(schema):
    data = fixture(schema)
    child = replace(
        data["admission"].jobs[2], binding_json=canonical_json(binding()), owning_lease_id="lease"
    )
    result = inspect(
        publish(
            {
                **data,
                "admission": replace(data["admission"], jobs=(*data["admission"].jobs[:2], child)),
            }
        )
    )
    assert "roster_lineage_mismatch" in result.reason_codes
    child = replace(
        data["admission"].jobs[2],
        binding_json=canonical_json(binding(task_id="child", generation=2)),
    )
    result = inspect(
        publish(
            {
                **data,
                "admission": replace(data["admission"], jobs=(*data["admission"].jobs[:2], child)),
            }
        )
    )
    assert "roster_lineage_mismatch" in result.reason_codes


@pytest.mark.parametrize(
    "mutation", ["duplicate", "wrong_owner", "contradictory_sha", "receipt_reservation"]
)
def test_reservations_are_exact_original_held_identities(schema, mutation):
    data = fixture(schema)
    job = data["admission"].jobs[0]
    pin0 = job.reservations[0]
    if mutation == "receipt_reservation":
        attempt = replace(
            data["admission"].creation_attempts[0],
            effect_receipt_json=effect("create", _SHA, reservation="wrong"),
        )
        data = publish(
            {**data, "admission": replace(data["admission"], creation_attempts=(attempt,))}
        )
    else:
        reservations = (
            (pin0, pin0)
            if mutation == "duplicate"
            else (replace(pin0, owner_id="wrong"),)
            if mutation == "wrong_owner"
            else (replace(pin0, admission_sha256=_OTHER),)
        )
        job = replace(job, reservations=reservations)
        data = publish(
            {
                **data,
                "admission": replace(data["admission"], jobs=(job, *data["admission"].jobs[1:])),
            }
        )
    with fails("reservation_conflict"):
        inspect(data)


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("status", "revoked", "authority_denied"),
        ("status", "unavailable", "authority_unavailable"),
        ("expires_at", _NOW, "authority_expired"),
        ("valid_after", _NOW + timedelta(seconds=1), "authority_expired"),
        ("operations", ("read_original_receipts",), "authority_scope_mismatch"),
        ("tenant_fence", "deny", "protected_freeze"),
        ("recovery_fence", "unknown", "protected_freeze"),
        ("action_id", "replacement", "effect_identity_conflict"),
        ("recovery_generation", "new", "recovery_mismatch"),
    ],
)
def test_independent_cleanup_authority_never_clears_fences_or_renews_expiry(
    schema, field, value, reason
):
    data = fixture(schema)
    result = inspect(publish({**data, "authority": replace(data["authority"], **{field: value})}))
    assert result.code == "denied" and reason in result.reason_codes
    assert result.held_reservations


@pytest.mark.parametrize(
    "state,join,reason",
    [
        ("submitted", "pending", "service_receipt_pending"),
        ("unknown", "unknown", "service_receipt_unknown"),
        ("reconciliation_required", "unknown", "service_receipt_unknown"),
        ("failed", "unknown", "service_receipt_conflict"),
        ("denied", "unknown", "service_receipt_conflict"),
        ("canceled", "unknown", "service_receipt_conflict"),
    ],
)
def test_service_receipt_never_replaces_physical_evidence_or_reissues_effect(
    schema, state, join, reason
):
    data = fixture(schema)
    receipt = replace(
        data["service_receipt"],
        effect_receipt_json=effect(
            "cleanup-action",
            _OTHER,
            identity="cleanup-effect",
            reservation="cleanup-reservation",
            state=state,
        ),
    )
    result = inspect(publish({**data, "service_receipt": receipt}))
    assert result.service_receipt_join == join and reason in result.reason_codes
    assert result.work_join == result.provider_removal_join == "matched"
    assert result.service_effect_key_sha256 == inspect(data).service_effect_key_sha256


def test_pins_and_authenticated_issuers_are_required_even_when_authority_denies(schema):
    data = fixture(schema)
    bad = replace(data["authority"], status="denied")
    with fails("receipt_pin"):
        inspect({**data, "authority": bad})
    for mutation in ("missing", "extra", "duplicate"):
        pins0 = data["trusted_read"].pins
        changed = (
            pins0[:-1]
            if mutation == "missing"
            else (*pins0, replace(pins0[0], record_id="extra"))
            if mutation == "extra"
            else (*pins0, pins0[0])
        )
        with fails("receipt_pin"):
            inspect({**data, "trusted_read": replace(data["trusted_read"], pins=changed)})
    owner = data["grants"][0].ownership
    owner = replace(owner, evidence_pin=replace(owner.evidence_pin, issuer_principal_id="runner"))
    with fails("receipt_pin"):
        inspect(publish({**data, "grants": (replace(data["grants"][0], ownership=owner),)}))


def test_admission_revision_and_original_json_hashes_are_not_replaceable(schema):
    data = fixture(schema)
    with fails("receipt_pin"):
        inspect(publish({**data, "admission": replace(data["admission"], admission_revision=8)}))
    changed = replace(data["trusted_read"], original_lease_sha256=_OTHER)
    result = inspect({**data, "trusted_read": changed})
    assert result.code == "denied" and "original_digest_mismatch" in result.reason_codes


def test_time_requires_exact_snapshot_and_possible_chronology(schema):
    data = fixture(schema)
    for read in (
        replace(data["trusted_read"], observed_at=_PAST),
        replace(data["trusted_read"], valid_until=_PAST),
    ):
        with fails("time"):
            inspect({**data, "trusted_read": read})
    with fails("time"):
        inspect({**data, "now": _NOW.replace(tzinfo=timezone(timedelta(hours=1)))})
    with fails("time"):
        inspect(publish({**data, "admission": replace(data["admission"], fenced_at=_FUTURE)}))


@pytest.mark.parametrize(
    "field,raw,code",
    [
        ("lease_json", b"{}", "schema"),
        ("lease_json", b"", "bounds"),
        ("lease_json", b'{"a":1,"a":2}', "json"),
        ("lease_json", b"\xff", "json"),
        ("lease_json", b"[" * 33 + b"0" + b"]" * 33, "bounds"),
        ("service_intent_json", b" " * 16385, "bounds"),
        ("schema_bytes", b"{}", "schema"),
    ],
)
def test_original_type_json_schema_and_bounds_fail_closed(schema, field, raw, code):
    with fails(code):
        inspect({**fixture(schema), field: raw})


@pytest.mark.parametrize("authority_status", ["approved", "denied"])
@pytest.mark.parametrize("scalar,code", [("digest", "bounds"), ("integer", "type")])
def test_public_scalar_exactness_precedes_authority_selection(
    schema, authority_status, scalar, code
):
    data = fixture(schema, grant_count=0, job_count=0, attempt_count=0)
    data["authority"] = replace(data["authority"], status=authority_status)
    lease = json.loads(data["lease_json"])
    if scalar == "digest":
        lease["approval_bindings"][0]["assessment_digest"] = _SHA + "\n"
    else:
        # This is canonical JSON and a mathematical integer under JSON Schema,
        # but it is not an exact UInt in the selected cleanup profile.
        lease["binding"]["execution_epoch"] = 1e21
        data["admission"] = replace(
            data["admission"], root_binding_sha256=sha(canonical_json(lease["binding"]))
        )
    data = rebind_lease(data, lease)
    assert canonical_json(json.loads(data["lease_json"])) == data["lease_json"]
    assert data["admission"].lease_sha256 == sha(data["lease_json"])
    assert data["admission"].root_binding_sha256 == sha(canonical_json(lease["binding"]))
    with fails(code):
        inspect(data)


@pytest.mark.parametrize(
    "document,path",
    [
        ("lease_json", ("manifest_digest",)),
        ("lease_json", ("approval_bindings", 0, "manifest_digest")),
        ("lease_json", ("approval_bindings", 0, "assessment_digest")),
        ("lease_json", ("approval_bindings", 0, "decision_digest")),
        ("lease_json", ("owned_grants", 0, "ownership_digest")),
        ("cleanup_intent_json", ("lease_digest",)),
        ("cleanup_intent_json", ("cleanup_plan_digest",)),
        ("service_intent_json", ("request_digest",)),
        ("service_intent_json", ("policy_digest",)),
    ],
)
def test_sha_exactness_covers_every_admitted_public_digest_field(schema, document, path):
    data = fixture(schema)
    value = json.loads(data[document])
    parent = value
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = _SHA + "\n"
    if document == "lease_json":
        data = rebind_lease(data, value)
    else:
        data[document] = canonical_json(value)
        pin_name = (
            "cleanup_intent_sha256"
            if document == "cleanup_intent_json"
            else "service_intent_sha256"
        )
        data["trusted_read"] = replace(data["trusted_read"], **{pin_name: sha(data[document])})
        data = publish(data)
    with fails("bounds"):
        inspect(data)


@pytest.mark.parametrize("owner", ["creation_attempt", "service_receipt"])
@pytest.mark.parametrize(
    "field,value,code",
    [("request_digest", _SHA + "\n", "bounds"), ("remote_receipt_id", False, "type")],
)
def test_original_effect_receipt_scalars_are_checked_for_both_owners(
    schema, owner, field, value, code
):
    data = fixture(schema)
    original = (
        data["admission"].creation_attempts[0]
        if owner == "creation_attempt"
        else data["service_receipt"]
    )
    receipt = json.loads(original.effect_receipt_json)
    receipt[field] = value
    changed = replace(original, effect_receipt_json=canonical_json(receipt))
    if owner == "creation_attempt":
        data["admission"] = replace(data["admission"], creation_attempts=(changed,))
    else:
        data["service_receipt"] = changed
    with fails(code):
        inspect(publish(data))


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("execution_epoch", 1e21, "type"),
        ("objective_revision", 1e21, "type"),
        ("project_authorization_revision", True, "type"),
        ("generation", 1e21, "type"),
        ("case_id", False, "type"),
        ("principal_id", "p" * 513, "bounds"),
    ],
)
def test_nested_work_binding_scalars_cannot_hide_outside_the_root_lease(schema, field, value, code):
    data = fixture(schema)
    jobs = list(data["admission"].jobs)
    child_binding = json.loads(jobs[-1].binding_json)
    child_binding[field] = value
    jobs[-1] = replace(jobs[-1], binding_json=canonical_json(child_binding))
    with fails(code):
        inspect(publish({**data, "admission": replace(data["admission"], jobs=tuple(jobs))}))


def test_nullable_case_free_binding_and_maximum_exact_uint_remain_admitted(schema):
    data = fixture(schema, grant_count=0, job_count=0, attempt_count=0)
    lease = json.loads(data["lease_json"])
    lease["binding"].update(case_id=None, generation=None, execution_epoch=9_007_199_254_740_991)
    data["admission"] = replace(
        data["admission"], root_binding_sha256=sha(canonical_json(lease["binding"]))
    )
    result = inspect(rebind_lease(data, lease))
    assert result.code == "evidence_joined"


def test_noncanonical_bool_and_mutable_inputs_are_not_coerced(schema):
    data = fixture(schema)
    with fails("canonical"):
        inspect({**data, "lease_json": b" " + data["lease_json"]})
    for changed in (
        {"lease_json": bytearray(data["lease_json"])},
        {"grants": list(data["grants"])},
        {"admission": replace(data["admission"], admission_revision=True)},
    ):
        with fails("type"):
            inspect({**data, **changed})

    class HostileMeta(type):
        def __eq__(self, other):
            raise AssertionError("untrusted class comparison")

        def __hash__(self):
            raise AssertionError("untrusted class hashing")

    class Hostile(metaclass=HostileMeta):
        pass

    with fails("type"):
        inspect({**data, "admission": Hostile()})


def test_count_boundaries_and_duplicate_rows_are_enforced(schema):
    data = fixture(schema, grant_count=100, job_count=50, attempt_count=100)
    result = inspect(data)
    assert result.code == "evidence_joined" and len(data["trusted_read"].pins) == 354
    for changed in (
        {"grants": (*data["grants"], data["grants"][0])},
        {"work_observations": (*data["work_observations"], data["work_observations"][0])},
        {
            "admission": replace(
                data["admission"],
                creation_attempts=(
                    *data["admission"].creation_attempts,
                    data["admission"].creation_attempts[0],
                ),
            )
        },
        {
            "trusted_read": replace(
                data["trusted_read"],
                pins=(*data["trusted_read"].pins, data["trusted_read"].pins[0]),
            )
        },
    ):
        with fails("bounds"):
            inspect({**data, **changed})
    small = fixture(schema)
    with fails("bounds"):
        inspect(publish({**small, "grants": (*small["grants"], small["grants"][0])}))


def test_aggregate_bound_counts_original_bytes_and_complete_private_projections(schema):
    original = fixture(schema, grant_count=100, job_count=50, attempt_count=100)
    padded_fields = {
        "owner_id",
        "issuer_principal_id",
        "record_id",
        "controller_id",
        "observer_principal_id",
        "principal_id",
        "group_id",
        "incarnation_id",
        "checked_incarnation_id",
        "provider_receipt_id",
        "removal_receipt_id",
        "containment_id",
        "immutable_generation",
        "resource_owner_id",
    }

    def padded(value, width):
        if is_dataclass(value):
            return replace(
                value,
                **{
                    spec.name: (
                        getattr(value, spec.name).ljust(width, "\x01")
                        if spec.name in padded_fields and getattr(value, spec.name) is not None
                        else padded(getattr(value, spec.name), width)
                    )
                    for spec in fields(value)
                },
            )
        if isinstance(value, tuple):
            return tuple(padded(item, width) for item in value)
        return value

    def candidate(width):
        # Opaque IDs are valid codepoints; JSON escaping expands their retained
        # projections without violating any individual field or count bound.
        data = publish({name: padded(value, width) for name, value in original.items()})
        private = {
            name: projection(data[name])
            for name in (
                "admission",
                "provider_profile",
                "grants",
                "work_observations",
                "authority",
                "service_receipt",
                "trusted_read",
                "now",
                "lease_json",
                "cleanup_intent_json",
                "service_intent_json",
            )
        }
        private["schema_sha256"] = sha(schema)
        originals = [
            data[name] for name in ("lease_json", "cleanup_intent_json", "service_intent_json")
        ]
        originals.extend(job.binding_json for job in data["admission"].jobs)
        originals.extend(
            attempt.effect_receipt_json
            for attempt in data["admission"].creation_attempts
            if attempt.effect_receipt_json is not None
        )
        originals.append(data["service_receipt"].effect_receipt_json)
        return data, sum(len(raw) for raw in originals) + len(canonical_json(private))

    low, high = 64, 512
    assert candidate(low)[1] < 8_388_608 < candidate(high)[1]
    while high - low > 1:
        middle = (low + high) // 2
        if candidate(middle)[1] <= 8_388_608:
            low = middle
        else:
            high = middle
    admitted, admitted_bytes = candidate(low)
    refused, refused_bytes = candidate(high)
    assert admitted_bytes <= 8_388_608 < refused_bytes
    # These padded records deliberately do not claim matching public identity;
    # the lower case reaches semantic reconciliation, rather than a bounds error.
    assert inspect(admitted).code == "reconciliation_required"
    with fails("bounds"):
        inspect(refused)


def test_cancellation_immutability_and_sanitized_diagnostics(schema, monkeypatch):
    data = fixture(schema)
    before = data["lease_json"]
    data["cancel_event"].set()
    with pytest.raises(RuntimeError, match="^cleanup_candidate_cancelled$"):
        inspect({**data, "schema_bytes": b"bad"})
    data["cancel_event"].clear()
    original = Event.is_set
    count = 0

    def during(self):
        nonlocal count
        count += 1
        return count > 4 or original(self)

    with monkeypatch.context() as patch:
        patch.setattr(Event, "is_set", during)
        with pytest.raises(RuntimeError, match="^cleanup_candidate_cancelled$"):
            inspect(data)
    result = inspect(data)
    assert data["lease_json"] == before and not hasattr(result, "__dict__")
    assert "provider-receipt" not in repr(result)
    with pytest.raises(FrozenInstanceError):
        result.effect_authorized = True
    invalid = json.loads(data["lease_json"])
    invalid["extra"] = "private-content-marker"
    with fails("schema") as caught:
        inspect({**data, "lease_json": canonical_json(invalid)})
    assert "private-content-marker" not in "".join(traceback.format_exception(caught.value))


def test_public_grant_identity_collision_never_returns_a_positive_ambiguous_row(schema):
    data = fixture(schema, grant_count=2)
    lease = json.loads(data["lease_json"])
    lease["owned_grants"][1]["resource_id"] = "g0"
    lease["owned_grants"][1]["resource_kind"] = "role"
    result = inspect(rebind_lease(data, lease))
    assert "resource_id_collision" in result.reason_codes
    assert all(
        row.creation_join == row.ownership_join == row.removal_join == "unknown"
        for row in result.grant_rows
    )


@pytest.mark.parametrize(
    "field",
    ["dispatch_denied", "remote_work_quiescent", "provider_grants_removed", "removal_verified"],
)
def test_original_lease_flags_are_claims_and_never_replace_missing_evidence(schema, field):
    data = fixture(schema)
    lease = json.loads(data["lease_json"])
    if field == "removal_verified":
        lease["owned_grants"][0][field] = True
    else:
        lease[field] = True
    data = rebind_lease(data, lease)
    assert "lease_claim_unproven" not in inspect(data).reason_codes
    if field == "dispatch_denied":
        data = publish({**data, "admission": replace(data["admission"], child_admission="unknown")})
    elif field == "remote_work_quiescent":
        data = change_work(data, index=2, state="unknown")
    else:
        data = publish({**data, "grants": (replace(data["grants"][0], removal=None),)})
    assert "lease_claim_unproven" in inspect(data).reason_codes


def test_missing_extra_and_partial_evidence_sets_do_not_become_complete(schema):
    data = fixture(schema)
    result = inspect(publish({**data, "grants": ()}))
    assert "grant_set_mismatch" in result.reason_codes
    assert result.grant_rows[0].creation_join == result.grant_rows[0].removal_join == "unknown"
    result = inspect(publish({**data, "work_observations": data["work_observations"][:-1]}))
    assert (
        "work_set_mismatch" in result.reason_codes
        and result.work_rows[-1].execution_join == "unknown"
    )
    extra = replace(
        data["work_observations"][0],
        owned_remote_work_id="extra",
        evidence_pin=replace(data["work_observations"][0].evidence_pin, record_id="extra"),
    )
    assert (
        "work_set_mismatch"
        in inspect(
            publish({**data, "work_observations": (*data["work_observations"], extra)})
        ).reason_codes
    )
    intent = json.loads(data["cleanup_intent_json"])
    intent["owned_remote_work_ids"].pop()
    raw = canonical_json(intent)
    result = inspect(
        {
            **data,
            "cleanup_intent_json": raw,
            "trusted_read": replace(data["trusted_read"], cleanup_intent_sha256=sha(raw)),
        }
    )
    assert "roster_mismatch" in result.reason_codes and result.work_join == "unknown"


def test_failed_creation_receipt_alone_does_not_prove_nothing_was_created(schema):
    data = fixture(schema, grant_count=0, job_count=0)
    attempt = replace(
        data["admission"].creation_attempts[0],
        outcome="unknown",
        effect_receipt_json=effect("create", _SHA, state="failed"),
    )
    result = inspect(
        publish({**data, "admission": replace(data["admission"], creation_attempts=(attempt,))})
    )
    assert "provisioning_incomplete" in result.reason_codes
    attempt = replace(attempt, outcome="proven_not_created")
    result = inspect(
        publish({**data, "admission": replace(data["admission"], creation_attempts=(attempt,))})
    )
    assert result.code == "evidence_joined" and result.held_reservations


def test_creation_effect_identity_and_cross_attempt_resource_reuse_require_reconciliation(schema):
    data = fixture(schema)
    attempt = replace(
        data["admission"].creation_attempts[0], effect_receipt_json=effect("replacement", _SHA)
    )
    result = inspect(
        publish({**data, "admission": replace(data["admission"], creation_attempts=(attempt,))})
    )
    assert result.code == "denied" and "effect_identity_conflict" in result.reason_codes
    attempt = replace(
        data["admission"].creation_attempts[0], attempt_id="attempt1", admission_sequence=1
    )
    result = inspect(
        publish(
            {
                **data,
                "admission": replace(
                    data["admission"],
                    creation_attempts=(*data["admission"].creation_attempts, attempt),
                ),
            }
        )
    )
    assert result.unresolved_creation_attempt_ids == ("attempt0", "attempt1")
    assert "provisioning_incomplete" in result.reason_codes


def test_service_receipt_identity_and_observer_revision_have_different_effects(schema):
    data = fixture(schema)
    before = inspect(data)
    authority = replace(
        data["authority"], evidence_pin=replace(data["authority"].evidence_pin, record_revision=2)
    )
    after = inspect(publish({**data, "authority": authority}))
    assert before.service_effect_key_sha256 == after.service_effect_key_sha256
    assert before.input_fingerprint != after.input_fingerprint
    receipt = replace(
        data["service_receipt"],
        effect_receipt_json=effect("replacement-action", _OTHER, reservation="cleanup-reservation"),
    )
    result = inspect(publish({**data, "service_receipt": receipt}))
    assert result.code == "denied" and "effect_identity_conflict" in result.reason_codes
    lease = json.loads(data["lease_json"])
    lease["cleanup_receipt_id"] = "other-effect"
    assert "service_receipt_conflict" in inspect(rebind_lease(data, lease)).reason_codes


def test_all_protected_fences_and_impossible_service_expiry(schema):
    data = fixture(schema)
    for name in ("tenant", "installation", "security", "outbound", "recovery"):
        for state in ("deny", "unknown"):
            result = inspect(
                publish(
                    {**data, "authority": replace(data["authority"], **{name + "_fence": state})}
                )
            )
            assert result.code == "denied" and result.authority_join == "denied"
    service = json.loads(data["service_intent_json"])
    for expiry in (
        "2026-12-01T00:11:00Z",
        "2026-12-01T00:09:00.0000001Z",
        "2026-12-01T01:09:00+01:00",
    ):
        service["expires_at"] = expiry
        with fails("time"):
            inspect({**data, "service_intent_json": canonical_json(service)})


def test_reservation_tuple_eight_pin_boundary_remains_exact(schema):
    data = fixture(schema, job_count=1)
    job = data["admission"].jobs[0]
    reservations = tuple(
        sorted(
            (
                *job.reservations,
                *(ReservationPin("spend", "spend-owner", f"r{i}", _SHA) for i in range(7)),
            ),
            key=lambda pin: (pin.kind, pin.owner_id, pin.reservation_id),
        )
    )
    job = replace(job, reservations=reservations)
    observation = replace(
        data["work_observations"][0], entry_sha256=fingerprint("cleanup-owned-work-entry-v1", job)
    )
    changed = publish(
        {
            **data,
            "admission": replace(data["admission"], jobs=(job,)),
            "work_observations": (observation,),
        }
    )
    assert inspect(changed).code == "evidence_joined"
    with fails("bounds"):
        inspect(
            {
                **changed,
                "admission": replace(
                    changed["admission"],
                    jobs=(replace(job, reservations=(*reservations, reservations[0])),),
                ),
            }
        )


def test_cancellation_immediately_before_return_is_not_a_partial_candidate(schema, monkeypatch):
    data = fixture(schema)
    original = kernel._fingerprint

    def cancel_on_input(kind, value):
        result = original(kind, value)
        if kind == "task-access-cleanup-input-v1":
            data["cancel_event"].set()
        return result

    monkeypatch.setattr(kernel, "_fingerprint", cancel_on_input)
    with pytest.raises(RuntimeError, match="^cleanup_candidate_cancelled$"):
        inspect(data)
