"""Authenticated permission checks across the M66 to M71 receipt boundary."""

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from tests.fixtures.grant_predecessor import advance_to_current
from tests.integration import test_task_permissions_oracle as oracle
from tests.integration.backend.test_credential_connections import wait_for_blocker
from tests.integration.backend.test_resource_control_migration import original_database

pytestmark = pytest.mark.local_network


@pytest.fixture
def world():
    # The existing fixture supplies all actor and approval prerequisites.
    # Provisioning and execution are outside this receipt trial.
    database = original_database(maximum=66)
    try:
        with oracle.fixture.World(database) as trial:
            yield trial
    finally:
        database.close()


def retained(world):
    return (
        world.outputs(),
        world.database.observe(
            "SELECT record FROM aep.workflow_bindings WHERE tenant_id=%s AND workflow_binding_id=%s",
            (world.tenant, world.context["workflow_binding_id"]),
        ),
        world.database.observe(
            "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s",
            (world.tenant,),
        ),
    )


@pytest.mark.parametrize("purpose", oracle.fixture.PURPOSES)
def test_retained_approval_still_requires_current_authority(world, purpose):
    key = uuid.uuid4().hex
    original = world.request("approver", purpose, key=key)
    receipt = oracle.command_proof(world, original, "approver", purpose)
    before = retained(world)
    advance_to_current(world.database, 66)
    replay = world.request("approver", purpose, key=key)
    assert replay.status_code == 202 and replay.json() == receipt
    for name in ("location", "idempotency-key-expires-at"):
        assert replay.headers[name] == original.headers[name]
    location = replay.headers["location"]
    client = world.actors["approver"][1]
    polled = client.get(location)
    assert polled.status_code == 200 and polled.json() == receipt
    for actor in ("other", "full"):
        assert world.actors[actor][1].get(location).status_code == 404
    assert retained(world) == before
    # A new trial starts with source permission explicitly withdrawn.
    world.set_authority("approver", source_entitled=False)
    denied = world.request("approver", purpose, key=key)
    assert denied.status_code in (403, 404)
    assert {"location", "idempotency-key-expires-at"}.isdisjoint(denied.headers)
    assert client.get(location).status_code == 404
    assert retained(world) == before


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_authority_expires_during_receipt_wait(world, decision):
    actor = "approver"
    key = uuid.uuid4().hex
    purpose = "task_authorization"
    challenge = next(x for x in world.review["approval_challenges"] if x["purpose"] == purpose)
    target = f"/v1/approvals/{challenge['approval_id']}/{decision}"
    scope = (world.tenant, world.actors[actor][0], decision + "_proposal", target, key)
    original = world.request(actor, purpose, decision, key=key)
    receipt = oracle.command_proof(world, original, actor, purpose, decision)
    advance_to_current(world.database, 66)
    before = retained(world)
    expiry = world.database.observe("SELECT clock_timestamp()+interval '2 seconds'")[0][0]
    world.set_authority(actor, expires_at=expiry.isoformat())
    active = world.request(actor, purpose, decision, key=key)
    assert active.status_code == 202 and active.json() == receipt
    with ThreadPoolExecutor(max_workers=1) as pool:
        with world.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = pool.submit(world.request, actor, purpose, decision, key=key)
            try:
                wait_for_blocker(world.database, blocker.info.backend_pid)
                deadline = time.monotonic() + 5
                while not world.database.observe("SELECT clock_timestamp()>=%s", (expiry,))[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.02)
                assert not pending.done()
            finally:
                blocker.rollback()
        response = pending.result(timeout=5)
    assert response.status_code == 404
    assert {"location", "idempotency-key-expires-at"}.isdisjoint(response.headers)
    assert retained(world) == before


def test_current_review_and_receipt_refusal_preserve_command_stream(world):
    advance_to_current(world.database, 66)
    route = oracle.path(world)
    full = world.actors["full"][1].get(route)
    limited = world.actors["approver"][1].get(route)
    assert full.status_code == limited.status_code == 200
    assert full.json() == world.review
    assert limited.json() == {
        "view": "approval_only",
        "review_id": world.review["review_id"],
        "version": world.review["version"],
        "approval_challenges": world.review["approval_challenges"],
    }
    assert world.actors["outsider"][1].get(route).status_code == 404
    oracle.assert_empty(world)
    before = retained(world)
    for challenge in world.review["approval_challenges"]:
        purpose = challenge["purpose"]
        body = {
            "decision": "approve",
            "proposal_digest": challenge["proposal_digest"],
            "expected_version": challenge["expected_version"],
        }
        for change, status in (
            ({"purpose": purpose}, 422),
            ({"expected_version": True}, 422),
            ({"expected_version": body["expected_version"] + 1}, 409),
            ({"proposal_digest": "f" * 64}, 409),
        ):
            rejected = world.request("approver", purpose, body={**body, **change})
            assert rejected.status_code == status
            assert "location" not in rejected.headers
            assert retained(world) == before
        response = world.request("approver", purpose)
        assert response.status_code == 503
        assert response.json()["code"] == "dependency_unavailable"
        assert "location" not in response.headers
        oracle.assert_empty(world)
        assert retained(world) == before
