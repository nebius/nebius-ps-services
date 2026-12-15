"""Detached physical Case source observations. All rows are synthetic."""

from threading import Event

import pytest
from tests.unit.test_c10_tail_transitions import History
from tests.unit.test_case_tail_accounting import commands as commands

from ai_support.contracts import canonical_json
from ai_support.deployment_control import c10_source_footprint as scanner
from ai_support.deployment_control import case_source_delta as delta
from ai_support.domain_budgets import case_tail_records as records
from ai_support.domain_budgets import case_tail_transitions as ledger
from ai_support.domain_budgets.enrollment_records import MAX_BYTES, digest


def _start():
    names = scanner._NAMES + tuple(t.name for t in records.CASE_TABLES)
    empty = tuple((name, ()) for name in names)
    start = digest(
        canonical_json(
            dict(
                format="aep.current-source-30.v1",
                tables=[dict(name=k, rows=[]) for k in names[:-2]],
            )
        )
    )
    h = History(source=dict(rows=0, bytes=0, sha256=start))
    return empty, dict(
        base=ledger.CaseBase(h.plan.head, tuple(h.operations), tuple(h.tails)),
        head=None,
        history=(),
        cancel_event=Event(),
    )


def _observe(before, changes):
    rows = {name: {key: (sha, size) for key, sha, size in items} for name, items in before}
    for item in changes:
        table = rows["aep." + item.relation]
        assert table.get(item.key) == item.before
        table[item.key] = item.after
    return tuple(
        (k, tuple((key, *v) for key, v in sorted(body.items()))) for k, body in rows.items()
    )


@pytest.mark.parametrize("route", [("complete",), ("unknown", "reconcile")])
def test_full_observations_and_exact_replay(commands, route):
    rows, args = _start()
    actions = commands()
    for action in ("prepare", "issue", "hold", "claim", *route, "revoke"):
        cmd = actions[action]
        changes = ledger.project_case_changes(**args, command=cmd)
        after = _observe(rows, changes)
        step, plan = delta._plan_observed_step(**args, command=cmd, before=rows, after=after)
        assert step.changes == changes and not plan.replay
        assert records.CaseHead(plan.head).record["source_sha256"] == step.source_after_sha256
        assert step.source_before_sha256 != step.source_after_sha256
        args["head"] = plan.head
        args["history"] += ((step, plan.appended_tails[0]),)
        same, replay = delta._plan_observed_step(**args, command=cmd, before=after, after=after)
        assert not same.changes and replay.replay and replay.receipts == plan.receipts
        rows = after


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "swapped",
        "hash",
        "bool",
        "negative",
        "size",
        "dropped",
        "duplicate",
        "initial",
        "unrelated",
        "key",
        "cancel",
        "hidden",
    ],
)
def test_complete_census_required(commands, fault):
    before, args = _start()
    cmd = commands()["prepare"]
    after = _observe(before, ledger.project_case_changes(**args, command=cmd))
    name, items = after[-2]
    ((key, sha, size),) = items
    if fault == "missing":
        after = after[:-1]
    elif fault == "swapped":
        after = after[:-2] + after[-2:][::-1]
    elif fault == "initial":
        before = after
    elif fault == "cancel":
        args["cancel_event"].set()
    elif fault == "hidden":
        before = before[:-1]
    elif fault == "unrelated":
        after = after[:-1] + ((after[-1][0], items),)
    else:
        damaged = {
            "hash": ((key, "0" * 64, size),),
            "bool": ((key, sha, True),),
            "negative": ((key, sha, -1),),
            "size": ((key, sha, MAX_BYTES),),
            "dropped": (),
            "duplicate": items * 2,
            "key": ((b"[]", sha, size),),
        }[fault]
        after = after[:-2] + ((name, damaged), after[-1])
    with pytest.raises((ValueError, InterruptedError)):
        delta._plan_observed_step(**args, command=cmd, before=before, after=after)
