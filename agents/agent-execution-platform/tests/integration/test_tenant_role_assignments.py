"""Tenant role commands through actual HTTPS and independent PostgreSQL reads."""

import uuid

import pytest
from tests.integration import test_tenant_group_membership as membership

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world


def base(world):
    return f"/v1/tenants/{world.protocol.tenant}/access/role-assignments"


@pytest.mark.parametrize("operation", ["create", "revoke"])
def test_tenant_role_command_returns_assignment_identity(world, operation):
    group = membership.seed_group(world)
    body = {
        "group_id": group,
        "role_id": "auditor",
        "scope": {"kind": "tenant", "application_project_id": None},
    }
    assignment = uuid.uuid4().hex
    url = base(world)
    if operation == "revoke":
        with world.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'auditor',NULL,1)",
                (world.protocol.tenant, assignment, group),
            )
        body = {"expected_revision": 1}
        url += "/" + assignment + "/revoke"
    response = world.client.post(url, json=body, headers=world.headers(project=False))
    result = membership.checked(
        response, "AccessRoleAssignment" if operation == "create" else "AccessMutationReceipt"
    )
    assert result["revision"] == (1 if operation == "create" else 2)
    if operation == "create":
        assignment = result["assignment_id"]
        assert result == {
            "tenant_id": world.protocol.tenant,
            "assignment_id": assignment,
            "revision": 1,
            **body,
        }
    else:
        assert result["resource_id"] == assignment
    assert response.headers["location"] == base(world) + "/" + assignment


def grant(world, group, role="auditor", project=None, *, headers=None):
    return world.client.post(
        base(world),
        json={
            "group_id": group,
            "role_id": role,
            "scope": {
                "kind": "tenant" if project is None else "project",
                "application_project_id": project,
            },
        },
        headers=headers or world.headers(project=False),
    )


def revoke(world, assignment, revision=1, *, headers=None):
    return world.client.post(
        base(world) + "/" + assignment + "/revoke",
        json={"expected_revision": revision},
        headers=headers or world.headers(project=False),
    )


@pytest.mark.parametrize("project_scope", [False, True])
def test_grant_and_revoke_fence_only_exact_scope_and_preserve_suspension(world, project_scope):
    _, pending = world.login_pending()
    _, suspended = world.login_pending()
    group = membership.seed_group(world, users=[pending, suspended])
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.principals SET access_state=CASE WHEN principal_id=%s THEN 'suspended' ELSE 'awaiting_assignment' END WHERE tenant_id=%s AND principal_id=ANY(%s)",
            (suspended, world.protocol.tenant, [pending, suspended]),
        )
    role, project = ("project-viewer", world.project) if project_scope else ("auditor", None)
    before = membership.snapshot(world)
    assigned = membership.checked(grant(world, group, role, project), "AccessRoleAssignment")
    after = membership.snapshot(world)
    old_users = {p: (state, rev) for p, state, rev in before["principal"]}
    new_users = {p: (state, rev) for p, state, rev in after["principal"]}
    assert new_users[pending] == ("active", old_users[pending][1] + 1)
    assert new_users[suspended] == ("suspended", old_users[suspended][1] + 1)
    assert new_users[world.protocol.person] == old_users[world.protocol.person]
    assert after["tenant"] == [(before["tenant"][0][0] + 1,)]
    old_projects = dict(before["projects"])
    new_projects = dict(after["projects"])
    for key in old_projects:
        expected = old_projects[key] | (
            {"authorization_revision": old_projects[key]["authorization_revision"] + 1}
            if key == project
            else {}
        )
        assert new_projects[key] == expected
    event = after["tenant_access_audit"][-1][0]
    assert event["user_id"] is None and event["record"]["resource_id"] == assigned["assignment_id"]
    assert event["metadata"] == {
        "scope": {"kind": "tenant"},
        "group_id": group,
        "affected_user_id": None,
        "previous_tenant_authorization_revision": before["tenant"][0][0],
        "tenant_authorization_revision": after["tenant"][0][0],
        "authority_scope": "tenant_role_assignment",
        "assignment_id": assigned["assignment_id"],
        "role_id": role,
        "assignment_scope": assigned["scope"],
        "previous_project_authorization_revision": old_projects[project]["authorization_revision"]
        if project
        else None,
        "project_authorization_revision": new_projects[project]["authorization_revision"]
        if project
        else None,
    }
    assert after["tenant_access_denials"] == before["tenant_access_denials"]
    denied = membership.checked(revoke(world, assigned["assignment_id"]), "AccessMutationReceipt")
    final = membership.snapshot(world)
    assert denied["authorization_revision"] == final["tenant"][0][0]
    assert membership.user_state(world, pending) == (
        "awaiting_assignment",
        old_users[pending][1] + 2,
    )
    assert membership.user_state(world, suspended) == ("suspended", old_users[suspended][1] + 2)
    denial = final["tenant_access_denials"][-1][0]
    assert (
        denial["user_id"] is None and denial["record"]["resource_id"] == assigned["assignment_id"]
    )
    assert denial["record"]["operation"] == "revoke_tenant_role_assignment"
    delivered = next(
        r[0] for r in final["tenant_access_outbox"] if r[0]["event_id"] == denial["event_id"]
    )
    assert denial["record"] == delivered["record"]
    assert final["memberships"] == before["memberships"] and final["groups"] == before["groups"]


@pytest.mark.parametrize("project_scope", [False, True])
def test_duplicate_and_exact_replays_never_touch_regrant(world, project_scope):
    group = membership.seed_group(world)
    role, project = ("project-viewer", world.project) if project_scope else ("auditor", None)
    create_headers = world.headers(project=False)
    first = membership.checked(
        grant(world, group, role, project, headers=create_headers), "AccessRoleAssignment"
    )
    after = membership.snapshot(world)
    assert grant(world, group, role, project).status_code == 409
    assert grant(world, group, role, project, headers=create_headers).json() == first
    assert membership.snapshot(world) == after
    remove_headers = world.headers(project=False)
    removed = membership.checked(
        revoke(world, first["assignment_id"], headers=remove_headers), "AccessMutationReceipt"
    )
    replacement = membership.checked(grant(world, group, role, project), "AccessRoleAssignment")
    assert replacement["assignment_id"] != first["assignment_id"] and replacement["revision"] == 1
    after = membership.snapshot(world)
    assert revoke(world, first["assignment_id"], headers=remove_headers).json() == removed
    assert grant(world, group, role, project, headers=create_headers).json() == first
    assert revoke(world, first["assignment_id"]).status_code == 404
    assert revoke(world, first["assignment_id"], 0, headers=remove_headers).status_code == 409
    assert membership.snapshot(world) == after


def test_named_catalog_pagination_is_scoped_read_only_and_epoch_bound(world):
    for _ in range(4):
        group = membership.seed_group(world)
        membership.checked(grant(world, group), "AccessRoleAssignment")
    before = membership.snapshot(world)
    first = membership.checked(
        world.client.get(base(world), params={"limit": 2}), "AccessRoleAssignmentPage"
    )
    assert len(first["items"]) == 2 and first["next_cursor"]
    items = list(first["items"])
    cursor = first["next_cursor"]
    while cursor:
        page = membership.checked(
            world.client.get(base(world), params={"limit": 2, "cursor": cursor}),
            "AccessRoleAssignmentPage",
        )
        items.extend(page["items"])
        cursor = page["next_cursor"]
    expected = {
        a[0]
        for a in before["assignments"]
        if any(g[0] == a[1] and g[2] is None for g in before["groups"])
    }
    assert {x["assignment_id"] for x in items} == expected and len(items) == len(expected)
    role_path = base(world).replace("role-assignments", "roles")
    roles = membership.checked(world.client.get(role_path), "AccessRolePage")["items"]
    assert len(roles) == 17 and all(
        r["kind"] == "builtin" and r["tenant_id"] is None for r in roles
    )
    assert {"tenant", "project"} == {r["scope"] for r in roles}
    assert world.client.get(role_path, params={"cursor": first["next_cursor"]}).status_code == 400
    for query in ({"limit": 0}, {"limit": 101}, {"unknown": "x"}):
        assert world.client.get(base(world), params=query).status_code in {400, 422}
    assert membership.snapshot(world) == before
    membership.checked(grant(world, membership.seed_group(world)), "AccessRoleAssignment")
    assert world.client.get(base(world), params={"cursor": first["next_cursor"]}).status_code == 400


def test_closed_grant_scope_identity_and_role_checks_have_no_effect(world):
    group = membership.seed_group(world)
    original = {
        "group_id": group,
        "role_id": "auditor",
        "scope": {"kind": "tenant", "application_project_id": None},
    }
    cases = [
        (original | {"role_id": "missing"}, 403),
        (original | {"role_id": "platform-administrator"}, 403),
        (original | {"role_id": "project-viewer"}, 403),
        (original | {"scope": {"kind": "project", "application_project_id": world.project}}, 403),
        (
            original
            | {
                "role_id": "project-viewer",
                "scope": {"kind": "project", "application_project_id": "missing"},
            },
            404,
        ),
        (original | {"group_id": world.owned_group()[0]}, 404),
        (original | {"group_id": "a\x00b"}, 422),
        (original | {"role_id": "a\x00b"}, 422),
        (original | {"extra": True}, 422),
        (original | {"scope": {"kind": "tenant"}}, 422),
    ]
    foreign = membership.seed_group(world, tenant=world.protocol.other_tenant)
    cases.append((original | {"group_id": foreign}, 404))
    before = membership.snapshot(world)
    for body, status in cases:
        assert (
            world.client.post(
                base(world), json=body, headers=world.headers(project=False)
            ).status_code
            == status
        )
        assert membership.snapshot(world) == before


def test_revoke_strict_revision_and_stale_cas(world):
    assignment = membership.checked(
        grant(world, membership.seed_group(world)), "AccessRoleAssignment"
    )["assignment_id"]
    before = membership.snapshot(world)
    for value, status in [
        (True, 422),
        (1.0, 422),
        ("1", 422),
        (-1, 422),
        (0, 409),
        (2, 409),
        (9007199254740991, 422),
        (9007199254740992, 400),
    ]:
        assert revoke(world, assignment, value).status_code == status
        assert membership.snapshot(world) == before
    assert revoke(world, "bad%00identity").status_code == 422


@pytest.mark.parametrize("operation", ["grant", "revoke"])
def test_current_tenant_authority_headers_and_foreign_scope(world, operation):
    import httpx

    group = membership.seed_group(world)
    assignment = (
        membership.checked(grant(world, group), "AccessRoleAssignment")["assignment_id"]
        if operation == "revoke"
        else None
    )
    path = base(world) + ("/" + assignment + "/revoke" if assignment else "")
    body = (
        {"expected_revision": 1}
        if assignment
        else {
            "group_id": group,
            "role_id": "auditor",
            "scope": {"kind": "tenant", "application_project_id": None},
        }
    )
    project_only, *_ = world.seed_administrator()
    headers = world.headers(project=False)
    before = membership.snapshot(world)
    assert (
        project_only.post(
            path, json=body, headers=world.headers(project_only, project=False)
        ).status_code
        == 403
    )
    for field in ["Origin", "X-CSRF-Token"]:
        assert (
            world.client.post(path, json=body, headers=headers | {field: "invalid"}).status_code
            == 403
        )
    assert (
        world.client.post(
            path, json=body, headers=headers | {"X-AEP-Contract-Identity": "0" * 64}
        ).status_code
        == 409
    )
    assert (
        world.client.post(
            path.replace(world.protocol.tenant, world.protocol.other_tenant),
            json=body,
            headers=headers,
        ).status_code
        == 404
    )
    with httpx.Client(
        base_url=world.protocol.origin, verify=world.protocol.context, trust_env=False
    ) as anonymous:
        assert anonymous.post(path, json=body, headers=headers).status_code == 401
    assert membership.snapshot(world) == before


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_duplicate_grant_admits_once(world, same_key):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    group = membership.seed_group(world)
    headers = world.headers(project=False)
    other = headers if same_key else world.headers(project=False)
    before = membership.snapshot(world)
    barrier = Barrier(2)

    def send(h):
        barrier.wait(timeout=5)
        return grant(world, group, headers=h)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(send, h) for h in [headers, other]]
        replies = [f.result(timeout=10) for f in futures]
    assert sorted(r.status_code for r in replies) == ([200, 200] if same_key else [200, 409])
    after = membership.snapshot(world)
    assert after["tenant"] == [(before["tenant"][0][0] + 1,)]
    assert len(after["tenant_access_audit"]) == len(before["tenant_access_audit"]) + 1


@pytest.mark.parametrize("scope", ["tenant", "project"])
def test_concurrent_last_admin_revocations_keep_one_usable_assignment(world, scope):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    group = membership.seed_group(world, users=[world.protocol.person])
    project = world.project if scope == "project" else None
    role = scope + "-administrator"
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id=%s AND application_project_id IS NOT DISTINCT FROM %s",
            (world.protocol.tenant, role, project),
        )
        ids = [uuid.uuid4().hex, uuid.uuid4().hex]
        for identity in ids:
            g = (
                group
                if identity == ids[0]
                else membership.seed_group(world, users=[world.protocol.person])
            )
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
                (world.protocol.tenant, identity, g, role, project),
            )
    headers = [world.headers(project=False), world.headers(project=False)]
    barrier = Barrier(2)

    def send(identity, h):
        barrier.wait(timeout=5)
        return revoke(world, identity, headers=h)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(send, i, h) for i, h in zip(ids, headers, strict=True)]
        replies = [f.result(timeout=10) for f in futures]
    assert sorted(r.status_code for r in replies) == [200, 409]
    assert (
        len(
            world.database.observe(
                "SELECT assignment_id FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id=ANY(%s)",
                (world.protocol.tenant, ids),
            )
        )
        == 1
    )


@pytest.mark.parametrize(
    "table",
    [
        "tenant_access_audit",
        "tenant_access_outbox",
        "tenant_access_denials",
        "idempotency_requests",
    ],
)
def test_revoke_failure_rolls_back_assignment_principals_epochs_and_journals(world, table):
    from psycopg import sql

    group = membership.seed_group(world, users=[world.protocol.person])
    assignment = membership.checked(
        grant(world, group, "project-viewer", world.project), "AccessRoleAssignment"
    )["assignment_id"]
    headers = world.headers(project=False)
    with world.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.role_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared role fault'; END $$"
        )
        db.execute(
            sql.SQL(
                "CREATE TRIGGER role_fault BEFORE INSERT ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.role_fault()"
            ).format(sql.Identifier(table))
        )
    try:
        before = membership.snapshot(world)
        assert revoke(world, assignment, headers=headers).status_code in {500, 503}
        assert membership.snapshot(world) == before
    finally:
        with world.database.connect() as db:
            db.execute(sql.SQL("DROP TRIGGER role_fault ON aep.{}").format(sql.Identifier(table)))
            db.execute("DROP FUNCTION aep.role_fault()")


@pytest.mark.parametrize("kind", ["suspended", "provider_disabled"])
def test_ineligible_other_project_admin_cannot_permit_last_admin_revoke(world, kind):
    _, other = world.login_pending()
    other_group = membership.seed_group(
        world, users=[other], roles=[("project-administrator", world.project)]
    )
    group = membership.seed_group(
        world, users=[world.protocol.person], roles=[("project-administrator", world.project)]
    )
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id=%s AND group_id NOT IN (%s,%s)",
            (world.protocol.tenant, "project-administrator", group, other_group),
        )
    membership.disable_principal(
        world, other, "suspended" if kind == "suspended" else "inactive_provider"
    )
    assignment = world.database.observe(
        "SELECT assignment_id FROM aep.role_assignments WHERE tenant_id=%s AND group_id=%s",
        (world.protocol.tenant, group),
    )[0][0]
    before = membership.snapshot(world)
    assert revoke(world, assignment).status_code == 409
    assert membership.snapshot(world) == before


@pytest.mark.parametrize("revoke_existing", [False, True])
def test_permission_lost_while_waiting_prevents_assignment_command(world, revoke_existing):
    import time
    from concurrent.futures import ThreadPoolExecutor

    group = membership.seed_group(world)
    assignment = (
        membership.checked(grant(world, group), "AccessRoleAssignment")["assignment_id"]
        if revoke_existing
        else None
    )
    headers = world.headers(project=False)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with world.database.connect() as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            blocker.execute(
                "SELECT 1 FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (world.protocol.tenant,)
            )
            pending = (
                pool.submit(revoke, world, assignment, headers=headers)
                if assignment
                else pool.submit(grant, world, group, headers=headers)
            )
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
        assert pending.result(timeout=5).status_code == 403
    assert not world.database.observe(
        "SELECT 1 FROM aep.tenant_access_audit WHERE tenant_id=%s AND record->>'operation'=%s",
        (
            world.protocol.tenant,
            "revoke_tenant_role_assignment" if assignment else "create_tenant_role_assignment",
        ),
    )


def test_expiry_after_admission_wait_rolls_back_assignment(world):
    import json
    import time
    from concurrent.futures import ThreadPoolExecutor
    from datetime import UTC, datetime

    group = membership.seed_group(world)
    headers = world.headers(project=False)
    scope = (
        world.protocol.tenant,
        world.protocol.person,
        "create_tenant_role_assignment",
        base(world),
        headers["Idempotency-Key"],
    )
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        expiry = db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' WHERE tenant_id=%s RETURNING expires_at",
            (world.protocol.tenant,),
        ).fetchone()[0]
    before = membership.snapshot(world)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with world.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = pool.submit(grant, world, group, headers=headers)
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
    assert membership.snapshot(world) == before


def test_current_permission_required_for_exact_replay(world):
    group = membership.seed_group(world)
    headers = world.headers(project=False)
    membership.checked(grant(world, group, headers=headers), "AccessRoleAssignment")
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id='tenant-administrator'",
            (world.protocol.tenant,),
        )
    before = membership.snapshot(world)
    assert grant(world, group, headers=headers).status_code == 403
    assert membership.snapshot(world) == before


def test_unicode_tenant_and_assignment_have_exact_canonical_locations(database):
    from urllib.parse import quote

    fixture = membership.fixture
    protocol = fixture.foundation.ProtocolFixture(database)
    protocol.tenant = "租户!'()*-" + uuid.uuid4().hex
    with protocol:
        session = fixture.checks.authenticate(protocol)
        assignment = "授权!'()*?#%-" + uuid.uuid4().hex
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'tenant-administrator',NULL,1)",
                (protocol.tenant, uuid.uuid4().hex, protocol.group),
            )
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'auditor',NULL,1)",
                (protocol.tenant, assignment, protocol.group),
            )
        collection = f"/v1/tenants/{quote(protocol.tenant, safe='')}/access/role-assignments"
        listing = membership.checked(protocol.client.get(collection), "AccessRoleAssignmentPage")
        assert assignment in {a["assignment_id"] for a in listing["items"]}
        path = collection + "/" + quote(assignment, safe="")
        response = protocol.client.post(
            path + "/revoke", json={"expected_revision": 1}, headers=protocol.headers(session)
        )
        assert membership.checked(response, "AccessMutationReceipt")["resource_id"] == assignment
        assert response.headers["location"] == path
        response = protocol.client.post(
            collection,
            json={
                "group_id": protocol.group,
                "role_id": "auditor",
                "scope": {"kind": "tenant", "application_project_id": None},
            },
            headers=protocol.headers(session),
        )
        new = membership.checked(response, "AccessRoleAssignment")
        assert response.headers["location"] == collection + "/" + new["assignment_id"]


@pytest.mark.parametrize("operation", ["grant", "revoke"])
@pytest.mark.parametrize("malformed", ["alphabet", "duplicate"])
def test_exact_transport_key_contract_precedes_assignment_admission(world, operation, malformed):
    group = membership.seed_group(world)
    assignment = (
        membership.checked(grant(world, group), "AccessRoleAssignment")["assignment_id"]
        if operation == "revoke"
        else None
    )
    path = base(world) + ("/" + assignment + "/revoke" if assignment else "")
    body = (
        {"expected_revision": 1}
        if assignment
        else {
            "group_id": group,
            "role_id": "auditor",
            "scope": {"kind": "tenant", "application_project_id": None},
        }
    )
    headers = world.headers(project=False)
    if malformed == "alphabet":
        headers["Idempotency-Key"] = uuid.uuid4().hex + ".~"
    else:
        headers = [*headers.items(), ("Idempotency-Key", uuid.uuid4().hex)]
    before = membership.snapshot(world)
    response = world.client.post(path, json=body, headers=headers)
    status = response.status_code
    assert status == 400
    assert membership.snapshot(world) == before
