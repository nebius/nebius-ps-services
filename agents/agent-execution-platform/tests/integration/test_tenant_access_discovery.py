"""Real HTTPS/PG tenant discovery; fixture grants precede read-only trials."""

import hashlib
import importlib.util
import uuid
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.local_network
SOURCE = Path(__file__).resolve().parents[1] / "fixtures/project_access.py"
spec = importlib.util.spec_from_file_location("tenant_discovery_fixture", SOURCE)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture(scope="module")
def database():
    with fixture.foundation.DatabaseFixture() as value:
        yield value


def seed_group(world, name="Tenant group", *, users=(), role=None):
    group = uuid.uuid4().hex
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "INSERT INTO aep.groups VALUES (%s,%s,%s,NULL,1)", (world.protocol.tenant, group, name)
        )
        for user in users:
            db.execute(
                "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
                (world.protocol.tenant, group, user),
            )
            db.execute(
                "UPDATE aep.principals SET access_state='active' WHERE tenant_id=%s AND principal_id=%s",
                (world.protocol.tenant, user),
            )
        if role:
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,NULL,1)",
                (world.protocol.tenant, uuid.uuid4().hex, group, role),
            )
    return group


@pytest.fixture
def world(database):
    with fixture.World(database) as value:
        value.project_client = value.client
        value.client, value.tenant_manager = value.login_pending(name="Tenant-only manager")
        value.tenant_group = seed_group(
            value, users=[value.tenant_manager], role="tenant-administrator"
        )
        value.tenant_base = f"/v1/tenants/{value.protocol.tenant}/access"
        yield value


def snapshot(world):
    result = {"grants": world.authorization_snapshot(), "epochs": world.authority_fences()}
    for table in (
        "principals",
        "access_audit",
        "access_outbox",
        "access_denials",
        "tenant_access_audit",
        "tenant_access_outbox",
        "tenant_access_denials",
        "access_membership_revisions",
        "tenant_access_membership_revisions",
        "idempotency_requests",
    ):
        result[table] = world.database.observe(
            "SELECT to_jsonb(t) FROM aep."
            + table
            + " t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text",
            (world.protocol.tenant,),
        )
    return result


@pytest.mark.parametrize("endpoint", ["groups", "member-candidates"])
def test_tenant_only_manager_discovers_without_project_permission_or_writes(world, endpoint):
    _, candidate = world.login_pending(name="Visible candidate")
    session = world.current(project=False)
    assert "tenant.access.manage" in session["governance_permissions"]
    assert session["project_permissions"] is None
    assert (
        world.client.get(
            world.base + "/access/member-candidates", params={"query": "Visible"}
        ).status_code
        == 403
    )
    before = snapshot(world)
    response = world.client.get(
        world.tenant_base + "/" + endpoint,
        params={"query": "Visible"} if endpoint == "member-candidates" else {},
    )
    assert response.status_code == 200, response.text
    if endpoint == "groups":
        fixture.checks.source_validate("AccessGroupPage", response.json())
        rows = world.database.observe(
            "SELECT group_id,name,revision FROM aep.groups WHERE tenant_id=%s "
            "AND application_project_id IS NULL ORDER BY sha256(convert_to(group_id,'UTF8'))",
            (world.protocol.tenant,),
        )
        assert response.json() == {
            "items": [
                {
                    "tenant_id": world.protocol.tenant,
                    "group_id": group,
                    "name": name,
                    "owner_scope": {"kind": "tenant", "application_project_id": None},
                    "revision": revision,
                }
                for group, name, revision in rows
            ],
            "next_cursor": None,
        }
        assert world.tenant_group in {item["group_id"] for item in response.json()["items"]}
        project_groups = {
            row[0]
            for row in world.database.observe(
                "SELECT group_id FROM aep.groups WHERE tenant_id=%s AND application_project_id IS NOT NULL",
                (world.protocol.tenant,),
            )
        }
        assert project_groups and project_groups.isdisjoint(
            item["group_id"] for item in response.json()["items"]
        )
    else:
        fixture.checks.source_validate("ProjectMemberCandidatePage", response.json())
        assert response.json() == {
            "items": [{"user_id": candidate, "display_name": "Visible candidate"}]
        }
    assert snapshot(world) == before


def test_tenant_groups_are_bounded_forward_pages_with_names_and_exact_owner(world):
    for index in range(101):
        seed_group(
            world,
            "Duplicate group" if index < 2 else "😀" * 512 if index == 2 else f"Group {index:03d}",
        )
    before = snapshot(world)
    url = world.tenant_base + "/groups"
    first = world.client.get(url)
    assert first.status_code == 200 and len(first.json()["items"]) == 50
    larger = world.client.get(url, params={"limit": 100})
    assert larger.status_code == 200 and len(larger.json()["items"]) == 100
    items = first.json()["items"]
    cursor = first.json()["next_cursor"]
    while cursor:
        response = world.client.get(url, params={"cursor": cursor})
        assert response.status_code == 200
        fixture.checks.source_validate("AccessGroupPage", response.json())
        items.extend(response.json()["items"])
        cursor = response.json()["next_cursor"]
    expected = world.database.observe(
        "SELECT group_id FROM aep.groups WHERE tenant_id=%s AND application_project_id IS NULL",
        (world.protocol.tenant,),
    )
    assert [item["group_id"] for item in items] == sorted(
        (row[0] for row in expected), key=lambda value: hashlib.sha256(value.encode()).digest()
    )
    assert sum(item["name"] == "Duplicate group" for item in items) == 2
    assert any(item["name"] == "😀" * 512 for item in items)
    assert all(
        item["owner_scope"] == {"kind": "tenant", "application_project_id": None} for item in items
    )
    assert snapshot(world) == before


@pytest.mark.parametrize("endpoint", ["groups", "member-candidates"])
def test_tenant_discovery_requires_current_tenant_authority(world, endpoint):
    path = world.tenant_base + "/" + endpoint
    params = {"query": "Tenant"} if endpoint == "member-candidates" else {}
    project_only, _, _, _ = world.seed_administrator()
    assert world.current(project_only)["governance_permissions"] == []
    before = snapshot(world)
    assert project_only.get(path, params=params).status_code == 403
    assert (
        world.client.get(
            path.replace(world.protocol.tenant, world.protocol.other_tenant), params=params
        ).status_code
        == 404
    )
    with httpx.Client(
        base_url=world.protocol.origin, verify=world.protocol.context, trust_env=False
    ) as anonymous:
        assert anonymous.get(path, params=params).status_code == 401
    assert snapshot(world) == before
    # Declared fixture authority change between two independent read-only trials.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND group_id=%s",
            (world.protocol.tenant, world.tenant_group),
        )
        db.execute(
            "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s",
            (world.protocol.tenant,),
        )
    before = snapshot(world)
    assert world.client.get(path, params=params).status_code == 403
    assert snapshot(world) == before


def test_candidate_defaults_and_eligibility_do_not_change_project_authority(world):
    people = set()
    for index in range(23):
        _, user = world.login_pending(
            name="Discover 000 duplicate" if index < 2 else f"Discover {index:03d}"
        )
        people.add(user)
    _, suspended = world.login_pending(name="Discover suspended")
    _, disabled = world.login_pending(name="Discover disabled")
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
            (world.protocol.tenant, suspended),
        )
        provider = uuid.uuid4().hex
        db.execute(
            "INSERT INTO aep.identity_providers (tenant_id,identity_provider_id,state,revision,connection,profile,credential_location) SELECT tenant_id,%s,'disabled',revision,jsonb_set(connection,'{identity_provider_id}',to_jsonb(%s::text)),profile,NULL FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s",
            (provider, provider, world.protocol.tenant, world.protocol.provider),
        )
        db.execute(
            "UPDATE aep.principals SET identity_provider_id=%s WHERE tenant_id=%s AND principal_id=%s",
            (provider, world.protocol.tenant, disabled),
        )
    with fixture.World(world.database) as foreign:
        _, outsider = foreign.login_pending(name="Discover foreign")
        before = snapshot(world)
        tenant = world.client.get(
            world.tenant_base + "/member-candidates", params={"query": "Discover"}
        )
        project = world.project_client.get(
            world.base + "/access/member-candidates", params={"query": "Discover"}
        )
        assert tenant.status_code == project.status_code == 200
        assert len(tenant.json()["items"]) == 20 and len(project.json()["items"]) == 10
        assert project.json()["items"] == tenant.json()["items"][:10]
        ids = {item["user_id"] for item in tenant.json()["items"]}
        assert ids <= people and ids.isdisjoint({suspended, disabled, outsider})
        assert (
            sum(item["display_name"] == "Discover 000 duplicate" for item in tenant.json()["items"])
            == 2
        )
        expected = world.database.observe(
            "SELECT principal_id,display_name FROM aep.principals WHERE tenant_id=%s AND principal_id=ANY(%s::text[]) ORDER BY display_name,principal_id LIMIT 20",
            (world.protocol.tenant, list(people)),
        )
        assert tenant.json() == {
            "items": [{"user_id": user, "display_name": name} for user, name in expected]
        }
        limited = world.client.get(
            world.tenant_base + "/member-candidates", params={"query": "Discover", "limit": 1}
        )
        assert limited.status_code == 200 and limited.json()["items"] == tenant.json()["items"][:1]
        assert (
            world.client.get(
                world.base + "/access/member-candidates", params={"query": "Discover"}
            ).status_code
            == 403
        )
        assert snapshot(world) == before


def test_candidate_queries_preserve_unicode_case_and_literal_wildcards(world):
    _, literal = world.login_pending(name="Literal %_ match")
    world.login_pending(name="Literal XY match")
    _, unicode = world.login_pending(name="😀" * 120)
    _, long = world.login_pending(name="Long " + "🦉" * 507)
    before = snapshot(world)
    for query, user, name in [
        ("%_ ", literal, "Literal %_ match"),
        ("lItErAl %_", literal, "Literal %_ match"),
        ("😀" * 120, unicode, "😀" * 120),
        ("Long", long, "Long " + "🦉" * 507),
    ]:
        response = world.client.get(
            world.tenant_base + "/member-candidates", params={"query": query}
        )
        assert response.status_code == 200
        assert response.json() == {"items": [{"user_id": user, "display_name": name}]}
    assert snapshot(world) == before


@pytest.mark.parametrize("endpoint", ["groups", "member-candidates"])
def test_discovery_rejects_duplicate_unknown_and_invalid_query_inputs(world, endpoint):
    before = snapshot(world)
    path = world.tenant_base + "/" + endpoint
    if endpoint == "groups":
        invalid = [({"limit": v}, 400) for v in ["0", "101", "-1", "1.0", "abc"]] + [
            ({"cursor": ""}, 400),
            ([("limit", "1"), ("limit", "2")], 400),
            ({"unknown": "x"}, 400),
        ]
    else:
        invalid = (
            [({"query": q}, 422) for q in ["", "ab", "😀" * 121]]
            + [({"query": "Valid", "limit": v}, 422) for v in ["0", "21", "-1", "1.0", "abc"]]
            + [
                ({}, 422),
                ([("query", "Valid"), ("query", "Other")], 400),
                ([("query", "Valid"), ("limit", "1"), ("limit", "2")], 400),
                ({"query": "Valid", "unknown": "x"}, 400),
            ]
        )
    for params, status in invalid:
        response = world.client.get(path, params=params)
        assert response.status_code == status
    assert snapshot(world) == before


def test_group_cursors_bind_current_principal_collection_and_epoch(world):
    seed_group(world)
    second, user = world.login_pending(name="Second tenant manager")
    seed_group(world, users=[user], role="tenant-administrator")
    path = world.tenant_base + "/groups"
    response = world.client.get(path, params={"limit": 1})
    assert response.status_code == 200
    cursor = response.json()["next_cursor"]
    assert cursor
    before = snapshot(world)
    assert second.get(path, params={"cursor": cursor}).status_code == 400
    assert (
        world.client.get(
            world.tenant_base + f"/groups/{world.tenant_group}/members", params={"cursor": cursor}
        ).status_code
        == 400
    )
    assert (
        world.project_client.get(
            world.base + "/access/groups", params={"cursor": cursor}
        ).status_code
        == 400
    )
    assert snapshot(world) == before
    # Declared epoch change, with unchanged grants, before testing stale continuation.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s",
            (world.protocol.tenant,),
        )
    before = snapshot(world)
    assert world.client.get(path, params={"cursor": cursor}).status_code == 400
    assert world.client.get(path, params={"limit": 1}).status_code == 200
    assert snapshot(world) == before


@pytest.mark.parametrize("scope", ["tenant", "project"])
def test_candidate_query_rejects_null_before_database(world, scope):
    client = world.client if scope == "tenant" else world.project_client
    base = world.tenant_base if scope == "tenant" else world.base + "/access"
    before = snapshot(world)
    response = client.get(base + "/member-candidates", params={"query": "a\x00b"})
    assert response.status_code == 422
    assert snapshot(world) == before
