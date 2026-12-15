"""Synthetic pure current data controls; no authentic originals or runtime evidence."""

import json
from copy import deepcopy
from dataclasses import FrozenInstanceError

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control.budget_allocation_inventory import _reserves
from ai_support.domain_budgets.c10_tail_records import (
    GROWTH_FIELDS,
    MODEL_PROFILE,
    RESERVE_FIELDS,
    SNAPSHOT_FIELDS,
    C10Growth,
    C10Head,
    C10Operation,
    C10Receipt,
    C10Request,
    C10Tail,
    GrantIdentity,
    GrantReserve,
    GrantSnapshot,
    check_snapshot,
    completion_reserve,
    qualification_reserve,
)
from ai_support.domain_budgets.enrollment_records import (
    HEAD_BYTES,
    RECORD_BYTES,
    EnrollmentError,
    remaining_c10_tails,
)


def identity(number="one", environment="environment", **changes):
    return dict(
        deployment_id="deployment",
        environment_id=environment,
        verification_id=number,
        reservation_id="reservation-" + number,
        root_ledger_id="shared-root",
        operation_id="operation-" + number,
        profile=MODEL_PROFILE,
        tenant_policy_sha256="a" * 64,
        plan_sha256="b" * 64,
        fixture_request_sha256="c" * 64,
        grant_record_sha256="d" * 64,
        grant_sha256="e" * 64,
        **changes,
    )


def snapshot(ident=None, state="issued", *, revoked=False, revision=None):
    ident = ident or identity()
    result = dict.fromkeys(SNAPSHOT_FIELDS)
    result.update(
        operation_send_claimed_at="2026-12-13T00:00:00.000000Z"
        if ident["profile"] == MODEL_PROFILE and state in ("claimed", "unknown", "completed")
        else None,
        state=state,
        reservation_revision=revision
        if revision is not None
        else dict(issued=1, held=2, claimed=3, unknown=4, completed=5)[state] + revoked,
        revoked_at="2026-12-13T00:00:00.000000Z" if revoked else None,
    )
    if state != "issued":
        result.update(
            reservation_request_sha256=ident["fixture_request_sha256"],
            reservation_operation_id=ident["operation_id"],
        )
    if state in ("claimed", "unknown", "completed"):
        result.update(attempt_id="attempt", claim_record_sha256="1" * 64)
    if state == "completed":
        result.update(
            completion_record_sha256="2" * 64,
            report_sha256="3" * 64,
            artifacts_sha256="4" * 64,
            completion_terminal_revision=4,
            settled_cost_microunits=0,
        )
    return result


def qualification(ident):
    return (
        dict(
            tenant_id="tenant",
            application_project_id="project",
            configuration_id="configuration",
            configuration_revision=1,
        )
        if ident["profile"] == MODEL_PROFILE
        else None
    )


def reserve(ident=None, snap=None, *, extra_rows=8, extra_bytes=4096):
    ident = ident or identity()
    snap = snap or snapshot(ident)
    rows, bytes_ = completion_reserve(ident, snap)
    qrows, qbytes, opbytes = qualification_reserve(ident, snap, qualification(ident))
    return dict(
        qualification_rows=qrows,
        qualification_bytes=qbytes,
        operation_growth_bytes=opbytes,
        tail_rows=remaining_c10_tails(snap["state"], snap["revoked_at"] is not None),
        completion_rows=rows,
        completion_bytes=bytes_,
        source_growth_rows=extra_rows,
        source_growth_bytes=extra_bytes,
    )


def binding(ident=None, snap=None, **kwargs):
    ident = ident or identity()
    snap = snap or snapshot(ident)
    return dict(
        identity=ident,
        snapshot=snap,
        reserve=reserve(ident, snap, **kwargs),
        qualification_binding=qualification(ident),
    )


def bind_request(ident=None, snap=None):
    item = binding(ident, snap)
    return dict(
        identity=item["identity"],
        qualification_binding=item["qualification_binding"],
        transition="bind",
        before=None,
        after=item["snapshot"],
        source_before_sha256="f" * 64,
        source_after_sha256="f" * 64,
        growth=dict.fromkeys(GROWTH_FIELDS, 0),
        bind_reserve=item["reserve"],
    )


def reader_row(ident, snap):
    # Deliberate synthetic oracle input only, never an original-reader proof.
    grant = {k: ident[k] for k in ("deployment_id", "environment_id", "verification_id")}
    grant["budget"] = {"reservation_id": ident["reservation_id"]}
    return dict(
        state=snap["state"],
        revoked_at=snap["revoked_at"],
        reservation_revision=snap["reservation_revision"],
        grant_record=canonical_json({"grant": grant}),
        claim=None if snap["claim_record_sha256"] is None else b"synthetic-claim",
        reservation_request_sha256=snap["reservation_request_sha256"],
        operation_id=ident["operation_id"],
        reservation_operation_id=snap["reservation_operation_id"],
        attempt_id=snap["attempt_id"],
        settled_cost=snap["settled_cost_microunits"],
    )


@pytest.mark.parametrize("state", ("issued", "held", "claimed", "unknown", "completed"))
@pytest.mark.parametrize("revoked", (False, True))
@pytest.mark.parametrize("revision", (9, 10, 99, 100, 999999999999999, 1000000000000000, 2**53 - 1))
def test_completion_reserve_matches_original_decimal_and_revocation_arithmetic(
    state, revoked, revision
):
    ident = identity(environment="环境")
    snap = snapshot(ident, state, revoked=revoked, revision=revision)
    source, inventory = _reserves(reader_row(ident, snap))
    assert inventory >= source
    assert completion_reserve(ident, snap) == (int(state != "completed"), inventory)


def test_per_grant_max_is_additive_and_completed_unrevoked_slack_is_not_erased():
    values = []
    for state in ("issued", "held", "claimed", "unknown", "completed"):
        for revoked in (False, True):
            ident = identity(state)
            snap = snapshot(ident, state, revoked=revoked)
            values.append(_reserves(reader_row(ident, snap)))
    assert sum(max(pair) for pair in values) == max(map(sum, zip(*values, strict=True)))
    assert completion_reserve(identity(), snapshot(state="completed", revision=10)) == (0, 41)
    assert completion_reserve(
        identity(), snapshot(state="completed", revoked=True, revision=10)
    ) == (0, 0)


@pytest.mark.parametrize(
    "cls,value",
    (
        (GrantIdentity, identity()),
        (GrantSnapshot, snapshot()),
        (GrantReserve, reserve()),
        (C10Growth, dict.fromkeys(GROWTH_FIELDS, 0)),
        (C10Request, bind_request()),
    ),
)
def test_detached_immutable_records_and_closed_fields(cls, value):
    record = cls.from_record(value)
    copy = record.record
    copy[next(iter(copy))] = None
    assert record.record == value
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        record.canonical_bytes = b"{}"
    with pytest.raises(EnrollmentError):
        cls.from_record(value | {"unknown": 0})
    with pytest.raises(EnrollmentError):
        cls(b" " + record.canonical_bytes)
    with pytest.raises(EnrollmentError):
        cls(json.dumps(value, ensure_ascii=True).encode())


@pytest.mark.parametrize("field", RESERVE_FIELDS)
@pytest.mark.parametrize("invalid", (True, False, None, -1, 1.0, "1", 2**53))
def test_reserve_exact_integer_fields(field, invalid):
    with pytest.raises(EnrollmentError):
        GrantReserve.from_record(reserve() | {field: invalid})


@pytest.mark.parametrize("field", GROWTH_FIELDS)
@pytest.mark.parametrize("invalid", (True, False, None, -1, 1.0, "1", 2**53))
def test_growth_exact_integer_fields(field, invalid):
    with pytest.raises(EnrollmentError):
        C10Growth.from_record(dict.fromkeys(GROWTH_FIELDS, 0) | {field: invalid})


@pytest.mark.parametrize(
    "field", ("reservation_revision", "completion_terminal_revision", "settled_cost_microunits")
)
@pytest.mark.parametrize("invalid", (True, False, -1, 1.0, "1", 2**53))
def test_snapshot_exact_integers(field, invalid):
    with pytest.raises(EnrollmentError):
        GrantSnapshot.from_record(snapshot(state="completed") | {field: invalid})


@pytest.mark.parametrize("state", ("issued", "held", "claimed", "unknown", "completed"))
def test_snapshot_nullability_is_closed_at_every_state(state):
    value = snapshot(state=state)
    GrantSnapshot.from_record(value)
    for field in SNAPSHOT_FIELDS[3:]:
        bad = deepcopy(value)
        bad[field] = None if value[field] is not None else "a" * 64
        with pytest.raises(EnrollmentError):
            GrantSnapshot.from_record(bad)


@pytest.mark.parametrize(
    "field", ("grant_record_sha256", "grant_sha256", "plan_sha256", "fixture_request_sha256")
)
@pytest.mark.parametrize("invalid", (None, True, "A" * 64, "a" * 63, "z" * 64))
def test_identity_digest_grammar(field, invalid):
    with pytest.raises(EnrollmentError):
        GrantIdentity.from_record(identity() | {field: invalid})


@pytest.mark.parametrize(
    "field",
    ("deployment_id", "environment_id", "verification_id", "reservation_id", "root_ledger_id"),
)
@pytest.mark.parametrize("invalid", ("", "x" * 513, "x\x00y", "\ud800", None, True))
def test_text_grammar(field, invalid):
    with pytest.raises(EnrollmentError):
        GrantIdentity.from_record(identity() | {field: invalid})


@pytest.mark.parametrize(
    "stamp",
    (
        "2026-12-13T00:00:00Z",
        "2026-12-13T00:00:00.000000+00:00",
        "2026-13-13T00:00:00.000000Z",
        True,
    ),
)
def test_exact_utc6(stamp):
    with pytest.raises(EnrollmentError):
        GrantSnapshot.from_record(snapshot(revoked=True) | {"revoked_at": stamp})


def test_raw_float_and_nested_precanonical_float_are_both_refused():
    value = bind_request()
    raw = canonical_json(value).replace(b'"reservation_revision":1', b'"reservation_revision":1.0')
    with pytest.raises(EnrollmentError):
        C10Request(raw)
    value["after"]["reservation_revision"] = 1.0
    with pytest.raises(EnrollmentError):
        C10Request.from_record(value)


def test_original_field_links_and_retained_revision_are_preserved():
    ident = identity()
    snap = snapshot(state="completed", revoked=True, revision=123)
    check_snapshot(ident, snap)
    assert GrantSnapshot.from_record(snap).record["reservation_revision"] == 123
    for field in ("reservation_request_sha256", "reservation_operation_id"):
        with pytest.raises(EnrollmentError):
            check_snapshot(ident, snap | {field: "f" * 64})
    assert ident["grant_record_sha256"] != ident["grant_sha256"]


@pytest.mark.parametrize(
    "cls,maximum",
    (
        (C10Head, HEAD_BYTES),
        (C10Tail, RECORD_BYTES),
        (C10Operation, RECORD_BYTES),
        (C10Receipt, RECORD_BYTES),
    ),
)
def test_complete_record_ceiling_before_decoding(cls, maximum):
    with pytest.raises(EnrollmentError):
        cls(b" " * (maximum + 1))


@pytest.mark.parametrize("field", ("operation_id", "attempt_id"))
def test_retained_identity_grammar_preserves_text512_unicode(field):
    ident = identity()
    ident["operation_id"] = "操作/ " * 128 if field == "operation_id" else ident["operation_id"]
    snap = snapshot(ident, "claimed")
    if field == "attempt_id":
        snap["attempt_id"] = "尝试/ " * 128
    check_snapshot(ident, snap)
    assert completion_reserve(ident, snap)[1] == max(_reserves(reader_row(ident, snap)))


@pytest.mark.parametrize("revision", (1, 9, 10, 99, 100, 2**53 - 1))
@pytest.mark.parametrize("state", ("issued", "held", "claimed", "unknown", "completed"))
@pytest.mark.parametrize("revoked", (False, True))
def test_qualification_exact_utf8_formula_and_timestamp_allocation(revision, state, revoked):
    ident = identity()
    ident.update(deployment_id="é" * 512, environment_id="界" * 512, operation_id="😀" * 512)
    bound = dict(
        tenant_id="é" * 512,
        application_project_id="界" * 512,
        configuration_id="😀" * 512,
        configuration_revision=revision,
    )
    snap = snapshot(ident, state, revoked=revoked)
    rows, bytes_, operation = qualification_reserve(ident, snap, bound)
    if state == "completed":
        assert (rows, bytes_, operation) == (0, 0, 0)
    else:
        assert (rows, bytes_) == (1, 2097152 + 2 * 512 * (2 + 3 + 4) + len(str(revision)) + 223)
        assert operation == 262144 + 23 + (27 if state in ("issued", "held") else 0)


@pytest.mark.parametrize("field", ("tenant_id", "application_project_id", "configuration_id"))
@pytest.mark.parametrize("invalid", (None, True, 1, "", "x" * 513, "bad\x00text", "\ud800"))
def test_qualification_binding_strict_text(field, invalid):
    req = bind_request()
    req["qualification_binding"][field] = invalid
    with pytest.raises(EnrollmentError):
        C10Request.from_record(req)


@pytest.mark.parametrize("invalid", (None, True, 1.0, 0, -1, 2**53))
def test_qualification_revision_strict_positive_integer(invalid):
    req = bind_request()
    req["qualification_binding"]["configuration_revision"] = invalid
    with pytest.raises(EnrollmentError):
        C10Request.from_record(req)


def test_qualification_binding_requires_exact_four_fields_and_no_nonmodel_default():
    req = bind_request()
    for field in req["qualification_binding"]:
        changed = deepcopy(req)
        del changed["qualification_binding"][field]
        with pytest.raises(EnrollmentError):
            C10Request.from_record(changed)
    with pytest.raises(EnrollmentError):
        C10Request.from_record(
            req | {"qualification_binding": req["qualification_binding"] | {"extra": None}}
        )
    ident = identity() | {"profile": "model-publication-component-v1"}
    req = bind_request(ident)
    assert req["qualification_binding"] is None
    assert qualification_reserve(ident, req["after"], None) == (0, 0, 0)
    with pytest.raises(EnrollmentError):
        C10Request.from_record(req | {"qualification_binding": qualification(identity())})


@pytest.mark.parametrize("state", ("issued", "held", "claimed", "unknown", "completed"))
def test_operation_claim_timestamp_required_and_state_bound(state):
    ident = identity()
    snap = snapshot(ident, state)
    check_snapshot(ident, snap)
    changed = dict(snap)
    del changed["operation_send_claimed_at"]
    with pytest.raises(EnrollmentError):
        GrantSnapshot.from_record(changed)
    changed = dict(
        snap,
        operation_send_claimed_at=None
        if snap["operation_send_claimed_at"]
        else "2026-12-13T00:00:00.000000Z",
    )
    with pytest.raises(EnrollmentError):
        check_snapshot(ident, changed)


@pytest.mark.parametrize(
    "invalid",
    (
        True,
        1,
        "2026-12-13T00:00:00Z",
        "2026-12-13T00:00:00.000000+00:00",
        "2026-13-13T00:00:00.000000Z",
    ),
)
def test_operation_claim_timestamp_exact_utc6(invalid):
    with pytest.raises(EnrollmentError):
        GrantSnapshot.from_record(
            snapshot(state="claimed") | {"operation_send_claimed_at": invalid}
        )


@pytest.mark.parametrize(
    "field", ("qualification_rows", "qualification_bytes", "operation_growth_bytes")
)
@pytest.mark.parametrize("delta", (-1, 1))
def test_bind_requires_exact_qualification_initial_allocation(field, delta):
    req = bind_request()
    req["bind_reserve"][field] += delta
    with pytest.raises(EnrollmentError):
        C10Request.from_record(req)


@pytest.mark.parametrize(
    "record,field,limit",
    (
        (GrantReserve, "qualification_rows", 1),
        (GrantReserve, "operation_growth_bytes", 262194),
        (C10Growth, "qualification_rows", 1),
        (C10Growth, "operation_bytes", 262194),
    ),
)
def test_new_growth_bucket_limits(record, field, limit):
    value = reserve() if record is GrantReserve else dict.fromkeys(GROWTH_FIELDS, 0)
    if field == "qualification_rows" and record is C10Growth:
        value["qualification_bytes"] = 1
    record.from_record(value | {field: limit})
    with pytest.raises(EnrollmentError):
        record.from_record(value | {field: limit + 1})
