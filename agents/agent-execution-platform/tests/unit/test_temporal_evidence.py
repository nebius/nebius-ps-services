"""Pure temporal kernels: cut selection, precision and explicit path semantics."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, tzinfo
from itertools import permutations

import pytest

from ai_support.knowledge.temporal_evidence import (
    CutIndex,
    Interval,
    PathFact,
    Scope,
    SealedCut,
    TemporalPathPolicy,
    TemporalQuery,
    _check_temporal_path,
    _classify_interval,
    _resolve_temporal,
)

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 12, 12, tzinfo=UTC)
SCOPE = Scope("tenant", "project")
DIGEST = "a" * 64


def _cut(name="cut", sequence=10, observed=None, **changes):
    return replace(
        SealedCut(
            "knowledge",
            "tenant",
            name,
            sequence,
            2,
            "generation",
            observed or NOW - timedelta(seconds=1),
            DIGEST,
        ),
        **changes,
    )


def _index(*cuts, current=None, complete=NOW, **changes):
    return replace(CutIndex(SCOPE, "knowledge", "generation", current, cuts, complete), **changes)


def _resolved(valid_at=NOW):
    return _resolve_temporal(
        TemporalQuery("state_at_time", valid_at), _index(current=_cut()), now=NOW
    )


def _interval(**changes):
    return replace(
        Interval("revision", 1, None, "exact", NOW - timedelta(days=1), NOW + timedelta(days=1)),
        **changes,
    )


def _fact(role, **changes):
    return replace(PathFact(_interval(revision=role), DIGEST, role, None), **changes)


def _policy(semantics="contemporaneous", roles=("cause", "effect"), **changes):
    return replace(
        TemporalPathPolicy("change_impact_evidence", DIGEST, semantics, roles), **changes
    )


def _assert_unavailable(result, requested=None):
    assert result.resolution == "unavailable"
    assert result.cut is result.gap_ms is None
    assert result.requested_known_at == requested
    assert result.qualified_for_runtime is False


def test_current_and_state_at_time_use_explicit_current_pointer():
    current = _cut()
    older = _cut("older", 5, NOW - timedelta(days=1))
    index = _index(older, current=current, complete=None)
    live = _resolve_temporal(TemporalQuery("current"), index, now=NOW)
    assert live.valid_at == NOW
    assert live.cut == current
    assert live.resolution == "current_cut"
    assert live.scope == SCOPE
    assert live.domain == "knowledge"
    assert live.recovery_generation == "generation"
    assert live.requested_known_at is live.gap_ms is None
    historical_validity = NOW - timedelta(days=10)
    state = _resolve_temporal(TemporalQuery("state_at_time", historical_validity), index, now=NOW)
    assert state.valid_at == historical_validity
    assert state.cut == current
    assert state.resolution == "current_cut"
    assert state.qualified_for_runtime is False
    _assert_unavailable(_resolve_temporal(TemporalQuery("current"), _index(current), now=NOW))


def test_explicit_cut_does_not_require_wall_clock_completeness():
    older = _cut("older", 5, NOW - timedelta(days=1))
    current = _cut()
    result = _resolve_temporal(
        TemporalQuery("as_known_then", NOW, known_cut_id="older"),
        _index(older, current=current, complete=None),
        now=NOW,
    )
    assert result.cut == older
    assert result.resolution == "explicit_cut"
    assert result.requested_known_at is result.gap_ms is None
    missing = _resolve_temporal(
        TemporalQuery("as_known_then", NOW, known_cut_id="absent"),
        _index(older, current=current),
        now=NOW,
    )
    _assert_unavailable(missing)


@pytest.mark.parametrize("complete", [None, NOW - timedelta(microseconds=1)])
def test_known_at_requires_completeness_through_requested_instant(complete):
    query = TemporalQuery("as_known_then", NOW, known_at=NOW)
    result = _resolve_temporal(query, _index(_cut(), complete=complete), now=NOW)
    _assert_unavailable(result, NOW)


def test_known_at_uses_latest_prior_cut_and_preserves_query_basis():
    request = NOW - timedelta(seconds=2)
    older = _cut("older", 4, request - timedelta(microseconds=1001))
    newer = _cut("newer", 8, request + timedelta(microseconds=1))
    result = _resolve_temporal(
        TemporalQuery("as_known_then", NOW, known_at=request),
        _index(newer, older, complete=request),
        now=NOW,
    )
    assert result.cut == older
    assert result.valid_at == NOW
    assert result.requested_known_at == request
    assert result.resolution == "conservative_checkpoint"
    assert result.gap_ms == 2
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("microseconds,gap", [(0, 0), (1, 1), (999, 1), (1000, 1), (1001, 2)])
def test_coverage_gap_rounds_up_without_float_loss(microseconds, gap):
    cut = _cut(observed=NOW - timedelta(microseconds=microseconds))
    result = _resolve_temporal(
        TemporalQuery("as_known_then", NOW, known_at=NOW), _index(cut), now=NOW
    )
    assert result.gap_ms == gap


def test_gap_keeps_exact_arithmetic_over_entire_datetime_range():
    start = datetime.min.replace(tzinfo=UTC)
    end = datetime.max.replace(tzinfo=UTC)
    cut = _cut(observed=start)
    result = _resolve_temporal(
        TemporalQuery("as_known_then", end, known_at=end), _index(cut, complete=end), now=end
    )
    assert result.gap_ms == 315537897600000


def test_known_at_does_not_select_any_newer_cut():
    request = NOW - timedelta(seconds=2)
    result = _resolve_temporal(
        TemporalQuery("as_known_then", NOW, known_at=request), _index(_cut()), now=NOW
    )
    _assert_unavailable(result, request)


def test_ties_use_sequence_then_utf8_cut_id_independently_of_input_order():
    observed = NOW - timedelta(seconds=1)
    cuts = (_cut("z", 3, observed), _cut("a", 7, observed), _cut("é", 7, observed))
    for ordering in permutations(cuts):
        result = _resolve_temporal(
            TemporalQuery("as_known_then", NOW, known_at=NOW), _index(*ordering), now=NOW
        )
        assert result.cut == cuts[-1]


def test_identical_duplicates_are_safe_but_conflicting_ids_are_malformed():
    cut = _cut()
    result = _resolve_temporal(TemporalQuery("current"), _index(cut, cut, current=cut), now=NOW)
    assert result.cut == cut
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _resolve_temporal(
            TemporalQuery("current"),
            _index(cut, replace(cut, manifest_sha256="b" * 64), current=cut),
            now=NOW,
        )


def test_committed_observation_sequence_must_not_regress():
    older = _cut("older", 11, NOW - timedelta(seconds=2))
    newer = _cut("newer", 10, NOW - timedelta(seconds=1))
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _resolve_temporal(TemporalQuery("current"), _index(older, current=newer), now=NOW)


def test_current_pointer_behind_known_history_is_unavailable():
    older = _cut("older", 5, NOW - timedelta(days=1))
    _assert_unavailable(
        _resolve_temporal(TemporalQuery("current"), _index(_cut(), current=older), now=NOW)
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"domain": "memory"},
        {"tenant_id": "another-tenant"},
        {"recovery_generation": "another-generation"},
        {"observed_at": NOW + timedelta(microseconds=1)},
    ],
)
def test_foreign_or_future_cut_invalidates_whole_snapshot(changes):
    foreign = _cut("foreign", 10, **changes)
    result = _resolve_temporal(TemporalQuery("current"), _index(foreign, current=_cut()), now=NOW)
    _assert_unavailable(result)


def test_future_completeness_claim_is_not_usable():
    result = _resolve_temporal(
        TemporalQuery("current"),
        _index(current=_cut(), complete=NOW + timedelta(microseconds=1)),
        now=NOW,
    )
    _assert_unavailable(result)


@pytest.mark.parametrize(
    "query",
    [
        TemporalQuery("unknown"),
        TemporalQuery("current", NOW),
        TemporalQuery("current", known_at=NOW),
        TemporalQuery("current", known_cut_id="cut"),
        TemporalQuery("state_at_time"),
        TemporalQuery("state_at_time", NOW, known_cut_id="cut"),
        TemporalQuery("as_known_then", NOW),
        TemporalQuery("as_known_then", NOW, known_cut_id="cut", known_at=NOW),
        TemporalQuery("as_known_then", known_cut_id="cut"),
        TemporalQuery("as_known_then", NOW, known_cut_id=""),
    ],
)
def test_four_query_variants_are_closed(query):
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _resolve_temporal(query, _index(current=_cut()), now=NOW)


def test_snapshot_limit_counts_current_and_retains_no_partial_selection():
    cuts = tuple(_cut(str(number), number) for number in range(4096))
    result = _resolve_temporal(
        TemporalQuery("as_known_then", NOW, known_at=NOW), _index(*cuts), now=NOW
    )
    assert result.cut == cuts[-1]
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _resolve_temporal(
            TemporalQuery("current"), _index(*cuts, current=_cut("extra", 4096)), now=NOW
        )
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _resolve_temporal(TemporalQuery("current"), _index(*cuts, cuts[0]), now=NOW)


@pytest.mark.parametrize(
    "sequence,expected", [(4, "outside_cut"), (5, "exact"), (9, "exact"), (10, "outside_cut")]
)
def test_recorded_sequence_interval_is_half_open(sequence, expected):
    resolved = replace(_resolved(), cut=_cut(sequence=sequence))
    result = _classify_interval(_interval(recorded_from=5, recorded_to=10), resolved)
    assert result.code == expected
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "offset,expected",
    [(-1, "outside_valid"), (0, "exact"), (999, "exact"), (1000, "outside_valid")],
)
def test_valid_time_interval_is_half_open_at_microseconds(offset, expected):
    interval = _interval(valid_from=NOW, valid_to=NOW + timedelta(microseconds=1000))
    assert (
        _classify_interval(interval, _resolved(NOW + timedelta(microseconds=offset))).code
        == expected
    )


def test_open_ended_exact_interval_is_valid_without_freshness_claim():
    result = _classify_interval(_interval(valid_to=None), _resolved(NOW + timedelta(days=100)))
    assert result.code == "exact"
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "interval",
    [
        _interval(precision="unknown", valid_from=None, valid_to=None),
        _interval(precision="partial", valid_from=None),
        _interval(precision="partial", valid_to=None),
        _interval(precision="partial"),
    ],
)
def test_partial_or_unknown_precision_cannot_make_strict_match(interval):
    assert _classify_interval(interval, _resolved()).code == "uncertain"
    assert _classify_interval(replace(interval, recorded_to=10), _resolved()).code == "outside_cut"


def test_unavailable_or_mismatched_resolution_yields_no_interval_match():
    unavailable = _resolve_temporal(TemporalQuery("current"), _index(), now=NOW)
    assert _classify_interval(_interval(), unavailable).code == "unavailable"
    for change in (
        {"domain": "memory"},
        {"scope": Scope("foreign", "project")},
        {"recovery_generation": "foreign"},
    ):
        assert _classify_interval(_interval(), replace(_resolved(), **change)).code == "unavailable"


def test_contemporaneous_path_requires_every_fact_at_requested_instant():
    facts = (_fact("cause"), _fact("effect"))
    result = _check_temporal_path(facts, _resolved(), _policy())
    assert result.code == "compatible"
    assert result.qualified_for_runtime is False
    ended = replace(facts[1], interval=_interval(valid_to=NOW))
    assert _check_temporal_path((facts[0], ended), _resolved(), _policy()).code == "time_mismatch"


def test_path_requires_same_context_and_visibility_at_selected_cut():
    facts = (_fact("cause"), _fact("effect"))
    wrong_context = replace(facts[1], context_digest="b" * 64)
    assert (
        _check_temporal_path((facts[0], wrong_context), _resolved(), _policy()).code
        == "context_mismatch"
    )
    outside_cut = replace(facts[1], interval=_interval(recorded_to=10))
    assert (
        _check_temporal_path((facts[0], outside_cut), _resolved(), _policy()).code == "cut_mismatch"
    )


def test_event_order_is_role_based_and_allows_disjoint_validity_and_future_events():
    cause_at = NOW + timedelta(days=2)
    effect_at = NOW + timedelta(days=3)
    cause = _fact(
        "cause",
        event_at=cause_at,
        interval=_interval(valid_from=cause_at, valid_to=cause_at + timedelta(seconds=1)),
    )
    effect = _fact(
        "effect",
        event_at=effect_at,
        interval=_interval(valid_from=effect_at, valid_to=effect_at + timedelta(seconds=1)),
    )
    for facts in ((cause, effect), (effect, cause)):
        assert _check_temporal_path(facts, _resolved(), _policy("event_order")).code == "compatible"
    assert _check_temporal_path((cause, effect), _resolved(), _policy()).code == "time_mismatch"


def test_event_order_is_nondecreasing_but_never_reversed():
    cause = _fact("cause", event_at=NOW)
    effect = _fact("effect", event_at=NOW)
    policy = _policy("event_order")
    assert _check_temporal_path((cause, effect), _resolved(), policy).code == "compatible"
    earlier = replace(effect, event_at=NOW - timedelta(microseconds=1))
    assert (
        _check_temporal_path((cause, earlier), _resolved(), policy).code == "event_order_mismatch"
    )


def test_event_order_requires_each_explicit_event_inside_own_valid_interval():
    cause = _fact("cause", event_at=NOW)
    effect = _fact("effect", event_at=NOW + timedelta(days=1))
    policy = _policy("event_order")
    assert _check_temporal_path((cause, effect), _resolved(), policy).code == "time_mismatch"
    missing = replace(effect, event_at=None)
    assert (
        _check_temporal_path((cause, missing), _resolved(), policy).code == "event_order_mismatch"
    )


def test_lineage_does_not_require_simultaneous_validity():
    past = _interval(valid_from=NOW - timedelta(days=2), valid_to=NOW - timedelta(days=1))
    future = _interval(valid_from=NOW + timedelta(days=1), valid_to=None)
    facts = (_fact("cause", interval=past), _fact("effect", interval=future))
    assert _check_temporal_path(facts, _resolved(), _policy("lineage")).code == "compatible"
    assert _check_temporal_path(facts, _resolved(), _policy()).code == "time_mismatch"
    uncertain = replace(facts[1], interval=replace(future, precision="partial"))
    assert (
        _check_temporal_path((facts[0], uncertain), _resolved(), _policy("lineage")).code
        == "uncertain"
    )


@pytest.mark.parametrize("semantics", ["contemporaneous", "event_order", "lineage"])
def test_no_policy_semantics_can_turn_unknown_precision_into_compatibility(semantics):
    unknown = _interval(precision="unknown", valid_from=None, valid_to=None)
    facts = (_fact("cause", interval=unknown, event_at=NOW), _fact("effect", event_at=NOW))
    assert _check_temporal_path(facts, _resolved(), _policy(semantics)).code == "uncertain"


def test_policy_does_not_infer_semantics_from_template_name():
    facts = (_fact("cause"), _fact("effect", interval=_interval(valid_to=NOW)))
    policy = _policy(template_id="source_claim_lineage")
    assert _check_temporal_path(facts, _resolved(), policy).code == "time_mismatch"
    assert (
        _check_temporal_path(facts, _resolved(), replace(policy, semantics="lineage")).code
        == "compatible"
    )
    for change in ({"template_id": "invented"}, {"semantics": "inferred"}):
        assert (
            _check_temporal_path(facts, _resolved(), replace(policy, **change)).code
            == "unsupported_policy"
        )


@pytest.mark.parametrize("roles", [("cause",), ("cause", "other"), ("cause", "cause")])
def test_fact_roles_must_match_complete_policy_without_duplicates(roles):
    facts = tuple(_fact(role, event_at=NOW) for role in roles)
    assert (
        _check_temporal_path(facts, _resolved(), _policy("event_order")).code
        == "event_order_mismatch"
    )
    assert _check_temporal_path(facts, _resolved(), _policy("lineage")).code == "unsupported_policy"


def test_private_path_cap_accepts_300_and_rejects_301():
    roles = tuple(str(number) for number in range(300))
    facts = tuple(_fact(role) for role in roles)
    policy = _policy(roles=roles)
    assert _check_temporal_path(facts, _resolved(), policy).code == "compatible"
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _check_temporal_path((*facts, _fact("extra")), _resolved(), policy)
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _check_temporal_path(facts, _resolved(), replace(policy, ordered_roles=(*roles, "extra")))


@pytest.mark.parametrize(
    "changes",
    [
        {"recorded_from": True},
        {"recorded_from": 0},
        {"recorded_to": 1},
        {"recorded_to": False},
        {"valid_from": NOW, "valid_to": NOW},
        {"precision": "exact", "valid_from": None},
        {"precision": "unknown"},
        {"precision": "partial", "valid_from": None, "valid_to": None},
        {"revision": "\ud800"},
        {"revision": "x" * 513},
    ],
)
def test_invalid_interval_rejects_even_with_unavailable_resolution(changes):
    unavailable = _resolve_temporal(TemporalQuery("current"), _index(), now=NOW)
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _classify_interval(_interval(**changes), unavailable)


@pytest.mark.parametrize(
    "changes",
    [
        {"publication_sequence": True},
        {"authorization_epoch": False},
        {"authorization_epoch": -1},
        {"recovery_generation": 1},
        {"manifest_sha256": "A" * 64},
        {"cut_id": "x" * 513},
        {"tenant_id": "\ud800"},
        {"observed_at": NOW.replace(tzinfo=None)},
    ],
)
def test_invalid_cut_cannot_hide_behind_missing_current_pointer(changes):
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _resolve_temporal(TemporalQuery("current"), _index(_cut(**changes)), now=NOW)


def test_all_path_fields_validate_before_unavailable_or_unsupported_denial():
    unavailable = _resolve_temporal(TemporalQuery("current"), _index(), now=NOW)
    facts = (_fact("cause"), _fact("effect"))
    assert _check_temporal_path(facts, unavailable, _policy()).code == "unavailable"
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _check_temporal_path(facts, unavailable, _policy(policy_digest="invalid"))
    malformed = replace(facts[1], event_at=NOW.replace(tzinfo=None))
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _check_temporal_path((facts[0], malformed), _resolved(), _policy(semantics="unknown"))
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _check_temporal_path(facts, unavailable, _policy(roles=("cause", "cause")))


def test_strict_utc_does_not_call_timezone_adapters():
    class Adapter(tzinfo):
        def utcoffset(self, dt):
            pytest.fail("must not call an untrusted timezone adapter")

    for at in (NOW.replace(tzinfo=None), NOW.replace(fold=1), NOW.replace(tzinfo=Adapter())):
        with pytest.raises(ValueError, match="^temporal_evidence_input$"):
            _resolve_temporal(TemporalQuery("current"), _index(), now=at)


def test_mutable_collections_and_forged_runtime_qualification_reject():
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _resolve_temporal(TemporalQuery("current"), replace(_index(), cuts=[]), now=NOW)
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _check_temporal_path([_fact("cause")], _resolved(), _policy())
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _classify_interval(_interval(), replace(_resolved(), qualified_for_runtime=True))


def test_forged_resolutions_cannot_misstate_gap_or_resolution_kind():
    resolved = _resolve_temporal(
        TemporalQuery("as_known_then", NOW, known_at=NOW), _index(_cut()), now=NOW
    )
    for changes in (
        {"gap_ms": 0},
        {"gap_ms": True},
        {"cut": None},
        {"resolution": "conservative"},
        {"requested_known_at": None},
        {"resolution": "unavailable"},
        {"mode": "current"},
    ):
        with pytest.raises(ValueError, match="^temporal_evidence_input$"):
            _classify_interval(_interval(), replace(resolved, **changes))
    with pytest.raises(ValueError, match="^temporal_evidence_input$"):
        _classify_interval(_interval(), replace(_resolved(), resolution="explicit_cut"))


def test_inputs_are_immutable_and_diagnostics_do_not_echo_identifiers():
    identifier = "private-revision-value"
    interval = _interval(revision=identifier)
    resolved = _resolved()
    before = (interval, resolved)
    _classify_interval(interval, resolved)
    assert before == (interval, resolved)
    with pytest.raises(FrozenInstanceError):
        interval.revision = "changed"
    assert identifier not in repr(interval)
    with pytest.raises(ValueError, match="^temporal_evidence_input$") as exc:
        _classify_interval(replace(interval, revision=identifier * 100), resolved)
    assert identifier not in str(exc.value)


def test_unicode_identifiers_are_preserved_without_normalization():
    names = ("é", "e\u0301")
    cuts = tuple(_cut(name) for name in names)
    for name in names:
        result = _resolve_temporal(
            TemporalQuery("as_known_then", NOW, known_cut_id=name), _index(*cuts), now=NOW
        )
        assert result.cut.cut_id == name


def test_unbounded_committed_sequence_remains_exact():
    sequence = 10**100
    resolved = replace(_resolved(), cut=_cut(sequence=sequence))
    assert _classify_interval(_interval(recorded_from=sequence), resolved).code == "exact"
    assert _classify_interval(_interval(recorded_to=sequence), resolved).code == "outside_cut"


def test_empty_committed_prefix_cannot_expose_a_recorded_fact():
    resolved = replace(_resolved(), cut=_cut(sequence=0))
    assert _classify_interval(_interval(), resolved).code == "outside_cut"


def test_memory_domain_retains_its_distinct_basis():
    index = _index(current=_cut(domain="memory"), domain="memory")
    resolved = _resolve_temporal(TemporalQuery("current"), index, now=NOW)
    assert resolved.resolution == "current_cut"
    assert resolved.domain == resolved.cut.domain == "memory"
    assert _classify_interval(_interval(), resolved).code == "exact"
