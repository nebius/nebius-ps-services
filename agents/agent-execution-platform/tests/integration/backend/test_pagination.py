"""Real SQL/API list trials; setup grants/records are fixture preconditions."""

import hashlib
import importlib.util
import uuid
from pathlib import Path

import pytest
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.local_network
FIXTURE_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "foundation.py"
spec = importlib.util.spec_from_file_location("pagination_fixture", FIXTURE_PATH)
assert spec is not None and spec.loader is not None
fixture_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture_module)


@pytest.fixture(scope="module")
def database():
    with fixture_module.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database):
    with fixture_module.ProtocolFixture(database) as result:
        response, _ = result.login()
        assert response.status_code == 303
        yield result


def seed_projects(protocol, ids):
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        for project in ids:
            record = {
                "tenant_id": protocol.tenant,
                "application_project_id": project,
                "display_name": "Fixture " + project[:30],
                "status": "provisioning",
                "revision": 1,
                "authorization_revision": 1,
                "creation_receipt_id": "fixture-receipt",
                "execution_binding_id": None,
                "blocking_codes": [],
            }
            db.execute(
                "INSERT INTO aep.access_projects VALUES (%s,%s,%s)",
                (protocol.tenant, project, Jsonb(record)),
            )


def grant(protocol, role, project=None, person=None):
    # The existing tenant-owned fixture group can hold explicit project grants.
    # This is not evidence for the product's administration mutation API.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        if person is not None:
            db.execute(
                "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
                (protocol.tenant, protocol.group, person),
            )
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
            (protocol.tenant, uuid.uuid4().hex, protocol.group, role, project),
        )


def revoke(protocol, role, project=None):
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        db.execute(
            "DELETE FROM aep.role_assignments WHERE role_id=%s "
            "AND application_project_id IS NOT DISTINCT FROM %s",
            (role, project),
        )


def projects_path(protocol):
    return "/v1/tenants/" + protocol.tenant + "/projects"


def model_path(protocol, project):
    return projects_path(protocol) + "/" + project + "/model-connections"


def page(protocol, path, parameters=None):
    response = protocol.client.get(path, params=parameters)
    assert response.status_code == 200
    result = response.json()
    assert set(result) == {"items", "next_cursor"}
    assert len(result["items"]) <= 100
    assert result["next_cursor"] is None or 1 <= len(result["next_cursor"]) <= 512
    return result


def traverse(protocol, path, field, limit):
    seen = []
    cursor = None
    for _ in range(150):
        params = {"limit": str(limit)}
        if cursor is not None:
            params["cursor"] = cursor
        result = page(protocol, path, params)
        assert len(result["items"]) <= limit
        seen.extend(row[field] for row in result["items"])
        cursor = result["next_cursor"]
        if cursor is None:
            assert len(seen) == len(set(seen))
            return seen
    raise AssertionError("Traversal did not terminate")


def seed_models(protocol, project, ids):
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id', %s, true)", (project,))
        for model in ids:
            record = {
                "connection_id": model,
                "tenant_id": protocol.tenant,
                "application_project_id": project,
                "owner_scope": "project",
                "revision": 1,
                "candidate_digest": hashlib.sha256(model.encode()).hexdigest(),
                "settings": {
                    "name": "Fixture model",
                    "environment_id": "fixture-environment",
                    "provider_profile_id": "fixture-unqualified",
                    "provider_metadata": {
                        "kind": "self_hosted",
                        "locality": "fixture",
                        "budget_owner_ref": "fixture-budget",
                    },
                },
                "credential_connection_id": "fixture-credential-reference",
                "credential_generation": None,
                "active_revision": None,
                "state": "draft",
                "blocking_codes": ["provider_not_qualified"],
            }
            db.execute(
                "INSERT INTO aep.model_connection_revisions "
                "(tenant_id,application_project_id,connection_id,revision,settings,"
                "candidate_digest,credential_connection_id) VALUES (%s,%s,%s,1,%s,%s,%s)",
                (
                    protocol.tenant,
                    project,
                    model,
                    Jsonb(record["settings"]),
                    record["candidate_digest"],
                    record["credential_connection_id"],
                ),
            )
            db.execute(
                "INSERT INTO aep.model_connections "
                "(tenant_id,application_project_id,connection_id,revision,active_revision,"
                "credential_generation,state,blocking_codes,page_key) "
                "VALUES (%s,%s,%s,1,NULL,NULL,'draft',%s,%s)",
                (
                    protocol.tenant,
                    project,
                    model,
                    Jsonb(record["blocking_codes"]),
                    hashlib.sha256(model.encode()).digest(),
                ),
            )


def test_current_authority_precedes_project_limit_and_complete_traversal(protocol):
    ids = [f"project-{i:03}" for i in range(121)] + ["z" * 512]
    seed_projects(protocol, ids)
    # A sole explicit project ordered beyond 100 rows must remain reachable.
    grant(protocol, "user", ids[-1])
    path = projects_path(protocol)
    result = page(protocol, path)
    assert [r["application_project_id"] for r in result["items"]] == [ids[-1]]
    assert result["next_cursor"] is None
    for project in ids[:-1]:
        grant(protocol, "user", project)
    assert len(page(protocol, path)["items"]) == 50
    assert set(traverse(protocol, path, "application_project_id", 17)) == set(ids)
    assert set(traverse(protocol, path, "application_project_id", 100)) == set(ids)
    assert len(page(protocol, path, {"limit": "1"})["items"]) == 1
    cursor = page(protocol, path, {"limit": "1"})["next_cursor"]
    revoke(protocol, "user", ids[-1])
    denied = protocol.client.get(path, params={"cursor": cursor})
    assert denied.status_code == 400
    assert set(traverse(protocol, path, "application_project_id", 50)) == set(ids[:-1])
    for project in ids[:-1]:
        revoke(protocol, "user", project)
    assert page(protocol, path) == {"items": [], "next_cursor": None}
    grant(protocol, "tenant-administrator")
    assert set(traverse(protocol, path, "application_project_id", 50)) == set(ids)
    cursor = page(protocol, path)["next_cursor"]
    revoke(protocol, "tenant-administrator")
    assert protocol.client.get(path, params={"cursor": cursor}).status_code == 400
    assert page(protocol, path) == {"items": [], "next_cursor": None}


def test_model_pages_keep_project_scope_and_recheck_category_grants(protocol):
    seed_projects(protocol, ["project-a", "project-b"])
    for project in ["project-a", "project-b"]:
        grant(protocol, "model-administrator", project)
    ids = [f"model-{i:03}" for i in range(121)] + ["m" * 512]
    seed_models(protocol, "project-a", ids)
    seed_models(protocol, "project-b", ["foreign-model"])
    path = model_path(protocol, "project-a")
    assert len(page(protocol, path)["items"]) == 50
    assert set(traverse(protocol, path, "connection_id", 19)) == set(ids)
    assert set(traverse(protocol, path, "connection_id", 100)) == set(ids)
    cursor = page(protocol, path, {"limit": "1"})["next_cursor"]
    assert (
        protocol.client.get(
            model_path(protocol, "project-b"), params={"cursor": cursor}
        ).status_code
        == 400
    )
    assert (
        protocol.client.get(projects_path(protocol), params={"cursor": cursor}).status_code == 400
    )
    grant(protocol, "tenant-administrator")
    revoke(protocol, "model-administrator", "project-a")
    # Tenant governance alone still grants no model category access.
    assert protocol.client.get(path, params={"cursor": cursor}).status_code == 403
    assert protocol.client.get(path).status_code == 403


def test_both_routes_reject_invalid_duplicate_and_foreign_cursors(protocol):
    seed_projects(protocol, ["project-a", "project-b"])
    grant(protocol, "model-administrator", "project-a")
    grant(protocol, "user", "project-b")
    seed_models(protocol, "project-a", ["model-a", "model-b"])
    paths = [projects_path(protocol), model_path(protocol, "project-a")]
    cursors = [page(protocol, path, {"limit": "1"})["next_cursor"] for path in paths]
    invalid = [
        [("limit", "0")],
        [("limit", "101")],
        [("limit", "-1")],
        [("limit", "1.5")],
        [("limit", "")],
        [("limit", "1"), ("limit", "2")],
        [("cursor", "")],
        [("cursor", "x" * 513)],
        [("cursor", "malformed")],
        [("cursor", "a"), ("cursor", "b")],
        [("offset", "1")],
    ]
    for path, cursor in zip(paths, cursors, strict=True):
        for parameters in invalid:
            assert protocol.client.get(path, params=parameters).status_code == 400
        tampered = ("A" if cursor[0] != "A" else "B") + cursor[1:]
        assert protocol.client.get(path, params={"cursor": tampered}).status_code == 400
        foreign = path.replace(protocol.tenant, protocol.other_tenant)
        assert protocol.client.get(foreign, params={"cursor": cursor}).status_code == 404
    assert protocol.client.get(paths[1], params={"cursor": cursors[0]}).status_code == 400
    # A second real OIDC principal sharing current grants cannot use the first
    # principal's cursor. Fixture state changes are declared before this trial.
    exchange_marker = protocol.directory / "token-request-observed"
    assert exchange_marker.read_bytes() == b"observed"
    exchange_marker.unlink()
    response, _ = protocol.login(claims={"sub": "another-subject"})
    assert response.status_code == 303
    assert exchange_marker.read_bytes() == b"observed"
    person = protocol.client.get("/v1/session").json()["principal_id"]
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.principals SET access_state='active' WHERE principal_id=%s", (person,)
        )
        db.execute(
            "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
            (protocol.tenant, protocol.group, person),
        )
    for path, cursor in zip(paths, cursors, strict=True):
        assert protocol.client.get(path, params={"cursor": cursor}).status_code == 400
        assert page(protocol, path)["items"]
