"""Current member presentation through real HTTPS/PG, without directory authority."""

import hashlib
import importlib.util
import json
import uuid
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

pytestmark = pytest.mark.local_network
SOURCE = Path(__file__).resolve().parents[1] / "fixtures/project_access.py"
spec = importlib.util.spec_from_file_location("membership_display_fixture", SOURCE)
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
        # Declared tenant-administration prerequisite, not a membership API proof.
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (value.protocol.tenant,))
            group = uuid.uuid4().hex
            db.execute(
                "INSERT INTO aep.groups VALUES (%s,%s,'Tenant administrators',NULL,1)",
                (value.protocol.tenant, group),
            )
            db.execute(
                "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
                (value.protocol.tenant, group, value.protocol.person),
            )
            db.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'tenant-administrator',NULL,1)",
                (value.protocol.tenant, uuid.uuid4().hex, group),
            )
        yield value


def group_path(world, owner):
    if owner == "project":
        response = world.client.post(
            world.base + "/access/groups", json={"name": "Display members"}, headers=world.headers()
        )
        assert response.status_code == 200
        return world.base + "/access/groups/" + response.json()["group_id"] + "/members"
    group = uuid.uuid4().hex
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "INSERT INTO aep.groups VALUES (%s,%s,'Display members',NULL,1)",
            (world.protocol.tenant, group),
        )
    return f"/v1/tenants/{world.protocol.tenant}/access/groups/{group}/members"


def member(world, path, user, *, present=True, revision=0):
    return world.client.post(
        path,
        json={"user_id": user, "member": present, "expected_revision": revision},
        headers=world.headers(project="/projects/" in path),
    )


def snapshot(world):
    result = {"authority": world.authority_fences(), "grants": world.authorization_snapshot()}
    for table in (
        "access_audit",
        "access_outbox",
        "access_denials",
        "tenant_access_audit",
        "tenant_access_outbox",
        "tenant_access_denials",
        "idempotency_requests",
        "access_membership_revisions",
        "tenant_access_membership_revisions",
    ):
        result[table] = world.database.observe(
            "SELECT to_jsonb(t) FROM aep."
            + table
            + " t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text",
            (world.protocol.tenant,),
        )
    result["principal_revisions"] = world.database.observe(
        "SELECT principal_id,authorization_revision FROM aep.principals WHERE tenant_id=%s ORDER BY principal_id",
        (world.protocol.tenant,),
    )
    return result


def page(world, path, **params):
    response = world.client.get(path, params=params)
    assert response.status_code == 200, response.text
    fixture.checks.source_validate("AccessMembershipPage", response.json())
    return response.json()


@pytest.mark.parametrize("length", [121, 512])
def test_jit_candidate_preserves_long_display_name(world, length):
    name = "Candidate " + "\U0001f642" * (length - 10)
    _, user = world.login_pending(name=name)
    response = world.client.get(
        world.base + "/access/member-candidates", params={"query": "Candidate", "limit": 20}
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"items": [{"user_id": user, "display_name": name}]}
    fixture.checks.source_validate("ProjectMemberCandidatePage", response.json())


@pytest.mark.parametrize("owner", ["tenant", "project"])
def test_named_members_paginate_by_identity_and_rename_keeps_cas(world, owner):
    path = group_path(world, owner)
    assert page(world, path) == {"items": [], "next_cursor": None}
    names = ["Duplicate member", "Duplicate member", "\U0001f642" * 512]
    users = [world.login_pending(name=name)[1] for name in names]
    revisions = {}
    for user in users:
        response = member(world, path, user)
        assert response.status_code == 200
        revisions[user] = response.json()["revision"]
    before = snapshot(world)
    first = page(world, path, limit=1)
    items = first["items"]
    cursor = first["next_cursor"]
    while cursor:
        following = page(world, path, limit=1, cursor=cursor)
        items.extend(following["items"])
        cursor = following["next_cursor"]
    assert [item["user_id"] for item in items] == sorted(
        users, key=lambda user: hashlib.sha256(user.encode()).digest()
    )
    assert {item["user_id"]: item["display_name"] for item in items} == dict(
        zip(users, names, strict=True)
    )
    assert all(
        set(item) == {"tenant_id", "group_id", "user_id", "revision", "display_name"}
        for item in items
    )
    assert snapshot(world) == before
    # Declared presentation change between two independent read/CAS trials.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.principals SET display_name='Renamed member' WHERE tenant_id=%s AND principal_id=%s",
            (world.protocol.tenant, users[0]),
        )
    assert snapshot(world) == before
    renamed = {item["user_id"]: item for item in page(world, path)["items"]}
    assert renamed[users[0]]["display_name"] == "Renamed member"
    assert renamed[users[0]]["revision"] == revisions[users[0]]
    assert snapshot(world) == before
    assert (
        member(world, path, users[0], present=False, revision=revisions[users[0]]).status_code
        == 200
    )


@pytest.mark.parametrize("owner", ["tenant", "project"])
@pytest.mark.parametrize("unavailable", ["suspended", "provider_disabled"])
def test_ineligible_existing_members_remain_named_and_removable(world, owner, unavailable):
    path = group_path(world, owner)
    _, user = world.login_pending(name="Unavailable member")
    added = member(world, path, user)
    assert added.status_code == 200
    revision = added.json()["revision"]
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        if unavailable == "suspended":
            db.execute(
                "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
                (world.protocol.tenant, user),
            )
        else:
            provider = uuid.uuid4().hex
            db.execute(
                "INSERT INTO aep.identity_providers (tenant_id,identity_provider_id,state,revision,connection,profile,credential_location) SELECT tenant_id,%s,'disabled',revision,jsonb_set(connection,'{identity_provider_id}',to_jsonb(%s::text)),profile,NULL FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s",
                (provider, provider, world.protocol.tenant, world.protocol.provider),
            )
            db.execute(
                "UPDATE aep.principals SET identity_provider_id=%s WHERE tenant_id=%s AND principal_id=%s",
                (provider, world.protocol.tenant, user),
            )
    before = snapshot(world)
    assert page(world, path)["items"] == [
        {
            "tenant_id": world.protocol.tenant,
            "group_id": path.split("/")[-2],
            "user_id": user,
            "revision": revision,
            "display_name": "Unavailable member",
        }
    ]
    candidates = world.client.get(
        world.base + "/access/member-candidates", params={"query": "Unavailable"}
    )
    assert candidates.status_code == 200 and candidates.json() == {"items": []}
    assert snapshot(world) == before
    assert member(world, path, user, revision=revision).status_code == 404
    assert member(world, path, user, present=False, revision=revision).status_code == 200
    assert page(world, path) == {"items": [], "next_cursor": None}


@pytest.mark.parametrize("owner", ["tenant", "project"])
def test_colliding_foreign_principal_and_group_never_change_projection(world, owner):
    path = group_path(world, owner)
    _, user = world.login_pending(name="Local member")
    assert member(world, path, user).status_code == 200
    # A second tenant owns the same opaque principal ID. It is not directory authority.
    with fixture.World(world.database) as foreign:
        with world.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (foreign.protocol.tenant,))
            db.execute(
                "INSERT INTO aep.principals (tenant_id,principal_id,identity_provider_id,issuer,subject,email,display_name,access_state,authorization_revision) VALUES (%s,%s,%s,%s,%s,'','Foreign collision','active',0)",
                (
                    foreign.protocol.tenant,
                    user,
                    foreign.protocol.provider,
                    foreign.protocol.issuer,
                    uuid.uuid4().hex,
                ),
            )
        before = snapshot(world)
        items = page(world, path)["items"]
        assert (
            len(items) == 1
            and items[0]["display_name"] == "Local member"
            and items[0]["user_id"] == user
        )
        foreign_path = path.replace(world.protocol.tenant, foreign.protocol.tenant)
        assert world.client.get(foreign_path).status_code == 404
        foreign_group = foreign.owned_group()[0]
        assert world.client.get(path.replace(path.split("/")[-2], foreign_group)).status_code == 404
        assert snapshot(world) == before


@pytest.mark.parametrize("definition", ["AccessMembership", "ProjectMemberCandidate"])
def test_display_contract_is_closed_and_counts_unicode_characters(definition):
    schema = json.loads(
        (SOURCE.parents[2] / "docs/contracts/schemas/domain.schema.json").read_bytes()
    )
    validator = Draft202012Validator({**schema, "$ref": "#/$defs/" + definition})
    value = {"user_id": "person", "display_name": "\U0001f642" * 512}
    if definition == "AccessMembership":
        value.update(tenant_id="tenant", group_id="group", revision=1)
    assert validator.is_valid(value)
    for invalid in (
        {**value, "display_name": ""},
        {**value, "display_name": "a" * 513},
        {**value, "email": "not-a-field"},
        {key: val for key, val in value.items() if key != "display_name"},
    ):
        assert not validator.is_valid(invalid)


@pytest.mark.parametrize("owner", ["tenant", "project"])
@pytest.mark.parametrize("name", ["", "Invalid " + "a" * 505])
def test_invalid_stored_display_names_are_rejected_without_truncation(world, owner, name):
    path = group_path(world, owner)
    _, user = world.login_pending(name="Valid original name")
    assert member(world, path, user).status_code == 200
    # Deliberate invalid-storage fixture before the read-only trial, never a rename API.
    with world.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.principals SET display_name=%s WHERE tenant_id=%s AND principal_id=%s",
            (name, world.protocol.tenant, user),
        )
    before = snapshot(world)
    assert world.client.get(path).status_code == 400
    if name:
        response = world.client.get(
            world.base + "/access/member-candidates", params={"query": "Invalid"}
        )
        assert response.status_code == 400
    assert snapshot(world) == before
