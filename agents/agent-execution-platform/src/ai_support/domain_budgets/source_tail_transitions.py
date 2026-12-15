"""Pure source-family plans in the common chain; physical attribution is external."""

from .c10_tail_records import MODEL_PROFILE, C10Head, C10Tail, grant_key
from .c10_tail_transitions import (
    _SOURCE_RESERVE_MAP,
    _current,
    _head,
    _plan,
    _receipt,
    _tail,
    validate_history,
)
from .enrollment_records import require
from .source_tail_records import SourceRequest, changes_growth, consume, initial_reserve, source_key


def _matches(source, grant):
    identity, qualification = grant["identity"], grant["qualification_binding"]
    if source["operation_kind"] == "activate":
        return (
            identity["profile"] == "model-publication-component-v1"
            and qualification is None
            and all(
                source[name] == identity[name]
                for name in ("deployment_id", "environment_id", "operation_id")
            )
        )
    if identity["profile"] != MODEL_PROFILE or source["operation_kind"] not in (
        "probe",
        "validate",
        "disable",
    ):
        return False
    return all(
        source[name] == identity[name]
        for name in ("deployment_id", "environment_id", "operation_id")
    ) and all(
        source[name] == qualification[name]
        for name in (
            "tenant_id",
            "application_project_id",
            "configuration_id",
            "configuration_revision",
        )
    )


def require_claim_plan(request, tails):
    """Require retained source membership and a matching non-refused original plan."""
    latest = None
    for raw in tails:
        value = C10Tail(raw).record
        if value["kind"] == "source" and _matches(value["body"]["request"]["identity"], request):
            latest = value["body"]["request"]
    require(latest is not None, "domain_enrollment_conflict")
    require(
        latest["after"]["phase"] == "planned"
        and latest["after"]["plan_sha256"] == request["identity"]["plan_sha256"],
        "domain_enrollment_conflict",
    )


def fold_source(authority, current, tail, sources, grants):
    """Recompute source reserve continuity and cumulative positive row charges."""
    body = tail.record["body"]
    request = SourceRequest.from_record(body["request"]).record
    identity, action = request["identity"], request["transition"]
    require(
        identity["deployment_id"] == authority.record["identity"]["deployment_id"],
        "domain_enrollment_scope",
    )
    if identity["operation_kind"] in ("application_allocation", "project_partition", "c10_funding"):
        require(
            identity["environment_id"] == authority.record["identity"]["environment_id"],
            "domain_enrollment_scope",
        )
    require(request["source_before_sha256"] == current["source_sha256"], "domain_enrollment_cas")
    require(current["state"] != "closed" or action == "refuse", "domain_enrollment_closed")
    key = source_key(identity)
    if action == "admit":
        require(key not in sources, "domain_enrollment_conflict")
        require(body["previous_source_tail_sha256"] is None and body["reserve_before"] is None)
        before = None
        after = initial_reserve(identity, request["after"])
    else:
        require(key in sources, "domain_enrollment_conflict")
        prior = sources[key]
        original = prior.record["body"]["request"]
        require(
            original["identity"] == identity
            and original["after"] == request["before"]
            and body["previous_source_tail_sha256"] == prior.digest,
            "domain_enrollment_conflict",
        )
        before = prior.record["body"]["reserve_after"]
        require(body["reserve_before"] == before, "domain_enrollment_capacity")
        after = consume(request, before)
        if action == "refuse":
            require(
                not any(
                    _matches(identity, grant.record["body"]["request"])
                    and grant.record["body"]["request"]["after"]["state"]
                    in ("claimed", "unknown", "completed")
                    for grant in grants.values()
                ),
                "domain_enrollment_conflict",
            )
    require(body["reserve_after"] == after, "domain_enrollment_capacity")
    aggregate = dict(current["reserves"])
    for name, target in _SOURCE_RESERVE_MAP.items():
        aggregate[target] += after[name] - (before[name] if before else 0)
    rows, bytes_ = changes_growth(request["changes"])
    result = _head(
        authority,
        current["state"],
        current["inventory_sha256"],
        request["source_after_sha256"],
        current["source_rows"] + rows,
        current["source_bytes"] + bytes_,
        tail,
        current["c10_grant_count"],
        aggregate,
        len(sources) + (action == "admit"),
    )
    sources[key] = tail
    return result.record


def plan_source_transition(
    *,
    authority,
    head,
    tail_anchor,
    request,
    previous_source_tail,
    operations,
    tails,
    retained_transition_tail=None,
):
    validate_history(authority=authority, head=head, operations=operations, tails=tails)
    require(tails[-1] == tail_anchor, "domain_enrollment_cas")
    current = _current(authority, head, tail_anchor)
    parsed = SourceRequest.from_record(request)
    value = parsed.record
    if retained_transition_tail is not None:
        require(retained_transition_tail in tails, "domain_enrollment_cas")
        retained = C10Tail(retained_transition_tail)
        require(
            retained.record["kind"] == "source" and retained.record["body"]["request"] == value,
            "domain_enrollment_conflict",
        )
        return _plan(head, head, (), _receipt(retained).canonical_bytes, replay=True)
    sources, grants = {}, {}
    for raw in tails:
        retained = C10Tail(raw)
        body = retained.record["body"]
        if retained.record["kind"] == "source":
            sources[source_key(body["request"]["identity"])] = retained
        elif retained.record["kind"] == "c10":
            grants[grant_key(body["request"]["identity"])] = retained
    key = source_key(value["identity"])
    if value["transition"] == "admit":
        require(previous_source_tail is None and key not in sources, "domain_enrollment_conflict")
        before, after, previous = None, initial_reserve(value["identity"], value["after"]), None
    else:
        require(
            key in sources and sources[key].canonical_bytes == previous_source_tail,
            "domain_enrollment_cas",
        )
        before = sources[key].record["body"]["reserve_after"]
        after, previous = consume(value, before), sources[key].digest
    tail = _tail(
        authority,
        "source",
        current["tail_sequence"] + 1,
        current["tail_sha256"],
        dict(
            request=value,
            request_sha256=parsed.digest,
            previous_source_tail_sha256=previous,
            reserve_before=before,
            reserve_after=after,
        ),
    )
    result = fold_source(authority, current, tail, sources, grants)
    return _plan(
        head,
        C10Head.from_record(result).canonical_bytes,
        (tail.canonical_bytes,),
        _receipt(tail).canonical_bytes,
    )
