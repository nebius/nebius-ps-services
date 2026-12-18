"""Memory history remains subject to present authorization and deletion."""

from dataclasses import asdict, replace
from datetime import timedelta

import pytest
from tests.unit.test_memory_admission import (
    NOW,
    access_record,
    digest,
    external,
    node,
    record,
    reference,
)
from tests.unit.test_memory_admission import schema_bytes as schema_bytes
from tests.unit.test_memory_recheck import decision

from ai_support.knowledge.lineage_closure import Context, Scope
from ai_support.knowledge.temporal_evidence import CutIndex, SealedCut, TemporalQuery
from ai_support.knowledge.temporal_evidence import Scope as TemporalScope
from ai_support.memory.recall import Curation, RevisionCandidate, _select_memory_revisions


def cut(name, seq, epoch=7):
    return SealedCut("memory", "tenant", name, seq, epoch, "generation", NOW, digest(name))


FIRST = cut("z-first", 4, epoch=3)
LAST = cut("a-last", 5)
HISTORY = TemporalQuery("as_known_then", NOW, FIRST.cut_id)
CURRENT = TemporalQuery("state_at_time", NOW)
START = "2025-12-15T00:00:00Z"


def revision(name, start=1, end=None, *, memory="one", valid=START, until=None, **fields):
    original = record(
        "Memory",
        {
            "memory_id": memory,
            "revision_id": name,
            "tenant_id": "tenant",
            "application_project_id": "project",
            "kind": "episodic",
            "status": "eligible",
            "claim": "Observation " + name,
            "scope_id": "team",
            "lineage_id": "lineage-" + name,
            "evidence_revision_ids": ["source-revision"],
            "verified_at": None,
            "policy_digest": digest("policy"),
            "validity": {"precision": "exact", "valid_from": valid, "valid_to": until},
            "verification_status": "unverified",
            "recorded_from_seq": start,
            "recorded_to_seq": end,
            "domain": "memory",
            "external_evidence": [],
        }
        | fields,
    )
    root = reference(
        memory,
        revision_id=name,
        content_digest=original.sha256,
        authorization_dependency_id="lineage-" + name,
        recorded_from_seq=start,
    )
    curator = Curation(root, "ordinary", ())
    return RevisionCandidate(original, root, NOW + timedelta(seconds=2), LAST, curator, None)


def arguments(schema_bytes, *items, query=CURRENT):
    access = access_record(
        principal_id="reader", server_id="support-memory-read", capabilities=["memory:read"]
    )
    source = reference()
    return dict(
        candidates=items,
        query=query,
        index=CutIndex(
            TemporalScope("tenant", "project"), "memory", "generation", LAST, (FIRST, LAST), NOW
        ),
        access=access,
        expected_access_digest=access.sha256,
        context=Context(
            Scope("tenant", "project"),
            "memory",
            "reader",
            "scope-binding",
            "search_memory",
            "urn:memory:audience",
            "generation",
            7,
            "new-request",
        ),
        nodes=tuple(node(item.root, (source,)) for item in items) + (node(source),),
        external_checks=(),
        supporting_cuts=(),
        schema_bytes=schema_bytes,
        request_started_at=NOW - timedelta(microseconds=1),
        now=NOW,
    )


def selected(**inputs):
    result = _select_memory_revisions(**inputs)
    assert not result.qualified_for_runtime
    assert "Observation" not in repr(result)
    return tuple((item.object_id, item.revision_id) for item in result.refs)


def test_late_correction_preserves_the_prior_answer_even_with_equal_observation_times(schema_bytes):
    prior = revision("z-prior", end=5)
    corrected = revision("a-later", start=5)
    inputs = arguments(schema_bytes, corrected, prior)
    assert selected(**inputs) == (("one", "a-later"),)
    inputs["query"] = HISTORY
    assert selected(**inputs) == (("one", "z-prior"),)
    inputs["query"] = TemporalQuery("as_known_then", NOW, known_at=NOW)
    assert selected(**inputs) == (("one", "a-later"),)


def test_keep_conflicting_occurrences_without_ranking_by_id_or_arrival(schema_bytes):
    left = revision("z", memory="left")
    right = revision("a", memory="right")
    inputs = arguments(schema_bytes, left, right)
    expected = (("left", "z"), ("right", "a"))
    assert selected(**inputs) == expected
    inputs["candidates"] = (right, left)
    assert selected(**inputs) == expected


def test_selected_cut_records_conservative_checkpoint_and_gap_without_authority(schema_bytes):
    prior = replace(FIRST, observed_at=NOW - timedelta(seconds=1))
    query = TemporalQuery("as_known_then", NOW, known_at=NOW - timedelta(microseconds=999999))
    inputs = arguments(schema_bytes, revision("r"), query=query)
    inputs["index"] = replace(inputs["index"], cuts=(prior, LAST))
    result = _select_memory_revisions(**inputs)
    assert result.temporal.cut == prior and result.temporal.cut is not prior
    assert result.temporal.gap_ms == 1
    assert result.temporal.resolution == "conservative_checkpoint"
    assert result.refs == (inputs["candidates"][0].root,)
    assert result.refs[0] is not inputs["candidates"][0].root
    assert not result.temporal.qualified_for_runtime
    inputs["expected_access_digest"] = digest("wrong")
    denied = _select_memory_revisions(**inputs)
    assert denied.temporal is None and not denied.refs


def test_no_fallback_after_an_unavailable_historical_cut(schema_bytes):
    inputs = arguments(schema_bytes, revision("r"), query=replace(HISTORY, known_cut_id="missing"))
    failed = _select_memory_revisions(**inputs)
    assert failed.code == "unavailable" and not failed.refs
    assert failed.temporal.cut is None and failed.temporal.resolution == "unavailable"


@pytest.mark.parametrize("query", [CURRENT, HISTORY])
@pytest.mark.parametrize("state", ["denied", "deleted", "unavailable"])
def test_revoked_uncited_grandparent_blocks_only_the_affected_occurrence(
    schema_bytes, query, state
):
    bad = revision("bad")
    good = revision("good", memory="two")
    inputs = arguments(schema_bytes, bad, good, query=query)
    private = reference("private")
    via = reference("via")
    inputs["nodes"] = (
        node(bad.root, (reference(), via)),
        node(via, (private,)),
        node(private, current_state=state),
        *inputs["nodes"][1:],
    )
    assert selected(**inputs) == (("two", "good"),)


@pytest.mark.parametrize(
    "change",
    [
        {"scope_ids": ["other"]},
        {"audience": "urn:other"},
        {"server_id": "support-memory-submit", "capabilities": ["memory:submit"]},
        {"application_project_id": "another"},
        {"tenant_id": "another"},
        {"principal_id": "another"},
        {"authorization_epoch": 3},
        {"expires_at": "2026-01-01T00:00:00Z"},
    ],
)
def test_new_access_record_must_belong_to_the_current_reader(schema_bytes, change):
    inputs = arguments(schema_bytes, revision("prior"), query=HISTORY)
    access = access_record(
        **(
            {
                "principal_id": "reader",
                "server_id": "support-memory-read",
                "capabilities": ["memory:read"],
            }
            | change
        )
    )
    inputs.update(access=access, expected_access_digest=access.sha256)
    assert selected(**inputs) == ()


def test_historical_visibility_never_bypasses_freshness_or_protected_identity(schema_bytes):
    item = revision("prior")
    inputs = arguments(schema_bytes, item, query=HISTORY)
    assert selected(**(inputs | {"expected_access_digest": digest("other")})) == ()
    assert selected(**(inputs | {"candidates": (replace(item, fresh_until=NOW),)})) == ()
    assert selected(**(inputs | {"nodes": ()})) == ()
    assert (
        selected(**(inputs | {"context": replace(inputs["context"], purpose="memory_extract")}))
        == ()
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"status": "candidate"},
        {"status": "deleted"},
        {"status": "quarantined"},
        {"status": "expired"},
        {"status": "superseded"},
        {"application_project_id": "other"},
        {"scope_id": "private"},
        {"evidence_revision_ids": ["unbound"]},
        {"start": 6},
        {"end": 5},
        {"valid": "2026-01-01T00:00:00.000000001Z"},
        {"until": "2026-01-01T00:00:00Z"},
        {"validity": {"precision": "unknown", "valid_from": None, "valid_to": None}},
    ],
)
def test_current_temporal_and_identity_exclusions(schema_bytes, fields):
    assert selected(**arguments(schema_bytes, revision("r", **fields))) == ()


def test_half_open_validity_at_full_fractional_precision(schema_bytes):
    item = revision("r", valid="2026-01-01T01:00:00+01:00", until="2026-01-01T00:00:00.000000001Z")
    assert selected(**arguments(schema_bytes, item)) == (("one", "r"),)


def test_contradictory_freshness_cannot_be_resolved_by_candidate_order(schema_bytes):
    item = revision("prior")
    stale = replace(item, fresh_until=NOW)
    good = revision("good", memory="two")
    inputs = arguments(schema_bytes, item, good)
    for pair in [(item, stale), (stale, item)]:
        inputs["candidates"] = (*pair, good)
        assert selected(**inputs) == (("two", "good"),)
    inputs["candidates"] = (item, item)
    assert selected(**inputs) == (("one", "prior"),)


def test_an_old_selection_cannot_follow_the_current_pointer(schema_bytes):
    inputs = arguments(schema_bytes, revision("r"))
    newer = cut("next", 6)
    inputs["index"] = replace(inputs["index"], current_cut=newer)
    assert selected(**inputs) == ()
    inputs["query"] = HISTORY
    assert selected(**inputs) == ()


@pytest.mark.parametrize(
    "case", ["no_current", "missing_cut", "other_generation", "wrong_project", "unsealed"]
)
def test_missing_current_head_or_mismatched_temporal_scope_refuses_history(schema_bytes, case):
    inputs = arguments(schema_bytes, revision("r"), query=HISTORY)
    if case == "no_current":
        inputs["index"] = replace(inputs["index"], current_cut=None)
    elif case == "missing_cut":
        inputs["query"] = replace(HISTORY, known_cut_id="absent")
    elif case == "other_generation":
        inputs["context"] = replace(inputs["context"], recovery_generation="new")
    elif case == "wrong_project":
        inputs["index"] = replace(inputs["index"], scope=TemporalScope("tenant", "other"))
    else:
        inputs["query"] = TemporalQuery("as_known_then", NOW, known_at=NOW)
        inputs["index"] = replace(inputs["index"], complete_through=None)
    assert selected(**inputs) == ()


def test_future_parent_cannot_enter_old_cut(schema_bytes):
    inputs = arguments(schema_bytes, revision("r"), query=HISTORY)
    later = reference(recorded_from_seq=5)
    inputs["nodes"] = (node(inputs["candidates"][0].root, (later,)), node(later))
    assert selected(**inputs) == ()


def test_original_bytes_are_required_even_for_a_correctly_scoped_identity(schema_bytes):
    item = revision("r")
    inputs = arguments(schema_bytes, item)
    inputs["candidates"] = (replace(item, record=replace(item.record, sha256=digest("wrong"))),)
    assert selected(**inputs) == ()
    inputs["candidates"] = (replace(item, record=revision("r", claim="Changed claim").record),)
    assert selected(**inputs) == ()


@pytest.mark.parametrize(
    "changes",
    [
        {"start": 3, "end": 3},
        {"valid": START, "until": START},
        {"valid": "2026-01-01T00:00:00.000000002Z", "until": "2026-01-01T00:00:00.000000001Z"},
        {"recorded_from_seq": True},
    ],
)
def test_malformed_memory_intervals_are_rejected(schema_bytes, changes):
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        selected(**arguments(schema_bytes, revision("r", **changes)))


def test_untrusted_candidate_count_refused_before_member_access(schema_bytes):
    inputs = arguments(schema_bytes)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        selected(**(inputs | {"candidates": (object(),) * 101}))


def test_cannot_conflate_current_authorization_and_a_foreign_supporting_cut(schema_bytes):
    inputs = arguments(schema_bytes, revision("r"))
    foreign = reference("foreign", domain="knowledge", issuer_id="knowledge-owner")
    inputs["nodes"] = (
        node(inputs["candidates"][0].root, (reference(), foreign)),
        node(reference()),
    )
    inputs["external_checks"] = (external(inputs["context"], foreign),)
    assert selected(**inputs) == ()


def supported(schema_bytes, **cut_fields):
    from ai_support.memory.recall import SupportingCut

    ref = reference(
        "outside",
        domain="application",
        issuer_id="action-owner",
        recorded_from_seq=402,
        authorization_epoch=99,
        recovery_generation="app-generation",
    )
    item = revision("r", external_evidence=[asdict(ref)])
    inputs = arguments(schema_bytes, item, query=HISTORY)
    inputs["nodes"] = (node(item.root, (reference(), ref)), node(reference()))
    inputs["external_checks"] = (external(inputs["context"], ref),)
    raw = record(
        "DomainPublicationCut",
        {
            "domain": "application",
            "tenant_id": "tenant",
            "cut_id": "app-cut",
            "publication_seq": 402,
            "authorization_epoch": 99,
            "recovery_generation": "app-generation",
        }
        | cut_fields,
    )
    inputs["supporting_cuts"] = (
        SupportingCut(
            raw, raw.sha256, FIRST, NOW, inputs["context"], inputs["access"].sha256, (ref,)
        ),
    )
    return inputs


def test_supporting_owner_has_separate_sequence_and_authority_space(schema_bytes):
    inputs = supported(schema_bytes)
    assert selected(**inputs) == (("one", "r"),)
    inputs["query"] = CURRENT
    assert selected(**inputs) == ()


@pytest.mark.parametrize(
    "changes",
    [
        {"tenant_id": "foreign"},
        {"domain": "knowledge"},
        {"publication_seq": 401},
        {"recovery_generation": "another"},
        {"authorization_epoch": 7},
    ],
)
def test_wrong_or_earlier_supporting_cut_cannot_certify_a_dependency(schema_bytes, changes):
    assert selected(**supported(schema_bytes, **changes)) == ()


@pytest.mark.parametrize(
    "changes",
    [
        {"valid_at": NOW - timedelta(microseconds=1)},
        {"memory_cut": LAST},
        {"access_digest": digest("different")},
        {"expected_digest": digest("different")},
        {"eligible_refs": ()},
        {"eligible_refs": (reference("another", domain="application"),)},
    ],
)
def test_support_must_cover_this_query_and_exact_reference(schema_bytes, changes):
    inputs = supported(schema_bytes)
    (support,) = inputs["supporting_cuts"]
    inputs["supporting_cuts"] = (replace(support, **changes),)
    assert selected(**inputs) == ()


def test_multiple_domain_heads_never_get_a_last_writer_winner(schema_bytes):
    inputs = supported(schema_bytes)
    (alt,) = supported(schema_bytes, cut_id="changed")["supporting_cuts"]
    inputs["supporting_cuts"] += (alt,)
    assert selected(**inputs) == ()


def test_supporting_cut_never_overrides_current_denial(schema_bytes):
    inputs = supported(schema_bytes)
    (support,) = inputs["supporting_cuts"]
    inputs["external_checks"] = (external(inputs["context"], support.eligible_refs[0], "denied"),)
    assert selected(**inputs) == ()
    inputs["external_checks"] = ()
    assert selected(**inputs) == ()


def test_independent_local_item_survives_missing_foreign_history(schema_bytes):
    inputs = supported(schema_bytes)
    other = revision("independent", memory="two")
    inputs["candidates"] += (other,)
    inputs["nodes"] += (node(other.root, (reference(),)),)
    inputs["supporting_cuts"] = ()
    assert selected(**inputs) == (("two", "independent"),)


@pytest.mark.parametrize("change", ["workspace", "reader", "audience", "access"])
def test_current_grant_does_not_make_old_workspace_membership_portable(schema_bytes, change):
    inputs = supported(schema_bytes)
    (support,) = inputs["supporting_cuts"]
    context = inputs["context"]
    if change == "workspace":
        context = replace(context, scope_binding="another-workspace")
    elif change == "reader":
        context = replace(context, principal="different-reader")
    elif change == "audience":
        context = replace(context, audience="urn:another:audience")
    access = access_record(
        principal_id=context.principal,
        audience=context.audience,
        server_id="support-memory-read",
        capabilities=["memory:read"],
        **({"expires_at": "2026-01-01T00:01:11Z"} if change == "access" else {}),
    )
    inputs.update(
        context=context,
        access=access,
        expected_access_digest=access.sha256,
        external_checks=(external(context, support.eligible_refs[0]),),
    )
    assert selected(**inputs) == ()
    inputs["supporting_cuts"] = (replace(support, context=context, access_digest=access.sha256),)
    assert selected(**inputs) == (("one", "r"),)


def test_revoked_workspace_parent_blocks_a_local_summary_at_a_historical_cut(schema_bytes):
    inputs = supported(schema_bytes)
    (support,) = inputs["supporting_cuts"]
    (root,) = inputs["candidates"]
    summary = revision(
        "summary", memory="summary", external_evidence=[asdict(support.eligible_refs[0])]
    )
    inputs["nodes"] += (node(summary.root, (root.root,)),)
    inputs["candidates"] += (summary,)
    assert set(selected(**inputs)) == {("one", "r"), ("summary", "summary")}
    inputs["external_checks"] = (external(inputs["context"], support.eligible_refs[0], "denied"),)
    assert selected(**inputs) == ()


@pytest.mark.parametrize(
    "change",
    [
        {"request_id": "earlier"},
        {"authorization_epoch": 6},
        {"recovery_generation": "prior"},
        {"purpose": "other"},
        {"scope": Scope("tenant", "other")},
    ],
)
def test_stale_support_context_is_never_adopted_after_recovery(schema_bytes, change):
    inputs = supported(schema_bytes)
    (support,) = inputs["supporting_cuts"]
    inputs["supporting_cuts"] = (replace(support, context=replace(support.context, **change)),)
    assert selected(**inputs) == ()


@pytest.mark.parametrize("change", [{"access_digest": "unbound"}, {"context": None}])
def test_unusable_historical_membership_is_not_a_grant(schema_bytes, change):
    inputs = supported(schema_bytes)
    (support,) = inputs["supporting_cuts"]
    inputs["supporting_cuts"] = (replace(support, **change),)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        selected(**inputs)


@pytest.mark.parametrize(
    "timestamp", ["2025-12-31T23:59:59.999998999Z", "2026-01-01T00:00:00.000000001Z"]
)
def test_stale_or_future_grant_does_not_restore_a_deleted_workspace_path(schema_bytes, timestamp):
    inputs = supported(schema_bytes)
    (check,) = inputs["external_checks"]
    inputs["external_checks"] = (decision(check, decided_at=timestamp),)
    independent = revision("independent", memory="other")
    inputs["candidates"] += (independent,)
    inputs["nodes"] += (node(independent.root, (reference(),)),)
    assert selected(**inputs) == (("other", "independent"),)


def test_access_revoked_after_parent_selection_cannot_be_recovered_by_a_saved_grant(schema_bytes):
    inputs = supported(schema_bytes)
    (check,) = inputs["external_checks"]
    inputs["external_checks"] = (check, check)
    assert selected(**inputs) == (("one", "r"),)
    inputs["external_checks"] += (decision(check, decision_id="revoked", outcome="denied"),)
    assert selected(**inputs) == ()


@pytest.mark.parametrize("instant", ["2025-12-31T23:59:59.999999Z", "2026-01-01T00:00:00Z"])
def test_decision_at_either_request_boundary_is_current(schema_bytes, instant):
    inputs = supported(schema_bytes)
    (check,) = inputs["external_checks"]
    inputs["external_checks"] = (decision(check, decided_at=instant),)
    assert selected(**inputs) == (("one", "r"),)


def test_reversed_read_clock_rejects_even_local_inputs(schema_bytes):
    inputs = arguments(schema_bytes, revision("r"))
    inputs["request_started_at"] = NOW + timedelta(microseconds=1)
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        selected(**inputs)


def test_unrelated_check_does_not_affect_workspace_eligibility(schema_bytes):
    inputs = supported(schema_bytes)
    (support,) = inputs["supporting_cuts"]
    (ref,) = support.eligible_refs
    unused = replace(ref, object_id="unrelated", revision_id="other")
    inputs["external_checks"] += (external(inputs["context"], unused, "denied"),)
    assert selected(**inputs) == (("one", "r"),)


@pytest.mark.parametrize("repetitions", [1, 2, 100])
def test_repetition_cannot_verify_an_episode(schema_bytes, repetitions):
    item = revision("lesson", verification_status="verified", verified_at=START)
    inputs = arguments(schema_bytes, item)
    inputs["candidates"] = (item,) * repetitions
    assert selected(**inputs) == ()


def lesson(**fields):
    item = revision(
        "lesson",
        **({"verification_status": "verified", "verified_at": START} | fields),
    )
    return replace(item, curation=Curation(item.root, "reflection", (reference("proof"),)))


@pytest.mark.parametrize("status", ["unverified", "refuted"])
def test_generated_lesson_requires_verification_even_if_labeled_eligible(schema_bytes, status):
    item = lesson(verification_status=status, verified_at=None)
    item = replace(item, curation=replace(item.curation, verifier_evidence=()))
    ordinary = revision("episode", memory="other", verification_status=status)
    inputs = arguments(schema_bytes, item, ordinary)
    inputs["candidates"] = (item, ordinary, item)
    assert selected(**inputs) == (("other", "episode"),)


def curated(schema_bytes, item, proof):
    inputs = arguments(schema_bytes, item, query=HISTORY)
    inputs["nodes"] = (node(item.root, (reference(), proof)), node(reference()), node(proof))
    return inputs


def test_promotion_requires_the_exact_curator_and_proof_even_for_an_old_cut(schema_bytes):
    item = lesson()
    proof = reference("proof")
    inputs = curated(schema_bytes, item, proof)
    assert selected(**inputs) == (("one", "lesson"),)
    assert selected(**arguments(schema_bytes, item)) == ()
    other = lesson(claim="A different conclusion")
    assert selected(**curated(schema_bytes, replace(other, curation=item.curation), proof)) == ()
    assert (
        selected(**curated(schema_bytes, item, replace(proof, content_digest=digest("new")))) == ()
    )
    assert selected(**curated(schema_bytes, lesson(status="candidate"), proof)) == ()


@pytest.mark.parametrize("state", ["denied", "deleted", "unavailable"])
def test_replay_does_not_restore_revoked_verification(schema_bytes, state):
    item = lesson()
    inputs = curated(schema_bytes, item, reference("proof"))
    assert selected(**inputs) == (("one", "lesson"),)
    root, source, proof = inputs["nodes"]
    inputs["nodes"] = (root, source, replace(proof, current_state=state))
    assert selected(**inputs) == ()
    inputs["nodes"] = (root, replace(source, current_state=state), proof)
    assert selected(**inputs) == ()


def test_proof_must_be_independent_and_fully_covered(schema_bytes):
    item = lesson()
    proof = reference("proof")
    for ref in (
        replace(proof, object_id=item.root.object_id),
        replace(proof, content_digest=item.root.content_digest),
    ):
        candidate = replace(item, curation=replace(item.curation, verifier_evidence=(ref,)))
        assert selected(**curated(schema_bytes, candidate, ref)) == ()
    for refs in ((), (item.root,), (proof, reference("missing"))):
        candidate = replace(item, curation=replace(item.curation, verifier_evidence=refs))
        assert selected(**curated(schema_bytes, candidate, proof)) == ()


def test_conflicting_origin_cannot_disguise_a_reflection(schema_bytes):
    item = revision("ordinary")
    reflection = replace(item, curation=replace(item.curation, origin="reflection"))
    for pair in ((item, reflection), (reflection, item)):
        inputs = arguments(schema_bytes, item)
        inputs["candidates"] = pair
        assert selected(**inputs) == ()


@pytest.mark.parametrize("bad", [None, False, "reflection", "proof", "count"])
def test_untrusted_curation_shapes_fail_before_denial(schema_bytes, bad):
    item = lesson(status="deleted")
    curator = item.curation
    if bad == "reflection":
        curator = replace(curator, origin="model")
    elif bad == "proof":
        curator = replace(curator, verifier_evidence=(False,))
    elif bad == "count":
        curator = replace(curator, verifier_evidence=(reference(),) * 101)
    else:
        curator = bad
    inputs = arguments(schema_bytes, replace(item, curation=curator))
    with pytest.raises(ValueError, match="^memory_admission_input$"):
        selected(**inputs)


def test_verification_alone_cannot_replace_a_source_link(schema_bytes):
    item = lesson(evidence_revision_ids=[])
    assert selected(**curated(schema_bytes, item, reference("proof"))) == ()


def test_foreign_verifier_must_survive_current_denial_and_restore_checks(schema_bytes):
    inputs = supported(schema_bytes)
    (support,) = inputs["supporting_cuts"]
    (ref,) = support.eligible_refs
    item = lesson(external_evidence=[asdict(ref)])
    item = replace(item, curation=replace(item.curation, verifier_evidence=(ref,)))
    inputs["candidates"] = (item,)
    inputs["nodes"] = (node(item.root, (reference(), ref)), node(reference()))
    assert selected(**inputs) == (("one", "lesson"),)
    denied = external(inputs["context"], ref, "denied")
    assert selected(**(inputs | {"external_checks": (denied,)})) == ()
    assert selected(**(inputs | {"supporting_cuts": ()})) == ()
    assert (
        selected(
            **(inputs | {"context": replace(inputs["context"], recovery_generation="restored")})
        )
        == ()
    )
    inputs["candidates"] = (replace(item, fresh_until=NOW),)
    assert selected(**inputs) == ()


def test_different_ordinary_episode_may_be_verified_with_its_own_proof(schema_bytes):
    item = lesson()
    item = replace(item, curation=replace(item.curation, origin="ordinary"))
    inputs = curated(schema_bytes, item, reference("proof"))
    result = _select_memory_revisions(**inputs)
    assert result.refs == (item.root,)
    assert not (
        result.qualified_for_runtime or result.intention_refs or result.completed_effect_refs
    )
