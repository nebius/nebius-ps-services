"""Synthetic current history/transition arithmetic, without custody or SQL evidence."""

from copy import deepcopy
from dataclasses import replace

import pytest
from tests.fixtures.domain_enrollment import authority, command
from tests.unit.test_c10_tail_records import (
    bind_request,
    binding,
    identity,
    qualification,
    snapshot,
)

from ai_support.domain_budgets.c10_tail_records import (
    GROWTH_FIELDS,
    C10Head,
    C10Operation,
    C10Receipt,
    C10Tail,
    capacity_totals,
    grant_key,
)
from ai_support.domain_budgets.c10_tail_transitions import (
    C10TailPlan,
    plan_c10_transition,
    plan_close,
    plan_enroll,
    validate_history,
)
from ai_support.domain_budgets.enrollment_records import (
    HEAD_BYTES,
    MAX_BYTES,
    MAX_ROWS,
    RECORD_BYTES,
    EnrollmentError,
    digest,
    encode,
)


class History:
    """Test-owned collection of inert plans, never a persistence adapter."""

    def __init__(self, bindings=(), source=None):
        self.authority = authority()
        self.plan = plan_enroll(
            authority=self.authority,
            command=command(self.authority),
            source_footprint=source or dict(sha256="f" * 64, rows=10, bytes=1000),
            bindings=bindings,
        )
        self.tails = list(self.plan.appended_tails)
        self.operations = [self.plan.operation_or_none]
        self.latest = {}
        for raw in self.tails:
            tail = C10Tail(raw).record
            if tail["kind"] == "c10":
                self.latest[grant_key(tail["body"]["request"]["identity"])] = raw

    @property
    def head(self):
        return C10Head(self.plan.head).record

    def validate(self):
        validate_history(
            authority=self.authority,
            head=self.plan.head,
            operations=self.operations,
            tails=self.tails,
        )

    def request(self, action, ident=None, **growth):
        ident = ident or identity()
        if action == "bind":
            req = bind_request(ident)
        else:
            before = C10Tail(self.latest[grant_key(ident)]).record["body"]["request"]["after"]
            after = dict(before, reservation_revision=before["reservation_revision"] + 1)
            if action == "revoke":
                after["revoked_at"] = "2026-12-13T00:00:00.000000Z"
            elif action == "unknown":
                after["state"] = "unknown"
            else:
                state = dict(hold="held", claim="claimed", complete="completed")[action]
                after = snapshot(ident, state, revision=after["reservation_revision"])
                if action == "complete":
                    after["completion_terminal_revision"] = after["reservation_revision"]
            req = dict(
                identity=ident,
                qualification_binding=qualification(ident),
                transition=action,
                before=before,
                after=after,
                source_before_sha256=self.head["source_sha256"],
                source_after_sha256="0" * 64,
                growth=dict.fromkeys(GROWTH_FIELDS, 0),
                bind_reserve=None,
            )
        req["source_before_sha256"] = self.head["source_sha256"]
        req["source_after_sha256"] = digest(
            encode([len(self.tails), action, ident["verification_id"]])
        )
        if action == "complete":
            req["growth"].update(qualification_rows=1, qualification_bytes=1)
        req["growth"].update(growth)
        return req

    def transition(self, action, ident=None, request=None, **growth):
        ident = ident or identity()
        if action == "claim" and self.head["state"] == "enrolled":
            from tests.unit.test_source_tail_transitions import ensure_plan

            ensure_plan(self, ident)
        request = request or self.request(action, ident, **growth)
        old = self.plan
        plan = plan_c10_transition(
            authority=self.authority,
            operations=self.operations,
            tails=self.tails,
            head=old.head,
            tail_anchor=self.tails[-1],
            request=request,
            previous_grant_tail=self.latest.get(grant_key(ident)),
        )
        assert plan.expected_head_sha256 == digest(old.head)
        assert plan.expected_tail_sequence == self.head["tail_sequence"]
        assert plan.expected_tail_sha256 == digest(self.tails[-1])
        self.plan = plan
        self.tails.extend(plan.appended_tails)
        self.latest[grant_key(ident)] = self.tails[-1]
        self.validate()
        return plan

    def close(self):
        self.plan = plan_close(
            authority=self.authority,
            operations=self.operations,
            tails=self.tails,
            command=command(self.authority, "close"),
            head=self.plan.head,
            tail_anchor=self.tails[-1],
        )
        self.tails.extend(self.plan.appended_tails)
        self.operations.append(self.plan.operation_or_none)
        self.validate()
        return self.plan


def test_distinct_current_plan_has_initial_absence_and_sorted_binding_tails_before_enroll():
    first, second = identity("b", "second-environment"), identity("a")
    history = History([binding(first), binding(second)])
    assert type(history.plan) is C10TailPlan
    assert (
        history.plan.expected_head_sha256
        is history.plan.expected_tail_sequence
        is history.plan.expected_tail_sha256
        is None
    )
    assert [C10Tail(t).record["kind"] for t in history.tails] == ["c10", "c10", "enrollment"]
    assert [
        grant_key(C10Tail(t).record["body"]["request"]["identity"]) for t in history.tails[:-1]
    ] == sorted((grant_key(first), grant_key(second)))
    assert history.head["c10_grant_count"] == 2
    assert history.head["metadata_rows"] == 5
    assert C10Receipt(history.plan.receipt).record["tail_sha256"] == digest(history.tails[-1])
    assert C10Operation(history.operations[0]).record["request"]["schema_version"] == 1
    history.validate()


@pytest.mark.parametrize("state", ("issued", "held", "claimed", "unknown", "completed"))
@pytest.mark.parametrize("revoked", (False, True))
def test_enrollment_can_bind_retained_states_and_revisions(state, revoked):
    ident = identity()
    item = binding(ident, snapshot(ident, state, revoked=revoked, revision=99))
    h = History([item])
    assert C10Tail(h.tails[0]).record["body"]["request"]["after"] == item["snapshot"]
    h.validate()


def test_full_lifecycle_interleaving_more_tails_than_operation_rows_and_postclose_terminal():
    a, b = identity(), identity("two", "other-environment")
    h = History([binding(a), binding(b)])
    h.transition("hold", a, completion_bytes=10, additional_rows=1, additional_bytes=20)
    h.transition("hold", b)
    h.transition("claim", a, completion_bytes=100)
    h.transition("claim", b)
    h.transition("unknown", a)
    h.close()
    h.transition("complete", a, completion_rows=1, completion_bytes=1000)
    h.transition("complete", b, completion_rows=1, completion_bytes=1000)
    h.transition("revoke", a, completion_bytes=1)
    assert h.head["revision"] == h.head["fence"] == 2
    assert len(h.operations) == 2 and len(h.tails) == 16
    assert h.head["inventory_sha256"] == "f" * 64
    assert h.head["source_sha256"] != "f" * 64
    assert h.head["source_rows"] == 21 and h.head["source_bytes"] == 3139
    assert h.head["metadata_rows"] == 1 + 2 + len(h.tails)
    assert h.head["metadata_bytes"] == HEAD_BYTES + RECORD_BYTES * (2 + len(h.tails))


@pytest.mark.parametrize("action", ("hold", "claim", "unknown", "complete", "revoke"))
def test_exact_replay_after_intervening_tails_preserves_all_bytes_and_costs(action):
    h = History([binding()])
    order = ["hold", "claim", "unknown", "complete", "revoke"]
    for step in order[: order.index(action)]:
        h.transition(step)
    original = h.transition(action)
    retained = original.appended_tails[0]
    req = C10Tail(retained).record["body"]["request"]
    h.close()
    replay = plan_c10_transition(
        authority=h.authority,
        operations=h.operations,
        tails=h.tails,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=req,
        previous_grant_tail=h.latest[grant_key(identity())],
        retained_transition_tail=retained,
    )
    assert replay.replay and replay.head == h.plan.head and replay.appended_tails == ()
    assert replay.operation_or_none is None and replay.receipt == original.receipt
    changed = deepcopy(req)
    changed["source_after_sha256"] = "9" * 64
    with pytest.raises(EnrollmentError):
        plan_c10_transition(
            authority=h.authority,
            operations=h.operations,
            tails=h.tails,
            head=h.plan.head,
            tail_anchor=h.tails[-1],
            request=changed,
            previous_grant_tail=None,
            retained_transition_tail=retained,
        )


def test_close_replay_after_terminal_tail_and_alias_refusal():
    h = History([binding()])
    closed = h.close()
    h.transition("revoke")
    replay = plan_close(
        authority=h.authority,
        operations=h.operations,
        tails=h.tails,
        command=command(h.authority, "close"),
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        retained_close_operation=closed.operation_or_none,
    )
    assert replay.replay and replay.receipt == closed.receipt and replay.head == h.plan.head
    assert replay.appended_tails == () and replay.operation_or_none is None
    with pytest.raises(EnrollmentError):
        plan_close(
            authority=h.authority,
            operations=h.operations,
            tails=h.tails,
            command=command(h.authority, "close", operation_id="alias"),
            head=h.plan.head,
            tail_anchor=h.tails[-1],
            retained_close_operation=closed.operation_or_none,
        )


@pytest.mark.parametrize("action,state", (("bind", None), ("hold", "issued"), ("claim", "held")))
def test_close_refuses_new_acquisition(action, state):
    h = History([] if state is None else [binding(snap=snapshot(state=state))])
    h.close()
    with pytest.raises(EnrollmentError, match="domain_enrollment_closed"):
        h.transition(action)


@pytest.mark.parametrize(
    "action,state",
    (("hold", "issued"), ("claim", "held"), ("complete", "claimed"), ("complete", "unknown")),
)
def test_revocation_blocks_acquisition_and_completion(action, state):
    h = History([binding(snap=snapshot(state=state, revoked=True))])
    with pytest.raises(EnrollmentError):
        h.transition(action)


def test_unknown_after_revocation_preserves_originals_and_never_refunds():
    h = History([binding(snap=snapshot(state="claimed"))])
    h.transition("revoke")
    before = h.head
    h.transition("unknown")
    after = h.head
    assert after["reserves"]["c10_completion_bytes"] == before["reserves"]["c10_completion_bytes"]
    assert after["reserves"]["c10_tail_rows"] == before["reserves"]["c10_tail_rows"] - 1
    assert C10Tail(h.tails[-1]).record["body"]["request"]["after"]["revoked_at"] is not None
    with pytest.raises(EnrollmentError):
        h.transition("unknown")


@pytest.mark.parametrize(
    "growth",
    (
        {"completion_rows": 2},
        {"additional_rows": 9},
        {"additional_bytes": 4097},
        {"completion_bytes": 50_000_000},
        {"ordinary_rows": 1},
    ),
)
def test_grant_cannot_borrow_other_grants_reserves_or_ordinary_capacity(growth):
    h = History([binding(), binding(identity("two"))])
    with pytest.raises(EnrollmentError):
        h.transition("hold", **growth)


def test_growth_transfers_only_source_counters_and_preserves_unused_slack():
    h = History([binding()])
    before = h.head
    h.transition("hold", additional_rows=2, additional_bytes=30, completion_bytes=20)
    after = h.head
    assert after["source_rows"] - before["source_rows"] == 2
    assert after["source_bytes"] - before["source_bytes"] == 50
    assert after["metadata_rows"] - before["metadata_rows"] == 1
    assert after["metadata_bytes"] - before["metadata_bytes"] == RECORD_BYTES
    assert capacity_totals(after) == capacity_totals(before)
    assert (
        after["reserves"]["c10_completion_bytes"] == before["reserves"]["c10_completion_bytes"] - 20
    )


def test_later_issued_bind_charges_source_and_new_liabilities():
    h = History()
    before = h.head
    h.transition("bind", ordinary_rows=3, ordinary_bytes=150)
    assert h.head["source_rows"] == before["source_rows"] + 3
    assert h.head["source_bytes"] == before["source_bytes"] + 150
    assert h.head["metadata_rows"] == before["metadata_rows"] + 1
    assert h.head["c10_grant_count"] == 1
    assert h.head["reserves"]["c10_tail_rows"] == 5
    req = bind_request(identity("held"), snapshot(identity("held"), "held"))
    req["source_before_sha256"] = h.head["source_sha256"]
    with pytest.raises(EnrollmentError):
        h.transition("bind", ident=identity("held"), request=req)


def test_close_at_both_capacity_maxima_uses_reserved_budget_without_rescan():
    zero = History()
    rows, bytes_ = capacity_totals(zero.head)
    h = History(
        source=dict(sha256="f" * 64, rows=10 + MAX_ROWS - rows, bytes=1000 + MAX_BYTES - bytes_)
    )
    assert capacity_totals(h.head) == (MAX_ROWS, MAX_BYTES)
    reserves = dict(h.head["reserves"])
    h.close()
    assert capacity_totals(h.head)[0] == MAX_ROWS
    assert capacity_totals(h.head)[1] < MAX_BYTES
    for name in reserves:
        if name.startswith("c10_"):
            assert h.head["reserves"][name] == reserves[name]


@pytest.mark.parametrize("dimension", ("rows", "bytes"))
def test_capacity_maxima_are_independent(dimension):
    initial = History()
    rows, bytes_ = capacity_totals(initial.head)
    source = dict(sha256="f" * 64, rows=10, bytes=1000)
    source[dimension] += (MAX_ROWS - rows if dimension == "rows" else MAX_BYTES - bytes_) + 1
    with pytest.raises(EnrollmentError, match="domain_enrollment_capacity"):
        History(source=source)


@pytest.mark.parametrize(
    "mutation",
    (
        "anchor",
        "source",
        "before",
        "identity",
        "hashswap",
        "original",
        "revision",
        "state",
        "negative",
    ),
)
def test_transition_cas_identity_originals_and_edge_controls(mutation):
    h = History([binding(snap=snapshot(state="claimed"))])
    req = h.request("unknown")
    anchor = h.tails[-1]
    if mutation == "anchor":
        anchor = h.tails[0]
    elif mutation == "source":
        req["source_before_sha256"] = "5" * 64
    elif mutation == "before":
        req["before"]["reservation_revision"] += 1
    elif mutation == "identity":
        req["identity"]["verification_id"] = "alias"
    elif mutation == "hashswap":
        req["identity"]["grant_record_sha256"], req["identity"]["grant_sha256"] = (
            req["identity"]["grant_sha256"],
            req["identity"]["grant_record_sha256"],
        )
    elif mutation == "original":
        req["after"]["claim_record_sha256"] = "8" * 64
    elif mutation == "revision":
        req["after"]["reservation_revision"] += 1
    elif mutation == "state":
        req["after"]["state"] = "claimed"
    else:
        req["growth"]["additional_bytes"] = -1
    with pytest.raises(EnrollmentError):
        plan_c10_transition(
            authority=h.authority,
            operations=h.operations,
            tails=h.tails,
            head=h.plan.head,
            tail_anchor=anchor,
            request=req,
            previous_grant_tail=h.tails[0],
        )


@pytest.mark.parametrize(
    "mutation", ("drop", "duplicate", "reorder", "head", "operation", "refund", "chain", "source")
)
def test_full_history_detects_tampered_correspondence_and_accounting(mutation):
    h = History([binding()])
    h.transition("hold")
    h.transition("claim")
    h.transition("unknown")
    h.close()
    tails, ops, head = list(h.tails), list(h.operations), h.plan.head
    if mutation == "drop":
        tails.pop(1)
    elif mutation == "duplicate":
        tails.append(tails[-1])
    elif mutation == "reorder":
        tails[0], tails[1] = tails[1], tails[0]
    elif mutation == "head":
        record = C10Head(head).record
        record["source_bytes"] += 1
        head = C10Head.from_record(record).canonical_bytes
    elif mutation == "operation":
        ops.reverse()
    else:
        index = next(
            i
            for i, raw in enumerate(tails)
            if C10Tail(raw).record["kind"] == "c10"
            and C10Tail(raw).record["body"]["request"]["transition"] == "unknown"
        )
        record = C10Tail(tails[index]).record
        if mutation == "refund":
            record["body"]["reserve_after"]["completion_bytes"] -= 1
        elif mutation == "chain":
            record["predecessor_sha256"] = "8" * 64
        else:
            record["body"]["request"]["source_before_sha256"] = "8" * 64
            record["body"]["request_sha256"] = digest(encode(record["body"]["request"]))
        tails[index] = encode(record)
    with pytest.raises(EnrollmentError):
        validate_history(authority=h.authority, head=head, operations=ops, tails=tails)


def test_same_grant_duplicate_binding_and_cross_environment_root_policy_rules():
    with pytest.raises(EnrollmentError):
        History([binding(), binding()])
    other = identity("two", "other")
    h = History([binding(), binding(other)])
    h.validate()
    other["tenant_policy_sha256"] = "9" * 64
    with pytest.raises(EnrollmentError):
        History([binding(), binding(other)])


@pytest.mark.parametrize("domain", ("knowledge_db", "memory_db"))
def test_only_application_domain_authority(domain):
    purpose = authority(domain)
    with pytest.raises(EnrollmentError):
        plan_enroll(
            authority=purpose,
            command=command(purpose),
            source_footprint=dict(sha256="f" * 64, rows=0, bytes=0),
            bindings=[],
        )


def test_closed_receipt_never_confers_qualification_and_versions_are_exact():
    h = History()
    receipt = C10Receipt(h.plan.receipt).record
    with pytest.raises(EnrollmentError):
        C10Receipt.from_record(receipt | {"qualified_for_runtime": True})
    for cls, raw in (
        (C10Head, h.plan.head),
        (C10Tail, h.tails[-1]),
        (C10Operation, h.operations[0]),
        (C10Receipt, h.plan.receipt),
    ):
        for invalid in (1, True, 2.0, None):
            with pytest.raises(EnrollmentError):
                cls.from_record(cls(raw).record | {"schema_version": invalid})
    with pytest.raises((AttributeError, TypeError)):
        h.plan.appended_tails += (b"x",)
    assert replace(h.plan, replay=True).replay


def rewire(history, records):
    """Rehash an adversarial transcript so chain breakage cannot mask semantics."""
    tails, translation = [], {}
    for index, value in enumerate(records):
        old_hash = digest(history.tails[index])
        value["sequence"] = index + 1
        value["predecessor_sha256"] = digest(tails[-1]) if tails else None
        body = value["body"]
        body["request_sha256"] = digest(encode(body["request"]))
        if value["kind"] == "c10":
            prior = body["previous_grant_tail_sha256"]
            body["previous_grant_tail_sha256"] = translation.get(prior, prior)
        raw = encode(value)
        translation[old_hash] = digest(raw)
        tails.append(raw)
    operations = []
    for raw in history.operations:
        value = C10Operation(raw).record
        tail = next(
            t
            for t in records
            if t["kind"] == "enrollment"
            and t["body"]["request"]["action"] == value["request"]["action"]
        )
        value["request"] = tail["body"]["request"]
        value["request_sha256"] = tail["body"]["request_sha256"]
        value["receipt"].update(
            sequence=tail["sequence"],
            tail_sha256=digest(tails[tail["sequence"] - 1]),
            request_sha256=value["request_sha256"],
        )
        operations.append(encode(value))
    head = history.head
    head["tail_sha256"] = digest(tails[-1])
    return encode(head, HEAD_BYTES), operations, tails


@pytest.mark.parametrize(
    "mutation",
    ("refund", "borrow", "original", "source", "previous", "revision", "alias", "swapdigests"),
)
def test_independently_rehashed_history_refuses_semantic_corruption(mutation):
    h = History([binding()])
    h.transition("hold")
    h.transition("claim")
    h.transition("unknown")
    records = [C10Tail(t).record for t in h.tails]
    body = records[-1]["body"]
    if mutation == "refund":
        body["reserve_after"]["source_growth_bytes"] += 1
    elif mutation == "borrow":
        body["reserve_before"]["source_growth_bytes"] += 1
        body["reserve_after"]["source_growth_bytes"] += 1
    elif mutation == "original":
        body["request"]["after"]["claim_record_sha256"] = "8" * 64
    elif mutation == "source":
        body["request"]["source_before_sha256"] = "8" * 64
    elif mutation == "previous":
        body["previous_grant_tail_sha256"] = "8" * 64
    elif mutation == "revision":
        body["request"]["after"]["reservation_revision"] += 1
    elif mutation == "alias":
        body["request"]["transition"] = "claim"
    else:
        ident = body["request"]["identity"]
        ident["grant_record_sha256"], ident["grant_sha256"] = (
            ident["grant_sha256"],
            ident["grant_record_sha256"],
        )
    head, operations, tails = rewire(h, records)
    with pytest.raises(EnrollmentError):
        validate_history(authority=h.authority, head=head, operations=operations, tails=tails)


def test_rehashed_initial_binding_order_is_checked_independently():
    h = History([binding(identity("a")), binding(identity("b"))])
    records = [C10Tail(t).record for t in h.tails]
    records[0], records[1] = records[1], records[0]
    head, operations, tails = rewire(h, records)
    with pytest.raises(EnrollmentError):
        validate_history(authority=h.authority, head=head, operations=operations, tails=tails)


def test_malformed_binding_identity_uses_fixed_diagnostic():
    item = binding()
    item["identity"] = {}
    with pytest.raises(EnrollmentError):
        History([item])


def test_replay_refuses_a_locally_impossible_retained_transition():
    h = History([binding(snap=snapshot(state="claimed"))])
    h.transition("unknown")
    retained = C10Tail(h.tails[-1]).record
    retained["body"]["request"]["after"]["claim_record_sha256"] = "8" * 64
    request = retained["body"]["request"]
    retained["body"]["request_sha256"] = digest(encode(request))
    with pytest.raises(EnrollmentError):
        plan_c10_transition(
            authority=h.authority,
            operations=h.operations,
            tails=h.tails,
            head=h.plan.head,
            tail_anchor=h.tails[-1],
            request=request,
            previous_grant_tail=None,
            retained_transition_tail=encode(retained),
        )


def test_v2_operation_refuses_a_close_request_with_impossible_lifecycle_cas():
    h = History()
    h.close()
    operation = C10Operation(h.operations[-1]).record
    operation["request"]["expected_revision"] = 2
    operation["request"]["expected_fence"] = 2
    operation["request_sha256"] = digest(encode(operation["request"]))
    operation["receipt"]["request_sha256"] = operation["request_sha256"]
    with pytest.raises(EnrollmentError):
        C10Operation.from_record(operation)


def test_initial_binding_count_limit_is_separate_from_shared_byte_capacity():
    many = []
    for index in range(1024):
        ident = identity(str(index))
        many.append(
            binding(ident, snapshot(ident, "completed", revoked=True), extra_rows=0, extra_bytes=0)
        )
    h = History(many, dict(sha256="f" * 64, rows=0, bytes=0))
    h.validate()
    assert h.head["c10_grant_count"] == 1024
    with pytest.raises(EnrollmentError):
        History(many + [binding(identity("one-more"))])
    with pytest.raises(EnrollmentError):
        History([binding(identity(str(index))) for index in range(6)])


def test_complete_tail_bound_includes_envelope_and_reserves():
    from ai_support.domain_budgets.c10_tail_records import C10Request

    # Find a schema-valid request just under the request limit but above the
    # complete-tail limit once its two reserves and envelope are included.
    found = False
    for width in range(300, 513):
        ident = identity()
        for name in (
            "environment_id",
            "verification_id",
            "reservation_id",
            "root_ledger_id",
            "operation_id",
        ):
            ident[name] = "😀" * width
        before = snapshot(ident, "claimed")
        before["attempt_id"] = "😀" * width
        after = dict(before, state="unknown", reservation_revision=4)
        request = dict(
            identity=ident,
            qualification_binding=qualification(ident),
            transition="unknown",
            before=before,
            after=after,
            source_before_sha256="f" * 64,
            source_after_sha256="f" * 64,
            growth=dict.fromkeys(GROWTH_FIELDS, 0),
            bind_reserve=None,
        )
        from tests.unit.test_c10_tail_records import reserve

        reserved = reserve(ident, before)
        body = dict(
            request=request,
            request_sha256=digest(encode(request, MAX_BYTES)),
            previous_grant_tail_sha256="e" * 64,
            reserve_before=reserved,
            reserve_after=dict(reserved, tail_rows=reserved["tail_rows"] - 1),
        )
        value = dict(
            schema_version=3,
            kind="c10",
            sequence=2,
            predecessor_sha256="d" * 64,
            enrollment_id="synthetic-enrollment",
            authority_sha256=authority().digest,
            body=body,
        )
        if len(encode(request, MAX_BYTES)) <= RECORD_BYTES < len(encode(value, MAX_BYTES)):
            C10Request.from_record(request)
            with pytest.raises(EnrollmentError):
                C10Tail.from_record(value)
            found = True
            break
    assert found


def test_initial_bind_replay_after_close_is_inert():
    h = History([binding()])
    retained = h.tails[0]
    request = C10Tail(retained).record["body"]["request"]
    h.close()
    replay = plan_c10_transition(
        authority=h.authority,
        operations=h.operations,
        tails=h.tails,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=request,
        previous_grant_tail=None,
        retained_transition_tail=retained,
    )
    assert replay.replay and replay.head == h.plan.head
    assert replay.appended_tails == () and replay.operation_or_none is None
    assert C10Receipt(replay.receipt).record["tail_sha256"] == digest(retained)


def test_complete_rejects_the_other_existing_profile():
    ident = identity()
    ident["profile"] = "model-publication-component-v1"
    h = History([binding(ident, snapshot(ident, "claimed"))])
    with pytest.raises(EnrollmentError):
        h.transition("complete", ident)


def test_new_revoke_after_revocation_refuses_revision_churn():
    h = History([binding(snap=snapshot(state="completed"))])
    h.transition("revoke")
    with pytest.raises(EnrollmentError):
        h.transition("revoke")


def submit(h, request):
    """Submit without automatically arranging source-plan fixtures."""
    return plan_c10_transition(
        authority=h.authority,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=request,
        previous_grant_tail=h.latest.get(grant_key(request["identity"])),
        operations=h.operations,
        tails=h.tails,
    )


@pytest.mark.parametrize(
    "field", ("qualification_rows", "qualification_bytes", "operation_growth_bytes")
)
def test_qualification_immutable_initial_and_transition_attribution(field):
    h = History([binding()])
    h.transition("hold")
    tails = list(h.tails)
    changed = C10Tail(tails[-1]).record
    changed["body"]["reserve_after"][field] += 1
    with pytest.raises(EnrollmentError):
        tails[-1] = C10Tail.from_record(changed).canonical_bytes
        head = h.head | {"tail_sha256": digest(tails[-1])}
        head["reserves"]["c10_" + field] += 1
        validate_history(
            authority=h.authority,
            head=C10Head.from_record(head).canonical_bytes,
            operations=h.operations,
            tails=tails,
        )


@pytest.mark.parametrize(
    "field,value",
    (
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("configuration_id", "other"),
        ("configuration_revision", 2),
    ),
)
def test_qualification_binding_cannot_change_after_bind(field, value):
    h = History([binding()])
    req = h.request("hold")
    req["qualification_binding"][field] = value
    with pytest.raises(EnrollmentError):
        submit(h, req)


def test_qualification_operation_cannot_have_two_grant_owners():
    first = identity()
    second = identity("two") | {"operation_id": first["operation_id"]}
    with pytest.raises(EnrollmentError):
        History([binding(first), binding(second)])
    h = History([binding(first)])
    with pytest.raises(EnrollmentError):
        submit(h, h.request("bind", second))


def test_new_binding_checks_retained_root_policy_before_returning_plan():
    h = History([binding()])
    second = identity("two") | {"tenant_policy_sha256": "f" * 64}
    with pytest.raises(EnrollmentError):
        submit(h, h.request("bind", second))


@pytest.mark.parametrize("action", ("hold", "claim", "unknown", "revoke"))
def test_qualification_rows_only_complete(action):
    h = History([binding()])
    for previous in {"hold": (), "claim": ("hold",), "unknown": ("hold", "claim"), "revoke": ()}[
        action
    ]:
        h.transition(previous)
    req = h.request(action, qualification_rows=1, qualification_bytes=1)
    with pytest.raises(EnrollmentError):
        submit(h, req)


@pytest.mark.parametrize("action", ("hold", "revoke", "bind"))
def test_operation_growth_only_claim_unknown_complete(action):
    h = History([binding()])
    ident = identity("two") if action == "bind" else identity()
    with pytest.raises(EnrollmentError):
        submit(h, h.request(action, ident, operation_bytes=1))


@pytest.mark.parametrize("field", ("qualification_rows", "qualification_bytes"))
def test_completion_without_qualification_refuses_no_retrofill(field):
    h = History([binding()])
    h.transition("hold")
    h.transition("claim")
    req = h.request("complete")
    req["growth"][field] = 0
    with pytest.raises(EnrollmentError):
        submit(h, req)


@pytest.mark.parametrize("bucket", ("qualification_bytes", "operation_growth_bytes"))
@pytest.mark.parametrize("above", (False, True))
def test_qualification_completion_exact_reserve_and_no_borrowing(bucket, above):
    h = History([binding(), binding(identity("two"))])
    h.transition("hold")
    h.transition("claim")
    retained = C10Tail(h.latest[grant_key(identity())]).record["body"]["reserve_after"]
    growth = "operation_bytes" if bucket == "operation_growth_bytes" else bucket
    req = h.request("complete", **{growth: retained[bucket] + above})
    if above:
        with pytest.raises(EnrollmentError):
            submit(h, req)
    else:
        h.transition("complete", request=req)
        assert C10Tail(h.tails[-1]).record["body"]["reserve_after"][bucket] == 0


def test_unused_qualification_and_operation_bytes_never_released_or_recalculated():
    h = History([binding()])
    original = h.head["reserves"].copy()
    h.transition("hold")
    h.transition("claim", operation_bytes=27)
    h.transition("unknown", operation_bytes=3)
    h.close()
    h.transition("complete", qualification_bytes=100, operation_bytes=2)
    h.transition("revoke")
    assert h.head["reserves"]["c10_qualification_rows"] == 0
    assert (
        h.head["reserves"]["c10_qualification_bytes"] == original["c10_qualification_bytes"] - 100
    )
    assert (
        h.head["reserves"]["c10_operation_growth_bytes"]
        == original["c10_operation_growth_bytes"] - 32
    )
    # DTO category sums do not establish physical per-row disjointness. Only the
    # later original-bound source participant may attest which bytes grew.


@pytest.mark.parametrize("action", ("unknown", "complete", "revoke"))
def test_claim_timestamp_never_changes_after_claim(action):
    h = History([binding()])
    h.transition("hold")
    h.transition("claim")
    req = h.request(action)
    req["after"]["operation_send_claimed_at"] = "2026-12-14T00:00:00.000000Z"
    with pytest.raises(EnrollmentError):
        submit(h, req)


@pytest.mark.parametrize("dimension", ("rows", "bytes"))
@pytest.mark.parametrize("above", (False, True))
def test_initial_qualification_allocation_counts_in_whole_capacity(dimension, above):
    sample = History([binding()], source=dict(sha256="f" * 64, rows=0, bytes=0))
    rows, bytes_ = capacity_totals(sample.head)
    source = dict(sha256="f" * 64, rows=0, bytes=0)
    source[dimension] = (MAX_ROWS - rows if dimension == "rows" else MAX_BYTES - bytes_) + above
    if above:
        with pytest.raises(EnrollmentError):
            History([binding()], source=source)
    else:
        h = History([binding()], source=source)
        h.validate()
        assert capacity_totals(h.head)[dimension == "bytes"] == (
            MAX_BYTES if dimension == "bytes" else MAX_ROWS
        )


def test_old_format_head_is_rejected_without_conversion_defaults():
    h = History()
    with pytest.raises(EnrollmentError):
        C10Head.from_record(h.head | {"schema_version": 2})


@pytest.mark.parametrize(
    "difference",
    (
        "environment_id",
        "tenant_id",
        "application_project_id",
        "configuration_id",
        "configuration_revision",
    ),
)
def test_one_unique_qualification_operation_cannot_split_across_bindings(difference):
    first = binding()
    second_identity = identity("two") | {"operation_id": first["identity"]["operation_id"]}
    if difference == "environment_id":
        second_identity[difference] = "other"
    second = binding(second_identity)
    if difference != "environment_id":
        second["qualification_binding"][difference] = (
            2 if difference == "configuration_revision" else "other"
        )
        from ai_support.domain_budgets.c10_tail_records import qualification_reserve

        qrows, qbytes, operation = qualification_reserve(
            second_identity, second["snapshot"], second["qualification_binding"]
        )
        second["reserve"].update(
            qualification_rows=qrows, qualification_bytes=qbytes, operation_growth_bytes=operation
        )
    with pytest.raises(EnrollmentError):
        History([first, second])
