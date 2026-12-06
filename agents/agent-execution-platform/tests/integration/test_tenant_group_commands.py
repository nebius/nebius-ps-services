"""Real HTTPS/PG catalog commands; prerequisite grants precede each trial."""

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from urllib.parse import quote

import httpx
import pytest
from psycopg import sql
from tests.integration import test_tenant_group_membership as membership

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world


def base(world):
    return f"/v1/tenants/{world.protocol.tenant}/access/groups"


@pytest.mark.parametrize("operation", ["create", "rename"])
def test_tenant_catalog_command_returns_exact_group(world, operation):
    group = membership.seed_group(world) if operation == "rename" else None
    url = base(world) + ("/" + group if group else "")
    body = {"name": "  Literal 😀 group  "}
    if group:
        body["expected_revision"] = 1
    before = membership.snapshot(world)
    headers = world.headers(project=False)
    response = world.client.post(url, json=body, headers=headers)
    value = membership.checked(response, "AccessGroup")
    assert value == {
        "tenant_id": world.protocol.tenant,
        "group_id": group or value["group_id"],
        "name": body["name"],
        "owner_scope": {"kind": "tenant", "application_project_id": None},
        "revision": 2 if group else 1,
    }
    assert response.headers["location"] == base(world) + "/" + value["group_id"]
    after = membership.snapshot(world)
    assert after["tenant"] == [(before["tenant"][0][0] + 1,)]
    for key in (
        "principal",
        "projects",
        "memberships",
        "assignments",
        "tenant_access_denials",
        "tenant_access_membership_revisions",
    ):
        assert after[key] == before[key]
    assert len(after["tenant_access_audit"]) == len(before["tenant_access_audit"]) + 1
    assert len(after["tenant_access_outbox"]) == len(before["tenant_access_outbox"]) + 1
    assert world.client.post(url, json=body, headers=headers).json() == value
    assert membership.snapshot(world) == after
    audit = after["tenant_access_audit"][-1][0]
    # Exactly one catalog event; no claim of affected principal/project authority.
    event, metadata = audit["record"], audit["metadata"]
    membership.fixture.checks.source_validate("AccessAuditEvent", event)
    assert event["operation"] == ("update_accessgroup" if group else "create_accessgroup")
    assert event["resource_id"] == value["group_id"] and event["revision"] == value["revision"]
    assert event["changed_permissions"] == [] and audit["user_id"] is None
    assert metadata == {
        "scope": {"kind": "tenant"},
        "group_id": value["group_id"],
        "affected_user_id": None,
        "previous_tenant_authorization_revision": before["tenant"][0][0],
        "tenant_authorization_revision": after["tenant"][0][0],
        "authority_scope": "tenant_catalog",
    }
    assert after["tenant_access_outbox"][-1][0]["record"] == event | metadata
    assert value in world.client.get(base(world)).json()["items"]


def test_literal_bounded_names_duplicates_and_invalid_bodies_have_no_effect(world):
    values = []
    for name in (" ", "😀" * 512, "Duplicate", "Duplicate"):
        value = membership.checked(
            world.client.post(
                base(world), json={"name": name}, headers=world.headers(project=False)
            ),
            "AccessGroup",
        )
        assert value["name"] == name
        values.append(value)
    assert values[-1]["group_id"] != values[-2]["group_id"]
    group = values[-1]["group_id"]
    for command in (
        {},
        {"name": ""},
        {"name": "a" * 513},
        {"name": "a\x00b"},
        {"name": "\ud800"},
        {"name": "valid", "extra": True},
    ):
        before = membership.snapshot(world)
        # ASCII JSON preserves the invalid scalar for the actual strict reader.
        response = world.client.post(
            base(world),
            content=json.dumps(command),
            headers=world.headers(project=False) | {"content-type": "application/json"},
        )
        assert response.status_code == (400 if command.get("name") == "\ud800" else 422)
        assert membership.snapshot(world) == before
    for revision in (True, "1", 1.0, -1, 9007199254740991, 9007199254740992):
        before = membership.snapshot(world)
        response = world.client.post(
            base(world) + "/" + group,
            json={"name": "Changed", "expected_revision": revision},
            headers=world.headers(project=False),
        )
        assert response.status_code == (400 if revision == 9007199254740992 else 422)
        assert membership.snapshot(world) == before


def test_catalog_replay_conflict_current_ownership_and_historical_result(world):
    headers = world.headers(project=False)
    first = membership.checked(
        world.client.post(base(world), json={"name": "Original"}, headers=headers), "AccessGroup"
    )
    path = base(world) + "/" + first["group_id"]
    rename_headers = world.headers(project=False)
    body = {"name": "Renamed", "expected_revision": 1}
    renamed = membership.checked(
        world.client.post(path, json=body, headers=rename_headers), "AccessGroup"
    )
    before = membership.snapshot(world)
    assert (
        world.client.post(base(world), json={"name": "Original"}, headers=headers).json() == first
    )
    assert world.client.post(path, json=body, headers=rename_headers).json() == renamed
    assert (
        world.client.post(base(world), json={"name": "Conflicting"}, headers=headers).status_code
        == 409
    )
    assert (
        world.client.post(
            path, json=body | {"name": "Conflicting"}, headers=rename_headers
        ).status_code
        == 409
    )
    assert (
        world.client.post(path, json=body, headers=world.headers(project=False)).status_code == 409
    )
    assert membership.snapshot(world) == before
    # Declared ownership change before a separate retry trial, never evidence for an API.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.groups SET application_project_id=%s WHERE tenant_id=%s AND group_id=%s",
            (world.project, world.protocol.tenant, first["group_id"]),
        )
    before = membership.snapshot(world)
    assert world.client.post(path, json=body, headers=rename_headers).status_code == 404
    assert membership.snapshot(world) == before


@pytest.mark.parametrize("operation", ["create", "rename"])
def test_catalog_commands_require_tenant_permission_origin_csrf_and_identity(world, operation):
    project_only, _, _, _ = world.seed_administrator()
    group = membership.seed_group(world)
    path = base(world) + ("/" + group if operation == "rename" else "")
    body = {"name": "Denied"} | ({"expected_revision": 1} if operation == "rename" else {})
    headers = world.headers(project=False)
    before = membership.snapshot(world)
    assert (
        project_only.post(
            path, json=body, headers=world.headers(project_only, project=False)
        ).status_code
        == 403
    )
    assert (
        world.client.post(
            path.replace(world.protocol.tenant, world.protocol.other_tenant),
            json=body,
            headers=headers,
        ).status_code
        == 404
    )
    for field in ("Origin", "X-CSRF-Token"):
        response = world.client.post(path, json=body, headers=headers | {field: "invalid"})
        assert response.status_code == 403
    response = world.client.post(
        path, json=body, headers=headers | {"X-AEP-Contract-Identity": "0" * 64}
    )
    assert response.status_code == 409
    with httpx.Client(
        base_url=world.protocol.origin, verify=world.protocol.context, trust_env=False
    ) as anonymous:
        assert anonymous.post(path, json=body, headers=headers).status_code == 401
    assert world.client.post(path + "?unknown=x", json=body, headers=headers).status_code == 400
    assert membership.snapshot(world) == before
    if operation == "rename":
        assert (
            world.client.post(
                base(world) + "/" + world.owned_group()[0], json=body, headers=headers
            ).status_code
            == 404
        )


@pytest.mark.parametrize("operation", ["create", "rename"])
def test_concurrent_catalog_commands_admit_exactly_once(world, operation):
    group = membership.seed_group(world)
    path = base(world) + ("/" + group if operation == "rename" else "")
    first_headers = world.headers(project=False)
    second_headers = world.headers(project=False) if operation == "rename" else first_headers
    body = {"name": "Concurrent"} | ({"expected_revision": 1} if operation == "rename" else {})
    before = membership.snapshot(world)
    barrier = Barrier(2)

    def send(headers):
        barrier.wait(timeout=5)
        return world.client.post(path, json=body, headers=headers)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(send, headers) for headers in (first_headers, second_headers)]
        replies = [future.result(timeout=10) for future in futures]
    assert sorted(reply.status_code for reply in replies) == (
        [200, 409] if operation == "rename" else [200, 200]
    )
    if operation == "create":
        assert replies[0].json() == replies[1].json()
    after = membership.snapshot(world)
    assert after["tenant"] == [(before["tenant"][0][0] + 1,)]
    assert len(after["tenant_access_audit"]) == len(before["tenant_access_audit"]) + 1
    assert after["principal"] == before["principal"] and after["projects"] == before["projects"]


@pytest.mark.parametrize(
    "table", ["tenant_access_audit", "tenant_access_outbox", "idempotency_requests"]
)
@pytest.mark.parametrize("operation", ["create", "rename"])
def test_catalog_journal_and_receipt_failures_roll_back_every_effect(world, table, operation):
    group = membership.seed_group(world)
    path = base(world) + ("/" + group if operation == "rename" else "")
    body = {"name": "Rollback"} | ({"expected_revision": 1} if operation == "rename" else {})
    headers = world.headers(project=False)
    with world.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.catalog_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared fixture fault'; END $$"
        )
        db.execute(
            sql.SQL(
                "CREATE TRIGGER catalog_fault BEFORE INSERT ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.catalog_fault()"
            ).format(sql.Identifier(table))
        )
    try:
        before = membership.snapshot(world)
        assert world.client.post(path, json=body, headers=headers).status_code in {500, 503}
        assert membership.snapshot(world) == before
    finally:
        with world.database.connect() as db:
            db.execute(
                sql.SQL("DROP TRIGGER catalog_fault ON aep.{}").format(sql.Identifier(table))
            )
            db.execute("DROP FUNCTION aep.catalog_fault()")


@pytest.mark.parametrize("operation", ["create", "rename"])
def test_waiting_catalog_command_uses_current_authority(world, operation):
    group = membership.seed_group(world)
    path = base(world) + ("/" + group if operation == "rename" else "")
    body = {"name": "Blocked"} | ({"expected_revision": 1} if operation == "rename" else {})
    headers = world.headers(project=False)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with world.database.connect() as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            blocker.execute(
                "SELECT 1 FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (world.protocol.tenant,)
            )
            pending = executor.submit(world.client.post, path, json=body, headers=headers)
            deadline = time.monotonic() + 5
            while not world.database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                (blocker.info.backend_pid,),
            )[0][0]:
                assert time.monotonic() < deadline
                time.sleep(0.01)
            blocker.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id='tenant-administrator'",
                (world.protocol.tenant,),
            )
        before = membership.snapshot(world)
        assert pending.result(timeout=5).status_code == 403
    assert membership.snapshot(world) == before


@pytest.mark.parametrize("revoke", ["permission", "logout", "expiry"])
def test_catalog_replay_cannot_bypass_current_authority(world, revoke):
    headers = world.headers(project=False)
    body = {"name": "Before revocation"}
    membership.checked(world.client.post(base(world), json=body, headers=headers), "AccessGroup")
    stale = world.stack.enter_context(
        httpx.Client(
            base_url=world.protocol.origin,
            verify=world.protocol.context,
            cookies=world.client.cookies,
            trust_env=False,
        )
    )
    if revoke == "logout":
        assert (
            world.client.post("/auth/logout", headers=world.headers(project=False)).status_code
            == 303
        )
    else:
        with world.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            if revoke == "permission":
                db.execute(
                    "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id='tenant-administrator'",
                    (world.protocol.tenant,),
                )
            else:
                db.execute(
                    "UPDATE aep.sessions SET expires_at=now()-interval '1 second' WHERE tenant_id=%s",
                    (world.protocol.tenant,),
                )
    before = membership.snapshot(world)
    assert stale.post(base(world), json=body, headers=headers).status_code == (
        403 if revoke == "permission" else 401
    )
    assert membership.snapshot(world) == before


@pytest.mark.parametrize("operation", ["catalog", "membership"])
def test_unicode_tenant_location_survives_committed_response_boundary(database, operation):
    fixture = membership.fixture
    protocol = fixture.foundation.ProtocolFixture(database)
    protocol.tenant = "租户-" + uuid.uuid4().hex
    with protocol:
        session = fixture.checks.authenticate(protocol)
        # Tenant administrator setup before the first catalog command; no project.
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'tenant-administrator',NULL,1)",
                (protocol.tenant, uuid.uuid4().hex, protocol.group),
            )
        group = "target-" + uuid.uuid4().hex
        if operation == "membership":
            with database.connect() as db:
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
                db.execute(
                    "INSERT INTO aep.groups VALUES (%s,%s,'Member target',NULL,1)",
                    (protocol.tenant, group),
                )
        path = f"/v1/tenants/{quote(protocol.tenant, safe='')}/access/groups"
        if operation == "membership":
            path += "/" + group + "/members"
        body = (
            {"name": "Unicode tenant command"}
            if operation == "catalog"
            else {"user_id": protocol.person, "member": True, "expected_revision": 0}
        )
        response = protocol.client.post(path, json=body, headers=protocol.headers(session))
        observed = (
            database.observe(
                "SELECT count(*) FROM aep.groups WHERE tenant_id=%s AND name=%s",
                (protocol.tenant, "Unicode tenant command"),
            )[0][0]
            if operation == "catalog"
            else database.observe(
                "SELECT count(*) FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s",
                (protocol.tenant, group),
            )[0][0]
        )
        assert (response.status_code, observed) == (200, 1)
        value = membership.checked(
            response, "AccessGroup" if operation == "catalog" else "AccessMutationReceipt"
        )
        assert response.headers["location"] == (
            path + "/" + value["group_id"] if operation == "catalog" else path
        )


def test_rename_final_safe_revision_and_rejected_successor(world):
    group = membership.seed_group(world)
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.groups SET revision=9007199254740990 WHERE tenant_id=%s AND group_id=%s",
            (world.protocol.tenant, group),
        )
    path = base(world) + "/" + group
    body = {"name": "Final safe revision", "expected_revision": 9007199254740990}
    value = membership.checked(
        world.client.post(path, json=body, headers=world.headers(project=False)), "AccessGroup"
    )
    assert value["revision"] == 9007199254740991
    before = membership.snapshot(world)
    response = world.client.post(
        path,
        json=body | {"expected_revision": 9007199254740991},
        headers=world.headers(project=False),
    )
    assert response.status_code == 422
    assert membership.snapshot(world) == before


def test_expiry_during_idempotency_wait_rolls_back_catalog_effects(world):
    headers = world.headers(project=False)
    target = base(world)
    scope = (
        world.protocol.tenant,
        world.protocol.person,
        "create_accessgroup",
        target,
        headers["Idempotency-Key"],
    )
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        deadline = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' WHERE tenant_id=%s RETURNING expires_at",
            (world.protocol.tenant,),
        ).fetchone()[0]
    before = membership.snapshot(world)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with world.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = executor.submit(
                world.client.post, target, json={"name": "Expired during wait"}, headers=headers
            )
            limit = time.monotonic() + 5
            while not world.database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                (blocker.info.backend_pid,),
            )[0][0]:
                assert time.monotonic() < limit
                time.sleep(0.01)
            while datetime.now(UTC) <= deadline:
                time.sleep(0.01)
        assert pending.result(timeout=5).status_code == 401
    assert membership.snapshot(world) == before
