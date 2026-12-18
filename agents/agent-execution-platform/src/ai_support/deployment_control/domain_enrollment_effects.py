"""Fixed original-owned enrollment effects; detached readback grants no authority."""

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime

from ai_support.domain_budgets import c10_tail_storage as current
from ai_support.domain_budgets import enrollment as historical
from ai_support.domain_budgets.c10_tail_records import C10Head, C10Operation
from ai_support.domain_budgets.c10_tail_transitions import plan_enroll
from ai_support.domain_budgets.enrollment_records import (
    HEAD_BYTES,
    Capacity,
    decode,
    encode,
    require,
    utc6,
)
from ai_support.domain_budgets.enrollment_transitions import plan_transition

from .c10_source_delta import _source_change_current
from .c10_source_footprint import _capture_current
from .domain_enrollment_authority import _load
from .domain_enrollment_bootstrap import _empty_application
from .domain_enrollment_inventory import _capture, _capture_nonapplication
from .domain_enrollment_policy import _prepare


@dataclass(frozen=True, slots=True, repr=False)
class EnrollmentReadback:
    """Detached original receipt and independently observed current head/source."""

    domain: str
    authority_sha256: str
    command_sha256: str
    operation_bytes: bytes
    receipt_bytes: bytes
    head_bytes: bytes
    inventory_sha256: str
    tail_sequence: int
    tail_sha256: str
    source_sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _scope(owner, authority, command):
    authority.recheck()
    require(authority._owner is owner, "domain_enrollment_owner_unavailable")
    request, purpose = command.record, authority.record.record
    require(
        purpose["domain"] == owner._lineage.originals.profile.domain
        and request["authority_sha256"] == authority.record.digest
        and request["enrollment_id"] == purpose["enrollment_id"],
        "domain_enrollment_scope",
    )
    owner._local()


def _open_window(authority):
    purpose = authority.record.record
    require(
        utc6(purpose["window_start"]) <= datetime.now(UTC) < utc6(purpose["window_end"]),
        "domain_enrollment_window",
    )


@contextmanager
def _transaction(owner):
    if owner._lineage.originals.profile.domain == "application_db":
        with owner._current_source_transaction() as lease:
            yield owner._opened_connection, lease
    else:
        with owner._historical_transaction() as connection:
            yield connection, None


def _historical_plan(authority, command, stored):
    head, history, capacity = stored
    if head is None:
        require(not history and capacity is None, "domain_enrollment_history")
        return None
    return plan_transition(
        authority=authority.record, command=command, capacity=capacity, head=head, history=history
    )


def _lookup(owner, command):
    with _transaction(owner) as (connection, lease):
        authority = _load(owner)
        _scope(owner, authority, command)
        if lease is not None:
            receipt = current._replay_enrollment_current(owner, lease, command)
        else:
            plan = _historical_plan(authority, command, historical._read(connection))
            receipt = plan.receipt if plan is not None and plan.replay else None
        authority.recheck()
        owner._local()
    return receipt


def _close(owner, command):
    with _transaction(owner) as (connection, lease):
        authority = _load(owner)
        _scope(owner, authority, command)
        if lease is not None:
            receipt = current._close_enrollment_current(owner, lease, command)
        else:
            plan = _historical_plan(authority, command, historical._read(connection))
            require(plan is not None, "domain_enrollment_closed")
            receipt = historical._persist(connection, plan)
            reread = _historical_plan(authority, command, historical._read(connection))
            require(reread.replay and reread.receipt == receipt, "domain_enrollment_incomplete")
        authority.recheck()
        owner._local()
    return receipt


def _original_inventory(owner, connection, authority):
    owner._inventory_connection = connection
    try:
        return _capture(owner, authority)
    finally:
        owner._inventory_connection = None


def _enroll(owner, authority, command):
    with _transaction(owner) as (connection, lease):
        _scope(owner, authority, command)
        if lease is not None:
            replay = current._replay_enrollment_current(owner, lease, command)
        else:
            stored = historical._read(connection)
            old = _historical_plan(authority, command, stored)
            replay = old.receipt if old is not None and old.replay else None
        if replay is not None:
            return replay
        _open_window(authority)
        owner._inventory_policy.recheck(owner, authority)
        if lease is not None:
            require(
                not current._grants(owner, lease, authority),
                "domain_enrollment_unsupported_originals",
            )
            with _source_change_current(owner, lease) as change:
                if not _empty_application(owner, lease, authority, change):
                    _original_inventory(owner, connection, authority)
                _scope(owner, authority, command)
                _open_window(authority)
                captured = change.before
                plan = plan_enroll(
                    authority=authority.record,
                    command=command,
                    bindings=(),
                    source_footprint={
                        "sha256": captured.source_sha256,
                        "rows": sum(count for _, count in captured.row_counts),
                        "bytes": captured.source_bytes,
                    },
                )
                receipt = current._persist_current(owner, lease, plan, change)
            # The participant just reread the full catalog and stored history
            # before releasing its savepoint. Match that verified operation
            # while the outer transaction and original locks are still live.
            operation = current._enrollment_match(authority.record, command, change.persisted)
            require(
                operation is not None
                and encode(C10Operation(operation).record["receipt"]) == receipt,
                "domain_enrollment_incomplete",
            )
        else:
            observed = _original_inventory(owner, connection, authority).record
            require(
                not any(observed["row_counts"].values())
                and observed["completion_reserved_bytes"] == 0,
                "domain_enrollment_unsupported_originals",
            )
            plan = plan_transition(
                authority=authority.record,
                command=command,
                capacity=Capacity(sum(observed["row_counts"].values()), observed["source_bytes"]),
                inventory_sha256=observed["source_sha256"],
            )
            receipt = historical._persist(connection, plan)
            reread = _historical_plan(authority, command, historical._read(connection))
            require(reread.replay and reread.receipt == receipt, "domain_enrollment_incomplete")
        owner._inventory_policy.recheck(owner, authority)
        _open_window(authority)
        _scope(owner, authority, command)
    # The original outer transaction has acknowledged commit before returning.
    return receipt


async def _execute(owner, command):
    await owner._refresh()
    if command.record["action"] == "close":
        return await asyncio.to_thread(_close, owner, command)
    receipt = await asyncio.to_thread(_lookup, owner, command)
    if receipt is not None:
        return receipt
    authority = _load(owner)
    _scope(owner, authority, command)
    owner._inventory_policy = await _prepare(owner, authority)
    try:
        return await asyncio.to_thread(_enroll, owner, authority, command)
    finally:
        owner._inventory_policy = None


def _observe(owner, authority, command):
    with _transaction(owner) as (connection, lease):
        _scope(owner, authority, command)
        if lease is not None:
            stored = current._read(owner, lease, authority)
            operation = current._enrollment_match(authority.record, command, stored)
            require(operation is not None, "domain_enrollment_command_missing")
            receipt = encode(C10Operation(operation).record["receipt"])
            head_raw, head = stored.head, C10Head(stored.head).record
            current._source_current(owner, lease, authority, stored.head, stored.tails)
            observed = _capture_current(owner, lease)
            source, sequence = observed.source_sha256, head["tail_sequence"]
        else:
            stored = historical._read(connection)
            plan = _historical_plan(authority, command, stored)
            require(plan is not None and plan.replay, "domain_enrollment_command_missing")
            operation, receipt = plan.operation, plan.receipt
            head_raw, head = stored[0], decode(stored[0], HEAD_BYTES)
            owner._inventory_connection = connection
            try:
                observed = _capture_nonapplication(owner, authority)
            finally:
                owner._inventory_connection = None
            source, sequence = observed.record["source_sha256"], len(stored[1])
            require(source == head["inventory_sha256"], "domain_enrollment_inventory_changed")
        _scope(owner, authority, command)
        result = EnrollmentReadback(
            authority.record.record["domain"],
            authority.record.digest,
            command.digest,
            operation,
            receipt,
            head_raw,
            head["inventory_sha256"],
            sequence,
            head["tail_sha256"],
            source,
        )
    return result


async def _observe_command(owner, command):
    await owner._refresh()
    authority = _load(owner)
    _scope(owner, authority, command)
    if authority.record.record["domain"] != "application_db":
        owner._inventory_policy = await _prepare(owner, authority)
    try:
        return await asyncio.to_thread(_observe, owner, authority, command)
    finally:
        owner._inventory_policy = None
