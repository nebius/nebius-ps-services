"""Disposable PostgreSQL with synthetic effect receipts and task heads."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from psycopg.errors import CheckViolation, InsufficientPrivilege
from tests.integration.backend.test_credential_connections import ObservedDatabase
from tests.integration.backend.test_task_context_transactions import context as context
from tests.integration.backend.test_task_context_transactions import steer, transaction
from tests.unit.test_observation_outcome import authorized, custody, outcome

from ai_support.task_context import (
    WorkingStateError,
    install_foundation_schema,
    verify_foundation_schema,
)
from ai_support.task_context.inputs import sha
from ai_support.task_context.observation_store import install_observation_store, record_outcome
from ai_support.task_context.store import protected_head

pytestmark = pytest.mark.local_network


def permit(event, head):
    return authorized(event, head=head)


@pytest.fixture(scope="module")
def database():
    with ObservedDatabase() as db:
        with db.connect() as conn:
            conn.execute("SET LOCAL statement_timeout='20s'")
            install_foundation_schema(conn)
            install_observation_store(conn)
            verify_foundation_schema(conn)
        yield db


def observe(context):
    return context["database"].observe(
        "SELECT position, disposition, receipt_bytes, view_bytes FROM aep.task_observation_outcomes "
        "WHERE tenant_id=%s ORDER BY position",
        (context["scope"].tenant_id,),
    )


def save(context, event, authorize=None):
    with transaction(context) as conn:
        return record_outcome(conn, event, authorize=authorize)


def test_commit_couples_receipt_to_disposition_even_after_lost_response(context):
    event = outcome(context["scope"])
    with pytest.raises(RuntimeError, match="crash"), transaction(context) as conn:
        record_outcome(conn, event, authorize=permit)
        assert not observe(context)
        raise RuntimeError("crash")
    assert not observe(context)
    first = save(context, event)
    assert (first.position, first.disposition) == (1, "suppressed")
    assert observe(context) == [(1, "suppressed", event.receipt, None)]
    assert save(context, event, lambda *_: pytest.fail("replay must not expose")) == first
    assert observe(context) == [(1, "suppressed", event.receipt, None)]


def test_uncertain_effect_reconciles_once_without_reexecuting_or_rewriting_history(context):
    scope = context["scope"]
    pending = outcome(scope, state="unknown")
    first = save(context, pending, lambda *_: pytest.fail("uncertain"))
    assert (first.position, first.disposition) == (1, "reconcile")
    complete = outcome(scope)
    with pytest.raises(RuntimeError, match="crash"), transaction(context) as conn:
        record_outcome(conn, complete, authorize=permit)
        raise RuntimeError("crash")
    assert observe(context) == [(1, "reconcile", pending.receipt, None)]
    final = save(context, complete, permit)
    assert (final.position, final.disposition) == (2, "recorded")
    assert save(context, complete) == final
    assert save(context, pending) == final
    assert observe(context) == [
        (1, "reconcile", pending.receipt, None),
        (2, "recorded", complete.receipt, authorized(complete).view),
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"action_id": "another"},
        {"reservation_id": "other"},
        {"request_digest": "c" * 64},
        {"remote_receipt_id": "other"},
        {"receipt_id": "another"},
        {"tool": "other"},
        {"effect_id": "other"},
    ],
)
def test_recovery_cannot_rebind_the_original_operation(context, changes):
    event = outcome(context["scope"], state="reconciliation_required")
    save(context, event)
    with pytest.raises(WorkingStateError, match="idempotency_conflict"):
        save(context, outcome(event.scope, **changes), permit)
    assert observe(context) == [(1, "reconcile", event.receipt, None)]


def test_concurrent_writers_share_one_publication_position(context):
    event = outcome(context["scope"])
    barrier = Barrier(2)

    def attempt():
        with transaction(context) as conn:
            barrier.wait(timeout=10)
            return record_outcome(conn, event, authorize=permit)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = [pool.submit(attempt) for _ in range(2)]
        assert a.result(timeout=20) == b.result(timeout=20)
    assert observe(context) == [(1, "recorded", event.receipt, authorized(event).view)]
    with pytest.raises(WorkingStateError, match="idempotency_conflict"):
        save(context, outcome(event.scope, state="failed"))


def test_history_suppression_role_denial_scope_and_append_only_storage(context):
    event = outcome(context["scope"], tool="list_task_observations")
    assert save(context, event, permit).disposition == "suppressed"
    with pytest.raises(WorkingStateError, match="authority_unavailable"):
        save(context, replace(event, scope=replace(event.scope, task_id="another")))
    with pytest.raises(InsufficientPrivilege), transaction(context, runtime=True) as conn:
        conn.execute("SELECT * FROM aep.task_observation_outcomes")
    with transaction(context, principal="another") as conn:
        assert conn.execute("SELECT * FROM aep.task_observation_outcomes").fetchall() == []
    for statement in (
        "UPDATE aep.task_observation_outcomes SET disposition='recorded'",
        "DELETE FROM aep.task_observation_outcomes",
        "TRUNCATE aep.task_observation_outcomes",
    ):
        with pytest.raises(CheckViolation), transaction(context) as conn:
            conn.execute(statement)
    assert observe(context) == [(1, "suppressed", event.receipt, None)]


def test_duplicate_observation_id_must_not_break_a_page_or_discard_a_receipt(context):
    event = outcome(context["scope"])
    second = outcome(
        event.scope,
        receipt_id="receipt-2",
        effect_id="effect-2",
        action_id="action-2",
        reservation_id="new",
    )
    assert save(context, event, permit).disposition == "recorded"
    assert save(context, second, permit).disposition == "suppressed"
    assert observe(context) == [
        (1, "recorded", event.receipt, authorized(event).view),
        (2, "suppressed", second.receipt, None),
    ]


def test_late_final_receipt_survives_retirement_without_exposure(context):
    event = outcome(context["scope"])
    assert save(context, outcome(event.scope, state="submitted")).disposition == "reconcile"
    steer(context, closed=True)
    assert save(context, event, lambda *_: pytest.fail("closed task")).disposition == "suppressed"
    assert observe(context)[-1] == (2, "suppressed", event.receipt, None)


@pytest.mark.parametrize("present", [False, True])
def test_committed_result_artifact_and_custody_are_both_required(context, present):
    event = outcome(context["scope"], result_artifact_id="artifact")
    ref, proof = custody(event.scope)
    view = authorized(event, proof if present else None, evidence=[ref])
    decision = save(context, event, lambda _, head: replace(view, task_head_sha256=head))
    assert decision.disposition == ("recorded" if present else "suppressed")
    assert observe(context) == [
        (1, decision.disposition, event.receipt, view.view if present else None)
    ]


def test_noninvestigative_tools_never_request_publication_authority(context):
    event = outcome(context["scope"], tool="get_task_context")
    assert (
        save(context, event, lambda *_: pytest.fail("history must not be indexed")).disposition
        == "suppressed"
    )


@pytest.mark.parametrize("advance", [{"authorization_epoch": 1}, {"cancellation_generation": 1}])
def test_an_old_publication_decision_does_not_follow_the_current_task(context, advance):
    event = outcome(context["scope"])
    with transaction(context) as conn, protected_head(conn, event.scope) as (_, raw, _, _):
        cached = authorized(event, head=sha(raw))
    steer(context, **advance)
    decision = save(context, event, lambda *_: cached)
    assert decision.disposition == "suppressed"
    assert observe(context) == [(1, "suppressed", event.receipt, None)]
