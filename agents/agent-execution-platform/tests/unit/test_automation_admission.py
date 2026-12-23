"""Semantic proposals under explicit fixture trust, never owner authentication."""

from __future__ import annotations

import hashlib
import json
from dataclasses import FrozenInstanceError, asdict, fields, is_dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from tests.unit.test_automation_calendar import supplied_zone

from ai_support.automations import admission as owner
from ai_support.automations.calendar import (
    AutomationScope,
    CalendarTrigger,
    IntervalTrigger,
    SlotWindow,
    _compile_trigger,
    _nominal_slot_key,
    _preview_slots,
)
from ai_support.contracts import canonical_json


def wire(definition, value):
    raw = canonical_json(value)
    return owner.AutomationRecord(definition, raw, hashlib.sha256(raw).hexdigest())


def raw_wire(definition, raw):
    return owner.AutomationRecord(definition, raw, hashlib.sha256(raw).hexdigest())


def stamp(value):
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


@pytest.fixture(scope="module")
def schema_bytes():
    return (
        Path(__file__).resolve().parents[2] / "docs/contracts/schemas/domain.schema.json"
    ).read_bytes()


@pytest.fixture
def case(schema_bytes):
    anchor = datetime(2026, 1, 1, microsecond=123456, tzinfo=UTC)
    slot = anchor + timedelta(minutes=10)
    now = slot + timedelta(seconds=1)
    compiled = _compile_trigger(IntervalTrigger(60, anchor), zone=None).compiled
    assert compiled is not None
    revision = wire(
        "AutomationRevision",
        {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "automation_id": "auto",
            "revision": 2,
            "cloud_workspace_id": "workspace",
            "agent_definition_id": "agent",
            "agent_revision": 2,
            "workspace_revision_id": "input",
            "specification_revision_id": None,
            "trigger": json.loads(compiled.canonical_trigger),
            "overlap_policy": "buffer_one",
            "missed_policy": "latest_only",
            "catchup_seconds": 600,
            "work_authorization_id": "grant",
            "max_occurrences": 10,
            "max_period_cost_microunits": 100,
            "expires_at": stamp(now + timedelta(hours=1)),
            "notification_connection_id": None,
            "notification_policy": "none",
            "state": "active",
            "activation_generation": 5,
            "run_template": {
                "start_request": {
                    "agent_definition_id": "agent",
                    "agent_revision": 2,
                    "objective": "fixture objective",
                    "attachment_id": None,
                    "mode": "background",
                    "input_revision_id": "input",
                    "cloud_workspace_id": "workspace",
                    "work_kind": "general",
                    "specification_id": None,
                    "specification_digest": None,
                    "environment_revision": "environment",
                    "model_bindings": [
                        {
                            "slot_id": role,
                            "role": role,
                            "agent_definition_id": "agent",
                            "agent_revision": 2,
                            "parent_slot_id": None if role == "root" else "root",
                            "selection": None,
                            "purpose": purpose,
                        }
                        for role, purpose in (
                            ("root", "general"),
                            ("reviewer", "review"),
                            ("verifier", "verification"),
                        )
                    ],
                },
                "environment_manifest_digest": "1" * 64,
                "resolved_model_binding_digests": [digit * 64 for digit in "123"],
                "template_digest": "4" * 64,
            },
            "standing_email_authorization_id": None,
            "standing_email_authorization_revision": None,
            "starts_at": stamp(anchor - timedelta(hours=1)),
            "ends_at": stamp(now + timedelta(hours=1)),
            "budget_period_seconds": 600,
            "budget_period_anchor_at": stamp(anchor),
            "max_period_actions": 5,
        },
    )
    candidate = wire(
        "AutomationOccurrenceCandidate",
        {
            "automation_revision": 2,
            "activation_generation": 5,
            "nominal_slot": stamp(slot),
            "trigger_digest": compiled.trigger_digest,
            "clock_event_id": "clock-event",
        },
    )
    grant = wire(
        "WorkAuthorization",
        {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "cloud_workspace_id": "workspace",
            "work_authorization_id": "grant",
            "revision": 3,
            "principal_id": "executor",
            "objective_digest": "5" * 64,
            "capability_binding_digest": "6" * 64,
            "destination_ids": [],
            "effect_scope_ids": [],
            "max_model_calls": 10,
            "max_cost_microunits": 50,
            "expires_at": stamp(now + timedelta(hours=2)),
            "state": "active",
            "authorization_revision": 4,
            "standing_email_authorizations": [],
        },
    )
    state = wire(
        "WorkAuthorizationState",
        {
            "state": "authorized",
            "reason": None,
            "revision": 17,
            "initiating_user_id": "independent-initiator",
            "lease_expires_at": stamp(now + timedelta(hours=2)),
        },
    )
    delivery = owner.DeliveryContext(
        "clock-event",
        candidate.sha256,
        "tenant",
        "project",
        "auto",
        revision.sha256,
        "scheduled",
        now,
        "selection-owner",
        "7" * 64,
        None,
        False,
    )
    snapshot = owner.AutomationAdmissionSnapshot(
        snapshot_id="snapshot",
        snapshot_revision=9,
        tenant_id="tenant",
        application_project_id="project",
        automation_id="auto",
        revision_sha256=revision.sha256,
        work_authorization_sha256=grant.sha256,
        authorization_state_sha256=state.sha256,
        current_work_authorization_revision=3,
        current_authorization_revision=4,
        current_activation_generation=5,
        evaluated_at=now,
        owner_evidence_ref="accounting-owner",
        owner_evidence_sha256="8" * 64,
        read_receipt="allowed",
        launch_authority="allowed",
        complete=True,
        prior_occurrence=None,
        active_run_ids=(),
        buffered=None,
        first_activation_period_anchor_at=anchor,
        first_activation_period_seconds=600,
        lifetime_admitted_runs=3,
        current_period_index=1,
        settled_current_cost_microunits=20,
        settled_current_actions=2,
        unsettled_holds=(),
        root_envelope_digest="9" * 64,
        root_cost_remaining_microunits=50,
        proposed_run_cost_microunits=10,
        root_deadline=now + timedelta(minutes=30),
    )
    return dict(
        revision=revision,
        candidate=candidate,
        work_authorization=grant,
        authorization_state=state,
        compiled=compiled,
        delivery=delivery,
        snapshot=snapshot,
        schema_bytes=schema_bytes,
        now=now,
    )


def change_record(case, name, **changes):
    old = case[name]
    case[name] = wire(old.definition, {**json.loads(old.body), **changes})
    if name == "revision":
        case["delivery"] = replace(case["delivery"], revision_sha256=case[name].sha256)
        case["snapshot"] = replace(case["snapshot"], revision_sha256=case[name].sha256)
    elif name == "candidate":
        case["delivery"] = replace(case["delivery"], candidate_sha256=case[name].sha256)
    else:
        case["snapshot"] = replace(case["snapshot"], **{name + "_sha256": case[name].sha256})


def snap(case, **changes):
    case["snapshot"] = replace(case["snapshot"], **changes)


def key(case):
    return _nominal_slot_key(
        AutomationScope("tenant", "project"),
        "auto",
        datetime.fromisoformat(json.loads(case["candidate"].body)["nominal_slot"]),
    )


def receipt(case, **changes):
    return wire(
        "AutomationOccurrence",
        {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "automation_id": "auto",
            "occurrence_id": "original",
            "automation_revision": 1,
            "activation_generation": 1,
            "nominal_slot": json.loads(case["candidate"].body)["nominal_slot"],
            "nominal_slot_key": key(case),
            "state": "running",
            "run_id": "old-run",
            "reason_code": None,
            "cost_ledger_id": "ledger",
            **changes,
        },
    )


def denied(case, code):
    result = owner._plan_automation_occurrence(**case)
    assert result.code == code
    assert result.action == "none"
    assert result.nominal_slot_key is result.period_index is result.original_occurrence is None
    assert (
        result.proposed_cost_microunits
        == result.proposed_occurrence_increment
        == result.proposed_action_increment
        == 0
    )
    assert result.qualified_for_runtime is False and len(result.fingerprint) == 64
    return result


def test_admit_preserves_exact_key_and_proposes_no_external_action(case):
    result = owner._plan_automation_occurrence(**case)
    assert (result.code, result.action, result.nominal_slot_key, result.period_index) == (
        "admit",
        "admit",
        key(case),
        1,
    )
    assert (
        result.proposed_cost_microunits,
        result.proposed_occurrence_increment,
        result.proposed_action_increment,
    ) == (10, 1, 0)
    assert result.original_occurrence is None and result.qualified_for_runtime is False
    assert result == owner._plan_automation_occurrence(**case)
    with pytest.raises(FrozenInstanceError):
        result.code = "existing"
    assert "fixture objective" not in repr(case["revision"])
    assert "accounting-owner" not in repr(case["snapshot"])


def test_prior_receipt_is_original_across_current_revision_generation_and_authority(case):
    original = receipt(case)
    snap(
        case,
        prior_occurrence=original,
        revision_sha256="f" * 64,
        current_activation_generation=99,
        launch_authority="denied",
        root_deadline=case["now"],
    )
    change_record(case, "work_authorization", state="revoked")
    result = owner._plan_automation_occurrence(**case)
    assert result.code == result.action == "existing" and result.original_occurrence is original
    assert result.nominal_slot_key == key(case) and result.period_index is None
    assert (
        result.proposed_cost_microunits
        == result.proposed_occurrence_increment
        == result.proposed_action_increment
        == 0
    )


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("read_receipt", "denied", "receipt_denied"),
        ("read_receipt", "unavailable", "receipt_unavailable"),
        ("complete", False, "snapshot_unavailable"),
    ],
)
def test_prior_needs_complete_current_receipt_read(case, field, value, code):
    snap(case, prior_occurrence=receipt(case), **{field: value})
    denied(case, code)


@pytest.mark.parametrize(
    "changes",
    [
        {"automation_id": "other"},
        {"nominal_slot_key": "f" * 64},
        {"nominal_slot": "2026-01-01T00:09:00.123456Z"},
    ],
)
def test_mismatched_prior_is_not_an_absent_row(case, changes):
    snap(case, prior_occurrence=receipt(case, **changes), read_receipt="denied")
    denied(case, "identity_mismatch")
    snap(case, complete=False)
    denied(case, "snapshot_unavailable")


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("clock_event_id", "other-event", "binding_mismatch"),
        ("candidate_sha256", "f" * 64, "binding_mismatch"),
        ("revision_sha256", "f" * 64, "binding_mismatch"),
        ("tenant_id", "other", "scope_mismatch"),
        ("application_project_id", "other", "scope_mismatch"),
        ("automation_id", "other", "scope_mismatch"),
    ],
)
def test_original_event_joins_precede_snapshot_and_receipt(case, field, value, code):
    case["delivery"] = replace(case["delivery"], **{field: value})
    snap(case, complete=False, prior_occurrence=receipt(case))
    denied(case, code)


def test_chronology_and_single_database_time_are_explicit(case):
    case["delivery"] = replace(
        case["delivery"], selected_at=case["now"] + timedelta(microseconds=1)
    )
    denied(case, "binding_mismatch")
    case["delivery"] = replace(case["delivery"], selected_at=case["now"] - timedelta(seconds=2))
    denied(case, "binding_mismatch")
    case["delivery"] = replace(case["delivery"], selected_at=case["now"])
    snap(case, evaluated_at=case["now"] - timedelta(microseconds=1))
    denied(case, "snapshot_unavailable")


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("revision_sha256", "f" * 64, "revision_changed"),
        ("current_activation_generation", 6, "generation_changed"),
        ("work_authorization_sha256", "f" * 64, "binding_mismatch"),
        ("authorization_state_sha256", "f" * 64, "binding_mismatch"),
        ("current_work_authorization_revision", 4, "revision_changed"),
        ("current_authorization_revision", 5, "revision_changed"),
        ("launch_authority", "denied", "authority_denied"),
        ("launch_authority", "unavailable", "authority_unavailable"),
    ],
)
def test_new_work_needs_current_exact_owner_bindings(case, field, value, code):
    snap(case, **{field: value})
    denied(case, code)


@pytest.mark.parametrize(
    "state", ["draft", "paused", "authorization-needed", "expired", "archived"]
)
def test_only_active_revision_can_admit(case, state):
    change_record(case, "revision", state=state)
    denied(case, "state_blocked")


@pytest.mark.parametrize("state", ["expired", "revoked", "exhausted"])
def test_only_active_grant_can_admit(case, state):
    change_record(case, "work_authorization", state=state)
    denied(case, "state_blocked")


def test_authorization_projection_is_not_repaired_or_equated_to_grant(case):
    assert owner._plan_automation_occurrence(**case).code == "admit"
    change_record(
        case, "authorization_state", state="authorization_required", reason="recovery_required"
    )
    denied(case, "state_blocked")


@pytest.mark.parametrize(
    "record,field",
    [
        ("work_authorization", "expires_at"),
        ("authorization_state", "lease_expires_at"),
        ("revision", "ends_at"),
        ("revision", "expires_at"),
    ],
)
def test_expiration_is_half_open(case, record, field):
    change_record(case, record, **{field: stamp(case["now"])})
    denied(case, "expired")


@pytest.mark.parametrize("origin", ["scheduled", "manual"])
def test_transport_delay_does_not_become_catchup_and_age_is_exact(case, origin):
    change_record(case, "revision", missed_policy="skip", catchup_seconds=60)
    case["delivery"] = replace(case["delivery"], origin=origin)
    slot = datetime.fromisoformat(json.loads(case["candidate"].body)["nominal_slot"])
    case["now"] = slot + timedelta(seconds=60)
    snap(case, evaluated_at=case["now"])
    assert owner._plan_automation_occurrence(**case).code == "admit"
    case["now"] += timedelta(microseconds=1)
    snap(case, evaluated_at=case["now"])
    denied(case, "catchup_expired")


def test_manual_future_slot_has_no_exception(case):
    case["delivery"] = replace(case["delivery"], origin="manual")
    change_record(case, "candidate", nominal_slot=stamp(case["now"] + timedelta(minutes=1)))
    denied(case, "binding_mismatch")


def test_catchup_requires_complete_exact_latest_owner_observation(case):
    case["delivery"] = replace(case["delivery"], origin="catchup")
    denied(case, "missed_unknown")
    case["delivery"] = replace(case["delivery"], latest_due_complete=True)
    denied(case, "missed_unknown")
    slot = datetime.fromisoformat(json.loads(case["candidate"].body)["nominal_slot"])
    case["delivery"] = replace(case["delivery"], latest_due_slot=slot)
    assert owner._plan_automation_occurrence(**case).code == "admit"
    change_record(case, "candidate", nominal_slot=stamp(slot - timedelta(minutes=1)))
    denied(case, "not_latest")
    change_record(case, "revision", missed_policy="skip")
    denied(case, "missed_skipped")


def test_latest_attestation_must_itself_match_calendar(case):
    slot = datetime.fromisoformat(json.loads(case["candidate"].body)["nominal_slot"])
    case["delivery"] = replace(
        case["delivery"],
        origin="catchup",
        latest_due_complete=True,
        latest_due_slot=slot + timedelta(microseconds=1),
    )
    denied(case, "calendar_noncanonical_slot")


def test_interval_microseconds_and_negative_phase_index_use_calendar(case):
    trigger = IntervalTrigger(60, case["compiled"].trigger.anchor_at + timedelta(days=1))
    case["compiled"] = _compile_trigger(trigger, zone=None).compiled
    change_record(case, "revision", trigger=json.loads(case["compiled"].canonical_trigger))
    change_record(case, "candidate", trigger_digest=case["compiled"].trigger_digest)
    assert owner._plan_automation_occurrence(**case).code == "admit"
    slot = datetime.fromisoformat(json.loads(case["candidate"].body)["nominal_slot"])
    change_record(case, "candidate", nominal_slot=stamp(slot + timedelta(microseconds=1)))
    denied(case, "calendar_noncanonical_slot")


@pytest.mark.parametrize("offset,code", [(0, "admit"), (3600, "calendar_noncanonical_slot")])
def test_calendar_first_fold_is_composed_without_new_timezone_lookup(case, offset, code):
    zone = supplied_zone(dst=True)
    case["compiled"] = _compile_trigger(
        CalendarTrigger("30 1 * * *", zone.name, zone.version), zone=zone
    ).compiled
    slot = datetime(2024, 11, 3, 8, 30, tzinfo=UTC) + timedelta(seconds=offset)
    case["now"] = slot + timedelta(seconds=1)
    change_record(
        case,
        "revision",
        trigger=json.loads(case["compiled"].canonical_trigger),
        starts_at="2024-11-03T00:00:00Z",
        ends_at="2024-11-04T00:00:00Z",
        expires_at="2024-11-04T00:00:00Z",
        budget_period_anchor_at="2024-11-03T00:00:00Z",
    )
    change_record(
        case, "candidate", nominal_slot=stamp(slot), trigger_digest=case["compiled"].trigger_digest
    )
    case["delivery"] = replace(case["delivery"], selected_at=case["now"])
    snap(
        case,
        evaluated_at=case["now"],
        root_deadline=case["now"] + timedelta(hours=1),
        first_activation_period_anchor_at=datetime(2024, 11, 3, tzinfo=UTC),
        current_period_index=(slot.hour * 60 + slot.minute) // 10,
    )
    if code == "admit":
        assert owner._plan_automation_occurrence(**case).code == code
    else:
        denied(case, code)


def hold(name="hold", period=1, cost=30, charged=20, actions=2, action_charged=1, state="unknown"):
    return owner.UnsettledAutomationHold(
        name, period, cost, charged, actions, action_charged, state
    )


def test_current_holds_charge_full_limit_old_unknown_holds_only_remaining_once(case):
    snap(case, unsettled_holds=(hold(), hold("old", 0)), settled_current_cost_microunits=50)
    assert owner._plan_automation_occurrence(**case).code == "admit"  # 50+30+10+10 = 100
    snap(case, settled_current_cost_microunits=51)
    denied(case, "cost_limit")
    snap(case, unsettled_holds=(hold("future", 2),))
    denied(case, "ledger_incoherent")


def test_period_rollover_uses_now_not_slot_and_does_not_reset_lifetime(case):
    anchor = case["snapshot"].first_activation_period_anchor_at
    change_record(case, "candidate", nominal_slot=stamp(anchor + timedelta(minutes=9)))
    case["now"] = anchor + timedelta(minutes=10)
    case["delivery"] = replace(case["delivery"], selected_at=case["now"])
    snap(case, evaluated_at=case["now"], current_period_index=1)
    assert owner._plan_automation_occurrence(**case).period_index == 1
    snap(case, current_period_index=0)
    denied(case, "period_changed")
    snap(case, current_period_index=1, lifetime_admitted_runs=10)
    denied(case, "occurrence_limit")


@pytest.mark.parametrize(
    "changes",
    [{"budget_period_seconds": 1200}, {"budget_period_anchor_at": "2026-01-01T00:00:00Z"}],
)
def test_revisions_cannot_reset_first_activation_period(case, changes):
    change_record(case, "revision", **changes)
    denied(case, "period_changed")


def test_zero_cost_cannot_fund_positive_run_but_zero_action_cap_admits_no_effect(case):
    change_record(case, "revision", max_period_actions=0)
    snap(case, settled_current_actions=0)
    result = owner._plan_automation_occurrence(**case)
    assert result.code == "admit" and result.proposed_action_increment == 0
    snap(case, settled_current_actions=1)
    denied(case, "action_limit")
    change_record(case, "revision", max_period_cost_microunits=0)
    denied(case, "cost_limit")


def test_cap_reduction_preserves_unsettled_held_and_unknown_cost(case):
    snap(case, unsettled_holds=(hold(state="held"),))
    change_record(case, "revision", max_period_cost_microunits=59)
    denied(case, "cost_limit")
    snap(case, unsettled_holds=(hold(state="unknown"),))
    denied(case, "cost_limit")


def test_buffer_retains_first_key_no_spend_and_promotion_rechecks(case):
    snap(case, active_run_ids=("running",))
    result = owner._plan_automation_occurrence(**case)
    assert result.code == result.action == "buffer" and result.nominal_slot_key == key(case)
    assert (
        result.proposed_cost_microunits
        == result.proposed_occurrence_increment
        == result.proposed_action_increment
        == 0
    )
    snap(case, buffered=owner.BufferedCandidate(key(case), case["delivery"]))
    denied(case, "already_buffered")
    snap(case, buffered=owner.BufferedCandidate("f" * 64, case["delivery"]))
    denied(case, "buffer_full")
    snap(case, active_run_ids=())
    denied(case, "buffer_full")
    snap(case, buffered=owner.BufferedCandidate(key(case), case["delivery"]))
    assert owner._plan_automation_occurrence(**case).code == "admit"
    snap(case, launch_authority="denied")
    denied(case, "authority_denied")


def test_overlap_skip_does_not_buffer_and_precedes_existing_buffer_choice(case):
    change_record(case, "revision", overlap_policy="skip")
    snap(
        case,
        active_run_ids=("running",),
        buffered=owner.BufferedCandidate(key(case), case["delivery"]),
    )
    denied(case, "overlap_skipped")


def test_fingerprint_canonicalizes_only_private_sets(case):
    snap(
        case, active_run_ids=("z", "a"), unsettled_holds=(hold("z"), hold("a", cost=10, charged=0))
    )
    first = owner._plan_automation_occurrence(**case)
    snap(
        case,
        active_run_ids=("a", "z"),
        unsettled_holds=tuple(reversed(case["snapshot"].unsettled_holds)),
    )
    assert owner._plan_automation_occurrence(**case).fingerprint == first.fingerprint
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        snap(case, active_run_ids=("same", "same"))
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        snap(case, unsettled_holds=(hold(), hold()))


@pytest.mark.parametrize("name", [item.name for item in fields(owner.AutomationAdmissionSnapshot)])
def test_fingerprint_binds_every_snapshot_field(case, name):
    initial = owner._plan_automation_occurrence(**case).fingerprint
    value = getattr(case["snapshot"], name)
    replacements = {
        "read_receipt": "denied",
        "launch_authority": "unavailable",
        "complete": False,
        "prior_occurrence": receipt(case),
        "active_run_ids": ("running",),
        "unsettled_holds": (hold(),),
        "buffered": owner.BufferedCandidate("f" * 64, case["delivery"]),
    }
    if name in replacements:
        changed = replacements[name]
    elif type(value) is datetime:
        changed = value + timedelta(microseconds=1)
    elif type(value) is int:
        changed = value + 1
    elif len(value) == 64:
        changed = "e" * 64
    else:
        changed = value + "-changed"
    snap(case, **{name: changed})
    assert owner._plan_automation_occurrence(**case).fingerprint != initial


@pytest.mark.parametrize("name", [item.name for item in fields(owner.DeliveryContext)])
def test_fingerprint_binds_every_delivery_field(case, name):
    case["delivery"] = replace(
        case["delivery"],
        origin="catchup",
        latest_due_complete=True,
        latest_due_slot=datetime.fromisoformat(json.loads(case["candidate"].body)["nominal_slot"]),
    )
    initial = owner._plan_automation_occurrence(**case).fingerprint
    value = getattr(case["delivery"], name)
    if name == "origin":
        changed = replace(
            case["delivery"], origin="manual", latest_due_slot=None, latest_due_complete=False
        )
    elif name == "latest_due_complete":
        changed = replace(case["delivery"], latest_due_complete=False, latest_due_slot=None)
    else:
        new = (
            value + timedelta(microseconds=1)
            if type(value) is datetime
            else ("f" * 64 if len(value) == 64 else value + "-changed")
        )
        changed = replace(case["delivery"], **{name: new})
    case["delivery"] = changed
    assert owner._plan_automation_occurrence(**case).fingerprint != initial


def test_full_uninspected_original_bytes_and_private_huge_integers_are_fingerprinted(case):
    before = owner._plan_automation_occurrence(**case).fingerprint
    change_record(case, "work_authorization", principal_id="another-principal")
    assert owner._plan_automation_occurrence(**case).fingerprint != before
    snap(case, current_period_index=-(10**5000))
    denied(case, "period_changed")
    snap(case, current_period_index=1, settled_current_cost_microunits=10**5000)
    denied(case, "cost_limit")


@pytest.mark.parametrize(
    "mutation", ["unknown", "float", "duplicate", "whitespace", "sha-newline", "bad-inner", "bool"]
)
def test_original_wire_is_complete_strict_and_not_recanonicalized(case, mutation):
    parsed = json.loads(case["revision"].body)
    if mutation == "unknown":
        parsed["unknown"] = True
        raw = canonical_json(parsed)
    elif mutation == "float":
        raw = case["revision"].body.replace(b'"revision":2', b'"revision":2.0')
    elif mutation == "duplicate":
        raw = b'{"revision":2,' + case["revision"].body[1:]
    elif mutation == "whitespace":
        raw = case["revision"].body + b"\n"
    elif mutation == "sha-newline":
        parsed["run_template"]["template_digest"] += "\n"
        raw = canonical_json(parsed)
    elif mutation == "bool":
        parsed["max_occurrences"] = True
        raw = canonical_json(parsed)
    else:
        del parsed["run_template"]["start_request"]["model_bindings"]
        raw = canonical_json(parsed)
    case["revision"] = raw_wire("AutomationRevision", raw)
    snap(case, complete=False)
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        owner._plan_automation_occurrence(**case)


def test_all_fields_validate_even_existing_or_earlier_denial(case):
    snap(case, prior_occurrence=receipt(case), complete=False)
    object.__setattr__(case["compiled"], "trigger_digest", "bad-secret-value")
    with pytest.raises(ValueError, match="^automation_admission_input$") as error:
        owner._plan_automation_occurrence(**case)
    assert "bad-secret-value" not in str(error.value)


@pytest.mark.parametrize(
    "target,field,value",
    [
        ("snapshot", "complete", 1),
        ("snapshot", "snapshot_revision", True),
        ("snapshot", "current_period_index", 1.0),
        ("snapshot", "active_run_ids", ["run"]),
        ("snapshot", "owner_evidence_ref", "\ud800"),
        ("snapshot", "root_envelope_digest", "a" * 64 + "\n"),
        ("delivery", "latest_due_complete", 1),
        ("delivery", "origin", "unknown"),
        ("delivery", "selected_at", datetime(2026, 1, 1)),
        ("delivery", "selected_at", datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=1)))),
    ],
)
def test_malformed_private_fields_are_fixed_diagnostics(case, target, field, value):
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        replace(case[target], **{field: value})


def test_bounded_tuples_original_bytes_and_wrong_schema(case):
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        snap(case, active_run_ids=tuple(str(i) for i in range(4097)))
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        snap(case, unsettled_holds=tuple(hold(str(i)) for i in range(4097)))
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        raw_wire("AutomationRevision", b"x" * (1_048_576 + 1))
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        owner._plan_automation_occurrence(**{**case, "schema_bytes": case["schema_bytes"][:-1]})


def test_same_length_valid_schema_with_changed_bytes_is_rejected(case):
    schema_bytes = case["schema_bytes"]
    changed = schema_bytes.replace(b"\n", b" ", 1)
    assert len(changed) == len(schema_bytes)
    assert changed != schema_bytes
    assert json.loads(changed) == json.loads(schema_bytes)
    assert owner._plan_automation_occurrence(**case).code == "admit"
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        owner._plan_automation_occurrence(**{**case, "schema_bytes": changed})


def test_offset_equivalent_wire_instants_keep_raw_fingerprint_and_precision(case):
    initial = owner._plan_automation_occurrence(**case)
    change_record(case, "candidate", nominal_slot="2026-01-01T01:10:00.123456+01:00")
    result = owner._plan_automation_occurrence(**case)
    assert result.code == "admit" and result.nominal_slot_key == initial.nominal_slot_key
    assert result.fingerprint != initial.fingerprint
    change_record(case, "candidate", nominal_slot="2026-01-01T00:10:00.123456000Z")
    assert owner._plan_automation_occurrence(**case).code == "admit"
    change_record(case, "candidate", nominal_slot="2026-01-01T00:10:00.123456001Z")
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        owner._plan_automation_occurrence(**case)


def test_only_dependency_input_valueerror_is_translated(case, monkeypatch):
    def broken(*args, **kwargs):
        raise ValueError("implementation-bug")

    monkeypatch.setattr(owner, "_match_slot", broken)
    with pytest.raises(ValueError, match="^implementation-bug$"):
        owner._plan_automation_occurrence(**case)


def test_calendar_gap_is_not_reinterpreted_as_a_later_slot(case):
    zone = supplied_zone(dst=True)
    case["compiled"] = _compile_trigger(
        CalendarTrigger("30 2 * * *", zone.name, zone.version), zone=zone
    ).compiled
    slot = datetime(2024, 3, 10, 10, 30, tzinfo=UTC)  # 03:30, not the missing 02:30.
    case["now"] = slot + timedelta(seconds=1)
    change_record(
        case,
        "revision",
        trigger=json.loads(case["compiled"].canonical_trigger),
        starts_at="2024-03-10T00:00:00Z",
        ends_at="2024-03-11T00:00:00Z",
        expires_at="2024-03-11T00:00:00Z",
    )
    change_record(
        case, "candidate", nominal_slot=stamp(slot), trigger_digest=case["compiled"].trigger_digest
    )
    case["delivery"] = replace(case["delivery"], selected_at=case["now"])
    snap(case, evaluated_at=case["now"], root_deadline=slot + timedelta(hours=1))
    denied(case, "calendar_noncanonical_slot")


@pytest.mark.parametrize("owner_limit", ["root", "grant"])
def test_proposed_maximum_must_fit_each_independent_cost_limit(case, owner_limit):
    if owner_limit == "root":
        snap(case, root_cost_remaining_microunits=9)
    else:
        change_record(case, "work_authorization", max_cost_microunits=9)
    denied(case, "cost_limit")


def test_action_cap_equality_and_old_hold_remainder_do_not_purchase_an_effect(case):
    snap(case, unsettled_holds=(hold(actions=2), hold("old", 0, actions=2, action_charged=1)))
    result = owner._plan_automation_occurrence(**case)
    assert result.code == "admit" and result.proposed_action_increment == 0  # 2+2+1 = 5.
    snap(case, settled_current_actions=3)
    denied(case, "action_limit")


@pytest.mark.parametrize("field", [item.name for item in fields(owner.UnsettledAutomationHold)])
def test_fingerprint_binds_every_unsettled_hold_field(case, field):
    original = hold()
    snap(case, unsettled_holds=(original,))
    before = owner._plan_automation_occurrence(**case).fingerprint
    value = getattr(original, field)
    changed = "held" if field == "state" else "another" if field == "reservation_id" else value + 1
    snap(case, unsettled_holds=(replace(original, **{field: changed}),))
    assert owner._plan_automation_occurrence(**case).fingerprint != before


def test_changed_compiled_trigger_and_timezone_attestation_are_bound(case):
    before = owner._plan_automation_occurrence(**case).fingerprint
    changed = _compile_trigger(IntervalTrigger(120, case["compiled"].trigger.anchor_at), zone=None)
    case["compiled"] = changed.compiled
    assert denied(case, "binding_mismatch").fingerprint != before
    zone = supplied_zone()
    case["compiled"] = _compile_trigger(
        CalendarTrigger("* * * * *", zone.name, zone.version), zone=zone
    ).compiled
    first = denied(case, "binding_mismatch").fingerprint
    case["compiled"] = replace(case["compiled"], zone=replace(zone, content_sha256="e" * 64))
    assert denied(case, "binding_mismatch").fingerprint != first
    identical_zone = supplied_zone()
    case["compiled"] = replace(case["compiled"], zone=identical_zone)
    assert denied(case, "binding_mismatch").fingerprint == first


def test_exact_schema_allows_independent_authority_and_revision_owner_fields(case):
    # The activation owner resolves/fixes complete run-template correspondence.
    # This proposal has no authenticated resolver and must not invent namespace joins.
    template = json.loads(case["revision"].body)["run_template"]
    template["start_request"]["environment_revision"] = "separate-environment-namespace"
    change_record(case, "revision", run_template=template)
    change_record(case, "authorization_state", revision=0, initiating_user_id="another-initiator")
    assert owner._plan_automation_occurrence(**case).code == "admit"


def test_malformed_unused_original_grant_or_latest_cannot_hide_behind_a_receipt(case):
    snap(case, prior_occurrence=receipt(case))
    bad = json.loads(case["work_authorization"].body)
    bad["standing_email_authorizations"] = [{"unknown": "private-value"}]
    case["work_authorization"] = wire("WorkAuthorization", bad)
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        owner._plan_automation_occurrence(**case)


def test_no_clock_filesystem_or_latest_slot_search_is_performed(case, monkeypatch):
    from ai_support.automations import calendar

    def forbidden(*args, **kwargs):
        pytest.fail("Unexpected acquisition or search")

    monkeypatch.setattr("builtins.open", forbidden)
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    monkeypatch.setattr(calendar, "_preview_slots", forbidden)
    assert owner._plan_automation_occurrence(**case).code == "admit"


def test_current_schema_identity_and_packaged_mirrors_are_exact(case):
    raw = case["schema_bytes"]
    assert len(raw) == owner._SCHEMA_SIZE == 1_493_392
    assert (
        hashlib.sha256(raw).hexdigest()
        == owner._SCHEMA_SHA
        == ("97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b")
    )
    root = Path(__file__).resolve().parents[2]
    for relative in (
        "src/ai_support/data/schemas/domain.schema.json",
        "deployment/src/aep_deployment/data/domain.schema.json",
    ):
        assert (root / relative).read_bytes() == raw
    assert owner._plan_automation_occurrence(**case).code == "admit"


@pytest.mark.parametrize(
    "mutation",
    [
        "predecessor",
        "immediate_predecessor",
        "whitespace",
        "constraint",
        "remote",
        "truncated",
        "appended",
    ],
)
def test_only_current_schema_bytes_reach_record_validation(case, monkeypatch, mutation):
    raw = case["schema_bytes"]
    schema = json.loads(raw)
    if mutation in {"predecessor", "immediate_predecessor"}:
        for definition in (
            "CorpusGrantAdmissionObservation",
            "CorpusGrantAdmissionOriginal",
            "CorpusGrantAuthorizationDelivery",
            "CorpusGrantDecisionOriginal",
            "CorpusGrantTailPage",
            "CorpusGrantCommand",
            "CorpusGrantProducerMetadata",
            "CorpusGrantRevision",
            "CorpusGrantHead",
            "CorpusGrantReceipt",
        ):
            del schema["$defs"][definition]
        del schema["$defs"]["TenantBudgetPolicy"]["properties"]["project_partitions"]
        del schema["$defs"]["ProjectPartitionPolicy"]
    if mutation == "predecessor":
        del schema["$defs"]["DeploymentProfile"]["properties"]["spec"]["properties"][
            "asa_execution_selections"
        ]
        binding = schema["$defs"]["ApplicationServiceDatabaseBinding"]
        for suffix in ("role", "secret_ref", "database_access", "pool_limit"):
            name = "case_command_control_" + suffix
            del binding["properties"][name]
            binding["required"].remove(name)
    elif mutation == "constraint":
        schema["$defs"]["AutomationRevision"]["properties"]["revision"]["minimum"] = 3
    elif mutation == "remote":
        schema["$defs"]["AutomationRevision"]["$ref"] = "https://example.invalid/schema"
    changed = (json.dumps(schema, indent=2, ensure_ascii=False) + "\n").encode()
    if mutation == "predecessor":
        assert len(changed) == 1_439_044
        assert (
            hashlib.sha256(changed).hexdigest()
            == "45be2b992aa83c0fa382fe60c1cee0701698389ebfa551760cf63f95504330f3"
        )
    elif mutation == "immediate_predecessor":
        assert len(changed) == 1_440_166
        assert (
            hashlib.sha256(changed).hexdigest()
            == "2673e44df11cbf554ac0df0c2be0f4d4df45185d836af6529c870a26a090524b"
        )
    elif mutation == "whitespace":
        changed = raw.replace(b"\n", b" ", 1)
        assert len(changed) == len(raw) and json.loads(changed) == schema
    elif mutation == "truncated":
        changed = raw[:-1]
    elif mutation == "appended":
        changed = raw + b"\n"
    assert changed != raw

    def forbidden(*args, **kwargs):
        pytest.fail("Unaccepted schema reached record validation")

    monkeypatch.setattr(owner, "_record", forbidden)
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        owner._plan_automation_occurrence(**{**case, "schema_bytes": changed})


def test_current_schema_composes_real_calendar_preview_and_admission(case):
    zone = supplied_zone()
    compiled = _compile_trigger(CalendarTrigger("* * * * *", zone.name, zone.version), zone=zone)
    assert compiled.code == "ok" and compiled.compiled is not None
    start = datetime(2026, 1, 1, 0, 10, tzinfo=UTC)
    end = start + timedelta(minutes=1)
    window = SlotWindow(start, end, end, end)
    preview = _preview_slots(compiled.compiled, window)
    assert preview.code == "ok" and preview.slots == (start,)
    case["compiled"] = compiled.compiled
    change_record(
        case,
        "revision",
        trigger=json.loads(compiled.compiled.canonical_trigger),
        starts_at=stamp(start),
        ends_at=stamp(end),
        expires_at=stamp(end),
    )
    change_record(
        case,
        "candidate",
        nominal_slot=stamp(preview.slots[0]),
        trigger_digest=compiled.compiled.trigger_digest,
    )
    case["now"] = start + timedelta(seconds=1)
    case["delivery"] = replace(case["delivery"], selected_at=case["now"])
    snap(case, evaluated_at=case["now"])
    result = owner._plan_automation_occurrence(**case)
    assert result.code == result.action == "admit" and result.nominal_slot_key == key(case)
    assert preview.qualified_for_runtime is result.qualified_for_runtime is False


def test_proposal_fingerprint_independently_binds_current_schema_digest_and_length(case):
    result = owner._plan_automation_occurrence(**case)
    assert result.code == "admit"

    def project(value):
        if is_dataclass(value):
            return project(asdict(value))
        if isinstance(value, dict):
            return {key: project(item) for key, item in value.items()}
        if isinstance(value, tuple):
            return [project(item) for item in value]
        if type(value) is int:
            return str(value)
        if isinstance(value, datetime):
            return str((value - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1))
        if isinstance(value, bytes):
            return {"sha256": hashlib.sha256(value).hexdigest(), "length": str(len(value))}
        return value

    projected_result = asdict(result)
    del projected_result["fingerprint"]
    payload = {
        "version": 2,
        "kind": "automation-admission-proposal-v2",
        "value": {"request": project(case), "result": project(projected_result)},
    }
    assert hashlib.sha256(canonical_json(payload)).hexdigest() == result.fingerprint
    schema = payload["value"]["request"]["schema_bytes"]
    assert schema == {
        "sha256": "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b",
        "length": "1493392",
    }
    for field, old in (
        ("sha256", "8d4a4f5f95e3f74f53183356c0e29b531f63c3334255b6dc73d5c3d67b8f0afc"),
        ("length", "1414885"),
    ):
        before = schema[field]
        schema[field] = old
        assert hashlib.sha256(canonical_json(payload)).hexdigest() != result.fingerprint
        schema[field] = before


@pytest.mark.parametrize("replacement", ["manual", "owner", "clock", "revision", "generation"])
def test_matching_slot_cannot_promote_a_replacement_delivery(case, replacement):
    snap(case, active_run_ids=("running",))
    first = owner._plan_automation_occurrence(**case)
    assert first.code == "buffer"
    snap(
        case,
        active_run_ids=(),
        buffered=owner.BufferedCandidate(first.nominal_slot_key, case["delivery"]),
    )
    if replacement == "manual":
        case["delivery"] = replace(case["delivery"], origin="manual")
    elif replacement == "owner":
        case["delivery"] = replace(case["delivery"], selection_evidence_sha256="b" * 64)
    elif replacement == "clock":
        change_record(case, "candidate", clock_event_id="other")
        case["delivery"] = replace(case["delivery"], clock_event_id="other")
    elif replacement == "revision":
        change_record(case, "revision", revision=3)
        change_record(case, "candidate", automation_revision=3)
    else:
        change_record(case, "revision", activation_generation=6)
        change_record(case, "candidate", activation_generation=6)
        snap(case, current_activation_generation=6)
    assert key(case) == first.nominal_slot_key
    denied(case, "buffer_full")


def test_only_the_first_buffered_delivery_survives_and_it_still_needs_fresh_authority(case):
    delivered = case["delivery"]
    first = owner.BufferedCandidate(key(case), delivered)
    snap(case, active_run_ids=("original",), buffered=first)
    original = denied(case, "already_buffered")
    changed = replace(delivered, selection_evidence_ref="other-owner")
    snap(case, buffered=replace(first, delivery=changed))
    different = denied(case, "buffer_full")
    snap(case, buffered=replace(first, delivery=replace(changed, origin="manual")))
    assert denied(case, "buffer_full").fingerprint != different.fingerprint
    assert different.fingerprint != original.fingerprint
    snap(case, active_run_ids=(), buffered=first, launch_authority="denied")
    denied(case, "authority_denied")
    snap(case, launch_authority="allowed", root_cost_remaining_microunits=0)
    denied(case, "cost_limit")
    snap(case, root_cost_remaining_microunits=10)
    result = owner._plan_automation_occurrence(**case)
    assert (
        result.action,
        result.proposed_cost_microunits,
        result.proposed_occurrence_increment,
    ) == ("admit", 10, 1)


def test_receipt_replay_is_separate_from_buffer_promotion(case):
    original = receipt(case)
    buffered = owner.BufferedCandidate(key(case), replace(case["delivery"], origin="manual"))
    snap(case, prior_occurrence=original, launch_authority="denied", buffered=buffered)
    result = owner._plan_automation_occurrence(**case)
    assert result.action == "existing" and result.original_occurrence == original
    assert result.proposed_cost_microunits == result.proposed_occurrence_increment == 0
    snap(case, read_receipt="denied")
    denied(case, "receipt_denied")


def test_malformed_buffer_rejected_even_on_receipt_replay(case):
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        owner.BufferedCandidate(key(case), None)
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        owner.BufferedCandidate("not-a-key", case["delivery"])
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        snap(case, buffered=key(case))
    buffered = owner.BufferedCandidate(key(case), case["delivery"])
    snap(case, buffered=buffered, prior_occurrence=receipt(case))
    object.__setattr__(buffered, "delivery", False)
    with pytest.raises(ValueError, match="^automation_admission_input$"):
        owner._plan_automation_occurrence(**case)
