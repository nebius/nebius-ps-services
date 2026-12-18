"""Exercise protected effect/usage comparisons with no real Research job or spend."""

import hashlib
from copy import deepcopy
from dataclasses import replace

import pytest
from tests.unit.test_public_web_grants import records
from tests.unit.test_public_web_research import digest

from ai_support.contracts import canonical_json
from ai_support.public_web_grants import bind_research
from ai_support.public_web_settlement import Reconciliation, assess_research

REPORT = {"report": "Unverified synthesis", "sources": [{"url": "https://source.example/article"}]}


def operation(state="succeeded", *, charge=4000, body=None):
    bundle = records()
    hold = bind_research(**bundle)
    original = {
        "action_id": bundle["proposal"]["action_id"],
        "request_digest": hold["request_digest"],
        "state": "submitted",
        "effect_id": "effect",
        "reservation_id": "reservation",
        "remote_receipt_id": None,
        "submitted_at": "2026-10-22T12:00:00Z",
        "verified_at": None,
        "result_artifact_id": None,
    }
    receipt = {**original, "state": state, "remote_receipt_id": "remote"}
    if state == "succeeded":
        receipt["result_artifact_id"] = "artifact"
        if body is None:
            body = canonical_json(REPORT)
    current = Reconciliation(
        scope_sha256=hold["request_id"],
        reservation_id="reservation",
        reservation_sha256=digest(hold),
        submission_count=1,
        original_sha256=digest(original),
        receipt_sha256=digest(receipt),
        prior_remote_id=None,
        settlement_authorized=True,
        publish_current=True,
        checked_at="2026-10-22T12:00:10Z",
        qualified_ceiling_microunits=880000,
        charged_microunits=charge,
        report_sha256=hashlib.sha256(body).hexdigest() if body is not None else None,
        truncated=False,
        max_output_bytes=131072,
    )
    return dict(hold=hold, original=original, receipt=receipt, current=current, output=body)


@pytest.mark.parametrize("state", ["submitted", "unknown", "reconciliation_required"])
@pytest.mark.parametrize("charge", [None, 0, 1200])
def test_possible_dispatch_is_never_a_retry_refund_or_clean_cancellation(state, charge):
    args = operation(state, charge=charge)
    args["current"] = replace(args["current"], publish_current=False)
    before = deepcopy(args)
    decision = assess_research(**args)
    assert args == before
    assert decision.reconciliation_required and decision.hold_reservation
    assert decision.remote_receipt_id == "remote"
    assert not decision.publishable and decision.report is None


@pytest.mark.parametrize("charge", [None, 0, 4000, 880000])
def test_returned_report_and_known_charge_are_independent(charge):
    args = operation(charge=charge)
    outcome = assess_research(**args)
    assert outcome.reconciliation_required is (charge is None)
    assert outcome.hold_reservation is (charge is None)
    assert outcome.publishable
    assert outcome.report.provenance == "model_proposed"
    assert outcome.report.text == REPORT["report"]
    assert [item.url for item in outcome.report.sources] == [REPORT["sources"][0]["url"]]
    assert all(item.status == "lead" and item.content is None for item in outcome.report.sources)
    assert REPORT["report"] not in repr(outcome)
    assert REPORT["sources"][0]["url"] not in repr(outcome)


@pytest.mark.parametrize(
    "changes",
    [
        {"publish_current": False},
        {"checked_at": "2026-10-22T12:01:00Z"},
        {"checked_at": "2026-10-22T12:01:00.000000001Z"},
    ],
)
def test_late_authoritative_result_can_settle_without_reviving_the_task(changes):
    args = operation()
    args["current"] = replace(args["current"], **changes)
    outcome = assess_research(**args)
    assert not outcome.publishable and outcome.report is None
    assert not outcome.hold_reservation and not outcome.reconciliation_required


@pytest.mark.parametrize(
    "content",
    [
        {},
        {**REPORT, "sources": []},
        {**REPORT, "report": " "},
        {**REPORT, "report": True},
        {**REPORT, "sources": REPORT["sources"] * 2},
        {**REPORT, "sources": [{"url": ""}]},
        {**REPORT, "sources": [{"url": "x", "claims_verified": True}]},
        {**REPORT, "verified": True},
        b"bad",
        b'{"report":"one","report":"two","sources":[]}',
        b"\xff",
    ],
)
def test_malformed_report_cannot_erase_known_execution_or_spend(content):
    args = operation(body=content if type(content) is bytes else canonical_json(content))
    decision = assess_research(**args)
    assert not decision.publishable and decision.report is None
    assert not decision.reconciliation_required and not decision.hold_reservation


@pytest.mark.parametrize("changes", [{"max_output_bytes": 16}, {"truncated": True}])
def test_size_and_truncation_are_checked_on_original_bytes(changes):
    args = operation(body=canonical_json({**REPORT, "status": "completed"}))
    assert assess_research(**args).publishable
    args["current"] = replace(args["current"], **changes)
    assert not assess_research(**args).publishable


@pytest.mark.parametrize(
    "changes",
    [
        {"settlement_authorized": False},
        {"settlement_authorized": 1},
        {"publish_current": 1},
        {"scope_sha256": "0" * 64},
        {"reservation_sha256": "0" * 64},
        {"original_sha256": "0" * 64},
        {"receipt_sha256": "0" * 64},
        {"reservation_id": "other"},
        {"prior_remote_id": "different"},
        {"report_sha256": "0" * 64},
        {"report_sha256": None},
        {"submission_count": 2},
        {"submission_count": True},
        {"charged_microunits": False},
        {"charged_microunits": -1},
        {"charged_microunits": 880001},
        {"qualified_ceiling_microunits": True},
        {"qualified_ceiling_microunits": 0},
        {"qualified_ceiling_microunits": 880001},
        {"max_output_bytes": True},
        {"max_output_bytes": 0},
        {"truncated": 1},
        {"checked_at": "2026-10-22T11:59:59.999999999Z"},
    ],
)
def test_current_reconciliation_evidence_must_bind_the_original_operation(changes):
    args = operation()
    args["current"] = replace(args["current"], **changes)
    with pytest.raises(ValueError, match="^Invalid Research settlement$"):
        assess_research(**args)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("effect_id", "new"),
        ("action_id", "new"),
        ("reservation_id", "new"),
        ("request_digest", "b" * 64),
        ("submitted_at", "2026-10-22T12:00:01Z"),
        ("verified_at", "2026-10-22T12:00:11Z"),
        ("state", "canceled"),
        ("state", "denied"),
        ("state", "approved"),
        ("result_artifact_id", None),
    ],
)
def test_repinning_a_different_effect_does_not_move_the_charge(field, value):
    args = operation()
    args["receipt"][field] = value
    args["current"] = replace(args["current"], receipt_sha256=digest(args["receipt"]))
    with pytest.raises(ValueError):
        assess_research(**args)


def test_confirmed_remote_failure_is_not_a_user_cancellation_or_a_refund():
    args = operation("failed", charge=None)
    unknown = assess_research(**args)
    assert unknown.hold_reservation and unknown.reconciliation_required
    args["current"] = replace(args["current"], charged_microunits=123)
    known = assess_research(**args)
    assert not known.hold_reservation and not known.reconciliation_required
    assert not known.publishable and known.report is None


@pytest.mark.parametrize("publish", [True, False])
@pytest.mark.parametrize(
    "body", [{"status": "pending", "id": "remote"}, {**REPORT, "status": "pending"}]
)
def test_explicit_pending_conflicts_with_success_even_after_local_cancellation(body, publish):
    args = operation(body=canonical_json(body))
    args["current"] = replace(args["current"], publish_current=publish)
    decision = assess_research(**args)
    assert decision.reconciliation_required and decision.hold_reservation
    assert not decision.publishable


def test_missing_protected_artifact_cannot_be_treated_as_a_returned_report():
    args = operation()
    args["output"] = None
    with pytest.raises(ValueError):
        assess_research(**args)
    args["receipt"]["result_artifact_id"] = None
    args["current"] = replace(
        args["current"], receipt_sha256=digest(args["receipt"]), report_sha256=None
    )
    decision = assess_research(**args)
    assert decision.reconciliation_required and decision.hold_reservation


def test_a_matching_but_malformed_scope_is_not_a_valid_research_identity():
    args = operation()
    args["hold"]["request_id"] = "short"
    args["current"] = replace(
        args["current"], scope_sha256="short", reservation_sha256=digest(args["hold"])
    )
    with pytest.raises(ValueError):
        assess_research(**args)


def test_even_a_pinned_reservation_must_cover_the_qualified_maximum():
    args = operation(charge=0)
    args["hold"]["amounts"]["cost_microunits"] -= 1
    args["current"] = replace(args["current"], reservation_sha256=digest(args["hold"]))
    with pytest.raises(ValueError):
        assess_research(**args)


@pytest.mark.parametrize("remote_id", ["", " "])
def test_unusable_remote_identifier_cannot_support_a_known_receipt(remote_id):
    args = operation()
    args["receipt"]["remote_receipt_id"] = remote_id
    args["current"] = replace(args["current"], receipt_sha256=digest(args["receipt"]))
    with pytest.raises(ValueError):
        assess_research(**args)


def test_a_lost_reply_can_have_no_provider_identifier():
    args = operation("unknown", charge=None)
    args["receipt"]["remote_receipt_id"] = None
    args["current"] = replace(args["current"], receipt_sha256=digest(args["receipt"]))
    decision = assess_research(**args)
    assert decision.remote_receipt_id is None and decision.hold_reservation
