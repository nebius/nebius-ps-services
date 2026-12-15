"""Pure fusion invariants; these tests do not qualify retrieval or authorization."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone
from itertools import permutations

import pytest

from ai_support.knowledge.retrieval_fusion import (
    BranchCoverage,
    Budget,
    EligibleCandidate,
    RankProfile,
    RenderedPrefix,
    RetrievalFusionError,
    Scope,
    _rank_candidates,
    _select_rendered_prefix,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 1, 1, 12, 0, 0, 123456, tzinfo=UTC)
CONTEXT = "a" * 64
TOKENIZER = "b" * 64


def profile(**changes):
    return replace(
        RankProfile(
            "rank-v1", "c" * 64, "hybrid-domain-aware-v4", (1, 1), (1, 1), ("s1", "s2", "s3")
        ),
        **changes,
    )


def budget(**changes):
    return replace(
        Budget(
            "assembly",
            "allocation",
            Scope("tenant", "project"),
            NOW,
            NOW + timedelta(seconds=3),
            0,
            admission_digest="3" * 64,
            allocation_digest="4" * 64,
            scope_digest="b" * 64,
            authorization_revision=2,
            tokenizer_digest=TOKENIZER,
        ),
        **changes,
    )


def candidate(identifier, *, lexical=None, dense=None, source="s1", parent=None, **changes):
    return replace(
        EligibleCandidate(
            identifier,
            "revision",
            source,
            parent or identifier,
            "d" * 64,
            lexical,
            dense,
            "e" * 64,
            CONTEXT,
            scope=Scope("tenant", "project"),
            admission_digest="3" * 64,
            scope_digest="b" * 64,
            authorization_revision=2,
            eligible_until=NOW + timedelta(seconds=3),
        ),
        **changes,
    )


def coverage(*, state="complete", reason="none", branch="lexical"):
    return tuple(
        BranchCoverage(
            name,
            name in {"lexical", "dense"},
            state if name == branch else "complete",
            reason if name == branch else "none",
        )
        for name in ("exact", "lexical", "dense", "graph")
    )


def rank(
    candidates=(),
    *,
    selected_profile=None,
    selected_budget=None,
    selected_coverage=None,
    explicit_ids=(),
    now=NOW,
):
    return _rank_candidates(
        profile() if selected_profile is None else selected_profile,
        candidates,
        coverage() if selected_coverage is None else selected_coverage,
        budget() if selected_budget is None else selected_budget,
        explicit_ids=explicit_ids,
        now=now,
        materialization_context_digest=CONTEXT,
    )


def prefixes(bundle, counts):
    return tuple(
        RenderedPrefix(
            bundle.ordered_ids[:length],
            f"{length + 1:064x}",
            TOKENIZER,
            count,
            bundle.context_digest,
        )
        for length, count in enumerate(counts)
    )


def select(bundle, counts, **kwargs):
    return _select_rendered_prefix(
        bundle,
        prefixes(bundle, counts),
        **(
            {
                "current_budget": bundle.budget,
                "current_materialization_context_digest": CONTEXT,
                "expected_tokenizer_digest": TOKENIZER,
                "now": NOW,
            }
            | kwargs
        ),
    )


def assert_denied(result, reason):
    assert result.code == "unavailable"
    assert result.ordered_ids == ()
    assert result.limitations == (reason,)
    assert result.qualified_for_runtime is False


def test_exact_rrf_and_utf8_ties_are_permutation_invariant():
    items = (
        candidate("z", lexical=1),
        candidate("a", dense=1),
        candidate("both", lexical=2, dense=2),
    )
    observed = [rank(tuple(order)) for order in permutations(items)]
    assert {result.ordered_ids for result in observed} == {("both", "a", "z")}
    assert len({result.context_digest for result in observed}) == 1
    huge = profile(rrf_constant=2**100)
    assert rank(
        (candidate("a", lexical=2), candidate("z", lexical=1)), selected_profile=huge
    ).ordered_ids == ("z", "a")


def test_unicode_ids_are_not_normalized_or_locale_sorted():
    result = rank((candidate("é", lexical=1), candidate("e\u0301", dense=1)))
    assert result.ordered_ids == ("e\u0301", "é")


def test_source_diversity_precedes_remaining_global_order():
    result = rank(
        (
            candidate("a", lexical=1),
            candidate("b", lexical=2),
            candidate("c", lexical=50, source="s2"),
        )
    )
    assert result.ordered_ids == ("a", "c", "b")


def test_explicit_request_order_wins_over_score_and_source_diversity():
    result = rank(
        (
            candidate("a", lexical=1),
            candidate("b", lexical=2),
            candidate("c", lexical=50, source="s2"),
        ),
        explicit_ids=("b", "a"),
        selected_profile=profile(max_evidence_units=2),
    )
    assert result.ordered_ids == ("b", "a")
    assert result.code == "partial"
    assert result.limitations == ("budget",)


@pytest.mark.parametrize("explicit", [("missing",), ("a", "b", "c")])
def test_missing_or_over_cap_explicit_ids_deny_without_partial_success(explicit):
    assert_denied(
        rank(
            (candidate("a", lexical=1), candidate("b", lexical=2), candidate("c", lexical=3)),
            explicit_ids=explicit,
            selected_profile=profile(max_evidence_units=2),
        ),
        "explicit_budget",
    )


def test_explicit_parent_limit_denies_and_normal_parent_limit_marks_partial():
    items = tuple(candidate(str(i), lexical=i + 1, parent="thread") for i in range(4))
    assert_denied(rank(items, explicit_ids=("0", "1", "2", "3")), "explicit_budget")
    result = rank(items)
    assert result.ordered_ids == ("0", "1", "2")
    assert result.code == "partial" and result.limitations == ("budget",)


def test_parent_scope_is_not_content_hash_permission_merging():
    items = (
        candidate("a", lexical=1, parent="same"),
        candidate("b", lexical=2, parent="same", source="s2"),
    )
    result = rank(items, selected_profile=profile(max_units_per_parent=1))
    assert result.ordered_ids == ("a", "b")
    assert result.code == "ranked"


def test_identical_duplicate_deduplicates_but_still_consumes_observation_work():
    item = candidate("a", lexical=1)
    single = rank((item,))
    duplicate = rank((item, item))
    assert duplicate.ordered_ids == single.ordered_ids == ("a",)
    assert duplicate.work_units == single.work_units + 1
    assert duplicate.context_digest != single.context_digest


@pytest.mark.parametrize(
    "change",
    [
        {"revision": "other"},
        {"lineage_digest": "f" * 64},
        {"content_digest": "f" * 64},
        {"lexical_rank": 2},
    ],
)
def test_conflicting_duplicate_denies_even_if_only_one_would_be_selected(change):
    item = candidate("a", lexical=1)
    assert_denied(rank((item, replace(item, **change))), "identity_conflict")


@pytest.mark.parametrize(
    "items",
    [
        (candidate("a", lexical=0),),
        (candidate("a", dense=-1),),
        (candidate("a", lexical=1), candidate("b", lexical=1)),
        (candidate("a", dense=2), candidate("b", dense=2)),
    ],
)
def test_nonpositive_and_duplicate_branch_ranks_deny(items):
    assert_denied(rank(items), "invalid_rank")


@pytest.mark.parametrize(
    "changes",
    [
        {"lexical_limit": 1},
        {"dense_limit": 1},
        {"max_candidates": 1},
    ],
)
def test_stricter_candidate_and_branch_caps_deny_without_ranking(changes):
    items = (candidate("a", lexical=1, dense=1), candidate("b", lexical=2, dense=2))
    assert_denied(rank(items, selected_profile=profile(**changes)), "budget")


def test_global_evidence_cap_yields_partial():
    items = tuple(candidate(str(i), lexical=i + 1) for i in range(13))
    result = rank(items)
    assert len(result.ordered_ids) == 12
    assert result.code == "partial" and result.limitations == ("budget",)


@pytest.mark.parametrize(
    "changes",
    [
        {"policy": "other"},
        {"dense_weight": (1, 2)},
        {"query_rewriting_enabled": True},
        {"reranking_enabled": True},
    ],
)
def test_unselected_profile_behaviors_deny(changes):
    assert_denied(
        rank((candidate("a", lexical=1),), selected_profile=profile(**changes)), "profile_mismatch"
    )


@pytest.mark.parametrize(
    "changes", [{"source_id": "outside"}, {"materialization_context_digest": "f" * 64}]
)
def test_candidate_must_match_allowed_source_and_exact_materialization_context(changes):
    assert_denied(rank((candidate("a", lexical=1, **changes),)), "scope_mismatch")


def test_only_complete_empty_required_coverage_is_no_match():
    assert rank().code == "no_match"
    partial = rank(selected_coverage=coverage(state="partial", reason="source_lag"))
    assert partial.code == "partial" and partial.ordered_ids == ()
    unavailable = rank(selected_coverage=coverage(state="unavailable", reason="source_unavailable"))
    assert_denied(unavailable, "source_unavailable")
    usable = rank(
        (candidate("a", dense=1),),
        selected_coverage=coverage(state="unavailable", reason="source_unavailable"),
    )
    assert usable.code == "partial" and usable.ordered_ids == ("a",)
    optional = tuple(
        replace(item, state="unavailable", reason="graph_unavailable")
        if item.branch == "graph"
        else item
        for item in coverage()
    )
    assert rank(selected_coverage=optional).code == "no_match"


def test_original_budget_is_unchanged_with_separate_stricter_token_cap():
    original = budget(max_tokens=2000, consumed_work_units=7, attempt_ordinal=2**80)
    result = rank(
        (candidate("a", lexical=1),),
        selected_budget=original,
        selected_profile=profile(context_token_limit=100),
    )
    assert result.budget is original
    assert result.effective_token_limit == 100
    assert result.work_units == 5  # One candidate plus all four branch observations.
    assert result.proposed_consumed_work_units == 12
    assert select(result, (10, 101)).outcome == "partial"
    assert original.max_tokens == 2000 and original.consumed_work_units == 7


def test_private_integer_encoding_preserves_values_beyond_float_and_decimal_string_limits():
    original = budget(attempt_ordinal=2**20000)
    result = rank((candidate("a", lexical=1),), selected_budget=original)
    assert result.budget.attempt_ordinal == 2**20000
    assert result.code == "ranked" and len(result.context_digest) == 64


def test_each_explicit_request_costs_one_unit_and_selection_starts_from_ranked_proposal():
    original = budget(consumed_work_units=10, max_work_units=30)
    result = rank(
        (candidate("a", lexical=1), candidate("b", lexical=2)),
        selected_budget=original,
        explicit_ids=("b",),
    )
    assert result.work_units == 7  # Two occurrences, four branches, one explicit ID.
    assert result.proposed_consumed_work_units == 17
    selected = select(result, (2, 10, 20))
    assert selected.work_units == 3
    assert selected.proposed_consumed_work_units == 20
    assert original.consumed_work_units == 10


def test_rank_budget_exhaustion_keeps_prior_consumption_and_returns_no_success():
    result = rank(
        (candidate("a", lexical=1),),
        selected_budget=budget(max_work_units=10, consumed_work_units=6),
    )
    assert_denied(result, "budget")
    assert result.work_units == 0 and result.proposed_consumed_work_units == 6


def test_prefix_budget_exhaustion_preserves_already_performed_fusion_consumption():
    result = rank((candidate("a", lexical=1),), selected_budget=budget(max_work_units=6))
    selected = select(result, (0, 10))
    assert selected.outcome == "unavailable" and selected.ids == ()
    assert selected.limitations == ("budget",)
    assert selected.work_units == 0 and selected.proposed_consumed_work_units == 5


def test_deadline_is_original_not_a_new_window_from_now():
    original = budget()
    assert_denied(rank(selected_budget=original, now=original.original_deadline), "deadline")
    assert_denied(rank(selected_budget=original, now=NOW - timedelta(microseconds=1)), "budget")
    assert_denied(
        rank(
            selected_budget=budget(original_deadline=NOW + timedelta(seconds=4)),
            now=NOW + timedelta(seconds=2),
        ),
        "budget",
    )
    assert_denied(
        rank(selected_budget=original, selected_profile=profile(deadline_ms=2000)), "budget"
    )
    result = rank((candidate("a", lexical=1),), selected_budget=original)
    selected = _select_rendered_prefix(
        result,
        prefixes(result, (0, 10)),
        current_budget=result.budget,
        current_materialization_context_digest=CONTEXT,
        expected_tokenizer_digest=TOKENIZER,
        now=original.original_deadline,
    )
    assert selected.outcome == "unavailable" and selected.limitations == ("deadline",)
    assert result.budget.original_deadline == original.original_deadline


def test_complete_rendered_prefixes_include_citations_and_need_not_be_additive():
    result = rank(
        (candidate("a", lexical=1), candidate("b", lexical=2)),
        selected_profile=profile(context_token_limit=100),
    )
    selected = select(result, (20, 80, 105))
    assert selected.ids == ("a",) and selected.token_count == 80
    assert selected.rendered_sha256 == f"{2:064x}"
    assert selected.outcome == "partial" and selected.limitations == ("budget",)
    # Whole-render tokenization is measured, not assumed monotonic or additive.
    longest = select(result, (20, 105, 99))
    assert longest.ids == ("a", "b") and longest.outcome == "ok"


def test_empty_metadata_prefix_can_itself_exceed_token_budget():
    result = rank(selected_profile=profile(context_token_limit=10))
    selected = select(result, (11,))
    assert selected.outcome == "partial" and selected.ids == ()
    assert selected.rendered_sha256 is None and selected.limitations == ("budget",)
    assert not selected.refill_allowed
    assert select(result, (10,)).outcome == "no_match"


@pytest.mark.parametrize("change", ["missing", "reordered", "context", "ids"])
def test_prefixes_must_be_exact_and_complete(change):
    result = rank((candidate("a", lexical=1), candidate("b", lexical=2)))
    measured = prefixes(result, (0, 10, 20))
    if change == "missing":
        measured = measured[:-1]
    elif change == "reordered":
        measured = tuple(reversed(measured))
    elif change == "context":
        measured = (*measured[:-1], replace(measured[-1], context_digest="f" * 64))
    else:
        measured = (*measured[:-1], replace(measured[-1], ids=("b", "a")))
    selected = _select_rendered_prefix(
        result,
        measured,
        current_budget=result.budget,
        current_materialization_context_digest=CONTEXT,
        expected_tokenizer_digest=TOKENIZER,
        now=NOW,
    )
    assert selected.outcome == "unavailable" and selected.ids == ()
    assert selected.limitations == ("prefix_mismatch",)


def test_every_prefix_uses_exact_admitted_tokenizer_even_if_prefix_would_not_fit():
    result = rank((candidate("a", lexical=1),))
    measured = prefixes(result, (0, 2000))
    measured = (measured[0], replace(measured[1], tokenizer_digest="f" * 64))
    selected = _select_rendered_prefix(
        result,
        measured,
        current_budget=result.budget,
        current_materialization_context_digest=CONTEXT,
        expected_tokenizer_digest=TOKENIZER,
        now=NOW,
    )
    assert selected.outcome == "unavailable" and selected.limitations == ("tokenizer_mismatch",)


def test_refill_is_only_advisory_once_with_remaining_original_allocation():
    incomplete = coverage(state="partial", reason="eligibility")
    fresh = rank(selected_coverage=incomplete, selected_budget=budget(attempt_ordinal=9))
    assert select(fresh, (10,)).refill_allowed
    spent = rank(selected_coverage=incomplete, selected_budget=budget(refill_used=True))
    assert not select(spent, (10,)).refill_allowed
    exhausted = rank(selected_coverage=incomplete, selected_budget=budget(max_work_units=5))
    assert not select(exhausted, (10,)).refill_allowed
    full = rank(selected_coverage=incomplete, selected_profile=profile(context_token_limit=10))
    assert not select(full, (10,)).refill_allowed
    assert fresh.budget.refill_used is False  # Caller must CAS settlement; no side effect here.


def test_context_binds_scope_allocation_inputs_profile_and_consumption():
    item = candidate("a", lexical=1)
    base = rank((item,))
    alternatives = [
        rank((replace(item, revision="next"),)),
        rank((item,), selected_budget=budget(scope=Scope("tenant", "other-project"))),
        rank((item,), selected_budget=budget(allocation_id="other")),
        rank((item,), selected_budget=budget(consumed_work_units=1)),
        rank((item,), selected_profile=profile(max_graph_seeds=19)),
        rank((item,), selected_profile=profile(context_token_limit=1499)),
        rank((item,), explicit_ids=("a",)),
    ]
    assert len({base.context_digest, *(item.context_digest for item in alternatives)}) == 8
    first = select(base, (0, 10))
    second = select(base, (0, 11))
    assert first.context_digest != second.context_digest
    assert (
        first.rendered_sha256 == second.rendered_sha256
    )  # Supplied renderer digest is unmodified.


@pytest.mark.parametrize(
    "build",
    [
        lambda: profile(rrf_constant=True),
        lambda: profile(lexical_weight=(1.0, 1)),
        lambda: profile(lexical_weight=(2, 2)),
        lambda: profile(allowed_sources=["s1"]),
        lambda: candidate("a", lexical=True),
        lambda: candidate("a", revision=""),
        lambda: candidate("\ud800", lexical=1),
        lambda: budget(consumed_work_units=True),
        lambda: budget(consumed_work_units=100001),
        lambda: budget(original_started_at=NOW.replace(tzinfo=None)),
        lambda: budget(original_started_at=NOW.astimezone(timezone(timedelta(hours=1)))),
    ],
)
def test_malformed_fields_have_only_fixed_sanitized_diagnostic(build):
    with pytest.raises(RetrievalFusionError, match="^retrieval_fusion_input$"):
        build()


@pytest.mark.parametrize(
    "field,maximum",
    [
        ("lexical_limit", 50),
        ("dense_limit", 50),
        ("max_candidates", 100),
        ("max_graph_seeds", 20),
        ("max_evidence_units", 12),
        ("max_units_per_parent", 3),
        ("max_graph_depth", 2),
        ("default_graph_depth", 1),
        ("max_neighbors_per_node", 25),
        ("max_visited_entities", 200),
        ("max_examined_assertions", 500),
        ("deadline_ms", 3000),
        ("context_token_limit", 3000),
    ],
)
def test_profile_cannot_widen_accepted_hard_bounds(field, maximum):
    with pytest.raises(RetrievalFusionError, match="^retrieval_fusion_input$"):
        profile(**{field: maximum + 1})
    with pytest.raises(RetrievalFusionError, match="^retrieval_fusion_input$"):
        profile(**{field: 0})


def test_result_values_reject_mutable_or_inconsistent_reconstruction():
    result = rank((candidate("a", lexical=1),))
    with pytest.raises(RetrievalFusionError, match="^retrieval_fusion_input$"):
        replace(result, ordered_ids=["a"])
    with pytest.raises(RetrievalFusionError, match="^retrieval_fusion_input$"):
        replace(result, proposed_consumed_work_units=0)
    selected = select(result, (0, 10))
    with pytest.raises(RetrievalFusionError, match="^retrieval_fusion_input$"):
        replace(selected, limitations=["budget"])


def test_all_supplied_fields_are_validated_before_ordinary_denial():
    with pytest.raises(RetrievalFusionError, match="^retrieval_fusion_input$"):
        rank((object(),), selected_profile=profile(policy="unselected"))
    result = rank((candidate("a", lexical=1),))
    with pytest.raises(RetrievalFusionError, match="^retrieval_fusion_input$"):
        _select_rendered_prefix(
            result,
            (object(),),
            current_budget=result.budget,
            current_materialization_context_digest=CONTEXT,
            expected_tokenizer_digest=TOKENIZER,
            now=NOW + timedelta(seconds=4),
        )


def test_inputs_and_outputs_are_immutable_and_reprs_reveal_no_identifiers():
    private = "private-unit-do-not-print"
    item = candidate(private, lexical=1)
    result = rank((item,))
    selected = select(result, (0, 10))
    for value in (item, result, result.budget, selected):
        assert not hasattr(value, "__dict__")
        assert private not in repr(value) and "tenant" not in repr(value)
    with pytest.raises(FrozenInstanceError):
        item.unit_id = "changed"
    with pytest.raises(FrozenInstanceError):
        result.budget.max_tokens = 3000
    assert selected.qualified_for_runtime is False
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"scope": Scope("other", "project")}, "scope_mismatch"),
        ({"scope": Scope("tenant", "other")}, "scope_mismatch"),
        ({"scope_digest": "9" * 64}, "scope_mismatch"),
        ({"authorization_revision": 1}, "eligibility"),
        ({"eligible_until": NOW}, "eligibility"),
    ],
)
def test_foreign_or_stale_inputs_never_receive_a_rank_even_as_explicit_evidence(change, reason):
    items = (candidate("public", lexical=1), candidate("private", dense=1, **change))
    assert_denied(rank(items, explicit_ids=("private",)), reason)


@pytest.mark.parametrize(
    "change",
    [
        {"admission_digest": "c" * 64},
        {"scope_digest": "c" * 64},
        {"tokenizer_digest": "c" * 64},
        {"allocation_digest": "c" * 64},
        {"authorization_revision": 3},
        {"refill_used": True},
        {"consumed_work_units": 15},
    ],
)
def test_changed_current_reservation_cannot_adopt_prior_rendered_prefix(change):
    ranked = rank((candidate("private", lexical=1),))
    decision = select(ranked, (0, 10), current_budget=budget(**change))
    assert decision.outcome == "unavailable" and decision.limitations == ("eligibility",)
    assert decision.ids == () and decision.rendered_sha256 is None
    assert not decision.refill_allowed


def test_original_context_and_earliest_eligibility_even_for_omitted_candidates():
    cutoff = NOW + timedelta(milliseconds=10)
    ranked = rank(
        (candidate("a", lexical=1), candidate("b", lexical=2, eligible_until=cutoff)),
        selected_profile=profile(max_evidence_units=1, max_units_per_parent=1),
    )
    assert ranked.ordered_ids == ("a",) and ranked.eligible_until == cutoff
    assert select(ranked, (0, 1)).outcome == "partial"
    for changes in ({"now": cutoff}, {"current_materialization_context_digest": "d" * 64}):
        selected = select(ranked, (0, 1), **changes)
        assert selected.outcome == "unavailable" and selected.limitations == ("eligibility",)
        assert selected.ids == () and not selected.refill_allowed


def test_clock_cannot_go_backwards_between_ranking_and_selection():
    ranked = rank((candidate("a", lexical=1),), now=NOW + timedelta(milliseconds=1))
    assert select(ranked, (0, 1)).outcome == "unavailable"


@pytest.mark.parametrize(
    "change",
    [
        {"scope": None},
        {"scope_digest": "unbound"},
        {"authorization_revision": True},
        {"eligible_until": NOW.replace(tzinfo=None)},
    ],
)
def test_malformed_eligibility_facts_fail_closed(change):
    with pytest.raises(RetrievalFusionError):
        candidate("private", **change)
