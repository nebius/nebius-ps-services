"""Synthetic protected-kernel Vec4 controls, never current enrollment authority."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from time import sleep

import pytest
from psycopg import Error, sql
from psycopg.types.json import Jsonb
from tests.integration.backend import test_domain_budgets as kernel
from tests.integration.backend.test_domain_budgets import (
    DOMAINS,
    envelope,
    prepare_kernel,
    request,
    snapshot,
    transaction,
    wait_blocked,
)
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.domain_budgets.model_call_migration import _install_amount_delta
from ai_support.domain_budgets.model_call_schema import COLUMNS
from ai_support.domain_budgets.store import reserve

pytestmark = pytest.mark.local_network
capacity = kernel.capacity
database = kernel.database


@pytest.mark.parametrize("domain", DOMAINS)
def test_populated_historical_groups_and_receipts_are_preserved_unavailable(domain):
    with OwnedDatabase(migrate_schemas=False) as original:
        prepare_kernel(original, domain, upgrade=False)
        context = dict(database=original, domain=domain, tenant=uuid.uuid4().hex, project="project")
        now = datetime.now(UTC).replace(microsecond=0)
        context["deadline"] = (now + timedelta(days=1)).isoformat().replace("+00:00", "Z")
        with transaction(context, runtime=False) as connection:
            connection.execute(
                "INSERT INTO aep.budget_allocations (tenant_id,policy_digest,window_id,recovery_id,window_start,window_end,tokens_limit,tool_calls_limit,cost_microunits_limit) VALUES (%s,%s,'old-window','old-recovery',%s,%s,100,100,100)",
                (context["tenant"], "a" * 64, now - timedelta(days=1), now + timedelta(days=2)),
            )
            connection.execute(
                "INSERT INTO aep.budget_projects (tenant_id,application_project_id,tokens_limit,tool_calls_limit,cost_microunits_limit) VALUES (%s,%s,100,100,100)",
                (context["tenant"], context["project"]),
            )
            connection.execute(
                "INSERT INTO aep.budget_envelopes (tenant_id,application_project_id,envelope_id,owner_kind,owner_id,deadline,tokens_limit,tool_calls_limit,cost_microunits_limit) VALUES (%s,%s,'root','job','root',%s,100,100,100)",
                (context["tenant"], context["project"], context["deadline"]),
            )
            historical = request(context)
            historical["amounts"].pop("model_calls")
            receipt = connection.execute(
                "SELECT aep.budget_reserve(%s)", (Jsonb(historical),)
            ).fetchone()[0]
        before = snapshot(context)
        with original.connect(domain) as connection:
            _install_amount_delta(connection)
        after = snapshot(context)
        for table, rows in after.items():
            for (row,) in rows:
                for column in COLUMNS.get(table, ()):
                    assert row.pop(column) is None
        assert after == before
        assert before["budget_requests"][0][0]["receipt"] == receipt
        unchanged = snapshot(context)
        with pytest.raises(Error, match="unavailable"), transaction(context) as connection:
            reserve(connection, request(context, operation="new", semantic="new", amount=1))
        with pytest.raises(Error), transaction(context, runtime=False) as connection:
            envelope(context, connection, "child", 1, "root")
        with (
            pytest.raises(Error, match="immutable"),
            transaction(context, runtime=False) as connection,
        ):
            connection.execute(
                "UPDATE aep.budget_allocations SET model_calls_limit=0,model_calls_partitioned=0 WHERE tenant_id=%s",
                (context["tenant"],),
            )
        assert snapshot(context) == unchanged


@pytest.mark.parametrize("value", [True, False, -1, 1.0, 1.5, "1", None, 2**53])
def test_direct_sql_model_amount_is_exact_safe_integer(capacity, value):
    data = request(capacity)
    data["amounts"]["model_calls"] = value
    before = snapshot(capacity)
    with pytest.raises(Error), transaction(capacity) as connection:
        connection.execute("SELECT aep.budget_reserve(%s)", (Jsonb(data),))
    assert snapshot(capacity) == before


def test_direct_sql_rejects_legacy_three_dimensions(capacity):
    data = request(capacity)
    data["amounts"].pop("model_calls")
    before = snapshot(capacity)
    with pytest.raises(Error, match="domain_budget_request"), transaction(capacity) as connection:
        connection.execute("SELECT aep.budget_reserve(%s)", (Jsonb(data),))
    assert snapshot(capacity) == before


def test_zero_model_capacity_does_not_grant_a_call(capacity):
    with transaction(capacity, runtime=False) as connection:
        connection.execute(
            "INSERT INTO aep.budget_envelopes (tenant_id,application_project_id,envelope_id,parent_id,owner_kind,owner_id,deadline,tokens_limit,tool_calls_limit,cost_microunits_limit,model_calls_limit,model_calls_held,model_calls_children) VALUES (%s,%s,'zero','root','job','zero',%s,1,1,1,0,0,0)",
            (capacity["tenant"], capacity["project"], capacity["deadline"]),
        )
    data = request(capacity, target="zero", amount=0)
    data["amounts"]["tokens"] = 1
    with transaction(capacity) as connection:
        assert reserve(connection, data).snapshot()["amounts"]["model_calls"] == 0
    before = snapshot(capacity)
    data.update(operation_id="model", request_id="model")
    data["amounts"] = dict.fromkeys(data["amounts"], 0)
    data["amounts"]["model_calls"] = 1
    with pytest.raises(Error), transaction(capacity) as connection:
        reserve(connection, data)
    assert snapshot(capacity) == before


def test_concurrent_final_model_call_has_one_winner(capacity):
    first = request(capacity, amount=0)
    first["amounts"]["model_calls"] = 99
    with transaction(capacity) as connection:
        reserve(connection, first)
    barrier = Barrier(2)

    def attempt(identifier):
        data = request(capacity, operation=identifier, semantic=identifier, amount=0)
        data["amounts"]["model_calls"] = 1
        barrier.wait(timeout=10)
        try:
            with transaction(capacity) as connection:
                reserve(connection, data)
            return True
        except Error as error:
            assert error.sqlstate == "23514"
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, ("one", "two"))) == [False, True]
    row = snapshot(capacity)["budget_envelopes"][0][0]
    assert row["model_calls_held"] == 100 and row["tool_calls_held"] == row["tokens_held"] == 0


def test_model_replay_conflict_and_retained_hold(capacity):
    data = request(capacity, amount=0)
    data["amounts"]["model_calls"] = 1
    with transaction(capacity) as connection:
        receipt = reserve(connection, data).snapshot()
    before = snapshot(capacity)
    with transaction(capacity) as connection:
        assert reserve(connection, data).snapshot() == receipt
    data["amounts"]["model_calls"] = 2
    with pytest.raises(Error, match="conflict"), transaction(capacity) as connection:
        reserve(connection, data)
    assert snapshot(capacity) == before


@pytest.mark.parametrize("table,fields", list(COLUMNS.items()))
def test_model_counters_cannot_be_cleared_reduced_or_overflowed(capacity, table, fields):
    with transaction(capacity) as connection:
        reserve(connection, request(capacity, amount=1))
    before = snapshot(capacity)
    for column in fields:
        for value in (None, -1, 2**53):
            with pytest.raises(Error), transaction(capacity, runtime=False) as connection:
                connection.execute(
                    sql.SQL("UPDATE aep.{} SET {}=%s WHERE tenant_id=%s").format(
                        sql.Identifier(table), sql.Identifier(column)
                    ),
                    (value, capacity["tenant"]),
                )
    assert snapshot(capacity) == before


def test_model_deadline_is_rechecked_after_a_real_lock_wait(capacity):
    started = Event()
    waiter = []
    data = request(capacity, amount=0)
    data["amounts"]["model_calls"] = 1
    data["deadline"] = (datetime.now(UTC) + timedelta(seconds=2)).isoformat().replace("+00:00", "Z")
    before = snapshot(capacity)

    def attempt():
        with capacity["database"].connect(capacity["domain"], runtime=True) as connection:
            waiter.append(connection.info.backend_pid)
            started.set()
            # Wait happens in the declared transaction prologue, before any
            # amount admission. A fresh clock check must still reject expiry.
            from ai_support.db.transaction import tenant_transaction
            from ai_support.domain_budgets.enrollment_guard import LOCK_NAME

            with (
                pytest.raises(Error, match="fenced"),
                tenant_transaction(
                    connection,
                    tenant_id=capacity["tenant"],
                    principal_id="fixture-owner",
                    application_project_id=capacity["project"],
                ),
            ):
                connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (LOCK_NAME,)
                )
                reserve(connection, data)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(capacity, runtime=False) as connection:
            pending = pool.submit(attempt)
            assert started.wait(10)
            wait_blocked(capacity, waiter[0], connection.info.backend_pid)
            sleep(2.1)
        pending.result(timeout=10)
    assert snapshot(capacity) == before
