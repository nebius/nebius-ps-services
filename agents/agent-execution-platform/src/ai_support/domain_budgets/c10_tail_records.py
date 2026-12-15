"""Closed current C10/source data records. Syntax and arithmetic never establish custody."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from ai_support.deployment_control.domain_enrollment_authority import EnrollmentAuthorityRecord

from .enrollment_records import (
    CLOSE_BYTES,
    CLOSE_ROWS,
    HEAD_BYTES,
    MAX_BYTES,
    MAX_ROWS,
    RECORD_BYTES,
    EnrollmentCommand,
    EnrollmentError,
    closed,
    decode,
    digest,
    encode,
    natural,
    remaining_c10_tails,
    require,
    sha,
    text,
    utc6,
)

STATES = ("issued", "held", "claimed", "unknown", "completed")
TRANSITIONS = ("bind", "hold", "claim", "unknown", "complete", "revoke")
MODEL_PROFILE = "project-model-anonymous-synthetic-responses-v1"
PROFILES = (MODEL_PROFILE, "model-publication-component-v1")
IDENTITY_FIELDS = (
    "deployment_id",
    "environment_id",
    "verification_id",
    "reservation_id",
    "root_ledger_id",
    "operation_id",
    "profile",
    "tenant_policy_sha256",
    "plan_sha256",
    "fixture_request_sha256",
    "grant_record_sha256",
    "grant_sha256",
)
SNAPSHOT_FIELDS = (
    "reservation_revision",
    "operation_send_claimed_at",
    "state",
    "revoked_at",
    "reservation_request_sha256",
    "reservation_operation_id",
    "attempt_id",
    "claim_record_sha256",
    "completion_record_sha256",
    "report_sha256",
    "artifacts_sha256",
    "completion_terminal_revision",
    "settled_cost_microunits",
)
RESERVE_FIELDS = (
    "tail_rows",
    "completion_rows",
    "completion_bytes",
    "source_growth_rows",
    "source_growth_bytes",
    "qualification_rows",
    "qualification_bytes",
    "operation_growth_bytes",
)
GROWTH_FIELDS = (
    "ordinary_rows",
    "ordinary_bytes",
    "completion_rows",
    "completion_bytes",
    "additional_rows",
    "additional_bytes",
    "qualification_rows",
    "qualification_bytes",
    "operation_bytes",
)
HEAD_RESERVES = (
    "close_rows",
    "close_bytes",
    "c10_tail_rows",
    "c10_completion_rows",
    "c10_completion_bytes",
    "c10_source_growth_rows",
    "c10_source_growth_bytes",
    "c10_qualification_rows",
    "c10_qualification_bytes",
    "c10_operation_growth_bytes",
    "source_tail_rows",
    "source_plan_rows",
    "source_plan_bytes",
    "source_refusal_bytes",
)
HEAD_FIELDS = (
    "schema_version",
    "authority",
    "authority_sha256",
    "state",
    "revision",
    "fence",
    "inventory_sha256",
    "source_sha256",
    "tail_sequence",
    "tail_sha256",
    "c10_grant_count",
    "source_operation_count",
    "source_rows",
    "source_bytes",
    "metadata_rows",
    "metadata_bytes",
    "reserves",
)
REQUEST_FIELDS = (
    "identity",
    "qualification_binding",
    "transition",
    "before",
    "after",
    "source_before_sha256",
    "source_after_sha256",
    "growth",
    "bind_reserve",
)
RECEIPT_FIELDS = (
    "schema_version",
    "kind",
    "enrollment_id",
    "authority_sha256",
    "sequence",
    "tail_sha256",
    "request_sha256",
    "qualified_for_runtime",
)
TAIL_FIELDS = (
    "schema_version",
    "kind",
    "sequence",
    "predecessor_sha256",
    "enrollment_id",
    "authority_sha256",
    "body",
)
ENROLLMENT_BODY = (
    "request",
    "request_sha256",
    "before_revision",
    "before_fence",
    "revision",
    "fence",
    "state",
    "inventory_sha256",
    "source_rows",
    "source_bytes",
)
C10_BODY = (
    "request",
    "request_sha256",
    "previous_grant_tail_sha256",
    "reserve_before",
    "reserve_after",
)


def _no_float(value, depth=0):
    require(depth <= 24 and type(value) is not float)
    if type(value) is dict:
        for item in value.values():
            _no_float(item, depth + 1)
    elif type(value) in (list, tuple):
        for item in value:
            _no_float(item, depth + 1)


def _version(value):
    require(type(value) is int and value == 3)


def _enum(value, choices):
    require(type(value) is str and value in choices)


def _positive(value, maximum=2**53 - 1):
    require(natural(value, maximum) > 0)


def authority_record(value):
    """Validate only the inert application-domain projection."""
    _no_float(value)
    try:
        record = EnrollmentAuthorityRecord(encode(value, HEAD_BYTES))
        require(record.record["domain"] == "application_db", "domain_enrollment_scope")
        return record
    except (ValueError, TypeError, KeyError):
        raise EnrollmentError("domain_enrollment_scope") from None


def _identity(value):
    closed(value, IDENTITY_FIELDS)
    for name in IDENTITY_FIELDS[:5]:
        text(value[name])
    text(value["operation_id"])
    _enum(value["profile"], PROFILES)
    for name in IDENTITY_FIELDS[7:]:
        sha(value[name])


def grant_key(identity):
    _identity(identity)
    return encode([identity[k] for k in ("deployment_id", "environment_id", "verification_id")])


def _snapshot(value):
    closed(value, SNAPSHOT_FIELDS)
    _enum(value["state"], STATES)
    revision = natural(value["reservation_revision"])
    if value["operation_send_claimed_at"] is not None:
        utc6(value["operation_send_claimed_at"])
    revoked = value["revoked_at"] is not None
    if revoked:
        utc6(value["revoked_at"])
    require(
        revision
        >= dict(issued=1, held=2, claimed=3, unknown=4, completed=4)[value["state"]] + revoked
    )
    groups = (
        (("reservation_request_sha256", "reservation_operation_id"), value["state"] != "issued"),
        (
            ("attempt_id", "claim_record_sha256"),
            value["state"] in ("claimed", "unknown", "completed"),
        ),
        (
            (
                "completion_record_sha256",
                "report_sha256",
                "artifacts_sha256",
                "completion_terminal_revision",
                "settled_cost_microunits",
            ),
            value["state"] == "completed",
        ),
    )
    for names, present in groups:
        for name in names:
            item = value[name]
            if not present:
                require(item is None)
            elif name.endswith("sha256"):
                sha(item)
            elif name in ("reservation_operation_id", "attempt_id"):
                text(item)
            else:
                natural(item)
    if value["state"] == "completed":
        require(4 <= value["completion_terminal_revision"] <= revision - revoked)


def check_snapshot(identity, snapshot):
    _identity(identity)
    _snapshot(snapshot)
    expected_timestamp = identity["profile"] == MODEL_PROFILE and snapshot["state"] in (
        "claimed",
        "unknown",
        "completed",
    )
    require((snapshot["operation_send_claimed_at"] is not None) == expected_timestamp)
    if snapshot["state"] != "issued":
        require(snapshot["reservation_request_sha256"] == identity["fixture_request_sha256"])
        require(snapshot["reservation_operation_id"] == identity["operation_id"])
    if snapshot["state"] == "completed":
        require(identity["profile"] == MODEL_PROFILE)


def _reserve(value):
    closed(value, RESERVE_FIELDS)
    for name in RESERVE_FIELDS:
        natural(value[name], MAX_ROWS if name.endswith("rows") else MAX_BYTES)

    natural(value["qualification_rows"], 1)
    natural(value["operation_growth_bytes"], 262194)


def _growth(value):
    closed(value, GROWTH_FIELDS)
    for name in GROWTH_FIELDS:
        natural(value[name], MAX_ROWS if name.endswith("rows") else MAX_BYTES)
    natural(value["qualification_rows"], 1)
    natural(value["operation_bytes"], 262194)
    require((value["qualification_rows"] == 0) == (value["qualification_bytes"] == 0))


QUALIFICATION_FIELDS = (
    "tenant_id",
    "application_project_id",
    "configuration_id",
    "configuration_revision",
)


def qualification_binding(identity, binding):
    _identity(identity)
    if identity["profile"] != MODEL_PROFILE:
        require(binding is None)
        return
    closed(binding, QUALIFICATION_FIELDS)
    for name in QUALIFICATION_FIELDS[:3]:
        text(binding[name])
    _positive(binding["configuration_revision"])


def qualification_reserve(identity, snapshot, binding):
    """Exact initial allocation from inert original projections, never authority."""
    check_snapshot(identity, snapshot)
    qualification_binding(identity, binding)
    if identity["profile"] != MODEL_PROFILE or snapshot["state"] == "completed":
        return 0, 0, 0
    size = 2097152 + sum(len(binding[k].encode("utf-8")) for k in QUALIFICATION_FIELDS[:3])
    size += sum(
        len(identity[k].encode("utf-8"))
        for k in ("operation_id", "deployment_id", "environment_id")
    )
    size += len(str(binding["configuration_revision"])) + 223
    return 1, size, 262144 + 23 + (27 if snapshot["operation_send_claimed_at"] is None else 0)


def completion_reserve(identity, snapshot):
    """Exact retained-reader growth arithmetic, not evidence of original records.

    budget_allocation_inventory._reserves returns source and inventory byte
    growth. Inventory dominates for every unfinished record; completed records
    retain the original revocation/revision slack. Thus per-grant max agrees
    with that reader's max of the two aggregate sums.
    """
    check_snapshot(identity, snapshot)
    if snapshot["state"] == "completed":
        return (
            (0, 27 + max(0, 16 - len(str(snapshot["reservation_revision"]))))
            if snapshot["revoked_at"] is None
            else (0, 0)
        )
    mib = 1024**2
    missing = mib if snapshot["claim_record_sha256"] is None else 0
    missing += 64 if snapshot["reservation_request_sha256"] is None else 0
    missing += (
        len(identity["operation_id"].encode("utf-8"))
        if snapshot["reservation_operation_id"] is None
        else 0
    )
    missing += 128 if snapshot["attempt_id"] is None else 0
    missing += max(0, 9 - len(snapshot["state"].encode("utf-8")))
    reservation_bytes = len(identity["reservation_id"].encode("utf-8"))
    source = missing + 3 * mib + reservation_bytes + 3 * 64
    inventory = missing + max(0, 16 - len(str(snapshot["reservation_revision"])))
    cost = snapshot["settled_cost_microunits"]
    inventory += 16 if cost is None else max(0, 16 - len(str(cost)))
    inventory += 27 if snapshot["revoked_at"] is None else 0
    inventory += sum(
        len(identity[k].encode("utf-8"))
        for k in ("deployment_id", "environment_id", "verification_id")
    )
    inventory += reservation_bytes + 11 * mib + 3 * 64
    return 1, max(source, inventory)


def check_reserve(identity, snapshot, reserve, qualification, *, binding=False):
    _reserve(reserve)
    qualification_binding(identity, qualification)
    if binding:
        require(
            tuple(
                reserve[k]
                for k in ("qualification_rows", "qualification_bytes", "operation_growth_bytes")
            )
            == qualification_reserve(identity, snapshot, qualification),
            "domain_enrollment_capacity",
        )
    elif identity["profile"] != MODEL_PROFILE:
        require(
            all(
                reserve[k] == 0
                for k in ("qualification_rows", "qualification_bytes", "operation_growth_bytes")
            )
        )
    rows, bytes_ = completion_reserve(identity, snapshot)
    tails = remaining_c10_tails(snapshot["state"], snapshot["revoked_at"] is not None)
    if binding:
        require(
            (reserve["tail_rows"], reserve["completion_rows"], reserve["completion_bytes"])
            == (tails, rows, bytes_),
            "domain_enrollment_capacity",
        )
    else:
        require(
            reserve["tail_rows"] >= tails
            and reserve["completion_rows"] >= rows
            and reserve["completion_bytes"] >= bytes_,
            "domain_enrollment_capacity",
        )


def _request(value):
    closed(value, REQUEST_FIELDS)
    identity, after = value["identity"], value["after"]
    check_snapshot(identity, after)
    qualification_binding(identity, value["qualification_binding"])
    _enum(value["transition"], TRANSITIONS)
    for name in ("source_before_sha256", "source_after_sha256"):
        sha(value[name])
    _growth(value["growth"])
    if value["transition"] == "bind":
        require(value["before"] is None)
        check_reserve(
            identity, after, value["bind_reserve"], value["qualification_binding"], binding=True
        )
        require(all(value["growth"][k] == 0 for k in GROWTH_FIELDS[2:]))
    else:
        require(value["bind_reserve"] is None)
        check_snapshot(identity, value["before"])
        require(value["growth"]["ordinary_rows"] == value["growth"]["ordinary_bytes"] == 0)


def _receipt(value):
    closed(value, RECEIPT_FIELDS)
    _version(value["schema_version"])
    _enum(value["kind"], ("enroll", "close", *TRANSITIONS, "admit", "plan", "refuse"))
    text(value["enrollment_id"])
    for name in ("authority_sha256", "tail_sha256", "request_sha256"):
        sha(value[name])
    _positive(value["sequence"], MAX_ROWS)
    require(value["qualified_for_runtime"] is False)


def _command(value):
    _no_float(value)
    return EnrollmentCommand(encode(value))


def _tail(value):
    closed(value, TAIL_FIELDS)
    _version(value["schema_version"])
    _enum(value["kind"], ("enrollment", "c10", "source"))
    sequence = natural(value["sequence"], MAX_ROWS)
    require(sequence > 0)
    if sequence == 1:
        require(value["predecessor_sha256"] is None)
    else:
        sha(value["predecessor_sha256"])
    text(value["enrollment_id"])
    sha(value["authority_sha256"])
    body = value["body"]
    if value["kind"] == "enrollment":
        closed(body, ENROLLMENT_BODY)
        cmd = _command(body["request"])
        request = cmd.record
        target = 1 if request["action"] == "enroll" else 2
        for name in (
            "before_revision",
            "before_fence",
            "revision",
            "fence",
            "source_rows",
            "source_bytes",
        ):
            natural(body[name])
        require(body["before_revision"] == body["before_fence"] == target - 1)
        require(body["revision"] == body["fence"] == target)
        require(body["state"] == ("enrolled" if target == 1 else "closed"))
        require(request["expected_revision"] == request["expected_fence"] == target - 1)
        require(
            request["enrollment_id"] == value["enrollment_id"]
            and request["authority_sha256"] == value["authority_sha256"]
        )
        sha(body["inventory_sha256"])
        natural(body["source_rows"], MAX_ROWS)
        natural(body["source_bytes"], MAX_BYTES)
    elif value["kind"] == "source":
        from .source_tail_records import check_tail_body

        check_tail_body(body)
    else:
        closed(body, C10_BODY)
        _request(body["request"])
        request = body["request"]
        if request["transition"] == "bind":
            require(body["previous_grant_tail_sha256"] is None and body["reserve_before"] is None)
            require(body["reserve_after"] == request["bind_reserve"])
        else:
            sha(body["previous_grant_tail_sha256"])
            check_reserve(
                request["identity"],
                request["before"],
                body["reserve_before"],
                request["qualification_binding"],
            )
        check_reserve(
            request["identity"],
            request["after"],
            body["reserve_after"],
            request["qualification_binding"],
        )
    sha(body["request_sha256"])
    require(body["request_sha256"] == digest(encode(body["request"])))


def _operation(value):
    closed(value, ("schema_version", "request", "request_sha256", "receipt"))
    _version(value["schema_version"])
    cmd = _command(value["request"])
    expected = 0 if cmd.record["action"] == "enroll" else 1
    require(cmd.record["expected_revision"] == cmd.record["expected_fence"] == expected)
    require(value["request_sha256"] == cmd.digest)
    _receipt(value["receipt"])
    receipt = value["receipt"]
    require(receipt["kind"] == cmd.record["action"] and receipt["request_sha256"] == cmd.digest)
    require(
        receipt["enrollment_id"] == cmd.record["enrollment_id"]
        and receipt["authority_sha256"] == cmd.record["authority_sha256"]
    )


def capacity_totals(value):
    reserve = value["reserves"]
    rows = (
        value["source_rows"]
        + value["metadata_rows"]
        + sum(reserve[k] for k in HEAD_RESERVES if k.endswith("rows"))
    )
    bytes_ = (
        value["source_bytes"]
        + value["metadata_bytes"]
        + sum(reserve[k] for k in HEAD_RESERVES if k.endswith("bytes"))
        + (reserve["c10_tail_rows"] + reserve["source_tail_rows"]) * RECORD_BYTES
    )
    return rows, bytes_


def _head(value):
    closed(value, HEAD_FIELDS)
    _version(value["schema_version"])
    authority = authority_record(value["authority"])
    require(value["authority_sha256"] == authority.digest)
    _enum(value["state"], ("enrolled", "closed"))
    target = 1 if value["state"] == "enrolled" else 2
    for name in (
        "revision",
        "fence",
        "tail_sequence",
        "c10_grant_count",
        "source_operation_count",
        "source_rows",
        "metadata_rows",
    ):
        natural(value[name], MAX_ROWS)
    require(value["revision"] == value["fence"] == target)
    require(
        target <= value["tail_sequence"]
        and value["c10_grant_count"] <= min(1024, value["tail_sequence"] - target)
    )
    require(
        value["source_operation_count"]
        <= value["tail_sequence"] - target - value["c10_grant_count"]
    )
    for name in ("inventory_sha256", "source_sha256", "tail_sha256"):
        sha(value[name])
    for name in ("source_bytes", "metadata_bytes"):
        natural(value[name], MAX_BYTES)
    require(value["metadata_rows"] == 1 + target + value["tail_sequence"])
    require(
        value["metadata_bytes"] == HEAD_BYTES + RECORD_BYTES * (target + value["tail_sequence"])
    )
    closed(value["reserves"], HEAD_RESERVES)
    for name in HEAD_RESERVES:
        natural(value["reserves"][name], MAX_ROWS if name.endswith("rows") else MAX_BYTES)
    require(value["reserves"]["close_rows"] == (CLOSE_ROWS if target == 1 else 0))
    require(value["reserves"]["close_bytes"] == (CLOSE_BYTES if target == 1 else 0))
    rows, bytes_ = capacity_totals(value)
    require(rows <= MAX_ROWS and bytes_ <= MAX_BYTES, "domain_enrollment_capacity")


@dataclass(frozen=True, slots=True, repr=False)
class _Record:
    canonical_bytes: bytes
    maximum: ClassVar[int] = RECORD_BYTES
    validator: ClassVar = None

    def __post_init__(self):
        self.validator(decode(self.canonical_bytes, self.maximum))

    @classmethod
    def from_record(cls, value):
        _no_float(value)
        cls.validator(value)
        return cls(encode(value, cls.maximum))

    @property
    def record(self):
        return decode(self.canonical_bytes, self.maximum)

    @property
    def digest(self):
        return digest(self.canonical_bytes)


class GrantIdentity(_Record):
    __slots__ = ()
    validator = staticmethod(_identity)


class GrantSnapshot(_Record):
    __slots__ = ()
    validator = staticmethod(_snapshot)


class GrantReserve(_Record):
    __slots__ = ()
    validator = staticmethod(_reserve)


class C10Growth(_Record):
    __slots__ = ()
    validator = staticmethod(_growth)


class C10Request(_Record):
    __slots__ = ()
    validator = staticmethod(_request)


class C10Receipt(_Record):
    __slots__ = ()
    validator = staticmethod(_receipt)


class C10Tail(_Record):
    __slots__ = ()
    validator = staticmethod(_tail)


class C10Operation(_Record):
    __slots__ = ()
    validator = staticmethod(_operation)


class C10Head(_Record):
    __slots__ = ()
    maximum = HEAD_BYTES
    validator = staticmethod(_head)
