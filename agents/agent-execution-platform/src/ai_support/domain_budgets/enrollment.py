"""Private transactional storage primitives; only genuine original custody may admit effects."""

from psycopg.pq import TransactionStatus

from .enrollment_guard import _assert_held
from .enrollment_records import Capacity, decode, require
from .enrollment_transitions import TransitionPlan


def _read(connection):
    """Read under the already-entered guard, source locks and then head lock."""
    require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _assert_held(connection)
    row = connection.execute(
        "SELECT record,source_rows,source_bytes,metadata_rows,metadata_bytes,reserved_rows,reserved_bytes "
        "FROM aep.domain_enrollment_head WHERE singleton FOR UPDATE"
    ).fetchone()
    operations = connection.execute(
        "SELECT action,operation_id,record FROM aep.domain_enrollment_operations ORDER BY CASE action WHEN 'enroll' THEN 0 ELSE 1 END"
    ).fetchall()
    tails = connection.execute(
        "SELECT sequence,record FROM aep.domain_enrollment_tail ORDER BY sequence"
    ).fetchall()
    require(len(operations) == len(tails) <= 2, "domain_enrollment_history")
    if row is None:
        require(not operations and not tails, "domain_enrollment_history")
        return None, (), None
    require(len(operations) in (1, 2), "domain_enrollment_history")
    require(
        [sequence for sequence, _ in tails] == list(range(1, len(tails) + 1)),
        "domain_enrollment_history",
    )
    for action, operation_id, raw in operations:
        request = decode(raw)["request"]
        require(
            request["action"] == action and request["operation_id"] == operation_id,
            "domain_enrollment_history",
        )
    capacity = Capacity(*row[1:])
    require(capacity.metadata_rows == 1 + 2 * len(operations), "domain_enrollment_history")
    history = tuple(
        (operation[2], tail[1]) for operation, tail in zip(operations, tails, strict=True)
    )
    return row[0], history, capacity


def _persist(connection, plan):
    """Atomic writer used after authentication or by an explicitly synthetic fixture.

    It is deliberately private and cannot turn a supplied connection, transition
    plan or inventory DTO into original custody. Runtime has no table privileges.
    """
    require(type(plan) is TransitionPlan)
    require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _assert_held(connection)
    if plan.replay:
        return plan.receipt
    operation = decode(plan.operation)
    request = operation["request"]
    capacity = plan.capacity
    values = (
        plan.head,
        capacity.source_rows,
        capacity.source_bytes,
        capacity.metadata_rows,
        capacity.metadata_bytes,
        capacity.reserved_rows,
        capacity.reserved_bytes,
    )
    if request["action"] == "enroll":
        connection.execute(
            "INSERT INTO aep.domain_enrollment_head "
            "(singleton,record,source_rows,source_bytes,metadata_rows,metadata_bytes,reserved_rows,reserved_bytes) "
            "VALUES (true,%s,%s,%s,%s,%s,%s,%s)",
            values,
        )
        sequence = 1
    else:
        row = connection.execute(
            "UPDATE aep.domain_enrollment_head SET record=%s,source_rows=%s,source_bytes=%s,"
            "metadata_rows=%s,metadata_bytes=%s,reserved_rows=%s,reserved_bytes=%s "
            "WHERE singleton AND (convert_from(record,'UTF8')::jsonb->>'revision')::bigint=%s "
            "AND (convert_from(record,'UTF8')::jsonb->>'fence')::bigint=%s RETURNING singleton",
            (*values, request["expected_revision"], request["expected_fence"]),
        ).fetchone()
        require(row == (True,), "domain_enrollment_cas")
        sequence = 2
    connection.execute(
        "INSERT INTO aep.domain_enrollment_operations (action,operation_id,record) VALUES (%s,%s,%s)",
        (request["action"], request["operation_id"], plan.operation),
    )
    connection.execute(
        "INSERT INTO aep.domain_enrollment_tail (sequence,record) VALUES (%s,%s)",
        (sequence, plan.tail),
    )
    head, history, stored_capacity = _read(connection)
    require(
        head == plan.head
        and history[-1] == (plan.operation, plan.tail)
        and stored_capacity == plan.capacity,
        "domain_enrollment_incomplete",
    )
    return plan.receipt
