"""Hand-checked transitions over synthetic owner snapshots, never live Research."""

import hashlib
import socket
import subprocess
import time
from dataclasses import FrozenInstanceError, fields, is_dataclass, replace
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from threading import Event
from zoneinfo import ZoneInfo

import pytest

from ai_support import public_web_research_state as research
from ai_support.contracts import canonical_json
from ai_support.public_web_research_state import (
    AppliedResearchEvent,
    DeadlineReached,
    MarkPossibleDispatch,
    Pending,
    PreSubmissionRejection,
    PublicationFence,
    ReportObserved,
    ResearchIdentity,
    ResearchJournal,
    ResearchRejection,
    ResearchReport,
    ResearchUsageReceipt,
    TransportLoss,
    UsageObserved,
    _advance_research,
    _prepare_research_journal,
)

NOW = datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=UTC)
SCHEMA_SHA = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
UINT = 2**53 - 1
BINDING = {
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
    "project_authorization_revision": 0,
    "run_id": "run",
}


@pytest.fixture(scope="module")
def schema():
    return (Path(__file__).parents[2] / "docs/contracts/schemas/domain.schema.json").read_bytes()


def identity(**changes):
    return replace(
        ResearchIdentity(
            canonical_json(BINDING),
            "investigation-scope",
            "1" * 64,
            "operation",
            canonical_json({"input": "Public evidence gap", "model": "mini"}),
            "integration",
            "2" * 64,
            "3" * 64,
            "grant",
            "reservation",
            NOW + timedelta(seconds=60),
            4096,
            1000,
        ),
        **changes,
    )


def prepare(schema, original=None, now=NOW, cancel=None):
    return _prepare_research_journal(
        identity=identity() if original is None else original,
        now=now,
        schema_bytes=schema,
        cancel_event=Event() if cancel is None else cancel,
    )


def event(kind, journal, *, event_id=None, **payload):
    return kind(
        event_id or f"event-{journal.revision}",
        journal.identity.operation_id,
        journal.identity_sha256,
        journal.revision,
        "4" * 64,
        **payload,
    )


def advance(schema, journal, kind, *, now=NOW, **payload):
    return apply(schema, journal, event(kind, journal, **payload), now=now)


def apply(schema, journal, observation, *, now=NOW, cancel=None):
    return _advance_research(
        journal,
        observation,
        now=now,
        schema_bytes=schema,
        cancel_event=Event() if cancel is None else cancel,
    )


def dispatched(schema):
    return advance(schema, prepare(schema), MarkPossibleDispatch).journal


def report(**changes):
    return replace(ResearchReport("5" * 64, 500, 2, True, "confirmed", "6" * 64), **changes)


def usage(index=0):
    return ResearchUsageReceipt(f"receipt-{index}", f"{index:064x}")


def reject(code):
    return pytest.raises(ValueError, match=f"^research_state_{code}$")


def project(value):
    """Independent shared-contract projection; no implementation projector calls."""
    if type(value) is bytes:
        return {"sha256": hashlib.sha256(value).hexdigest(), "byte_count": len(value)}
    if type(value) is datetime:
        return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if is_dataclass(value):
        return {
            item.name: project(getattr(value, item.name))
            for item in fields(value)
            if item.name != "qualified_for_runtime"
        }
    if type(value) is tuple:
        return [project(item) for item in value]
    return value


def envelope(kind, value):
    return canonical_json({"version": 1, "kind": kind, "value": value})


def fingerprint(kind, value):
    return hashlib.sha256(envelope(kind, value)).hexdigest()


def pinned_value(record):
    return {"schema_sha256": SCHEMA_SHA, **project(record)}


def manual_initial(original):
    return ResearchJournal(
        original,
        fingerprint("public-web-research-identity-v1", pinned_value(original)),
        hashlib.sha256(original.request_json).hexdigest(),
        NOW,
        0,
        "prepared",
        None,
        None,
        (),
        (),
        (),
        None,
        NOW,
        None,
    )


def test_initial_state_original_bytes_and_independent_fingerprint(schema):
    original = identity()
    journal = prepare(schema, original)
    assert journal == manual_initial(original)
    assert journal.identity is original
    assert journal.qualified_for_runtime is False
    assert journal.identity.binding_json == canonical_json(BINDING)
    assert journal.identity.request_json == original.request_json


@pytest.mark.parametrize(
    "field,value",
    [
        ("binding_json", canonical_json({**BINDING, "execution_epoch": 2})),
        ("investigation_scope_id", "another-scope"),
        ("investigation_scope_sha256", "a" * 64),
        ("operation_id", "another-operation"),
        ("request_json", canonical_json({"input": "Different public gap", "model": "pro"})),
        ("integration_id", "another-integration"),
        ("policy_sha256", "a" * 64),
        ("action_proposal_sha256", "a" * 64),
        ("grant_id", "another-grant"),
        ("reservation_id", "another-reservation"),
        ("deadline", NOW + timedelta(seconds=61)),
        ("max_input_bytes", 4097),
        ("max_output_bytes", 1001),
    ],
)
def test_every_original_identity_field_is_bound_without_deriving_scope(schema, field, value):
    baseline = prepare(schema)
    changed = prepare(schema, identity(**{field: value}))
    assert changed.identity_sha256 != baseline.identity_sha256
    assert changed.identity_sha256 == fingerprint(
        "public-web-research-identity-v1", pinned_value(changed.identity)
    )
    assert changed.identity.investigation_scope_id == (
        value if field == "investigation_scope_id" else "investigation-scope"
    )


@pytest.mark.parametrize("field", list(BINDING))
def test_binding_requires_every_original_field(schema, field):
    binding = {key: value for key, value in BINDING.items() if key != field}
    with reject("schema"):
        prepare(schema, identity(binding_json=canonical_json(binding)))


@pytest.mark.parametrize(
    "changes",
    [
        {"extra": True},
        {"objective_revision": True},
        {"execution_epoch": 0},
        {"project_authorization_revision": -1},
        {"case_id": None},
        {"generation": None},
    ],
)
def test_binding_uses_original_closed_schema_and_integer_semantics(schema, changes):
    with reject("schema"):
        prepare(schema, identity(binding_json=canonical_json({**BINDING, **changes})))


def test_case_free_complete_binding_is_supported(schema):
    original = identity(
        binding_json=canonical_json({**BINDING, "case_id": None, "generation": None})
    )
    assert prepare(schema, original).identity.binding_json == original.binding_json


@pytest.mark.parametrize(
    "raw,code",
    [
        (b'{"model":"mini","input":"gap"}', "canonical"),
        (b'{"input":"gap", "model":"mini"}', "canonical"),
        (b'{"input":"gap","input":"other","model":"mini"}', "json"),
        (b"\xff", "json"),
        (b"{", "json"),
        (b"NaN", "json"),
        (canonical_json({"input": "gap", "model": "max"}), "schema"),
        (canonical_json({"input": "gap", "model": "mini", "pages": 1}), "schema"),
        (canonical_json({"input": "", "model": "mini"}), "schema"),
        (canonical_json({"input": 1, "model": "mini"}), "schema"),
        (b"[]", "schema"),
        (b"", "bounds"),
        (b"x" * 262145, "bounds"),
        (b"[" * 33 + b"0" + b"]" * 33, "bounds"),
        (b"[" + b"0," * 100000 + b"0]", "bounds"),
    ],
)
def test_original_request_bytes_have_explicit_shape_and_resource_failures(schema, raw, code):
    with reject(code):
        prepare(schema, identity(request_json=raw, max_input_bytes=262144))


def test_complete_request_byte_cap_includes_model_and_json_envelope(schema):
    original = identity()
    size = len(original.request_json)
    assert prepare(schema, replace(original, max_input_bytes=size)).state == "prepared"
    with reject("bounds"):
        prepare(schema, replace(original, max_input_bytes=size - 1))


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("binding_json", bytearray(b"{}"), "type"),
        ("request_json", memoryview(b"{}"), "type"),
        ("binding_json", b" " * 16385, "bounds"),
        ("investigation_scope_id", "", "bounds"),
        ("operation_id", "x" * 513, "bounds"),
        ("grant_id", 1, "type"),
        ("policy_sha256", "A" * 64, "bounds"),
        ("action_proposal_sha256", None, "type"),
        ("max_input_bytes", True, "type"),
        ("max_input_bytes", 262145, "bounds"),
        ("max_output_bytes", 0, "bounds"),
        ("max_output_bytes", UINT + 1, "bounds"),
        ("reservation_id", "\ud800", "bounds"),
    ],
)
def test_exact_scalar_types_and_bounds(schema, field, value, code):
    with reject(code):
        prepare(schema, identity(**{field: value}))


def test_bad_schema_bytes_fail_before_any_external_reference_resolution(schema):
    for bad in (b"{}", schema[:-1] + b"x"):
        with reject("schema"):
            prepare(bad)
    with reject("type"):
        prepare(bytearray(schema))


class HostileTimezone(tzinfo):
    def utcoffset(self, value):
        raise AssertionError("caller timezone method executed")


class OtherDatetime(datetime):
    pass


def test_exact_builtin_zero_offset_timezones_and_no_custom_methods(schema):
    zone_now = NOW.replace(tzinfo=ZoneInfo("UTC"))
    assert prepare(schema, now=zone_now).created_at == NOW
    assert prepare(schema, now=NOW.replace(tzinfo=timezone(timedelta(0), "zero"))).created_at == NOW
    for bad in (
        NOW.replace(tzinfo=None),
        NOW.replace(tzinfo=timezone(timedelta(hours=1))),
        NOW.replace(tzinfo=HostileTimezone()),
    ):
        with reject("time"):
            prepare(schema, now=bad)
    with reject("type"):
        prepare(schema, now=OtherDatetime(2026, 1, 2, tzinfo=UTC))


def test_deadline_equality_and_time_regression_are_invalid(schema):
    with reject("time"):
        prepare(schema, now=identity().deadline)
    journal = dispatched(schema)
    with reject("time"):
        advance(schema, journal, TransportLoss, now=NOW - timedelta(microseconds=1))
    with reject("time"):
        apply(schema, journal, replace(event(DeadlineReached, journal), expected_revision=0))


@pytest.mark.parametrize(
    "kind,payload", [(Pending, {"provider_job_id": "job"}), (TransportLoss, {})]
)
def test_possible_dispatch_then_uncertainty_preserves_original_custody(schema, kind, payload):
    start = prepare(schema)
    marked = advance(schema, start, MarkPossibleDispatch, now=NOW + timedelta(seconds=1))
    result = advance(schema, marked.journal, kind, now=NOW + timedelta(seconds=2), **payload)
    assert (start.state, marked.journal.state, result.journal.state) == (
        "prepared",
        "possibly_submitted",
        "unknown",
    )
    assert result.journal.first_dispatch_at == NOW + timedelta(seconds=1)
    assert result.journal.identity == start.identity
    assert result.journal.provider_job_id == payload.get("provider_job_id")
    assert result.evidence_state == "none"
    assert result.reservation_disposition == "hold_for_owner"
    with reject("transition"):
        advance(schema, result.journal, MarkPossibleDispatch, now=NOW + timedelta(seconds=2))


@pytest.mark.parametrize("reason", ["local_cancel", "authority_revoked", "material_steer"])
@pytest.mark.parametrize("marker", [False, True])
def test_sticky_publication_fences_never_authorize_another_dispatch(schema, reason, marker):
    journal = dispatched(schema) if marker else prepare(schema)
    fenced = advance(schema, journal, PublicationFence, reason=reason)
    assert fenced.journal.state == ("unknown" if marker else "prepared")
    assert fenced.publication_fenced is True
    assert fenced.journal.fence_reasons == (reason,)
    assert fenced.journal.identity == journal.identity
    with reject("transition"):
        advance(schema, fenced.journal, MarkPossibleDispatch)


def test_fence_order_is_fixed_independent_of_arrival_order(schema):
    journal = dispatched(schema)
    for reason in ("material_steer", "local_cancel", "authority_revoked", "local_cancel"):
        journal = advance(schema, journal, PublicationFence, reason=reason).journal
    journal = advance(schema, journal, DeadlineReached, now=journal.identity.deadline).journal
    assert journal.fence_reasons == (
        "local_cancel",
        "authority_revoked",
        "material_steer",
        "deadline",
    )


@pytest.mark.parametrize(
    "kind,payload",
    [
        (DeadlineReached, {}),
        (TransportLoss, {}),
        (Pending, {"provider_job_id": "job"}),
        (UsageObserved, {"usage": usage()}),
    ],
)
def test_any_new_event_at_deadline_adds_fence_and_preserves_first_dispatch(schema, kind, payload):
    journal = dispatched(schema)
    result = advance(schema, journal, kind, now=journal.identity.deadline, **payload)
    assert result.journal.fence_reasons == ("deadline",)
    assert result.journal.state == "unknown"
    assert result.journal.first_dispatch_at == journal.first_dispatch_at
    assert result.journal.identity.deadline == journal.identity.deadline


def test_expired_prepared_dispatch_is_rejected_without_mutation(schema):
    journal = prepare(schema)
    with reject("transition"):
        advance(schema, journal, MarkPossibleDispatch, now=journal.identity.deadline)
    assert journal.revision == 0 and journal.fence_reasons == ()


def test_latest_replay_and_stale_do_not_advance_time_or_expiry(schema):
    initial = prepare(schema)
    intent = event(MarkPossibleDispatch, initial)
    applied = apply(schema, initial, intent)
    replay = apply(schema, applied.journal, intent, now=initial.identity.deadline)
    assert replay.journal is applied.journal
    assert replay.disposition == "replay" and replay.publication_fenced is False
    assert replay.input_fingerprint != applied.input_fingerprint
    stale_event = replace(event(TransportLoss, applied.journal), expected_revision=0)
    stale = apply(schema, applied.journal, stale_event, now=initial.identity.deadline)
    assert stale.journal is applied.journal and stale.disposition == "stale"
    assert stale.journal.last_transition_at == NOW
    with reject("event_conflict"):
        apply(schema, applied.journal, replace(intent, observation_sha256="a" * 64))


def test_old_intent_with_old_revision_is_stale_not_a_new_submission(schema):
    initial = prepare(schema)
    intent = event(MarkPossibleDispatch, initial)
    marked = apply(schema, initial, intent).journal
    unknown = advance(schema, marked, TransportLoss).journal
    stale = apply(schema, unknown, intent)
    assert stale.disposition == "stale" and stale.journal is unknown


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("operation_id", "other-operation", "identity"),
        ("identity_sha256", "f" * 64, "identity"),
        ("event_id", "x" * 129, "bounds"),
        ("expected_revision", True, "type"),
        ("observation_sha256", "bad", "bounds"),
        ("provider_job_id", [], "type"),
    ],
)
def test_invalid_stale_event_is_not_hidden_by_revision_mismatch(schema, field, value, code):
    journal = dispatched(schema)
    observation = replace(event(Pending, journal, provider_job_id="job"), expected_revision=0)
    with reject(code):
        apply(schema, journal, replace(observation, **{field: value}))


@pytest.mark.parametrize("retry_class", ["permanent", "explicitly_replay_safe_transient"])
@pytest.mark.parametrize("marker", [False, True])
def test_proven_rejection_is_terminal_and_preserves_conservative_marker(
    schema, retry_class, marker
):
    journal = dispatched(schema) if marker else prepare(schema)
    proof = ResearchRejection(retry_class, "7" * 64)
    rejected = advance(schema, journal, PreSubmissionRejection, rejection=proof).journal
    assert rejected.state == "rejected" and rejected.rejection == proof
    assert rejected.first_dispatch_at == journal.first_dispatch_at
    repeated = advance(schema, rejected, PreSubmissionRejection, rejection=proof).journal
    assert repeated.rejection == proof
    with reject("observation_conflict"):
        advance(
            schema,
            repeated,
            PreSubmissionRejection,
            rejection=replace(proof, proof_sha256="8" * 64),
        )
    for kind, payload in (
        (MarkPossibleDispatch, {}),
        (Pending, {"provider_job_id": "job"}),
        (ReportObserved, {"report": report(), "provider_job_id": None}),
    ):
        with reject("transition"):
            advance(schema, repeated, kind, **payload)
    assert advance(schema, repeated, UsageObserved, usage=usage()).journal.state == "rejected"


def test_pending_job_cannot_join_a_pre_submission_rejection(schema):
    journal = advance(schema, dispatched(schema), Pending, provider_job_id="job").journal
    with reject("transition"):
        advance(
            schema,
            journal,
            PreSubmissionRejection,
            rejection=ResearchRejection("permanent", "7" * 64),
        )


@pytest.mark.parametrize(
    "changes,state,evidence",
    [
        ({"completion": "not_confirmed", "completion_receipt_sha256": None}, "unknown", "unusable"),
        ({"identifiable_source_count": 0}, "report_returned", "unusable"),
        ({"structurally_complete": False}, "report_returned", "unusable"),
        ({"report_byte_count": 1001}, "report_returned", "unusable"),
        ({"report_byte_count": 0}, "report_returned", "unusable"),
        ({"report_byte_count": 1000}, "report_returned", "unverified"),
    ],
)
def test_known_execution_is_distinct_from_usable_or_verified_findings(
    schema, changes, state, evidence
):
    result = advance(
        schema, dispatched(schema), ReportObserved, report=report(**changes), provider_job_id=None
    )
    assert result.journal.state == state and result.evidence_state == evidence
    assert result.reservation_disposition == "hold_for_owner"
    assert result.qualified_for_runtime is False


def test_late_good_report_never_clears_fences_and_later_loss_cannot_erase_completion(schema):
    journal = advance(
        schema, dispatched(schema), PublicationFence, reason="authority_revoked"
    ).journal
    complete = advance(
        schema,
        journal,
        ReportObserved,
        now=journal.identity.deadline,
        report=report(),
        provider_job_id="job",
    )
    assert complete.journal.state == "report_returned" and complete.evidence_state == "unverified"
    assert complete.journal.fence_reasons == ("authority_revoked", "deadline")
    for kind, payload in (
        (TransportLoss, {}),
        (Pending, {"provider_job_id": "job"}),
        (UsageObserved, {"usage": usage()}),
        (
            ReportObserved,
            {
                "report": report(completion="not_confirmed", completion_receipt_sha256=None),
                "provider_job_id": None,
            },
        ),
    ):
        complete = advance(schema, complete.journal, kind, now=journal.identity.deadline, **payload)
        assert complete.journal.state == "report_returned" and complete.publication_fenced is True
        assert complete.evidence_state == "unverified"
    assert len(complete.journal.reports) == 2


def test_report_interpretations_and_partial_final_bytes_are_append_only(schema):
    journal = dispatched(schema)
    partial = report(
        completion="not_confirmed", completion_receipt_sha256=None, structurally_complete=False
    )
    observations = (partial, partial, report(), report(report_sha256="8" * 64))
    for item in observations:
        journal = advance(
            schema, journal, ReportObserved, report=item, provider_job_id="job"
        ).journal
    assert journal.reports == (partial, report(), report(report_sha256="8" * 64))
    with reject("observation_conflict"):
        advance(
            schema,
            journal,
            ReportObserved,
            report=report(report_byte_count=499),
            provider_job_id="job",
        )
    with reject("observation_conflict"):
        advance(schema, journal, Pending, provider_job_id="other-job")
    with reject("observation_conflict"):
        advance(schema, journal, ReportObserved, report=report(), provider_job_id="other-job")


def test_usage_duplicates_are_single_retained_receipts_and_never_settle_cost(schema):
    journal = prepare(schema)
    for item in (usage(), usage(), usage(1)):
        result = advance(schema, journal, UsageObserved, usage=item)
        assert (
            result.journal.state == "prepared"
            and result.reservation_disposition == "hold_for_owner"
        )
        journal = result.journal
    assert journal.usage_receipts == (usage(), usage(1))
    with reject("observation_conflict"):
        advance(
            schema,
            journal,
            UsageObserved,
            usage=replace(usage(), protected_receipt_sha256="f" * 64),
        )


@pytest.mark.parametrize(
    "collection,count,kind,payload",
    [
        (
            "reports",
            32,
            ReportObserved,
            {"report": report(report_sha256="f" * 64), "provider_job_id": None},
        ),
        ("usage_receipts", 64, UsageObserved, {"usage": usage(99)}),
    ],
)
def test_full_history_rejects_new_receipts_but_can_record_a_fence(
    schema, collection, count, kind, payload
):
    journal = dispatched(schema)
    if collection == "reports":
        rows = tuple(
            report(
                report_sha256=f"{index:064x}",
                completion="not_confirmed",
                completion_receipt_sha256=None,
            )
            for index in range(count)
        )
        journal = replace(journal, state="unknown", reports=rows)
    else:
        rows = tuple(usage(index) for index in range(count))
        journal = replace(journal, usage_receipts=rows)
    with reject("history_bounds"):
        advance(schema, journal, kind, **payload)
    repeated = (
        {"report": rows[0], "provider_job_id": None}
        if collection == "reports"
        else {"usage": rows[0]}
    )
    assert getattr(advance(schema, journal, kind, **repeated).journal, collection) == rows
    fenced = advance(schema, journal, PublicationFence, reason="local_cancel")
    assert getattr(fenced.journal, collection) == rows and fenced.publication_fenced is True


def test_exact_aggregate_journal_bound_counts_original_bytes_and_receipt_overhead(schema):
    size = 240000
    original = identity(
        request_json=canonical_json({"input": "a" * size, "model": "mini"}), max_input_bytes=262144
    )
    journal = manual_initial(original)
    total = (
        len(envelope("public-web-research-journal-v1", pinned_value(journal)))
        + len(original.binding_json)
        + len(original.request_json)
    )
    size += 262144 - total
    original = replace(
        original, request_json=canonical_json({"input": "a" * size, "model": "mini"})
    )
    journal = prepare(schema, original)
    assert (
        len(envelope("public-web-research-journal-v1", pinned_value(journal)))
        + len(original.binding_json)
        + len(original.request_json)
        == 262144
    )
    with reject("bounds"):
        prepare(
            schema,
            replace(
                original, request_json=canonical_json({"input": "a" * (size + 1), "model": "mini"})
            ),
        )
    with reject("history_bounds"):
        advance(schema, journal, UsageObserved, usage=usage())
    assert journal.revision == 0 and journal.usage_receipts == ()


def test_revision_limit_does_not_overflow_and_does_not_block_exact_replay_or_stale(schema):
    journal = dispatched(schema)
    old = replace(event(TransportLoss, journal), expected_revision=UINT - 1)
    old_sha = fingerprint("public-web-research-event-v1", pinned_value(old))
    journal = replace(
        journal,
        revision=UINT,
        state="unknown",
        last_event=AppliedResearchEvent(old.event_id, old_sha, UINT - 1, UINT),
    )
    assert apply(schema, journal, old).disposition == "replay"
    stale = replace(old, event_id="old-other")
    assert apply(schema, journal, stale).disposition == "stale"
    with reject("overflow"):
        advance(schema, journal, UsageObserved, usage=usage())


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"identity_sha256": "f" * 64}, "identity"),
        ({"request_sha256": "f" * 64}, "identity"),
        ({"revision": True}, "type"),
        ({"fence_reasons": []}, "type"),
        ({"reports": []}, "type"),
        ({"usage_receipts": []}, "type"),
        ({"last_event": None}, "journal"),
        ({"created_at": NOW + timedelta(seconds=1)}, "journal"),
        ({"first_dispatch_at": None}, "journal"),
        ({"state": "prepared"}, "journal"),
        ({"state": "report_returned"}, "journal"),
        ({"provider_job_id": "job"}, "journal"),
        ({"fence_reasons": ("deadline",)}, "journal"),
        ({"fence_reasons": ("local_cancel", "local_cancel")}, "journal"),
        ({"usage_receipts": (usage(), usage())}, "journal"),
    ],
)
def test_complete_journal_is_revalidated_even_for_a_stale_event(schema, changes, code):
    journal = dispatched(schema)
    stale = replace(event(TransportLoss, journal), expected_revision=0)
    with reject(code):
        apply(schema, replace(journal, **changes), stale)


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"structurally_complete": 1}, "type"),
        ({"report_byte_count": True}, "type"),
        ({"identifiable_source_count": UINT + 1}, "bounds"),
        ({"completion_receipt_sha256": None}, "bounds"),
        ({"completion": "not_confirmed"}, "bounds"),
        ({"completion": "done"}, "bounds"),
    ],
)
def test_all_report_fields_are_checked_before_stale(schema, changes, code):
    journal = dispatched(schema)
    stale = replace(
        event(ReportObserved, journal, report=report(**changes), provider_job_id=None),
        expected_revision=0,
    )
    with reject(code):
        apply(schema, journal, stale)


def test_all_event_fields_and_input_journal_time_are_independently_fingerprinted(schema):
    journal = dispatched(schema)
    observation = event(ReportObserved, journal, report=report(), provider_job_id="job")
    result = apply(schema, journal, observation)
    event_sha = fingerprint("public-web-research-event-v1", pinned_value(observation))
    assert result.journal.last_event.event_sha256 == event_sha
    before_sha = fingerprint("public-web-research-journal-v1", pinned_value(journal))
    assert result.input_fingerprint == fingerprint(
        "public-web-research-transition-input-v1",
        {
            "schema_sha256": SCHEMA_SHA,
            "journal_fingerprint": before_sha,
            "event_fingerprint": event_sha,
            "now": project(NOW),
        },
    )
    assert result.journal_fingerprint == fingerprint(
        "public-web-research-journal-v1", pinned_value(result.journal)
    )
    variants = (
        replace(observation, observation_sha256="8" * 64),
        replace(observation, provider_job_id="other-job"),
        replace(observation, report=report(completion_receipt_sha256="9" * 64)),
    )
    for changed in variants:
        assert apply(schema, journal, changed).journal.last_event.event_sha256 != event_sha


def test_closed_events_and_non_configurable_discriminator(schema):
    journal = prepare(schema)
    for unknown in ({"kind": "mark_possible_dispatch"}, object()):
        with reject("type"):
            apply(schema, journal, unknown)
    derived = type("DerivedMark", (MarkPossibleDispatch,), {})
    with reject("type"):
        apply(schema, journal, derived("event", "operation", journal.identity_sha256, 0, "a" * 64))
    with pytest.raises(TypeError):
        MarkPossibleDispatch(
            "event", "operation", journal.identity_sha256, 0, "a" * 64, kind="pending"
        )


@pytest.mark.parametrize("record", [ResearchIdentity, ResearchJournal, Pending, ResearchReport])
def test_missing_fields_in_manually_allocated_exact_records_have_fixed_diagnostics(schema, record):
    missing = object.__new__(record)
    with reject("type"):
        if record is ResearchIdentity:
            prepare(schema, missing)
        elif record is ResearchJournal:
            apply(schema, missing, event(TransportLoss, dispatched(schema)))
        elif record is Pending:
            apply(schema, dispatched(schema), missing)
        else:
            advance(
                schema, dispatched(schema), ReportObserved, report=missing, provider_job_id=None
            )


def test_pre_cancel_and_cancellation_during_bounded_history_leave_original_unchanged(
    schema, monkeypatch
):
    cancel = Event()
    cancel.set()
    with pytest.raises(RuntimeError, match="^research_state_cancelled$"):
        prepare(b"bad schema", cancel=cancel)
    journal = replace(
        dispatched(schema),
        state="unknown",
        reports=tuple(
            report(
                report_sha256=f"{index:064x}",
                completion="not_confirmed",
                completion_receipt_sha256=None,
            )
            for index in range(8)
        ),
    )
    before = project(journal)
    cancel.clear()
    original = research._report
    seen = []

    def interrupt(item):
        original(item)
        seen.append(item)
        if len(seen) == 2:
            cancel.set()

    monkeypatch.setattr(research, "_report", interrupt)
    with pytest.raises(RuntimeError, match="^research_state_cancelled$"):
        apply(schema, journal, event(TransportLoss, journal), cancel=cancel)
    assert len(seen) == 2 and project(journal) == before


def test_cancellation_immediately_before_return_discards_the_proposal(schema, monkeypatch):
    journal = prepare(schema)
    cancel = Event()
    original = research._fingerprint

    def interrupt(kind, value):
        result = original(kind, value)
        if kind == "public-web-research-journal-v1" and value["revision"] == 1:
            cancel.set()
        return result

    monkeypatch.setattr(research, "_fingerprint", interrupt)
    with pytest.raises(RuntimeError, match="^research_state_cancelled$"):
        apply(schema, journal, event(MarkPossibleDispatch, journal), cancel=cancel)
    assert journal.revision == 0 and journal.first_dispatch_at is None


def test_maximum_closed_event_identifiers_fit_event_envelope_without_normalization(schema):
    # Escaped control codepoints cost six canonical bytes each, more than UTF-8
    # Unicode characters. The closed scalar caps make 16 KiB unreachable for a
    # valid event; the independent envelope measures the worst string expansion.
    journal = prepare(schema, identity(operation_id="\x00" * 512))
    journal = advance(schema, journal, MarkPossibleDispatch).journal
    observation = event(Pending, journal, event_id="\x00" * 128, provider_job_id="\x00" * 512)
    encoded = envelope("public-web-research-event-v1", pinned_value(observation))
    assert len(encoded) < 16384
    result = apply(schema, journal, observation)
    assert result.journal.provider_job_id == "\x00" * 512
    assert result.journal.last_event.event_sha256 == hashlib.sha256(encoded).hexdigest()
    with reject("bounds"):
        apply(schema, journal, replace(observation, event_id="\x00" * 129))


def test_scalar_subclasses_are_rejected_without_invoking_caller_methods(schema):
    class HostileID(str):
        def __len__(self):
            raise AssertionError("caller string method executed")

    class HostileInt(int):
        def __le__(self, other):
            raise AssertionError("caller integer method executed")

    with reject("type"):
        prepare(schema, identity(operation_id=HostileID("operation")))
    with reject("type"):
        prepare(schema, identity(max_input_bytes=HostileInt(4096)))


@pytest.mark.parametrize("collision", [False, True])
def test_hostile_event_metaclass_is_rejected_without_hash_or_equality_callbacks(schema, collision):
    calls = []

    class HostileMeta(type):
        def __hash__(cls):
            calls.append("class_hash")
            return hash(Pending) if collision else 0

        def __eq__(cls, other):
            calls.append("class_equality")
            return True

    class HostileEvent(metaclass=HostileMeta):
        pass

    caught = None
    try:
        apply(schema, dispatched(schema), HostileEvent())
    except Exception as error:
        caught = error
    assert calls == []
    assert type(caught) is ValueError and str(caught) == "research_state_type"


def test_hostile_timezone_metaclass_cannot_admit_custom_timezone_or_run_callbacks(schema):
    calls = []

    class HostileMeta(type):
        def __eq__(cls, other):
            calls.append("class_equality")
            return True

    class HostileZone(tzinfo, metaclass=HostileMeta):
        def utcoffset(self, value):
            calls.append("timezone_offset")
            return timedelta(0)

    custom_now = NOW.replace(tzinfo=HostileZone())
    caught = None
    try:
        prepare(schema, now=custom_now)
    except Exception as error:
        caught = error
    assert calls == []
    assert type(caught) is ValueError and str(caught) == "research_state_time"


def test_inputs_are_immutable_diagnostics_are_fixed_and_no_effects_or_clock_are_used(
    schema, monkeypatch
):
    journal = dispatched(schema)
    observation = event(ReportObserved, journal, report=report(), provider_job_id="job")
    before = project(journal)

    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected external effect")

    with monkeypatch.context() as context:
        context.setattr("builtins.open", forbidden)
        context.setattr(Path, "open", forbidden)
        context.setattr(socket, "socket", forbidden)
        context.setattr(subprocess, "Popen", forbidden)
        context.setattr(time, "time", forbidden)
        context.setattr(time, "monotonic", forbidden)
        result = apply(schema, journal, observation)
    assert project(journal) == before
    for value in (journal, journal.identity, observation, observation.report, result):
        assert not hasattr(value, "__dict__")
        assert "Public evidence gap" not in repr(value)
        with pytest.raises(FrozenInstanceError):
            setattr(value, fields(value)[0].name, None)
    with reject("bounds") as caught:
        prepare(schema, identity(operation_id="sensitive-" * 100))
    assert "sensitive" not in str(caught.value) and caught.value.__cause__ is None
    assert (
        result.reservation_disposition == "hold_for_owner" and result.qualified_for_runtime is False
    )
