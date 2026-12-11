"""Custom-role authority transitions through native HTTPS and PostgreSQL."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from tests.integration import test_tenant_group_membership as membership
from tests.integration import test_tenant_role_assignments as assignments

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world
checked = membership.checked


def base(world):
    return f"/v1/tenants/{world.protocol.tenant}/access/roles"


def create(world, *, permissions=None, scope="project", headers=None):
    return world.client.post(
        base(world),
        json={
            "name": "Case readers",
            "scope": scope,
            "permissions": ["case.read"] if permissions is None else permissions,
        },
        headers=headers or world.headers(project=False),
    )


def update(world, role, *, permissions=None, scope=None, headers=None):
    return world.client.post(
        base(world) + "/" + role["role_id"],
        json={
            "name": "Current readers",
            "scope": scope or role["scope"],
            "permissions": role["permissions"] if permissions is None else permissions,
            "expected_revision": role["revision"],
        },
        headers=headers or world.headers(project=False),
    )


def delete(world, role, *, headers=None):
    return world.client.post(
        base(world) + "/" + role["role_id"] + "/delete",
        json={"expected_revision": role["revision"]},
        headers=headers or world.headers(project=False),
    )


def snapshot(world):
    return membership.snapshot(world) | {
        "roles": world.database.observe(
            "SELECT role_id,scope,revision,deleted,record FROM aep.custom_access_roles "
            "WHERE tenant_id=%s ORDER BY role_id",
            (world.protocol.tenant,),
        )
    }


def test_create_update_delete_tombstone_and_historical_replay(world):
    key = uuid.uuid4().hex
    headers = world.headers(project=False, key=key)
    role = checked(create(world, headers=headers), "AccessRole")
    after = snapshot(world)
    assert checked(create(world, headers=headers), "AccessRole") == role
    assert snapshot(world) == after
    assert role["tenant_id"] == world.protocol.tenant and role["kind"] == "custom"
    page = world.client.get(base(world))
    assert role in checked(page, "AccessRolePage")["items"]
    role2 = checked(update(world, role, permissions=["project.repositories.read"]), "AccessRole")
    assert role2["revision"] == 2
    assert update(world, role).status_code == 409
    deletion_headers = world.headers(project=False)
    receipt = checked(delete(world, role2, headers=deletion_headers))
    assert receipt["resource_id"] == role["role_id"] and receipt["revision"] == 3
    after = snapshot(world)
    assert checked(delete(world, role2, headers=deletion_headers)) == receipt
    assert checked(create(world, headers=headers), "AccessRole") == role
    assert snapshot(world) == after
    assert delete(world, role2).status_code == update(world, role2).status_code == 404
    assert role["role_id"] not in {
        r["role_id"] for r in checked(world.client.get(base(world)), "AccessRolePage")["items"]
    }
    assert after["roles"][0][3] is True


@pytest.mark.parametrize("project_owned", [False, True])
def test_assigned_edits_reconcile_once_preserve_suspension_and_remove_visibility(
    world, project_owned
):
    client, user = world.login_pending()
    _, suspended = world.login_pending()
    group = membership.seed_group(
        world, users=[user, suspended], project=world.project if project_owned else None
    )
    group2 = membership.seed_group(
        world, users=[user], project=world.project if project_owned else None
    )
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.principals SET access_state=CASE WHEN principal_id=%s THEN 'suspended' "
            "ELSE 'awaiting_assignment' END WHERE principal_id=ANY(%s)",
            (suspended, [user, suspended]),
        )
    role = checked(create(world), "AccessRole")
    assigned = []
    for current_group in (group, group2):
        response = (
            world.client.post(
                world.base + "/access/role-assignments",
                json={
                    "group_id": current_group,
                    "role_id": role["role_id"],
                    "scope": {"kind": "project", "application_project_id": world.project},
                },
                headers=world.headers(),
            )
            if project_owned
            else assignments.grant(world, current_group, role["role_id"], world.project)
        )
        assigned.append(checked(response, "AccessRoleAssignment"))
    current = world.current(client)
    assert "case.read" in current["project_permissions"]["permissions"]
    assert (
        checked(client.get(f"/v1/tenants/{world.protocol.tenant}/projects"), "AccessProjectPage")[
            "items"
        ]
        == []
    )
    assert client.get(world.base).status_code == 403
    assert delete(world, role).status_code == 409
    assert update(world, role, scope="tenant", permissions=["tenant.audit.read"]).status_code == 409
    before = snapshot(world)
    role2 = checked(update(world, role, permissions=[]), "AccessRole")
    after = snapshot(world)
    old_users = {p: (s, r) for p, s, r in before["principal"]}
    new_users = {p: (s, r) for p, s, r in after["principal"]}
    assert new_users[user] == ("awaiting_assignment", old_users[user][1] + 1)
    assert new_users[suspended] == ("suspended", old_users[suspended][1] + 1)
    old_project, new_project = (
        dict(before["projects"])[world.project],
        dict(after["projects"])[world.project],
    )
    assert new_project == old_project | {
        "authorization_revision": old_project["authorization_revision"] + 1
    }
    assert world.current(client, project=False)["access_state"] == "awaiting_assignment"
    assert (
        client.get("/v1/session", params={"application_project_id": world.project}).status_code
        == 404
    )
    previous_events = {row[0]["event_id"] for row in before["tenant_access_audit"]}
    events = [
        row[0] for row in after["tenant_access_audit"] if row[0]["event_id"] not in previous_events
    ]
    assert len(events) == 1
    event = events[0]
    assert event["group_id"] is None and event["user_id"] is None
    assert event["metadata"]["removed_permissions"] == ["case.read"]
    assert role2["permissions"] == []


@pytest.mark.parametrize(
    "scope,permissions",
    [
        ("tenant", ["tenant.access.manage"]),
        ("project", ["project.access.manage"]),
        ("project", ["tenant.audit.read"]),
        ("tenant", ["case.read"]),
        ("project", ["platform.tenants.manage"]),
        ("project", ["case.read", "case.read"]),
    ],
)
def test_permission_ceiling_is_effect_free(world, scope, permissions):
    before = snapshot(world)
    assert create(world, scope=scope, permissions=permissions).status_code == 422
    assert snapshot(world) == before


def test_empty_roles_do_not_activate_or_create_visibility(world):
    client, user = world.login_pending()
    group = membership.seed_group(world)
    role = checked(create(world, permissions=[]), "AccessRole")
    checked(assignments.grant(world, group, role["role_id"], world.project), "AccessRoleAssignment")
    checked(membership.command(world, group, user))
    assert world.current(client, project=False)["access_state"] == "awaiting_assignment"
    assert (
        client.get("/v1/session", params={"application_project_id": world.project}).status_code
        == 404
    )


def test_builtin_edit_denied_and_unassigned_scope_change_allowed(world):
    before = snapshot(world)
    assert delete(world, {"role_id": "auditor", "revision": 1}).status_code == 403
    assert snapshot(world) == before
    role = checked(create(world), "AccessRole")
    changed = checked(
        update(world, role, scope="tenant", permissions=["tenant.audit.read"]), "AccessRole"
    )
    assert changed["scope"] == "tenant"


def test_competing_same_revision_only_one_commit(world):
    role = checked(create(world), "AccessRole")
    headers = [world.headers(project=False), world.headers(project=False)]
    barrier = Barrier(2)

    def contender(index):
        barrier.wait(timeout=10)
        return update(
            world, role, permissions=["project.view"] if index else [], headers=headers[index]
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(contender, range(2))) == [200, 409]
    assert snapshot(world)["roles"][0][2] == 2


def test_project_view_is_an_explicit_custom_permission(world):
    client, user = world.login_pending()
    group = membership.seed_group(world, users=[user])
    role = checked(create(world, permissions=["project.view"]), "AccessRole")
    checked(assignments.grant(world, group, role["role_id"], world.project), "AccessRoleAssignment")
    assert (
        checked(client.get(world.base), "AccessProject")["application_project_id"] == world.project
    )
    assert [
        r["application_project_id"]
        for r in checked(
            client.get(f"/v1/tenants/{world.protocol.tenant}/projects"), "AccessProjectPage"
        )["items"]
    ] == [world.project]
    assert client.get(world.base + "/access/roles").status_code == 403


def test_current_authority_required_for_receipt_replay(world):
    headers = world.headers(project=False)
    checked(create(world, headers=headers), "AccessRole")
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id='tenant-administrator'",
            (world.protocol.tenant,),
        )
    before = snapshot(world)
    assert create(world, headers=headers).status_code == 403
    assert snapshot(world) == before


def test_expiry_after_admission_rolls_back_role_and_journals(world):
    import json
    import time
    from datetime import UTC, datetime

    headers = world.headers(project=False)
    scope = (
        world.protocol.tenant,
        world.protocol.person,
        "create_accessrole",
        base(world),
        headers["Idempotency-Key"],
    )
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        expiry = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' "
            "WHERE tenant_id=%s RETURNING expires_at",
            (world.protocol.tenant,),
        ).fetchone()[0]
    before = snapshot(world)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with world.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = pool.submit(create, world, headers=headers)
            limit = time.monotonic() + 5
            while not world.database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                (blocker.info.backend_pid,),
            )[0][0]:
                assert time.monotonic() < limit
                time.sleep(0.01)
            while datetime.now(UTC) <= expiry:
                time.sleep(0.01)
        assert pending.result(timeout=5).status_code == 401
    assert snapshot(world) == before


def test_audit_failure_rolls_back_role_grants_fences_and_receipt(world):
    client, user = world.login_pending()
    group = membership.seed_group(world, users=[user])
    role = checked(create(world), "AccessRole")
    checked(assignments.grant(world, group, role["role_id"], world.project), "AccessRoleAssignment")
    with world.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.fixture_role_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
            "IF NEW.record->>'operation'='update_accessrole' THEN RAISE EXCEPTION 'Declared role journal fault'; END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER fixture_role_fault BEFORE INSERT ON aep.tenant_access_outbox FOR EACH ROW EXECUTE FUNCTION aep.fixture_role_fault()"
        )
    try:
        before = snapshot(world)
        assert update(world, role, permissions=[]).status_code == 500
        assert snapshot(world) == before
        assert "case.read" in world.current(client)["project_permissions"]["permissions"]
    finally:
        with world.database.connect() as db:
            db.execute("DROP TRIGGER fixture_role_fault ON aep.tenant_access_outbox")
            db.execute("DROP FUNCTION aep.fixture_role_fault()")


@pytest.mark.parametrize("between_phases", [False, True])
def test_case_audience_uses_current_custom_reader_authority(world, monkeypatch, between_phases):
    from tests.integration.backend import test_case_audiences as publisher

    from ai_support.access import audiences

    client, user = world.login_pending()
    group = checked(
        world.client.post(
            world.base + "/access/groups", json={"name": "Custom readers"}, headers=world.headers()
        ),
        "AccessGroup",
    )["group_id"]
    checked(
        world.client.post(
            world.base + "/access/groups/" + group + "/members",
            json={"user_id": user, "member": True, "expected_revision": 0},
            headers=world.headers(),
        )
    )
    role = checked(create(world), "AccessRole")
    checked(
        world.client.post(
            world.base + "/access/role-assignments",
            json={
                "group_id": group,
                "role_id": role["role_id"],
                "scope": {"kind": "project", "application_project_id": world.project},
            },
            headers=world.headers(),
        ),
        "AccessRoleAssignment",
    )
    first = publisher.publish(world, output_audience_id=group)
    assert [member["principal_id"] for member in first["members"]] == [user]
    if between_phases:
        original = audiences._recovery
        calls = 0

        def change_after_capture(path):
            nonlocal calls
            calls += 1
            if calls == 2:
                checked(update(world, role, permissions=["project.view"]), "AccessRole")
            return original(path)

        monkeypatch.setattr(audiences, "_recovery", change_after_capture)
    else:
        checked(update(world, role, permissions=["project.view"]), "AccessRole")
    before = publisher.stored(world)
    with pytest.raises(audiences.AudiencePublicationError):
        publisher.publish(world, expected=1, output_audience_id=group)
    assert publisher.stored(world) == before
    assert world.current(client)["access_state"] == "active"
    assert "case.read" not in world.current(client)["project_permissions"]["permissions"]


@pytest.mark.parametrize("changing_scope", [False, True])
def test_assignment_and_definition_transition_share_tenant_guard(world, changing_scope):
    role = checked(create(world), "AccessRole")
    group = membership.seed_group(world)
    headers = [world.headers(project=False), world.headers(project=False)]
    barrier = Barrier(2)

    def act(index):
        barrier.wait(timeout=5)
        if index:
            return assignments.grant(
                world, group, role["role_id"], world.project, headers=headers[index]
            ).status_code
        return (
            update(world, role, scope="tenant", permissions=[], headers=headers[index])
            if changing_scope
            else delete(world, role, headers=headers[index])
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(act, range(2)))
    assert statuses in ([409, 200], [200, 403])
    rows = snapshot(world)["assignments"]
    bound = [row for row in rows if row[2] == role["role_id"]]
    assert bool(bound) == (statuses[1] == 200)


@pytest.mark.parametrize(
    "header", ["origin", "x-csrf-token", "idempotency-key", "x-aep-contract-identity"]
)
def test_custom_commands_require_normal_mutation_custody(world, header):
    headers = {k: v for k, v in world.headers(project=False).items() if k.lower() != header}
    before = snapshot(world)
    assert create(world, headers=headers).status_code in {400, 403, 422}
    assert snapshot(world) == before


def test_foreign_role_is_neither_editable_assignable_nor_discoverable(world):
    with membership.fixture.World(world.database) as foreign:
        membership.seed_group(
            foreign, users=[foreign.protocol.person], roles=[("tenant-administrator", None)]
        )
        role = checked(create(foreign), "AccessRole")
        group = membership.seed_group(world)
        before = snapshot(world), snapshot(foreign)
        assert update(world, role).status_code == delete(world, role).status_code == 404
        assert assignments.grant(world, group, role["role_id"], world.project).status_code == 403
        assert role["role_id"] not in {
            r["role_id"] for r in checked(world.client.get(base(world)), "AccessRolePage")["items"]
        }
        assert (snapshot(world), snapshot(foreign)) == before


def test_lost_https_reply_replays_original_committed_result(world):
    import socket
    import time
    from urllib.parse import urlsplit

    headers = world.headers(project=False)
    request = world.client.build_request(
        "POST",
        base(world),
        json={"name": "Case readers", "scope": "project", "permissions": ["case.read"]},
        headers=headers,
    )
    origin = urlsplit(world.protocol.origin)
    # Declared transport loss: send the ordinary request, close without reading a reply.
    with (
        socket.create_connection((origin.hostname, origin.port), timeout=5) as raw,
        world.protocol.context.wrap_socket(raw, server_hostname=origin.hostname) as transport,
    ):
        wire = (
            b"POST "
            + request.url.raw_path
            + b" HTTP/1.1\r\n"
            + b"\r\n".join(k + b": " + v for k, v in request.headers.raw)
            + b"\r\n\r\n"
            + request.content
        )
        transport.sendall(wire)
    deadline = time.monotonic() + 5
    while True:
        stored = world.database.observe(
            "SELECT response FROM aep.idempotency_requests WHERE tenant_id=%s AND principal_id=%s AND operation='create_accessrole' AND retry_key=%s",
            (world.protocol.tenant, world.protocol.person, headers["Idempotency-Key"]),
        )
        if stored:
            break
        assert time.monotonic() < deadline
        time.sleep(0.01)
    before = snapshot(world)
    assert checked(create(world, headers=headers), "AccessRole") == stored[0][0]
    assert snapshot(world) == before
