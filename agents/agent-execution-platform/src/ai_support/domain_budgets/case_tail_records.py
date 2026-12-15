"""Versioned Case ledger data, never enrollment, funding or execution authority.

One v4 head and ordered v4 tails describe the Case contribution only. An inert
v3 accounting snapshot contributes its complete prior costs unchanged. No v3
record is rewritten and no model qualification reserve can fund a Case row.
Receipts are derived views of tails and have no separate storage row.
"""

from __future__ import annotations

from ai_support.contracts import canonical_json
from ai_support.deployment_control import c10_source_footprint as footprint
from ai_support.deployment_control.c10_source_delta import _PhysicalChange
from ai_support.deployment_control.case_verification_records import PROFILE
from ai_support.deployment_control.case_verification_schema import (
    OBSERVATION_LIMIT,
    OBSERVATIONS,
    ORIGINAL_LIMIT,
    ORIGINALS,
    REPORT_LIMIT,
)

from .c10_tail_records import _Record
from .enrollment_records import (
    CLOSE_BYTES,
    CLOSE_ROWS,
    HEAD_BYTES,
    MAX_BYTES,
    MAX_ROWS,
    RECORD_BYTES,
    closed,
    digest,
    natural,
    operation_id,
    require,
    sha,
    utc6,
)

VERSION = 4
PLAN = "configuration_verification_plans"
GRANT = "configuration_verification_grants"
BUDGET = "configuration_verification_budgets"
COMPLETION = "configuration_verification_completions"
CLAIM_LIMIT = 65536
PLAN_LIMIT = 65536
RECEIPT_LIMIT = 1024**2
MANIFEST_LIMIT = 8 * 1024**2
TRANSITIONS = {
    "prepare": {ORIGINALS, PLAN},
    "issue": {GRANT, BUDGET},
    "hold": {GRANT},
    "claim": {GRANT},
    "unknown": {GRANT, OBSERVATIONS},
    "complete": {GRANT, OBSERVATIONS, COMPLETION},
    "reconcile": {GRANT, COMPLETION},
    "revoke": {GRANT},
}
RESERVES = (
    "tail_rows",
    "original_bytes",
    "plan_bytes",
    "grant_bytes",
    "observation_rows",
    "observation_bytes",
    "completion_rows",
    "completion_bytes",
)
_COMMON = ("schema_version", "profile", "base_sha256", "sequence", "qualified_for_runtime")
_EVENT = ("operation_id", "transition", "command_sha256")
_SCOPE = ("deployment_id", "environment_id")
_BLOBS = {
    (ORIGINALS, "record"): ORIGINAL_LIMIT,
    (OBSERVATIONS, "record"): OBSERVATION_LIMIT,
    (OBSERVATIONS, "report"): REPORT_LIMIT,
    (PLAN, "record"): PLAN_LIMIT,
    (PLAN, "template_bytes"): ORIGINAL_LIMIT,
    (GRANT, "record"): 1024**2,
    (GRANT, "claim_receipt"): CLAIM_LIMIT,
    (COMPLETION, "record"): RECEIPT_LIMIT,
    (COMPLETION, "report"): REPORT_LIMIT,
    (COMPLETION, "artifacts"): MANIFEST_LIMIT,
}


def _component(name, keys, names):
    return footprint._Table(
        "aep." + name,
        (*_SCOPE, *keys),
        tuple(
            footprint._Column(k, "bytea" if (name, k) in _BLOBS else "text", False)
            for k in (*_SCOPE, "record", "record_sha256", *names)
        ),
        "existing-protected-owner",
    )


# Match the protected descriptor order and the existing physical scanner's
# typed key and cell hashing. These descriptors do not register either table.
CASE_TABLES = (
    _component(ORIGINALS, ("operation_id",), ("operation_id",)),
    _component(
        OBSERVATIONS,
        ("verification_id", "attempt_id"),
        ("verification_id", "attempt_id", "operation_id", "report", "report_sha256"),
    ),
)
_TABLES = {
    t.name.removeprefix("aep."): t
    for t in (*footprint._TABLES, *CASE_TABLES)
    if t.name.removeprefix("aep.") in {ORIGINALS, OBSERVATIONS, PLAN, GRANT, COMPLETION, BUDGET}
}


def physical_row(relation, values):
    """Project actual raw columns into (typed PK, immutable fingerprint, octets)."""
    require(relation in _TABLES)
    table = _TABLES[relation]
    closed(values, tuple(c.name for c in table.columns))
    cells, total = {}, 0
    for col in table.columns:
        name = col.name
        value = values[name]
        if value is None:
            require(col.nullable)
            length = 0
        elif col.sql_type == "bytea":
            require(type(value) is bytes and 0 < len(value) <= _BLOBS[relation, name])
            length, value = len(value), digest(value)
            digest_key = "template_sha256" if name == "template_bytes" else name + "_sha256"
            if digest_key in values:
                require(values[digest_key] == value)
        else:
            if col.sql_type == "bigint":
                value = str(natural(value))
            elif col.sql_type == "timestamptz":
                utc6(value)
            elif name.endswith("_sha256"):
                sha(value)
            else:
                operation_id(value)
            length = len(value.encode("utf-8"))
        total += length
        cells[name] = footprint._cell(col, value is None, length, value)
    key = [cells[k] for k in table.primary_key]
    row = {
        "format": "aep.current-source-row.v1",
        "table": table.name,
        "key": key,
        "cells": [digest(canonical_json(c)) for c in cells.values()],
    }
    return canonical_json(key), digest(canonical_json(row)), total


def physical_change(relation, before, after):
    key, fingerprint, size = physical_row(relation, after)
    prior = None
    if before is not None:
        old_key, old, length = physical_row(relation, before)
        require(key == old_key and old != fingerprint)
        prior = old, length
    return _PhysicalChange(relation, key, prior, (fingerprint, size))


def witnesses(changes):
    require(type(changes) is tuple and 1 <= len(changes) <= 3)

    def row(pair):
        require(type(pair) is tuple and len(pair) == 2)
        require(natural(pair[1], MAX_BYTES) > 0)
        return {"sha256": sha(pair[0]), "bytes": pair[1]}

    result = []
    for item in changes:
        require(
            type(item) is _PhysicalChange
            and type(item.relation) is str
            and item.relation in _TABLES
        )
        result.append(
            {
                "relation": item.relation,
                "key_sha256": digest(item.key),
                "before": None if item.before is None else row(item.before),
                "after": row(item.after),
            }
        )
    return result


def _changes(action, changes):
    require(type(changes) is list and len(changes) == len(TRANSITIONS[action]))
    names = []
    for change in changes:
        closed(change, ("relation", "key_sha256", "before", "after"))
        name = change["relation"]
        names.append(name)
        sha(change["key_sha256"])
        before = change["before"]
        if name != BUDGET:
            require((before is not None) == (name == GRANT and action != "issue"))
        for row in (change["after"],) if before is None else (before, change["after"]):
            closed(row, ("sha256", "bytes"))
            sha(row["sha256"])
            require(natural(row["bytes"], MAX_BYTES) > 0)
        require(before is None or before["sha256"] != change["after"]["sha256"])
    require(names == sorted(TRANSITIONS[action]))


def empty_reserve():
    return dict.fromkeys(RESERVES, 0)


def _reserve(value):
    closed(value, RESERVES)
    for name, amount in value.items():
        natural(amount, MAX_ROWS if name.endswith("_rows") else MAX_BYTES)


def preparation_reserve(original, rows):
    """Retain even unused preparation capacity under this operation."""
    lengths = {item.relation: item.after[1] for item in rows}
    plan = original.plan.record
    selector = plan["selector"]
    keys = sum(len(selector[k].encode()) for k in (*_SCOPE, "operation_id"))
    reserve = empty_reserve()
    reserve["original_bytes"] = keys + ORIGINAL_LIMIT + 64 - lengths[ORIGINALS]
    reserve["plan_bytes"] = keys + PLAN_LIMIT + ORIGINAL_LIMIT + 4 * 64 + 16 - lengths[PLAN]
    _reserve(reserve)
    return reserve


def issue_reserve(reserve, record):
    """Bound all remaining positive growth before a grant can be claimed.

    Holding shortens 'issued' to 'held'. Its two lost bytes cannot offset the
    later growth from 'held' to 'completed'. Five tails cover hold, claim,
    unknown, reconciliation and revoke. No skipped branch refunds its slot.
    """
    value = record.record
    grant = value["grant"]
    scope = sum(len(grant[k].encode()) for k in (*_SCOPE, "verification_id"))
    operation = len(value["operation_id"].encode())
    reservation = len(grant["budget"]["reservation_id"].encode())
    result = dict(
        reserve,
        tail_rows=5,
        # Request hash, operation, attempt, claim, state growth, revision,
        # settlement and the exact UTC6 revocation timestamp respectively.
        grant_bytes=64 + operation + 128 + CLAIM_LIMIT + 5 + 15 + 16 + 27,
        observation_rows=1,
        observation_bytes=scope + operation + 128 + OBSERVATION_LIMIT + REPORT_LIMIT + 2 * 64,
        completion_rows=1,
        completion_bytes=scope
        + reservation
        + RECEIPT_LIMIT
        + REPORT_LIMIT
        + MANIFEST_LIMIT
        + 3 * 64,
    )
    _reserve(result)
    return result


def consume(reserve, changes):
    result = dict(reserve)
    result["tail_rows"] -= 1
    for row in changes:
        bucket = {GRANT: "grant", OBSERVATIONS: "observation", COMPLETION: "completion"}[
            row.relation
        ]
        if row.relation != GRANT:
            result[bucket + "_rows"] -= row.growth[0]
        result[bucket + "_bytes"] -= row.growth[1]
    _reserve(result)
    return result


def _common(value, fields):
    closed(value, (*_COMMON, *fields))
    require(natural(value["schema_version"]) == VERSION and value["profile"] == PROFILE)
    require(value["qualified_for_runtime"] is False)
    sha(value["base_sha256"])
    require(natural(value["sequence"], MAX_ROWS) > 0)


def _event(value):
    operation_id(value["operation_id"])
    require(type(value["transition"]) is str and value["transition"] in TRANSITIONS)
    sha(value["command_sha256"])


def _tail(value):
    _common(
        value,
        (
            *_EVENT,
            "predecessor_sha256",
            "previous_operation_sha256",
            "source_before_sha256",
            "source_after_sha256",
            "changes",
            "reserve_before",
            "reserve_after",
        ),
    )
    _event(value)
    for key in ("predecessor_sha256", "source_before_sha256", "source_after_sha256"):
        sha(value[key])
    require(value["source_after_sha256"] != value["source_before_sha256"])
    previous = value["previous_operation_sha256"]
    require((previous is None) == (value["transition"] == "prepare"))
    if previous is not None:
        sha(previous)
    _reserve(value["reserve_before"])
    _reserve(value["reserve_after"])
    _changes(value["transition"], value["changes"])


def _receipt(value):
    _common(value, (*_EVENT, "tail_sha256"))
    _event(value)
    sha(value["tail_sha256"])


def capacity(value):
    """Aggregate prior commitments, Case sources, metadata and reserves once."""
    r = value["reserves"]
    return (
        value["base_rows"]
        + value["close_rows"]
        + value["source_rows"]
        + 1
        + value["sequence"]
        + sum(r[k] for k in r if k.endswith("_rows")),
        value["base_bytes"]
        + value["close_bytes"]
        + value["source_bytes"]
        + HEAD_BYTES
        + (value["sequence"] + r["tail_rows"]) * RECORD_BYTES
        + sum(r[k] for k in r if k.endswith("_bytes")),
    )


def _head(value):
    _common(
        value,
        (
            "tail_sha256",
            "source_sha256",
            "grant_count",
            "base_rows",
            "base_bytes",
            "close_rows",
            "close_bytes",
            "source_rows",
            "source_bytes",
            "reserves",
        ),
    )
    sha(value["tail_sha256"])
    sha(value["source_sha256"])
    natural(value["grant_count"], 1024)
    for key in ("base", "close", "source"):
        natural(value[key + "_rows"], MAX_ROWS)
        natural(value[key + "_bytes"], MAX_BYTES)
    require((value["close_rows"], value["close_bytes"]) == (CLOSE_ROWS, CLOSE_BYTES))
    _reserve(value["reserves"])
    rows, size = capacity(value)
    require(rows <= MAX_ROWS and size <= MAX_BYTES, "domain_enrollment_capacity")


class CaseHead(_Record):
    __slots__ = ()
    maximum = HEAD_BYTES
    validator = staticmethod(_head)


class CaseTail(_Record):
    __slots__ = ()
    validator = staticmethod(_tail)


class CaseReceipt(_Record):
    __slots__ = ()
    validator = staticmethod(_receipt)

    @classmethod
    def from_tail(cls, tail):
        require(type(tail) is CaseTail)
        value = tail.record
        return cls.from_record(
            {**{k: value[k] for k in (*_COMMON, *_EVENT)}, "tail_sha256": tail.digest}
        )
