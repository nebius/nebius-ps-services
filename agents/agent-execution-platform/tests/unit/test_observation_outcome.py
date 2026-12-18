"""Only protected owner projections can accompany an effect's original receipt."""

from dataclasses import replace

import pytest
from tests.unit.test_observation_cursor import SCOPE
from tests.unit.test_observation_page import EVIDENCE, row

from ai_support.contracts import canonical_json
from ai_support.task_context.inputs import sha
from ai_support.task_context.observation_outcome import (
    ArtifactCustody,
    AuthorizedView,
    EffectOutcome,
    prepare_outcome,
)
from ai_support.task_context.records import WorkingStateError


def outcome(scope=SCOPE, *, tool="read_status", receipt_id="receipt-1", **fields):
    raw = canonical_json(
        {
            "effect_id": "effect",
            "action_id": "action",
            "request_digest": "b" * 64,
            "state": "succeeded",
            "remote_receipt_id": "remote",
            "reservation_id": "held",
            "submitted_at": "2026-01-01T00:00:00Z",
            "verified_at": None,
            "result_artifact_id": None,
        }
        | fields
    )
    return EffectOutcome(scope, receipt_id, tool, raw, sha(raw))


def authorized(event, artifact=None, *, head="d" * 64, **fields):
    view = row(
        1, **({"producer_receipt_id": event.receipt_id, "tool_name": event.tool_name} | fields)
    ).view
    return AuthorizedView(event.scope, head, event.receipt_sha256, view, sha(view), artifact)


def custody(scope=SCOPE):
    ref = EVIDENCE | {
        "domain": "application",
        "object_id": "artifact",
        "tenant_id": scope.tenant_id,
        "application_project_id": scope.application_project_id,
        "recovery_generation": scope.recovery_generation,
    }
    metadata = canonical_json(
        {
            "artifact_id": "artifact",
            "object_version": "v1",
            "sha256": ref["content_digest"],
            "bytes": 8,
            "media_type": "text/plain",
            "classification": "internal",
            "lineage_id": "lineage",
            "tenant_id": scope.tenant_id,
            "application_project_id": scope.application_project_id,
        }
    )
    return ref, ArtifactCustody(
        metadata, sha(metadata), "v1", ref["content_digest"], 8, sha(canonical_json(ref))
    )


@pytest.mark.parametrize("state", ["submitted", "unknown", "reconciliation_required"])
def test_ambiguous_execution_always_keeps_the_receipt_and_requires_reconciliation(state):
    event = outcome(state=state)
    result = prepare_outcome(event, authorized(event, outcome="unknown"))
    assert result.disposition == "reconcile"
    assert result.view is None
    assert result.event == event


@pytest.mark.parametrize("name", ["get_task_context", "get_case_history", "list_task_observations"])
def test_history_never_records_itself_in_the_investigative_index(name):
    event = outcome(tool=name)
    assert prepare_outcome(event, authorized(event)).disposition == "suppressed"


@pytest.mark.parametrize(
    ("state", "value"), [("succeeded", "completed"), ("failed", "failed"), ("denied", "denied")]
)
def test_only_consistent_sanitized_views_are_retained(state, value):
    event = outcome(state=state)
    grant = authorized(event, outcome=value)
    result = prepare_outcome(event, grant)
    assert result.disposition == "recorded" and result.view == grant.view
    assert "synthetic" not in repr(result)
    for other in (
        None,
        authorized(event, outcome="unknown"),
        authorized(event, tool_name="other"),
        authorized(event, producer_receipt_id="other"),
        replace(grant, view=b"private"),
        replace(grant, scope=replace(SCOPE, execution_epoch=9)),
        replace(grant, receipt_sha256="c" * 64),
        replace(grant, view_sha256="f" * 64),
    ):
        refused = prepare_outcome(event, other)
        assert refused.disposition == "suppressed"
        assert refused.view is None and refused.event == event


def test_corrupt_original_cannot_be_treated_as_a_suppressed_success():
    event = outcome()
    for wrong in (
        replace(event, receipt_sha256="0" * 64),
        outcome(state="approved"),
        outcome(state="proposed"),
    ):
        with pytest.raises(WorkingStateError):
            prepare_outcome(wrong, None)


def test_artifact_requires_the_exact_committed_metadata_and_protected_version():
    event = outcome(result_artifact_id="artifact")
    ref, proof = custody()
    view = authorized(event, proof, evidence=[ref])
    assert prepare_outcome(event, view).view == view.view
    for change in (
        {"metadata": b"{}"},
        {"committed_sha256": "b" * 64},
        {"object_version": "v2"},
        {"content_sha256": "a" * 64},
        {"byte_count": 7},
        {"reference_sha256": "e" * 64},
    ):
        assert prepare_outcome(event, replace(view, artifact=replace(proof, **change))).view is None
    other = outcome(result_artifact_id="other")
    assert prepare_outcome(other, authorized(other, proof, evidence=[ref])).view is None
    for denied in (
        replace(view, artifact=None),
        authorized(event, proof),
        authorized(event, proof, evidence=[ref, ref]),
        authorized(event, proof, evidence=[ref | {"revision_id": "other"}]),
        authorized(event, evidence=[ref]),
    ):
        assert prepare_outcome(event, denied).view is None
    assert prepare_outcome(outcome(), authorized(outcome(), evidence=[ref])).view is None


def test_pre_submission_denial_can_be_observed_without_creating_an_attempt():
    event = outcome(state="denied", reservation_id=None, remote_receipt_id=None, submitted_at=None)
    view = authorized(event, outcome="denied")
    assert prepare_outcome(event, view).view == view.view


def test_early_observation_never_certifies_a_later_submission():
    event = outcome(submitted_at="2026-01-01T12:00:00.123456001Z")
    assert prepare_outcome(event, authorized(event)).view is None
