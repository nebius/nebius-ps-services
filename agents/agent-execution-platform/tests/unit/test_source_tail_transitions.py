"""Mixed history, source reserves and replay correspondence; never SQL authority."""

from copy import deepcopy

import pytest
from tests.unit.test_c10_tail_records import binding
from tests.unit.test_c10_tail_records import identity as grant_identity
from tests.unit.test_source_tail_records import admission, identity, witness

from ai_support.domain_budgets.c10_tail_records import C10Head, C10Tail
from ai_support.domain_budgets.enrollment_records import EnrollmentError, digest, encode
from ai_support.domain_budgets.source_tail_records import initial_reserve, source_key
from ai_support.domain_budgets.source_tail_transitions import plan_source_transition


def history(bindings=()):
    from tests.unit.test_c10_tail_transitions import History

    return History(bindings)


def latest_source(h, ident):
    values = [
        raw
        for raw in h.tails
        if C10Tail(raw).record["kind"] == "source"
        and source_key(C10Tail(raw).record["body"]["request"]["identity"]) == source_key(ident)
    ]
    return values[-1] if values else None


def source_step(h, request):
    req = deepcopy(request)
    req["source_before_sha256"] = h.head["source_sha256"]
    req["source_after_sha256"] = digest(
        encode([len(h.tails), req["identity"]["operation_id"], req["transition"]])
    )
    plan = plan_source_transition(
        authority=h.authority,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=req,
        previous_source_tail=latest_source(h, req["identity"]),
        operations=h.operations,
        tails=h.tails,
    )
    h.plan = plan
    h.tails.extend(plan.appended_tails)
    h.validate()
    return plan


def plan_request(admit, *, size=1, record="b" * 64):
    before = admit["after"]
    return admit | dict(
        transition="plan",
        before=before,
        after=dict(revision=2, phase="planned", plan_sha256=record),
        plan=dict(
            record_sha256=record,
            template_sha256="c" * 64,
            context_sha256=admit["identity"]["context_sha256"],
            import_sha256="d" * 64,
            generation=1,
        ),
        changes=[witness("configuration_verification_plans", size=size)],
    )


def refusal(request, *, growth=1):
    before = request["after"]
    return request | dict(
        transition="refuse",
        before=before,
        after=dict(
            revision=before["revision"] + 1, phase="refused", plan_sha256=before["plan_sha256"]
        ),
        operation_state="failed",
        blocking_codes=["qualification_unavailable"],
        plan=None,
        changes=[
            witness(
                "project_model_operations", before=dict(sha256="a" * 64, bytes=10), size=10 + growth
            )
        ],
    )


def ensure_plan(h, grant):
    """Explicit new-format fixture setup before a new model claim."""
    ident = identity(grant["operation_id"])
    ident["deployment_id"] = grant["deployment_id"]
    ident["environment_id"] = grant["environment_id"]
    prior = latest_source(h, ident)
    if prior is not None:
        return
    req = admission(ident)
    source_step(h, req)
    source_step(h, plan_request(req, record=grant["plan_sha256"]))


def test_admit_plan_refuse_share_chain_and_keep_unused_attribution():
    h = history()
    req = admission()
    old = h.head
    source_step(h, req)
    reserve = initial_reserve(req["identity"], req["after"])
    assert h.head["source_operation_count"] == 1 and h.head["source_rows"] == old["source_rows"] + 2
    planned = plan_request(req)
    source_step(h, planned)
    h.close()
    source_step(h, refusal(planned, growth=3))
    assert h.head["reserves"]["source_tail_rows"] == 0
    assert h.head["reserves"]["source_plan_rows"] == 0
    assert h.head["reserves"]["source_plan_bytes"] == reserve["plan_bytes"] - 1
    assert h.head["reserves"]["source_refusal_bytes"] == 262144 - 3
    assert h.head["revision"] == h.head["fence"] == 2 and len(h.operations) == 2
    h.validate()


@pytest.mark.parametrize("stage", ("admit", "plan", "refuse"))
def test_replay_is_retained_identical_and_zero_second_charge(stage):
    h = history()
    req = admission()
    result = source_step(h, req)
    if stage != "admit":
        req = plan_request(req)
        result = source_step(h, req)
    if stage == "refuse":
        req = refusal(req)
        result = source_step(h, req)
    retained = result.appended_tails[0]
    request = C10Tail(retained).record["body"]["request"]
    h.close()
    before = h.plan.head
    args = dict(
        authority=h.authority,
        head=before,
        tail_anchor=h.tails[-1],
        request=request,
        previous_source_tail=retained,
        operations=h.operations,
        tails=h.tails,
        retained_transition_tail=retained,
    )
    replay = plan_source_transition(**args)
    assert (
        replay.replay
        and replay.head == before
        and replay.appended_tails == ()
        and replay.receipt == result.receipt
    )
    changed = deepcopy(request)
    changed["source_after_sha256"] = "1" * 64
    with pytest.raises(EnrollmentError):
        plan_source_transition(**(args | {"request": changed}))
    forged = C10Tail(retained).record
    forged["body"]["request"] = changed
    forged["body"]["request_sha256"] = digest(encode(changed))
    with pytest.raises(EnrollmentError):
        plan_source_transition(
            **(
                args
                | {
                    "request": changed,
                    "retained_transition_tail": C10Tail.from_record(forged).canonical_bytes,
                }
            )
        )


@pytest.mark.parametrize("stage", ("admit", "plan"))
def test_closed_head_denies_new_admission_and_plan(stage):
    h = history()
    req = admission()
    if stage == "plan":
        source_step(h, req)
        req = plan_request(req)
    h.close()
    with pytest.raises(EnrollmentError):
        source_step(h, req)


@pytest.mark.parametrize("kind", ("validate", "disable"))
def test_terminal_admission_has_no_future_reserve(kind):
    h = history()
    source_step(h, admission(identity(kind=kind)))
    assert all(
        h.head["reserves"][field] == 0
        for field in (
            "source_tail_rows",
            "source_plan_rows",
            "source_plan_bytes",
            "source_refusal_bytes",
        )
    )


def test_refusal_before_plan_retains_unused_plan_attribution():
    h = history()
    req = admission()
    source_step(h, req)
    source_step(h, refusal(req, growth=-2))
    assert (
        h.head["reserves"]["source_tail_rows"] == 1 and h.head["reserves"]["source_plan_rows"] == 1
    )
    assert h.head["reserves"]["source_refusal_bytes"] == 262144


@pytest.mark.parametrize("kind", ("plan", "refuse"))
@pytest.mark.parametrize("above", (False, True))
def test_attributed_reserve_exact_boundary_and_one_above(kind, above):
    h = history()
    req = admission()
    source_step(h, req)
    if kind == "plan":
        amount = initial_reserve(req["identity"], req["after"])["plan_bytes"]
        changed = plan_request(req, size=amount + above)
    else:
        changed = refusal(req, growth=262144 + above)
    if above:
        with pytest.raises(EnrollmentError):
            source_step(h, changed)
    else:
        source_step(h, changed)


def test_source_identity_history_reserve_and_witness_tamper_refuse():
    h = history()
    req = admission()
    source_step(h, req)
    source_step(h, plan_request(req))
    for change in ("previous", "reserve", "binding", "witness"):
        tails = list(h.tails)
        value = C10Tail(tails[-1]).record
        if change == "previous":
            value["body"]["previous_source_tail_sha256"] = "0" * 64
        elif change == "reserve":
            value["body"]["reserve_after"]["plan_bytes"] += 1
        elif change == "binding":
            value["body"]["request"]["identity"]["context_sha256"] = "0" * 64
        else:
            value["body"]["request"]["changes"][0]["after"]["bytes"] += 1
        value["body"]["request_sha256"] = digest(encode(value["body"]["request"]))
        with pytest.raises(EnrollmentError):
            tails[-1] = C10Tail.from_record(value).canonical_bytes
            head = C10Head(h.plan.head).record
            head["tail_sha256"] = digest(tails[-1])
            from ai_support.domain_budgets.c10_tail_transitions import validate_history

            validate_history(
                authority=h.authority,
                head=C10Head.from_record(head).canonical_bytes,
                operations=h.operations,
                tails=tails,
            )


def test_claim_requires_matching_nonrefused_plan_and_refusal_stops_at_claim():
    from ai_support.domain_budgets.c10_tail_records import grant_key
    from ai_support.domain_budgets.c10_tail_transitions import plan_c10_transition

    h = history([binding()])
    h.transition("hold")
    request = h.request("claim")
    args = dict(
        authority=h.authority,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=request,
        previous_grant_tail=h.latest[grant_key(grant_identity())],
        operations=h.operations,
        tails=h.tails,
    )
    with pytest.raises(EnrollmentError):
        plan_c10_transition(**args)
    ensure_plan(h, grant_identity())
    h.transition("claim")
    original = C10Tail(latest_source(h, identity())).record["body"]["request"]
    with pytest.raises(EnrollmentError):
        source_step(h, refusal(original))


@pytest.mark.parametrize("dimension", ("rows", "bytes"))
@pytest.mark.parametrize("above", (False, True))
def test_source_admission_counts_future_tail_and_plan_reserves_at_capacity(dimension, above):
    from tests.unit.test_c10_tail_transitions import History

    from ai_support.domain_budgets.c10_tail_records import capacity_totals
    from ai_support.domain_budgets.enrollment_records import MAX_BYTES, MAX_ROWS

    sample = History(source=dict(sha256="f" * 64, rows=0, bytes=0))
    source_step(sample, admission())
    rows, bytes_ = capacity_totals(sample.head)
    initial = dict(sha256="f" * 64, rows=0, bytes=0)
    initial[dimension] = (MAX_ROWS - rows if dimension == "rows" else MAX_BYTES - bytes_) + above
    h = History(source=initial)
    if above:
        with pytest.raises(EnrollmentError):
            source_step(h, admission())
    else:
        source_step(h, admission())
        assert capacity_totals(h.head)[dimension == "bytes"] == (
            MAX_BYTES if dimension == "bytes" else MAX_ROWS
        )
        before = capacity_totals(h.head)
        source_step(h, plan_request(admission()))
        assert capacity_totals(h.head) == before
        h.close()
        source_step(h, refusal(plan_request(admission())))
        assert capacity_totals(h.head)[0] == before[0]


@pytest.mark.parametrize(
    "field", ("record_sha256", "template_sha256", "context_sha256", "import_sha256", "generation")
)
def test_plan_original_fields_are_closed_and_bound(field):
    from ai_support.domain_budgets.source_tail_records import SourceRequest

    request = plan_request(admission())
    del request["plan"][field]
    with pytest.raises(EnrollmentError):
        SourceRequest.from_record(request)


@pytest.mark.parametrize("field", ("plan_sha256", "configuration_id", "configuration_revision"))
def test_claim_plan_must_match_digest_and_qualification_identity(field):
    from tests.unit.test_c10_tail_transitions import submit

    h = history([binding()])
    h.transition("hold")
    original = admission()
    if field == "plan_sha256":
        plan = plan_request(original, record="a" * 64)
    else:
        original["identity"][field] = "other" if field == "configuration_id" else 2
        if field == "configuration_revision":
            original["identity"]["command"]["expected_revision"] = 2
        plan = plan_request(original)
    source_step(h, original)
    source_step(h, plan)
    with pytest.raises(EnrollmentError):
        submit(h, h.request("claim"))


def test_refused_plan_cannot_be_claimed_or_refused_twice():
    from tests.unit.test_c10_tail_transitions import submit

    h = history([binding()])
    h.transition("hold")
    original = admission()
    source_step(h, original)
    planned = plan_request(original)
    source_step(h, planned)
    refused = refusal(planned)
    source_step(h, refused)
    with pytest.raises(EnrollmentError):
        submit(h, h.request("claim"))
    with pytest.raises(EnrollmentError):
        source_step(h, refused)


def test_source_plan_replay_needs_complete_history_and_retained_membership():
    h = history()
    original = admission()
    source_step(h, original)
    source_step(h, plan_request(original))
    request = C10Tail(h.tails[-1]).record["body"]["request"]
    args = dict(
        authority=h.authority,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=request,
        previous_source_tail=h.tails[-1],
        operations=h.operations,
        tails=h.tails,
        retained_transition_tail=h.tails[-1],
    )
    for histories in (h.tails[1:], h.tails[:-1], list(reversed(h.tails))):
        with pytest.raises(EnrollmentError):
            plan_source_transition(**(args | {"tails": histories}))


@pytest.mark.parametrize("difference", ("environment_id", "tenant_id", "application_project_id"))
def test_unique_source_operation_cannot_be_admitted_again_under_other_scope(difference):
    h = history()
    original = admission()
    source_step(h, original)
    changed = admission()
    changed["identity"][difference] = "other"
    if difference == "tenant_id":
        changed["identity"]["idempotency_scope"]["tenant_id"] = "other"
        changed["identity"]["idempotency_scope_sha256"] = digest(
            encode(changed["identity"]["idempotency_scope"])
        )
    with pytest.raises(EnrollmentError):
        source_step(h, changed)


FUNDING_VARIANTS = ("allocation", "partition", "parent", "child", "reserve")


def funding_source(variant, **changes):
    from tests.unit.test_application_funding_source import funding_request
    from tests.unit.test_project_partition_source import partition_request

    return (
        partition_request(**changes)
        if variant == "partition"
        else funding_request(variant, **changes)
    )


@pytest.mark.parametrize("variant", FUNDING_VARIANTS)
def test_new_terminal_sources_preserve_historical_bytes_and_all_existing_reserves(variant):
    from ai_support.domain_budgets.source_tail_records import changes_growth

    h = history([binding()])
    source_step(h, admission())
    prefix, operations, before = tuple(h.tails), tuple(h.operations), h.head
    request = funding_source(variant)
    rows, bytes_ = changes_growth(request["changes"])
    result = source_step(h, request)
    assert tuple(h.tails[:-1]) == prefix and tuple(h.operations) == operations
    assert len(result.appended_tails) == 1
    assert h.head["source_rows"] == before["source_rows"] + rows
    assert h.head["source_bytes"] == before["source_bytes"] + bytes_
    assert h.head["source_operation_count"] == before["source_operation_count"] + 1
    assert h.head["reserves"] == before["reserves"]
    assert h.head["metadata_bytes"] > before["metadata_bytes"]
    assert h.head["metadata_rows"] == before["metadata_rows"] + 1
    source_step(h, plan_request(admission()))
    h.validate()


@pytest.mark.parametrize("variant", FUNDING_VARIANTS)
@pytest.mark.parametrize("closed", (False, True))
def test_new_family_exact_replay_returns_current_head_original_receipt_no_charge(variant, closed):
    h = history()
    result = source_step(h, funding_source(variant))
    retained = result.appended_tails[0]
    request = C10Tail(retained).record["body"]["request"]
    source_step(h, admission(identity("other-operation", kind="validate")))
    if closed:
        h.close()
    before = h.plan.head
    args = dict(
        authority=h.authority,
        head=before,
        tail_anchor=h.tails[-1],
        request=request,
        previous_source_tail=retained,
        operations=h.operations,
        tails=h.tails,
        retained_transition_tail=retained,
    )
    replay = plan_source_transition(**args)
    assert replay.replay and replay.head == before and replay.appended_tails == ()
    assert replay.receipt == result.receipt
    changed = deepcopy(request)
    changed["source_after_sha256"] = "0" * 64
    with pytest.raises(EnrollmentError):
        plan_source_transition(**(args | dict(request=changed)))
    changed_identity = deepcopy(request)
    changed_identity["identity"]["allocation_original_sha256"] = "0" * 64
    with pytest.raises(EnrollmentError):
        plan_source_transition(**(args | dict(request=changed_identity)))
    fabricated = C10Tail(retained).record
    fabricated["body"]["request"] = changed
    fabricated["body"]["request_sha256"] = digest(encode(changed))
    with pytest.raises(EnrollmentError):
        plan_source_transition(
            **(
                args
                | dict(
                    request=changed,
                    retained_transition_tail=C10Tail.from_record(fabricated).canonical_bytes,
                )
            )
        )
    assert h.plan.head == before


@pytest.mark.parametrize("variant", FUNDING_VARIANTS)
@pytest.mark.parametrize("field", ("deployment_id", "environment_id"))
def test_new_source_scope_binds_actual_supplied_enrollment_identity(variant, field):
    h = history()
    before = h.plan.head, tuple(h.tails)
    with pytest.raises(EnrollmentError, match="^domain_enrollment_scope$"):
        source_step(h, funding_source(variant, **{field: "other"}))
    assert (h.plan.head, tuple(h.tails)) == before


@pytest.mark.parametrize("variant", FUNDING_VARIANTS)
def test_new_source_closed_head_and_duplicate_key_refuse(variant):
    h = history()
    request = funding_source(variant)
    source_step(h, request)
    before = h.plan.head
    with pytest.raises(EnrollmentError):
        source_step(h, request)
    assert h.plan.head == before
    fresh = history()
    fresh.close()
    with pytest.raises(EnrollmentError, match="^domain_enrollment_closed$"):
        source_step(fresh, request)


@pytest.mark.parametrize("variant", FUNDING_VARIANTS)
@pytest.mark.parametrize("new_first", (True, False))
def test_cross_family_operation_key_collision_refuses_both_orders(variant, new_first):
    h = history()
    new = funding_source(variant)
    old = admission(identity(new["identity"]["operation_id"], kind="validate"))
    source_step(h, new if new_first else old)
    before = h.plan.head
    with pytest.raises(EnrollmentError, match="^domain_enrollment_conflict$"):
        source_step(h, old if new_first else new)
    assert h.plan.head == before


@pytest.mark.parametrize("variant", FUNDING_VARIANTS)
@pytest.mark.parametrize(
    "profile", ("project-model-anonymous-synthetic-responses-v1", "model-publication-component-v1")
)
def test_funding_terminal_source_cannot_supply_model_claim_plan(variant, profile):
    from tests.unit.test_c10_tail_transitions import submit

    request = funding_source(variant)
    grant = grant_identity() | dict(
        operation_id=request["identity"]["operation_id"], profile=profile
    )
    h = history([binding(grant)])
    source_step(h, request)
    h.transition("hold", ident=grant)
    before = h.plan.head
    with pytest.raises(EnrollmentError, match="^domain_enrollment_conflict$"):
        submit(h, h.request("claim", ident=grant))
    assert h.plan.head == before


@pytest.mark.parametrize("variant", FUNDING_VARIANTS)
@pytest.mark.parametrize("dimension", ("rows", "bytes"))
@pytest.mark.parametrize("above", (False, True))
def test_new_source_ordinary_metadata_and_growth_exact_capacity(variant, dimension, above):
    from tests.unit.test_c10_tail_transitions import History

    from ai_support.domain_budgets.c10_tail_records import capacity_totals
    from ai_support.domain_budgets.enrollment_records import MAX_BYTES, MAX_ROWS

    sample = History(source=dict(sha256="f" * 64, rows=0, bytes=0))
    source_step(sample, funding_source(variant))
    rows, bytes_ = capacity_totals(sample.head)
    initial = dict(sha256="f" * 64, rows=0, bytes=0)
    maximum = MAX_ROWS if dimension == "rows" else MAX_BYTES
    initial[dimension] = maximum - (rows if dimension == "rows" else bytes_) + above
    h = History(source=initial)
    if above:
        with pytest.raises(EnrollmentError, match="^domain_enrollment_capacity$"):
            source_step(h, funding_source(variant))
    else:
        source_step(h, funding_source(variant))
        assert capacity_totals(h.head)[dimension == "bytes"] == maximum


def test_pure_new_family_planning_performs_no_io_or_input_mutation(monkeypatch):
    import builtins
    import os
    import socket

    h = history()
    request = funding_source("partition")
    original = deepcopy(request)
    source_step(history(), deepcopy(request))

    def forbidden(*_args, **_kwargs):
        raise AssertionError("pure planner attempted I/O")

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", forbidden)
        patch.setattr(os, "open", forbidden)
        patch.setattr(socket, "socket", forbidden)
        source_step(h, request)
    assert request == original
