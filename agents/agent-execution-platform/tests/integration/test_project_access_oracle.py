"""TEN-02 independent API and durable SQL oracles; local runtime proof only.

No fixture mutation is a substitute for a transition under test. Fault injection
and synthetic second-principal grants are declared before their trial; observation
then uses authenticated HTTP and the separate read-only database role.
"""

from __future__ import annotations

import importlib.util
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

pytestmark = pytest.mark.local_network
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/project_access.py"
spec = importlib.util.spec_from_file_location("aep_project_access_fixture", FIXTURE)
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


def checked(response, schema, *, status=200):
    assert response.status_code == status
    value = response.json()
    fixture.checks.source_validate(schema, value)
    return value


def group(world, *, name="Synthetic group"):
    return checked(
        world.client.post(
            world.base + "/access/groups", json={"name": name}, headers=world.headers()
        ),
        "AccessGroup",
    )


def project_only_actor(world):
    second, _, _, _ = world.seed_administrator()
    world.client = second
    assert world.current()["governance_permissions"] == []
    assert "project.access.manage" in world.current()["project_permissions"]["permissions"]


def no_committed_authority_events(world, before):
    after = world.journals()
    for name, rows in before.items():
        assert all(dict(after[name]).get(key) == value for key, value in rows)
    new_audit = {
        key: value
        for key, value in after["access_audit"]
        if key not in dict(before["access_audit"])
    }
    assert all(value["outcome"] in {"failed", "denied"} for value in new_audit.values())
    assert after["access_denials"] == before["access_denials"]
    assert all(
        key in new_audit
        for key, _ in after["access_outbox"]
        if key not in dict(before["access_outbox"])
    )


def test_project_access_bootstrap_atomic_and_retry_never_reseeds(world):
    key = uuid.uuid4().hex
    journals = world.journals()
    first, receipt = fixture.checks.create_project(world.protocol, world.session, key=key)
    project = receipt["application_project_id"]
    created_journals = world.journals()
    events = [
        record
        for event, record in created_journals["access_audit"]
        if event not in dict(journals["access_audit"])
    ]
    project_events = [event for event in events if event["resource_id"] == project]
    assert project_events
    for event in project_events:
        fixture.checks.source_validate("AccessAuditEvent", event)
        assert event["outcome"] == "succeeded"
        assert event["event_id"] in dict(created_journals["access_outbox"])
    rows = world.database.observe(
        "SELECT g.group_id,m.user_id,a.assignment_id,a.role_id FROM aep.groups g "
        "JOIN aep.group_memberships m USING (tenant_id,group_id) "
        "JOIN aep.role_assignments a USING (tenant_id,group_id) "
        "WHERE g.tenant_id=%s AND g.application_project_id=%s ORDER BY a.role_id",
        (world.protocol.tenant, project),
    )
    assert len(rows) == 2 and {r[3] for r in rows} == {"project-administrator", "user"}
    assert len({r[0] for r in rows}) == 1
    assert {r[1] for r in rows} == {world.protocol.person}
    assert {r[2] for r in rows} == set(receipt["bootstrap_assignment_ids"])
    selected = world.client.get("/v1/session", params={"application_project_id": project})
    assert selected.status_code == 200
    assignment = next(r[2] for r in rows if r[3] == "user")
    revoked = world.client.post(
        f"/v1/tenants/{world.protocol.tenant}/projects/{project}/access/role-assignments/{assignment}/revoke",
        json={"expected_revision": 1},
        headers=world.protocol.headers(selected.json()),
    )
    checked(revoked, "AccessMutationReceipt")
    before = fixture.checks.mutation_snapshot(world.protocol)
    journals_before_replay = world.journals()
    repeated = world.client.post(
        f"/v1/tenants/{world.protocol.tenant}/projects",
        json={"display_name": "Pending foundation"},
        headers=world.protocol.headers(world.current(project=False), key),
    )
    assert repeated.status_code == first.status_code and repeated.json() == receipt
    assert fixture.checks.mutation_snapshot(world.protocol) == before
    assert world.journals() == journals_before_replay
    assert (
        world.database.observe(
            "SELECT assignment_id FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id=%s",
            (world.protocol.tenant, assignment),
        )
        == []
    )


def test_project_access_bootstrap_rollback_on_second_grant(database):
    with fixture.World(database) as world:
        # Declared pre-trial database fault: the second, User bootstrap grant
        # cannot commit. This trigger never performs the product transition.
        with database.connect() as connection:
            connection.execute(
                "CREATE FUNCTION aep.ten02_reject_user() RETURNS trigger LANGUAGE plpgsql AS "
                "'BEGIN IF NEW.role_id = ''user'' THEN RAISE EXCEPTION ''synthetic fault''; "
                "END IF; RETURN NEW; END'"
            )
            connection.execute(
                "CREATE TRIGGER ten02_reject_user BEFORE INSERT ON aep.role_assignments "
                "FOR EACH ROW EXECUTE FUNCTION aep.ten02_reject_user()"
            )
        try:
            before = fixture.checks.mutation_snapshot(world.protocol)
            journals, fences = world.journals(), world.authority_fences()
            response = world.client.post(
                f"/v1/tenants/{world.protocol.tenant}/projects",
                json={"display_name": "Atomic fault trial"},
                headers=world.headers(project=False),
            )
            assert response.status_code in {500, 503}
            assert fixture.checks.mutation_snapshot(world.protocol) == before
            no_committed_authority_events(world, journals)
            assert world.authority_fences() == fences
        finally:
            with database.connect() as connection:
                connection.execute("DROP TRIGGER ten02_reject_user ON aep.role_assignments")
                connection.execute("DROP FUNCTION aep.ten02_reject_user()")


def test_project_access_owned_group_mutations_and_revision_replay(world):
    created = group(world)
    path = world.base + "/access/groups/" + created["group_id"]
    key = uuid.uuid4().hex
    body = {"name": "Changed group", "expected_revision": created["revision"]}
    changed = checked(
        world.client.post(path, json=body, headers=world.headers(key=key)), "AccessGroup"
    )
    assert changed["revision"] > created["revision"]
    assert changed["owner_scope"] == {"kind": "project", "application_project_id": world.project}
    assert world.database.observe(
        "SELECT name,revision FROM aep.groups WHERE tenant_id=%s AND group_id=%s",
        (world.protocol.tenant, created["group_id"]),
    ) == [("Changed group", changed["revision"])]
    before = world.authorization_snapshot()
    replay = world.client.post(path, json=body, headers=world.headers(key=key))
    assert replay.status_code == 200 and replay.json() == changed
    assert world.authorization_snapshot() == before
    conflict = world.client.post(
        path, json={**body, "name": "Conflicting bytes"}, headers=world.headers(key=key)
    )
    assert conflict.status_code == 409 and world.authorization_snapshot() == before
    stale = world.client.post(
        path, json={**body, "name": "Stale revision"}, headers=world.headers()
    )
    assert stale.status_code == 409 and world.authorization_snapshot() == before


@pytest.mark.parametrize("operation", ["membership", "assignment", "group"])
def test_project_access_concurrent_last_administrator_removals(world, operation):
    second, person, second_group, second_assignment = world.seed_administrator()
    first_group, first_revision = world.owned_group()
    first_assignment = world.database.observe(
        "SELECT assignment_id FROM aep.role_assignments WHERE tenant_id=%s "
        "AND group_id=%s AND role_id='project-administrator'",
        (world.protocol.tenant, first_group),
    )[0][0]
    actors = [
        (world.client, world.protocol.person, first_group, first_assignment, first_revision),
        (second, person, second_group, second_assignment, 1),
    ]
    assert len(world.usable_administrators()) == 2
    # Freeze two legitimate concurrent commands before either effect starts.
    commands = []
    for client, user, gid, aid, revision in actors:
        if operation == "membership":
            path = world.base + f"/access/groups/{gid}/members"
            body = {"user_id": user, "member": False, "expected_revision": revision}
        elif operation == "assignment":
            path = world.base + f"/access/role-assignments/{aid}/revoke"
            body = {"expected_revision": 1}
        else:
            path = world.base + f"/access/groups/{gid}/delete"
            body = {"expected_revision": revision}
        commands.append((client, path, body, world.headers(client)))
    barrier = Barrier(2, timeout=10)

    def remove(command):
        client, path, body, headers = command
        barrier.wait()
        return client.post(path, json=body, headers=headers)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(remove, commands))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert len(world.usable_administrators()) >= 1


def test_project_access_current_authorization_precedes_committed_retry(world):
    second, _, _, _ = world.seed_administrator()
    key = uuid.uuid4().hex
    body = {"name": "Before revocation"}
    original = checked(
        world.client.post(world.base + "/access/groups", json=body, headers=world.headers(key=key)),
        "AccessGroup",
    )
    gid, _ = world.owned_group()
    assignment = world.database.observe(
        "SELECT assignment_id,revision FROM aep.role_assignments WHERE tenant_id=%s "
        "AND group_id=%s AND role_id='project-administrator'",
        (world.protocol.tenant, gid),
    )[0]
    checked(
        second.post(
            world.base + f"/access/role-assignments/{assignment[0]}/revoke",
            json={"expected_revision": assignment[1]},
            headers=world.headers(second),
        ),
        "AccessMutationReceipt",
    )
    before = world.authorization_snapshot()
    denied = world.client.post(
        world.base + "/access/groups", json=body, headers=world.headers(key=key)
    )
    assert denied.status_code == 403
    assert world.authorization_snapshot() == before
    assert original["group_id"] in {row[0] for row in before["groups"]}


def test_project_access_suspended_principal_is_not_a_usable_last_admin(world):
    _, person, _, _ = world.seed_administrator()
    # Declared pre-trial disabled-principal fixture. Suspension API qualification
    # belongs to its separate owner; only the usable-admin predicate is exercised.
    with world.database.connect() as connection:
        connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        connection.execute(
            "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
            (world.protocol.tenant, person),
        )
        connection.execute(
            "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s",
            (world.protocol.tenant,),
        )
    gid, revision = world.owned_group()
    assert world.usable_administrators() == [(world.protocol.person,)]
    before = world.authorization_snapshot()
    denied = world.client.post(
        world.base + f"/access/groups/{gid}/delete",
        json={"expected_revision": revision},
        headers=world.headers(),
    )
    assert denied.status_code == 409 and world.authorization_snapshot() == before
    assert world.usable_administrators() == [(world.protocol.person,)]


def test_project_access_owner_and_role_scopes_are_independent(world):
    _, other_receipt = fixture.checks.create_project(world.protocol, world.current(project=False))
    other = other_receipt["application_project_id"]
    other_base = f"/v1/tenants/{world.protocol.tenant}/projects/{other}"
    other_session = world.client.get("/v1/session", params={"application_project_id": other})
    assert other_session.status_code == 200
    foreign = checked(
        world.client.post(
            other_base + "/access/groups",
            json={"name": "Other project group"},
            headers=world.protocol.headers(other_session.json()),
        ),
        "AccessGroup",
    )
    project_only_actor(world)
    own = group(world)
    tenant_group = world.database.observe(
        "SELECT group_id,revision FROM aep.groups WHERE tenant_id=%s "
        "AND application_project_id IS NULL ORDER BY group_id",
        (world.protocol.tenant,),
    )[0]
    roles = checked(world.client.get(world.base + "/access/roles"), "AccessRolePage")
    assert roles["items"] and all(row["scope"] == "project" for row in roles["items"])
    valid = {
        "group_id": own["group_id"],
        "role_id": "user",
        "scope": {"kind": "project", "application_project_id": world.project},
    }
    assignment = checked(
        world.client.post(
            world.base + "/access/role-assignments", json=valid, headers=world.headers()
        ),
        "AccessRoleAssignment",
    )
    assert assignment["scope"] == valid["scope"]
    before = world.authorization_snapshot()
    for body in [
        {**valid, "group_id": foreign["group_id"]},
        {**valid, "group_id": tenant_group[0]},
        {**valid, "role_id": "tenant-administrator"},
        {**valid, "scope": {"kind": "project", "application_project_id": other}},
        {**valid, "scope": {"kind": "tenant", "application_project_id": None}},
    ]:
        denied = world.client.post(
            world.base + "/access/role-assignments", json=body, headers=world.headers()
        )
        assert denied.status_code in {400, 403, 404, 409, 422}
        assert world.authorization_snapshot() == before
    for gid, revision in [
        (foreign["group_id"], foreign["revision"]),
        tenant_group,
        ("unknown-synthetic-group", 1),
    ]:
        denied = world.client.post(
            world.base + f"/access/groups/{gid}",
            json={"name": "Unauthorized mutation", "expected_revision": revision},
            headers=world.headers(),
        )
        assert denied.status_code == 404
        assert world.authorization_snapshot() == before
    forbidden = world.client.post(
        world.base + "/access/roles/user", json={"name": "Altered"}, headers=world.headers()
    )
    assert forbidden.status_code in {404, 405}
    assert checked(world.client.get(world.base + "/access/roles"), "AccessRolePage") == roles


def test_project_access_pending_candidate_projection_and_assignment(world, database):
    project_only_actor(world)
    pending, person = world.login_pending(name="Eligible synthetic teammate")
    _, disabled = world.login_pending(name="Eligible disabled teammate")
    with fixture.World(database) as foreign_world:
        _, foreign = foreign_world.login_pending(name="Eligible foreign teammate")
        # Fixture directory population finishes before the projection/API trial.
        with database.connect() as connection:
            connection.execute(
                "SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,)
            )
            connection.execute(
                "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
                (world.protocol.tenant, disabled),
            )
        pending_view = world.current(pending, project=False)
        assert (
            pending_view["project_permissions"] is None
            and pending_view["governance_permissions"] == []
        )
        denied = pending.get(world.base)
        assert denied.status_code in {403, 404}
        denied = pending.get(world.base + "/access/member-candidates", params={"query": "Eligible"})
        assert denied.status_code in {403, 404}
        page = checked(
            world.client.get(
                world.base + "/access/member-candidates", params={"query": "Eligible", "limit": 20}
            ),
            "ProjectMemberCandidatePage",
        )
        assert 1 <= len(page["items"]) <= 20
        assert all(set(row) == {"user_id", "display_name"} for row in page["items"])
        ids = {row["user_id"] for row in page["items"]}
        assert person in ids and disabled not in ids and foreign not in ids
        for params in [
            {},
            {"query": "ab"},
            {"query": "x" * 121},
            {"query": "Eligible", "limit": 21},
        ]:
            response = world.client.get(world.base + "/access/member-candidates", params=params)
            assert response.status_code == 422
        created = group(world, name="Teammates")
        before = world.authorization_snapshot()
        for ineligible in (disabled, foreign):
            response = world.client.post(
                world.base + f"/access/groups/{created['group_id']}/members",
                json={"user_id": ineligible, "member": True, "expected_revision": 0},
                headers=world.headers(),
            )
            assert response.status_code in {403, 404, 409, 422}
            assert world.authorization_snapshot() == before
        checked(
            world.client.post(
                world.base + "/access/role-assignments",
                json={
                    "group_id": created["group_id"],
                    "role_id": "user",
                    "scope": {"kind": "project", "application_project_id": world.project},
                },
                headers=world.headers(),
            ),
            "AccessRoleAssignment",
        )
        receipt = checked(
            world.client.post(
                world.base + f"/access/groups/{created['group_id']}/members",
                json={"user_id": person, "member": True, "expected_revision": 0},
                headers=world.headers(),
            ),
            "AccessMutationReceipt",
        )
        assert receipt["revision"] >= 1
        assert world.database.observe(
            "SELECT user_id FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s",
            (world.protocol.tenant, created["group_id"]),
        ) == [(person,)]
        view = world.current(pending)
        assert view["access_state"] == "active"
        assert "project.view" in view["project_permissions"]["permissions"]
        members = checked(
            world.client.get(world.base + f"/access/groups/{created['group_id']}/members"),
            "AccessMembershipPage",
        )
        assert {row["user_id"] for row in members["items"]} == {person}


def test_project_access_strict_commands_and_required_authority(world):
    created = group(world)
    path = world.base + "/access/groups/" + created["group_id"]
    before = world.authorization_snapshot()
    for body in [
        {"name": "Invalid revision", "expected_revision": True},
        {"name": "Invalid revision", "expected_revision": "1"},
        {"name": "Invalid revision", "expected_revision": -1},
        {"name": "Unknown field", "expected_revision": created["revision"], "tenant_id": "foreign"},
    ]:
        denied = world.client.post(path, json=body, headers=world.headers())
        assert denied.status_code == 422
        assert world.authorization_snapshot() == before
    for body in [
        {"user_id": world.protocol.person, "member": "false", "expected_revision": 0},
        {"user_id": world.protocol.person, "member": 1, "expected_revision": 0},
        {"user_id": world.protocol.person, "member": True, "expected_revision": True},
    ]:
        denied = world.client.post(path + "/members", json=body, headers=world.headers())
        assert denied.status_code == 422
        assert world.authorization_snapshot() == before
    headers = world.headers()
    headers.pop("X-CSRF-Token", None)
    denied = world.client.post(
        path, json={"name": "No csrf", "expected_revision": created["revision"]}, headers=headers
    )
    assert denied.status_code == 403 and world.authorization_snapshot() == before


def test_project_access_candidate_search_is_actually_bounded(world):
    project_only_actor(world)
    people = set()
    for number in range(23):
        _, person = world.login_pending(name=f"Bounded teammate {number:02d}")
        people.add(person)
    page = checked(
        world.client.get(
            world.base + "/access/member-candidates", params={"query": "Bounded", "limit": 20}
        ),
        "ProjectMemberCandidatePage",
    )
    assert len(page["items"]) == 20
    assert len({row["user_id"] for row in page["items"]}) == 20
    assert {row["user_id"] for row in page["items"]} <= people
    assert all(set(row) == {"user_id", "display_name"} for row in page["items"])
    smaller = checked(
        world.client.get(
            world.base + "/access/member-candidates", params={"query": "Bounded", "limit": 3}
        ),
        "ProjectMemberCandidatePage",
    )
    assert len(smaller["items"]) == 3


def test_project_access_suspended_metadata_and_admin_do_not_grant_content(world):
    project_only_actor(world)
    actor = world.current()["principal_id"]
    # Pre-trial suspended project fixture. Lifecycle-controller activation is
    # outside TEN-02; no claim is made that SQL setup proves the suspension API.
    with world.database.connect() as connection:
        connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        connection.execute(
            "SELECT set_config('aep.application_project_id',%s,true)", (world.project,)
        )
        connection.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}','\"suspended\"') "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (world.protocol.tenant, world.project),
        )
    metadata = checked(world.client.get(world.base), "AccessProject")
    assert metadata["status"] == "suspended"
    assert "project.access.manage" in world.current()["project_permissions"]["permissions"]
    created = group(world, name="Suspended metadata administration")
    assert created["owner_scope"]["application_project_id"] == world.project
    for suffix in ["/model-connections", "/cases", "/runs", "/workspaces"]:
        denied = world.client.get(world.base + suffix)
        assert denied.status_code in {403, 404}
    before = world.authorization_snapshot()
    actor_headers = world.headers()
    with world.database.connect() as connection:
        connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        connection.execute(
            "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
            (world.protocol.tenant, actor),
        )
    denied = world.client.post(
        world.base + "/access/groups",
        json={"name": "Revoked administrator"},
        headers=actor_headers,
    )
    assert denied.status_code in {401, 403}
    assert world.authorization_snapshot() == before


def test_project_access_durable_atomic_audit_outbox_and_revocation(world):
    before = world.journals()
    fences = world.authority_fences()
    created = group(world, name="Journaled mutation")
    after = world.journals()
    events = [
        record
        for event, record in after["access_audit"]
        if event not in dict(before["access_audit"])
    ]
    matching = [event for event in events if event["resource_id"] == created["group_id"]]
    assert matching
    event = matching[0]
    fixture.checks.source_validate("AccessAuditEvent", event)
    assert event["tenant_id"] == world.protocol.tenant
    assert event["actor_id"] == world.protocol.person
    assert event["resource_id"] == created["group_id"] and event["outcome"] == "succeeded"
    assert event["revision"] == created["revision"]
    current = world.authority_fences()
    assert current[0] > fences[0] and current[1] > fences[1]
    outbox = dict(after["access_outbox"])[event["event_id"]]
    assert outbox["event_id"] == event["event_id"]
    assert outbox["authorization_revision"] == current[1]
    assert outbox["application_project_id"] == world.project
    gid, _ = world.owned_group()
    assignment, revision = world.database.observe(
        "SELECT assignment_id,revision FROM aep.role_assignments WHERE tenant_id=%s "
        "AND group_id=%s AND role_id='user'",
        (world.protocol.tenant, gid),
    )[0]
    key = uuid.uuid4().hex
    body = {"expected_revision": revision}
    revoke_path = world.base + f"/access/role-assignments/{assignment}/revoke"
    removed = checked(
        world.client.post(
            revoke_path,
            json=body,
            headers=world.headers(key=key),
        ),
        "AccessMutationReceipt",
    )
    final = world.journals()
    denials = [
        record
        for event, record in final["access_denials"]
        if event not in dict(after["access_denials"])
    ]
    matching_denials = [denial for denial in denials if denial["resource_id"] == assignment]
    assert matching_denials
    denial = matching_denials[0]
    assert denial["authorization_revision"] == removed["authorization_revision"]
    assert denial["event_id"] in dict(final["access_audit"])
    assert denial["event_id"] in dict(final["access_outbox"])
    assert "chat.use" not in world.current()["project_permissions"]["permissions"]
    assert (
        world.client.post(
            revoke_path,
            json=body,
            headers=world.headers(key=key),
        ).json()
        == removed
    )
    assert world.journals() == final


def test_project_access_outbox_failure_rolls_back_authorization(world):
    # Before the API trial, deny the durable outbox write. A successful grant
    # without its audit/outbox transaction would violate the frozen contract.
    with world.database.connect() as connection:
        connection.execute(
            "CREATE FUNCTION aep.ten02_reject_outbox() RETURNS trigger LANGUAGE plpgsql AS "
            "'BEGIN RAISE EXCEPTION ''synthetic outbox fault''; END'"
        )
        connection.execute(
            "CREATE TRIGGER ten02_reject_outbox BEFORE INSERT ON aep.access_outbox "
            "FOR EACH ROW EXECUTE FUNCTION aep.ten02_reject_outbox()"
        )
    try:
        before, journals, fences = (
            world.authorization_snapshot(),
            world.journals(),
            world.authority_fences(),
        )
        response = world.client.post(
            world.base + "/access/groups", json={"name": "Must roll back"}, headers=world.headers()
        )
        assert response.status_code in {500, 503}
        assert world.authorization_snapshot() == before
        no_committed_authority_events(world, journals)
        assert world.authority_fences() == fences
    finally:
        with world.database.connect() as connection:
            connection.execute("DROP TRIGGER ten02_reject_outbox ON aep.access_outbox")
            connection.execute("DROP FUNCTION aep.ten02_reject_outbox()")


def test_project_access_journals_have_real_tenant_isolation(world):
    group(world, name="Journal isolation")
    tables = ("access_audit", "access_outbox", "access_denials")
    policies = world.database.observe(
        "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class "
        "WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s)",
        (list(tables),),
    )
    assert {name: (rls, forced) for name, rls, forced in policies} == {
        name: (True, True) for name in tables
    }
    with world.database.connect(runtime=True) as connection:
        role = connection.execute(
            "SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user"
        ).fetchone()
        assert role == (False, False)
        for tenant in (world.protocol.tenant, "synthetic-foreign-tenant"):
            connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
            connection.execute(
                "SELECT set_config('aep.application_project_id',%s,true)", (world.project,)
            )
            for name in tables:
                # Closed source-owned table set; never user-controlled SQL.
                rows = connection.execute(
                    "SELECT event_id FROM aep." + name + " WHERE tenant_id=%s",
                    (world.protocol.tenant,),
                ).fetchall()
                if tenant != world.protocol.tenant:
                    assert rows == []
                elif name != "access_denials":
                    assert rows
