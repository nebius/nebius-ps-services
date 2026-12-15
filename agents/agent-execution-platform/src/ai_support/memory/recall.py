"""Select candidate revision identities using supplied Memory owner snapshots."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime

from ai_support.knowledge.lineage_closure import (
    Context,
    EvidenceRef,
    ExternalCheck,
    LineageNode,
    _key,
    _schema,
    _sort_key,
    _validate_context,
    _validate_lineage_closure,
    _validate_ref,
)
from ai_support.knowledge.temporal_evidence import (
    CutIndex,
    ResolvedTemporal,
    SealedCut,
    TemporalQuery,
    _cut,
    _resolve_temporal,
)
from ai_support.memory.admission import (
    _AGGREGATE,
    MemoryRecord,
    _choice,
    _detach,
    _graph,
    _now_key,
    _owner,
    _record,
    _require,
    _sha,
    _time_key,
    _tuple,
    _utc,
)
from ai_support.memory.effects import ActionClaim, _action_records, _completed, _matches
from ai_support.memory.recheck import _decisions


@dataclass(frozen=True, slots=True, repr=False)
class Curation:
    """Origin and independent evidence supplied by the trusted Memory curator."""

    memory_ref: EvidenceRef
    origin: str
    verifier_evidence: tuple[EvidenceRef, ...]


@dataclass(frozen=True, slots=True, repr=False)
class RevisionCandidate:
    record: MemoryRecord
    root: EvidenceRef
    fresh_until: datetime
    observed_head: SealedCut
    curation: Curation
    action: ActionClaim | None


@dataclass(frozen=True, slots=True, repr=False)
class RevisionSelection:
    code: str
    temporal: ResolvedTemporal | None = None
    refs: tuple[EvidenceRef, ...] = ()
    intention_refs: tuple[EvidenceRef, ...] = ()
    completed_effect_refs: tuple[EvidenceRef, ...] = ()
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class SupportingCut:
    """A foreign owner's valid-time membership for one Memory query."""

    record: MemoryRecord
    expected_digest: str
    memory_cut: SealedCut
    valid_at: datetime
    context: Context
    access_digest: str
    eligible_refs: tuple[EvidenceRef, ...]


def _supported_refs(
    supports: tuple[SupportingCut, ...],
    schema: dict,
    context: Context,
    access_digest: str,
    resolved: ResolvedTemporal,
) -> set[EvidenceRef]:
    _tuple(supports, 2)
    by_domain: dict[str, set[EvidenceRef]] = {}
    for support in supports:
        _require(type(support) is SupportingCut)
        _sha(support.expected_digest)
        _cut(support.memory_cut)
        _utc(support.valid_at)
        _owner(_validate_context, support.context)
        _sha(support.access_digest)
        _tuple(support.eligible_refs, 100)
        foreign = _record(support.record, "DomainPublicationCut", schema)
        domain = foreign["domain"]
        # A second snapshot cannot silently override or repair an incomplete one.
        refs = set()
        for ref in support.eligible_refs:
            _owner(_validate_ref, ref)
            if (
                ref.domain == domain != "memory"
                and ref.tenant_id == context.scope.tenant_id == foreign["tenant_id"]
                and ref.application_project_id == context.scope.application_project_id
                and ref.recovery_generation == foreign["recovery_generation"]
                and ref.authorization_epoch == foreign["authorization_epoch"]
                and ref.recorded_from_seq <= foreign["publication_seq"]
            ):
                refs.add(ref)
        if (
            domain in by_domain
            or support.memory_cut != resolved.cut
            or support.valid_at != resolved.valid_at
            or support.context != context
            or support.access_digest != access_digest
            or not _matches(support.record, support.expected_digest)
        ):
            refs.clear()
        by_domain[domain] = refs
    return set().union(*by_domain.values())


def _current_grants(
    checks: tuple[ExternalCheck, ...],
    foreign: set[EvidenceRef],
    request_started_at: datetime,
    now: datetime,
) -> bool:
    """Only decisions used by this complete lineage can affect its selection."""
    decisions = _decisions(checks, frozenset(foreign))
    start, end = _now_key(request_started_at), _now_key(now)
    seen = set()
    for decision in decisions.values():
        identity = decision["issuer_id"], decision["decision_id"]
        if identity in seen or not start <= _time_key(decision["decided_at"]) <= end:
            return False
        seen.add(identity)
    return bool(decisions)


def _visible(record: dict, sequence: int, valid_at: datetime) -> bool:
    # Keep sub-microsecond validity endpoints intact on the Memory wire.
    start, end = record["recorded_from_seq"], record["recorded_to_seq"]
    _require(end is None or start < end)
    validity = record["validity"]
    left, right = validity["valid_from"], validity["valid_to"]
    lower = None if left is None else _time_key(left)
    upper = None if right is None else _time_key(right)
    _require(lower is None or upper is None or lower < upper)
    at = _now_key(valid_at)
    return (
        start <= sequence
        and (end is None or sequence < end)
        and validity["precision"] == "exact"
        and lower is not None
        and lower <= at
        and (upper is None or at < upper)
    )


def _validate_curation(curation: Curation) -> None:
    _require(type(curation) is Curation)
    _owner(_validate_ref, curation.memory_ref)
    _choice(curation.origin, ("ordinary", "reflection"))
    _tuple(curation.verifier_evidence, 100)
    for ref in curation.verifier_evidence:
        _owner(_validate_ref, ref)


def _curated(item: RevisionCandidate, record: dict, dependencies: set[EvidenceRef]) -> bool:
    curation = item.curation
    if curation.memory_ref != item.root:
        return False
    evidence = curation.verifier_evidence
    if record["verification_status"] != "verified":
        return curation.origin == "ordinary" and not evidence
    if curation.origin == "reflection" and not (
        record["evidence_revision_ids"] or record["external_evidence"]
    ):
        return False
    # A revision, an earlier version of it or a copy cannot verify itself.
    return bool(evidence) and all(
        ref in dependencies
        and (ref.domain, ref.object_id) != (item.root.domain, item.root.object_id)
        and ref.content_digest != item.root.content_digest
        for ref in evidence
    )


def _corresponds(item: RevisionCandidate, record: dict, scopes: list[str], now: datetime) -> bool:
    root = item.root
    verified = record["verified_at"]
    return (
        record["status"] == "eligible"
        and (verified is None or _time_key(verified) <= _now_key(now))
        and (item.action is None or item.action.memory_ref == root)
        and item.fresh_until > now
        and record["scope_id"] in scopes
        and record["tenant_id"] == root.tenant_id
        and record["application_project_id"] == root.application_project_id
        and root.domain == "memory"
        and record["memory_id"] == root.object_id
        and record["revision_id"] == root.revision_id
        and record["recorded_from_seq"] == root.recorded_from_seq
        and _matches(item.record, root.content_digest)
    )


def _select_memory_revisions(
    candidates: tuple[RevisionCandidate, ...],
    *,
    query: TemporalQuery,
    index: CutIndex,
    access: MemoryRecord,
    expected_access_digest: str,
    context: Context,
    nodes: tuple[LineageNode, ...],
    external_checks: tuple[ExternalCheck, ...],
    supporting_cuts: tuple[SupportingCut, ...],
    schema_bytes: bytes,
    request_started_at: datetime,
    now: datetime,
) -> RevisionSelection:
    """Return all matching identities. No record bytes or serving authority leave this check."""
    _tuple(candidates, 100)
    _utc(now)
    _utc(request_started_at)
    _require(request_started_at <= now)
    _sha(expected_access_digest)
    _owner(_validate_context, context)
    resolved = _resolve_temporal(query, index, now=now)
    schema = _owner(_schema, schema_bytes)
    reader = _record(access, "MemoryAccessBinding", schema)
    supported = _supported_refs(supporting_cuts, schema, context, expected_access_digest, resolved)
    wire_size = len(access.body) + sum(len(s.record.body) for s in supporting_cuts)
    parsed: dict[tuple[str, ...], tuple[RevisionCandidate, dict, dict, dict]] = {}
    conflicts = set()
    for item in candidates:
        _require(type(item) is RevisionCandidate)
        _utc(item.fresh_until)
        _cut(item.observed_head)
        _owner(_validate_ref, item.root)
        _validate_curation(item.curation)
        record = _record(item.record, "Memory", schema)
        size, receipt, outcome = (
            _action_records(item.action, schema) if item.action is not None else (0, {}, {})
        )
        wire_size += len(item.record.body) + size
        _require(wire_size <= _AGGREGATE)
        identity = _key(item.root)
        prior = parsed.setdefault(identity, (item, record, receipt, outcome))[0]
        if prior != item:
            conflicts.add(identity)
    _graph(nodes, external_checks, wire_size)
    if not (
        _matches(access, expected_access_digest)
        and context.domain == index.domain == "memory"
        and context.purpose == "search_memory"
        and reader["server_id"] == "support-memory-read"
        and reader["capabilities"] == ["memory:read"]
        and reader["tenant_id"] == context.scope.tenant_id == index.scope.tenant_id
        and reader["application_project_id"]
        == context.scope.application_project_id
        == index.scope.application_project_id
        and reader["principal_id"] == context.principal
        and reader["audience"] == context.audience
        and reader["authorization_epoch"] == context.authorization_epoch
        and context.recovery_generation == index.recovery_generation
        and _now_key(now) < _time_key(reader["expires_at"])
    ):
        return RevisionSelection("access_denied")
    cut = resolved.cut
    if cut is None or index.current_cut is None:
        unavailable = replace(resolved, cut=None, gap_ms=None, resolution="unavailable")
        return RevisionSelection("unavailable", _detach(unavailable))
    selected = set()
    intentions = set()
    completed = set()
    for identity, (item, record, receipt, outcome) in parsed.items():
        if identity in conflicts or item.observed_head != index.current_cut:
            continue
        if not _corresponds(item, record, reader["scope_ids"], now):
            continue
        if not _visible(record, cut.publication_sequence, resolved.valid_at):
            continue
        closure = _owner(
            _validate_lineage_closure,
            (item.root,),
            nodes,
            external_checks,
            context,
            schema_bytes=schema_bytes,
        )
        if closure.code != "complete":
            continue
        foreign = {ref for ref in closure.refs if ref.domain != "memory"}
        declared = {_owner(EvidenceRef, **raw) for raw in record["external_evidence"]}
        if foreign != declared or not foreign.issubset(supported):
            continue
        if foreign and not _current_grants(external_checks, foreign, request_started_at, now):
            continue
        if any(
            ref.domain == "memory" and ref.recorded_from_seq > cut.publication_sequence
            for ref in closure.refs
        ):
            continue
        dependencies = set(closure.refs) - {item.root}
        if not _curated(item, record, dependencies):
            continue
        parents = {ref.revision_id for ref in dependencies}
        if not parents or not set(record["evidence_revision_ids"]).issubset(parents):
            continue
        if item.action is not None:
            if item.action.kind == "intended":
                intentions.add(item.root)
            elif record["verification_status"] != "refuted" and _completed(
                item.action, receipt, outcome, foreign, resolved.valid_at, now
            ):
                completed.add(item.root)
            else:
                continue
        selected.add(item.root)
    ordered = _detach(tuple(sorted(selected, key=_sort_key)))
    return RevisionSelection(
        "selected",
        _detach(resolved),
        ordered,
        tuple(ref for ref in ordered if ref in intentions),
        tuple(ref for ref in ordered if ref in completed),
    )
