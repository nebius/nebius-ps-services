"""Real PostgreSQL/API admission; Secret custody is a declared controlled fixture."""

import base64
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg.errors import InsufficientPrivilege
from tests.fixtures.lifecycle_identity import Issuer
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material
from tests.integration.backend.test_credential_connections import ObservedDatabase
from tests.integration.backend.test_model_connection_drafts import grant, revoke
from tests.integration.backend.test_model_connection_drafts import protocol as protocol
from tests.integration.backend.test_model_connection_drafts import settings as model_settings
from tests.integration.backend.test_model_credentials import SecretTransport, stage, unread_body
from tests.unit.test_model_credential_policy import startup

from ai_support import api
from ai_support.model_connections.credential_policy import hash_document

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database(record_testsuite_property):
    with ObservedDatabase() as result:
        record_testsuite_property("catalog_database_container", result.container_id)
        record_testsuite_property("catalog_fixture_directory", str(result.directory))
        for volume in result.volume_ids:
            record_testsuite_property("catalog_database_volume", volume)
        yield result


@pytest.fixture
def trial(protocol, monkeypatch, tmp_path):
    created = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Catalog admission"},
        headers=protocol.headers(protocol.session),
    )
    assert created.status_code == 202
    project = created.json()["application_project_id"]
    grant(protocol, "model-administrator", project)
    grant(protocol, "credential-administrator", project)
    transport = SecretTransport()
    constructor = api.KubernetesCredentialResolver
    monkeypatch.setattr(
        api,
        "KubernetesCredentialResolver",
        lambda config: constructor(config, transport=httpx.MockTransport(transport.handle)),
    )
    settings = json.loads((protocol.directory / "server.json").read_text())["settings"]
    settings["session_secret"] = base64.b64decode(settings["session_secret"])
    deployment, approvals = startup(protocol.tenant, project, protocol.origin)
    deployment["spec"]["services"][-1]["endpoint"] = "https://model.example.invalid/v1/"
    approvals["deployment_profile_sha256"] = hash_document(deployment)
    catalog = {
        "schema_version": 1,
        "deployment_profile_sha256": hash_document(deployment),
        "ca_pem": Issuer(tmp_path).path.read_text(),
        "approvals": [
            {
                "tenant_id": protocol.tenant,
                "application_project_id": project,
                "environment_id": "environment",
                "provider_profile_id": "provider",
                "model_service_binding_id": "model-staging",
                "provider_project_id": "aiproject-fixture",
                "deadline_seconds": 10,
                "max_response_bytes": 10000,
                "max_models": 100,
                "max_pending_checks": 1,
            }
        ],
    }
    settings.update(
        deployment_profile=deployment,
        model_credential_approvals=approvals,
        model_catalog_approvals=catalog,
    )
    with TestClient(
        api.create_app(settings, cancel_event=threading.Event()),
        base_url=protocol.origin,
        follow_redirects=False,
    ) as client:
        client.cookies.update(protocol.client.cookies)
        session = client.get("/v1/session", params={"application_project_id": project}).json()
        base = f"/v1/tenants/{protocol.tenant}/projects/{project}/model-connections"
        value = model_settings()
        value.update(environment_id="environment", provider_profile_id="provider")
        created = client.post(base, json={"settings": value}, headers=protocol.headers(session))
        assert created.status_code == 201
        result = SimpleNamespace(
            protocol=protocol,
            project=project,
            client=client,
            session=session,
            transport=transport,
            record=created.json(),
            path=created.headers["location"],
            settings=settings,
        )
        staged = stage(result, headers=protocol.headers(session))
        assert staged.status_code == 202 and staged.json()["state"] == "succeeded"
        result.staged = staged.json()
        yield result


def command(trial):
    return {
        "expected_revision": trial.record["revision"],
        "candidate_digest": trial.record["candidate_digest"],
        "credential_operation_id": trial.staged["operation_id"],
    }


def check(trial, *, value=None, headers=None):
    return trial.client.post(
        trial.path + "/credentials/catalog-checks",
        json=value if value is not None else command(trial),
        headers=headers or trial.protocol.headers(trial.session),
    )


def observations(trial):
    return trial.protocol.database.observe(
        "SELECT state,finished,record FROM aep.model_catalog_checks WHERE tenant_id=%s",
        (trial.protocol.tenant,),
    )


def test_admission_replay_and_database_only_recovery_preserve_staging(trial):
    before = trial.client.get(trial.path).json()
    headers = trial.protocol.headers(trial.session)
    response = check(trial, headers=headers)
    assert response.status_code == 202
    result = response.json()
    assert result["kind"] == "catalog_check" and result["state"] == "accepted"
    assert result["catalog_observation"] is None
    assert result["catalog_source_operation_id"] == trial.staged["operation_id"]
    assert result["staged_credential_generation"] == 1
    assert check(trial, headers=headers).json() == result
    assert trial.client.get(response.headers["location"]).json() == result
    lookup = trial.client.get(
        trial.path + "/credentials/catalog-checks/" + headers["Idempotency-Key"]
    )
    assert lookup.status_code == 200 and lookup.json() == result
    assert observations(trial) == [("accepted", False, result)]
    assert trial.client.get(trial.path).json() == before
    assert [method for method, _ in trial.transport.calls] == ["POST"]
    assert trial.protocol.database.observe("SELECT count(*) FROM aep.model_catalog_claims") == [
        (0,)
    ]
    assert trial.protocol.database.observe(
        "SELECT status,custody_held FROM aep.model_credentials WHERE tenant_id=%s",
        (trial.protocol.tenant,),
    ) == [("staged", True)]


def test_concurrent_same_key_has_one_admission_and_new_key_retains_owner(trial):
    headers = trial.protocol.headers(trial.session)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: check(trial, headers=headers), range(2)))
    assert [row.status_code for row in results] == [202, 202]
    assert results[0].json() == results[1].json()
    rejected = check(trial)
    assert rejected.status_code == 409
    assert rejected.headers["location"] == results[0].headers["location"]
    assert len(observations(trial)) == 1
    assert len(trial.transport.calls) == 1


@pytest.mark.parametrize("case", ["models", "credentials", "csrf", "origin", "identity"])
def test_both_permissions_and_headers_precede_body(trial, case):
    headers = trial.protocol.headers(trial.session)
    if case == "models":
        revoke(trial.protocol, "model-administrator")
    elif case == "credentials":
        revoke(trial.protocol, "credential-administrator")
    elif case == "csrf":
        headers["X-CSRF-Token"] = "wrong"
    elif case == "origin":
        headers["Origin"] = "https://other.example.invalid"
    elif case == "identity":
        headers["X-AEP-Contract-Identity"] = "0" * 64
    response = trial.client.post(
        trial.path + "/credentials/catalog-checks",
        content=unread_body(),
        headers={**headers, "content-type": "application/json"},
    )
    assert response.status_code == (409 if case == "identity" else 403)
    assert observations(trial) == [] and len(trial.transport.calls) == 1


@pytest.mark.parametrize("case", ["revision", "digest", "operation", "float", "endpoint", "secret"])
def test_stale_or_caller_controlled_inputs_create_no_command(trial, case):
    value = command(trial)
    if case == "revision":
        value["expected_revision"] += 1
    elif case == "digest":
        value["candidate_digest"] = "0" * 64
    elif case == "operation":
        value["credential_operation_id"] = "unknown-operation"
    elif case == "float":
        value["expected_revision"] = 1.0
    elif case == "endpoint":
        value["endpoint"] = "https://other.example.invalid/v1/models"
    elif case == "secret":
        value["secret_value"] = "must-never-be-accepted"
    response = check(trial, value=value)
    assert response.status_code == {"revision": 409, "digest": 409, "operation": 404}.get(case, 422)
    assert observations(trial) == [] and len(trial.transport.calls) == 1


@pytest.mark.parametrize("role", ["model-administrator", "credential-administrator"])
def test_operation_reads_require_both_current_permissions(trial, role):
    response = check(trial)
    assert response.status_code == 202
    revoke(trial.protocol, role)
    assert trial.client.get(response.headers["location"]).status_code == 403
    assert len(trial.transport.calls) == 1


def test_runtime_cannot_dispatch_or_inspect_claims_and_scope_is_forced(trial):
    assert check(trial).status_code == 202
    database = trial.protocol.database
    with database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (trial.protocol.tenant,))
        assert db.execute("SELECT count(*) FROM aep.model_catalog_checks").fetchone() == (0,)
        db.execute("SELECT set_config('aep.project_id',%s,true)", (trial.project,))
        assert db.execute("SELECT count(*) FROM aep.model_catalog_checks").fetchone() == (1,)
        for statement in (
            "UPDATE aep.model_catalog_checks SET state='dispatched'",
            "DELETE FROM aep.model_catalog_checks",
            "SELECT * FROM aep.model_catalog_claims",
            "INSERT INTO aep.model_catalog_claims DEFAULT VALUES",
        ):
            with pytest.raises(InsufficientPrivilege), db.transaction():
                db.execute(statement)
        db.execute("SELECT set_config('aep.project_id','other-project',true)")
        assert db.execute("SELECT count(*) FROM aep.model_catalog_checks").fetchone() == (0,)
