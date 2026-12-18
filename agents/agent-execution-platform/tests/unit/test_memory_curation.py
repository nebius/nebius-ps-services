"""Real pure-owner composition under explicit fixture trust, not runtime proof."""

from __future__ import annotations

import hashlib
import json
from dataclasses import FrozenInstanceError, asdict, fields, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from ai_support.contracts import canonical_json
from ai_support.knowledge.lineage_closure import (
    Context,
    EvidenceRef,
    ExternalCheck,
    LineageNode,
    Scope,
)
from ai_support.knowledge.temporal_evidence import CutIndex, SealedCut
from ai_support.knowledge.temporal_evidence import Scope as TemporalScope
from ai_support.memory import curation
from ai_support.memory.admission import (
    ExtractionJob,
    MemoryRecord,
    ProducerInputBinding,
    _bind_memory_extraction,
    _validate_extraction_binding,
)
from ai_support.memory.curation import (
    CurationSnapshot,
    DesignatedReview,
    IndependentAssessment,
    PromotionPolicy,
    _plan_memory_promotion,
)

START = datetime(2026, 1, 1, tzinfo=UTC)
NOW = START + timedelta(days=2)


def digest(value):
    return hashlib.sha256(value.encode() if type(value) is str else value).hexdigest()


def record(definition, value):
    raw = canonical_json(value)
    return MemoryRecord(definition, raw, digest(raw))


def reference(name, **changes):
    return replace(
        EvidenceRef(
            "memory-owner",
            "memory",
            "tenant",
            name,
            name + "-revision",
            digest(name),
            "dependency",
            7,
            1,
            "generation",
            "project",
        ),
        **changes,
    )


def node(ref, parents=(), **changes):
    return replace(
        LineageNode(
            ref,
            parents,
            digest("manifest:" + ref.object_id),
            "complete" if parents else "source_leaf",
            "eligible",
        ),
        **changes,
    )


@pytest.fixture(scope="module")
def schema_bytes():
    return (Path(__file__).parents[2] / "docs/contracts/schemas/domain.schema.json").read_bytes()


def admitted(schema_bytes, roots=None, nodes=None):
    source, uncited = reference("source"), reference("uncited")
    roots = (source, uncited) if roots is None else roots
    nodes = tuple(node(ref) for ref in roots) if nodes is None else nodes
    submission = record(
        "MemoryCandidateSubmission",
        {
            "kind": "episodic",
            "requested_scope_id": "team",
            "proposal": "Original extraction request.",
            "evidence_references": [asdict(roots[0])],
        },
    )
    original_digest = digest("original input projection is deliberately independent")
    manifest = record(
        "MemoryInputManifest",
        {
            "manifest_id": "manifest",
            "tenant_id": "tenant",
            "application_project_id": "project",
            "ingestion_id": "ingestion",
            "input_digest": original_digest,
            "dependencies": [asdict(ref) for ref in roots],
            "previous_summary_revision_ids": [],
            "selection_policy_digest": digest("selection"),
            "complete": True,
        },
    )
    receipt = record(
        "MemoryIngestionReceipt",
        {
            "ingestion_id": "ingestion",
            "tenant_id": "tenant",
            "application_project_id": "project",
            "producer_principal_id": "producer",
            "input_digest": original_digest,
            "input_manifest_id": "manifest",
            "admission_status": "accepted",
            "processing_status": "queued",
            "readiness": {name: "pending" for name in ("exact", "lexical", "vector", "graph")},
            "memory_revision_ids": [],
            "received_at": "2025-12-31T23:59:58Z",
            "updated_at": "2025-12-31T23:59:59Z",
        },
    )
    producer = ProducerInputBinding(
        "tenant",
        "project",
        "producer",
        "submit",
        "original-key",
        "ingestion",
        "manifest",
        original_digest,
        submission.sha256,
        manifest.sha256,
        receipt.sha256,
        "committed_event",
        "event",
        "event-evidence",
        digest("event"),
        None,
        "extractor",
        "scope-binding",
        "audience",
        ("team",),
        7,
        "generation",
        START,
        START + timedelta(seconds=30),
        "allowed",
        True,
    )
    payload = b"Original bounded payload including uncited evidence."
    job = ExtractionJob(
        "job",
        "ingestion",
        "memory",
        digest("profile"),
        digest("model"),
        digest("schema"),
        digest("prompt"),
        original_digest,
        digest(payload),
        payload,
        10,
        digest("tokenizer"),
        "measurement",
        digest("measurement"),
        START - timedelta(seconds=1),
        START + timedelta(minutes=4),
        100,
        50,
        3,
        1,
        100,
        20,
        10,
        15,
        3,
        1,
        "ready",
        "no_tools",
        "job-evidence",
        digest("job"),
    )
    result = _bind_memory_extraction(
        submission,
        manifest,
        receipt,
        producer,
        job,
        (),
        nodes,
        (),
        Context(
            Scope("tenant", "project"),
            "memory",
            "extractor",
            "scope-binding",
            "memory_extract",
            "audience",
            "generation",
            7,
            "extract-request",
        ),
        schema_bytes=schema_bytes,
        now=START,
    )
    assert result.code == "bound"
    return result.binding, nodes


@pytest.fixture(scope="module")
def original_binding(schema_bytes):
    return admitted(schema_bytes)


@pytest.fixture
def arguments(schema_bytes, original_binding):
    binding, original_nodes = original_binding
    verifier = reference("independent-verifier")
    memory = record(
        "Memory",
        {
            "memory_id": "memory",
            "revision_id": "memory-revision",
            "tenant_id": "tenant",
            "application_project_id": "project",
            "domain": "memory",
            "kind": "episodic",
            "status": "candidate",
            "claim": "The observed episode remains attributable.",
            "scope_id": "team",
            "lineage_id": "lineage",
            "evidence_revision_ids": ["source-revision"],
            "external_evidence": [asdict(reference("source"))],
            "verified_at": None,
            "policy_digest": digest("promotion-policy"),
            "verification_status": "unverified",
            "recorded_from_seq": 5,
            "recorded_to_seq": None,
            "validity": {
                "precision": "exact",
                "valid_from": "2026-01-01T00:00:00Z",
                "valid_to": None,
            },
        },
    )
    current = CurationSnapshot(
        "snapshot",
        3,
        "tenant",
        "project",
        "memory",
        "memory-revision",
        5,
        memory.sha256,
        binding.input_fingerprint,
        "output-receipt",
        digest("output-receipt"),
        "lineage",
        "producer",
        "curator",
        "scope-binding",
        "audience",
        ("team",),
        ("reviewer",),
        7,
        "generation",
        NOW,
        NOW + timedelta(minutes=2),
        "allowed",
        "fresh",
        "freshness-receipt",
        digest("freshness"),
        "none",
        "conflict-receipt",
        digest("conflict"),
        (),
        "cut",
        digest("cut"),
        True,
        "owner-receipt",
        digest("owner"),
    )
    policy = PromotionPolicy(
        digest("promotion-policy"),
        "policy-receipt",
        digest("policy-evidence"),
        "episodic",
        "episode",
        False,
        True,
        False,
        False,
        START + timedelta(hours=1),
        NOW + timedelta(minutes=2),
    )
    assessment = IndependentAssessment(
        "assessment",
        "assessor",
        memory.sha256,
        digest(json.loads(memory.body)["claim"]),
        binding.input_fingerprint,
        policy.policy_digest,
        "supported",
        START + timedelta(days=1),
        NOW + timedelta(minutes=2),
        (verifier,),
        "assessment-evidence",
        digest("assessment"),
    )
    cut = SealedCut(
        "memory", "tenant", "cut", 10, 7, "generation", NOW - timedelta(seconds=1), digest("cut")
    )
    return dict(
        memory=memory,
        binding=binding,
        current=current,
        policy=policy,
        assessment=assessment,
        review=None,
        nodes=(*original_nodes, node(verifier)),
        external_checks=(),
        context=Context(
            Scope("tenant", "project"),
            "memory",
            "curator",
            "scope-binding",
            "memory_curate",
            "audience",
            "generation",
            7,
            "curate-request",
        ),
        cut_index=CutIndex(
            TemporalScope("tenant", "project"), "memory", "generation", cut, (cut,), NOW
        ),
        schema_bytes=schema_bytes,
        now=NOW,
    )


def change_memory(arguments, **changes):
    original = arguments["memory"]
    updated = record("Memory", json.loads(original.body) | changes)
    arguments["memory"] = updated
    arguments["current"] = replace(arguments["current"], memory_sha256=updated.sha256)
    arguments["assessment"] = replace(
        arguments["assessment"],
        memory_sha256=updated.sha256,
        claim_sha256=digest(json.loads(updated.body)["claim"]),
    )
    return updated


def change_current(arguments, **changes):
    arguments["current"] = replace(arguments["current"], **changes)


def approved_review(arguments):
    assessment = arguments["assessment"]
    return DesignatedReview(
        "review",
        "reviewer",
        arguments["memory"].sha256,
        assessment.assessment_id,
        arguments["policy"].policy_digest,
        "approved",
        assessment.assessed_at + timedelta(seconds=1),
        NOW + timedelta(seconds=10),
        "review-evidence",
        digest("review"),
    )


def denial(arguments, code, lineage=None, temporal=None):
    result = _plan_memory_promotion(**arguments)
    assert (result.code, result.lineage_code, result.temporal_code) == (code, lineage, temporal)
    assert result.proposal is None
    assert result.qualified_for_runtime is False
    assert len(result.fingerprint) == 64
    return result


def malformed(arguments):
    with pytest.raises(ValueError, match="^memory_curation_input$") as error:
        _plan_memory_promotion(**arguments)
    assert error.value.__suppress_context__ or error.value.__context__ is None


def test_real_owners_promote_without_renewing_original_budget(arguments):
    old = arguments["binding"]
    assert old.job.original_deadline < NOW
    assert _validate_extraction_binding(
        old, expected_digest=old.input_fingerprint, schema_bytes=arguments["schema_bytes"]
    )
    result = _plan_memory_promotion(**arguments)
    assert result.code == "eligible" and result.lineage_code is result.temporal_code is None
    proposal = result.proposal
    assert proposal.original_memory == arguments["memory"]
    assert proposal.original_memory is not arguments["memory"]
    assert proposal.target_status == "eligible" and proposal.verification_status == "verified"
    assert proposal.verified_at == arguments["assessment"].assessed_at
    assert proposal.verified_at != NOW
    assert proposal.expected_recorded_from_seq == 5
    assert proposal.extraction_binding_digest == old.input_fingerprint
    assert proposal.current_closure_digest != old.closure_digest
    assert arguments["binding"] is old and old.job.model_calls_consumed == 1
    assert old.job.cost_consumed_microunits == 20 and old.job.cost_held_microunits == 10
    assert not proposal.qualified_for_runtime and not result.qualified_for_runtime


def test_unresolved_episode_can_only_propose_unverified(arguments):
    arguments["assessment"] = replace(arguments["assessment"], outcome="unresolved")
    result = _plan_memory_promotion(**arguments)
    assert result.code == "eligible"
    assert (
        result.proposal.verification_status == "unverified" and result.proposal.verified_at is None
    )
    arguments["policy"] = replace(arguments["policy"], claim_class="resolution")
    denial(arguments, "policy_mismatch")
    arguments["policy"] = replace(
        arguments["policy"], require_verified=True, allow_unverified=False
    )
    denial(arguments, "verification_required")
    arguments["assessment"] = replace(arguments["assessment"], outcome="supported")
    assert _plan_memory_promotion(**arguments).code == "eligible"


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("accepted_extraction_binding_digest", digest("wrong"), "binding_mismatch"),
        ("producer_principal_id", "foreign", "binding_mismatch"),
        ("curator_principal_id", "foreign", "binding_mismatch"),
        ("scope_binding", "foreign", "binding_mismatch"),
        ("audience", "foreign", "binding_mismatch"),
        ("authorization_epoch", 8, "binding_mismatch"),
        ("recovery_generation", "next", "binding_mismatch"),
        ("tenant_id", "foreign", "scope_mismatch"),
        ("application_project_id", "foreign", "scope_mismatch"),
        ("memory_id", "other", "head_changed"),
        ("expected_revision_id", "other", "head_changed"),
        ("expected_recorded_from_seq", 6, "head_changed"),
        ("memory_sha256", digest("other"), "head_changed"),
        ("permitted_scope_ids", ("other",), "scope_denied"),
        ("expected_lineage_id", "other", "lineage_mismatch"),
        ("complete", False, "snapshot_unavailable"),
        ("evaluated_at", NOW - timedelta(microseconds=1), "snapshot_unavailable"),
        ("current_authority", "denied", "authority_denied"),
        ("current_authority", "unavailable", "authority_unavailable"),
        ("expires_at", NOW, "expired"),
        ("freshness", "stale", "freshness_stale"),
        ("freshness", "unavailable", "freshness_unavailable"),
        ("conflicts", "unresolved", "conflict_unresolved"),
        ("conflicts", "unavailable", "conflict_unavailable"),
        ("current_cut_id", "other", "cut_mismatch"),
        ("current_cut_manifest_sha256", digest("other"), "cut_mismatch"),
    ],
)
def test_snapshot_exact_joins_and_ordered_denials(arguments, field, value, code):
    change_current(arguments, **{field: value})
    denial(arguments, code)


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"status": "eligible"}, "candidate_state"),
        ({"verification_status": "refuted"}, "candidate_state"),
        ({"scope_id": "other"}, "scope_denied"),
        ({"lineage_id": "other"}, "lineage_mismatch"),
        ({"external_evidence": [asdict(reference("not-an-input"))]}, "lineage_mismatch"),
        ({"evidence_revision_ids": ["missing-revision"]}, "lineage_mismatch"),
        ({"kind": "semantic"}, "policy_mismatch"),
        ({"policy_digest": digest("another-policy")}, "policy_mismatch"),
    ],
)
def test_original_candidate_semantics(arguments, changes, code):
    change_memory(arguments, **changes)
    denial(arguments, code)


def test_forged_binding_and_raw_byte_pins_do_not_pass(arguments):
    arguments["binding"] = replace(arguments["binding"], closure_digest=digest("forged"))
    denial(arguments, "binding_mismatch")
    arguments["memory"] = replace(arguments["memory"], sha256=digest("wrong"))
    denial(arguments, "binding_mismatch")


def test_existing_verified_flag_never_skips_independent_assessment(arguments):
    change_memory(arguments, verification_status="verified", verified_at="2026-01-01T01:00:00Z")
    arguments["assessment"] = replace(arguments["assessment"], outcome="unresolved")
    result = _plan_memory_promotion(**arguments)
    assert result.proposal.verification_status == "unverified"
    assert result.proposal.verified_at is None
    arguments["assessment"] = replace(arguments["assessment"], outcome="refuted")
    denial(arguments, "assessment_refuted")


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("assessor_principal_id", "producer", "assessment_mismatch"),
        ("memory_sha256", digest("other"), "assessment_mismatch"),
        ("claim_sha256", digest("other"), "assessment_mismatch"),
        ("extraction_binding_digest", digest("other"), "assessment_mismatch"),
        ("policy_digest", digest("other"), "assessment_mismatch"),
        ("assessed_at", START - timedelta(microseconds=1), "assessment_mismatch"),
        ("assessed_at", NOW + timedelta(microseconds=1), "assessment_expired"),
        ("expires_at", NOW, "assessment_expired"),
        ("outcome", "refuted", "assessment_refuted"),
    ],
)
def test_assessment_is_independent_bound_and_current(arguments, field, value, code):
    arguments["assessment"] = replace(arguments["assessment"], **{field: value})
    denial(arguments, code)


@pytest.mark.parametrize(
    "changes",
    [
        {"require_verified": False, "allow_unverified": False},
        {"require_verified": True, "allow_unverified": True},
        {"high_impact_ambiguous": True},
    ],
)
def test_conflicting_policy_never_falls_back(arguments, changes):
    arguments["policy"] = replace(arguments["policy"], **changes)
    denial(arguments, "policy_mismatch")


def test_required_review_is_a_single_explicit_path(arguments):
    arguments["policy"] = replace(
        arguments["policy"], require_designated_review=True, high_impact_ambiguous=True
    )
    denial(arguments, "review_required")
    arguments["review"] = approved_review(arguments)
    assert _plan_memory_promotion(**arguments).code == "eligible"
    arguments["policy"] = replace(
        arguments["policy"], require_designated_review=False, high_impact_ambiguous=False
    )
    denial(arguments, "review_mismatch")


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("reviewer_principal_id", "undesignated", "review_mismatch"),
        ("reviewer_principal_id", "producer", "review_mismatch"),
        ("reviewer_principal_id", "assessor", "review_mismatch"),
        ("memory_sha256", digest("other"), "review_mismatch"),
        ("assessment_id", "other", "review_mismatch"),
        ("policy_digest", digest("other"), "review_mismatch"),
        ("decision", "rejected", "review_denied"),
        ("decision", "unavailable", "review_unavailable"),
        ("reviewed_at", START, "review_expired"),
        ("reviewed_at", NOW + timedelta(microseconds=1), "review_expired"),
        ("expires_at", NOW, "review_expired"),
    ],
)
def test_review_identity_decision_and_time(arguments, field, value, code):
    arguments["policy"] = replace(arguments["policy"], require_designated_review=True)
    change_current(arguments, designated_reviewer_ids=("reviewer", "producer", "assessor"))
    arguments["review"] = replace(approved_review(arguments), **{field: value})
    denial(arguments, code)


def test_uncited_original_input_and_new_verifier_both_need_fresh_closure(arguments):
    for identity in ("uncited", "independent-verifier"):
        original = arguments["nodes"]
        arguments["nodes"] = tuple(
            replace(item, current_state="deleted") if item.ref.object_id == identity else item
            for item in original
        )
        denial(arguments, "lineage_denied", "dependency_deleted")
        arguments["nodes"] = original
    assert reference("independent-verifier") not in arguments["binding"].closure_refs


def test_conflict_resolution_adds_independent_current_evidence(arguments):
    resolution = reference("resolution")
    change_current(arguments, conflicts="resolved", conflict_resolution_refs=(resolution,))
    denial(arguments, "lineage_denied", "missing_node")
    arguments["nodes"] += (node(resolution),)
    assert _plan_memory_promotion(**arguments).code == "eligible"
    arguments["nodes"] = (*arguments["nodes"][:-1], node(resolution, current_state="denied"))
    denial(arguments, "lineage_denied", "dependency_denied")


def external(context, ref, **changes):
    request = canonical_json(
        {
            "scope_binding_id": context.scope_binding,
            "purpose": context.purpose,
            "output_audience_id": context.audience,
            "references": [asdict(ref)],
        }
    )
    decision = {
        "decision_id": "independent-owner-decision",
        "issuer_id": ref.issuer_id,
        "domain": ref.domain,
        "tenant_id": ref.tenant_id,
        "principal_id": context.principal,
        "scope_binding_id": context.scope_binding,
        "purpose": context.purpose,
        "output_audience_id": context.audience,
        "request_digest": digest(request),
        "decided_at": "2026-01-03T00:00:00Z",
        "authorization_epoch": ref.authorization_epoch,
        "recovery_generation": ref.recovery_generation,
        "outcome": "authorized",
        "dependency_closure_digest": digest("foreign-closure"),
        "reusable": False,
        "application_project_id": ref.application_project_id,
    }
    return ExternalCheck(context.request_id, request, canonical_json(decision | changes))


def test_foreign_verifier_keeps_separate_owner_counters_and_current_request(arguments):
    foreign = reference(
        "foreign",
        domain="knowledge",
        issuer_id="knowledge-owner",
        authorization_epoch=93,
        recovery_generation="knowledge-generation",
    )
    arguments["assessment"] = replace(arguments["assessment"], evidence_refs=(foreign,))
    denial(arguments, "lineage_denied", "external_check_missing")
    arguments["external_checks"] = (external(arguments["context"], foreign),)
    assert _plan_memory_promotion(**arguments).code == "eligible"
    arguments["external_checks"] = (external(arguments["context"], foreign, outcome="denied"),)
    denial(arguments, "lineage_denied", "external_check_denied")


def test_citation_revision_is_not_an_ambiguous_issuer_selector(arguments, schema_bytes):
    first = reference("first", revision_id="same-revision")
    second = reference("second", revision_id="same-revision")
    binding, old_nodes = admitted(schema_bytes, (first, second))
    arguments["binding"] = binding
    change_current(arguments, accepted_extraction_binding_digest=binding.input_fingerprint)
    arguments["assessment"] = replace(
        arguments["assessment"], extraction_binding_digest=binding.input_fingerprint
    )
    arguments["nodes"] = (*old_nodes, node(reference("independent-verifier")))
    change_memory(
        arguments, evidence_revision_ids=["same-revision"], external_evidence=[asdict(first)]
    )
    denial(arguments, "lineage_mismatch")


@pytest.mark.parametrize(
    "field,value",
    [
        ("scope", TemporalScope("tenant", "other")),
        ("domain", "knowledge"),
        ("recovery_generation", "foreign"),
    ],
)
def test_current_recorded_cut_domain_and_scope_are_explicit(arguments, field, value):
    arguments["cut_index"] = replace(arguments["cut_index"], **{field: value})
    denial(arguments, "cut_mismatch")


@pytest.mark.parametrize(
    "field,value",
    [
        ("authorization_epoch", 8),
        ("manifest_sha256", digest("wrong")),
        ("cut_id", "wrong"),
        ("observed_at", NOW + timedelta(microseconds=1)),
    ],
)
def test_current_cut_exact_pin_and_epoch(arguments, field, value):
    cut = replace(arguments["cut_index"].current_cut, **{field: value})
    arguments["cut_index"] = replace(arguments["cut_index"], current_cut=cut, cuts=(cut,))
    denial(arguments, "cut_mismatch")


def test_missing_current_pointer_is_not_inferred_from_index(arguments):
    arguments["cut_index"] = replace(arguments["cut_index"], current_cut=None)
    denial(arguments, "temporal_unavailable", temporal="unavailable")


@pytest.mark.parametrize(
    "changes,temporal",
    [
        ({"recorded_from_seq": 11}, "outside_cut"),
        ({"recorded_to_seq": 10}, "outside_cut"),
        (
            {
                "validity": {
                    "precision": "partial",
                    "valid_from": "2026-01-01T00:00:00Z",
                    "valid_to": None,
                }
            },
            "uncertain",
        ),
        ({"validity": {"precision": "unknown", "valid_from": None, "valid_to": None}}, "uncertain"),
        (
            {
                "validity": {
                    "precision": "exact",
                    "valid_from": "2026-01-01T01:00:00.000001Z",
                    "valid_to": None,
                }
            },
            "outside_valid",
        ),
        (
            {
                "validity": {
                    "precision": "exact",
                    "valid_from": "2026-01-01T00:00:00Z",
                    "valid_to": "2026-01-01T01:00:00Z",
                }
            },
            "outside_valid",
        ),
    ],
)
def test_existing_recorded_and_valid_intervals_are_half_open(arguments, changes, temporal):
    updated = change_memory(arguments, **changes)
    change_current(
        arguments, expected_recorded_from_seq=json.loads(updated.body)["recorded_from_seq"]
    )
    denial(arguments, "temporal_denied", temporal=temporal)


def test_current_cut_membership_does_not_allocate_a_future_sequence(arguments):
    arguments["policy"] = replace(arguments["policy"], applicability_at=START)
    result = _plan_memory_promotion(**arguments)
    assert result.proposal.expected_recorded_from_seq == 5
    assert json.loads(result.proposal.original_memory.body)["recorded_to_seq"] is None
    arguments["nodes"] = tuple(
        replace(item, current_state="deleted") for item in arguments["nodes"]
    )
    denial(arguments, "lineage_denied", "dependency_deleted")


@pytest.mark.parametrize(
    "start",
    [
        "2026-01-01T00:00:00.0000001Z",
        "0001-01-01T00:00:00+01:00",
        "9999-12-31T23:59:59-01:00",
    ],
)
def test_nonrepresentable_schema_valid_instants_are_unavailable_not_rounded(arguments, start):
    original = change_memory(
        arguments, validity={"precision": "exact", "valid_from": start, "valid_to": None}
    )
    result = denial(arguments, "temporal_unavailable")
    assert arguments["memory"].body == original.body
    change_current(arguments, current_authority="denied")
    denial(arguments, "authority_denied")
    change_current(arguments, current_authority="allowed")
    arguments["nodes"] = tuple(
        replace(item, current_state="deleted") for item in arguments["nodes"]
    )
    denial(arguments, "lineage_denied", "dependency_deleted")
    assert result.temporal_code is None


@pytest.mark.parametrize(
    "start",
    [
        "2026-01-01T00:00:00.000000000Z",
        "2026-01-01T01:00:00+01:00",
        "2025-12-31T19:00:00-05:00",
    ],
)
def test_lossless_offsets_and_trailing_fraction_zeroes_preserve_original_bytes(arguments, start):
    baseline = _plan_memory_promotion(**arguments)
    original = change_memory(
        arguments, validity={"precision": "exact", "valid_from": start, "valid_to": None}
    )
    result = _plan_memory_promotion(**arguments)
    assert result.code == "eligible" and result.proposal.original_memory == original
    assert result.fingerprint != baseline.fingerprint


@pytest.mark.parametrize(
    "changes",
    [
        {"recorded_from_seq": 1e30},
        {"recorded_to_seq": 1e30},
        {"policy_digest": digest("policy") + "\n"},
        {"unexpected": True},
    ],
)
def test_public_original_native_integer_digest_and_closed_shape(arguments, changes):
    change_memory(arguments, **changes)
    malformed(arguments)


@pytest.mark.parametrize(
    "kind", ["noncanonical", "duplicate", "wrong_definition", "wrong_type", "schema"]
)
def test_full_original_wire_and_schema_validation(arguments, kind):
    old = arguments["memory"]
    if kind == "noncanonical":
        raw = old.body + b"\n"
        arguments["memory"] = replace(old, body=raw, sha256=digest(raw))
    elif kind == "duplicate":
        raw = old.body[:-1] + b',"claim":"duplicate"}'
        arguments["memory"] = replace(old, body=raw, sha256=digest(raw))
    elif kind == "wrong_definition":
        arguments["memory"] = replace(old, definition="MemoryCandidateSubmission")
    elif kind == "wrong_type":
        arguments["memory"] = replace(old, body=bytearray(old.body))
    else:
        arguments["schema_bytes"] = arguments["schema_bytes"] + b" "
    malformed(arguments)


def test_all_new_wrapper_fields_validate_before_ordinary_denial(arguments):
    change_current(arguments, current_authority="denied")
    arguments["review"] = approved_review(arguments)  # Irrelevant authority branch still validates.
    for key in ("current", "policy", "assessment", "review"):
        original = arguments[key]
        for item in fields(original):
            arguments[key] = replace(original, **{item.name: object()})
            malformed(arguments)
        arguments[key] = original
    denial(arguments, "authority_denied")


def test_malformed_dependencies_and_nullable_branches_never_hide_behind_denial(arguments):
    change_current(arguments, current_authority="denied")
    original = arguments["cut_index"]
    arguments["cut_index"] = replace(original, complete_through="wrong")
    malformed(arguments)
    arguments["cut_index"] = original
    original_binding = arguments["binding"]
    arguments["binding"] = replace(
        original_binding, job=replace(original_binding.job, max_model_calls=True)
    )
    malformed(arguments)
    arguments["binding"] = original_binding
    unreachable = node(reference("unreachable"))
    object.__setattr__(unreachable, "current_state", "unknown")
    arguments["nodes"] += (unreachable,)
    malformed(arguments)


@pytest.mark.parametrize(
    "target",
    ["policy", "current", "assessment", "review", "binding", "memory", "context", "cut_index"],
)
def test_foreign_class_callbacks_remain_inert(arguments, target):
    class HostileMeta(type):
        def __eq__(cls, other):
            pytest.fail("foreign metaclass equality")

        def __hash__(cls):
            pytest.fail("foreign metaclass hashing")

    class Hostile(metaclass=HostileMeta):
        def __getattribute__(self, name):
            pytest.fail("foreign attribute read")

        def __bool__(self):
            pytest.fail("foreign truthiness")

    arguments[target] = Hostile()
    malformed(arguments)


@pytest.mark.parametrize(
    "key,field,value",
    [
        ("current", "snapshot_revision", True),
        ("current", "snapshot_revision", -1),
        ("current", "expected_recorded_from_seq", 0),
        ("current", "owner_evidence_ref", ""),
        ("current", "owner_evidence_ref", "\ud800"),
        ("current", "owner_evidence_sha256", digest("owner") + "\n"),
        ("policy", "applicability_at", NOW.replace(tzinfo=timezone(timedelta(hours=1)))),
        ("policy", "authority_expires_at", NOW.replace(fold=1)),
        ("assessment", "evidence_refs", ()),
        ("current", "permitted_scope_ids", ("team", "team")),
        ("current", "designated_reviewer_ids", ("reviewer",) * 101),
    ],
)
def test_strict_private_scalars_and_collection_bounds(arguments, key, field, value):
    arguments[key] = replace(arguments[key], **{field: value})
    malformed(arguments)


def test_duplicate_wrapper_refs_conflict_shapes_and_imported_conflicts(arguments):
    ref = arguments["assessment"].evidence_refs[0]
    for refs in ((ref, ref), (ref, replace(ref, content_digest=digest("conflict")))):
        arguments["assessment"] = replace(arguments["assessment"], evidence_refs=refs)
        malformed(arguments)
    arguments["assessment"] = replace(arguments["assessment"], evidence_refs=(ref,))
    change_current(arguments, conflicts="resolved")
    malformed(arguments)
    change_current(arguments, conflicts="none", conflict_resolution_refs=(ref,))
    malformed(arguments)
    change_current(arguments, conflict_resolution_refs=())
    arguments["nodes"] += (replace(arguments["nodes"][0], manifest_digest=digest("conflict")),)
    denial(arguments, "lineage_denied", "reference_conflict")


def test_inherited_graph_edge_budget_returns_ordinary_denial(arguments):
    refs = tuple(reference("edge-" + str(index)) for index in range(165))
    parents = tuple(reference("parent-" + str(index)) for index in range(100))
    arguments["nodes"] += tuple(node(ref, parents) for ref in refs)
    denial(arguments, "lineage_denied", "budget_exceeded")


@pytest.mark.parametrize("field", ["nodes", "external_checks"])
def test_container_cardinality_precedes_foreign_member_callbacks(arguments, field):
    arguments[field] = (object(),) * 4097
    malformed(arguments)


def test_aggregate_wire_budget_and_single_record_limits(arguments):
    old = arguments["memory"]
    arguments["memory"] = replace(old, body=b" " * (1024 * 1024 + 1))
    malformed(arguments)
    arguments["memory"] = old
    arguments["external_checks"] = (
        ExternalCheck("request", b" " * (1024 * 1024), b" " * (1024 * 1024)),
    ) * 8
    malformed(arguments)


def test_original_pins_and_owner_evidence_all_change_fingerprint(arguments):
    baseline = _plan_memory_promotion(**arguments).fingerprint
    for key, names in {
        "current": (
            "snapshot_id",
            "snapshot_revision",
            "extraction_output_evidence_ref",
            "extraction_output_evidence_sha256",
            "freshness_evidence_ref",
            "freshness_evidence_sha256",
            "conflict_evidence_ref",
            "conflict_evidence_sha256",
            "owner_evidence_ref",
            "owner_evidence_sha256",
        ),
        "policy": ("policy_evidence_ref", "policy_evidence_sha256"),
        "assessment": ("assessment_id", "evidence_ref", "evidence_sha256"),
    }.items():
        original = arguments[key]
        for name in names:
            value = getattr(original, name)
            replacement = (
                value + 1
                if type(value) is int
                else (digest("changed") if name.endswith("sha256") else value + "-changed")
            )
            arguments[key] = replace(original, **{name: replacement})
            result = _plan_memory_promotion(**arguments)
            assert result.code == "eligible" and result.fingerprint != baseline
        arguments[key] = original


def test_order_irrelevance_inherited_duplicates_and_original_wire_order(arguments):
    change_current(
        arguments, permitted_scope_ids=("z", "team"), designated_reviewer_ids=("z", "reviewer")
    )
    baseline = _plan_memory_promotion(**arguments)
    change_current(
        arguments, permitted_scope_ids=("team", "z"), designated_reviewer_ids=("reviewer", "z")
    )
    arguments["nodes"] = tuple(reversed(arguments["nodes"])) + (arguments["nodes"][0],)
    cut = arguments["cut_index"].current_cut
    arguments["cut_index"] = replace(arguments["cut_index"], cuts=(cut, cut))
    assert _plan_memory_promotion(**arguments) == baseline


def test_outputs_are_frozen_detached_and_cannot_upgrade_qualification(arguments):
    result = _plan_memory_promotion(**arguments)
    with pytest.raises(FrozenInstanceError):
        result.code = "other"
    for value in (result, result.proposal):
        with pytest.raises(ValueError):
            replace(value, qualified_for_runtime=True)
    original = arguments["memory"]
    old_bytes = result.proposal.original_memory.body
    object.__setattr__(original, "body", b"changed")
    try:
        assert result.proposal.original_memory.body == old_bytes
    finally:
        object.__setattr__(original, "body", old_bytes)


def test_programming_and_operational_errors_are_not_hidden(arguments, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("owner stopped")

    monkeypatch.setattr(curation, "_resolve_temporal", broken)
    with pytest.raises(RuntimeError, match="owner stopped"):
        _plan_memory_promotion(**arguments)


def test_unbounded_private_counter_fingerprints_do_not_change_process_limits(arguments):
    import sys

    before = sys.get_int_max_str_digits()
    change_current(arguments, snapshot_revision=10**5000)
    result = _plan_memory_promotion(**arguments)
    assert result.code == "eligible"
    assert sys.get_int_max_str_digits() == before


def test_ordered_denials_do_not_hide_later_malformed_originals(arguments):
    change_current(
        arguments, current_authority="denied", accepted_extraction_binding_digest=digest("wrong")
    )
    arguments["nodes"] = tuple(
        replace(item, current_state="deleted") for item in arguments["nodes"]
    )
    denial(arguments, "binding_mismatch")
    change_current(
        arguments, accepted_extraction_binding_digest=arguments["binding"].input_fingerprint
    )
    denial(arguments, "authority_denied")
    change_current(arguments, current_authority="allowed", freshness="stale")
    denial(arguments, "freshness_stale")
    change_current(arguments, freshness="fresh")
    denial(arguments, "lineage_denied", "dependency_deleted")
    original = change_memory(
        arguments,
        validity={
            "precision": "exact",
            "valid_from": "2026-01-01T00:00:00.0000001Z",
            "valid_to": None,
        },
    )
    denial(arguments, "lineage_denied", "dependency_deleted")
    arguments["cut_index"] = replace(arguments["cut_index"], cuts=(object(),))
    malformed(arguments)
    assert arguments["memory"].body == original.body


def oracle_projection(value):
    """Independent field-complete serializer; no production fingerprint helper."""
    if type(value) is dict:
        result = {name: oracle_projection(item) for name, item in value.items()}
        for name in (
            "parents",
            "closure_refs",
            "summaries",
            "evidence_refs",
            "conflict_resolution_refs",
        ):
            if name in result:
                encoded = {canonical_json(item) for item in result[name]}
                result[name] = [json.loads(item) for item in sorted(encoded)]
        for name in ("permitted_scope_ids", "designated_reviewer_ids"):
            if name in result:
                result[name] = sorted(result[name], key=lambda item: item.encode("utf-8"))
        if "cuts" in result:
            unique = {cut["cut_id"]: cut for cut in value["cuts"]}
            result["cuts"] = [
                oracle_projection(cut)
                for cut in sorted(
                    unique.values(),
                    key=lambda cut: (
                        cut["cut_id"].encode("utf-8"),
                        cut["publication_sequence"],
                        cut["observed_at"],
                    ),
                )
            ]
        return result
    if type(value) is tuple or type(value) is list:
        return [oracle_projection(item) for item in value]
    if type(value) is bytes:
        return {"sha256": digest(value), "length": str(len(value))}
    if type(value) is datetime:
        span = value - datetime(1970, 1, 1, tzinfo=UTC)
        return str(span.days * 86_400_000_000 + span.seconds * 1_000_000 + span.microseconds)
    if type(value) is int:
        return str(value)
    if value is None or type(value) is bool or type(value) is str:
        return value
    return oracle_projection(asdict(value))


def oracle_fingerprint(kind, value):
    return digest(canonical_json({"version": 1, "kind": kind, "value": value}))


def assert_literal_envelope(arguments, result):
    from ai_support.knowledge.lineage_closure import _validate_lineage_closure
    from ai_support.knowledge.temporal_evidence import (
        Interval,
        TemporalQuery,
        _classify_interval,
        _resolve_temporal,
    )

    memory = json.loads(arguments["memory"].body)
    roots = tuple(
        EvidenceRef(**ref) for ref in json.loads(arguments["binding"].manifest.body)["dependencies"]
    )
    roots += arguments["assessment"].evidence_refs + arguments["current"].conflict_resolution_refs
    closure = _validate_lineage_closure(
        roots,
        arguments["nodes"],
        arguments["external_checks"],
        arguments["context"],
        schema_bytes=arguments["schema_bytes"],
    )
    resolved = _resolve_temporal(
        TemporalQuery("state_at_time", valid_at=arguments["policy"].applicability_at),
        arguments["cut_index"],
        now=arguments["now"],
    )
    interval = Interval(
        memory["revision_id"],
        memory["recorded_from_seq"],
        memory["recorded_to_seq"],
        "exact",
        START,
        None,
    )
    interval_result = _classify_interval(interval, resolved)
    request = {
        name: oracle_projection(arguments[name])
        for name in (
            "memory",
            "binding",
            "current",
            "policy",
            "assessment",
            "review",
            "nodes",
            "external_checks",
            "context",
            "cut_index",
            "schema_bytes",
            "now",
        )
    }
    for name in ("nodes", "external_checks"):
        encoded = {canonical_json(item) for item in request[name]}
        request[name] = [json.loads(item) for item in sorted(encoded)]
    proposal_fingerprint = None
    if result.proposal is not None:
        current, policy, assessment = (
            arguments["current"],
            arguments["policy"],
            arguments["assessment"],
        )
        proposal_value = oracle_projection(
            {
                "tenant_id": current.tenant_id,
                "application_project_id": current.application_project_id,
                "memory_id": current.memory_id,
                "expected_revision_id": current.expected_revision_id,
                "expected_recorded_from_seq": current.expected_recorded_from_seq,
                "original_memory": asdict(arguments["memory"]),
                "target_status": "eligible",
                "verification_status": "verified"
                if assessment.outcome == "supported"
                else "unverified",
                "verified_at": assessment.assessed_at
                if assessment.outcome == "supported"
                else None,
                "policy_digest": policy.policy_digest,
                "lineage_id": current.expected_lineage_id,
                "extraction_binding_digest": arguments["binding"].input_fingerprint,
                "current_closure_digest": closure.digest,
                "applicability_at": policy.applicability_at,
                "current_cut_id": current.current_cut_id,
                "current_cut_manifest_sha256": current.current_cut_manifest_sha256,
                "authorization_epoch": current.authorization_epoch,
                "recovery_generation": current.recovery_generation,
                "snapshot_id": current.snapshot_id,
                "snapshot_revision": current.snapshot_revision,
                "qualified_for_runtime": False,
            }
        )
        proposal_fingerprint = oracle_fingerprint("memory-promotion-proposal-v1", proposal_value)
        assert result.proposal.fingerprint == proposal_fingerprint
    expected = oracle_fingerprint(
        "memory-curation-decision-v1",
        {
            "request": request,
            "accepted_binding_digest": arguments["current"].accepted_extraction_binding_digest,
            "closure": oracle_projection(closure),
            "resolved_temporal": oracle_projection(resolved),
            "interval_result": oracle_projection(interval_result),
            "code": result.code,
            "lineage_code": result.lineage_code,
            "temporal_code": result.temporal_code,
            "proposal_fingerprint": proposal_fingerprint,
            "qualified_for_runtime": False,
        },
    )
    assert result.fingerprint == expected


def test_literal_fingerprint_envelopes_cover_every_new_wrapper_field(arguments):
    arguments["policy"] = replace(arguments["policy"], require_designated_review=True)
    arguments["review"] = approved_review(arguments)
    base = _plan_memory_promotion(**arguments)
    assert base.code == "eligible"
    assert_literal_envelope(arguments, base)
    enum_changes = {
        "kind": "semantic",
        "claim_class": "relationship",
        "outcome": "unresolved",
        "decision": "unavailable",
        "current_authority": "unavailable",
        "freshness": "unavailable",
        "conflicts": "unresolved",
    }
    for key in ("current", "policy", "assessment", "review"):
        original = arguments[key]
        for item in fields(original):
            value = getattr(original, item.name)
            if item.name in enum_changes:
                changed = enum_changes[item.name]
            elif type(value) is bool:
                changed = not value
            elif type(value) is int:
                changed = value + 1
            elif type(value) is datetime:
                changed = value + timedelta(microseconds=1)
            elif type(value) is tuple:
                if item.name.endswith("scope_ids") or item.name.endswith("reviewer_ids"):
                    changed = value + ("additional-id",)
                else:
                    changed = value + (reference("additional-ref"),)
                    if item.name == "conflict_resolution_refs":
                        # Same record shape requires a non-none conflict state.
                        arguments[key] = replace(original, conflicts="resolved")
            elif len(value) == 64 and all(character in "0123456789abcdef" for character in value):
                changed = digest("changed:" + item.name)
            else:
                changed = value + "-changed"
            arguments[key] = replace(arguments[key], **{item.name: changed})
            result = _plan_memory_promotion(**arguments)
            assert result.fingerprint != base.fingerprint, (key, item.name)
            assert_literal_envelope(arguments, result)
            arguments[key] = original


def test_later_well_formed_unreachable_observation_changes_complete_input_fingerprint(arguments):
    original = _plan_memory_promotion(**arguments)
    arguments["nodes"] += (node(reference("unrelated"), current_state="denied"),)
    changed = _plan_memory_promotion(**arguments)
    assert changed.code == "eligible"
    assert changed.proposal == original.proposal
    assert changed.fingerprint != original.fingerprint
    assert_literal_envelope(arguments, changed)
