"""Pure current enrollment/C10/source plans and complete-history checks; no runtime authority.

Head/tail CAS values are data for a future authoritative writer. That writer
must independently establish source originals, membership and actual growth.
"""

from __future__ import annotations

from dataclasses import dataclass

from ai_support.deployment_control.domain_enrollment_authority import EnrollmentAuthorityRecord

from .c10_tail_records import (
    GROWTH_FIELDS,
    HEAD_RESERVES,
    MODEL_PROFILE,
    SNAPSHOT_FIELDS,
    C10Head,
    C10Operation,
    C10Receipt,
    C10Request,
    C10Tail,
    authority_record,
    check_reserve,
    grant_key,
)
from .c10_tail_records import completion_reserve as completion_reserve
from .enrollment_records import (
    CLOSE_BYTES,
    CLOSE_ROWS,
    HEAD_BYTES,
    MAX_BYTES,
    MAX_ROWS,
    RECORD_BYTES,
    EnrollmentCommand,
    closed,
    digest,
    encode,
    natural,
    require,
    sha,
)

_RESERVE_MAP = {
    "tail_rows": "c10_tail_rows",
    "completion_rows": "c10_completion_rows",
    "completion_bytes": "c10_completion_bytes",
    "source_growth_rows": "c10_source_growth_rows",
    "source_growth_bytes": "c10_source_growth_bytes",
    "qualification_rows": "c10_qualification_rows",
    "qualification_bytes": "c10_qualification_bytes",
    "operation_growth_bytes": "c10_operation_growth_bytes",
}
_SOURCE_RESERVE_MAP = {
    "tail_rows": "source_tail_rows",
    "plan_rows": "source_plan_rows",
    "plan_bytes": "source_plan_bytes",
    "refusal_bytes": "source_refusal_bytes",
}
_ZERO_GROWTH = dict.fromkeys(GROWTH_FIELDS, 0)


@dataclass(frozen=True, slots=True)
class C10TailPlan:
    expected_head_sha256: str | None
    expected_tail_sequence: int | None
    expected_tail_sha256: str | None
    head: bytes
    operation_or_none: bytes | None
    appended_tails: tuple[bytes, ...]
    receipt: bytes
    replay: bool


def _authority(authority):
    require(type(authority) is EnrollmentAuthorityRecord, "domain_enrollment_scope")
    authority_record(authority.record)
    return authority.record


def _scope(authority, identity):
    require(
        identity["deployment_id"] == authority.record["identity"]["deployment_id"],
        "domain_enrollment_scope",
    )


def _command(authority, command, action):
    require(type(command) is EnrollmentCommand)
    value = command.record
    require(value["action"] == action)
    require(
        value["enrollment_id"] == authority.record["enrollment_id"]
        and value["authority_sha256"] == authority.digest,
        "domain_enrollment_scope",
    )
    return value


def _current(authority, head, tail_anchor):
    _authority(authority)
    current = C10Head(head)
    anchor = C10Tail(tail_anchor)
    h, t = current.record, anchor.record
    require(h["authority_sha256"] == authority.digest, "domain_enrollment_scope")
    require(
        t["enrollment_id"] == authority.record["enrollment_id"]
        and t["authority_sha256"] == authority.digest,
        "domain_enrollment_scope",
    )
    require(
        h["tail_sequence"] == t["sequence"] and h["tail_sha256"] == anchor.digest,
        "domain_enrollment_cas",
    )
    return h


def _tail(authority, kind, sequence, predecessor, body):
    return C10Tail.from_record(
        dict(
            schema_version=3,
            kind=kind,
            sequence=sequence,
            predecessor_sha256=predecessor,
            enrollment_id=authority.record["enrollment_id"],
            authority_sha256=authority.digest,
            body=body,
        )
    )


def _receipt(tail):
    value = tail.record
    body = value["body"]
    kind = body["request"]["action" if value["kind"] == "enrollment" else "transition"]
    return C10Receipt.from_record(
        dict(
            schema_version=3,
            kind=kind,
            enrollment_id=value["enrollment_id"],
            authority_sha256=value["authority_sha256"],
            sequence=value["sequence"],
            tail_sha256=tail.digest,
            request_sha256=body["request_sha256"],
            qualified_for_runtime=False,
        )
    )


def _operation(command, tail):
    return C10Operation.from_record(
        dict(
            schema_version=3,
            request=command.record,
            request_sha256=command.digest,
            receipt=_receipt(tail).record,
        )
    )


def _enrollment_body(command, state, inventory, rows, bytes_):
    target = 1 if state == "enrolled" else 2
    return dict(
        request=command.record,
        request_sha256=command.digest,
        before_revision=target - 1,
        before_fence=target - 1,
        revision=target,
        fence=target,
        state=state,
        inventory_sha256=inventory,
        source_rows=rows,
        source_bytes=bytes_,
    )


def _c10_body(request, previous, before, after):
    return dict(
        request=request.record,
        request_sha256=request.digest,
        previous_grant_tail_sha256=previous,
        reserve_before=before,
        reserve_after=after,
    )


def _aggregate(reserves):
    result = dict.fromkeys(HEAD_RESERVES, 0)
    for reserve in reserves:
        for name, target in _RESERVE_MAP.items():
            result[target] += reserve[name]
    return result


def _head(
    authority,
    state,
    inventory,
    source_hash,
    source_rows,
    source_bytes,
    tail,
    count,
    reserves,
    source_count,
):
    operations = 1 if state == "enrolled" else 2
    reserves = dict(reserves)
    reserves.update(
        close_rows=CLOSE_ROWS if operations == 1 else 0,
        close_bytes=CLOSE_BYTES if operations == 1 else 0,
    )
    sequence = tail.record["sequence"]
    return C10Head.from_record(
        dict(
            schema_version=3,
            authority=authority.record,
            authority_sha256=authority.digest,
            state=state,
            revision=operations,
            fence=operations,
            inventory_sha256=inventory,
            source_sha256=source_hash,
            tail_sequence=sequence,
            tail_sha256=tail.digest,
            c10_grant_count=count,
            source_operation_count=source_count,
            source_rows=source_rows,
            source_bytes=source_bytes,
            metadata_rows=1 + operations + sequence,
            metadata_bytes=HEAD_BYTES + RECORD_BYTES * (operations + sequence),
            reserves=reserves,
        )
    )


def _edge(request):
    """One legal new transition; exact replay is handled before edge admission."""
    action, before, after = (request[k] for k in ("transition", "before", "after"))
    require(action != "bind")
    require(
        after["reservation_revision"] == before["reservation_revision"] + 1,
        "domain_enrollment_conflict",
    )
    changed = {k for k in SNAPSHOT_FIELDS if before[k] != after[k]}
    base = {"reservation_revision", "state"}
    if action == "hold":
        require(
            before["state"] == "issued"
            and before["reservation_revision"] == 1
            and before["revoked_at"] is None
            and after["state"] == "held"
        )
        allowed = base | {"reservation_request_sha256", "reservation_operation_id"}
    elif action == "claim":
        require(
            before["state"] == "held"
            and before["reservation_revision"] == 2
            and before["revoked_at"] is None
            and after["state"] == "claimed"
        )
        allowed = base | {"attempt_id", "claim_record_sha256", "operation_send_claimed_at"}
    elif action == "unknown":
        require(before["state"] == "claimed" and after["state"] == "unknown")
        allowed = base
    elif action == "complete":
        require(
            before["state"] in ("claimed", "unknown")
            and before["revoked_at"] is None
            and after["state"] == "completed"
        )
        require(request["identity"]["profile"] == MODEL_PROFILE)
        require(after["completion_terminal_revision"] == after["reservation_revision"])
        allowed = base | {
            "completion_record_sha256",
            "report_sha256",
            "artifacts_sha256",
            "completion_terminal_revision",
            "settled_cost_microunits",
        }
    else:
        require(
            action == "revoke"
            and before["state"] == after["state"]
            and before["revoked_at"] is None
            and after["revoked_at"] is not None
        )
        allowed = {"reservation_revision", "revoked_at"}
    require(changed <= allowed, "domain_enrollment_conflict")


def _consume(request, reserve):
    after = dict(reserve)
    growth = request["growth"]
    action = request["transition"]
    if action == "complete":
        require(
            growth["qualification_rows"] == 1 and growth["qualification_bytes"] > 0,
            "domain_enrollment_capacity",
        )
    else:
        require(growth["qualification_rows"] == growth["qualification_bytes"] == 0)
    require(
        growth["operation_bytes"] == 0
        or (
            request["identity"]["profile"] == MODEL_PROFILE
            and action in ("claim", "unknown", "complete")
        )
    )
    after["tail_rows"] -= 1
    for suffix in ("rows", "bytes"):
        after["completion_" + suffix] -= growth["completion_" + suffix]
        after["source_growth_" + suffix] -= growth["additional_" + suffix]
    for field, growth_field in (
        ("qualification_rows", "qualification_rows"),
        ("qualification_bytes", "qualification_bytes"),
        ("operation_growth_bytes", "operation_bytes"),
    ):
        after[field] -= growth[growth_field]
    check_reserve(request["identity"], request["after"], after, request["qualification_binding"])
    return after


def _previous(authority, previous, request, head):
    prior = C10Tail(previous)
    value = prior.record
    require(
        value["kind"] == "c10"
        and value["authority_sha256"] == authority.digest
        and value["enrollment_id"] == authority.record["enrollment_id"],
        "domain_enrollment_scope",
    )
    require(value["sequence"] <= head["tail_sequence"], "domain_enrollment_cas")
    body = value["body"]
    require(
        body["request"]["identity"] == request["identity"]
        and body["request"]["after"] == request["before"]
        and body["request"]["qualification_binding"] == request["qualification_binding"],
        "domain_enrollment_conflict",
    )
    return prior


def _plan(old_head, new_head, tails, receipt, operation=None, *, replay=False):
    old = C10Head(old_head).record if old_head is not None else None
    return C10TailPlan(
        digest(old_head) if old else None,
        old["tail_sequence"] if old else None,
        old["tail_sha256"] if old else None,
        new_head,
        operation,
        tuple(tails),
        receipt,
        replay,
    )


def plan_enroll(*, authority, command, source_footprint, bindings):
    _authority(authority)
    _command(authority, command, "enroll")
    closed(source_footprint, ("sha256", "rows", "bytes"))
    sha(source_footprint["sha256"])
    natural(source_footprint["rows"], MAX_ROWS)
    natural(source_footprint["bytes"], MAX_BYTES)
    require(type(bindings) in (tuple, list) and len(bindings) <= 1024)
    prepared, roots, qualifications = {}, {}, {}
    for binding in bindings:
        closed(binding, ("identity", "snapshot", "reserve", "qualification_binding"))
        identity, snapshot, reserve = (binding[k] for k in ("identity", "snapshot", "reserve"))
        check_reserve(identity, snapshot, reserve, binding["qualification_binding"], binding=True)
        _scope(authority, identity)
        key = grant_key(identity)
        require(key not in prepared, "domain_enrollment_conflict")
        _root_policy(roots, identity)
        _qualification_owner(qualifications, identity)
        prepared[key] = C10Request.from_record(
            dict(
                identity=identity,
                qualification_binding=binding["qualification_binding"],
                transition="bind",
                before=None,
                after=snapshot,
                source_before_sha256=source_footprint["sha256"],
                source_after_sha256=source_footprint["sha256"],
                growth=dict(_ZERO_GROWTH),
                bind_reserve=reserve,
            )
        )
    tails, reserves = [], []
    for key in sorted(prepared):
        request = prepared[key]
        reserve = request.record["bind_reserve"]
        tail = _tail(
            authority,
            "c10",
            len(tails) + 1,
            digest(tails[-1]) if tails else None,
            _c10_body(request, None, None, reserve),
        )
        tails.append(tail.canonical_bytes)
        reserves.append(reserve)
    tail = _tail(
        authority,
        "enrollment",
        len(tails) + 1,
        digest(tails[-1]) if tails else None,
        _enrollment_body(
            command,
            "enrolled",
            source_footprint["sha256"],
            source_footprint["rows"],
            source_footprint["bytes"],
        ),
    )
    tails.append(tail.canonical_bytes)
    head = _head(
        authority,
        "enrolled",
        source_footprint["sha256"],
        source_footprint["sha256"],
        source_footprint["rows"],
        source_footprint["bytes"],
        tail,
        len(bindings),
        _aggregate(reserves),
        0,
    )
    return _plan(
        None,
        head.canonical_bytes,
        tails,
        _receipt(tail).canonical_bytes,
        _operation(command, tail).canonical_bytes,
    )


def plan_close(
    *, authority, command, head, tail_anchor, operations, tails, retained_close_operation=None
):
    validate_history(authority=authority, head=head, operations=operations, tails=tails)
    require(tails[-1] == tail_anchor, "domain_enrollment_cas")
    current = _current(authority, head, tail_anchor)
    value = _command(authority, command, "close")
    if retained_close_operation is not None:
        require(retained_close_operation in operations, "domain_enrollment_cas")
        operation = C10Operation(retained_close_operation)
        retained = operation.record
        require(
            current["state"] == "closed" and retained["request"] == value,
            "domain_enrollment_conflict",
        )
        require(
            retained["receipt"]["sequence"] <= current["tail_sequence"], "domain_enrollment_cas"
        )
        return _plan(head, head, (), encode(retained["receipt"]), replay=True)
    require(current["state"] == "enrolled", "domain_enrollment_conflict")
    require(
        value["expected_revision"] == current["revision"]
        and value["expected_fence"] == current["fence"],
        "domain_enrollment_cas",
    )
    tail = _tail(
        authority,
        "enrollment",
        current["tail_sequence"] + 1,
        current["tail_sha256"],
        _enrollment_body(
            command,
            "closed",
            current["inventory_sha256"],
            current["source_rows"],
            current["source_bytes"],
        ),
    )
    result = _head(
        authority,
        "closed",
        current["inventory_sha256"],
        current["source_sha256"],
        current["source_rows"],
        current["source_bytes"],
        tail,
        current["c10_grant_count"],
        current["reserves"],
        current["source_operation_count"],
    )
    return _plan(
        head,
        result.canonical_bytes,
        (tail.canonical_bytes,),
        _receipt(tail).canonical_bytes,
        _operation(command, tail).canonical_bytes,
    )


def plan_c10_transition(
    *,
    authority,
    head,
    tail_anchor,
    request,
    previous_grant_tail,
    operations,
    tails,
    retained_transition_tail=None,
):
    validate_history(authority=authority, head=head, operations=operations, tails=tails)
    require(tails[-1] == tail_anchor, "domain_enrollment_cas")
    current = _current(authority, head, tail_anchor)
    parsed = C10Request.from_record(request)
    value = parsed.record
    _scope(authority, value["identity"])
    action = value["transition"]
    if retained_transition_tail is not None:
        require(retained_transition_tail in tails, "domain_enrollment_cas")
        retained = C10Tail(retained_transition_tail)
        record = retained.record
        require(
            record["kind"] == "c10"
            and record["authority_sha256"] == authority.digest
            and record["enrollment_id"] == authority.record["enrollment_id"],
            "domain_enrollment_scope",
        )
        require(
            record["sequence"] <= current["tail_sequence"] and record["body"]["request"] == value,
            "domain_enrollment_conflict",
        )
        return _plan(head, head, (), _receipt(retained).canonical_bytes, replay=True)
    require(value["source_before_sha256"] == current["source_sha256"], "domain_enrollment_cas")
    if current["state"] == "closed":
        require(action not in ("bind", "hold", "claim"), "domain_enrollment_closed")
    latest = {}
    for raw in tails:
        retained = C10Tail(raw)
        if retained.record["kind"] == "c10":
            original = retained.record["body"]["request"]
            latest[grant_key(original["identity"])] = retained
    key = grant_key(value["identity"])
    if action == "bind":
        require(key not in latest, "domain_enrollment_conflict")
        owners, roots = {}, {}
        for retained in latest.values():
            original = retained.record["body"]["request"]
            _root_policy(roots, original["identity"])
            _qualification_owner(owners, original["identity"])
        _root_policy(roots, value["identity"])
        _qualification_owner(owners, value["identity"])
        require(
            previous_grant_tail is None
            and value["after"]["state"] == "issued"
            and value["after"]["reservation_revision"] == 1
            and value["after"]["revoked_at"] is None
        )
        before, after, previous = None, value["bind_reserve"], None
    else:
        require(
            key in latest and latest[key].canonical_bytes == previous_grant_tail,
            "domain_enrollment_cas",
        )
        if action == "claim":
            from .source_tail_transitions import require_claim_plan

            require_claim_plan(value, tails)
        prior = _previous(authority, previous_grant_tail, value, current)
        _edge(value)
        before = prior.record["body"]["reserve_after"]
        after, previous = _consume(value, before), prior.digest
    aggregate = dict(current["reserves"])
    for name, target in _RESERVE_MAP.items():
        aggregate[target] += after[name] - (before[name] if before else 0)
    tail = _tail(
        authority,
        "c10",
        current["tail_sequence"] + 1,
        current["tail_sha256"],
        _c10_body(parsed, previous, before, after),
    )
    growth = value["growth"]
    rows = sum(growth[k] for k in GROWTH_FIELDS if k.endswith("rows"))
    bytes_ = sum(growth[k] for k in GROWTH_FIELDS if k.endswith("bytes"))
    result = _head(
        authority,
        current["state"],
        current["inventory_sha256"],
        value["source_after_sha256"],
        current["source_rows"] + rows,
        current["source_bytes"] + bytes_,
        tail,
        current["c10_grant_count"] + (action == "bind"),
        aggregate,
        current["source_operation_count"],
    )
    return _plan(
        head, result.canonical_bytes, (tail.canonical_bytes,), _receipt(tail).canonical_bytes
    )


def _qualification_owner(owners, identity):
    if identity["profile"] != MODEL_PROFILE:
        return
    # The original qualification relation has a global UNIQUE operation_id.
    key = identity["operation_id"]
    owner = grant_key(identity)
    require(key not in owners or owners[key] == owner, "domain_enrollment_conflict")
    owners[key] = owner


def _root_policy(roots, identity):
    # Root ownership is deployment/root, not environment/root.
    key = (identity["deployment_id"], identity["root_ledger_id"])
    require(
        key not in roots or roots[key] == identity["tenant_policy_sha256"],
        "domain_enrollment_conflict",
    )
    roots[key] = identity["tenant_policy_sha256"]


def validate_history(*, authority, head, operations, tails):
    """Fold all retained originals, independently of the planner entry points.

    This checks internal correspondence, not that supplied records were ever
    persisted or that source hashes/growth identify real database observations.
    """
    _authority(authority)
    final = C10Head(head)
    require(final.record["authority_sha256"] == authority.digest, "domain_enrollment_scope")
    require(type(operations) in (tuple, list) and 1 <= len(operations) <= 2)
    require(type(tails) in (tuple, list) and 1 <= len(tails) <= MAX_ROWS)
    ops = [C10Operation(raw) for raw in operations]
    require([op.record["request"]["action"] for op in ops] == ["enroll", "close"][: len(ops)])
    require(
        len({op.record["request"]["operation_id"] for op in ops}) == len(ops),
        "domain_enrollment_conflict",
    )
    latest, roots, seen_edges, seen_revisions = {}, {}, set(), set()
    sources, qualifications = {}, {}
    initial_keys, initial_hash = [], None
    current, previous, operation_index = None, None, 0
    for sequence, raw in enumerate(tails, 1):
        tail = C10Tail(raw)
        value, body = tail.record, tail.record["body"]
        require(
            value["sequence"] == sequence and value["predecessor_sha256"] == previous,
            "domain_enrollment_cas",
        )
        require(
            value["authority_sha256"] == authority.digest
            and value["enrollment_id"] == authority.record["enrollment_id"],
            "domain_enrollment_scope",
        )
        request = body["request"]
        if value["kind"] == "enrollment":
            require(operation_index < len(ops))
            op = ops[operation_index]
            require(
                op.record["request"] == request and op.record["receipt"] == _receipt(tail).record,
                "domain_enrollment_conflict",
            )
            if current is None:
                require(request["action"] == "enroll" and initial_keys == sorted(initial_keys))
                require(initial_hash is None or initial_hash == body["inventory_sha256"])
                current = _head(
                    authority,
                    "enrolled",
                    body["inventory_sha256"],
                    body["inventory_sha256"],
                    body["source_rows"],
                    body["source_bytes"],
                    tail,
                    len(latest),
                    _aggregate(t.record["body"]["reserve_after"] for t in latest.values()),
                    0,
                ).record
            else:
                require(current["state"] == "enrolled" and request["action"] == "close")
                require(
                    body["inventory_sha256"] == current["inventory_sha256"]
                    and body["source_rows"] == current["source_rows"]
                    and body["source_bytes"] == current["source_bytes"]
                )
                current = _head(
                    authority,
                    "closed",
                    current["inventory_sha256"],
                    current["source_sha256"],
                    current["source_rows"],
                    current["source_bytes"],
                    tail,
                    len(latest),
                    current["reserves"],
                    len(sources),
                ).record
            operation_index += 1
        elif value["kind"] == "source":
            require(current is not None)
            from .source_tail_transitions import fold_source

            current = fold_source(authority, current, tail, sources, latest)
        else:
            identity, action = request["identity"], request["transition"]
            _scope(authority, identity)
            key = grant_key(identity)
            _root_policy(roots, identity)
            _qualification_owner(qualifications, identity)
            edge, revision = (key, action), (key, request["after"]["reservation_revision"])
            require(
                edge not in seen_edges and revision not in seen_revisions,
                "domain_enrollment_conflict",
            )
            seen_edges.add(edge)
            seen_revisions.add(revision)
            if action == "bind":
                require(key not in latest and len(latest) < 1024, "domain_enrollment_conflict")
                if current is None:
                    require(
                        request["growth"] == _ZERO_GROWTH
                        and request["source_before_sha256"] == request["source_after_sha256"]
                    )
                    initial_keys.append(key)
                    if initial_hash is None:
                        initial_hash = request["source_before_sha256"]
                    require(initial_hash == request["source_before_sha256"])
                else:
                    require(
                        current["state"] == "enrolled"
                        and request["after"]["state"] == "issued"
                        and request["after"]["reservation_revision"] == 1
                        and request["after"]["revoked_at"] is None
                    )
            else:
                require(current is not None and key in latest)
                prior = latest[key]
                require(
                    body["previous_grant_tail_sha256"] == prior.digest
                    and identity == prior.record["body"]["request"]["identity"]
                    and request["before"] == prior.record["body"]["request"]["after"]
                    and request["qualification_binding"]
                    == prior.record["body"]["request"]["qualification_binding"],
                    "domain_enrollment_conflict",
                )
                require(body["reserve_before"] == prior.record["body"]["reserve_after"])
                if action == "claim":
                    from .source_tail_transitions import require_claim_plan

                    require_claim_plan(request, [t.canonical_bytes for t in sources.values()])
                _edge(request)
                require(
                    body["reserve_after"] == _consume(request, body["reserve_before"]),
                    "domain_enrollment_capacity",
                )
            latest[key] = tail
            if current is not None:
                require(
                    request["source_before_sha256"] == current["source_sha256"],
                    "domain_enrollment_cas",
                )
                require(
                    current["state"] != "closed" or action not in ("bind", "hold", "claim"),
                    "domain_enrollment_closed",
                )
                growth = request["growth"]
                rows = sum(growth[k] for k in GROWTH_FIELDS if k.endswith("rows"))
                bytes_ = sum(growth[k] for k in GROWTH_FIELDS if k.endswith("bytes"))
                current = _head(
                    authority,
                    current["state"],
                    current["inventory_sha256"],
                    request["source_after_sha256"],
                    current["source_rows"] + rows,
                    current["source_bytes"] + bytes_,
                    tail,
                    len(latest),
                    {
                        **current["reserves"],
                        **{
                            target: sum(
                                t.record["body"]["reserve_after"][name] for t in latest.values()
                            )
                            for name, target in _RESERVE_MAP.items()
                        },
                    },
                    len(sources),
                ).record
        previous = tail.digest
    require(
        current is not None
        and operation_index == len(ops)
        and encode(current, HEAD_BYTES) == final.canonical_bytes,
        "domain_enrollment_conflict",
    )
