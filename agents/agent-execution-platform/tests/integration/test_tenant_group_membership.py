"""Real HTTP/PG tenant membership transitions; setup grants are not API proof."""

import importlib.util
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import httpx
import psycopg
import pytest
from psycopg import sql

pytestmark = pytest.mark.local_network
SOURCE = Path(__file__).resolve().parents[1] / "fixtures/project_access.py"
spec = importlib.util.spec_from_file_location("tenant_access_fixture", SOURCE)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
TABLES = (
    "tenant_access_audit",
    "tenant_access_outbox",
    "tenant_access_denials",
    "tenant_access_membership_revisions",
)


@pytest.fixture(scope="module")
def database():
    with fixture.foundation.DatabaseFixture() as value:
        yield value


def seed_group(world, *, users=(), roles=(), tenant=None, project=None):
    """Declared group/assignment prerequisites, before the tested transition."""
    tenant = world.protocol.tenant if tenant is None else tenant
    group = uuid.uuid4().hex
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
        db.execute(
            "INSERT INTO aep.groups VALUES (%s,%s,'Prerequisite group',%s,1)",
            (tenant, group, project),
        )
        for user in users:
            db.execute(
                "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)", (tenant, group, user)
            )
            db.execute(
                "UPDATE aep.principals SET access_state='active' WHERE tenant_id=%s AND principal_id=%s",
                (tenant, user),
            )
        for role, scope in roles:
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
                (tenant, uuid.uuid4().hex, group, role, scope),
            )
    return group


@pytest.fixture
def world(database):
    with fixture.World(database) as value:
        value.tenant_admin_group = seed_group(
            value,
            users=[value.protocol.person],
            roles=[("tenant-administrator", None)],
        )
        yield value


def path(world, group):
    return f"/v1/tenants/{world.protocol.tenant}/access/groups/{group}/members"


def command(world, group, user, member=True, revision=0, *, client=None, headers=None):
    client = world.client if client is None else client
    return client.post(
        path(world, group),
        json={"user_id": user, "member": member, "expected_revision": revision},
        headers=world.headers(client, project=False) if headers is None else headers,
    )


def checked(response, schema="AccessMutationReceipt", status=200):
    assert response.status_code == status, response.text
    value = response.json()
    fixture.checks.source_validate(schema, value)
    return value


def snapshot(world):
    tenant = world.protocol.tenant
    result = world.authorization_snapshot()
    result["principal"] = world.database.observe(
        "SELECT principal_id,access_state,authorization_revision FROM aep.principals WHERE tenant_id=%s ORDER BY principal_id",
        (tenant,),
    )
    result["tenant"] = world.database.observe(
        "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s", (tenant,)
    )
    result["projects"] = world.database.observe(
        "SELECT application_project_id,record FROM aep.access_projects WHERE tenant_id=%s ORDER BY application_project_id",
        (tenant,),
    )
    for name in (*TABLES, "idempotency_requests"):
        result[name] = world.database.observe(
            "SELECT to_jsonb(t) FROM aep."
            + name
            + " t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text",
            (tenant,),
        )
    return result


def user_state(world, user):
    return world.database.observe(
        "SELECT access_state,authorization_revision FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
        (world.protocol.tenant, user),
    )[0]


def test_add_list_remove_readd_replay_and_bounded_tenant_journal(world):
    client, user = world.login_pending()
    group = seed_group(world, roles=[("project-creator", None)])
    before = snapshot(world)
    headers = world.headers(project=False)
    first = checked(command(world, group, user, headers=headers))
    assert first["revision"] == 1 and first["authorization_revision"] == before["tenant"][0][0] + 1
    assert user_state(world, user) == ("active", 1)
    assert world.current(client, project=False)["governance_permissions"] == [
        "tenant.projects.create"
    ]
    # A tenant role creates no implicit project-content access.
    assert client.get(world.base + "/model-connections").status_code == 404
    page = checked(world.client.get(path(world, group)), "AccessMembershipPage")
    assert page == {
        "items": [
            {
                "tenant_id": world.protocol.tenant,
                "group_id": group,
                "user_id": user,
                "revision": 1,
                "display_name": "Eligible synthetic teammate",
            }
        ],
        "next_cursor": None,
    }
    after = snapshot(world)
    assert command(world, group, user, headers=headers).json() == first
    assert snapshot(world) == after
    assert command(world, group, user, False, 0).status_code == 409
    removed = checked(command(world, group, user, False, 1))
    assert removed["revision"] == 2 and user_state(world, user) == ("awaiting_assignment", 2)
    assert command(world, group, user, False, 0).status_code == 404
    assert checked(command(world, group, user))["revision"] == 3
    after = snapshot(world)
    assert after["projects"] == before["projects"]
    replay = command(world, group, user, headers=headers)
    assert replay.status_code == 200 and replay.json() == first
    assert snapshot(world) == after
    assert len(after["tenant_access_audit"]) == len(after["tenant_access_outbox"]) == 3
    assert len(after["tenant_access_denials"]) == 1
    event = after["tenant_access_denials"][0][0]
    assert event["record"]["affected_user_id"] == user
    assert event["record"]["authority_scope"] == "tenant_and_project_projections"
    for (row,) in after["tenant_access_audit"]:
        fixture.checks.source_validate("AccessAuditEvent", row["record"])
        assert row["metadata"]["scope"] == {"kind": "tenant"}
        assert set(row["metadata"]) == {
            "scope",
            "group_id",
            "affected_user_id",
            "previous_tenant_authorization_revision",
            "tenant_authorization_revision",
            "authority_scope",
        }


@pytest.mark.parametrize("revision", [0.0, True, -1, 9007199254740992, "0", None])
def test_noncanonical_revision_never_replays_receipt(world, revision):
    _, user = world.login_pending()
    group = seed_group(world)
    headers = world.headers(project=False)
    checked(command(world, group, user, headers=headers))
    before = snapshot(world)
    response = command(world, group, user, revision=revision, headers=headers)
    assert response.status_code == (400 if revision == 9007199254740992 else 422)
    assert snapshot(world) == before


def test_missing_principal_suspended_add_and_suspended_remove(world):
    _, user = world.login_pending()
    group = seed_group(world, users=[user], roles=[("project-creator", None)])
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
            (world.protocol.tenant, user),
        )
    before = user_state(world, user)
    assert command(world, group, user, True, 1).status_code == 404
    assert command(world, group, "missing").status_code == 404
    checked(command(world, group, user, False, 1))
    assert user_state(world, user) == ("suspended", before[1] + 1)


def test_foreign_project_group_and_project_administrator_denied(world):
    _, user = world.login_pending()
    foreign = seed_group(world, tenant=world.protocol.other_tenant)
    own_project_group = world.owned_group()[0]
    for group in [foreign, own_project_group, "missing"]:
        assert world.client.get(path(world, group)).status_code == 404
        assert command(world, group, user).status_code == 404
    other_path = path(world, world.tenant_admin_group).replace(
        world.protocol.tenant, world.protocol.other_tenant
    )
    assert world.client.get(other_path).status_code == 404
    second, _, _, _ = world.seed_administrator()
    assert second.get(path(world, world.tenant_admin_group)).status_code == 403
    assert command(world, world.tenant_admin_group, user, client=second).status_code == 403


def test_tenant_last_administrator_and_concurrent_removals(world):
    second, user = world.login_pending()
    group = world.tenant_admin_group
    before = snapshot(world)
    assert command(world, group, world.protocol.person, False, 1).status_code == 409
    assert snapshot(world) == before
    checked(command(world, group, user))
    clients = [world.client, second]
    users = [world.protocol.person, user]
    headers = [world.headers(c, project=False) for c in clients]
    barrier = Barrier(2)

    def remove(i):
        barrier.wait(timeout=5)
        return command(world, group, users[i], False, 1, client=clients[i], headers=headers[i])

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(remove, range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert world.database.observe(
        "SELECT count(*) FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s",
        (world.protocol.tenant, group),
    ) == [(1,)]


def test_explicit_project_fences_and_indirect_last_administrator(world):
    _, user = world.login_pending()
    group = seed_group(
        world,
        users=[user],
        roles=[("project-administrator", world.project), ("user", world.project)],
    )
    _, other = fixture.checks.create_project(world.protocol, world.current(project=False))
    owned = world.owned_group()[0]
    # Declare only the indirect administrator usable before the removal trial.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND group_id=%s AND role_id='project-administrator'",
            (world.protocol.tenant, owned),
        )
    before = snapshot(world)
    assert command(world, group, user, False, 1).status_code == 409
    assert snapshot(world) == before
    # A second declared usable direct administrator permits the original command.
    world.seed_administrator()
    before = snapshot(world)
    result = checked(command(world, group, user, False, 1))
    after = snapshot(world)
    assert result["authorization_revision"] == before["tenant"][0][0] + 1
    bp, ap = dict(before["projects"]), dict(after["projects"])
    assert (
        ap[world.project]["authorization_revision"]
        == bp[world.project]["authorization_revision"] + 1
    )
    assert ap[other["application_project_id"]] == bp[other["application_project_id"]]
    assert len(after["tenant_access_audit"]) == 1


@pytest.mark.parametrize(
    "table",
    [
        "tenant_access_audit",
        "tenant_access_outbox",
        "tenant_access_denials",
        "idempotency_requests",
    ],
)
def test_failure_rolls_back_membership_principal_epochs_tombstone_and_all_journals(world, table):
    _, user = world.login_pending()
    group = seed_group(
        world, users=[user], roles=[("project-creator", None), ("user", world.project)]
    )
    # Fault injection is declared before the transaction under test; SQL never performs it.
    with world.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.tenant_membership_fault() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'synthetic fault'; END $$"
        )
        db.execute(
            sql.SQL(
                "CREATE TRIGGER tenant_membership_fault BEFORE INSERT ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.tenant_membership_fault()"
            ).format(sql.Identifier(table))
        )
    try:
        before = snapshot(world)
        assert command(world, group, user, False, 1).status_code in {500, 503}
        assert snapshot(world) == before
    finally:
        with world.database.connect() as db:
            db.execute(
                sql.SQL("DROP TRIGGER tenant_membership_fault ON aep.{}").format(
                    sql.Identifier(table)
                )
            )
            db.execute("DROP FUNCTION aep.tenant_membership_fault()")


def test_page_bounds_scope_and_epoch_invalidation(world):
    group = seed_group(world)
    users = [world.login_pending()[1] for _ in range(3)]
    for user in users:
        checked(command(world, group, user))
    first = checked(
        world.client.get(path(world, group), params={"limit": 1}), "AccessMembershipPage"
    )
    assert len(first["items"]) == 1 and first["next_cursor"]
    cursor = first["next_cursor"]
    next_page = checked(
        world.client.get(path(world, group), params={"limit": 2, "cursor": cursor}),
        "AccessMembershipPage",
    )
    assert {x["user_id"] for x in first["items"] + next_page["items"]} == set(users)
    assert (
        world.client.get(
            path(world, world.tenant_admin_group), params={"cursor": cursor}
        ).status_code
        == 400
    )
    for params in [{"limit": 101}, {"limit": "1.0"}, {"cursor": "x"}, {"unknown": "x"}]:
        assert world.client.get(path(world, group), params=params).status_code == 400
    checked(command(world, group, users[0], False, 1))
    assert world.client.get(path(world, group), params={"cursor": cursor}).status_code == 400


@pytest.mark.parametrize("revoke", ["permission", "logout", "expiry"])
def test_replay_requires_current_authority_after_success(world, revoke):
    _, user = world.login_pending()
    group = seed_group(world)
    headers = world.headers(project=False)
    checked(command(world, group, user, headers=headers))
    stale = world.stack.enter_context(
        httpx.Client(
            base_url=world.protocol.origin,
            verify=world.protocol.context,
            cookies=world.client.cookies,
            trust_env=False,
            timeout=10,
        )
    )
    if revoke == "logout":
        assert (
            world.client.post("/auth/logout", headers=world.headers(project=False)).status_code
            == 303
        )
    elif revoke == "permission":
        _, replacement = world.login_pending()
        seed_group(world, users=[replacement], roles=[("tenant-administrator", None)])
        checked(command(world, world.tenant_admin_group, world.protocol.person, False, 1))
    else:
        with world.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            db.execute(
                "UPDATE aep.sessions SET expires_at=now()-interval '1 second' WHERE tenant_id=%s",
                (world.protocol.tenant,),
            )
    before = snapshot(world)
    response = command(world, group, user, client=stale, headers=headers)
    assert response.status_code == (403 if revoke == "permission" else 401)
    assert snapshot(world) == before


def test_waiting_command_rechecks_authority(world):
    _, user = world.login_pending()
    group = seed_group(world)
    headers = world.headers(project=False)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with world.database.connect() as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            blocker.execute(
                "SELECT 1 FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (world.protocol.tenant,)
            )
            pending = executor.submit(command, world, group, user, headers=headers)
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
    assert world.database.observe(
        "SELECT count(*) FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s",
        (world.protocol.tenant, group),
    ) == [(0,)]


def test_forced_tenant_rls_append_only_journals_and_monotonic_revision_permissions(world):
    _, user = world.login_pending()
    group = seed_group(world)
    checked(command(world, group, user))
    checked(command(world, group, user, False, 1))
    policies = world.database.observe(
        "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s)",
        (list(TABLES),),
    )
    assert {n: (r, f) for n, r, f in policies} == {n: (True, True) for n in TABLES}
    with world.database.connect(runtime=True) as db:
        assert db.execute(
            "SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user"
        ).fetchone() == (False, False)
        for tenant in [world.protocol.tenant, world.protocol.other_tenant]:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
            for table in TABLES:
                rows = db.execute(
                    sql.SQL("SELECT tenant_id FROM aep.{}").format(sql.Identifier(table))
                ).fetchall()
                assert bool(rows) == (tenant == world.protocol.tenant)
        db.rollback()
        for table in TABLES:
            with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
                db.execute(sql.SQL("DELETE FROM aep.{}").format(sql.Identifier(table)))
        for table in TABLES[:-1]:
            with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
                db.execute(sql.SQL("UPDATE aep.{} SET record=record").format(sql.Identifier(table)))
        with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            db.execute(
                "UPDATE aep.tenant_access_membership_revisions SET revision=revision WHERE tenant_id=%s",
                (world.protocol.tenant,),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute("UPDATE aep.tenant_access_membership_revisions SET user_id='changed'")
    assert world.database.observe(
        "SELECT is_nullable FROM information_schema.columns WHERE table_schema='aep' AND table_name='access_audit' AND column_name='application_project_id'"
    ) == [("NO",)]


def disable_principal(world, user, kind):
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        if kind == "suspended":
            db.execute(
                "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
                (world.protocol.tenant, user),
            )
        else:
            provider = uuid.uuid4().hex
            db.execute(
                "INSERT INTO aep.identity_providers(tenant_id,identity_provider_id,state,revision,connection,profile,credential_location) "
                "SELECT tenant_id,%s,'disabled',revision, "
                "jsonb_set(jsonb_set(connection,'{identity_provider_id}',to_jsonb(%s::text)),'{state}','\"disabled\"'), "
                "profile,credential_location "
                "FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s",
                (provider, provider, world.protocol.tenant, world.protocol.provider),
            )
            db.execute(
                "UPDATE aep.principals SET identity_provider_id=%s WHERE tenant_id=%s AND principal_id=%s",
                (provider, world.protocol.tenant, user),
            )


@pytest.mark.parametrize("kind", ["suspended", "inactive_provider"])
def test_ineligible_administrator_cannot_satisfy_tenant_or_project_guard(world, kind):
    _, user = world.login_pending()
    seed_group(
        world,
        users=[user],
        roles=[("tenant-administrator", None), ("project-administrator", world.project)],
    )
    disable_principal(world, user, kind)
    before = snapshot(world)
    assert (
        command(world, world.tenant_admin_group, world.protocol.person, False, 1).status_code == 409
    )
    assert snapshot(world) == before
    group = seed_group(world)
    assert command(world, group, user).status_code == 404
    _, target = world.login_pending()
    indirect = seed_group(world, users=[target], roles=[("project-administrator", world.project)])
    owned = world.owned_group()[0]
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND group_id=%s "
            "AND role_id='project-administrator'",
            (world.protocol.tenant, owned),
        )
    before = snapshot(world)
    assert command(world, indirect, target, False, 1).status_code == 409
    assert snapshot(world) == before


def test_concurrent_indirect_project_administrator_removals_preserve_one(world):
    users = [world.login_pending()[1] for _ in range(2)]
    group = seed_group(world, users=users, roles=[("project-administrator", world.project)])
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND group_id=%s AND role_id='project-administrator'",
            (world.protocol.tenant, world.owned_group()[0]),
        )
    headers = [world.headers(project=False) for _ in users]
    barrier = Barrier(2)

    def remove(i):
        barrier.wait(timeout=5)
        return command(world, group, users[i], False, 1, headers=headers[i])

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(remove, range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert len(world.usable_administrators()) == 1


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_add_has_one_transition_and_exact_retry_receipt(world, same_key):
    _, user = world.login_pending()
    group = seed_group(world)
    headers = world.headers(project=False)
    other_headers = headers if same_key else world.headers(project=False)
    barrier = Barrier(2)

    def add(h):
        barrier.wait(timeout=5)
        return command(world, group, user, headers=h)

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(add, [headers, other_headers]))
    assert sorted(r.status_code for r in responses) == ([200, 200] if same_key else [200, 409])
    if same_key:
        assert responses[0].json() == responses[1].json()
    after = snapshot(world)
    assert len(after["tenant_access_audit"]) == 1 and user_state(world, user)[1] == 1


def test_expiry_during_admission_wait_rolls_back_before_response(world):
    _, user = world.login_pending()
    group = seed_group(world)
    headers = world.headers(project=False)
    before = snapshot(world)
    scope = (
        world.protocol.tenant,
        world.protocol.person,
        "set_access_membership",
        path(world, group),
        headers["Idempotency-Key"],
    )
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.sessions SET expires_at=now()+interval '2 seconds' WHERE tenant_id=%s AND principal_id=%s",
            (world.protocol.tenant, world.protocol.person),
        )
    with ThreadPoolExecutor(max_workers=1) as executor:
        with world.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = executor.submit(command, world, group, user, headers=headers)
            deadline = time.monotonic() + 5
            while not world.database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                (blocker.info.backend_pid,),
            )[0][0]:
                assert time.monotonic() < deadline and not pending.done()
                time.sleep(0.01)
            time.sleep(2.1)
        assert pending.result(timeout=5).status_code == 401
    assert snapshot(world) == before


def test_tenant_qualified_foreign_keys_and_revision_ceiling(world):
    _, user = world.login_pending()
    foreign = seed_group(world, tenant=world.protocol.other_tenant)
    group = seed_group(world)
    with world.database.connect(runtime=True) as db:
        with pytest.raises(psycopg.errors.ForeignKeyViolation), db.transaction():
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.other_tenant,))
            db.execute(
                "INSERT INTO aep.tenant_access_membership_revisions VALUES (%s,%s,%s,1)",
                (world.protocol.other_tenant, foreign, user),
            )
        with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            db.execute(
                "INSERT INTO aep.tenant_access_membership_revisions VALUES (%s,%s,%s,9007199254740992)",
                (world.protocol.tenant, group, user),
            )
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "INSERT INTO aep.tenant_access_membership_revisions VALUES (%s,%s,%s,9007199254740991)",
            (world.protocol.tenant, group, user),
        )
    before = snapshot(world)
    assert command(world, group, user).status_code == 409
    assert snapshot(world) == before


def test_shared_reconciliation_preserves_existing_project_suspended_behavior(world):
    _, user = world.login_pending()
    group = seed_group(world, project=world.project, users=[user], roles=[("user", world.project)])
    disable_principal(world, user, "suspended")
    before = user_state(world, user)
    response = world.client.post(
        world.base + f"/access/groups/{group}/members",
        json={"user_id": user, "member": False, "expected_revision": 1},
        headers=world.headers(),
    )
    checked(response)
    assert user_state(world, user) == before


@pytest.mark.parametrize(
    "header", ["Origin", "X-CSRF-Token", "X-AEP-Contract-Identity", "Idempotency-Key"]
)
def test_tenant_mutation_keeps_existing_admission_headers(world, header):
    _, user = world.login_pending()
    group = seed_group(world)
    headers = world.headers(project=False)
    headers.pop(header)
    before = snapshot(world)
    response = command(world, group, user, headers=headers)
    assert (
        response.status_code
        == {
            "Origin": 403,
            "X-CSRF-Token": 403,
            "X-AEP-Contract-Identity": 422,
            "Idempotency-Key": 400,
        }[header]
    )
    assert snapshot(world) == before
