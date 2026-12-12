"""Actual identity creation and reserved metadata over owned HTTPS/PostgreSQL."""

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
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.migrate import migrate

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "connection_fixture", ROOT / "tests/fixtures/foundation.py"
)
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def observe_owned(event, **values):
    """Optional private evidence contains resource identities, never runtime config."""
    target = os.environ.get("AEP_CONNECTION_EVIDENCE_DIR")
    if target:
        path = Path(target) / (event + "-" + uuid.uuid4().hex + ".json")
        with path.open("x") as stream:
            path.chmod(0o600)
            json.dump({"event": event, **values}, stream, sort_keys=True)


class ObservedDatabase(fixture.DatabaseFixture):
    def close(self):
        # Capture before the existing owner clears IDs, including failed startup.
        container, volumes = self.container_id, tuple(self.volume_ids)
        directory = str(self.directory) if hasattr(self, "directory") else None
        failures = []
        try:
            observe_owned(
                "database-before-close", container=container, volumes=volumes, directory=directory
            )
        except BaseException as error:
            failures.append(error)
        try:
            super().close()
        except BaseException as error:
            failures.append(error)
        else:
            try:
                if container:
                    assert not fixture.docker(
                        "container",
                        "ls",
                        "--all",
                        "--no-trunc",
                        "--filter",
                        "id=" + container,
                        "--format",
                        "{{.ID}}",
                    ).stdout.strip()
                for volume in volumes:
                    assert not fixture.docker(
                        "volume", "ls", "--filter", "name=^" + volume + "$", "--format", "{{.Name}}"
                    ).stdout.strip()
                assert directory is None or not Path(directory).exists()
                observe_owned(
                    "database-absent", container=container, volumes=volumes, directory=directory
                )
            except BaseException as error:
                failures.append(error)
        if failures:
            raise BaseExceptionGroup("Owned database cleanup observation failed", failures)


class ObservedProtocol(fixture.ProtocolFixture):
    def close(self):
        pid = self.server.pid if self.server is not None else None
        custody = self.custody
        failures = []
        try:
            observe_owned("api-before-close", pid=pid, directory=str(self.directory))
        except BaseException as error:
            failures.append(error)
        try:
            super().close()
        except BaseException as error:
            failures.append(error)
        else:
            try:
                if pid is not None:
                    with pytest.raises(ProcessLookupError):
                        os.kill(pid, 0)
                if custody is not None:
                    outcome = custody.cleanup_observation()
                    if outcome is None:
                        # A denied listener allocation never starts custody and
                        # therefore has no serving/cleanup outcome to report.
                        assert custody.server is None and custody.thread is None
                    else:
                        assert outcome["quiescent"]
                observe_owned(
                    "api-absent",
                    pid=pid,
                    directory=str(self.directory),
                    directory_cleanup="database-owner",
                )
            except BaseException as error:
                failures.append(error)
        if failures:
            raise BaseExceptionGroup("Owned protocol cleanup observation failed", failures)


@pytest.fixture(scope="module")
def database():
    with ObservedDatabase() as result:
        directory = Path(result.temporary.name)
        observe_owned(
            "database-started",
            container=result.container_id,
            volumes=result.volume_ids,
            directory=str(directory),
        )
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


@contextmanager
def prepared_connection_protocol(
    database, *, environment_id="test-environment", reverse_repository_ids=False
):
    with ObservedProtocol(database, reverse_repository_ids=reverse_repository_ids) as result:
        observe_owned("api-started", pid=result.server.pid, directory=str(result.directory))
        assert result.login()[0].status_code == 303
        session = result.client.get("/v1/session").json()
        response = result.client.post(
            f"/v1/tenants/{result.tenant}/projects",
            json={"display_name": "Connection fixture"},
            headers=result.headers(session),
        )
        assert response.status_code == 202
        result.project = response.json()["application_project_id"]
        grant(result, "integration-administrator")
        grant(result, "credential-administrator")
        result.base = f"/v1/tenants/{result.tenant}/agent-administration/connections"
        result.session = result.client.get(
            "/v1/session", params={"application_project_id": result.project}
        ).json()
        identity = {
            "application_project_id": result.project,
            "environment_id": environment_id,
            "service": "declared-service",
            "display_name": "Declared connection owner",
            "principal_kind": "provider_account",
            "owner_ref": "declared-owner",
            "entra_identity_ref": None,
            "provider_subject": "declared-subject",
            "provider_tenant": "declared-realm",
            "approved_resources": [],
            "approved_permissions": [],
            "approval_evidence_ref": "declared-review",
            "review_due_at": "2030-01-01T00:00:00Z",
        }
        response = result.client.post(
            f"/v1/tenants/{result.tenant}/agent-administration/integration-identities",
            json=identity,
            headers=result.headers(result.session),
        )
        assert response.status_code == 201
        result.identity = response.json()
        yield result
    assert result.server is None and result.client is None and result.custody is None


@pytest.fixture
def protocol(database):
    with prepared_connection_protocol(database) as result:
        custody_before = result.custody.observations()
        yield result
        assert result.custody.observations() == custody_before


def configuration(protocol, **changes):
    return {
        "environment_id": "test-environment",
        "target": {"kind": "mcp", "definition_id": "unresolved-definition"},
        "integration_profile_id": "unresolved-profile",
        "identity_id": protocol.identity["identity_id"],
        "authentication_profile_id": "unresolved-authentication",
        "auth_profile": "service_api_key",
        "destination_binding_id": "unresolved-destination",
        "application_project_id": protocol.project,
        "smtp_profile": None,
        **changes,
    }


def create(protocol, value=None, headers=None):
    return protocol.client.post(
        protocol.base,
        json=value or configuration(protocol),
        headers=headers or protocol.headers(protocol.session),
    )


def test_create_persists_one_inert_configuration_and_identity_pin(protocol):
    value = configuration(protocol)
    headers = protocol.headers(protocol.session)
    before, epochs = effects(protocol), authority(protocol)
    response = create(protocol, value, headers)
    assert response.status_code == 201
    record = response.json()
    ContractRegistry().validate("CredentialConnection", record)
    assert (
        record["state"] == "reserved"
        and record["generation"] == record["authorization_generation"] == 1
    )
    assert record["blocking_codes"] == ["configuration_review_required"]
    assert record["credential_ref"] is record["approved_configuration_digest"] is None
    assert record["verified_subject"] is record["last_verified_at"] is None
    assert record["granted_scopes"] == []
    with protocol.database.connect() as db:
        scoped(db, protocol)
        row = db.execute(
            "SELECT request_bytes,request_sha256,record,identity_generation,identity_intent_digest FROM aep.credential_connections WHERE connection_id=%s",
            (record["connection_id"],),
        ).fetchone()
        assert bytes(row[0]) == canonical_json(value)
        assert bytes(row[1]) == hashlib.sha256(canonical_json(value)).digest()
        assert row[2] == record and row[3:] == (1, protocol.identity["intent_digest"])
        assert (
            db.execute(
                "SELECT record FROM aep.integration_identities WHERE identity_id=%s",
                (protocol.identity["identity_id"],),
            ).fetchone()[0]
            == protocol.identity
        )
    assert protocol.client.get(response.headers["location"]).json() == record
    assert listing(protocol).json()["items"] == [record]
    replay = create(protocol, value, headers)
    assert replay.status_code == 201 and replay.json() == record
    after = effects(protocol)
    for table in before:
        assert after[table] == before[table] + (
            table
            in {"credential_connections", "access_audit", "access_outbox", "idempotency_requests"}
        )
    assert authority(protocol) == epochs


def listing(protocol, **changes):
    return protocol.client.get(
        protocol.base,
        params={
            "application_project_id": protocol.project,
            "environment_id": "test-environment",
            **changes,
        },
    )


def revoke(protocol, role):
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id=%s",
            (protocol.tenant, protocol.project, role),
        )


def effects(protocol):
    tables = (
        "credential_connections",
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
        "SELECT t.authorization_revision,p.authorization_revision,a.record FROM aep.tenants t JOIN aep.principals p USING(tenant_id) JOIN aep.access_projects a USING(tenant_id) WHERE t.tenant_id=%s AND p.principal_id=%s AND a.application_project_id=%s",
        (protocol.tenant, protocol.session["principal_id"], protocol.project),
    )


def test_concurrent_exact_replay_conflict_expiry_and_atomic_effects(protocol):
    before, epochs = effects(protocol), authority(protocol)
    value, headers = configuration(protocol), protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: create(protocol, value, headers), range(2)))
    assert [r.status_code for r in results] == [201, 201]
    assert results[0].json() == results[1].json()
    assert results[0].headers["location"] == results[1].headers["location"]
    assert (
        results[0].headers["idempotency-key-expires-at"]
        == results[1].headers["idempotency-key-expires-at"]
    )
    after = effects(protocol)
    for table in before:
        assert after[table] == before[table] + (
            table
            in {"credential_connections", "access_audit", "access_outbox", "idempotency_requests"}
        )
    assert authority(protocol) == epochs
    assert (
        create(protocol, {**value, "destination_binding_id": "other"}, headers).status_code == 409
    )
    assert effects(protocol) == after
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.idempotency_requests SET expires_at=clock_timestamp()-interval '1 second' WHERE operation='tenant_create_connection' AND retry_key=%s",
            (headers["Idempotency-Key"],),
        )
    expired = create(protocol, value, headers)
    assert (
        expired.status_code == 410 and expired.headers["location"] == results[0].headers["location"]
    )
    assert effects(protocol) == after


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_authenticated_original_permissions_checked_before_replay(protocol, role):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers)
    assert created.status_code == 201
    revoke(protocol, role)
    before = effects(protocol)
    assert create(protocol, headers=headers).status_code == 403
    assert create(protocol).status_code == 403
    assert protocol.client.get(created.headers["location"]).json() == created.json()
    assert listing(protocol).json()["items"] == [created.json()]
    assert effects(protocol) == before


def test_anonymous_requires_only_integration_management_and_read_is_independent(protocol):
    revoke(protocol, "credential-administrator")
    value = configuration(protocol, auth_profile="none", identity_id=None)
    created = create(protocol, value)
    assert created.status_code == 201 and created.json()["identity_id"] is None
    revoke(protocol, "integration-administrator")
    assert create(protocol, value).status_code == 403
    assert listing(protocol).status_code == 403
    assert protocol.client.get(created.headers["location"]).status_code == 403
    grant(protocol, "credential-administrator")
    assert listing(protocol).json()["items"] == [created.json()]
    assert protocol.client.get(created.headers["location"]).json() == created.json()
    assert create(protocol, value).status_code == 403


def test_identity_scope_and_environment_are_not_inferred(protocol):
    before = effects(protocol)
    assert create(protocol, configuration(protocol, identity_id="missing")).status_code == 404
    assert create(protocol, configuration(protocol, environment_id="other")).status_code == 404
    second = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Other scope"},
        headers=protocol.headers(protocol.session),
    ).json()["application_project_id"]
    grant(protocol, "integration-administrator", project=second)
    grant(protocol, "credential-administrator", project=second)
    assert (
        create(protocol, configuration(protocol, application_project_id=second)).status_code == 404
    )
    assert effects(protocol)["credential_connections"] == before["credential_connections"]
    created = create(protocol)
    assert created.status_code == 201
    assert (
        protocol.client.get(
            created.headers["location"], params={"application_project_id": second}
        ).status_code
        == 400
    )
    assert (
        protocol.client.get(
            created.headers["location"].replace(protocol.tenant, protocol.other_tenant)
        ).status_code
        == 404
    )
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
    assert protocol.client.get(created.headers["location"]).status_code == 404


def test_environment_project_authority_bound_pagination(protocol):
    rows = [create(protocol).json() for _ in range(3)]
    other = create(
        protocol,
        configuration(protocol, environment_id="other", auth_profile="none", identity_id=None),
    )
    assert other.status_code == 201
    page = listing(protocol, limit=1).json()
    ContractRegistry().validate("CredentialConnectionPage", page)
    cursor = page["next_cursor"]
    assert cursor and listing(protocol, environment_id="other", cursor=cursor).status_code == 400
    seen = [page["items"][0]["connection_id"]]
    while cursor:
        page = listing(protocol, limit=1, cursor=cursor).json()
        seen.extend(row["connection_id"] for row in page["items"])
        cursor = page["next_cursor"]
    assert len(seen) == 3 and set(seen) == {row["connection_id"] for row in rows}
    assert listing(protocol, environment_id="other").json()["items"] == [other.json()]
    cursor = listing(protocol, limit=1).json()["next_cursor"]
    second = protocol.client.post(
        f"/v1/tenants/{protocol.tenant}/projects",
        json={"display_name": "Page scope"},
        headers=protocol.headers(protocol.session),
    ).json()["application_project_id"]
    grant(protocol, "integration-administrator", project=second)
    assert listing(protocol, application_project_id=second, cursor=cursor).status_code == 400
    assert listing(protocol, application_project_id=second).json()["items"] == []
    assert listing(protocol, cursor=cursor).status_code == 400
    cursor = listing(protocol, limit=1).json()["next_cursor"]
    revoke(protocol, "credential-administrator")
    assert listing(protocol, cursor=cursor).status_code == 400


def test_closed_inputs_request_guards_and_excluded_routes(protocol):
    before = effects(protocol)
    for change in [
        {"state": "active"},
        {"generation": 2},
        {"credential_ref": None},
        {"tenant_id": protocol.tenant},
        {"auth_profile": "none"},
        {"identity_id": None},
        {"target": {"kind": "model_provider", "definition_id": "model"}},
        {"destination_binding_id": "a\x00b"},
    ]:
        assert create(protocol, configuration(protocol, **change)).status_code == 422
    for change, status in [
        ({"Origin": "https://invalid.example"}, 403),
        ({"X-CSRF-Token": "wrong"}, 403),
        ({"X-AEP-Contract-Identity": "0" * 64}, 409),
        ({"Idempotency-Key": "bad.key.with.dots"}, 400),
        ({"Idempotency-Key": "short"}, 400),
        ({"Cookie": ""}, 401),
    ]:
        response = create(protocol, headers={**protocol.headers(protocol.session), **change})
        assert response.status_code == status, (tuple(change), status, response.status_code)
    headers = list(protocol.headers(protocol.session).items())
    headers.append(("Idempotency-Key", "duplicate-retry-key"))
    assert create(protocol, headers=headers).status_code == 400
    assert protocol.client.get(protocol.base).status_code == 422
    assert listing(protocol, limit=0).status_code == 400
    assert listing(protocol, unexpected="x").status_code == 400
    assert (
        protocol.client.get(
            protocol.base,
            params=[
                ("application_project_id", protocol.project),
                ("environment_id", "a"),
                ("environment_id", "b"),
            ],
        ).status_code
        == 400
    )
    for suffix in [
        "/unknown/credentials",
        "/unknown/verify",
        "/unknown/oauth/start",
        "/unknown/revisions",
    ]:
        assert (
            protocol.client.post(
                protocol.base + suffix, json={}, headers=protocol.headers(protocol.session)
            ).status_code
            == 503
        )
    assert (
        protocol.client.post(
            protocol.base + "/unknown/disconnect",
            json={"expected_generation": 1, "expected_authorization_generation": 1},
            headers=protocol.headers(protocol.session),
        ).status_code
        == 404
    )
    assert protocol.client.get("/v1/admin/connections").status_code == 503
    assert effects(protocol) == before


def test_outbox_fault_rolls_back_reservation_audit_and_receipt(protocol):
    before = effects(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_connection_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN IF NEW.record->>'operation'='tenant_create_connection' THEN RAISE EXCEPTION 'fixture failure'; END IF; RETURN NEW; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_connection_audit BEFORE INSERT ON aep.access_outbox FOR EACH ROW EXECUTE FUNCTION aep.reject_connection_audit()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert create(protocol, headers=headers).status_code == 500
        assert effects(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_connection_audit ON aep.access_outbox")
            db.execute("DROP FUNCTION aep.reject_connection_audit()")
    assert create(protocol, headers=headers).status_code == 201


def wait_for_blocker(database, pid):
    deadline = time.monotonic() + 5
    while not database.observe(
        "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", (pid,)
    )[0][0]:
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.mark.parametrize("role", ["integration-administrator", "credential-administrator"])
def test_authority_loss_while_waiting_prevents_replay(protocol, role):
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


@pytest.mark.parametrize("replay", [False, True])
def test_session_expiry_after_advisory_wait_rolls_back_or_blocks_replay(protocol, replay):
    headers = protocol.headers(protocol.session)
    if replay:
        assert create(protocol, headers=headers).status_code == 201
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
                "tenant_create_connection",
                protocol.base,
                headers["Idempotency-Key"],
            )
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            future = executor.submit(create, protocol, headers=headers)
            wait_for_blocker(protocol.database, blocker.info.backend_pid)
            time.sleep(1.05)
        assert future.result(timeout=5).status_code == 401
    assert effects(protocol) == before


def test_suspended_project_precedes_new_and_historical_results(protocol):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers)
    assert created.status_code == 201
    with protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}','\"suspended\"'::jsonb) WHERE tenant_id=%s AND application_project_id=%s",
            (protocol.tenant, protocol.project),
        )
    before = effects(protocol)
    assert create(protocol, headers=headers).status_code == 403
    assert create(protocol).status_code == 403
    assert listing(protocol).status_code == 403
    assert protocol.client.get(created.headers["location"]).status_code == 403
    assert effects(protocol) == before


def insert_configuration(
    db, protocol, record, *, value_changes=None, record_changes=None, pin_changes=None
):
    value = {**configuration(protocol), **(value_changes or {})}
    record = {**record, **value, "connection_id": uuid.uuid4().hex, **(record_changes or {})}
    raw = canonical_json(value)
    pins = {
        "identity_id": value["identity_id"],
        "identity_generation": 1,
        "identity_intent_digest": protocol.identity["intent_digest"],
        **(pin_changes or {}),
    }
    db.execute(
        "INSERT INTO aep.credential_connections (tenant_id,application_project_id,connection_id,environment_id,request_bytes,request_sha256,record,identity_id,identity_generation,identity_intent_digest,page_key) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            record["tenant_id"],
            record["application_project_id"],
            record["connection_id"],
            value["environment_id"],
            raw,
            hashlib.sha256(raw).digest(),
            Jsonb(record),
            pins["identity_id"],
            pins["identity_generation"],
            pins["identity_intent_digest"],
            hashlib.sha256(record["connection_id"].encode()).digest(),
        ),
    )


def test_sql_enforces_identity_pins_environment_projection_and_runtime_immutability(protocol):
    response = create(protocol)
    assert response.status_code == 201
    record = response.json()
    runtime = protocol.database.bindings["application"]["runtime_role"]
    assert protocol.database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.credential_connections'::regclass"
    ) == [(True, True)]
    assert protocol.database.observe(
        "SELECT has_table_privilege(%s,'aep.credential_connections','SELECT,INSERT'),has_table_privilege(%s,'aep.credential_connections','UPDATE'),has_table_privilege(%s,'aep.credential_connections','DELETE')",
        (runtime, runtime, runtime),
    ) == [(True, False, False)]
    for tenant, project in [
        (protocol.tenant, "foreign"),
        (protocol.other_tenant, protocol.project),
    ]:
        with protocol.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
            db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
            assert db.execute("SELECT record FROM aep.credential_connections").fetchall() == []
    for statement in [
        "UPDATE aep.credential_connections SET record=record",
        "DELETE FROM aep.credential_connections",
    ]:
        with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
            scoped(db, protocol)
            db.execute(statement)
    for change in [
        {"pin_changes": {"identity_generation": 2}},
        {"pin_changes": {"identity_intent_digest": "0" * 64}},
        {"pin_changes": {"identity_generation": None}},
        {"pin_changes": {"identity_id": "missing"}},
        {"value_changes": {"environment_id": "different"}},
        {"value_changes": {"auth_profile": "none", "identity_id": None}},
        {"record_changes": {"state": "active"}},
        {"record_changes": {"approved_configuration_digest": "0" * 64}},
        {"record_changes": {"generation": 2}},
    ]:
        with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
            scoped(db, protocol)
            insert_configuration(db, protocol, record, **change)
    with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
        scoped(db, protocol)
        insert_configuration(
            db,
            protocol,
            record,
            value_changes={"auth_profile": "none", "identity_id": None},
            record_changes={"tenant_id": protocol.other_tenant},
            pin_changes={"identity_generation": None, "identity_intent_digest": None},
        )
    migrate(protocol.database.migration_urls, protocol.database.bindings)
    assert protocol.client.get(response.headers["location"]).json() == record
    assert listing(protocol).json()["items"] == [record]


def test_owned_api_restart_preserves_reservation_and_replay(protocol):
    headers = protocol.headers(protocol.session)
    created = create(protocol, headers=headers)
    assert created.status_code == 201
    before = effects(protocol)
    # Environment restart only: same protected config, DB, issuer, custody and TLS identity.
    # No connection/identity/session row or accepted receipt is altered or pre-satisfied.
    cookies = protocol.client.cookies
    protocol.client.close()
    protocol.client = None
    old_pid = protocol.server.pid
    observe_owned("restart-old-api", pid=old_pid, directory=str(protocol.directory))
    os.killpg(protocol.server.pid, signal.SIGTERM)
    assert protocol.server.wait(timeout=10) in (0, -signal.SIGTERM)
    protocol.server = None
    observe_owned("restarted-api-old-absent", pid=old_pid)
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
    observe_owned("restarted-api", pid=protocol.server.pid, directory=str(protocol.directory))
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


def smtp_configuration(
    protocol, auth_profile="smtp_password", kind="password", **authentication_changes
):
    authentication = {
        "kind": kind,
        "username": "declared-user",
        "mechanism": "PLAIN" if kind in {"password", "app_password"} else "XOAUTH2",
    }
    if kind == "oauth":
        authentication["oauth_connection_id"] = "unresolved-oauth"
    else:
        authentication["secret_ref"] = {
            "namespace_ref": "unresolved-namespace",
            "secret_name": "unresolved-secret",
            "key": "declared-key",
            "consumer_id": "unresolved-consumer",
        }
    if kind == "expiring_token":
        authentication["expires_at"] = "2030-01-01T00:00:00Z"
    authentication.update(authentication_changes)
    return configuration(
        protocol,
        target={"kind": "smtp", "definition_id": "unresolved-smtp"},
        auth_profile=auth_profile,
        smtp_profile={
            "profile_id": "declared-smtp",
            "revision": 1,
            "host": "smtp.example.invalid",
            "port": 587,
            "tls_mode": "starttls_required",
            "minimum_tls": "1.2",
            "trust_profile_id": "unresolved-trust",
            "destination_policy_id": "unresolved-policy",
            "authentication": authentication,
            "header_from": "sender@example.invalid",
            "display_name": "Declared sender",
            "envelope_from": "sender@example.invalid",
            "reply_to": None,
            "recipient_policy_id": "unresolved-recipients",
            "max_message_bytes": 1024,
            "max_recipients": 1,
            "max_messages_per_minute": 1,
            "connection_timeout_seconds": 1,
            "phase_timeout_seconds": 2,
            "attempt_timeout_seconds": 3,
            "smtp_utf8": False,
            "qualification_evidence_ids": [],
        },
    )


def test_smtp_typed_metadata_and_byte_bounded_page_without_custody(protocol):
    before = protocol.custody.observations()
    value = smtp_configuration(protocol, "service_oauth", "oauth")
    value["smtp_profile"]["qualification_evidence_ids"] = [str(i) + "🌱" * 509 for i in range(100)]
    rows = [create(protocol, value) for _ in range(6)]
    assert all(response.status_code == 201 for response in rows)
    seen, cursor = [], None
    for _ in range(3):
        response = listing(protocol, limit=100, **({"cursor": cursor} if cursor else {}))
        assert response.status_code == 200 and len(response.content) <= 1024 * 1024
        page = response.json()
        seen.extend(row["connection_id"] for row in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert (
        cursor is None
        and len(seen) == 6
        and set(seen) == {row.json()["connection_id"] for row in rows}
    )
    assert rows[0].json()["smtp_profile"] == value["smtp_profile"]
    assert rows[0].json()["credential_ref"] is rows[0].json()["last_verified_at"] is None
    for invalid in [
        smtp_configuration(protocol, "service_oauth", "password"),
        smtp_configuration(
            protocol, "smtp_expiring_token", "expiring_token", expires_at="2030-02-31T00:00:00Z"
        ),
    ]:
        assert create(protocol, invalid).status_code == 422
    assert protocol.custody.observations() == before


def test_list_default_is_fifty_and_filters_environment_before_limit(protocol):
    value = configuration(protocol, auth_profile="none", identity_id=None)
    rows = [create(protocol, value) for _ in range(51)]
    assert all(row.status_code == 201 for row in rows)
    first = listing(protocol).json()
    assert len(first["items"]) == 50 and first["next_cursor"]
    last = listing(protocol, cursor=first["next_cursor"]).json()
    assert len(last["items"]) == 1 and last["next_cursor"] is None
    assert listing(protocol, environment_id="empty").json()["items"] == []
