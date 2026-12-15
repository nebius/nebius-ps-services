"""Pure enrollment transition planning; no persistence or original-owner authority."""

from __future__ import annotations

from dataclasses import dataclass

from ai_support.deployment_control.domain_enrollment_authority import EnrollmentAuthorityRecord

from .enrollment_records import (
    CLOSE_BYTES,
    CLOSE_ROWS,
    HEAD_BYTES,
    MAX_INTEGER,
    RECORD_BYTES,
    Capacity,
    EnrollmentCommand,
    closed,
    decode,
    digest,
    encode,
    natural,
    require,
    sha,
)

HEAD_FIELDS = (
    "schema_version",
    "authority",
    "authority_sha256",
    "state",
    "revision",
    "fence",
    "inventory_sha256",
    "tail_sha256",
    "close_reserved_rows",
    "close_reserved_bytes",
)
TAIL_FIELDS = ("schema_version", "predecessor_sha256", "scope_sha256", "receipt_body")
RECEIPT_FIELDS = (
    "schema_version",
    "authority",
    "authority_sha256",
    "request_sha256",
    "operation_id",
    "action",
    "before_revision",
    "before_fence",
    "revision",
    "fence",
    "state",
    "inventory_sha256",
    "qualified_for_runtime",
)
OPERATION_FIELDS = ("schema_version", "request", "request_sha256", "receipt")


@dataclass(frozen=True, slots=True, repr=False)
class TransitionPlan:
    """Inert bytes for a separately authenticated transactional writer."""

    head: bytes
    operation: bytes
    tail: bytes
    receipt: bytes
    capacity: Capacity
    replay: bool


def _head(raw, authority):
    value = closed(decode(raw, HEAD_BYTES), HEAD_FIELDS)
    require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    require(
        value["authority"] == authority.record and value["authority_sha256"] == authority.digest,
        "domain_enrollment_scope",
    )
    require(type(value["state"]) is str and value["state"] in ("enrolled", "closed"))
    revision, fence = natural(value["revision"]), natural(value["fence"])
    require(revision > 0 and fence > 0)
    sha(value["inventory_sha256"])
    sha(value["tail_sha256"])
    require(
        type(value["close_reserved_rows"]) is int and type(value["close_reserved_bytes"]) is int
    )
    require(
        (value["close_reserved_rows"], value["close_reserved_bytes"])
        == ((CLOSE_ROWS, CLOSE_BYTES) if value["state"] == "enrolled" else (0, 0))
    )
    return value


def _operation(raw, tail_raw, authority):
    value = closed(decode(raw), OPERATION_FIELDS)
    require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    command = EnrollmentCommand(encode(value["request"]))
    request = command.record
    require(command.digest == value["request_sha256"])
    receipt = closed(value["receipt"], (*RECEIPT_FIELDS, "tail_sha256"))
    tail = closed(decode(tail_raw), TAIL_FIELDS)
    require(type(tail["schema_version"]) is int and tail["schema_version"] == 1)
    require(type(receipt["schema_version"]) is int and receipt["schema_version"] == 1)
    require(
        receipt["authority"] == authority.record
        and receipt["authority_sha256"] == authority.digest
        and request["authority_sha256"] == authority.digest
        and request["enrollment_id"] == authority.record["enrollment_id"],
        "domain_enrollment_scope",
    )
    require(
        receipt["request_sha256"] == command.digest
        and receipt["operation_id"] == request["operation_id"]
        and receipt["action"] == request["action"]
        and receipt["qualified_for_runtime"] is False
    )
    for key in ("before_revision", "before_fence", "revision", "fence"):
        natural(receipt[key])
    require(
        receipt["before_revision"] == request["expected_revision"]
        and receipt["before_fence"] == request["expected_fence"]
        and receipt["revision"] == receipt["before_revision"] + 1
        and receipt["fence"] == receipt["before_fence"] + 1
    )
    require(receipt["state"] == ("enrolled" if request["action"] == "enroll" else "closed"))
    sha(receipt["inventory_sha256"])
    require(
        receipt["tail_sha256"] == digest(tail_raw)
        and tail["scope_sha256"] == authority.digest
        and tail["receipt_body"] == {k: receipt[k] for k in RECEIPT_FIELDS}
    )
    if tail["predecessor_sha256"] is not None:
        sha(tail["predecessor_sha256"])
    return command, receipt, tail


def plan_transition(*, authority, command, capacity, inventory_sha256=None, head=None, history=()):
    """Calculate one immutable transition over supplied *data*, never authorize it.

    Only the original-owned kernel may supply authenticated source capture and
    persisted records. This pure planner is also suitable for explicitly synthetic
    accounting controls. Close uses the retained inventory identity and reservation;
    it neither scans original tables nor grants use of retained liabilities.
    """
    require(type(authority) is EnrollmentAuthorityRecord and type(command) is EnrollmentCommand)
    require(type(capacity) is Capacity and type(history) is tuple and len(history) <= 2)
    request = command.record
    require(
        request["authority_sha256"] == authority.digest
        and request["enrollment_id"] == authority.record["enrollment_id"],
        "domain_enrollment_scope",
    )
    previous = _head(head, authority) if head is not None else None
    require((previous is None) == (not history), "domain_enrollment_history")
    predecessor, actions, operations = None, set(), set()
    matched = None
    last_receipt = None
    for pair in history:
        require(type(pair) is tuple and len(pair) == 2, "domain_enrollment_history")
        old, receipt, tail = _operation(*pair, authority)
        old_request = old.record
        require(
            tail["predecessor_sha256"] == predecessor
            and old_request["action"] not in actions
            and old_request["operation_id"] not in operations,
            "domain_enrollment_history",
        )
        require(
            old_request["action"] == ("enroll" if predecessor is None else "close"),
            "domain_enrollment_history",
        )
        require(
            old_request["expected_revision"]
            == (0 if last_receipt is None else last_receipt["revision"])
            and old_request["expected_fence"]
            == (0 if last_receipt is None else last_receipt["fence"]),
            "domain_enrollment_history",
        )
        predecessor = digest(pair[1])
        actions.add(old_request["action"])
        operations.add(old_request["operation_id"])
        if old_request["operation_id"] == request["operation_id"]:
            require(old.canonical_bytes == command.canonical_bytes, "domain_enrollment_conflict")
            matched = (pair, receipt)
        last_receipt = receipt
    if previous is not None:
        require(
            previous["tail_sha256"] == predecessor
            and all(
                previous[k] == last_receipt[k]
                for k in ("state", "revision", "fence", "inventory_sha256")
            ),
            "domain_enrollment_history",
        )
    if matched is not None:
        pair, receipt = matched
        return TransitionPlan(head, pair[0], pair[1], encode(receipt), capacity, True)
    require(request["action"] not in actions, "domain_enrollment_conflict")
    if request["action"] == "enroll":
        require(previous is None, "domain_enrollment_conflict")
        sha(inventory_sha256)
        revision, fence, state = 1, 1, "enrolled"
        reserved_rows, reserved_bytes = CLOSE_ROWS, CLOSE_BYTES
    else:
        require(
            previous is not None and previous["state"] == "enrolled", "domain_enrollment_closed"
        )
        require(
            request["expected_revision"] == previous["revision"]
            and request["expected_fence"] == previous["fence"],
            "domain_enrollment_cas",
        )
        require(previous["revision"] < MAX_INTEGER and previous["fence"] < MAX_INTEGER)
        require(inventory_sha256 is None, "domain_enrollment_close_rescan")
        inventory_sha256 = previous["inventory_sha256"]
        revision, fence, state = previous["revision"] + 1, previous["fence"] + 1, "closed"
        reserved_rows, reserved_bytes = 0, 0
    body = {
        "schema_version": 1,
        "authority": authority.record,
        "authority_sha256": authority.digest,
        "request_sha256": command.digest,
        "operation_id": request["operation_id"],
        "action": request["action"],
        "before_revision": request["expected_revision"],
        "before_fence": request["expected_fence"],
        "revision": revision,
        "fence": fence,
        "state": state,
        "inventory_sha256": inventory_sha256,
        "qualified_for_runtime": False,
    }
    tail = encode(
        {
            "schema_version": 1,
            "predecessor_sha256": predecessor,
            "scope_sha256": authority.digest,
            "receipt_body": body,
        }
    )
    receipt = {**body, "tail_sha256": digest(tail)}
    operation = encode(
        {
            "schema_version": 1,
            "request": request,
            "request_sha256": command.digest,
            "receipt": receipt,
        }
    )
    new_head = encode(
        {
            "schema_version": 1,
            "authority": authority.record,
            "authority_sha256": authority.digest,
            "state": state,
            "revision": revision,
            "fence": fence,
            "inventory_sha256": inventory_sha256,
            "tail_sha256": digest(tail),
            "close_reserved_rows": reserved_rows,
            "close_reserved_bytes": reserved_bytes,
        },
        HEAD_BYTES,
    )
    if previous is None:
        after = capacity.admit(
            rows=3,
            bytes_=HEAD_BYTES + 2 * RECORD_BYTES,
            future_rows=CLOSE_ROWS,
            future_bytes=CLOSE_BYTES,
        )
    else:
        # Charge complete record ceilings. The head's full ceiling was charged at
        # enrollment; close never refunds a smaller head, operation or tail.
        growth = 2 * RECORD_BYTES
        after = capacity.consume(
            reserved_rows=CLOSE_ROWS, reserved_bytes=CLOSE_BYTES, rows=2, bytes_=growth
        )
    return TransitionPlan(new_head, operation, tail, encode(receipt), after, False)
