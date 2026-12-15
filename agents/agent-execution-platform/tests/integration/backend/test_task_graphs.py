"""Native graph accounting; protected Run/configuration predecessors are synthetic."""

import hashlib
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier, Event

import pytest
from psycopg import errors
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend.test_agent_drafts import fixture
from tests.integration.backend.test_resource_control_migration import original_database

from ai_support.contracts import canonical_json
from ai_support.db.transaction import tenant_transaction

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database(record_testsuite_property):
    with fixture.DatabaseFixture() as result:
        record_testsuite_property("graph_fixture_directory", str(result.directory))
        record_testsuite_property("graph_database_container", result.container_id)
        for volume in result.volume_ids:
            record_testsuite_property("graph_database_volume", volume)
        yield result


def policy(**changes):
    return (
        dict(
            max_tasks_per_run=20,
            max_groups_per_run=5,
            max_dependency_edges_per_run=30,
            max_dependency_depth=5,
            max_graph_revisions_per_run=10,
            max_pending_runs_per_project=10,
            max_pending_runs_per_tenant=20,
            max_pending_runs_global=30,
        )
        | changes
    )


@contextmanager
def transaction(context, *, runtime=True, principal="fixture-principal", project=None):
    with (
        context["database"].connect(runtime=runtime) as db,
        tenant_transaction(
            db,
            tenant_id=context["tenant"],
            principal_id=principal,
            application_project_id=project or context["project"],
        ),
    ):
        yield db


@pytest.fixture
def context(database, request):
    return graph_context(database, getattr(request, "param", {}))


def graph_context(database, limits):
    result = dict(database=database, tenant=uuid.uuid4().hex, project=uuid.uuid4().hex, run="run-1")
    raw = canonical_json(policy(**limits))
    result["original"] = result["current"] = hashlib.sha256(raw).hexdigest()
    with transaction(result, runtime=False) as db:
        db.execute(
            "INSERT INTO aep.tenants VALUES (%s,%s,'Synthetic graph tenant',0)",
            (result["tenant"], result["tenant"]),
        )
        db.execute(
            "INSERT INTO aep.access_projects VALUES (%s,%s,'{}')",
            (result["tenant"], result["project"]),
        )
        db.execute(
            "INSERT INTO aep.task_graph_contexts (tenant_id,application_project_id,run_id,principal_id,original_policy_bytes,current_policy_bytes) VALUES (%s,%s,%s,'fixture-principal',%s,%s)",
            (result["tenant"], result["project"], result["run"], raw, raw),
        )
    return result


def task(identifier, dependencies=(), *, group="g1", digest="a" * 64):
    return dict(
        task_id=identifier,
        group_id=group,
        assignment_digest=digest,
        dependencies=list(dependencies),
    )


def request(context, tasks, *, revision=0, operation=None):
    return dict(
        operation_id=operation or uuid.uuid4().hex,
        run_id=context["run"],
        expected_revision=revision,
        original_policy_digest=context["original"],
        current_policy_digest=context["current"],
        tasks=tasks,
    )


def append(context, value):
    from ai_support.task_graphs.store import append_revision

    with transaction(context) as db:
        return append_revision(db, value)


def observed(context):
    return context["database"].observe(
        "SELECT revision,request_digest,lifetime_graph,receipt FROM aep.task_graph_revisions WHERE tenant_id=%s ORDER BY revision",
        (context["tenant"],),
    )


def tighten(context, **changes):
    raw = canonical_json(policy(**changes))
    with transaction(context, runtime=False) as db:
        db.execute(
            "UPDATE aep.task_graph_contexts SET current_policy_bytes=%s WHERE tenant_id=%s",
            (raw, context["tenant"]),
        )
    context["current"] = hashlib.sha256(raw).hexdigest()


def test_direct_sql_rejects_unbounded_request(database):
    with (
        database.connect(runtime=True) as db,
        tenant_transaction(
            db, tenant_id="synthetic", principal_id="synthetic", application_project_id="synthetic"
        ),
        pytest.raises(errors.CheckViolation),
        db.transaction(),
    ):
        db.execute(
            "INSERT INTO aep.task_graph_revisions (tenant_id,application_project_id,run_id,operation_id,request_bytes) VALUES ('synthetic','synthetic','r','o',%s)",
            (canonical_json({"tasks": []}),),
        )


def test_append_retains_history_and_replays_without_authority(context):
    first = request(context, [task("a"), task("b", ["a"], group="g2")], operation="original")
    receipt = append(context, first)
    assert receipt == dict(
        run_id="run-1",
        operation_id="original",
        revision=1,
        request_digest=hashlib.sha256(canonical_json(first)).hexdigest(),
        task_count=2,
        group_count=2,
        edge_count=1,
        dependency_depth=2,
        qualified_for_runtime=False,
    )
    assert append(context, first) == receipt
    append(context, request(context, [task("c", ["b"])], revision=1))
    history = observed(context)
    assert [row[0] for row in history] == [1, 2]
    assert set(history[1][2]) == {"a", "b", "c"}
    assert history[0][3] == receipt
    tighten(context, max_tasks_per_run=1)
    assert append(context, first) == receipt  # historical replay, no new authority
    assert observed(context) == history
    with pytest.raises(errors.CheckViolation):
        append(context, request(context, [task("d")], revision=2))
    assert observed(context) == history


@pytest.mark.parametrize(
    "tasks",
    [
        [task("a", ["missing"])],
        [task("a", ["b"]), task("b", ["a"])],
        [task("a", ["a"])],
        [task("a"), task("a")],
    ],
)
def test_invalid_graph_never_persists(context, tasks):
    with pytest.raises((ValueError, errors.CheckViolation)):
        append(context, request(context, tasks))
    assert observed(context) == []


@pytest.mark.parametrize(
    "change", ["assignment", "dependencies", "group", "command", "revision", "policy"]
)
def test_identity_and_compare_and_set_are_immutable(context, change):
    original = request(context, [task("a")], operation="same")
    append(context, original)
    before = observed(context)
    value = request(context, [task("a")], revision=1)
    if change == "assignment":
        value["tasks"][0]["assignment_digest"] = "b" * 64
    if change == "dependencies":
        value["tasks"][0]["dependencies"] = ["b"]
        value["tasks"].append(task("b"))
    if change == "group":
        value["tasks"][0]["group_id"] = "g2"
    if change == "command":
        value["operation_id"] = "same"
    if change == "revision":
        value["expected_revision"] = 0
    if change == "policy":
        value["current_policy_digest"] = "c" * 64
    with pytest.raises(errors.CheckViolation):
        append(context, value)
    assert observed(context) == before


@pytest.mark.parametrize(
    "limit,tasks",
    [
        ("max_tasks_per_run", [task("b")]),
        ("max_groups_per_run", [task("b", group="g2")]),
        ("max_dependency_edges_per_run", [task("b", ["a"]), task("c", ["a"])]),
        ("max_dependency_depth", [task("b", ["a"])]),
        ("max_graph_revisions_per_run", [task("b")]),
    ],
)
def test_current_tighter_lifetime_limits(context, limit, tasks):
    append(context, request(context, [task("a")]))
    tighten(context, **{limit: 1})
    before = observed(context)
    with pytest.raises(errors.CheckViolation):
        append(context, request(context, tasks, revision=1))
    assert observed(context) == before


def test_outer_rollback_and_scope(context):
    from ai_support.task_graphs.store import append_revision

    value = request(context, [task("a")])
    with pytest.raises(RuntimeError, match="outer abort"), transaction(context) as db:
        append_revision(db, value)
        raise RuntimeError("outer abort")
    assert observed(context) == []
    for scope in ({"principal": "other"}, {"project": "other"}):
        with transaction(context, **scope) as db, pytest.raises(errors.CheckViolation):
            append_revision(db, value)
    with (
        context["database"].connect(runtime=True) as db,
        pytest.raises(ValueError, match="outer transaction"),
    ):
        append_revision(db, value)
    assert append(context, value)["revision"] == 1


@pytest.mark.parametrize("same_command", [False, True])
def test_concurrent_commands_serialize_and_charge_once(context, same_command):
    barrier = Barrier(2)

    def contender(index):
        value = request(context, [task("a")], operation="shared" if same_command else str(index))
        barrier.wait(timeout=10)
        try:
            return append(context, value)
        except errors.CheckViolation:
            return "refused"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(contender, range(2)))
    assert len(observed(context)) == 1
    if same_command:
        assert outcomes[0] == outcomes[1]
    else:
        assert outcomes.count("refused") == 1


@pytest.mark.parametrize("context", [{"max_tasks_per_run": 1}], indirect=True)
def test_concurrent_lifetime_admission_cannot_recycle_after_cas_retry(context):
    barrier = Barrier(2)
    proposals = [request(context, [task(str(index))]) for index in range(2)]

    def contender(index):
        barrier.wait(timeout=10)
        try:
            return append(context, proposals[index])
        except errors.CheckViolation:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(contender, range(2)))
    assert outcomes.count(None) == 1
    loser = outcomes.index(None)
    before = observed(context)
    proposals[loser]["expected_revision"] = 1
    with pytest.raises(errors.CheckViolation):
        append(context, proposals[loser])
    assert observed(context) == before
    assert before[0][3]["task_count"] == 1


def test_waiting_append_observes_policy_change(context):
    value = request(context, [task("a"), task("b")])
    entered = Event()
    waiter = []

    def waiting():
        from ai_support.task_graphs.store import append_revision

        with transaction(context) as db:
            waiter.append(db.info.backend_pid)
            entered.set()
            return append_revision(db, value)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction(context, runtime=False) as db:
            db.execute(
                "UPDATE aep.task_graph_contexts SET current_policy_bytes=%s WHERE tenant_id=%s",
                (canonical_json(policy(max_tasks_per_run=1)), context["tenant"]),
            )
            future = pool.submit(waiting)
            assert entered.wait(timeout=10)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                waiting_rows = context["database"].observe(
                    "SELECT pg_blocking_pids(%s)", (waiter[0],)
                )
                if waiting_rows == [([db.info.backend_pid],)]:
                    break
                time.sleep(0.02)
            else:
                pytest.fail("The contender never reached the locked context")
        with pytest.raises(errors.CheckViolation):
            future.result(timeout=15)
    assert observed(context) == []


def test_runtime_cannot_issue_context_or_rewrite_history(context):
    append(context, request(context, [task("a")]))
    before = observed(context)
    statements = [
        "UPDATE aep.task_graph_contexts SET last_revision=0",
        "DELETE FROM aep.task_graph_contexts",
        "TRUNCATE aep.task_graph_revisions",
        "UPDATE aep.task_graph_revisions SET revision=2",
        "DELETE FROM aep.task_graph_revisions",
        "INSERT INTO aep.task_graph_contexts (run_id) VALUES ('forged')",
        "SELECT aep.task_graph_append()",
    ]
    for statement in statements:
        with (
            transaction(context) as db,
            pytest.raises(errors.InsufficientPrivilege),
            db.transaction(),
        ):
            db.execute(statement)
    assert observed(context) == before


@pytest.mark.parametrize(
    "context",
    [
        {
            "max_tasks_per_run": 10000,
            "max_groups_per_run": 100,
            "max_dependency_edges_per_run": 40000,
            "max_dependency_depth": 32,
            "max_graph_revisions_per_run": 100,
        }
    ],
    indirect=True,
)
def test_release_ceiling_graph_and_finite_depth(context):
    # Exactly 10,000 tasks / 100 groups / 40,000 edges. This is correctness at
    # the safety bound, not throughput or 10,000 executing agents evidence.
    tasks = [
        task(
            f"t{i:05}",
            [f"t{d:05}" for d in range(4 + (i >= 9960))] if i >= 10 else (),
            group=f"g{i // 100}",
        )
        for i in range(10000)
    ]
    receipt = append(context, request(context, tasks))
    assert (
        receipt["task_count"],
        receipt["group_count"],
        receipt["edge_count"],
        receipt["dependency_depth"],
    ) == (10000, 100, 40000, 2)
    before = observed(context)
    with pytest.raises(errors.CheckViolation):
        append(context, request(context, [task("overflow", group="overflow")], revision=1))
    assert observed(context) == before


@pytest.mark.parametrize(
    "context",
    [
        {
            "max_tasks_per_run": 100,
            "max_dependency_edges_per_run": 40,
            "max_dependency_depth": 32,
            "max_graph_revisions_per_run": 100,
        }
    ],
    indirect=True,
)
def test_depth_group_and_revision_limits(context):
    chain = [task(str(i), [str(i - 1)] if i else ()) for i in range(32)]
    assert append(context, request(context, chain))["dependency_depth"] == 32
    with pytest.raises(errors.CheckViolation):
        append(context, request(context, [task("deep", ["31"])], revision=1))
    for revision in range(1, 100):
        assert (
            append(context, request(context, [task("0")], revision=revision))["revision"]
            == revision + 1
        )
    with pytest.raises(errors.CheckViolation):
        append(context, request(context, [task("0")], revision=100))
    assert len(observed(context)) == 100


@pytest.mark.parametrize("context", [{"max_tasks_per_run": 200}], indirect=True)
def test_groups_cannot_hold_more_than_one_hundred_lifetime_tasks(context):
    append(context, request(context, [task(str(i)) for i in range(100)]))
    with pytest.raises(errors.CheckViolation):
        append(context, request(context, [task("overflow")], revision=1))
    assert (
        append(context, request(context, [task("allowed", group="g2")], revision=1))["task_count"]
        == 101
    )


@pytest.mark.parametrize(
    "change", ["extra", "bool", "missing", "negative", "zero", "over", "order"]
)
def test_protected_policy_rejects_invalid_shapes(context, change):
    p = policy()
    if change == "extra":
        p["enabled"] = True
    if change == "bool":
        p["max_tasks_per_run"] = True
    if change == "missing":
        del p["max_tasks_per_run"]
    if change == "negative":
        p["max_tasks_per_run"] = -1
    if change == "zero":
        p["max_tasks_per_run"] = 0
    if change == "over":
        p["max_tasks_per_run"] = 10001
    if change == "order":
        p["max_pending_runs_per_project"] = 100
    with (
        transaction(context, runtime=False) as db,
        pytest.raises(errors.CheckViolation),
        db.transaction(),
    ):
        db.execute(
            "UPDATE aep.task_graph_contexts SET current_policy_bytes=%s", (canonical_json(p),)
        )
    assert observed(context) == []


def test_original_ceiling_survives_policy_relaxation_and_closed_context(context):
    tighten(context, max_tasks_per_run=100)
    with pytest.raises(errors.CheckViolation):
        append(context, request(context, [task(str(i)) for i in range(21)]))
    value = request(context, [task("a")])
    receipt = append(context, value)
    with transaction(context, runtime=False) as db:
        with pytest.raises(errors.CheckViolation), db.transaction():
            db.execute(
                "UPDATE aep.task_graph_contexts SET original_policy_bytes=%s",
                (canonical_json(policy(max_tasks_per_run=100)),),
            )
        db.execute("UPDATE aep.task_graph_contexts SET closed=true")
    assert append(context, value) == receipt
    with pytest.raises(errors.CheckViolation):
        append(context, request(context, [task("b")], revision=1))


def test_direct_sql_cannot_bypass_graph_validation(context):
    before = observed(context)
    bad = [
        request(context, [task("a", ["missing"])]),
        request(context, [task("a"), task("a")]),
        request(context, [task("a", ["a"])]),
        request(context, [task("a", ["b", "b"]), task("b")]),
        request(context, [task("a", [1])]),
        request(context, [task("a")]) | {"expected_revision": True},
    ]
    for value in bad:
        with transaction(context) as db, pytest.raises(errors.CheckViolation), db.transaction():
            db.execute(
                "INSERT INTO aep.task_graph_revisions (tenant_id,application_project_id,run_id,operation_id,request_bytes) VALUES (%s,%s,%s,%s,%s)",
                (
                    context["tenant"],
                    context["project"],
                    context["run"],
                    value["operation_id"],
                    canonical_json(value),
                ),
            )
    assert observed(context) == before


@pytest.fixture
def retained_context():
    # Only the historical reservation setup may precede enrollment. Graph
    # operations run after the registered migration chain reaches M71.
    database = original_database(maximum=66)
    try:
        yield graph_context(database, {})
    finally:
        database.close()
        assert (
            database.container_id is None and not database.volume_ids and database.temporary is None
        )


def test_graph_revisions_leave_active_uncertain_resource_accounting_unchanged(retained_context):
    from psycopg.types.json import Jsonb
    from tests.integration.backend.test_resource_reservations import (
        counters,
        effects,
    )
    from tests.integration.backend.test_resource_reservations import (
        request as resource_request,
    )
    from tests.integration.backend.test_resource_reservations import (
        transaction as resource_transaction,
    )

    from ai_support.resource_reservations.inputs import allocation_id, physical_pool_id
    from ai_support.resource_reservations.store import reserve, retain

    context = retained_context
    capacity = dict(context, platform=uuid.uuid4().hex, pools=[])
    pool = physical_pool_id("node", capacity["platform"], "node-1", "cpu_millicores")
    capacity["pools"] = [(pool, "cpu_millicores")]
    with resource_transaction(capacity, runtime=False) as db:
        db.execute("SELECT set_config('aep.resource_pool','physical-v1',true)")
        db.execute(
            "INSERT INTO aep.resource_pools (pool_id,capacity_kind,platform_uid,resource_uid,resource_class,source_identity,total_limit,normal_limit,control_reserve) VALUES (%s,'node',%s,'node-1','cpu_millicores',%s,120,100,20)",
            (pool, capacity["platform"], Jsonb({"installation": "synthetic"})),
        )
        db.execute(
            "INSERT INTO aep.resource_tenant_allocations (pool_id,tenant_id,ceiling) VALUES (%s,%s,100)",
            (pool, capacity["tenant"]),
        )
        db.execute(
            "INSERT INTO aep.resource_project_allocations (pool_id,tenant_id,application_project_id,allocation_id,policy_digest,ceiling) VALUES (%s,%s,%s,%s,%s,100)",
            (
                pool,
                capacity["tenant"],
                capacity["project"],
                allocation_id(pool, capacity["tenant"], capacity["project"]),
                "a" * 64,
            ),
        )
    with resource_transaction(capacity) as db:
        records = reserve(db, resource_request(capacity, amount=60))
        retain(db, "root", records[0]["reservation_id"], consumed=20, uncertain=10, state="unknown")

    def snapshot():
        return (
            counters(capacity),
            effects(capacity),
            context["database"].observe(
                "SELECT consumed,uncertain,state FROM aep.resource_reservations WHERE tenant_id=%s",
                (context["tenant"],),
            ),
            context["database"].observe(
                "SELECT t.partitioned,t.charged,p.charged "
                "FROM aep.resource_tenant_allocations t "
                "JOIN aep.resource_project_allocations p USING (pool_id,tenant_id) "
                "WHERE t.pool_id=%s AND t.tenant_id=%s AND p.application_project_id=%s",
                (pool, context["tenant"], context["project"]),
            ),
        )

    before = snapshot()
    assert before[0] == [("cpu_millicores", 100, 60)]
    assert before[2] == [(20, 10, "unknown")]
    assert before[3] == [(100, 60, 60)]
    advance_to_current(context["database"], 66)
    assert snapshot() == before
    with (
        resource_transaction(capacity, runtime=False) as db,
        pytest.raises(errors.NoDataFound),
        db.transaction(),
    ):
        db.execute("UPDATE aep.resource_pools SET charged=charged WHERE false")
    assert observed(context) == []
    first = request(context, [task("a")])
    receipt = append(context, first)
    assert snapshot() == before
    append(context, request(context, [task("b", ["a"])], revision=1))
    assert snapshot() == before
    assert append(context, first) == receipt
    assert [row[0] for row in observed(context)] == [1, 2]
    assert snapshot() == before
