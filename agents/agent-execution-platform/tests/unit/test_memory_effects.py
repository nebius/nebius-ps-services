"""A Memory claim cannot certify the action it describes."""

from dataclasses import asdict, replace
from datetime import timedelta

import pytest
from tests.unit.test_memory_admission import NOW, digest, external, node, record, reference
from tests.unit.test_memory_admission import schema_bytes as schema_bytes
from tests.unit.test_memory_recall import HISTORY, arguments, revision, supported
from tests.unit.test_memory_recheck import decision

from ai_support.memory.effects import ActionClaim, EffectEvidence
from ai_support.memory.recall import _select_memory_revisions

SUBMITTED = "2025-12-31T23:59:58Z"
VERIFIED = "2025-12-31T23:59:59Z"
REQUEST = digest("action-request")
CHECK = {
    "criterion_id": "observed",
    "verdict": "pass",
    "evidence_ids": ["check"],
    "reason": "Observed independently.",
}


def action(schema_bytes, *, receipt=None, outcome=None, kind="completed", proof=True, fields=None):
    base = supported(schema_bytes)
    (support,) = base["supporting_cuts"]
    (template,) = support.eligible_refs
    effect = record(
        "EffectReceipt",
        {
            "action_id": "action",
            "effect_id": "effect",
            "request_digest": REQUEST,
            "state": "succeeded",
            "remote_receipt_id": "remote",
            "reservation_id": "reservation",
            "submitted_at": SUBMITTED,
            "verified_at": VERIFIED,
            "result_artifact_id": "result",
        }
        | (receipt or {}),
    )
    observed = record(
        "ActionOutcome",
        {
            "effect_id": "effect",
            "execution_state": "succeeded",
            "submitted_at": SUBMITTED,
            "reconciliation_status": "not_required",
            "reconciled_at": None,
            "verification_status": "passed",
            "checks": [CHECK],
            "result_artifact_ids": ["result"],
            "cleanup_pending": False,
        }
        | (outcome or {}),
    )
    receipt_ref, outcome_ref, check = tuple(
        replace(template, object_id=key, revision_id=key + "-rev", content_digest=sha)
        for key, sha in (
            ("receipt", effect.sha256),
            ("outcome", observed.sha256),
            ("check", digest("proof")),
        )
    )
    refs = (receipt_ref, outcome_ref, check) if proof else ()
    evidence = (
        EffectEvidence(effect, receipt_ref, observed, outcome_ref, (check,)) if proof else None
    )
    item = revision("r", external_evidence=[asdict(ref) for ref in refs], **(fields or {}))
    claim = ActionClaim(item.root, kind, "action", "effect", REQUEST, ("observed",), evidence)
    item = replace(item, action=claim)
    inputs = arguments(schema_bytes, item, query=HISTORY)
    inputs["nodes"] = (node(item.root, (reference(), *refs)), node(reference()))
    inputs["external_checks"] = tuple(
        decision(external(inputs["context"], ref), decision_id=ref.object_id) for ref in refs
    )
    inputs["supporting_cuts"] = (replace(support, eligible_refs=refs),)
    return inputs


def test_a_real_receipt_cannot_be_attached_to_a_different_memory_revision(schema_bytes):
    inputs = action(schema_bytes)
    (item,) = inputs["candidates"]
    refs = inputs["supporting_cuts"][0].eligible_refs
    other = revision("unrelated", external_evidence=[asdict(ref) for ref in refs])
    inputs["candidates"] = (replace(other, action=item.action),)
    inputs["nodes"] = (node(other.root, (reference(), *refs)), node(reference()))
    assert not _select_memory_revisions(**inputs).refs


def test_false_like_action_is_never_a_plain_record(schema_bytes):
    inputs = action(schema_bytes)
    inputs["candidates"] = (replace(inputs["candidates"][0], action=False),)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _select_memory_revisions(**inputs)


def test_intention_can_precede_effect_allocation(schema_bytes):
    inputs = action(schema_bytes, kind="intended", proof=False)
    (item,) = inputs["candidates"]
    inputs["candidates"] = (replace(item, action=replace(item.action, effect_id=None)),)
    assert _select_memory_revisions(**inputs).intention_refs


@pytest.mark.parametrize(
    "change",
    [
        {"verification_status": "refuted"},
        {"verification_status": "verified", "verified_at": "2026-01-01T00:00:00.001Z"},
    ],
)
def test_contradictory_memory_metadata_cannot_certify_a_completed_action(schema_bytes, change):
    inputs = action(schema_bytes, fields=change)
    assert not _select_memory_revisions(**inputs).refs


def test_public_schema_rejects_a_timestamp_on_unverified_memory(schema_bytes):
    inputs = action(schema_bytes, fields={"verified_at": VERIFIED})
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        _select_memory_revisions(**inputs)


def test_completion_requires_independent_evidence_for_every_criterion(schema_bytes):
    inputs = action(schema_bytes)
    result = _select_memory_revisions(**inputs)
    assert result.refs == result.completed_effect_refs == (inputs["candidates"][0].root,)
    assert not result.intention_refs and not result.qualified_for_runtime
    assert "Observed independently" not in repr(result)


@pytest.mark.parametrize("proof", [True, False])
def test_even_a_successful_later_receipt_cannot_rewrite_an_intention(schema_bytes, proof):
    inputs = action(schema_bytes, kind="intended", proof=proof)
    result = _select_memory_revisions(**inputs)
    assert result.refs == result.intention_refs == (inputs["candidates"][0].root,)
    assert not result.completed_effect_refs


def test_no_evidence_cannot_become_a_completed_effect(schema_bytes):
    assert not _select_memory_revisions(**action(schema_bytes, proof=False)).refs


@pytest.mark.parametrize(
    "receipt",
    [
        {"state": value}
        for value in (
            "proposed",
            "approved",
            "submitted",
            "unknown",
            "failed",
            "denied",
            "canceled",
            "reconciliation_required",
        )
    ]
    + [
        {"action_id": "other"},
        {"effect_id": "other"},
        {"request_digest": digest("other")},
        {"verified_at": None},
        {"verified_at": "2026-01-01T00:00:00.000000001Z"},
        {"verified_at": "2025-12-31T23:59:57Z"},
        {"result_artifact_id": "elsewhere"},
    ],
)
def test_wrong_unsettled_or_unverified_receipt_is_insufficient(schema_bytes, receipt):
    assert not _select_memory_revisions(**action(schema_bytes, receipt=receipt)).refs


@pytest.mark.parametrize(
    "outcome",
    [
        {"effect_id": "other"},
        {"execution_state": "proposed"},
        {"submitted_at": VERIFIED},
        {"verification_status": "failed"},
        {"checks": [CHECK | {"criterion_id": "other"}]},
        {"checks": [CHECK, CHECK]},
        {"checks": [CHECK | {"evidence_ids": []}]},
        {"checks": [CHECK | {"evidence_ids": ["outcome"]}]},
        {"cleanup_pending": True},
        {"reconciliation_status": "required"},
        {"reconciliation_status": "pending"},
        {"reconciliation_status": "resolved"},
        {"reconciliation_status": "resolved", "reconciled_at": "2026-01-01T00:00:00.001Z"},
        {"reconciled_at": VERIFIED},
    ],
)
def test_independent_outcome_and_frozen_checks_must_agree(schema_bytes, outcome):
    assert not _select_memory_revisions(**action(schema_bytes, outcome=outcome)).refs


def test_completion_with_resolved_reconciliation_and_exact_time(schema_bytes):
    inputs = action(
        schema_bytes, outcome={"reconciliation_status": "resolved", "reconciled_at": VERIFIED}
    )
    assert _select_memory_revisions(**inputs).completed_effect_refs
    earlier = NOW - timedelta(seconds=2)
    inputs["query"] = replace(HISTORY, valid_at=earlier)
    inputs["supporting_cuts"] = (replace(inputs["supporting_cuts"][0], valid_at=earlier),)
    assert not _select_memory_revisions(**inputs).refs


@pytest.mark.parametrize("mutation", ["outcome", "receipt", "self", "extra", "foreign"])
def test_owning_attestations_must_be_distinct_and_reachable(schema_bytes, mutation):
    inputs = action(schema_bytes)
    (item,) = inputs["candidates"]
    proof = item.action.evidence
    if mutation in {"outcome", "receipt"}:
        proof = replace(
            proof, **{mutation: replace(getattr(proof, mutation), sha256=digest("other"))}
        )
    elif mutation == "self":
        proof = replace(proof, observations=(proof.receipt_ref,))
    elif mutation == "foreign":
        proof = replace(
            proof, observations=(replace(proof.observations[0], application_project_id="other"),)
        )
    else:
        proof = replace(proof, observations=(*proof.observations, reference("extra")))
    inputs["candidates"] = (replace(item, action=replace(item.action, evidence=proof)),)
    assert not _select_memory_revisions(**inputs).refs


def test_current_revocation_defeats_historical_effect_proof(schema_bytes):
    inputs = action(schema_bytes)
    ref = inputs["candidates"][0].action.evidence.observations[0]
    inputs["external_checks"] = (
        *inputs["external_checks"][:-1],
        external(inputs["context"], ref, "denied"),
    )
    assert not _select_memory_revisions(**inputs).refs


def test_one_decision_cannot_authorize_distinct_receipt_and_observation_requests(schema_bytes):
    inputs = action(schema_bytes)
    inputs["external_checks"] = tuple(
        decision(check, decision_id="reused") for check in inputs["external_checks"]
    )
    assert not _select_memory_revisions(**inputs).refs
