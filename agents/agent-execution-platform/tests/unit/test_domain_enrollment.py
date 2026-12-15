"""Inert state/capacity controls; synthetic history is not product-owned custody."""

import json
from dataclasses import replace

import pytest
from tests.fixtures.domain_enrollment import authority, command

from ai_support.contracts import canonical_json
from ai_support.domain_budgets.enrollment_records import (
    CLOSE_BYTES,
    MAX_BYTES,
    MAX_ROWS,
    RECORD_BYTES,
    Capacity,
    EnrollmentCommand,
    EnrollmentError,
    decode,
    remaining_c10_tails,
    reserve_c10,
)
from ai_support.domain_budgets.enrollment_transitions import plan_transition


def initial(purpose=None, capacity=None):
    purpose = purpose or authority()
    return plan_transition(
        authority=purpose,
        command=command(purpose),
        capacity=capacity or Capacity(0, 0),
        inventory_sha256="a" * 64,
    )


def close(first, purpose=None, **changes):
    purpose = purpose or authority()
    return plan_transition(
        authority=purpose,
        command=command(purpose, "close", **changes),
        capacity=first.capacity,
        head=first.head,
        history=((first.operation, first.tail),),
    )


@pytest.mark.parametrize("field", ("schema_version", "expected_revision", "expected_fence"))
@pytest.mark.parametrize("value", (True, False, None, "0", -1, 2**53))
def test_commands_require_exact_safe_integers(field, value):
    record = command(authority()).record | {field: value}
    raw = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(EnrollmentError):
        EnrollmentCommand(raw)


@pytest.mark.parametrize("field", ("schema_version", "expected_revision", "expected_fence"))
def test_raw_float_integer_spellings_refuse(field):
    value = command(authority()).record
    raw = canonical_json(value).replace(
        ('"' + field + '":' + str(value[field])).encode(),
        ('"' + field + '":' + str(value[field]) + ".0").encode(),
    )
    with pytest.raises(EnrollmentError):
        EnrollmentCommand(raw)


@pytest.mark.parametrize(
    "changes",
    (
        {"extra": 1},
        {"action": "reopen"},
        {"action": True},
        {"operation_id": ""},
        {"operation_id": "a/b"},
        {"operation_id": "x" * 129},
        {"operation_id": "é"},
        {"enrollment_id": "a\x00b"},
        {"authority_sha256": "A" * 64},
        {"expected_revision": 1},
        {"expected_fence": 1},
    ),
)
def test_closed_commands_refuse_aliases_and_nonabsence_enroll(changes):
    record = command(authority()).record | changes
    with pytest.raises(EnrollmentError):
        EnrollmentCommand(canonical_json(record))


def test_exact_history_replay_after_close_never_changes_capacity_or_tail():
    purpose = authority()
    first = initial(purpose)
    last = close(first, purpose)
    history = ((first.operation, first.tail), (last.operation, last.tail))
    assert decode(first.head)["revision"] == decode(first.head)["fence"] == 1
    assert decode(last.head)["revision"] == decode(last.head)["fence"] == 2
    assert decode(last.head)["state"] == "closed"
    for action, original in (("enroll", first), ("close", last)):
        replay = plan_transition(
            authority=purpose,
            command=command(purpose, action),
            capacity=last.capacity,
            head=last.head,
            history=history,
        )
        assert replay.replay is True
        assert replay.receipt == original.receipt
        assert replay.head == last.head and replay.capacity == last.capacity
        assert replay.tail == original.tail


@pytest.mark.parametrize("action", ("enroll", "close"))
def test_new_operation_alias_is_not_a_replay(action):
    purpose = authority()
    first = initial(purpose)
    last = close(first, purpose)
    with pytest.raises(EnrollmentError, match="domain_enrollment_conflict"):
        plan_transition(
            authority=purpose,
            command=command(purpose, action, operation_id="alias"),
            capacity=last.capacity,
            head=last.head,
            history=((first.operation, first.tail), (last.operation, last.tail)),
        )


def test_changed_command_same_operation_and_foreign_authority_refuse():
    purpose = authority()
    first = initial(purpose)
    with pytest.raises(EnrollmentError, match="domain_enrollment_conflict"):
        close(first, purpose, operation_id="enroll-operation")
    for foreign in (authority("memory_db"), authority("knowledge_db")):
        with pytest.raises(EnrollmentError, match="domain_enrollment_scope"):
            close(first, foreign)


@pytest.mark.parametrize("changes", ({"expected_revision": 2}, {"expected_fence": 2}))
def test_close_exact_cas(changes):
    with pytest.raises(EnrollmentError, match="domain_enrollment_cas"):
        close(initial(), **changes)


def test_close_uses_reserved_capacity_at_both_maxima_without_rescanning():
    first = initial()
    spare_rows = MAX_ROWS - first.capacity.rows
    spare_bytes = MAX_BYTES - first.capacity.bytes
    full = replace(first, capacity=first.capacity.admit(rows=spare_rows, bytes_=spare_bytes))
    assert full.capacity.rows == MAX_ROWS and full.capacity.bytes == MAX_BYTES
    with pytest.raises(EnrollmentError, match="domain_enrollment_capacity"):
        full.capacity.admit(rows=1, bytes_=0)
    with pytest.raises(EnrollmentError, match="domain_enrollment_capacity"):
        full.capacity.admit(rows=0, bytes_=1)
    last = close(full)
    assert last.capacity.rows == MAX_ROWS and last.capacity.bytes <= MAX_BYTES
    assert last.capacity.source_bytes == full.capacity.source_bytes
    assert last.capacity.reserved_rows == last.capacity.reserved_bytes == 0
    with pytest.raises(EnrollmentError, match="domain_enrollment_close_rescan"):
        plan_transition(
            authority=authority(),
            command=command(authority(), "close"),
            capacity=full.capacity,
            head=full.head,
            history=((full.operation, full.tail),),
            inventory_sha256="f" * 64,
        )


def test_complete_source_cost_is_not_substituted_by_digest_size():
    empty = initial()
    bytes_used = empty.capacity.bytes
    exact = initial(capacity=Capacity(MAX_ROWS - 5, MAX_BYTES - bytes_used))
    assert exact.capacity.rows == MAX_ROWS and exact.capacity.bytes == MAX_BYTES
    with pytest.raises(EnrollmentError, match="domain_enrollment_capacity"):
        initial(capacity=Capacity(MAX_ROWS - 4, 0))
    with pytest.raises(EnrollmentError, match="domain_enrollment_capacity"):
        initial(capacity=Capacity(0, MAX_BYTES - bytes_used + 1))
    assert exact.capacity.reserved_bytes == CLOSE_BYTES


@pytest.mark.parametrize(
    "part,key,value",
    (
        ("head", "fence", True),
        ("head", "state", "enrolled-other"),
        ("head", "close_reserved_rows", 1),
        ("head", "tail_sha256", "f" * 64),
        ("tail", "predecessor_sha256", "a" * 64),
        ("tail", "scope_sha256", "f" * 64),
        ("operation", "request_sha256", "f" * 64),
    ),
)
def test_stored_history_corruption_refuses_before_replay(part, key, value):
    first = initial()
    record = decode(getattr(first, part)) | {key: value}
    first = replace(first, **{part: canonical_json(record)})
    with pytest.raises(EnrollmentError):
        plan_transition(
            authority=authority(),
            command=command(authority()),
            capacity=first.capacity,
            head=first.head,
            history=((first.operation, first.tail),),
        )


@pytest.mark.parametrize(
    "state,remaining",
    (("issued", 5), ("held", 4), ("claimed", 3), ("unknown", 2), ("completed", 1)),
)
def test_retained_c10_reserves_every_future_tail_and_existing_completion_growth(state, remaining):
    assert remaining_c10_tails(state, False) == remaining
    assert remaining_c10_tails(state, True) == remaining - 1
    original = Capacity(10, 10000)
    reserved = reserve_c10(
        original,
        state=state,
        revoked=False,
        completion_rows=1,
        completion_bytes=12 * 1024**2,
        initial_tail_bytes=100,
    )
    assert reserved.reserved_rows == remaining + 1
    assert reserved.reserved_bytes == 12 * 1024**2 + remaining * RECORD_BYTES
    assert reserved.source_rows == 10 and reserved.source_bytes == 10000
    full = reserved.admit(rows=MAX_ROWS - reserved.rows, bytes_=MAX_BYTES - reserved.bytes)
    terminal = full.consume(
        reserved_rows=1, reserved_bytes=RECORD_BYTES, rows=1, bytes_=RECORD_BYTES
    )
    assert terminal.rows == MAX_ROWS and terminal.bytes == MAX_BYTES
    assert terminal.source_rows == full.source_rows and terminal.source_bytes == full.source_bytes


@pytest.mark.parametrize("value", (True, -1, 1.0, None, "1"))
def test_capacity_reservations_reject_untyped_or_negative_costs(value):
    with pytest.raises(EnrollmentError):
        Capacity(value, 0)
    with pytest.raises(EnrollmentError):
        Capacity(0, value)
    with pytest.raises(EnrollmentError):
        Capacity(0, 0).admit(rows=0, bytes_=value)


def test_terminal_growth_cannot_spend_another_reservation_or_overrun_its_bound():
    full = Capacity(0, 0, reserved_rows=2, reserved_bytes=CLOSE_BYTES)
    for values in (
        (3, CLOSE_BYTES, 1, 1),
        (2, CLOSE_BYTES + 1, 1, 1),
        (1, 100, 2, 1),
        (1, 100, 1, 101),
    ):
        rr, rb, rows, byte_count = values
        with pytest.raises(EnrollmentError):
            full.consume(reserved_rows=rr, reserved_bytes=rb, rows=rows, bytes_=byte_count)
