"""Real HTTPS/PostgreSQL choices and draft-intent boundary.

Startup profile injection and SQL grant/status changes are explicit fixture setup.
GET choices and POST inert drafts are the observed product workflows. Neither
the fixture input nor these trials authenticate an active deployment revision.
"""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from psycopg.types.json import Jsonb

from ai_support.contracts import ContractRegistry, canonical_json

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "authoring_fixture", ROOT / "tests/fixtures/foundation.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture(scope="module")
def database():
    with fixture.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database, monkeypatch, request):
    configured = getattr(request, "param", True)
    protected_file = fixture.protected_file
    retained = {}

    def configure(path, content):
        if path.name == "server.json" and configured:
            config = json.loads(content)
            domain = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())
            profile = next(
                row["value"]
                for row in domain["fixtures"]
                if row["name"] == "DeploymentProfile-valid"
            )
            profile["spec"]["public_origin"] = config["settings"]["public_origin"]
            if configured == "lowered_distributed":
                policy = profile["spec"]["distributed_execution"]
                policy.update(dict.fromkeys(policy, 1))
                policy.update(max_pending_runs_per_tenant=2, max_pending_runs_global=3)
            config["settings"]["deployment_profile"] = profile
            retained["profile"] = profile
            content = json.dumps(config).encode()
        return protected_file(path, content)

    monkeypatch.setattr(fixture, "protected_file", configure)
    with fixture.ProtocolFixture(database) as result:
        assert result.login()[0].status_code == 303
        result.startup_profile = retained.get("profile")
        yield result


def create_project(protocol):
    session = protocol.client.get("/v1/session").json()
    response = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Authoring choices"},
        headers=protocol.headers(session),
    )
    assert response.status_code == 202
    project = response.json()["application_project_id"]
    # Project creation does not grant the AEP catalog category. This fixture
    # grants read access without agent authoring authority.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        assigned = db.execute(
            "INSERT INTO aep.role_assignments "
            "(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) "
            "SELECT tenant_id,'authoring-reader-' || application_project_id,group_id,"
            "'run-operator',application_project_id,1 FROM aep.role_assignments "
            "WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
            (protocol.tenant, project),
        )
        assert assigned.rowcount == 1
    return project


def path(protocol, project):
    return f"/v1/tenants/{protocol.tenant}/projects/{project}/agent-authoring-options"


def effects(protocol):
    return {
        table: protocol.database.observe(
            "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (protocol.tenant,)
        )
        for table in (
            "commands",
            "idempotency_requests",
            "model_connections",
            "agent_definitions",
        )
    }


@pytest.mark.parametrize("protocol", ["lowered_distributed"], indirect=True)
def test_options_have_exact_scope_digests_and_no_mutation_effects(protocol):
    first, second = create_project(protocol), create_project(protocol)
    before = effects(protocol)
    response = protocol.client.get(path(protocol, first))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert len(response.headers["x-request-id"]) == 32
    result = response.json()
    ContractRegistry().validate("AgentAuthoringOptions", result)
    assert result["tenant_id"] == protocol.tenant
    assert result["application_project_id"] == first
    assert result["source"] == "startup_configuration"
    assert result["release_id"] == "foundation-fixture"
    assert result["qualified_for_runtime"] is False
    assert (
        result["deployment_profile_sha256"]
        == hashlib.sha256(canonical_json(protocol.startup_profile)).hexdigest()
    )
    assert (
        result["projection_sha256"]
        == hashlib.sha256(
            canonical_json(
                {key: value for key, value in result.items() if key != "projection_sha256"}
            )
        ).hexdigest()
    )
    assert set(result["resource_profiles"][0]) == {"profile_id", "requests", "limits"}
    assert len(result["resource_profiles"]) == 1
    other = protocol.client.get(path(protocol, second)).json()
    assert other["projection_sha256"] != result["projection_sha256"]
    assert other["deployment_profile_sha256"] == result["deployment_profile_sha256"]
    for query in ("limit=1", "cursor=unused", "unknown=1", "limit=1&limit=2"):
        assert protocol.client.get(path(protocol, first) + "?" + query).status_code == 400
    assert effects(protocol) == before


@pytest.mark.parametrize("protocol", [True, False], indirect=True)
def test_current_authority_precedes_available_or_missing_configuration(protocol):
    project = create_project(protocol)
    url = path(protocol, project)
    assert protocol.client.get(url).status_code == (200 if protocol.startup_profile else 503)
    assert protocol.client.get(url, headers={"Cookie": ""}).status_code == 401
    assert protocol.client.get(path(protocol, "foreign-project")).status_code == 404
    assert (
        protocol.client.get(url.replace(protocol.tenant, protocol.other_tenant)).status_code == 404
    )
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',%s) "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (Jsonb("suspended"), protocol.tenant, project),
        )
    assert protocol.client.get(url).status_code == 403
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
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
    assert protocol.client.get(url).status_code == 403


@pytest.mark.parametrize("protocol", [False], indirect=True)
def test_absent_choices_do_not_gate_incomplete_draft_persistence(protocol):
    project = create_project(protocol)
    assert protocol.client.get(path(protocol, project)).status_code == 503
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "INSERT INTO aep.role_assignments "
            "(tenant_id,assignment_id,group_id,role_id,application_project_id,revision) "
            "SELECT tenant_id,'authoring-draft',group_id,'project-agent-administrator',"
            "application_project_id,1 FROM aep.role_assignments "
            "WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
            (protocol.tenant, project),
        )
    session = protocol.client.get("/v1/session", params={"application_project_id": project}).json()
    platform = json.loads((ROOT / "docs/contracts/fixtures/platform.json").read_text())
    settings = next(
        row["value"] for row in platform["schemas"] if row["name"] == "general-agent-settings"
    )
    settings.update(
        resource_profile_id="unresolved-resource", budget_profile_id="unresolved-budget"
    )
    response = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects/{project}/agents",
        json={"settings": settings},
        headers=protocol.headers(session),
    )
    assert response.status_code == 201
    result = response.json()
    assert result["settings"] == settings
    assert result["state"] == "draft" and result["active_revision"] is None
    assert result["blocking_codes"] == ["configuration_not_checked"]
    assert protocol.database.observe(
        "SELECT state,active_revision FROM aep.agent_definition_heads WHERE tenant_id=%s "
        "AND application_project_id=%s",
        (protocol.tenant, project),
    ) == [("draft", None)]
