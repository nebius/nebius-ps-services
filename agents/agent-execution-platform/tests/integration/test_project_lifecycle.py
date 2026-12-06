"""Actual suspension API transitions with independent PostgreSQL postconditions."""

from __future__ import annotations

import importlib.util
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from threading import Barrier

import httpx
import pytest

pytestmark = pytest.mark.local_network
spec = importlib.util.spec_from_file_location(
    "lifecycle_fixture", Path(__file__).resolve().parents[1] / "fixtures/project_access.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture(scope="module")
def database():
    with fixture.foundation.DatabaseFixture() as value:
        yield value


@pytest.fixture
def world(database):
    with fixture.World(database) as value:
        yield value


def project(world):
    return world.database.observe(
        "SELECT record FROM aep.access_projects WHERE tenant_id=%s AND application_project_id=%s",
        (world.protocol.tenant, world.project),
    )[0][0]


def command(world, **changes):
    record = project(world)
    return {
        "operation": "suspend",
        "reason": "Scoped local suspension trial",
        "expected_revision": record["revision"],
        "expected_authorization_revision": record["authorization_revision"],
        **changes,
    }


def send(world, value, *, headers=None):
    return world.client.post(
        world.base + "/lifecycle",
        json=value,
        headers=world.headers() if headers is None else headers,
    )


def receipt(response, state="suspended"):
    assert response.status_code == 202
    value = response.json()
    fixture.checks.source_validate("ProjectProvisioningReceipt", value)
    assert value["operation"] == "suspend" and value["state"] == state
    assert value["bootstrap_assignment_ids"] == []
    return value


def test_suspend_commits_fence_denial_and_receipt_before_response(world):
    before, fences, journals = project(world), world.authority_fences(), world.journals()
    grants = world.authorization_snapshot()
    response = send(world, command(world))
    result = receipt(response)
    after = project(world)
    assert after == {
        **before,
        "status": "suspended",
        "revision": before["revision"] + 1,
        "authorization_revision": before["authorization_revision"] + 1,
    }
    assert world.authority_fences() == (fences[0] + 1, fences[1] + 1)
    assert world.authorization_snapshot() == grants
    current = world.journals()
    new_ids = set(dict(current["access_audit"])) - set(dict(journals["access_audit"]))
    assert len(new_ids) == 1
    identity = new_ids.pop()
    audit = dict(current["access_audit"])[identity]
    assert audit["operation"] == "change_project_lifecycle" and audit["outcome"] == "succeeded"
    assert audit["resource_id"] == world.project and audit["revision"] == after["revision"]
    denial = dict(current["access_denials"])[identity]
    assert denial == dict(current["access_outbox"])[identity]
    assert denial["authorization_revision"] == after["authorization_revision"]
    persisted = world.database.observe(
        "SELECT record FROM aep.project_provisioning_receipts WHERE tenant_id=%s AND receipt_id=%s",
        (world.protocol.tenant, result["receipt_id"]),
    )
    assert persisted == [(result,)]
    polled = world.client.get(response.headers["location"])
    assert polled.status_code == 200 and polled.json() == result
    assert result["expected_project_revision"] == after["revision"]
    assert result["expected_authorization_revision"] == after["authorization_revision"]
    for suffix in ("/model-connections", "/cases", "/runs", "/workspaces"):
        denied = world.client.get(world.base + suffix)
        assert denied.status_code in {403, 404}


def test_suspend_project_manager_can_poll_without_create_permission(world):
    second, _, _, _ = world.seed_administrator()
    world.client = second
    assert world.current()["governance_permissions"] == []
    response = send(world, command(world))
    result = receipt(response)
    polled = world.client.get(response.headers["location"])
    assert polled.status_code == 200 and polled.json() == result
    # The declared project.view policy also allows this administrator to poll
    # the creation receipt initiated by a different principal.
    created = world.client.get(world.base + "/provisioning/" + world.receipt["receipt_id"])
    assert created.status_code == 200 and created.json() == world.receipt


def test_suspend_replay_and_changed_body(world):
    value = command(world)
    headers = world.headers(key=uuid.uuid4().hex)
    first = send(world, value, headers=headers)
    result = receipt(first)
    state, journals = project(world), world.journals()
    retried = send(world, value, headers=headers)
    assert receipt(retried) == result
    conflict = send(world, {**value, "reason": "Changed body"}, headers=headers)
    assert conflict.status_code == 409
    assert project(world) == state and world.journals() == journals


@pytest.mark.parametrize("field", ["expected_revision", "expected_authorization_revision"])
def test_stale_revision_has_fenced_receipt_without_suspension(world, field):
    before, fences, journals = project(world), world.authority_fences(), world.journals()
    response = send(world, command(world, **{field: 0}))
    result = receipt(response, "fenced")
    assert result["blocking_codes"] == ["revision_conflict"]
    assert project(world) == before and world.authority_fences() == fences
    assert world.journals() == journals


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_commands_only_one_suspension(world, same_key):
    value = command(world)
    headers = [world.headers(key=uuid.uuid4().hex) for _ in range(2)]
    if same_key:
        headers[1] = headers[0]
    barrier = Barrier(2)

    def act(header):
        barrier.wait(timeout=5)
        response = send(world, value, headers=header)
        assert response.status_code == 202
        return response.json()

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(act, headers))
    if same_key:
        assert results[0] == results[1] and results[0]["state"] == "suspended"
    else:
        assert sorted(item["state"] for item in results) == ["fenced", "suspended"]
    assert project(world)["revision"] == value["expected_revision"] + 1


@pytest.mark.parametrize("status", ["active", "provisioning_failed"])
def test_suspend_other_source_states_preserves_owned_binding(world, status):
    # Declared pre-trial state fixture, never activation-controller proof.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.access_projects SET record=record || %s::jsonb "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (
                '{"status":"' + status + '","execution_binding_id":"held-binding"}',
                world.protocol.tenant,
                world.project,
            ),
        )
    before = project(world)
    response = send(world, command(world))
    receipt(response)
    assert project(world) == {
        **before,
        "status": "suspended",
        "revision": before["revision"] + 1,
        "authorization_revision": before["authorization_revision"] + 1,
    }


def test_already_suspended_fresh_key_is_failed_without_another_fence(world):
    first = send(world, command(world))
    receipt(first)
    before, fences, journals = project(world), world.authority_fences(), world.journals()
    second = send(world, command(world))
    assert receipt(second, "failed")["blocking_codes"] == ["project_already_suspended"]
    assert project(world) == before and world.authority_fences() == fences
    assert world.journals() == journals


@pytest.mark.parametrize("field", ["expected_revision", "expected_authorization_revision"])
@pytest.mark.parametrize("replay", [False, True])
def test_revision_float_rejected_before_fresh_admission_or_replay(world, field, replay):
    value, headers = command(world), world.headers()
    if replay:
        first = send(world, value, headers=headers)
        receipt(first)
    before, journals = project(world), world.journals()
    response = send(world, {**value, field: float(value[field])}, headers=headers)
    assert response.status_code == 422
    assert project(world) == before and world.journals() == journals


@pytest.mark.parametrize("operation", ["enable", "retry_provisioning"])
def test_readiness_operations_still_unavailable_without_effects(world, operation):
    before, journals = project(world), world.journals()
    response = send(world, command(world, operation=operation))
    assert response.status_code == 503
    assert project(world) == before and world.journals() == journals
    rows = world.database.observe(
        "SELECT receipt_id FROM aep.project_provisioning_receipts "
        "WHERE tenant_id=%s AND application_project_id=%s",
        (world.protocol.tenant, world.project),
    )
    assert rows == [(world.receipt["receipt_id"],)]


@pytest.mark.parametrize(
    "header", ["origin", "x-csrf-token", "x-aep-contract-identity", "idempotency-key"]
)
def test_suspend_requires_normal_mutation_headers(world, header):
    before, journals = project(world), world.journals()
    headers = {key: value for key, value in world.headers().items() if key.lower() != header}
    response = send(world, command(world), headers=headers)
    assert response.status_code in {400, 403, 422}
    assert project(world) == before and world.journals() == journals


def test_outbox_failure_rolls_back_suspension_and_receipt(world):
    # Fault setup completes before the product attempts the transaction.
    with world.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.suspend_reject_outbox() RETURNS trigger LANGUAGE plpgsql AS "
            "'BEGIN RAISE EXCEPTION ''synthetic outbox fault''; END'"
        )
        db.execute(
            "CREATE TRIGGER suspend_reject_outbox BEFORE INSERT ON aep.access_outbox "
            "FOR EACH ROW EXECUTE FUNCTION aep.suspend_reject_outbox()"
        )
    try:
        before, fences, journals = project(world), world.authority_fences(), world.journals()
        response = send(world, command(world))
        assert response.status_code in {500, 503}
        assert project(world) == before and world.authority_fences() == fences
        assert world.journals() == journals
        rows = world.database.observe(
            "SELECT receipt_id FROM aep.project_provisioning_receipts "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (world.protocol.tenant, world.project),
        )
        assert rows == [(world.receipt["receipt_id"],)]
    finally:
        with world.database.connect() as db:
            db.execute("DROP TRIGGER suspend_reject_outbox ON aep.access_outbox")
            db.execute("DROP FUNCTION aep.suspend_reject_outbox()")


def test_revoked_manager_cannot_replay_or_poll(world):
    original = world.client
    second, _, _, assignment = world.seed_administrator()
    world.client = second
    value, headers = command(world), world.headers()
    first = send(world, value, headers=headers)
    receipt(first)
    # The product revokes the second manager before the separate retry trial.
    removed = original.post(
        world.base + "/access/role-assignments/" + assignment + "/revoke",
        json={"expected_revision": 1},
        headers=world.headers(original),
    )
    assert removed.status_code == 200
    before, journals = project(world), world.journals()
    denied = send(world, value, headers=headers)
    assert denied.status_code in {403, 404}
    polled = second.get(first.headers["location"])
    assert polled.status_code == 404
    assert project(world) == before and world.journals() == journals


def test_tenant_manager_without_project_grants_can_suspend_and_poll(world):
    second, user, group, assignment = world.seed_administrator()
    # Pre-trial governance-only actor. No project-content grant is inherited.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute("DELETE FROM aep.role_assignments WHERE assignment_id=%s", (assignment,))
        db.execute("UPDATE aep.groups SET application_project_id=NULL WHERE group_id=%s", (group,))
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'tenant-administrator',NULL,1)",
            (world.protocol.tenant, uuid.uuid4().hex, group),
        )
    world.client = second
    session = world.current()
    assert session["principal_id"] == user
    assert "tenant.projects.manage" in session["governance_permissions"]
    assert not session["project_permissions"]["permissions"]
    response = send(world, command(world))
    result = receipt(response)
    polled = second.get(response.headers["location"])
    assert polled.status_code == 200 and polled.json() == result


def test_project_view_does_not_grant_lifecycle_and_receipts_stay_scoped(world):
    second, _, _, assignment = world.seed_administrator()
    # Pre-trial read/content actor has project.view, not lifecycle management.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.role_assignments SET role_id='user' WHERE assignment_id=%s", (assignment,)
        )
    world.client = second
    permissions = world.current()["project_permissions"]["permissions"]
    assert "project.view" in permissions and "project.lifecycle.manage" not in permissions
    before, journals = project(world), world.journals()
    denied = send(world, command(world))
    assert denied.status_code == 403
    assert project(world) == before and world.journals() == journals
    polled = second.get(world.base + "/provisioning/" + world.receipt["receipt_id"])
    assert polled.status_code == 200
    for base in (
        world.base.replace(world.project, "another-project"),
        world.base.replace(world.protocol.tenant, "another-tenant"),
    ):
        foreign = second.get(base + "/provisioning/" + world.receipt["receipt_id"])
        assert foreign.status_code == 404


@pytest.mark.parametrize("expire", [False, True])
def test_suspension_lock_wait_responsiveness_and_session_expiry(world, expire):
    value, headers = command(world), world.headers()
    before, fences, journals = project(world), world.authority_fences(), world.journals()
    # An expiry fixture is installed before the trial. Actual wall-clock expiry
    # occurs while the product waits; no harness writer performs suspension.
    if expire:
        with world.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            db.execute(
                "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '3 seconds' "
                "WHERE tenant_id=%s AND principal_id=%s",
                (world.protocol.tenant, world.protocol.person),
            )
    with (
        httpx.Client(
            base_url=world.protocol.origin,
            verify=world.protocol.context,
            trust_env=False,
            timeout=5,
        ) as anonymous,
        ThreadPoolExecutor(max_workers=2) as executor,
    ):
        with world.database.connect(runtime=True) as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            blocker.execute("SELECT set_config('aep.project_id',%s,true)", (world.project,))
            blocker.execute(
                "SELECT record FROM aep.access_projects WHERE tenant_id=%s "
                "AND application_project_id=%s FOR UPDATE",
                (world.protocol.tenant, world.project),
            ).fetchone()
            pending = executor.submit(send, world, value, headers=headers)
            try:
                deadline = time.monotonic() + 5
                while not world.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline, "Suspension did not reach project lock"
                    time.sleep(0.01)
                probe = executor.submit(anonymous.get, "/v1/session")
                completed, _ = wait([probe], timeout=2)
                assert not pending.done()
                if expire:
                    while not world.database.observe(
                        "SELECT bool_and(expires_at<=clock_timestamp()) FROM aep.sessions "
                        "WHERE tenant_id=%s AND principal_id=%s",
                        (world.protocol.tenant, world.protocol.person),
                    )[0][0]:
                        assert time.monotonic() < deadline
                        time.sleep(0.01)
            finally:
                blocker.rollback()
        response = pending.result(timeout=5)
        assert completed and probe.result(timeout=5).status_code == 401
    if expire:
        assert response.status_code == 401
        assert project(world) == before and world.authority_fences() == fences
        assert world.journals() == journals
        rows = world.database.observe(
            "SELECT receipt_id FROM aep.project_provisioning_receipts "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (world.protocol.tenant, world.project),
        )
        assert rows == [(world.receipt["receipt_id"],)]
    else:
        receipt(response)
        assert project(world)["status"] == "suspended"
