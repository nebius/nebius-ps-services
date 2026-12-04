"""Real HTTPS responsiveness while synchronous admission waits on PostgreSQL.

Fixture locks alter timing only; product requests perform all transitions.
Permission facts are declared setup, not proof of their upstream workflows.
"""

import importlib.util
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "api_concurrency_fixture", ROOT / "tests/fixtures/task_permissions.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture(scope="module")
def database():
    with fixture.foundation.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database):
    with fixture.foundation.ProtocolFixture(database) as result:
        assert result.login()[0].status_code == 303
        result.session = result.client.get("/v1/session").json()
        yield result


def during_lock(database, blocker, submit, bootstrap):
    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = executor.submit(submit)
        try:
            deadline = time.monotonic() + 5
            while not database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                (blocker.info.backend_pid,),
            )[0][0]:
                assert time.monotonic() < deadline, "HTTP mutation did not reach the held lock"
                time.sleep(0.01)
            independent = executor.submit(bootstrap)
            completed, _ = wait([independent], timeout=2)
            assert not pending.done(), "Mutation escaped the held lock"
        finally:
            blocker.rollback()
        response = pending.result(timeout=5)
        observed = independent.result(timeout=5)
    assert completed, "Independent bootstrap stalled until the mutation lock was released"
    return response, observed


def test_project_creation_lock_keeps_anonymous_bootstrap_responsive(protocol):
    path = f"/v1/tenants/{protocol.tenant}/projects"
    value = {"display_name": "Concurrent project"}
    headers = protocol.headers(protocol.session)
    # A signed-in same-tenant read must wait for the authorization-write guard.
    # Anonymous bootstrap has no authority lock and isolates event-loop health.
    with (
        httpx.Client(
            base_url=protocol.origin, verify=protocol.context, trust_env=False
        ) as anonymous,
        protocol.database.connect(runtime=True) as blocker,
    ):
        blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        assert blocker.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (protocol.tenant,)
        ).fetchone() == (protocol.tenant,)
        response, bootstrap = during_lock(
            protocol.database,
            blocker,
            lambda: protocol.client.post(path, json=value, headers=headers),
            lambda: anonymous.get("/v1/session"),
        )
    assert bootstrap.status_code == 401
    assert response.status_code == 202 and response.json()["state"] == "accepted"
    assert protocol.client.post(path, json=value, headers=headers).json() == response.json()
    assert protocol.client.get(response.headers["location"]).json() == response.json()
    for table in ("access_projects", "project_provisioning_receipts", "idempotency_requests"):
        assert protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (protocol.tenant,)
        ) == [(1,)]


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_permission_lock_keeps_authenticated_bootstrap_responsive(database, decision):
    with fixture.World(database) as world, database.connect(runtime=True) as blocker:
        blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.tenant,))
        blocker.execute("SELECT set_config('aep.project_id',%s,true)", (world.project,))
        assert blocker.execute(
            "SELECT task_id FROM aep.task_permission_heads WHERE task_id=%s FOR UPDATE",
            (world.task,),
        ).fetchone() == (world.task,)
        assert all(not rows for rows in world.outputs().values())
        response, bootstrap = during_lock(
            database,
            blocker,
            lambda: world.request("approver", decision=decision),
            lambda: world.actors["full"][1].get("/v1/session"),
        )
        assert bootstrap.status_code == 200
        assert response.status_code == 202 and response.json()["status"] == "received"
        rows = world.outputs()
        assert all(len(value) == 1 for value in rows.values())
        payload = rows["command_inputs"][0][1]
        assert payload["request"]["decision"] == decision
        assert payload["source_operation"] == decision + "_proposal"
        assert rows["command_handoffs"][0][1]["state"] == "pending"
        assert database.observe(
            "SELECT record FROM aep.task_permission_records WHERE tenant_id=%s AND review_id=%s",
            (world.tenant, world.review["review_id"]),
        ) == [(world.review,)]


def test_project_receipt_failure_rolls_back_and_releases_worker_connection(protocol):
    tables = (
        "access_projects",
        "project_provisioning_receipts",
        "groups",
        "group_memberships",
        "role_assignments",
        "idempotency_requests",
    )

    def snapshot():
        return {
            table: protocol.database.observe(
                f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (protocol.tenant,)
            )
            for table in tables
        }

    before = snapshot()
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_project_receipt() RETURNS trigger LANGUAGE plpgsql "
            "AS $$ BEGIN RAISE EXCEPTION 'fixture receipt failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_project_receipt BEFORE INSERT ON aep.project_provisioning_receipts "
            "FOR EACH ROW EXECUTE FUNCTION aep.reject_project_receipt()"
        )
    path = f"/v1/tenants/{protocol.tenant}/projects"
    headers = protocol.headers(protocol.session)
    value = {"display_name": "Atomic project"}
    try:
        assert protocol.client.post(path, json=value, headers=headers).status_code == 500
        assert snapshot() == before
        assert protocol.client.get("/v1/session").status_code == 200
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_project_receipt ON aep.project_provisioning_receipts")
            db.execute("DROP FUNCTION aep.reject_project_receipt()")
    assert protocol.client.post(path, json=value, headers=headers).status_code == 202
