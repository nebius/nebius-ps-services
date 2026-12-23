"""Pure temporal selection over owner-supplied cuts and immutable facts.

Sealing, current authorization, snapshot completeness and graph applicability
remain the caller's authenticated owner responsibilities. No I/O occurs here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import pairwise
from typing import Literal

_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)
_DOMAINS = ("knowledge", "memory")
_MODES = ("current", "state_at_time", "as_known_then")
_TEMPLATES = (
    "incident_resolution_evidence",
    "resource_state_at_time",
    "change_impact_evidence",
    "source_claim_lineage",
)
_MAX_CUTS = 4096
# Private evaluation bound; the owner still enforces public per-category caps.
_MAX_FACTS = 300
_RESOLUTIONS = ("current_cut", "explicit_cut", "conservative_checkpoint", "unavailable")

IntervalCode = Literal["exact", "uncertain", "outside_cut", "outside_valid", "unavailable"]
PathCode = Literal[
    "compatible",
    "unavailable",
    "uncertain",
    "cut_mismatch",
    "context_mismatch",
    "time_mismatch",
    "event_order_mismatch",
    "unsupported_policy",
]


@dataclass(frozen=True, slots=True, repr=False)
class Scope:
    tenant_id: str
    application_project_id: str


@dataclass(frozen=True, slots=True, repr=False)
class TemporalQuery:
    """Exactly one of the four public variants; unused selectors stay None."""

    mode: str
    valid_at: datetime | None = None
    known_cut_id: str | None = None
    known_at: datetime | None = None


@dataclass(frozen=True, slots=True, repr=False)
class SealedCut:
    domain: str
    tenant_id: str
    cut_id: str
    publication_sequence: int
    authorization_epoch: int
    recovery_generation: str
    observed_at: datetime
    manifest_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class CutIndex:
    """Owner-attested completeness; current_cut is an explicit pointer."""

    scope: Scope
    domain: str
    recovery_generation: str
    current_cut: SealedCut | None
    cuts: tuple[SealedCut, ...]
    complete_through: datetime | None


@dataclass(frozen=True, slots=True, repr=False)
class ResolvedTemporal:
    scope: Scope
    domain: str
    recovery_generation: str
    mode: str
    valid_at: datetime
    cut: SealedCut | None
    requested_known_at: datetime | None
    gap_ms: int | None
    resolution: str
    qualified_for_runtime: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class Interval:
    revision: str
    recorded_from: int
    recorded_to: int | None
    precision: str
    valid_from: datetime | None
    valid_to: datetime | None


@dataclass(frozen=True, slots=True, repr=False)
class PathFact:
    interval: Interval
    context_digest: str
    role: str
    event_at: datetime | None


@dataclass(frozen=True, slots=True, repr=False)
class TemporalPathPolicy:
    """Owner-pinned semantics and complete roles, not an authenticated capability."""

    template_id: str
    policy_digest: str
    semantics: str
    ordered_roles: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class IntervalResult:
    code: IntervalCode
    qualified_for_runtime: bool = False


@dataclass(frozen=True, slots=True, repr=False)
class PathResult:
    code: PathCode
    qualified_for_runtime: bool = False


def _invalid() -> ValueError:
    return ValueError("temporal_evidence_input")


def _text(value: object) -> None:
    if type(value) is not str or not 1 <= len(value) <= 512:
        raise _invalid()
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise _invalid() from None


def _utc(value: object) -> None:
    if type(value) is not datetime or value.tzinfo is not UTC or value.fold != 0:
        raise _invalid()


def _integer(value: object, minimum: int) -> None:
    if type(value) is not int or value < minimum:
        raise _invalid()


def _digest(value: object) -> None:
    if type(value) is not str or not _DIGEST.fullmatch(value):
        raise _invalid()


def _scope(value: object) -> None:
    if type(value) is not Scope:
        raise _invalid()
    _text(value.tenant_id)
    _text(value.application_project_id)


def _query(value: object) -> None:
    if type(value) is not TemporalQuery:
        raise _invalid()
    if type(value.mode) is not str or value.mode not in _MODES:
        raise _invalid()
    if value.valid_at is not None:
        _utc(value.valid_at)
    if value.known_cut_id is not None:
        _text(value.known_cut_id)
    if value.known_at is not None:
        _utc(value.known_at)
    if value.mode == "current":
        valid = value.valid_at is value.known_cut_id is value.known_at is None
    elif value.mode == "state_at_time":
        valid = value.valid_at is not None and value.known_cut_id is value.known_at is None
    else:
        valid = value.valid_at is not None and (
            (value.known_cut_id is not None) != (value.known_at is not None)
        )
    if not valid:
        raise _invalid()


def _cut(value: object) -> None:
    if type(value) is not SealedCut:
        raise _invalid()
    if type(value.domain) is not str or value.domain not in _DOMAINS:
        raise _invalid()
    _text(value.tenant_id)
    _text(value.cut_id)
    _integer(value.publication_sequence, 0)
    _integer(value.authorization_epoch, 0)
    _text(value.recovery_generation)
    _utc(value.observed_at)
    _digest(value.manifest_sha256)


def _index(value: object, now: datetime) -> tuple[tuple[SealedCut, ...], bool]:
    if type(value) is not CutIndex:
        raise _invalid()
    _scope(value.scope)
    if type(value.domain) is not str or value.domain not in _DOMAINS:
        raise _invalid()
    _text(value.recovery_generation)
    if type(value.cuts) is not tuple or len(value.cuts) > _MAX_CUTS:
        raise _invalid()
    if value.complete_through is not None:
        _utc(value.complete_through)
    supplied = value.cuts
    if value.current_cut is not None:
        supplied += (value.current_cut,)
    for cut in supplied:
        _cut(cut)
    unique: dict[str, SealedCut] = {}
    for cut in supplied:
        if cut.cut_id in unique and unique[cut.cut_id] != cut:
            raise _invalid()
        unique[cut.cut_id] = cut
    if len(unique) > _MAX_CUTS:
        raise _invalid()
    ordered = tuple(
        sorted(
            unique.values(),
            key=lambda cut: (cut.observed_at, cut.publication_sequence, cut.cut_id.encode("utf-8")),
        )
    )
    if any(
        left.publication_sequence > right.publication_sequence for left, right in pairwise(ordered)
    ):
        raise _invalid()
    coherent = all(
        cut.domain == value.domain
        and cut.tenant_id == value.scope.tenant_id
        and cut.recovery_generation == value.recovery_generation
        and cut.observed_at <= now
        for cut in ordered
    )
    if value.complete_through is not None and value.complete_through > now:
        coherent = False
    if value.current_cut is not None and ordered:
        coherent = coherent and value.current_cut.publication_sequence >= (
            ordered[-1].publication_sequence
        )
    return ordered, coherent


def _interval(value: object) -> None:
    if type(value) is not Interval:
        raise _invalid()
    _text(value.revision)
    _integer(value.recorded_from, 1)
    if value.recorded_to is not None:
        _integer(value.recorded_to, 1)
        if value.recorded_to <= value.recorded_from:
            raise _invalid()
    if type(value.precision) is not str or value.precision not in ("exact", "partial", "unknown"):
        raise _invalid()
    if value.valid_from is not None:
        _utc(value.valid_from)
    if value.valid_to is not None:
        _utc(value.valid_to)
    if (
        value.valid_from is not None
        and value.valid_to is not None
        and value.valid_from >= value.valid_to
    ):
        raise _invalid()
    if value.precision == "exact" and value.valid_from is None:
        raise _invalid()
    if value.precision == "unknown" and (
        value.valid_from is not None or value.valid_to is not None
    ):
        raise _invalid()
    if value.precision == "partial" and value.valid_from is value.valid_to is None:
        raise _invalid()


def _gap_ms(later: datetime, earlier: datetime) -> int:
    delta = later - earlier
    microseconds = (delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds
    return (microseconds + 999) // 1000


def _resolved(value: object) -> bool:
    """Validate a supplied result and check its explicit owner basis."""
    if type(value) is not ResolvedTemporal:
        raise _invalid()
    _scope(value.scope)
    if type(value.domain) is not str or value.domain not in _DOMAINS:
        raise _invalid()
    _text(value.recovery_generation)
    if type(value.mode) is not str or value.mode not in _MODES:
        raise _invalid()
    _utc(value.valid_at)
    if value.cut is not None:
        _cut(value.cut)
    if value.requested_known_at is not None:
        _utc(value.requested_known_at)
    if value.gap_ms is not None:
        _integer(value.gap_ms, 0)
    if type(value.resolution) is not str or value.resolution not in _RESOLUTIONS:
        raise _invalid()
    if value.qualified_for_runtime is not False:
        raise _invalid()
    if value.resolution == "unavailable":
        if value.cut is not None or value.gap_ms is not None:
            raise _invalid()
        if value.mode != "as_known_then" and value.requested_known_at is not None:
            raise _invalid()
        return False
    if value.cut is None:
        raise _invalid()
    if value.resolution == "conservative_checkpoint":
        if (
            value.mode != "as_known_then"
            or value.requested_known_at is None
            or value.gap_ms is None
        ):
            raise _invalid()
        if value.cut.observed_at > value.requested_known_at or value.gap_ms != _gap_ms(
            value.requested_known_at, value.cut.observed_at
        ):
            raise _invalid()
    else:
        if value.requested_known_at is not None or value.gap_ms is not None:
            raise _invalid()
        if (value.resolution == "current_cut" and value.mode == "as_known_then") or (
            value.resolution == "explicit_cut" and value.mode != "as_known_then"
        ):
            raise _invalid()
    return (
        value.cut.domain == value.domain
        and value.cut.tenant_id == value.scope.tenant_id
        and value.cut.recovery_generation == value.recovery_generation
    )


def _resolve_temporal(query: TemporalQuery, index: CutIndex, *, now: datetime) -> ResolvedTemporal:
    """Choose an owner-supplied cut; completeness is never inferred from absence."""
    _query(query)
    _utc(now)
    ordered, coherent = _index(index, now)
    valid_at = now if query.mode == "current" else query.valid_at
    cut = None
    gap = None
    resolution = "unavailable"
    if coherent:
        if query.mode in ("current", "state_at_time"):
            cut = index.current_cut
            if cut is not None:
                resolution = "current_cut"
        elif query.known_cut_id is not None:
            cut = next((item for item in ordered if item.cut_id == query.known_cut_id), None)
            if cut is not None:
                resolution = "explicit_cut"
        elif (
            index.complete_through is not None
            and query.known_at is not None
            and index.complete_through >= query.known_at
        ):
            cut = next(
                (item for item in reversed(ordered) if item.observed_at <= query.known_at), None
            )
            if cut is not None:
                gap = _gap_ms(query.known_at, cut.observed_at)
                resolution = "conservative_checkpoint"
    return ResolvedTemporal(
        index.scope,
        index.domain,
        index.recovery_generation,
        query.mode,
        valid_at,
        cut,
        query.known_at,
        gap,
        resolution,
    )


def _in_cut(interval: Interval, cut: SealedCut) -> bool:
    return interval.recorded_from <= cut.publication_sequence and (
        interval.recorded_to is None or cut.publication_sequence < interval.recorded_to
    )


def _covers(interval: Interval, at: datetime) -> bool:
    return (
        interval.valid_from is not None
        and interval.valid_from <= at
        and (interval.valid_to is None or at < interval.valid_to)
    )


def _classify_interval(interval: Interval, resolved: ResolvedTemporal) -> IntervalResult:
    """Classify strict valid-time membership within one recorded prefix."""
    _interval(interval)
    available = _resolved(resolved)
    if not available:
        return IntervalResult("unavailable")
    if not _in_cut(interval, resolved.cut):
        return IntervalResult("outside_cut")
    if interval.precision != "exact":
        return IntervalResult("uncertain")
    return IntervalResult("exact" if _covers(interval, resolved.valid_at) else "outside_valid")


def _fact(value: object) -> None:
    if type(value) is not PathFact:
        raise _invalid()
    _interval(value.interval)
    _digest(value.context_digest)
    _text(value.role)
    if value.event_at is not None:
        _utc(value.event_at)


def _policy(value: object) -> None:
    if type(value) is not TemporalPathPolicy:
        raise _invalid()
    _text(value.template_id)
    _digest(value.policy_digest)
    _text(value.semantics)
    if type(value.ordered_roles) is not tuple or not 1 <= len(value.ordered_roles) <= _MAX_FACTS:
        raise _invalid()
    for role in value.ordered_roles:
        _text(role)
    if len(set(value.ordered_roles)) != len(value.ordered_roles):
        raise _invalid()


def _check_temporal_path(
    facts: tuple[PathFact, ...],
    resolved: ResolvedTemporal,
    policy: TemporalPathPolicy,
) -> PathResult:
    """Evaluate only the explicit pinned policy, without inferring graph meaning."""
    if type(facts) is not tuple or not 1 <= len(facts) <= _MAX_FACTS:
        raise _invalid()
    for fact in facts:
        _fact(fact)
    available = _resolved(resolved)
    _policy(policy)
    if not available:
        return PathResult("unavailable")
    if policy.template_id not in _TEMPLATES or policy.semantics not in (
        "contemporaneous",
        "event_order",
        "lineage",
    ):
        return PathResult("unsupported_policy")
    if any(not _in_cut(fact.interval, resolved.cut) for fact in facts):
        return PathResult("cut_mismatch")
    if len({fact.context_digest for fact in facts}) != 1:
        return PathResult("context_mismatch")
    by_role = {fact.role: fact for fact in facts}
    if len(by_role) != len(facts) or by_role.keys() != set(policy.ordered_roles):
        return PathResult(
            "event_order_mismatch" if policy.semantics == "event_order" else "unsupported_policy"
        )
    if any(fact.interval.precision != "exact" for fact in facts):
        return PathResult("uncertain")
    if policy.semantics == "contemporaneous":
        if any(not _covers(fact.interval, resolved.valid_at) for fact in facts):
            return PathResult("time_mismatch")
    elif policy.semantics == "event_order":
        ordered = tuple(by_role[role] for role in policy.ordered_roles)
        if any(fact.event_at is None for fact in ordered):
            return PathResult("event_order_mismatch")
        if any(not _covers(fact.interval, fact.event_at) for fact in ordered):
            return PathResult("time_mismatch")
        if any(left.event_at > right.event_at for left, right in pairwise(ordered)):
            return PathResult("event_order_mismatch")
    # Lineage requires recorded-cut/context agreement and exact precision, but
    # makes no simultaneous-validity or inferred event-order assertion.
    return PathResult("compatible")
