"""Real HTTPS/PostgreSQL inert drafts; approval/grant setup is fixture-only.

No provider calls, credential custody or model readiness are part of these trials.
The owned loopback server and database use existing product admission/migrations.
"""

import base64
import importlib.util
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb

from ai_support.api import create_app
from ai_support.contracts import ContractRegistry
from ai_support.db.migrate import migrate
from ai_support.model_configurations.policy import candidate_digest, digest

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]


def load_fixture(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fixture = load_fixture("model_configuration_fixture", ROOT / "tests/fixtures/foundation.py")
inputs = load_fixture(
    "model_configuration_inputs", ROOT / "tests/unit/test_project_model_configurations.py"
)


def scoped(db, protocol, project=None):
    db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
    db.execute("SELECT set_config('aep.project_id',%s,true)", (project or protocol.project,))


def grant(protocol, role):
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
            (protocol.tenant, uuid.uuid4().hex, protocol.group, role, protocol.project),
        )


def revoke(protocol, role):
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE role_id=%s AND application_project_id=%s",
            (role, protocol.project),
        )


@pytest.fixture(scope="module")
def database():
    with fixture.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database, monkeypatch, request):
    configured = getattr(request, "param", True)
    result = fixture.ProtocolFixture(database)
    result.project = "model-project-" + uuid.uuid4().hex
    protected_file = fixture.protected_file

    def configure(path, content):
        if path.name == "server.json":
            config = json.loads(content)
            profile, approvals = inputs.startup(
                result.tenant, result.project, config["settings"]["public_origin"]
            )
            config["settings"]["deployment_profile"] = profile
            if configured:
                config["settings"]["model_configuration_approvals"] = approvals
            result.startup_profile, result.approvals = profile, approvals
            content = json.dumps(config).encode()
            # Explicit fixture provisioning, completed before product requests.
            with database.connect() as db:
                scoped(db, result)
                record = {
                    "tenant_id": result.tenant,
                    "application_project_id": result.project,
                    "display_name": "Model draft fixture",
                    "status": "provisioning",
                    "revision": 1,
                    "authorization_revision": 1,
                    "creation_receipt_id": "fixture-receipt",
                    "execution_binding_id": None,
                    "blocking_codes": [],
                }
                ContractRegistry().validate("AccessProject", record)
                db.execute(
                    "INSERT INTO aep.access_projects VALUES (%s,%s,%s)",
                    (result.tenant, result.project, Jsonb(record)),
                )
            grant(result, "model-administrator")
        return protected_file(path, content)

    monkeypatch.setattr(fixture, "protected_file", configure)
    with result:
        assert result.login()[0].status_code == 303
        result.session = result.client.get(
            "/v1/session", params={"application_project_id": result.project}
        ).json()
        result.base = f"/v1/tenants/{result.tenant}/projects/{result.project}/model-configurations"
        result.connection_base = result.base.replace("model-configurations", "model-connections")
        yield result


def post(protocol, path, body, headers=None):
    return protocol.client.post(
        path, json=body, headers=headers or protocol.headers(protocol.session)
    )


def connection_settings(name="Connection"):
    return {
        "name": name,
        "environment_id": "environment",
        "provider_profile_id": "provider",
        "provider_metadata": {
            "kind": "managed",
            "region": "region",
            "provider_project_ref": "project",
            "billing_owner_ref": "billing",
        },
    }


def connection(protocol, **changes):
    value = {**connection_settings(), **changes}
    result = post(protocol, protocol.connection_base, {"settings": value})
    assert result.status_code == 201
    return result.json(), result.headers["location"]


def create(protocol, connection_id=None, headers=None, **changes):
    if connection_id is None:
        connection_id = connection(protocol)[0]["connection_id"]
    return post(
        protocol,
        protocol.base,
        {
            "environment_id": "environment",
            "settings": {**inputs.settings(connection_id), **changes},
        },
        headers,
    )


def effects(protocol):
    return {
        table: protocol.database.observe(
            "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (protocol.tenant,)
        )[0][0]
        for table in (
            "project_model_configurations",
            "project_model_revisions",
            "idempotency_requests",
            "commands",
        )
    }


def test_exact_source_pinned_draft_crud_and_replay(protocol):
    link, _ = connection(protocol)
    headers = protocol.headers(protocol.session)
    first = create(protocol, link["connection_id"], headers)
    assert first.status_code == 200
    value = first.json()
    assert value["revision"] == 1 and value["state"] == "draft"
    assert value["blocking_codes"] == ["configuration_not_checked"]
    assert value["active_revision"] is None and value["credential_generation"] is None
    assert value["supported_settings"]["max_output_tokens"] is None
    assert value["cache_options"]["capability_digest"] is None
    assert value["cache_options"]["options"] == []
    assert "source_pins" not in value and "endpoint" not in first.text
    ContractRegistry().validate("ProjectModelConfiguration", value)
    stored = protocol.database.observe(
        "SELECT source_pins,requires_credentials_manage FROM aep.project_model_revisions WHERE tenant_id=%s",
        (protocol.tenant,),
    )
    pins, required = stored[0]
    assert required is False and pins["connection_revision"] == 1
    assert pins["approval_policy_sha256"] == digest(protocol.approvals)
    assert pins["deployment_profile_sha256"] == digest(protocol.startup_profile)
    assert value["candidate_digest"] == candidate_digest(
        tenant=protocol.tenant,
        project=protocol.project,
        environment="environment",
        settings=value["settings"],
        pins=pins,
    )
    assert create(protocol, link["connection_id"], headers).json() == value
    assert create(protocol, link["connection_id"], headers, max_output_tokens=99).status_code == 409
    assert protocol.client.get(first.headers["location"]).json() == value
    assert protocol.client.get(protocol.base).json()["items"] == [value]


def test_changed_binding_requires_credentials_and_original_replay_classification(protocol):
    first_connection, _ = connection(protocol)
    second_connection, _ = connection(protocol)
    created = create(protocol, first_connection["connection_id"])
    path = created.headers["location"] + "/revisions"
    value = {
        "expected_revision": 1,
        "settings": inputs.settings(second_connection["connection_id"]),
    }
    headers = protocol.headers(protocol.session)
    before = effects(protocol)
    assert post(protocol, path, value, headers).status_code == 403
    assert effects(protocol) == before
    grant(protocol, "credential-administrator")
    second = post(protocol, path, value, headers)
    assert second.status_code == 200 and second.json()["revision"] == 2
    third = post(
        protocol,
        path,
        {"expected_revision": 2, "settings": {**value["settings"], "max_output_tokens": 99}},
    )
    assert third.status_code == 200
    revoke(protocol, "credential-administrator")
    before = effects(protocol)
    # Today's head has the new binding; original transition 1->2 still required authority.
    assert post(protocol, path, value, headers).status_code == 403
    assert effects(protocol) == before
    grant(protocol, "credential-administrator")
    assert post(protocol, path, value, headers).json() == second.json()
    assert protocol.client.get(created.headers["location"]).json() == third.json()
    classifications = protocol.database.observe(
        "SELECT revision,requires_credentials_manage FROM aep.project_model_revisions WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    )
    assert classifications == [(1, False), (2, True), (3, False)]


def test_name_only_connection_revision_changes_pin_without_credential_permission(protocol):
    link, location = connection(protocol)
    first = create(protocol, link["connection_id"])
    grant(protocol, "credential-administrator")
    renamed = post(
        protocol,
        location + "/revisions",
        {"expected_revision": 1, "settings": connection_settings("Renamed")},
    )
    assert renamed.status_code == 200
    revoke(protocol, "credential-administrator")
    second = post(
        protocol,
        first.headers["location"] + "/revisions",
        {"expected_revision": 1, "settings": first.json()["settings"]},
    )
    assert second.status_code == 200
    assert second.json()["settings"] == first.json()["settings"]
    assert second.json()["candidate_digest"] != first.json()["candidate_digest"]
    pins = protocol.database.observe(
        "SELECT source_pins,requires_credentials_manage FROM aep.project_model_revisions WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    )
    assert [p[0]["connection_revision"] for p in pins] == [1, 2]
    assert pins[0][0]["effective_binding_sha256"] == pins[1][0]["effective_binding_sha256"]
    assert [p[1] for p in pins] == [False, False]


@pytest.mark.parametrize(
    "field,value,status",
    [
        ("provider_revision", "wrong", 422),
        ("max_output_tokens", 101, 422),
        ("max_cost_microunits", 21, 422),
        ("deadline_seconds", 31, 422),
        ("max_output_tokens", 1.0, 422),
        ("connection_grant_id", "tenant-grant", 422),
        ("model_profile_id", "foreign", 403),
        ("purpose", "memory", 403),
        ("connection_id", "foreign", 404),
    ],
)
def test_invalid_candidate_is_atomic_and_redacted(protocol, field, value, status):
    link, _ = connection(protocol)
    before = effects(protocol)
    result = (
        create(protocol, value)
        if field == "connection_id"
        else create(protocol, link["connection_id"], **{field: value})
    )
    assert result.status_code == status
    assert effects(protocol) == before
    assert result.json()["code"] in ("invalid_input", "forbidden", "not_found")
    assert "provider_revision" not in result.text


@pytest.mark.parametrize("field", ["environment_id", "provider_profile_id"])
def test_connection_environment_and_provider_must_match(protocol, field):
    link, _ = connection(protocol, **{field: "different"})
    before = effects(protocol)
    assert create(protocol, link["connection_id"]).status_code == 422
    assert effects(protocol) == before


def seed_synthetic_active_load(db, protocol, configuration):
    """Constraint fixture only; no genuine registration, publication or activation proof."""
    identity = uuid.uuid4().hex
    environment = configuration["environment_id"]
    db.execute(
        "INSERT INTO aep.lifecycle_registrations "
        "(registration_id,certificate_sha256,deployment_id,environment_id,service_role,"
        "instance_id,revision,certificate_not_before,certificate_not_after,registered_at,"
        "expires_at,revoked_at) VALUES "
        "(%s,%s,%s,%s,'model-gateway',%s,1,clock_timestamp()-interval '1 minute',"
        "clock_timestamp()+interval '1 hour',clock_timestamp(),"
        "clock_timestamp()+interval '30 minutes',NULL)",
        (identity, identity * 2, identity, environment, identity),
    )
    db.execute(
        "INSERT INTO aep.model_gateway_boot_history "
        "(deployment_id,environment_id,boot_epoch,boot_id,registration_id,designation_revision) "
        "VALUES(%s,%s,1,%s,%s,1)",
        (identity, environment, identity, identity),
    )
    db.execute(
        "INSERT INTO aep.model_gateway_loads "
        "(deployment_id,environment_id,load_id,pending_publication_id,registration_id,"
        "designation_revision,boot_epoch,boot_id,load_generation,record,canonical_bytes,"
        "record_sha256,issued_at,expires_at) VALUES "
        "(%s,%s,%s,%s,%s,1,1,%s,1,'{}',%s,%s,clock_timestamp(),"
        "clock_timestamp()+interval '10 minutes')",
        (identity, environment, identity, identity, identity, identity, b"{}", digest({})),
    )
    db.execute(
        "INSERT INTO aep.model_gateway_load_heads "
        "(deployment_id,environment_id,tenant_id,application_project_id,configuration_id,"
        "load_generation,active_load_id,configuration_revision) VALUES(%s,%s,%s,%s,%s,1,%s,1)",
        (
            identity,
            environment,
            protocol.tenant,
            protocol.project,
            configuration["configuration_id"],
            identity,
        ),
    )


def test_concurrent_same_key_cas_and_active_predecessor(protocol):
    link, _ = connection(protocol)
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(
            pool.map(lambda _: create(protocol, link["connection_id"], headers), range(2))
        )
    assert [r.status_code for r in result] == [200, 200]
    assert result[0].json() == result[1].json()
    first, location = result[0].json(), result[0].headers["location"]
    # SYNTHETIC predecessor setup pairs both deferred M36 keys in one transaction.
    # It provides no actual gateway load, publication or activation qualification.
    with protocol.database.connect() as db:
        scoped(db, protocol)
        seed_synthetic_active_load(db, protocol, first)
        db.execute(
            "UPDATE aep.project_model_configurations SET active_revision=1,credential_generation=5,state='active' WHERE configuration_id=%s",
            (first["configuration_id"],),
        )
    body = {"expected_revision": 1, "settings": {**first["settings"], "max_output_tokens": 99}}
    revision_headers = [protocol.headers(protocol.session) for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(
                lambda headers: post(protocol, location + "/revisions", body, headers),
                revision_headers,
            )
        )
    assert sorted(r.status_code for r in responses) == [200, 409]
    current = protocol.client.get(location).json()
    assert current["revision"] == 2 and current["active_revision"] == 1
    assert current["credential_generation"] == 5 and current["state"] == "draft"
    accepted = next(i for i, response in enumerate(responses) if response.status_code == 200)
    assert responses[accepted].json() == current
    assert (
        post(protocol, location + "/revisions", body, revision_headers[accepted]).json() == current
    )
    assert create(protocol, link["connection_id"], headers).json() == first
    assert protocol.database.observe(
        "SELECT revision,settings->>'max_output_tokens' FROM aep.project_model_revisions WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    ) == [(1, "100"), (2, "99")]


def test_failed_head_write_rolls_back_candidate_and_receipt(protocol):
    link, _ = connection(protocol)
    before = effects(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_model_config_head() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'fixture failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_model_config_head BEFORE INSERT ON aep.project_model_configurations FOR EACH ROW EXECUTE FUNCTION aep.reject_model_config_head()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert create(protocol, link["connection_id"], headers).status_code == 500
        assert effects(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_model_config_head ON aep.project_model_configurations")
            db.execute("DROP FUNCTION aep.reject_model_config_head()")
    assert create(protocol, link["connection_id"], headers).status_code == 200


@pytest.mark.parametrize("protocol", [False], indirect=True)
def test_missing_approval_follows_current_authority(protocol):
    link, _ = connection(protocol)
    assert create(protocol, link["connection_id"]).status_code == 503
    assert protocol.client.get(protocol.base).json() == {"items": [], "next_cursor": None}
    revoke(protocol, "model-administrator")
    grant(protocol, "user")
    assert create(protocol, link["connection_id"]).status_code == 403


def test_saved_draft_readable_after_approval_removed(protocol):
    created = create(protocol)
    config = json.loads((protocol.directory / "server.json").read_text())["settings"]
    config["model_configuration_approvals"] = None
    config["session_secret"] = base64.b64decode(config["session_secret"])
    # A second local API instance uses the same legitimate persisted session;
    # removing startup approval is fixture setup, not a product transition.
    with TestClient(
        create_app(config, cancel_event=threading.Event()),
        base_url=protocol.origin,
        cookies=protocol.client.cookies.jar,
    ) as client:
        assert client.get(created.headers["location"]).json() == created.json()
        assert client.get(protocol.base).json()["items"] == [created.json()]
        assert (
            client.post(
                protocol.base,
                json={"environment_id": "environment", "settings": created.json()["settings"]},
                headers=protocol.headers(protocol.session),
            ).status_code
            == 503
        )


def test_current_auth_scope_csrf_contract_and_logout_gate_replay(protocol):
    link, _ = connection(protocol)
    headers = protocol.headers(protocol.session)
    created = create(protocol, link["connection_id"], headers)
    assert (
        protocol.client.get(created.headers["location"], headers={"Cookie": ""}).status_code == 401
    )
    assert (
        protocol.client.get(
            protocol.base.replace(protocol.tenant, protocol.other_tenant)
        ).status_code
        == 404
    )
    assert (
        protocol.client.get(protocol.base.replace(protocol.project, "foreign-project")).status_code
        == 404
    )
    assert (
        create(
            protocol,
            link["connection_id"],
            {**headers, "Origin": "https://foreign.example.invalid"},
        ).status_code
        == 403
    )
    assert (
        create(protocol, link["connection_id"], {**headers, "X-CSRF-Token": "wrong"}).status_code
        == 403
    )
    assert (
        create(
            protocol, link["connection_id"], {**headers, "X-AEP-Contract-Identity": "0" * 64}
        ).status_code
        == 409
    )
    revoke(protocol, "model-administrator")
    grant(protocol, "user")
    assert create(protocol, link["connection_id"], headers).status_code == 403
    grant(protocol, "model-administrator")
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',%s) WHERE application_project_id=%s",
            (Jsonb("suspended"), protocol.project),
        )
    assert create(protocol, link["connection_id"], headers).status_code == 403
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}',%s) WHERE application_project_id=%s",
            (Jsonb("provisioning"), protocol.project),
        )
    logout = protocol.client.post("/auth/logout", headers=protocol.headers(protocol.session))
    assert logout.status_code == 303
    assert create(protocol, link["connection_id"], headers).status_code == 401


def test_bounded_pagination_and_scope_bound_cursor(protocol):
    link, _ = connection(protocol)
    expected = {
        create(protocol, link["connection_id"]).json()["configuration_id"] for _ in range(7)
    }
    seen, cursor = set(), None
    for _ in range(4):
        result = protocol.client.get(
            protocol.base, params={"limit": 2, **({"cursor": cursor} if cursor else {})}
        )
        assert result.status_code == 200 and len(result.content) <= 1024 * 1024
        page = result.json()
        seen.update(row["configuration_id"] for row in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == expected and cursor is None
    cursor = protocol.client.get(protocol.base, params={"limit": 1}).json()["next_cursor"]
    assert (
        protocol.client.get(protocol.connection_base, params={"cursor": cursor}).status_code == 400
    )
    grant(protocol, "credential-administrator")
    assert protocol.client.get(protocol.base, params={"cursor": cursor}).status_code == 400
    for query in ("limit=101", "limit=0", "limit=1&limit=2", "unexpected=1"):
        assert protocol.client.get(protocol.base + "?" + query).status_code == 400


def test_migration_idempotency_rls_immutability_and_connection_fk(protocol):
    created = create(protocol)
    assert created.status_code == 200
    migrate(protocol.database.migration_urls, protocol.database.bindings)
    names = ("project_model_configurations", "project_model_revisions")
    assert protocol.database.observe(
        "SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class WHERE relname=ANY(%s) ORDER BY relname",
        (list(names),),
    ) == [(name, True, True) for name in names]
    for table in names:
        with protocol.database.connect(runtime=True) as db:
            assert db.execute("SELECT count(*) FROM aep." + table).fetchone() == (0,)
            scoped(db, protocol, "foreign-project")
            assert db.execute("SELECT count(*) FROM aep." + table).fetchone() == (0,)
    for statement in (
        "UPDATE aep.project_model_revisions SET candidate_digest=candidate_digest",
        "DELETE FROM aep.project_model_revisions",
        "DELETE FROM aep.project_model_configurations",
    ):
        with protocol.database.connect(runtime=True) as db:
            scoped(db, protocol)
            with pytest.raises(InsufficientPrivilege):
                db.execute(statement)
    columns = "tenant_id,application_project_id,configuration_id,revision,settings,candidate_digest,source_pins,requires_credentials_manage,connection_id,connection_revision"
    row = protocol.database.observe(
        "SELECT " + columns + " FROM aep.project_model_revisions WHERE tenant_id=%s",
        (protocol.tenant,),
    )[0]
    for mismatch in ("connection", "pins"):
        candidate = list(row)
        candidate[2] = uuid.uuid4().hex
        candidate[4], candidate[6] = Jsonb(candidate[4]), Jsonb(candidate[6])
        if mismatch == "connection":
            candidate[8] = "foreign"
        else:
            candidate[9] = 2
        with protocol.database.connect(runtime=True) as db:
            scoped(db, protocol)
            with pytest.raises(CheckViolation):
                db.execute(
                    "INSERT INTO aep.project_model_revisions ("
                    + columns
                    + ") VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    candidate,
                )
    candidate = list(row)
    candidate[2], candidate[9] = uuid.uuid4().hex, 2
    candidate[6] = {**candidate[6], "connection_revision": 2}
    candidate[4], candidate[6] = Jsonb(candidate[4]), Jsonb(candidate[6])
    with protocol.database.connect(runtime=True) as db:
        scoped(db, protocol)
        with pytest.raises(ForeignKeyViolation):
            db.execute(
                "INSERT INTO aep.project_model_revisions ("
                + columns
                + ") VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                candidate,
            )


def test_connection_lock_wait_keeps_session_bootstrap_responsive(protocol):
    link, location = connection(protocol)
    grant(protocol, "credential-administrator")
    with ThreadPoolExecutor(max_workers=2) as executor:
        with protocol.database.connect(runtime=True) as blocker:
            scoped(blocker, protocol)
            blocker.execute(
                "SELECT revision FROM aep.model_connections WHERE connection_id=%s FOR UPDATE",
                (link["connection_id"],),
            ).fetchone()
            pending = executor.submit(create, protocol, link["connection_id"])
            deadline = time.monotonic() + 5
            while not protocol.database.observe(
                "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                (blocker.info.backend_pid,),
            )[0][0]:
                assert time.monotonic() < deadline
                time.sleep(0.01)
            bootstrap = executor.submit(protocol.client.get, "/v1/session")
            assert bootstrap.result(timeout=2).status_code == 200
            assert not pending.done()
            blocker.rollback()
        assert pending.result(timeout=5).status_code == 200


@pytest.mark.parametrize("field", ["max_output_tokens", "max_cost_microunits", "deadline_seconds"])
def test_integral_float_cannot_alias_an_admitted_integer_request(protocol, field):
    link, _ = connection(protocol)
    headers = protocol.headers(protocol.session)
    original = create(protocol, link["connection_id"], headers)
    assert original.status_code == 200
    value = {"environment_id": "environment", "settings": original.json()["settings"]}
    value["settings"][field] = float(value["settings"][field])
    before = effects(protocol)
    replay = post(protocol, protocol.base, value, headers)
    assert replay.status_code == 422
    assert effects(protocol) == before


def test_foreign_project_connection_is_not_admitted(protocol):
    project_result = post(
        protocol, f"/v1/tenants/{protocol.tenant}/projects", {"display_name": "Other model scope"}
    )
    assert project_result.status_code == 202
    project = project_result.json()["application_project_id"]
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'model-administrator',%s,1)",
            (protocol.tenant, uuid.uuid4().hex, protocol.group, project),
        )
    other_path = protocol.connection_base.replace(protocol.project, project)
    link = post(protocol, other_path, {"settings": connection_settings()})
    assert link.status_code == 201
    before = effects(protocol)
    rejected = create(protocol, link.json()["connection_id"])
    assert rejected.status_code == 404
    assert effects(protocol) == before


def test_large_page_is_byte_bounded(protocol):
    link, _ = connection(protocol)
    expected = {
        create(protocol, link["connection_id"]).json()["configuration_id"] for _ in range(7)
    }
    # Large diagnostic metadata is fixture setup; it proves response bounds only.
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.project_model_configurations SET blocking_codes=%s",
            (Jsonb([f"{i:03}" + "🌱" * 509 for i in range(100)]),),
        )
    seen, cursor = set(), None
    for _ in range(3):
        response = protocol.client.get(
            protocol.base, params={"limit": 100, **({"cursor": cursor} if cursor else {})}
        )
        assert response.status_code == 200 and len(response.content) <= 1024 * 1024
        page = response.json()
        assert len(page["items"]) < 7
        seen.update(row["configuration_id"] for row in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == expected and cursor is None


def test_disabled_source_refuses_configuration_create_and_revision_without_effects(protocol):
    link, path = connection(protocol)
    created = create(protocol, link["connection_id"])
    assert created.status_code == 200
    record = created.json()
    result = post(
        protocol,
        path + "/disable",
        {"expected_revision": link["revision"], "candidate_digest": link["candidate_digest"]},
    )
    assert result.status_code == 202
    before = effects(protocol)
    assert create(protocol, link["connection_id"]).status_code == 409
    assert (
        post(
            protocol,
            created.headers["location"] + "/revisions",
            {"expected_revision": record["revision"], "settings": record["settings"]},
        ).status_code
        == 409
    )
    assert effects(protocol) == before
    assert protocol.client.get(created.headers["location"]).json() == record
