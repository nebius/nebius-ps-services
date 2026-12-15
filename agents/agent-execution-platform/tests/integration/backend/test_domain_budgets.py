"""Vec4 SQL mechanics on an explicit historical M57/M2 kernel, not enrollment.

Current-owner refusal is separately asserted in test_domain_model_call_migration.
No guarded current source is modified or presented as an available producer.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from importlib import import_module
from threading import Barrier, Event
from time import monotonic, sleep

import pytest
from psycopg import Error, sql
from psycopg.types.json import Jsonb
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.db.current_source_registration_schema import _catalog
from ai_support.db.migration_inventory import domain_inventory
from ai_support.db.transaction import tenant_transaction
from ai_support.domain_budgets.enrollment_guard import ASSERT_BODY, LOCK_NAME
from ai_support.domain_budgets.enrollment_migration import BUDGET_FUNCTIONS
from ai_support.domain_budgets.model_call_migration import _install_amount_delta
from ai_support.domain_budgets.model_call_schema import predecessor_projection
from ai_support.domain_budgets.schema import verify_schema
from ai_support.domain_budgets.store import reserve

pytestmark = pytest.mark.local_network
DOMAINS = ("application_db", "knowledge_db", "memory_db")


@pytest.fixture(scope="module")
def database(record_testsuite_property):
    with OwnedDatabase(migrate_schemas=False) as result:
        result.model_kernel_predecessors = {}
        for domain in DOMAINS:
            prepare_kernel(result, domain)
        record_testsuite_property("domain_budget_fixture_directory", str(result.directory))
        record_testsuite_property("domain_budget_database_container", result.container_id)
        for volume in result.volume_ids:
            record_testsuite_property("domain_budget_database_volume", volume)
        yield result


def prepare_kernel(database, domain, *, upgrade=True):
    """Source-selected historical DDL and isolated amount delta, not current migration."""
    selected = database.bindings[domain.removesuffix("_db")]
    ledger = sql.Identifier(*selected["migration_ledger"].split("."))
    with database.connect(domain) as connection:
        connection.execute("SET LOCAL search_path=pg_catalog")
        connection.execute("CREATE SCHEMA aep")
        connection.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
        connection.execute(
            sql.SQL("GRANT USAGE ON SCHEMA aep TO {}").format(
                sql.Identifier(selected["runtime_role"])
            )
        )
        connection.execute(
            sql.SQL(
                "CREATE TABLE {} (version integer PRIMARY KEY,applied_at timestamptz NOT NULL DEFAULT now())"
            ).format(ledger)
        )
        maximum = 57 if domain == "application_db" else 2
        units = domain_inventory(domain)[:maximum]
        assert [unit.version for unit in units] == list(range(1, maximum + 1))
        for unit in units:
            module, name = unit.entrypoint.split(":")
            getattr(import_module(module), name)(connection, ledger, selected["runtime_role"])
        verify_schema(
            connection,
            selected["owner_role"],
            selected["runtime_role"],
            allocation_migration_role=None,
        )
        # Explicit fixture composition preserves the real guard predicate, but
        # issues no enrollment and has no current source-owner transition.
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.enrollment_assert_guard() RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS {}"
            ).format(sql.Literal(ASSERT_BODY))
        )
        connection.execute("REVOKE ALL ON FUNCTION aep.enrollment_assert_guard() FROM PUBLIC")
        for name, (
            arguments,
            result,
            language,
            volatility,
            definer,
            body,
        ) in BUDGET_FUNCTIONS.items():
            connection.execute(
                sql.SQL(
                    "CREATE OR REPLACE FUNCTION aep.{}({}) RETURNS {} LANGUAGE {} {} SECURITY {} SET search_path=pg_catalog,pg_temp AS {}"
                ).format(
                    sql.Identifier(name),
                    sql.SQL(arguments),
                    sql.SQL(result),
                    sql.SQL(language),
                    sql.SQL(volatility),
                    sql.SQL("DEFINER" if definer else "INVOKER"),
                    sql.Literal(body),
                )
            )
        if upgrade:
            database.model_kernel_predecessors[domain] = _catalog(connection, selected)
            _install_amount_delta(connection)


@contextmanager
def transaction(context, *, runtime=True, project=None, waiting=None):
    with (
        context["database"].connect(context["domain"], runtime=runtime) as connection,
        tenant_transaction(
            connection,
            tenant_id=context["tenant"],
            principal_id="fixture-owner",
            application_project_id=project or context["project"],
        ),
    ):
        if waiting is not None:
            pids, started = waiting
            pids.append(connection.info.backend_pid)
            started.set()
        # Synthetic protected-kernel prologue, not a current original owner.
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (LOCK_NAME,))
        yield connection


@pytest.fixture(params=DOMAINS)
def capacity(database, request):
    context = {
        "database": database,
        "domain": request.param,
        "tenant": uuid.uuid4().hex,
        "project": uuid.uuid4().hex,
    }
    now = datetime.now(UTC)
    context["deadline"] = (
        (now + timedelta(days=2)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )
    with transaction(context, runtime=False) as connection:
        connection.execute(
            "INSERT INTO aep.budget_allocations (tenant_id,policy_digest,window_id,recovery_id,window_start,window_end,tokens_limit,tool_calls_limit,cost_microunits_limit,model_calls_limit,model_calls_partitioned) VALUES (%s,%s,'fixture-window','fixture-recovery',%s,%s,100,100,100,100,0)",
            (context["tenant"], "a" * 64, now - timedelta(days=1), now + timedelta(days=3)),
        )
        connection.execute(
            "INSERT INTO aep.budget_projects (tenant_id,application_project_id,tokens_limit,tool_calls_limit,cost_microunits_limit,model_calls_limit,model_calls_partitioned) VALUES (%s,%s,100,100,100,100,0)",
            (context["tenant"], context["project"]),
        )
        envelope(context, connection, "root", 100)
    return context


def envelope(context, connection, identifier, amount, parent=None, *, owner=None, deadline=None):
    connection.execute(
        "INSERT INTO aep.budget_envelopes (tenant_id,application_project_id,envelope_id,parent_id,owner_kind,owner_id,deadline,tokens_limit,tool_calls_limit,cost_microunits_limit,model_calls_limit,model_calls_held,model_calls_children) VALUES (%s,%s,%s,%s,'job',%s,%s,%s,%s,%s,%s,0,0)",
        (
            context["tenant"],
            context["project"],
            identifier,
            parent,
            owner or identifier,
            deadline or context["deadline"],
            amount,
            amount,
            amount,
            amount,
        ),
    )


def request(context, operation="operation", semantic="request", amount=60, target="root"):
    return {
        "operation_id": operation,
        "envelope_id": target,
        "expected_envelope_revision": 1,
        "expected_fence": 1,
        "request_id": semantic,
        "request_digest": "b" * 64,
        "amounts": {
            "tokens": amount,
            "tool_calls": amount,
            "model_calls": amount,
            "cost_microunits": amount,
        },
        "deadline": context["deadline"],
    }


def observe(context, query, parameters=()):
    return context["database"].observe(query, parameters, domain=context["domain"])


def snapshot(context):
    result = {}
    for table in (
        "budget_allocations",
        "budget_projects",
        "budget_envelopes",
        "budget_requests",
        "budget_operations",
        "budget_intents",
    ):
        result[table] = observe(
            context,
            sql.SQL(
                "SELECT to_jsonb(t) FROM aep.{} t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text"
            )
            .format(sql.Identifier(table))
            .as_string(),
            (context["tenant"],),
        )
    return result


def test_pristine_catalog_matches_fixed_source(database):
    for domain in DOMAINS:
        binding = database.bindings[domain.removesuffix("_db")]
        with database.connect(domain) as connection:
            connection.execute("SET LOCAL search_path=pg_catalog")
            assert (
                predecessor_projection(_catalog(connection, binding))
                == database.model_kernel_predecessors[domain]
            )


def test_direct_sql_deadline_24_refuses_without_effects(capacity):
    data = request(capacity)
    data["deadline"] = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT24:00:00Z")
    before = snapshot(capacity)
    with pytest.raises(Error), transaction(capacity) as connection:
        connection.execute("SELECT aep.budget_reserve(%s)", (Jsonb(data),))
    assert snapshot(capacity) == before


def test_reserve_replay_alternate_key_and_conflict(capacity):
    data = request(capacity)
    with transaction(capacity) as connection:
        receipt = reserve(connection, data).snapshot()
    assert receipt["domain"] == capacity["domain"]
    assert receipt["accounting_state"] == "held" and receipt["qualified_for_runtime"] is False
    for operation in ("operation", "alternate"):
        data["operation_id"] = operation
        with transaction(capacity) as connection:
            assert reserve(connection, data).snapshot() == receipt
    before = snapshot(capacity)
    assert len(before["budget_requests"]) == len(before["budget_intents"]) == 1
    assert len(before["budget_operations"]) == 2
    for mutation in (
        {"request_digest": "c" * 64},
        {"request_id": "other"},
        {"deadline": "2030-01-01T00:00:00Z"},
    ):
        with pytest.raises(Error), transaction(capacity) as connection:
            reserve(connection, data | mutation)
        assert snapshot(capacity) == before


def test_outer_rollback_removes_all_accounting_and_intent(capacity):
    before = snapshot(capacity)
    with (
        pytest.raises(RuntimeError, match="declared rollback"),
        transaction(capacity) as connection,
    ):
        reserve(connection, request(capacity))
        raise RuntimeError("declared rollback")
    assert snapshot(capacity) == before


def test_children_partition_without_double_charge(capacity):
    with transaction(capacity, runtime=False) as connection:
        envelope(capacity, connection, "child", 60, "root")
    with pytest.raises(Error), transaction(capacity) as connection:
        reserve(connection, request(capacity, amount=41))
    with transaction(capacity) as connection:
        reserve(connection, request(capacity, target="child"))
    rows = snapshot(capacity)
    assert rows["budget_allocations"][0][0]["tokens_partitioned"] == 100
    assert rows["budget_projects"][0][0]["tokens_partitioned"] == 100
    values = {row[0]["envelope_id"]: row[0] for row in rows["budget_envelopes"]}
    assert (
        values["root"]["tokens_held"],
        values["root"]["tokens_children"],
        values["child"]["tokens_held"],
    ) == (0, 60, 60)


def test_concurrent_exhaustion_and_lost_response(capacity):
    barrier = Barrier(4)

    def attempt(index):
        barrier.wait(timeout=10)
        try:
            with transaction(capacity) as connection:
                reserve(connection, request(capacity, f"op-{index}", f"request-{index}"))
            return index
        except Error as error:
            assert error.sqlstate == "23514"
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(attempt, range(4)))
    winners = [result for result in outcomes if result is not None]
    assert len(winners) == 1
    winner = winners[0]
    before = snapshot(capacity)
    with transaction(capacity) as connection:
        observed = reserve(
            connection, request(capacity, f"op-{winner}", f"request-{winner}")
        ).snapshot()
    assert observed == before["budget_requests"][0][0]["receipt"]
    assert snapshot(capacity) == before


def test_fence_retains_holds_and_allows_only_historical_replay(capacity):
    data = request(capacity)
    with transaction(capacity) as connection:
        receipt = reserve(connection, data).snapshot()
    with transaction(capacity, runtime=False) as connection:
        fence = connection.execute(
            "SELECT aep.budget_fence(%s,1)", (capacity["tenant"],)
        ).fetchone()[0]
    assert fence["closed"] and fence["fence"] == 2
    before = snapshot(capacity)
    with transaction(capacity) as connection:
        assert reserve(connection, data).snapshot() == receipt
    with transaction(capacity, runtime=False) as connection:
        assert (
            connection.execute("SELECT aep.budget_fence(%s,1)", (capacity["tenant"],)).fetchone()[0]
            == fence
        )
    with pytest.raises(Error), transaction(capacity) as connection:
        reserve(connection, request(capacity, "new", "new", 1))
    assert snapshot(capacity) == before


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE aep.budget_envelopes SET tokens_held=0",
        "UPDATE aep.budget_allocations SET tokens_limit=1000",
        "DELETE FROM aep.budget_requests",
        "TRUNCATE aep.budget_intents",
        "INSERT INTO aep.budget_operations SELECT * FROM aep.budget_operations",
        "SELECT aep.budget_fence(current_setting('aep.tenant_id'),1)",
    ],
)
def test_runtime_cannot_mutate_authority_or_history(capacity, statement):
    with transaction(capacity) as connection:
        reserve(connection, request(capacity))
    before = snapshot(capacity)
    with pytest.raises(Error), transaction(capacity) as connection:
        connection.execute(statement)
    assert snapshot(capacity) == before


def test_cross_project_refuses(capacity):
    before = snapshot(capacity)
    with pytest.raises(Error), transaction(capacity, project="other") as connection:
        reserve(connection, request(capacity))
    assert snapshot(capacity) == before


def test_duplicate_owner_and_oversized_child_refuse(capacity):
    before = snapshot(capacity)
    for identifier, amount, owner in (("other", 1, "root"), ("huge", 101, "huge")):
        with pytest.raises(Error), transaction(capacity, runtime=False) as connection:
            envelope(capacity, connection, identifier, amount, "root", owner=owner)
        assert snapshot(capacity) == before


@pytest.mark.parametrize(
    "fault",
    [
        "bool_amount",
        "negative_amount",
        "fraction_amount",
        "zero",
        "extra",
        "missing",
        "digest",
        "stale_fence",
        "stale_revision",
        "expired",
        "beyond_envelope",
        "leap_second",
    ],
)
def test_direct_sql_rejects_invalid_requests_without_effects(capacity, fault):
    data = request(capacity)
    if fault == "bool_amount":
        data["amounts"]["tokens"] = True
    elif fault == "negative_amount":
        data["amounts"]["tokens"] = -1
    elif fault == "fraction_amount":
        data["amounts"]["tokens"] = 1.5
    elif fault == "zero":
        data["amounts"] = dict.fromkeys(data["amounts"], 0)
    elif fault == "extra":
        data["execution_state"] = "cancelled"
    elif fault == "missing":
        data.pop("expected_fence")
    elif fault == "digest":
        data["request_digest"] = "A" * 64
    elif fault == "stale_fence":
        data["expected_fence"] = 2
    elif fault == "stale_revision":
        data["expected_envelope_revision"] = 2
    elif fault == "expired":
        data["deadline"] = (datetime.now(UTC) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    elif fault == "beyond_envelope":
        data["deadline"] = (datetime.now(UTC) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        data["deadline"] = (datetime.now(UTC) + timedelta(days=1)).strftime("%Y-%m-%dT23:59:60Z")
    before = snapshot(capacity)
    with pytest.raises(Error), transaction(capacity) as connection:
        connection.execute("SELECT aep.budget_reserve(%s)", (Jsonb(data),))
    assert snapshot(capacity) == before


def test_concurrent_alternate_keys_create_one_hold(capacity):
    barrier = Barrier(2)

    def attempt(operation):
        barrier.wait(timeout=10)
        with transaction(capacity) as connection:
            return reserve(connection, request(capacity, operation=operation)).snapshot()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(attempt, ("first", "second")))
    assert outcomes[0] == outcomes[1]
    rows = snapshot(capacity)
    assert len(rows["budget_requests"]) == len(rows["budget_intents"]) == 1
    assert len(rows["budget_operations"]) == 2
    assert rows["budget_envelopes"][0][0]["tokens_held"] == 60


def test_alias_bound_preserves_original_replay(capacity):
    with transaction(capacity) as connection:
        receipt = reserve(connection, request(capacity)).snapshot()
        for index in range(15):
            assert (
                reserve(connection, request(capacity, operation=f"alias-{index}")).snapshot()
                == receipt
            )
    before = snapshot(capacity)
    with pytest.raises(Error), transaction(capacity) as connection:
        reserve(connection, request(capacity, operation="too-many"))
    with transaction(capacity) as connection:
        assert reserve(connection, request(capacity)).snapshot() == receipt
    assert snapshot(capacity) == before


def test_concurrent_child_partitions_cannot_exceed_parent(capacity):
    barrier = Barrier(2)

    def attempt(identifier):
        barrier.wait(timeout=10)
        try:
            with transaction(capacity, runtime=False) as connection:
                envelope(capacity, connection, identifier, 60, "root")
            return True
        except Error as error:
            assert error.sqlstate == "23514"
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attempt, ("first", "second"))) == [False, True]
    values = {row[0]["envelope_id"]: row[0] for row in snapshot(capacity)["budget_envelopes"]}
    assert len(values) == 2 and values["root"]["tokens_children"] == 60


def test_hierarchy_depth_and_lineage_are_bounded(capacity):
    with transaction(capacity, runtime=False) as connection:
        parent = "root"
        for index in range(31):
            identifier = f"child-{index}"
            envelope(capacity, connection, identifier, 100, parent)
            parent = identifier
    before = snapshot(capacity)
    with pytest.raises(Error), transaction(capacity, runtime=False) as connection:
        envelope(capacity, connection, "too-deep", 1, parent)
    with pytest.raises(Error), transaction(capacity, runtime=False) as connection:
        connection.execute(
            "UPDATE aep.budget_envelopes SET parent_id='child-30' WHERE tenant_id=%s AND envelope_id='root'",
            (capacity["tenant"],),
        )
    assert snapshot(capacity) == before


def test_fence_waits_for_committing_reservation(capacity):
    started = Event()
    waiter = []

    def fence():
        with transaction(capacity, runtime=False, waiting=(waiter, started)) as connection:
            return connection.execute(
                "SELECT aep.budget_fence(%s,1)", (capacity["tenant"],)
            ).fetchone()[0]

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(capacity) as connection:
            receipt = reserve(connection, request(capacity)).snapshot()
            pending = pool.submit(fence)
            assert started.wait(10)
            wait_blocked(capacity, waiter[0], connection.info.backend_pid)
            assert not pending.done()
        assert pending.result(timeout=10)["closed"]
    rows = snapshot(capacity)
    assert rows["budget_requests"][0][0]["receipt"] == receipt
    assert rows["budget_envelopes"][0][0]["tokens_held"] == 60


def test_reservation_waits_for_committing_fence(capacity):
    started = Event()
    waiter = []

    def attempt():
        try:
            with transaction(capacity, waiting=(waiter, started)) as connection:
                reserve(connection, request(capacity))
        except Error as error:
            assert error.diag.message_primary == "domain_budget_fenced"
            return "fenced"
        return "reserved"

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(capacity, runtime=False) as connection:
            connection.execute("SELECT aep.budget_fence(%s,1)", (capacity["tenant"],))
            pending = pool.submit(attempt)
            assert started.wait(10)
            wait_blocked(capacity, waiter[0], connection.info.backend_pid)
            assert not pending.done()
        assert pending.result(timeout=10) == "fenced"
    rows = snapshot(capacity)
    assert rows["budget_requests"] == rows["budget_intents"] == []
    assert rows["budget_envelopes"][0][0]["tokens_held"] == 0


def wait_blocked(context, waiter, holder):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        if observe(context, "SELECT %s=ANY(pg_blocking_pids(%s))", (holder, waiter)) == [(True,)]:
            return
        sleep(0.01)
    raise AssertionError("Expected independent observation of the exact transaction blocker")


@pytest.mark.parametrize("dimension", ["tokens", "tool_calls", "cost_microunits", "model_calls"])
def test_dimensions_are_independent_and_exact(capacity, dimension):
    data = request(capacity)
    data["amounts"] = dict.fromkeys(data["amounts"], 0)
    data["amounts"][dimension] = 100
    with transaction(capacity) as connection:
        reserve(connection, data)
    row = snapshot(capacity)["budget_envelopes"][0][0]
    for name, amount in data["amounts"].items():
        assert row[name + "_held"] == amount
    before = snapshot(capacity)
    data.update(operation_id="overflow", request_id="overflow")
    data["amounts"][dimension] = 1
    with pytest.raises(Error), transaction(capacity) as connection:
        reserve(connection, data)
    assert snapshot(capacity) == before
    data.update(operation_id="other-dimensions", request_id="other-dimensions")
    data["amounts"] = {name: 0 if name == dimension else 1 for name in data["amounts"]}
    with transaction(capacity) as connection:
        reserve(connection, data)


@pytest.mark.parametrize("dimension", ["tokens", "tool_calls", "cost_microunits", "model_calls"])
@pytest.mark.parametrize("level", ["project", "root"])
def test_upper_allocations_cannot_duplicate_capacity(capacity, dimension, level):
    amounts = {
        name: int(name == dimension)
        for name in ("tokens", "tool_calls", "cost_microunits", "model_calls")
    }
    before = snapshot(capacity)
    with (
        pytest.raises(Error) as failure,
        transaction(
            capacity, runtime=False, project="second-project" if level == "project" else None
        ) as connection,
    ):
        if level == "project":
            connection.execute(
                "INSERT INTO aep.budget_projects (tenant_id,application_project_id,tokens_limit,tool_calls_limit,cost_microunits_limit,model_calls_limit,model_calls_partitioned) VALUES (%s,'second-project',%s,%s,%s,%s,0)",
                (capacity["tenant"], *amounts.values()),
            )
        else:
            connection.execute(
                "INSERT INTO aep.budget_envelopes (tenant_id,application_project_id,envelope_id,owner_kind,owner_id,deadline,tokens_limit,tool_calls_limit,cost_microunits_limit,model_calls_limit,model_calls_held,model_calls_children) VALUES (%s,%s,'second-root','job','second-owner',%s,%s,%s,%s,%s,0,0)",
                (capacity["tenant"], capacity["project"], capacity["deadline"], *amounts.values()),
            )
    assert failure.value.sqlstate == "23514"
    prefix = "budget_allocations" if level == "project" else "budget_projects"
    assert failure.value.diag.constraint_name == prefix + "_" + dimension
    assert snapshot(capacity) == before
