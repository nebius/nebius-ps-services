"""Private, deterministic fusion of already eligible owner-materialized evidence.

This module does not authenticate candidates, run retrieval, render text or measure
tokens. Complete-prefix measurements and cumulative allocation accounting belong
to their trusted owners. A returned refill indication grants no execution authority.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from math import gcd

from ai_support.contracts import canonical_json

_POLICY = "hybrid-domain-aware-v4"
_DIGEST = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_BRANCHES = ("exact", "lexical", "dense", "graph")
_LIMITATIONS = frozenset(
    {
        "source_lag",
        "vector_pending",
        "graph_pending",
        "source_unavailable",
        "vector_unavailable",
        "graph_unavailable",
        "eligibility",
        "invalid_rank",
        "identity_conflict",
        "scope_mismatch",
        "profile_mismatch",
        "tokenizer_mismatch",
        "prefix_mismatch",
        "explicit_budget",
        "deadline",
        "budget",
    }
)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


class RetrievalFusionError(ValueError):
    """Malformed private input, without caller content in its diagnostic."""


def _require(condition: bool) -> None:
    if not condition:
        raise RetrievalFusionError("retrieval_fusion_input")


def _identifier(value: object) -> None:
    _require(type(value) is str and 1 <= len(value) <= 512)
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise RetrievalFusionError("retrieval_fusion_input") from None


def _digest(value: object) -> None:
    _require(type(value) is str and _DIGEST.fullmatch(value) is not None)


def _integer(value: object, minimum: int, maximum: int | None = None) -> None:
    _require(type(value) is int and value >= minimum)
    _require(maximum is None or value <= maximum)


def _tuple(value: object, maximum: int) -> None:
    _require(type(value) is tuple and len(value) <= maximum)


def _utc(value: object) -> None:
    # Require the canonical UTC representation; reject adapters and datetime subclasses.
    _require(type(value) is datetime and value.tzinfo is UTC and value.fold == 0)
    delta = value - _EPOCH
    _require(
        _EPOCH + timedelta(days=delta.days, seconds=delta.seconds, microseconds=delta.microseconds)
        == value
    )


def _decimal(value: int) -> str:
    """Encode arbitrarily large private integers without float or digit-limit loss."""
    negative = value < 0
    value = abs(value)
    parts = []
    while value >= 1_000_000_000:
        value, remainder = divmod(value, 1_000_000_000)
        parts.append(f"{remainder:09d}")
    return ("-" if negative else "") + str(value) + "".join(reversed(parts))


def _micros(value: datetime) -> str:
    delta = value - _EPOCH
    return _decimal((delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds)


@dataclass(frozen=True, slots=True, repr=False)
class Scope:
    tenant_id: str
    application_project_id: str

    def __post_init__(self) -> None:
        _identifier(self.tenant_id)
        _identifier(self.application_project_id)


@dataclass(frozen=True, slots=True, repr=False)
class RankProfile:
    id: str
    digest: str
    policy: str
    rrf_constant: int = field(default=60, kw_only=True)
    lexical_weight: tuple[int, int]
    dense_weight: tuple[int, int]
    allowed_sources: tuple[str, ...]
    lexical_limit: int = 50
    dense_limit: int = 50
    max_candidates: int = 100
    max_graph_seeds: int = 20
    max_evidence_units: int = 12
    max_units_per_parent: int = 3
    max_graph_depth: int = 2
    default_graph_depth: int = 1
    max_neighbors_per_node: int = 25
    max_visited_entities: int = 200
    max_examined_assertions: int = 500
    deadline_ms: int = 3000
    context_token_limit: int = 1500
    query_rewriting_enabled: bool = False
    reranking_enabled: bool = False

    def __post_init__(self) -> None:
        _validate_profile(self)


def _validate_profile(profile: RankProfile) -> None:
    _require(type(profile) is RankProfile)
    _identifier(profile.id)
    _digest(profile.digest)
    _identifier(profile.policy)
    _integer(profile.rrf_constant, 1)
    for pair in (profile.lexical_weight, profile.dense_weight):
        _tuple(pair, 2)
        _require(len(pair) == 2)
        _integer(pair[0], 1)
        _integer(pair[1], 1)
        _require(gcd(*pair) == 1)
    _tuple(profile.allowed_sources, 100)
    for source in profile.allowed_sources:
        _identifier(source)
    _require(len(set(profile.allowed_sources)) == len(profile.allowed_sources))
    for value, maximum in (
        (profile.lexical_limit, 50),
        (profile.dense_limit, 50),
        (profile.max_candidates, 100),
        (profile.max_graph_seeds, 20),
        (profile.max_evidence_units, 12),
        (profile.max_units_per_parent, 3),
        (profile.max_graph_depth, 2),
        (profile.default_graph_depth, 1),
        (profile.max_neighbors_per_node, 25),
        (profile.max_visited_entities, 200),
        (profile.max_examined_assertions, 500),
        (profile.deadline_ms, 3000),
        (profile.context_token_limit, 3000),
    ):
        _integer(value, 1, maximum)
    _require(type(profile.query_rewriting_enabled) is bool)
    _require(type(profile.reranking_enabled) is bool)


@dataclass(frozen=True, slots=True, repr=False)
class EligibleCandidate:
    unit_id: str
    revision: str
    source_id: str
    parent_id: str
    lineage_digest: str
    lexical_rank: int | None
    dense_rank: int | None
    content_digest: str
    materialization_context_digest: str
    scope: Scope
    admission_digest: str
    scope_digest: str
    authorization_revision: int
    eligible_until: datetime

    def __post_init__(self) -> None:
        _validate_candidate(self)


def _validate_candidate(candidate: EligibleCandidate) -> None:
    _require(type(candidate) is EligibleCandidate)
    for identifier in (
        candidate.unit_id,
        candidate.revision,
        candidate.source_id,
        candidate.parent_id,
    ):
        _identifier(identifier)
    for digest in (
        candidate.lineage_digest,
        candidate.content_digest,
        candidate.materialization_context_digest,
    ):
        _digest(digest)
    _require(type(candidate.scope) is Scope)
    candidate.scope.__post_init__()
    _digest(candidate.admission_digest)
    _digest(candidate.scope_digest)
    _integer(candidate.authorization_revision, 0)
    _utc(candidate.eligible_until)
    for rank in (candidate.lexical_rank, candidate.dense_rank):
        _require(rank is None or type(rank) is int)


@dataclass(frozen=True, slots=True, repr=False)
class BranchCoverage:
    branch: str
    required: bool
    state: str
    reason: str

    def __post_init__(self) -> None:
        _validate_coverage(self)


def _validate_coverage(coverage: BranchCoverage) -> None:
    _require(type(coverage) is BranchCoverage)
    _require(type(coverage.branch) is str and coverage.branch in _BRANCHES)
    _require(type(coverage.required) is bool)
    _require(
        type(coverage.state) is str and coverage.state in {"complete", "partial", "unavailable"}
    )
    reasons = {
        "exact": {"source_lag", "source_unavailable"},
        "lexical": {"source_lag", "source_unavailable"},
        "dense": {"vector_pending", "vector_unavailable"},
        "graph": {"graph_pending", "graph_unavailable"},
    }
    _require(type(coverage.reason) is str)
    _require(
        coverage.reason == "none"
        if coverage.state == "complete"
        else coverage.reason in reasons[coverage.branch] | {"deadline", "budget", "eligibility"}
    )


@dataclass(frozen=True, slots=True, repr=False)
class Budget:
    assembly_id: str
    allocation_id: str
    scope: Scope
    original_started_at: datetime
    original_deadline: datetime
    consumed_work_units: int
    admission_digest: str
    allocation_digest: str
    scope_digest: str
    tokenizer_digest: str
    authorization_revision: int
    max_tokens: int = 1500
    max_work_units: int = 100000
    attempt_ordinal: int = 0
    refill_used: bool = False

    def __post_init__(self) -> None:
        _validate_budget(self)


def _validate_budget(budget: Budget) -> None:
    _require(type(budget) is Budget)
    _identifier(budget.assembly_id)
    _identifier(budget.allocation_id)
    _require(type(budget.scope) is Scope)
    budget.scope.__post_init__()
    for pin in (
        budget.admission_digest,
        budget.allocation_digest,
        budget.scope_digest,
        budget.tokenizer_digest,
    ):
        _digest(pin)
    _integer(budget.authorization_revision, 0)
    _utc(budget.original_started_at)
    _utc(budget.original_deadline)
    _require(budget.original_started_at < budget.original_deadline)
    _integer(budget.max_tokens, 1, 3000)
    _integer(budget.max_work_units, 1, 100000)
    _integer(budget.consumed_work_units, 0, budget.max_work_units)
    _integer(budget.attempt_ordinal, 0)
    _require(type(budget.refill_used) is bool)


@dataclass(frozen=True, slots=True, repr=False)
class RankedBundle:
    code: str
    ordered_ids: tuple[str, ...]
    context_digest: str
    budget: Budget
    materialization_context_digest: str
    ranked_at: datetime
    eligible_until: datetime
    limitations: tuple[str, ...]
    effective_token_limit: int
    work_units: int
    proposed_consumed_work_units: int
    qualified_for_runtime: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        _validate_bundle(self)


def _validate_bundle(bundle: RankedBundle) -> None:
    _require(type(bundle) is RankedBundle)
    _require(
        type(bundle.code) is str and bundle.code in {"ranked", "no_match", "partial", "unavailable"}
    )
    _tuple(bundle.ordered_ids, 12)
    for identifier in bundle.ordered_ids:
        _identifier(identifier)
    _require(len(set(bundle.ordered_ids)) == len(bundle.ordered_ids))
    _digest(bundle.context_digest)
    _validate_budget(bundle.budget)
    _digest(bundle.materialization_context_digest)
    _utc(bundle.ranked_at)
    _utc(bundle.eligible_until)
    _require(bundle.eligible_until <= bundle.budget.original_deadline)
    if bundle.code != "unavailable":
        _require(bundle.budget.original_started_at <= bundle.ranked_at < bundle.eligible_until)
    _integer(bundle.effective_token_limit, 1, bundle.budget.max_tokens)
    _integer(bundle.work_units, 0, bundle.budget.max_work_units)
    _integer(
        bundle.proposed_consumed_work_units,
        bundle.budget.consumed_work_units,
        bundle.budget.max_work_units,
    )
    _require(
        bundle.proposed_consumed_work_units == bundle.budget.consumed_work_units + bundle.work_units
    )
    _limitations(bundle.limitations)
    _require(bundle.qualified_for_runtime is False)
    _require(bundle.code not in {"no_match", "unavailable"} or not bundle.ordered_ids)
    _require(bundle.code != "no_match" or not bundle.limitations)
    _require(bundle.code != "ranked" or (bool(bundle.ordered_ids) and not bundle.limitations))
    _require(bundle.code not in {"partial", "unavailable"} or bool(bundle.limitations))


def _limitations(values: tuple[str, ...]) -> None:
    _tuple(values, len(_LIMITATIONS))
    _require(all(type(item) is str and item in _LIMITATIONS for item in values))
    _require(tuple(sorted(set(values))) == values)


@dataclass(frozen=True, slots=True, repr=False)
class RenderedPrefix:
    ids: tuple[str, ...]
    rendered_sha256: str
    tokenizer_digest: str
    token_count: int
    context_digest: str

    def __post_init__(self) -> None:
        _validate_prefix(self)


def _validate_prefix(prefix: RenderedPrefix) -> None:
    _require(type(prefix) is RenderedPrefix)
    _tuple(prefix.ids, 12)
    for identifier in prefix.ids:
        _identifier(identifier)
    _require(len(set(prefix.ids)) == len(prefix.ids))
    for digest in (prefix.rendered_sha256, prefix.tokenizer_digest, prefix.context_digest):
        _digest(digest)
    _integer(prefix.token_count, 0)


@dataclass(frozen=True, slots=True, repr=False)
class RenderedSelection:
    outcome: str
    ids: tuple[str, ...]
    rendered_sha256: str | None
    tokenizer_digest: str
    token_count: int
    refill_allowed: bool
    limitations: tuple[str, ...]
    work_units: int
    proposed_consumed_work_units: int
    context_digest: str
    qualified_for_runtime: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        _require(
            type(self.outcome) is str
            and self.outcome in {"ok", "partial", "no_match", "unavailable"}
        )
        _tuple(self.ids, 12)
        for identifier in self.ids:
            _identifier(identifier)
        _require(len(set(self.ids)) == len(self.ids))
        if self.rendered_sha256 is not None:
            _digest(self.rendered_sha256)
        _digest(self.tokenizer_digest)
        _digest(self.context_digest)
        _integer(self.token_count, 0, 3000)
        _integer(self.work_units, 0, 100000)
        _integer(self.proposed_consumed_work_units, self.work_units, 100000)
        _require(type(self.refill_allowed) is bool)
        _limitations(self.limitations)
        _require(self.qualified_for_runtime is False)
        _require(self.outcome not in {"no_match", "unavailable"} or not self.ids)
        _require(
            self.outcome != "unavailable"
            or (self.rendered_sha256 is None and self.token_count == 0 and not self.refill_allowed)
        )


def _budget_value(budget: Budget) -> dict:
    return {
        "assembly_id": budget.assembly_id,
        "allocation_id": budget.allocation_id,
        "admission_digest": budget.admission_digest,
        "allocation_digest": budget.allocation_digest,
        "scope_digest": budget.scope_digest,
        "tokenizer_digest": budget.tokenizer_digest,
        "authorization_revision": _decimal(budget.authorization_revision),
        "scope": {
            "tenant_id": budget.scope.tenant_id,
            "application_project_id": budget.scope.application_project_id,
        },
        "original_started_at_us": _micros(budget.original_started_at),
        "original_deadline_us": _micros(budget.original_deadline),
        "max_tokens": _decimal(budget.max_tokens),
        "max_work_units": _decimal(budget.max_work_units),
        "consumed_work_units": _decimal(budget.consumed_work_units),
        "attempt_ordinal": _decimal(budget.attempt_ordinal),
        "refill_used": budget.refill_used,
    }


def _profile_value(profile: RankProfile) -> dict:
    return {
        "id": profile.id,
        "digest": profile.digest,
        "policy": profile.policy,
        "rrf_constant": _decimal(profile.rrf_constant),
        "lexical_weight": [_decimal(x) for x in profile.lexical_weight],
        "dense_weight": [_decimal(x) for x in profile.dense_weight],
        "allowed_sources": sorted(profile.allowed_sources, key=lambda x: x.encode("utf-8")),
        "lexical_limit": _decimal(profile.lexical_limit),
        "dense_limit": _decimal(profile.dense_limit),
        "max_candidates": _decimal(profile.max_candidates),
        "max_graph_seeds": _decimal(profile.max_graph_seeds),
        "max_evidence_units": _decimal(profile.max_evidence_units),
        "max_units_per_parent": _decimal(profile.max_units_per_parent),
        "max_graph_depth": _decimal(profile.max_graph_depth),
        "default_graph_depth": _decimal(profile.default_graph_depth),
        "max_neighbors_per_node": _decimal(profile.max_neighbors_per_node),
        "max_visited_entities": _decimal(profile.max_visited_entities),
        "max_examined_assertions": _decimal(profile.max_examined_assertions),
        "deadline_ms": _decimal(profile.deadline_ms),
        "context_token_limit": _decimal(profile.context_token_limit),
        "query_rewriting_enabled": profile.query_rewriting_enabled,
        "reranking_enabled": profile.reranking_enabled,
    }


def _candidate_value(candidate: EligibleCandidate) -> dict:
    return {
        "unit_id": candidate.unit_id,
        "tenant_id": candidate.scope.tenant_id,
        "application_project_id": candidate.scope.application_project_id,
        "admission_digest": candidate.admission_digest,
        "scope_digest": candidate.scope_digest,
        "authorization_revision": _decimal(candidate.authorization_revision),
        "eligible_until_us": _micros(candidate.eligible_until),
        "revision": candidate.revision,
        "source_id": candidate.source_id,
        "parent_id": candidate.parent_id,
        "lineage_digest": candidate.lineage_digest,
        "content_digest": candidate.content_digest,
        "materialization_context_digest": candidate.materialization_context_digest,
        "lexical_rank": None
        if candidate.lexical_rank is None
        else _decimal(candidate.lexical_rank),
        "dense_rank": None if candidate.dense_rank is None else _decimal(candidate.dense_rank),
    }


def _rank_candidates(
    profile, candidates, coverage, budget, *, explicit_ids, now, materialization_context_digest
) -> RankedBundle:
    """Fuse bounded owner snapshots; no claim of SQL filtering or cumulative settlement.

    Preserve the original Budget unchanged; carry the stricter token ceiling
    separately. Charge one fusion unit per supplied candidate occurrence (including
    duplicates), coverage record and explicit-ID request. Return proposed cumulative
    consumption for owner CAS/settlement. These units measure neither collection,
    graph/model/SQL work nor CPU time; the owner separately accounts for those.
    When admission fails before fusion, report zero new units and retain prior
    consumption. No successful partial ranking follows work-budget exhaustion.
    """
    _validate_profile(profile)
    _tuple(candidates, 100)
    for candidate in candidates:
        _validate_candidate(candidate)
    _tuple(coverage, 4)
    for branch in coverage:
        _validate_coverage(branch)
    _require(len(coverage) == 4 and {item.branch for item in coverage} == set(_BRANCHES))
    _require(any(item.required for item in coverage))
    _validate_budget(budget)
    _tuple(explicit_ids, 100)
    for identifier in explicit_ids:
        _identifier(identifier)
    _require(len(set(explicit_ids)) == len(explicit_ids))
    _utc(now)
    _digest(materialization_context_digest)
    effective_token_limit = min(budget.max_tokens, profile.context_token_limit)
    requested_work = len(candidates) + len(coverage) + len(explicit_ids)
    work_units = 0
    # Every candidate, even one omitted by diversity or caps, can influence order.
    eligible_until = min([budget.original_deadline, *(c.eligible_until for c in candidates)])
    # Canonicalized observations retain all conflicting duplicates on denial.
    values = sorted((_candidate_value(c) for c in set(candidates)), key=canonical_json)

    def result(code, ordered=(), limitations=()):
        limitations = tuple(sorted(set(limitations)))
        value = {
            "profile": _profile_value(profile),
            "candidates": values,
            "coverage": [
                {
                    "branch": item.branch,
                    "required": item.required,
                    "state": item.state,
                    "reason": item.reason,
                }
                for item in sorted(coverage, key=lambda item: item.branch)
            ],
            "budget": _budget_value(budget),
            "effective_token_limit": _decimal(effective_token_limit),
            "work_units": _decimal(work_units),
            "proposed_consumed_work_units": _decimal(budget.consumed_work_units + work_units),
            "explicit_ids": list(explicit_ids),
            "observed_at_us": _micros(now),
            "materialization_context_digest": materialization_context_digest,
            "code": code,
            "ordered_ids": list(ordered),
            "limitations": list(limitations),
            "qualified_for_runtime": False,
        }
        digest = sha256(
            canonical_json({"version": 2, "kind": "retrieval-fusion-v2", "value": value})
        ).hexdigest()
        return RankedBundle(
            code,
            tuple(ordered),
            digest,
            budget,
            materialization_context_digest,
            now,
            eligible_until,
            limitations,
            effective_token_limit,
            work_units,
            budget.consumed_work_units + work_units,
        )

    if now < budget.original_started_at:
        return result("unavailable", limitations=("budget",))
    if now >= budget.original_deadline:
        return result("unavailable", limitations=("deadline",))
    if budget.original_deadline - budget.original_started_at > timedelta(
        milliseconds=profile.deadline_ms
    ):
        return result("unavailable", limitations=("budget",))
    if requested_work > budget.max_work_units - budget.consumed_work_units:
        return result("unavailable", limitations=("budget",))
    work_units = requested_work

    if (
        profile.policy != _POLICY
        or profile.lexical_weight != profile.dense_weight
        or profile.query_rewriting_enabled
        or profile.reranking_enabled
    ):
        return result("unavailable", limitations=("profile_mismatch",))
    if any(
        c.scope != budget.scope
        or c.admission_digest != budget.admission_digest
        or c.scope_digest != budget.scope_digest
        or c.source_id not in profile.allowed_sources
        or c.materialization_context_digest != materialization_context_digest
        for c in candidates
    ):
        return result("unavailable", limitations=("scope_mismatch",))
    if now >= eligible_until or any(
        c.authorization_revision != budget.authorization_revision for c in candidates
    ):
        return result("unavailable", limitations=("eligibility",))
    by_id = {}
    for candidate in candidates:
        if candidate.unit_id in by_id and by_id[candidate.unit_id] != candidate:
            return result("unavailable", limitations=("identity_conflict",))
        by_id[candidate.unit_id] = candidate
    for name in ("lexical_rank", "dense_rank"):
        ranks = [
            getattr(candidate, name)
            for candidate in by_id.values()
            if getattr(candidate, name) is not None
        ]
        if any(rank <= 0 for rank in ranks) or len(ranks) != len(set(ranks)):
            return result("unavailable", limitations=("invalid_rank",))
    if len(by_id) > profile.max_candidates:
        return result("unavailable", limitations=("budget",))
    for name, limit in (
        ("lexical_rank", profile.lexical_limit),
        ("dense_rank", profile.dense_limit),
    ):
        ranks = [
            getattr(candidate, name)
            for candidate in by_id.values()
            if getattr(candidate, name) is not None
        ]
        if len(ranks) > limit or any(rank > limit for rank in ranks):
            return result("unavailable", limitations=("budget",))
    if len(explicit_ids) > profile.max_evidence_units or any(x not in by_id for x in explicit_ids):
        return result("unavailable", limitations=("explicit_budget",))
    selected = []
    parents = Counter()

    def add(candidate):
        parent = (candidate.source_id, candidate.parent_id)
        if (
            len(selected) >= profile.max_evidence_units
            or parents[parent] >= profile.max_units_per_parent
        ):
            return False
        selected.append(candidate.unit_id)
        parents[parent] += 1
        return True

    for identifier in explicit_ids:
        if not add(by_id[identifier]):
            return result("unavailable", limitations=("explicit_budget",))

    def key(candidate):
        score = Fraction(0)
        for rank, weight in (
            (candidate.lexical_rank, profile.lexical_weight),
            (candidate.dense_rank, profile.dense_weight),
        ):
            if rank is not None:
                score += Fraction(*weight) / (profile.rrf_constant + rank)
        return -score, candidate.unit_id.encode("utf-8")

    ordered = sorted(by_id.values(), key=key)
    represented = {by_id[identifier].source_id for identifier in selected}
    for candidate in ordered:
        if candidate.source_id not in represented and add(candidate):
            represented.add(candidate.source_id)
    for candidate in ordered:
        if candidate.unit_id not in selected:
            add(candidate)
    limitations = [item.reason for item in coverage if item.required and item.state != "complete"]
    if len(selected) < len(by_id):
        limitations.append("budget")
    if limitations:
        unavailable = not selected and any(
            item.required and item.state == "unavailable" for item in coverage
        )
        return result("unavailable" if unavailable else "partial", selected, limitations)
    return result("ranked" if selected else "no_match", selected)


def _select_rendered_prefix(
    bundle,
    prefixes,
    *,
    current_budget,
    current_materialization_context_digest,
    expected_tokenizer_digest,
    now,
) -> RenderedSelection:
    """Charge one unit per complete-prefix measurement from ranked cumulative work.

    The original allocation is never reset. This is a proposed consumption update;
    the owner must reconcile and CAS it, and consume any advisory refill exactly
    once using its current refill_used state. Replaying a value creates no budget.
    """
    _validate_bundle(bundle)
    _tuple(prefixes, 13)
    for prefix in prefixes:
        _validate_prefix(prefix)
    _digest(expected_tokenizer_digest)
    _validate_budget(current_budget)
    _digest(current_materialization_context_digest)
    _utc(now)
    work_units = 0

    def result(
        outcome, ids=(), rendered_sha256=None, token_count=0, refill_allowed=False, limitations=()
    ):
        cumulative = bundle.proposed_consumed_work_units + work_units
        value = {
            "ranked_context_digest": bundle.context_digest,
            "current_budget": _budget_value(current_budget),
            "current_materialization_context_digest": current_materialization_context_digest,
            "eligible_until_us": _micros(bundle.eligible_until),
            "ranked_at_us": _micros(bundle.ranked_at),
            "ranked_code": bundle.code,
            "ranked_ids": list(bundle.ordered_ids),
            "ranked_limitations": list(bundle.limitations),
            "budget": _budget_value(bundle.budget),
            "effective_token_limit": _decimal(bundle.effective_token_limit),
            "ranked_work_units": _decimal(bundle.work_units),
            "ranked_consumed_work_units": _decimal(bundle.proposed_consumed_work_units),
            "prefixes": [
                {
                    "ids": list(prefix.ids),
                    "rendered_sha256": prefix.rendered_sha256,
                    "tokenizer_digest": prefix.tokenizer_digest,
                    "token_count": _decimal(prefix.token_count),
                    "context_digest": prefix.context_digest,
                }
                for prefix in prefixes
            ],
            "expected_tokenizer_digest": expected_tokenizer_digest,
            "observed_at_us": _micros(now),
            "outcome": outcome,
            "ids": list(ids),
            "rendered_sha256": rendered_sha256,
            "token_count": _decimal(token_count),
            "refill_allowed": refill_allowed,
            "limitations": list(limitations),
            "work_units": _decimal(work_units),
            "proposed_consumed_work_units": _decimal(cumulative),
            "qualified_for_runtime": False,
        }
        digest = sha256(
            canonical_json(
                {"version": 2, "kind": "retrieval-rendered-selection-v2", "value": value}
            )
        ).hexdigest()
        return RenderedSelection(
            outcome,
            ids,
            rendered_sha256,
            expected_tokenizer_digest,
            token_count,
            refill_allowed,
            limitations,
            work_units,
            cumulative,
            digest,
        )

    def denied(reason):
        return result("unavailable", limitations=(reason,))

    if now < bundle.ranked_at or now < bundle.budget.original_started_at:
        return denied("budget")
    if bundle.budget.original_deadline - bundle.budget.original_started_at > timedelta(seconds=3):
        return denied("budget")
    if now >= bundle.budget.original_deadline:
        return denied("deadline")
    if (
        current_budget != bundle.budget
        or current_materialization_context_digest != bundle.materialization_context_digest
        or now >= bundle.eligible_until
    ):
        return denied("eligibility")
    if len(prefixes) > bundle.budget.max_work_units - bundle.proposed_consumed_work_units:
        return denied("budget")
    work_units = len(prefixes)
    if expected_tokenizer_digest != bundle.budget.tokenizer_digest or any(
        prefix.tokenizer_digest != expected_tokenizer_digest for prefix in prefixes
    ):
        return denied("tokenizer_mismatch")
    if len(prefixes) != len(bundle.ordered_ids) + 1 or any(
        prefix.ids != bundle.ordered_ids[:index] or prefix.context_digest != bundle.context_digest
        for index, prefix in enumerate(prefixes)
    ):
        return denied("prefix_mismatch")
    if bundle.code == "unavailable":
        return result("unavailable", limitations=bundle.limitations)
    fitting = [prefix for prefix in prefixes if prefix.token_count <= bundle.effective_token_limit]
    selected = fitting[-1] if fitting else None
    limitations = set(bundle.limitations)
    if selected is None or len(selected.ids) < len(bundle.ordered_ids):
        limitations.add("budget")
    outcome = "partial" if limitations else "no_match" if bundle.code == "no_match" else "ok"
    refill = (
        outcome == "partial"
        and "eligibility" in limitations
        and not bundle.budget.refill_used
        and selected is not None
        and selected.token_count < bundle.effective_token_limit
        and bundle.proposed_consumed_work_units + work_units < bundle.budget.max_work_units
    )
    return result(
        outcome,
        () if selected is None else selected.ids,
        None if selected is None else selected.rendered_sha256,
        0 if selected is None else selected.token_count,
        refill,
        tuple(sorted(limitations)),
    )
