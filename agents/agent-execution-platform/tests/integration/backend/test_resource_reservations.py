"""Historical kernel mechanics and current unenrolled refusals, with fixture issuers."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier

import pytest
from psycopg import Error, errors
from psycopg.types.json import Jsonb
from tests.fixtures.grant_predecessor import advance_to_current
from tests.fixtures.reservation_vector import request as request
from tests.integration.backend.test_c10_accounting_migration import versions
from tests.integration.backend.test_resource_control_migration import original_database

from ai_support.contracts import canonical_json
from ai_support.db.transaction import tenant_transaction
from ai_support.resource_reservations.inputs import allocation_id, physical_pool_id
from ai_support.resource_reservations.store import release, reserve, retain

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database(record_testsuite_property):
    # Exercise the original kernel before enrollment guards take ownership.
    result = original_database(maximum=66)
    try:
        assert [version for version, _ in versions(result)] == list(range(1, 67))
        record_testsuite_property("resource_fixture_directory", str(result.directory))
        record_testsuite_property("resource_database_container", result.container_id)
        for volume in result.volume_ids:
            record_testsuite_property("resource_database_volume", volume)
        yield result
    finally:
        result.close()


@contextmanager
def transaction(capacity, *, runtime=True, project=None):
    with (
        capacity["database"].connect(runtime=runtime) as db,
        tenant_transaction(
            db,
            tenant_id=capacity["tenant"],
            principal_id="fixture-principal",
            application_project_id=project or capacity["project"],
        ),
    ):
        yield db


@pytest.fixture
def capacity(database):
    return provision_capacity(database)


def provision_capacity(database):
    tenant, project, platform = (uuid.uuid4().hex for _ in range(3))
    context = {
        "database": database,
        "tenant": tenant,
        "project": project,
        "platform": platform,
        "pools": [],
    }
    with transaction(context, runtime=False) as db:
        db.execute("SELECT set_config('aep.resource_pool','physical-v1',true)")
        db.execute(
            "INSERT INTO aep.tenants VALUES (%s,%s,'Synthetic resource tenant',0)", (tenant, tenant)
        )
        db.execute("INSERT INTO aep.access_projects VALUES (%s,%s,'{}')", (tenant, project))
        for resource in ("cpu_millicores", "memory_bytes"):
            pool = physical_pool_id("node", platform, "node-1", resource)
            context["pools"].append((pool, resource))
            db.execute(
                "INSERT INTO aep.resource_pools (pool_id,capacity_kind,platform_uid,resource_uid,resource_class,source_identity,total_limit,normal_limit,control_reserve) VALUES (%s,'node',%s,'node-1',%s,%s,120,100,20)",
                (
                    pool,
                    platform,
                    resource,
                    Jsonb(
                        {
                            "installation": "synthetic",
                            "recovery": "fixture",
                            "configuration": "fixture",
                        }
                    ),
                ),
            )
            db.execute(
                "INSERT INTO aep.resource_tenant_allocations (pool_id,tenant_id,ceiling) VALUES (%s,%s,100)",
                (pool, tenant),
            )
            db.execute(
                "INSERT INTO aep.resource_project_allocations (pool_id,tenant_id,application_project_id,allocation_id,policy_digest,ceiling) VALUES (%s,%s,%s,%s,%s,100)",
                (pool, tenant, project, allocation_id(pool, tenant, project), "a" * 64),
            )
    return context


def counters(capacity):
    return capacity["database"].observe(
        "SELECT resource_class,partitioned,charged FROM aep.resource_pools WHERE platform_uid=%s ORDER BY resource_class",
        (capacity["platform"],),
    )


def effects(capacity):
    return tuple(
        capacity["database"].observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (capacity["tenant"],)
        )[0][0]
        for table in (
            "resource_vectors",
            "resource_reservations",
            "resource_journal",
            "resource_outbox",
        )
    )


def evidence(capacity, operation, *, mutate=None, reason="quiescent"):
    """Synthetic owner setup only; the production evidence issuer is absent."""
    identifier = uuid.uuid4().hex
    with transaction(capacity, runtime=False) as db:
        snapshot = db.execute(
            "SELECT aep.resource_snapshot(%s,%s,%s)",
            (capacity["tenant"], capacity["project"], operation),
        ).fetchone()[0]
        if mutate:
            mutate(snapshot)
        db.execute(
            "INSERT INTO aep.resource_release_evidence (evidence_id,tenant_id,application_project_id,operation_id,request_digest,snapshot,reason) SELECT %s,tenant_id,application_project_id,operation_id,request_digest,%s,%s FROM aep.resource_vectors WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
            (
                identifier,
                Jsonb(snapshot),
                reason,
                capacity["tenant"],
                capacity["project"],
                operation,
            ),
        )
    return identifier


def test_vector_retry_and_release_receipt(capacity):
    vector = request(capacity)
    with transaction(capacity) as db:
        first = reserve(db, vector)
    assert effects(capacity) == (1, 2, 1, 1)
    assert [row[2] for row in counters(capacity)] == [60, 60]
    vector["reservations"].reverse()
    with transaction(capacity) as db:
        assert reserve(db, vector) == first
        retain(db, "root", first[0]["reservation_id"], consumed=10, uncertain=20, state="unknown")
        assert reserve(db, vector) == first
    with pytest.raises(ValueError, match="conflicts"), transaction(capacity) as db:
        reserve(db, request(capacity, amount=61))
    receipt = evidence(capacity, "root")
    with transaction(capacity) as db:
        released = release(db, "root", receipt)
    assert all(
        row["state"] == "released" and row["release_receipt_id"] == receipt for row in released
    )
    assert [row[2] for row in counters(capacity)] == [0, 0]
    with transaction(capacity) as db:
        assert release(db, "root", receipt) == released
        assert reserve(db, vector) == first
    assert effects(capacity) == (1, 2, 2, 2)


def test_concurrent_final_vector_and_reverse_order(capacity):
    barrier = Barrier(2)

    def compete(index):
        value = request(capacity, operation=f"root-{index}", amount=100)
        if index:
            value["reservations"].reverse()
        barrier.wait(timeout=10)
        try:
            with transaction(capacity) as db:
                reserve(db, value)
            return "acquired"
        except Error as error:
            assert error.sqlstate == "23514"
            return "exhausted"

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(compete, (0, 1))) == ["acquired", "exhausted"]
    assert effects(capacity) == (1, 2, 1, 1)
    assert [row[2] for row in counters(capacity)] == [100, 100]


def test_one_exhausted_dimension_rolls_back_entire_vector(capacity):
    first = request(capacity, amount=80)
    first["reservations"] = first["reservations"][:1]
    with transaction(capacity) as db:
        reserve(db, first)
    before = counters(capacity), effects(capacity)
    with pytest.raises(Error), transaction(capacity) as db:
        reserve(db, request(capacity, operation="second", amount=30))
    assert (counters(capacity), effects(capacity)) == before


def test_children_partition_parent_and_unknown_is_not_refunded(capacity):
    root = request(capacity, amount=100)
    with transaction(capacity) as db:
        reserve(db, root)
    parents = {item["pool_id"]: item["record"]["reservation_id"] for item in root["reservations"]}
    with transaction(capacity) as db:
        children = reserve(db, request(capacity, "child", 60, parents=parents, task="child-task"))
        retain(
            db, "child", children[0]["reservation_id"], consumed=20, uncertain=30, state="unknown"
        )
    before = counters(capacity), effects(capacity)
    with pytest.raises(Error), transaction(capacity) as db:
        reserve(db, request(capacity, "sibling", 41, parents=parents, task="sibling-task"))
    with pytest.raises(Error), transaction(capacity) as db:
        retain(db, "child", children[0]["reservation_id"], consumed=20, uncertain=0, state="active")
    parent_receipt = evidence(capacity, "root")
    with pytest.raises(Error), transaction(capacity) as db:
        release(db, "root", parent_receipt)
    assert (counters(capacity), effects(capacity)) == before
    child_receipt = evidence(capacity, "child")
    with transaction(capacity) as db:
        release(db, "child", child_receipt)
    assert [row[2] for row in counters(capacity)] == [100, 100]
    with pytest.raises(Error), transaction(capacity) as db:
        release(db, "root", parent_receipt)
    fresh = evidence(capacity, "root")
    with transaction(capacity) as db:
        release(db, "root", fresh)
    assert [row[2] for row in counters(capacity)] == [0, 0]


@pytest.mark.parametrize("field", ["reserved", "uncertain", "reservation_id", "record"])
def test_wrong_evidence_cannot_release(capacity, field):
    with transaction(capacity) as db:
        reserve(db, request(capacity))

    def corrupt(snapshot):
        snapshot[0][field] = {"binding": "wrong"} if field == "record" else "wrong"

    wrong = evidence(capacity, "root", mutate=corrupt)
    with pytest.raises(Error), transaction(capacity) as db:
        release(db, "root", wrong)
    assert [row[2] for row in counters(capacity)] == [60, 60]


def test_evidence_cannot_be_reused_for_other_vector(capacity):
    with transaction(capacity) as db:
        reserve(db, request(capacity, "first", 40))
        reserve(db, request(capacity, "second", 40))
    receipt = evidence(capacity, "first")
    with pytest.raises(Error), transaction(capacity) as db:
        release(db, "second", receipt)
    with transaction(capacity) as db:
        release(db, "first", receipt)
    assert [row[2] for row in counters(capacity)] == [40, 40]


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE aep.resource_pools SET charged=0",
        "UPDATE aep.resource_pools SET normal_limit=200",
        "UPDATE aep.resource_project_allocations SET ceiling=200",
        "UPDATE aep.resource_reservations SET allocated_children=0",
        "DELETE FROM aep.resource_vectors",
        "INSERT INTO aep.resource_release_evidence(evidence_id) VALUES ('fabricated')",
        "TRUNCATE aep.resource_reservations CASCADE",
    ],
)
def test_runtime_cannot_rewrite_accounting_or_issue_evidence(capacity, statement):
    with transaction(capacity) as db:
        reserve(db, request(capacity))
    before = counters(capacity), effects(capacity)
    with pytest.raises(Error) as failure, transaction(capacity) as db:
        db.execute(statement)
    assert failure.value.sqlstate == "42501"
    assert (counters(capacity), effects(capacity)) == before


def test_outer_rollback_and_partial_direct_sql_vector_leave_no_effects(capacity):
    with pytest.raises(RuntimeError), transaction(capacity) as db:
        reserve(db, request(capacity))
        raise RuntimeError("Declared caller transaction rollback")
    assert effects(capacity) == (0, 0, 0, 0)
    with pytest.raises(Error), transaction(capacity) as db:
        db.execute(
            "INSERT INTO aep.resource_vectors(tenant_id,application_project_id,operation_id,request_bytes) VALUES (%s,%s,'root',%s)",
            (capacity["tenant"], capacity["project"], canonical_json(request(capacity))),
        )
    assert effects(capacity) == (0, 0, 0, 0)


def test_project_rls_and_parent_lineage(capacity):
    root = request(capacity)
    with transaction(capacity) as db:
        reserve(db, root)
    with transaction(capacity, project="other-project") as db:
        assert db.execute("SELECT count(*) FROM aep.resource_reservations").fetchone() == (0,)
    parents = {item["pool_id"]: item["record"]["reservation_id"] for item in root["reservations"]}
    child = request(capacity, "child", 20, parents=parents)
    for item in child["reservations"]:
        item["record"]["binding"]["execution_epoch"] = 2
    with pytest.raises(Error), transaction(capacity) as db:
        reserve(db, child)
    assert effects(capacity) == (1, 2, 1, 1)


def test_pool_identity_native_canonical_parity(capacity):
    with transaction(capacity) as db:
        parts = ["node", "platform-雪", 'node-"\\\n', "memory_bytes"]
        actual = db.execute("SELECT aep.resource_identity(%s)", (parts,)).fetchone()[0]
        assert actual == physical_pool_id(*parts)


def test_control_reserve_and_partition_limits_cannot_be_borrowed(capacity):
    pool, _ = capacity["pools"][0]
    other = uuid.uuid4().hex
    with transaction(capacity, runtime=False) as db:
        db.execute(
            "INSERT INTO aep.access_projects VALUES (%s,%s,'{}')", (capacity["tenant"], other)
        )
    with pytest.raises(Error), transaction(capacity, runtime=False, project=other) as db:
        db.execute(
            "INSERT INTO aep.resource_project_allocations(pool_id,tenant_id,application_project_id,allocation_id,policy_digest,ceiling) VALUES (%s,%s,%s,%s,%s,1)",
            (
                pool,
                capacity["tenant"],
                other,
                allocation_id(pool, capacity["tenant"], other),
                "a" * 64,
            ),
        )
    with pytest.raises(Error), transaction(capacity) as db:
        reserve(db, request(capacity, amount=101))
    assert [row[2] for row in counters(capacity)] == [0, 0]
    with pytest.raises(Error), transaction(capacity, runtime=False) as db:
        db.execute("SELECT set_config('aep.resource_pool','physical-v1',true)")
        db.execute(
            "UPDATE aep.resource_pools SET source_identity=%s WHERE pool_id=%s",
            (Jsonb({"policy_revision": "new-alias"}), pool),
        )
    with pytest.raises(Error), transaction(capacity, runtime=False) as db:
        db.execute("SELECT set_config('aep.resource_pool','physical-v1',true)")
        db.execute(
            "INSERT INTO aep.resource_pools(pool_id,capacity_kind,platform_uid,resource_uid,resource_class,source_identity,total_limit,normal_limit,control_reserve) SELECT %s,capacity_kind,platform_uid,resource_uid,resource_class,'{}',120,100,20 FROM aep.resource_pools WHERE pool_id=%s",
            ("b" * 64, pool),
        )


@pytest.mark.parametrize("mutation", ["pool", "parent", "run", "epoch", "generation", "policy"])
def test_child_cannot_change_parent_lineage(capacity, mutation):
    root = request(capacity)
    with transaction(capacity) as db:
        reserve(db, root)
    parents = {item["pool_id"]: item["record"]["reservation_id"] for item in root["reservations"]}
    child = request(capacity, "child", 20, parents=parents)
    for item in child["reservations"]:
        row = item["record"]
        if mutation == "pool":
            row["parent_reservation_id"] = next(
                value for pool, value in parents.items() if pool != item["pool_id"]
            )
        elif mutation == "parent":
            row["parent_reservation_id"] = row["reservation_id"]
        elif mutation == "run":
            row["run_id"] = row["binding"]["run_id"] = "another-run"
        elif mutation == "epoch":
            row["lease_epoch"] = 2
        elif mutation == "generation":
            row["resource_generation"] = 2
        else:
            row["policy_digest"] = "b" * 64
    if mutation == "parent":
        with (
            pytest.raises(ValueError, match="^Invalid reservation parent$"),
            transaction(capacity) as db,
        ):
            reserve(db, child)
    else:
        with pytest.raises(errors.RaiseException), transaction(capacity) as db:
            reserve(db, child)
    assert effects(capacity) == (1, 2, 1, 1)


def test_direct_self_parent_insert_still_fails_at_postgres(capacity):
    vector = request(capacity)
    item = vector["reservations"][0]
    row = item["record"]
    row["parent_reservation_id"] = row["reservation_id"]
    scope = (capacity["tenant"], capacity["project"], vector["operation_id"])
    before = counters(capacity), effects(capacity)
    with (
        pytest.raises(errors.RaiseException, match="Reservation parent lineage mismatch"),
        transaction(capacity) as db,
    ):
        db.execute("SELECT set_config('aep.resource_pool','physical-v1',true)")
        db.execute(
            "INSERT INTO aep.resource_vectors (tenant_id,application_project_id,operation_id,"
            "request_bytes) VALUES (%s,%s,%s,%s)",
            (*scope, canonical_json(vector)),
        )
        db.execute(
            "INSERT INTO aep.resource_reservations (tenant_id,application_project_id,"
            "operation_id,pool_id,reservation_id,parent_id,record,reserved) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                *scope,
                item["pool_id"],
                row["reservation_id"],
                row["parent_reservation_id"],
                Jsonb(row),
                row["reserved"],
            ),
        )
    assert (counters(capacity), effects(capacity)) == before


def test_concurrent_release_is_one_refund_and_one_event(capacity):
    with transaction(capacity) as db:
        reserve(db, request(capacity))
    receipt = evidence(capacity, "root")
    barrier = Barrier(2)

    def settle(_):
        barrier.wait(timeout=10)
        with transaction(capacity) as db:
            return release(db, "root", receipt)

    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = workers.map(settle, (0, 1))
    assert first == second
    assert [row[2] for row in counters(capacity)] == [0, 0]
    assert effects(capacity) == (1, 2, 2, 2)


def test_occupied_parent_and_stale_evidence_keep_capacity(capacity):
    root = request(capacity)
    with transaction(capacity) as db:
        result = reserve(db, root)
    receipt = evidence(capacity, "root")
    with transaction(capacity) as db:
        retain(db, "root", result[0]["reservation_id"], consumed=50, uncertain=10, state="unknown")
    with pytest.raises(Error), transaction(capacity) as db:
        release(db, "root", receipt)
    with pytest.raises(Error), transaction(capacity) as db:
        db.execute(
            "UPDATE aep.resource_reservations SET consumed=0 WHERE reservation_id=%s",
            (result[0]["reservation_id"],),
        )
    assert [row[2] for row in counters(capacity)] == [60, 60]


@pytest.mark.parametrize(
    "field,value",
    [
        ("reserved", True),
        ("reserved", 0),
        ("consumed", 1),
        ("uncertain", 1),
        ("state", "active"),
        ("resource_class", "cost_microunits"),
        ("parent_reservation_id", "unbound"),
        ("lease_epoch", 1.0),
    ],
)
def test_initial_input_rejection_precedes_any_effect(capacity, field, value):
    vector = request(capacity)
    vector["reservations"][0]["record"][field] = value
    with pytest.raises(ValueError), transaction(capacity) as db:
        reserve(db, vector)
    assert effects(capacity) == (0, 0, 0, 0)


def test_duplicate_dimensions_and_missing_outer_transaction(capacity):
    vector = request(capacity)
    vector["reservations"].append(vector["reservations"][0])
    with pytest.raises(ValueError), transaction(capacity) as db:
        reserve(db, vector)
    with (
        capacity["database"].connect(runtime=True) as db,
        pytest.raises(ValueError, match="outer transaction"),
    ):
        reserve(db, request(capacity))
    assert effects(capacity) == (0, 0, 0, 0)


def test_current_upgrade_retains_occupancy_and_rejects_unenrolled_writers():
    database = original_database(maximum=66)
    try:
        capacity = provision_capacity(database)
        with transaction(capacity) as db:
            first = reserve(db, request(capacity))
            retain(
                db, "root", first[0]["reservation_id"], consumed=20, uncertain=10, state="unknown"
            )

        def snapshot():
            return (
                counters(capacity),
                effects(capacity),
                database.observe(
                    "SELECT reservation_id,reserved,consumed,uncertain,state "
                    "FROM aep.resource_reservations ORDER BY reservation_id"
                ),
            )

        before = snapshot()
        assert [row[2] for row in before[0]] == [60, 60]
        assert before[1] == (1, 2, 1, 1)
        assert (first[0]["reservation_id"], 60, 20, 10, "unknown") in before[2]
        advance_to_current(database, 66)
        assert snapshot() == before
        assert database.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]
        with pytest.raises(errors.NoDataFound), transaction(capacity, runtime=False) as db:
            db.execute("UPDATE aep.resource_pools SET charged=charged WHERE false")
        with pytest.raises(errors.InsufficientPrivilege), transaction(capacity) as db:
            reserve(db, request(capacity, operation="new", amount=1))
        assert snapshot() == before
    finally:
        database.close()
