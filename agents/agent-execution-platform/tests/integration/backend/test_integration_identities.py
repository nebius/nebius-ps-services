"""Actual HTTPS/PG identity intent persistence; grants and faults are fixture setup."""

import hashlib
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.migrate import migrate

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "identity_fixture", ROOT / "tests/fixtures/foundation.py"
)
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


@pytest.fixture(scope="module")
def database():
    with fixture.DatabaseFixture() as result:
        directory = Path(result.temporary.name)
        yield result
    assert result.container_id is None and not result.volume_ids
    assert result.temporary is None and not directory.exists()


def scoped(db, protocol, project=None):
    db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
    db.execute("SELECT set_config('aep.project_id',%s,true)", (project or protocol.project,))


def grant(protocol, role, *, project=None):
    with protocol.database.connect() as db:
        scoped(db, protocol, project)
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
            (protocol.tenant, uuid.uuid4().hex, protocol.group, role, project or protocol.project),
        )


def revoke(protocol, role):
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id=%s",
            (protocol.tenant, protocol.project, role),
        )


@pytest.fixture
def protocol(database):
    with fixture.ProtocolFixture(database) as result:
        assert result.login()[0].status_code == 303
        session = result.client.get("/v1/session").json()
        response = result.client.post(
            f"/v1/tenants/{result.tenant}/projects",
            json={"display_name": "Identity fixture"},
            headers=result.headers(session),
        )
        assert response.status_code == 202
        result.project = response.json()["application_project_id"]
        grant(result, "integration-administrator")
        grant(result, "credential-administrator")
        result.base = f"/v1/tenants/{result.tenant}/agent-administration/integration-identities"
        result.session = result.client.get(
            "/v1/session", params={"application_project_id": result.project}
        ).json()
        yield result
    assert result.server is None and result.client is None and result.custody is None


def identity_request(project, **changes):
    return {
        "application_project_id": project,
        "environment_id": "test-environment",
        "service": "research",
        "display_name": "Declared research identity",
        "principal_kind": "provider_account",
        "owner_ref": "operator-owned-account",
        "entra_identity_ref": None,
        "provider_subject": "declared-subject",
        "provider_tenant": "declared-provider-realm",
        "approved_resources": ["public-research"],
        "approved_permissions": ["search"],
        "approval_evidence_ref": "declared-review",
        "review_due_at": "2030-01-01T00:00:00Z",
        **changes,
    }


def create(protocol, *, value=None, headers=None):
    return protocol.client.post(
        protocol.base,
        json=value or identity_request(protocol.project),
        headers=headers or protocol.headers(protocol.session),
    )


def test_create_is_persisted_unverified_intent(protocol):
    value = identity_request(protocol.project)
    response = create(protocol, value=value)
    assert response.status_code == 201
    record = response.json()
    ContractRegistry().validate("IntegrationIdentity", record)
    assert record == {
        **value,
        "identity_id": record["identity_id"],
        "tenant_id": protocol.tenant,
        "owner_scope": "project",
        "generation": 1,
        "verification_state": "unverified",
        "intent_digest": hashlib.sha256(canonical_json(value)).hexdigest(),
    }
    assert protocol.client.get(response.headers["location"]).json() == record


def listing(protocol, **params):
    return protocol.client.get(
        protocol.base,
        params={
            "application_project_id": protocol.project,
            "environment_id": "test-environment",
            **params,
        },
    )


def effects(protocol):
    # Independent observer login; no fixture mutation or API-derived assertion.
    tables = (
        "integration_identities",
        "access_audit",
        "access_outbox",
        "idempotency_requests",
        "model_connections",
        "model_credentials",
        "federation_credentials",
        "project_model_configurations",
        "agent_definition_heads",
    )
    return {
        table: protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s", (protocol.tenant,)
        )[0][0]
        for table in tables
    }


def authority(protocol):
    return protocol.database.observe(
        "SELECT t.authorization_revision,p.authorization_revision,a.record FROM aep.tenants t "
        "JOIN aep.principals p USING(tenant_id) JOIN aep.access_projects a USING(tenant_id) "
        "WHERE t.tenant_id=%s AND p.principal_id=%s AND a.application_project_id=%s",
        (protocol.tenant, protocol.session["principal_id"], protocol.project),
    )


def test_exact_replay_atomic_effects_and_digest(protocol):
    before, epochs = effects(protocol), authority(protocol)
    value = identity_request(
        protocol.project,
        approved_resources=["second", "first"],
        review_due_at="2030-01-01T01:00:00+01:00",
    )
    headers = protocol.headers(protocol.session)
    result = create(protocol, value=value, headers=headers)
    assert result.status_code == 201
    assert result.json()["intent_digest"] == hashlib.sha256(canonical_json(value)).hexdigest()
    assert result.json()["approved_resources"] == ["second", "first"]
    after = effects(protocol)
    for table in before:
        assert after[table] == before[table] + (
            table
            in {"integration_identities", "access_audit", "access_outbox", "idempotency_requests"}
        )
    assert authority(protocol) == epochs
    retry = create(protocol, value=value, headers=headers)
    assert retry.status_code == 201 and retry.json() == result.json()
    assert retry.headers["location"] == result.headers["location"]
    assert (
        retry.headers["idempotency-key-expires-at"] == result.headers["idempotency-key-expires-at"]
    )
    assert effects(protocol) == after
    value["approved_resources"].reverse()
    assert create(protocol, value=value, headers=headers).status_code == 409
    assert effects(protocol) == after
    assert listing(protocol).json()["items"] == [result.json()]


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_creation_needs_both_current_permissions_before_replay(protocol, role):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers)
    assert created.status_code == 201
    revoke(protocol, role)
    before = effects(protocol)
    assert create(protocol, headers=headers).status_code == 403
    assert create(protocol).status_code == 403
    assert effects(protocol) == before
    # Each remaining role independently grants integrations.read, not both writes.
    assert protocol.client.get(created.headers["location"]).json() == created.json()
    assert listing(protocol).json()["items"] == [created.json()]
    revoke(
        protocol,
        "credential-administrator"
        if role == "integration-administrator"
        else "integration-administrator",
    )
    assert listing(protocol).status_code == 403
    assert protocol.client.get(created.headers["location"]).status_code == 403
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
    # Tenant governance remains, but stored owner resolution must not disclose it.
    assert protocol.client.get(created.headers["location"]).status_code == 404
    assert listing(protocol).status_code == 404


def test_environment_project_tenant_and_authority_bound_pages(protocol):
    records = [create(protocol).json() for _ in range(3)]
    other = create(protocol, value=identity_request(protocol.project, environment_id="other-env"))
    assert other.status_code == 201
    response = listing(protocol, limit=1)
    assert response.status_code == 200
    first = response.json()
    ContractRegistry().validate("IntegrationIdentityPage", first)
    cursor = first["next_cursor"]
    assert cursor and len(cursor) <= 512
    assert listing(protocol, environment_id="other-env", cursor=cursor).status_code == 400
    other_project = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Second project"},
        headers=protocol.headers(protocol.session),
    ).json()["application_project_id"]
    grant(protocol, "integration-administrator", project=other_project)
    assert listing(protocol, application_project_id=other_project, cursor=cursor).status_code == 400
    assert listing(protocol, application_project_id=other_project).json()["items"] == []
    assert (
        protocol.client.get(
            protocol.base.replace(protocol.tenant, protocol.other_tenant),
            params={
                "application_project_id": protocol.project,
                "environment_id": "test-environment",
            },
        ).status_code
        == 404
    )
    # A new visible project also invalidates the original authority-bound continuation.
    assert listing(protocol, cursor=cursor).status_code == 400
    seen, cursor = [], None
    for _ in range(3):
        page = listing(protocol, limit=1, **({"cursor": cursor} if cursor else {})).json()
        seen.extend(row["identity_id"] for row in page["items"])
        cursor = page["next_cursor"]
    assert not cursor and set(seen) == {row["identity_id"] for row in records}
    assert len(seen) == len(set(seen)) == 3
    assert listing(protocol, environment_id="other-env").json()["items"] == [other.json()]
    fresh_cursor = listing(protocol, limit=1).json()["next_cursor"]
    revoke(protocol, "credential-administrator")
    assert listing(protocol, cursor=fresh_cursor).status_code == 400


def test_closed_inputs_and_request_guards_have_no_effect(protocol):
    before = effects(protocol)
    invalid = [
        {"verification_state": "verified"},
        {"generation": 2},
        {"owner_scope": "tenant"},
        {"identity_id": "caller-id"},
        {"intent_digest": "0" * 64},
        {"tenant_id": protocol.tenant},
        {"principal_kind": "entra_user", "entra_identity_ref": None},
        {"principal_kind": "entra_application", "entra_identity_ref": None},
        {"principal_kind": "provider_account", "entra_identity_ref": "unexpected"},
        {"review_due_at": "yesterday"},
        {"review_due_at": "2030-02-31T00:00:00Z"},
        {"approved_permissions": ["duplicate", "duplicate"]},
        {"provider_subject": "a\x00b"},
        {"display_name": "x" * 513},
        {"environment_id": ""},
    ]
    for change in invalid:
        assert (
            create(protocol, value=identity_request(protocol.project, **change)).status_code == 422
        )
    for change, status in [
        ({"Origin": "https://invalid.example"}, 403),
        ({"X-CSRF-Token": "wrong"}, 403),
        ({"X-AEP-Contract-Identity": "0" * 64}, 409),
        ({"Idempotency-Key": "bad.key.with.dots"}, 422),
        ({"Idempotency-Key": "short"}, 400),
        ({"Cookie": ""}, 401),
    ]:
        assert (
            create(protocol, headers={**protocol.headers(protocol.session), **change}).status_code
            == status
        )
    assert (
        protocol.client.post(
            protocol.base,
            content='{"display_name":"a","display_name":"b"}',
            headers={**protocol.headers(protocol.session), "content-type": "application/json"},
        ).status_code
        == 400
    )
    assert protocol.client.get(protocol.base).status_code == 422
    assert listing(protocol, limit=0).status_code == 400
    assert listing(protocol, unexpected="x").status_code == 400
    assert (
        protocol.client.get(
            protocol.base,
            params=[
                ("application_project_id", protocol.project),
                ("environment_id", "test-environment"),
                ("environment_id", "other"),
            ],
        ).status_code
        == 400
    )
    assert effects(protocol) == before
    # Unimplemented platform and revision facades cannot confer verification.
    assert protocol.client.get("/v1/admin/integration-identities").status_code == 503
    assert (
        protocol.client.post(
            protocol.base + "/unknown/revisions",
            json={},
            headers=protocol.headers(protocol.session),
        ).status_code
        == 503
    )


def test_audit_failure_rolls_back_record_and_retry(protocol):
    before = effects(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_identity_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.record->>'operation'='tenant_create_integration_identity' THEN RAISE EXCEPTION 'fixture failure'; END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_identity_audit BEFORE INSERT ON aep.access_outbox FOR EACH ROW EXECUTE FUNCTION aep.reject_identity_audit()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert create(protocol, headers=headers).status_code == 500
        assert effects(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_identity_audit ON aep.access_outbox")
            db.execute("DROP FUNCTION aep.reject_identity_audit()")
    assert create(protocol, headers=headers).status_code == 201


def wait_for_blocker(database, pid):
    deadline = time.monotonic() + 5
    while not database.observe(
        "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", (pid,)
    )[0][0]:
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_authority_revoked_while_waiting_is_not_replayed(protocol, role):
    headers = protocol.headers(protocol.session)
    assert create(protocol, headers=headers).status_code == 201
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            scoped(blocker, protocol)
            blocker.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                (protocol.tenant,),
            )
            future = executor.submit(create, protocol, headers=headers)
            wait_for_blocker(protocol.database, blocker.info.backend_pid)
            blocker.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id=%s",
                (protocol.tenant, protocol.project, role),
            )
        assert future.result(timeout=5).status_code == 403
    assert effects(protocol) == before


def test_session_expiry_during_retry_lock_rolls_back(protocol):
    headers = protocol.headers(protocol.session)
    key = headers["Idempotency-Key"]
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '1 second' WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    before = effects(protocol)
    with ThreadPoolExecutor(max_workers=1) as executor:
        with protocol.database.connect() as blocker:
            scope = (
                protocol.tenant,
                protocol.session["principal_id"],
                "tenant_create_integration_identity",
                protocol.base,
                key,
            )
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            future = executor.submit(create, protocol, headers=headers)
            wait_for_blocker(protocol.database, blocker.info.backend_pid)
            time.sleep(1.05)
        assert future.result(timeout=5).status_code == 401
    assert effects(protocol) == before


def test_database_rls_immutable_grants_and_constraints(protocol):
    record = create(protocol).json()
    runtime = protocol.database.bindings["application"]["runtime_role"]
    assert protocol.database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.integration_identities'::regclass"
    ) == [(True, True)]
    assert protocol.database.observe(
        "SELECT has_table_privilege(%s,'aep.integration_identities','SELECT,INSERT'),has_table_privilege(%s,'aep.integration_identities','UPDATE'),has_table_privilege(%s,'aep.integration_identities','DELETE')",
        (runtime, runtime, runtime),
    ) == [(True, False, False)]
    for tenant, project in [
        (protocol.tenant, "foreign"),
        (protocol.other_tenant, protocol.project),
    ]:
        with protocol.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
            db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
            assert db.execute("SELECT record FROM aep.integration_identities").fetchall() == []
    with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
        scoped(db, protocol)
        db.execute("UPDATE aep.integration_identities SET record=record")
    with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
        scoped(db, protocol)
        bad = {**record, "tenant_id": protocol.other_tenant, "identity_id": uuid.uuid4().hex}
        db.execute(
            "INSERT INTO aep.integration_identities VALUES (%s,%s,%s,%s,%s,%s)",
            (
                bad["tenant_id"],
                protocol.project,
                bad["identity_id"],
                bad["environment_id"],
                Jsonb(bad),
                hashlib.sha256(bad["identity_id"].encode()).digest(),
            ),
        )
    for field, value in [
        ("generation", 2),
        ("owner_scope", "tenant"),
        ("verification_state", "verified"),
        ("tenant_id", "wrong"),
    ]:
        with pytest.raises(CheckViolation), protocol.database.connect() as db:
            scoped(db, protocol)
            bad = {**record, field: value, "identity_id": uuid.uuid4().hex}
            db.execute(
                "INSERT INTO aep.integration_identities VALUES (%s,%s,%s,%s,%s,%s)",
                (
                    protocol.tenant,
                    protocol.project,
                    bad["identity_id"],
                    bad["environment_id"],
                    Jsonb(bad),
                    hashlib.sha256(bad["identity_id"].encode()).digest(),
                ),
            )
    with pytest.raises(ForeignKeyViolation), protocol.database.connect() as db:
        scoped(db, protocol, "missing-project")
        bad = {
            **record,
            "application_project_id": "missing-project",
            "identity_id": uuid.uuid4().hex,
        }
        db.execute(
            "INSERT INTO aep.integration_identities VALUES (%s,%s,%s,%s,%s,%s)",
            (
                protocol.tenant,
                "missing-project",
                bad["identity_id"],
                bad["environment_id"],
                Jsonb(bad),
                hashlib.sha256(bad["identity_id"].encode()).digest(),
            ),
        )
    migrate(protocol.database.migration_urls, protocol.database.bindings)
    assert protocol.client.get(protocol.base + "/" + record["identity_id"]).json() == record


def test_large_environment_page_remains_byte_bounded(protocol):
    value = identity_request(
        protocol.project,
        approved_resources=[str(i) + "🌱" * 509 for i in range(100)],
        approved_permissions=[str(i) + "🛡" * 509 for i in range(100)],
    )
    records = [create(protocol, value=value).json() for _ in range(4)]
    seen, cursor = [], None
    for _ in range(4):
        response = listing(protocol, limit=100, **({"cursor": cursor} if cursor else {}))
        assert response.status_code == 200 and len(response.content) <= 1024 * 1024
        page = response.json()
        seen.extend(row["identity_id"] for row in page["items"])
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert cursor is None and len(seen) == len(set(seen)) == 4
    assert set(seen) == {record["identity_id"] for record in records}


def test_owned_api_restart_preserves_identity_and_replay(protocol):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers)
    assert created.status_code == 201
    before = effects(protocol)
    # Environment restart only: same protected config, DB, issuer, custody and TLS identity.
    # No identity/session row or accepted receipt is altered or pre-satisfied.
    cookies = protocol.client.cookies
    protocol.client.close()
    protocol.client = None
    os.killpg(protocol.server.pid, signal.SIGTERM)
    assert protocol.server.wait(timeout=10) in (0, -signal.SIGTERM)
    protocol.server = None
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", urlsplit(protocol.origin).port))
        listener.listen()
        path = protocol.directory / "restart.json"
        config = json.loads((protocol.directory / "server.json").read_text())
        config["listener_fd"] = listener.fileno()
        fixture.protected_file(path, json.dumps(config).encode())
        protocol.server = subprocess.Popen(
            [sys.executable, "-B", str(ROOT / "tests/fixtures/foundation.py"), "serve", str(path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(listener.fileno(),),
            start_new_session=True,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(ROOT / "src")},
        )
    protocol.client = httpx.Client(
        base_url=protocol.origin,
        verify=protocol.context,
        cookies=cookies,
        trust_env=False,
        timeout=10,
    )
    deadline = time.monotonic() + 10
    while True:
        assert protocol.server.poll() is None
        try:
            response = protocol.client.get(created.headers["location"])
            break
        except httpx.TransportError:
            assert time.monotonic() < deadline
            time.sleep(0.01)
    assert response.status_code == 200 and response.json() == created.json()
    assert listing(protocol).json()["items"] == [created.json()]
    replay = create(protocol, headers=headers)
    assert replay.status_code == 201 and replay.json() == created.json()
    assert effects(protocol) == before
