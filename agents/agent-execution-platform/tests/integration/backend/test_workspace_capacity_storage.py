"""Historical M47 reservation mechanics for a synthetic C-33 placement.

Only fixture allocation, no current enrollment, issuance or executable workload.
Fresh unfunded and upgraded funded databases have separate refusal tests.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from uuid import uuid4

import pytest
from psycopg import errors
from psycopg.types.json import Jsonb
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration.backend.test_credential_connections import ObservedDatabase
from tests.integration.backend.test_resource_reservations import effects, evidence, transaction
from tests.integration.backend.test_workspace_lifecycle_migration import (
    migrate_component,
    prepare_historical,
)
from tests.unit.test_workspace_capacity import setup_workspace

from ai_support.cloud_workspaces.retained_lifecycle_migration import (
    migrate_retained_workspace_lifecycle,
)
from ai_support.contracts import canonical_json
from ai_support.resource_reservations.inputs import allocation_id, physical_pool_id
from ai_support.resource_reservations.store import release, retain
from ai_support.resource_reservations.workspace import reserve_workspace
from ai_support.task_context.inputs import sha

pytestmark = pytest.mark.local_network

# Expected physical ceilings are fixed independently of the product request.
BUDGET = {
    ("node", "node", "workspaces"): 1,
    ("node", "node", "cpu_millicores"): 2000,
    ("node", "node", "memory_bytes"): 2**31,
    ("node", "node", "processes"): 256,
    ("volume", "scratch", "scratch_bytes"): 2**32,
    ("volume", "scratch", "storage_inodes"): 4000,
    ("volume", "persistent", "persistent_bytes"): 2**30,
    ("volume", "persistent", "storage_inodes"): 16000,
    ("provider", "output", "output_bytes"): 2**20,
}


@pytest.fixture(scope="module")
def historical():
    with ObservedDatabase(migrate_schemas=False) as database:
        prepare_historical(database, 47)
        assert database.observe(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ) == [(v,) for v in (*range(1, 48), 49)]
        yield database


def fresh(database):
    tenant, project, platform = (uuid4().hex for _ in range(3))
    return dict(
        database=database,
        tenant=tenant,
        project=project,
        platform=platform,
        candidate=setup_workspace(tenant, project, platform),
    )


def provision(database, short=None):
    ctx = fresh(database)
    tenant, project, platform = ctx["tenant"], ctx["project"], ctx["platform"]
    spec = json.loads(ctx["candidate"]["profile"])["spec"]
    policy = sha(canonical_json(spec["resource_management"]))
    with transaction(ctx, runtime=False) as db:
        db.execute("SELECT set_config('aep.resource_pool','physical-v1',true)")
        db.execute("INSERT INTO aep.tenants VALUES (%s,%s,'Synthetic tenant',0)", (tenant, tenant))
        db.execute("INSERT INTO aep.access_projects VALUES (%s,%s,'{}')", (tenant, project))
        for (kind, uid, category), limit in BUDGET.items():
            pool = physical_pool_id(kind, platform, uid, category)
            normal = limit - int(short == (uid, category))
            db.execute(
                "INSERT INTO aep.resource_pools (pool_id,capacity_kind,platform_uid,resource_uid,"
                "resource_class,source_identity,total_limit,normal_limit,control_reserve) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1)",
                (
                    pool,
                    kind,
                    platform,
                    uid,
                    category,
                    Jsonb(
                        {
                            "installation": "fixture",
                            "recovery": "fixture",
                            "configuration": "fixture",
                        }
                    ),
                    normal + 1,
                    normal,
                ),
            )
            db.execute(
                "INSERT INTO aep.resource_tenant_allocations (pool_id,tenant_id,ceiling) VALUES (%s,%s,%s)",
                (pool, tenant, normal),
            )
            db.execute(
                "INSERT INTO aep.resource_project_allocations (pool_id,tenant_id,application_project_id,"
                "allocation_id,policy_digest,ceiling) VALUES (%s,%s,%s,%s,%s,%s)",
                (pool, tenant, project, allocation_id(pool, tenant, project), policy, normal),
            )
    return ctx


def charges(ctx):
    rows = ctx["database"].observe(
        "SELECT p.capacity_kind,p.resource_uid,p.resource_class,p.charged,t.charged,a.charged "
        "FROM aep.resource_pools p JOIN aep.resource_tenant_allocations t USING (pool_id) "
        "JOIN aep.resource_project_allocations a USING (pool_id,tenant_id) "
        "WHERE p.platform_uid=%s AND t.tenant_id=%s AND a.application_project_id=%s",
        (ctx["platform"], ctx["tenant"], ctx["project"]),
    )
    assert len(rows) == len(BUDGET)
    assert all(pool == tenant == project for *_, pool, tenant, project in rows)
    return {(kind, uid, category): amount for kind, uid, category, amount, _, _ in rows}


def reserve(ctx, **changes):
    candidate = ctx["candidate"]
    with transaction(ctx) as db:
        return reserve_workspace(
            db, **(candidate | {"intent": replace(candidate["intent"], **changes)})
        )


def test_exact_retry_after_lost_reply_and_stale_attachment(historical):
    ctx = provision(historical)
    rows = reserve(ctx)
    assert len(rows) == 9 and charges(ctx) == BUDGET and effects(ctx) == (1, 9, 1, 1)
    assert reserve(ctx) == rows
    with pytest.raises(ValueError, match="conflicts"):
        reserve(ctx, attachment_generation=6)
    assert charges(ctx) == BUDGET and effects(ctx) == (1, 9, 1, 1)


def test_outer_rollback_preserves_all_nine_dimensions(historical):
    ctx = provision(historical)
    with pytest.raises(RuntimeError, match="rollback"), transaction(ctx) as db:
        reserve_workspace(db, **ctx["candidate"])
        assert charges(ctx) == dict.fromkeys(BUDGET, 0)
        raise RuntimeError("rollback")
    assert charges(ctx) == dict.fromkeys(BUDGET, 0) and effects(ctx) == (0, 0, 0, 0)


@pytest.mark.parametrize(
    "short", [(uid, category) for _, uid, category in BUDGET if category != "workspaces"]
)
def test_even_a_one_unit_deficit_cannot_borrow_control_reserve(historical, short):
    ctx = provision(historical, short)
    with pytest.raises(errors.CheckViolation):
        reserve(ctx)
    assert charges(ctx) == dict.fromkeys(BUDGET, 0) and effects(ctx) == (0, 0, 0, 0)


@pytest.mark.parametrize("same", [True, False])
def test_final_capacity_race(historical, same):
    ctx = provision(historical)
    gate = Barrier(2)

    def compete(index):
        gate.wait(timeout=10)
        try:
            return reserve(ctx, operation_id="first" if same or index == 0 else "second")
        except errors.CheckViolation:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = workers.map(compete, [0, 1])
    if same:
        assert first == second and first is not None
    else:
        assert (first is None) != (second is None)
    assert charges(ctx) == BUDGET and effects(ctx) == (1, 9, 1, 1)


def test_unknown_write_keeps_capacity_and_invalidates_prior_release_proof(historical):
    ctx = provision(historical)
    original = reserve(ctx)
    operation = ctx["candidate"]["intent"].operation_id
    old = evidence(ctx, operation)
    row = next(r for r in original if r["resource_class"] == "persistent_bytes")
    with transaction(ctx) as db:
        retain(db, operation, row["reservation_id"], consumed=0, uncertain=4096, state="unknown")
    with pytest.raises(errors.RaiseException), transaction(ctx) as db:
        release(db, operation, old)
    assert reserve(ctx) == original
    assert charges(ctx) == BUDGET
    assert historical.observe(
        "SELECT uncertain,state FROM aep.resource_reservations WHERE reservation_id=%s",
        (row["reservation_id"],),
    ) == [(4096, "unknown")]
    current = evidence(ctx, operation)
    with transaction(ctx) as db:
        release(db, operation, current)
    assert charges(ctx) == dict.fromkeys(BUDGET, 0)
    assert reserve(ctx) == original and charges(ctx) == dict.fromkeys(BUDGET, 0)


def test_fresh_unfunded_workspace_has_no_physical_capacity():
    with ObservedDatabase() as database:
        ctx = fresh(database)
        assert database.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]
        assert database.observe("SELECT count(*) FROM aep.resource_pools") == [(0,)]
        with pytest.raises(ValueError, match="^Physical capacity unavailable$"):
            reserve(ctx)
        assert effects(ctx) == (0, 0, 0, 0)


def test_current_unenrolled_funded_workspace_is_refused_after_upgrade():
    with ObservedDatabase(migrate_schemas=False) as database:
        prepare_historical(database, 47)
        migrate_component(database, migrate_retained_workspace_lifecycle)
        held = provision(database)
        free = provision(database)
        rows = reserve(held)
        pod = next(row for row in rows if row["resource_class"] == "workspaces")
        with transaction(held) as db:
            retain(
                db,
                held["candidate"]["intent"].operation_id,
                pod["reservation_id"],
                consumed=0,
                uncertain=1,
                state="unknown",
            )

        def snapshot():
            return (
                charges(held),
                effects(held),
                charges(free),
                effects(free),
                database.observe(
                    "SELECT uncertain,state FROM aep.resource_reservations WHERE reservation_id=%s",
                    (pod["reservation_id"],),
                ),
            )

        before = snapshot()
        assert before[0] == BUDGET and before[2] == dict.fromkeys(BUDGET, 0)
        assert before[3] == (0, 0, 0, 0) and before[4] == [(1, "unknown")]
        advance_to_current(database, 49)
        assert snapshot() == before
        assert database.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]
        with pytest.raises(errors.InsufficientPrivilege):
            reserve(free)
        assert snapshot() == before
