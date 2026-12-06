"""Real HTTPS/API and PostgreSQL catalog trials with a controlled issuer.

Login/project creation are fixture preconditions performed through the product.
SQL category grants/status changes below are declared fixture setup and denial
injections, not evidence for administration APIs. The graded workflow is GET
catalog pages and previews only.
"""

import importlib.util
import json
from pathlib import Path

import pytest
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "catalog_fixture", ROOT / "tests/fixtures/foundation.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture(scope="module")
def database():
    with fixture.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database):
    with fixture.ProtocolFixture(database) as result:
        response, _ = result.login()
        assert response.status_code == 303
        yield result


def create_project(protocol, name):
    session = protocol.client.get("/v1/session").json()
    response = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": name},
        headers=protocol.headers(session),
    )
    assert response.status_code == 202
    project = response.json()["application_project_id"]
    # A project administrator can manage project metadata but cannot read the
    # agent catalog without an independently assigned category grant.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        assigned = db.execute(
            "INSERT INTO aep.role_assignments "
            "(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) "
            "SELECT tenant_id,'catalog-reader-' || application_project_id,group_id,"
            "'run-operator',application_project_id,1 FROM aep.role_assignments "
            "WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
            (protocol.tenant, project),
        )
        assert assigned.rowcount == 1
    return project


def path(protocol, project):
    return f"/v1/tenants/{protocol.tenant}/projects/{project}/agent-profiles"


def effects(protocol):
    return {
        table: protocol.database.observe(
            "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (protocol.tenant,)
        )
        for table in (
            "commands",
            "idempotency_requests",
            "project_provisioning_receipts",
            "model_connections",
        )
    }


def test_catalog_complete_pages_no_effects_and_scope_binding(protocol):
    first = create_project(protocol, "Catalog one")
    second = create_project(protocol, "Catalog two")
    before = effects(protocol)
    expected = json.loads((ROOT / "docs/contracts/agent-templates.json").read_text())["profiles"]
    observed, cursors, cursor = [], [], None
    for _ in range(10):
        params = {"limit": "2"}
        if cursor:
            params["cursor"] = cursor
        response = protocol.client.get(path(protocol, first), params=params)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert len(response.headers["x-request-id"]) == 32
        page = response.json()
        assert len(page["items"]) <= 2
        observed.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
        cursors.append(cursor)
    assert len(observed) == 9 and len({row["profile_id"] for row in observed}) == 9
    assert sorted(observed, key=lambda row: row["profile_id"]) == sorted(
        expected, key=lambda row: row["profile_id"]
    )
    assert (
        protocol.client.get(path(protocol, second), params={"cursor": cursors[0]}).status_code
        == 400
    )
    for query in ("limit=0", "limit=101", "limit=1&limit=2", "cursor=forged", "unknown=1"):
        assert protocol.client.get(path(protocol, first) + "?" + query).status_code == 400
    assert protocol.client.get(path(protocol, first), headers={"Cookie": ""}).status_code == 401
    assert protocol.client.get(path(protocol, "foreign-project")).status_code == 404
    assert (
        protocol.client.get(
            path(protocol, first).replace(protocol.tenant, protocol.other_tenant)
        ).status_code
        == 404
    )
    assert effects(protocol) == before


def test_catalog_rechecks_suspension_and_category_grants(protocol):
    project = create_project(protocol, "Catalog authority")
    url = path(protocol, project)
    response = protocol.client.get(url, params={"limit": "1"})
    assert response.status_code == 200
    cursor = response.json()["next_cursor"]
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id', %s, true)", (project,))
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',%s) "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (Jsonb("suspended"), protocol.tenant, project),
        )
    assert protocol.client.get(url, params={"cursor": cursor}).status_code == 403
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id', %s, true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id', %s, true)", (project,))
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',%s) "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (Jsonb("provisioning"), protocol.tenant, project),
        )
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s "
            "AND application_project_id=%s AND role_id='run-operator'",
            (protocol.tenant, project),
        )
    # Project administration still permits metadata but grants no catalog content.
    assert (
        protocol.client.get(f"/v1/tenants/{protocol.tenant}/projects/{project}").status_code == 200
    )
    assert protocol.client.get(url, params={"cursor": cursor}).status_code == 403
    assert protocol.client.get(url).status_code == 403
