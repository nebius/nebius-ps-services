"""Case physical census and v4 step derivation. No live transaction authority."""

from ai_support.contracts import canonical_json
from ai_support.domain_budgets import case_tail_records as records
from ai_support.domain_budgets import case_tail_transitions as ledger
from ai_support.domain_budgets.enrollment_guard import HELD_SQL, LOCK_NAME
from ai_support.domain_budgets.enrollment_records import (
    MAX_BYTES,
    MAX_ROWS,
    digest,
    natural,
    require,
)

from . import c10_source_footprint as scanner
from .c10_source_delta import _physical_changes

_TABLES = (*scanner._TABLES, *records.CASE_TABLES)


def _capture_case(phase, *, initial):
    """Observe only under the registered owner's preheld locks. No lock repair."""
    from .case_verification import _check_phase

    _check_phase(phase)
    connection = phase.connection
    require(type(initial) is bool)
    names = [table.name for table in _TABLES]

    def check():
        _check_phase(phase)
        require(phase.connection is connection, "case_source_stale")

    def guards():
        check()
        for name in ("aep.foundation.migration", LOCK_NAME):
            require(
                connection.execute(HELD_SQL, (name,)).fetchone() == (True,), "case_source_stale"
            )
            check()
        locked = connection.execute(
            "SELECT count(DISTINCT relation) FROM pg_catalog.pg_locks "
            "WHERE pid=pg_catalog.pg_backend_pid() AND granted AND locktype='relation' "
            "AND mode='ShareLock' AND database=(SELECT oid FROM pg_catalog.pg_database "
            "WHERE datname=pg_catalog.current_database()) AND relation=ANY("
            "SELECT pg_catalog.to_regclass(name)::oid FROM pg_catalog.unnest(%s::text[]) name)",
            (names,),
        ).fetchone()
        require(locked == (len(names),), "case_source_stale")
        check()

    guards()
    totals = []
    remaining_rows, remaining_bytes = MAX_ROWS, MAX_BYTES
    for table in _TABLES:
        check()
        count, size, valid = scanner._aggregate(connection, table)
        remaining_rows -= natural(count, remaining_rows)
        remaining_bytes -= natural(size, remaining_bytes)
        require(valid is True, "case_source_limits")
        if initial and table in records.CASE_TABLES:
            require(count == 0, "case_source_stale")
        totals.append((count, size))
    rows = []
    for table, (count, size) in zip(_TABLES, totals, strict=True):
        check()
        observed = scanner._scan(connection, table, count, size, check)
        rows.append(
            (
                observed["name"],
                tuple(
                    (canonical_json(row["key"]), row["row_sha256"], row["bytes"])
                    for row in observed["rows"]
                ),
            )
        )
    result = _observe(tuple(rows), initial=initial)
    guards()
    return result


def _observe(rows, *, initial):
    counts, total, tables = scanner._checked_projection(_TABLES, rows)
    if initial:
        # Both relations must be present and genuinely empty. This is the only
        # boundary at which the prior enrollment digest is meaningful.
        require(all(n == 0 for _, n in counts[len(scanner._TABLES) :]), "case_source_stale")
        body = dict(format="aep.current-source-30.v1", tables=tables[: len(scanner._TABLES)])
    else:
        body = dict(format="aep.case-source-32.v4", tables=tables)
    return scanner._CurrentSourceFootprint(digest(canonical_json(body)), counts, total, rows)


def _plan_observed_step(*, base, head, history, command, before, after, cancel_event):
    """Take full row observations, never a proposed charge, digest or approval."""
    ledger._cancel(cancel_event)
    require(type(base) is ledger.CaseBase and type(history) is tuple)
    initial = head is None
    prior = _observe(before, initial=initial)
    if initial:
        enrolled = base.checked().record
        require(
            not history
            and enrolled["source_rows"] >= sum(n for _, n in prior.row_counts)
            and enrolled["source_bytes"] >= prior.source_bytes,
            "case_source_stale",
        )
    ledger._cancel(cancel_event)
    current = _observe(after, initial=False)
    step = ledger.CaseStep(
        command, prior.source_sha256, current.source_sha256, _physical_changes(prior, current)
    )
    plan = ledger.plan_case_transition(
        base=base, head=head, history=history, step=step, cancel_event=cancel_event
    )
    return step, plan
