"""Real HTTP/SQL model drafts; identity grants and injected authority are fixtures."""

import hashlib
import importlib
import importlib.util
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from queue import Queue
from threading import Event

import pytest
from fastapi import HTTPException
from psycopg import ServerCursor
from psycopg.errors import InsufficientPrivilege
from psycopg.types.json import Jsonb
from starlette.requests import Request
from tests.integration.migration_support import migration_function, migration_module

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import Domain
from ai_support.model_connections.service import ModelConnections, wire_size
from ai_support.pagination import Page

pytestmark = pytest.mark.local_network
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "model_fixture", ROOT / "tests/fixtures/foundation.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def settings(name="Unqualified model"):
    return {
        "name": name,
        "environment_id": "draft-environment",
        "provider_profile_id": "unqualified-profile",
        "provider_metadata": {
            "kind": "managed",
            "provider_project_ref": "draft-provider-project",
            "region": "draft-region",
            "billing_owner_ref": "draft-budget",
        },
    }


def grant(protocol, role, project=None):
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
            (protocol.tenant, uuid.uuid4().hex, protocol.group, role, project),
        )


def revoke(protocol, role):
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("DELETE FROM aep.role_assignments WHERE role_id=%s", (role,))


@pytest.fixture(scope="module")
def database():
    with fixture.DatabaseFixture() as result:
        yield result


@pytest.fixture
def protocol(database):
    with fixture.ProtocolFixture(database) as result:
        assert result.login()[0].status_code == 303
        grant(result, "tenant-model-administrator")
        grant(result, "tenant-credential-administrator")
        result.session = result.client.get("/v1/session").json()
        result.base = f"/v1/tenants/{result.tenant}/model-connections"
        yield result


def post(protocol, path, body, headers=None):
    return protocol.client.post(
        path, json=body, headers=headers or protocol.headers(protocol.session)
    )


def test_tenant_draft_without_project_visibility_and_exact_replay(protocol):
    assert protocol.session["project_permissions"] is None
    assert protocol.client.get(f"/v1/tenants/{protocol.tenant}/projects").json()["items"] == []
    request = {"settings": settings()}
    headers = protocol.headers(protocol.session)
    response = post(protocol, protocol.base, request, headers)
    assert response.status_code == 201
    first = response.json()
    assert first["owner_scope"] == "tenant" and first["application_project_id"] is None
    assert first["state"] == "draft" and first["blocking_codes"] == ["provider_not_qualified"]
    assert first["active_revision"] is None and first["credential_generation"] is None
    assert (
        first["candidate_digest"] == hashlib.sha256(canonical_json(request["settings"])).hexdigest()
    )
    assert post(protocol, protocol.base, request, headers).json() == first
    assert (
        post(protocol, protocol.base, {"settings": settings("different")}, headers).status_code
        == 409
    )
    assert protocol.client.get(response.headers["location"]).json() == first
    assert protocol.client.get(protocol.base).json()["items"] == [first]
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.model_connection_revisions WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(1,)]


def test_concurrent_same_key_and_replay_after_newer_revision(protocol):
    body = {"settings": settings()}
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as pool:
        created = list(pool.map(lambda _: post(protocol, protocol.base, body, headers), range(2)))
    assert [row.status_code for row in created] == [201, 201]
    assert created[0].json() == created[1].json()
    location = created[0].headers["location"]
    second_body = {"expected_revision": 1, "settings": settings("Second")}
    second_headers = protocol.headers(protocol.session)
    second = post(protocol, location + "/revisions", second_body, second_headers)
    assert second.status_code == 200
    third = post(
        protocol, location + "/revisions", {"expected_revision": 2, "settings": settings("Third")}
    )
    assert third.status_code == 200
    assert (
        post(protocol, location + "/revisions", second_body, second_headers).json() == second.json()
    )
    assert protocol.client.get(location).json() == third.json()
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.model_connection_revisions WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(3,)]


def test_failed_head_write_rolls_back_revision_and_receipt(protocol):
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_model_head() RETURNS trigger LANGUAGE plpgsql "
            "AS $$ BEGIN RAISE EXCEPTION 'fixture head failure'; END $$"
        )
        db.execute(
            "CREATE TRIGGER reject_model_head BEFORE INSERT ON aep.model_connections "
            "FOR EACH ROW EXECUTE FUNCTION aep.reject_model_head()"
        )
    headers = protocol.headers(protocol.session)
    try:
        assert post(protocol, protocol.base, {"settings": settings()}, headers).status_code == 500
        for table in ("model_connections", "model_connection_revisions", "idempotency_requests"):
            assert protocol.database.observe(
                "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s", (protocol.tenant,)
            ) == [(0,)]
    finally:
        with protocol.database.connect() as db:
            db.execute("DROP TRIGGER reject_model_head ON aep.model_connections")
            db.execute("DROP FUNCTION aep.reject_model_head()")
    assert post(protocol, protocol.base, {"settings": settings()}, headers).status_code == 201


def test_list_response_remains_byte_bounded(protocol):
    expected = set()
    for i in range(7):
        result = post(protocol, protocol.base, {"settings": settings(str(i))})
        assert result.status_code == 201
        expected.add(result.json()["connection_id"])
    # Large qualification diagnostics are declared fixture setup, not provider checks.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.model_connections SET blocking_codes=%s",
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
        seen.update(item["connection_id"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == expected and cursor is None


@pytest.mark.parametrize("owner", ["tenant", "project"])
def test_revision_requires_both_permissions_before_replay(protocol, owner):
    if owner == "project":
        response = post(
            protocol, f"/v1/tenants/{protocol.tenant}/projects", {"display_name": "Model test"}
        )
        assert response.status_code == 202
        project = response.json()["application_project_id"]
        grant(protocol, "model-administrator", project)
        protocol.session = protocol.client.get(
            "/v1/session", params={"application_project_id": project}
        ).json()
        base = f"/v1/tenants/{protocol.tenant}/projects/{project}/model-connections"
        model_role, credential_role = "model-administrator", "credential-administrator"
    else:
        project, base = None, protocol.base
        model_role, credential_role = (
            "tenant-model-administrator",
            "tenant-credential-administrator",
        )
        revoke(protocol, credential_role)
    created = post(protocol, base, {"settings": settings()})
    assert created.status_code == 201
    path = created.headers["location"] + "/revisions"
    value = {"expected_revision": 1, "settings": settings("Second")}
    headers = protocol.headers(protocol.session)
    assert post(protocol, path, value, headers).status_code == 403
    grant(protocol, credential_role, project)
    revised = post(protocol, path, value, headers)
    assert revised.status_code == 200 and revised.json()["revision"] == 2
    revoke(protocol, model_role)
    assert post(protocol, path, value, headers).status_code == 403
    grant(protocol, model_role, project)
    assert post(protocol, path, value, headers).json() == revised.json()
    revoke(protocol, credential_role)
    assert post(protocol, path, value, headers).status_code == 403


@pytest.mark.parametrize("owner", ["tenant", "project"])
@pytest.mark.parametrize("replay", [False, True])
def test_integral_float_revision_rejects_before_write_or_receipt(protocol, owner, replay):
    if owner == "project":
        created_project = post(
            protocol, f"/v1/tenants/{protocol.tenant}/projects", {"display_name": "Revision types"}
        )
        assert created_project.status_code == 202
        project = created_project.json()["application_project_id"]
        grant(protocol, "model-administrator", project)
        grant(protocol, "credential-administrator", project)
        protocol.session = protocol.client.get(
            "/v1/session", params={"application_project_id": project}
        ).json()
        base = f"/v1/tenants/{protocol.tenant}/projects/{project}/model-connections"
        model_role = "model-administrator"
    else:
        base, model_role = protocol.base, "tenant-model-administrator"
    created = post(protocol, base, {"settings": settings()})
    assert created.status_code == 201
    location = created.headers["location"]
    value = {"expected_revision": 1, "settings": settings("Second")}
    headers = protocol.headers(protocol.session)
    if replay:
        saved = post(protocol, location + "/revisions", value, headers)
        assert saved.status_code == 200 and saved.json()["revision"] == 2

    def observed():
        return (
            protocol.client.get(location).json(),
            *(
                protocol.database.observe(
                    "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s",
                    (protocol.tenant,),
                )
                for table in ("model_connection_revisions", "idempotency_requests")
            ),
        )

    before = observed()
    invalid = {**value, "expected_revision": 1.0}
    rejected = post(protocol, location + "/revisions", invalid, headers)
    assert rejected.status_code == 422
    assert observed() == before
    # Rejected input never consumes a key; valid integer writes and exact retries
    # retain their established behavior at the same HTTP/database boundary.
    valid = post(protocol, location + "/revisions", value, headers)
    assert valid.status_code == 200 and valid.json()["revision"] == 2
    if replay:
        assert valid.json() == saved.json()
    repeated = post(protocol, location + "/revisions", value, headers)
    assert repeated.status_code == 200 and repeated.json() == valid.json()
    revoke(protocol, model_role)
    denied = post(protocol, location + "/revisions", invalid, headers)
    assert denied.status_code == 403


def test_concurrent_revision_cas_retains_immutable_active_predecessor(protocol):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    identity, location = created.json()["connection_id"], created.headers["location"]
    # Synthetic pre-existing activation is fixture setup, not product activation evidence.
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.model_connections SET active_revision=1,credential_generation=4,state='active' "
            "WHERE connection_id=%s",
            (identity,),
        )
    value = {"expected_revision": 1, "settings": settings("Revised")}
    requests = [protocol.headers(protocol.session), protocol.headers(protocol.session)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(lambda h: post(protocol, location + "/revisions", value, h), requests)
        )
    assert sorted(r.status_code for r in responses) == [200, 409]
    current = protocol.client.get(location).json()
    assert current["revision"] == 2 and current["active_revision"] == 1
    assert current["credential_generation"] == 4 and current["state"] == "draft"
    assert protocol.database.observe(
        "SELECT revision,settings->>'name' FROM aep.model_connection_revisions "
        "WHERE tenant_id=%s AND connection_id=%s ORDER BY revision",
        (protocol.tenant, identity),
    ) == [(1, "Unqualified model"), (2, "Revised")]
    for statement in (
        "UPDATE aep.model_connection_revisions SET candidate_digest=candidate_digest",
        "DELETE FROM aep.model_connection_revisions",
    ):
        with protocol.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            with pytest.raises(InsufficientPrivilege):
                db.execute(statement)


def test_revision_lock_wait_does_not_block_session_bootstrap(protocol):
    saved = post(protocol, protocol.base, {"settings": settings()})
    assert saved.status_code == 201
    location = saved.headers["location"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        with protocol.database.connect(runtime=True) as blocker:
            blocker.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            assert blocker.execute(
                "SELECT revision FROM aep.model_connections WHERE connection_id=%s FOR UPDATE",
                (saved.json()["connection_id"],),
            ).fetchone() == (1,)
            # Timing fixture only: hold the existing head without changing it.
            pending = executor.submit(
                post,
                protocol,
                location + "/revisions",
                {"expected_revision": 1, "settings": settings("Replacement")},
            )
            try:
                deadline = time.monotonic() + 5
                while not protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline, "HTTP revision did not reach the head lock"
                    time.sleep(0.01)
                bootstrap = executor.submit(protocol.client.get, "/v1/session")
                completed, _ = wait([bootstrap], timeout=2)
                assert not pending.done(), "Revision escaped the held head lock"
            finally:
                blocker.rollback()
        revised = pending.result(timeout=5)
        assert revised.status_code == 200 and revised.json()["revision"] == 2
        assert bootstrap.result(timeout=5).status_code == 200
    assert completed, "Session bootstrap stalled until the unrelated draft head lock was released"
    assert protocol.database.observe(
        "SELECT revision,settings->>'name' FROM aep.model_connection_revisions "
        "WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    ) == [(1, "Unqualified model"), (2, "Replacement")]


@pytest.mark.parametrize("same_key", [False, True])
def test_waiting_writer_checks_committed_head_before_revision_join(protocol, same_key):
    created = post(protocol, protocol.base, {"settings": settings()})
    assert created.status_code == 201
    identity, location = created.json()["connection_id"], created.headers["location"]
    first_saved, release = Event(), Event()
    first_pid, second_pid = Queue(), Queue()
    first_key = uuid.uuid4().hex
    domain = Domain(None, ContractRegistry(), b"d" * 32, {}, "fixture")

    def write(first):
        value = {
            "expected_revision": 1,
            "settings": settings("First" if first or same_key else "Second"),
        }
        try:
            with (
                protocol.database.connect(runtime=True) as db,
                tenant_transaction(
                    db, tenant_id=protocol.tenant, principal_id=protocol.session["principal_id"]
                ),
            ):
                (first_pid if first else second_pid).put(db.info.backend_pid)
                service = ModelConnections(db, domain, protocol.session)
                result = domain.admitted(
                    db,
                    protocol.session,
                    first_key if first or same_key else uuid.uuid4().hex,
                    "revise_tenant_model_connection",
                    location + "/revisions",
                    value,
                    lambda _: service.save(value, identity),
                )
                if first:
                    # Timing fixture only: the product already wrote its revision,
                    # head and receipt. Delay their commit, never write them here.
                    first_saved.set()
                    assert release.wait(10), "Fixture commit gate was not released"
                return result[0], result[1]
        except HTTPException as exc:
            return exc.status_code, None

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(write, True)
        try:
            assert first_saved.wait(10), "First product save did not reach the commit gate"
            blocker = first_pid.get(timeout=1)
            second = pool.submit(write, False)
            waiter = second_pid.get(timeout=1)
            deadline = time.monotonic() + 5
            while not protocol.database.observe(
                "SELECT %s=ANY(pg_blocking_pids(%s))", (blocker, waiter)
            )[0][0]:
                assert time.monotonic() < deadline, "Second writer did not wait on the first"
                time.sleep(0.01)
            # Independent visibility before commit: neither fixture nor waiter
            # has pre-satisfied the current-revision transition.
            assert protocol.database.observe(
                "SELECT revision FROM aep.model_connections WHERE tenant_id=%s", (protocol.tenant,)
            ) == [(1,)]
        finally:
            release.set()
        results = first.result(timeout=5), second.result(timeout=5)
    assert [row[0] for row in results] == ([200, 200] if same_key else [200, 409])
    if same_key:
        assert results[0] == results[1]
    assert protocol.database.observe(
        "SELECT revision,settings->>'name' FROM aep.model_connection_revisions "
        "WHERE tenant_id=%s ORDER BY revision",
        (protocol.tenant,),
    ) == [(1, "Unqualified model"), (2, "First")]


def test_cross_scope_tenant_and_cursor_denial(protocol):
    first = post(protocol, protocol.base, {"settings": settings("First")})
    assert first.status_code == 201
    second = post(protocol, protocol.base, {"settings": settings("Second")})
    assert second.status_code == 201
    page = protocol.client.get(protocol.base, params={"limit": 1}).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    tail = protocol.client.get(protocol.base, params={"limit": 1, "cursor": page["next_cursor"]})
    assert tail.status_code == 200 and tail.json()["next_cursor"] is None
    assert tail.json()["items"][0]["connection_id"] != page["items"][0]["connection_id"]
    assert (
        protocol.client.get(
            protocol.base.replace(protocol.tenant, protocol.other_tenant)
        ).status_code
        == 404
    )
    project = post(
        protocol, f"/v1/tenants/{protocol.tenant}/projects", {"display_name": "Scope"}
    ).json()["application_project_id"]
    project_base = f"/v1/tenants/{protocol.tenant}/projects/{project}/model-connections"
    # Tenant model administration does not imply project model visibility.
    grant(protocol, "run-operator", project)
    permissions = protocol.client.get(
        "/v1/session", params={"application_project_id": project}
    ).json()["project_permissions"]["permissions"]
    assert "project.models.read" in permissions
    assert "project.models.manage" not in permissions
    assert (
        protocol.client.get(project_base + "/" + first.json()["connection_id"]).status_code == 404
    )
    assert (
        protocol.client.get(project_base, params={"cursor": page["next_cursor"]}).status_code == 400
    )
    with protocol.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
        assert db.execute("SELECT count(*) FROM aep.model_connections").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM aep.model_connection_revisions").fetchone() == (0,)
    revoke(protocol, "tenant-model-administrator")
    assert protocol.client.get(protocol.base).status_code == 403


@pytest.mark.parametrize("identity", ["%00", "x" * 513])
def test_malformed_path_and_text_reject_before_receipt(protocol, identity):
    path = protocol.base + "/" + identity
    assert protocol.client.get(path).status_code == 422
    assert (
        post(
            protocol, path + "/revisions", {"expected_revision": 1, "settings": settings()}
        ).status_code
        == 422
    )
    for field, value in (("name", "\x00"), ("name", "  "), ("provider_profile_id", "\x00")):
        body = settings()
        body[field] = value
        assert post(protocol, protocol.base, {"settings": body}).status_code == 422
    body = settings()
    body["credential_value"] = "unsupported-field"
    assert post(protocol, protocol.base, {"settings": body}).status_code == 422
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(0,)]


def test_list_fetches_only_one_row_of_lookahead(protocol):
    for i in range(3):
        assert post(protocol, protocol.base, {"settings": settings(str(i))}).status_code == 201
    fetched = []

    class ObservedCursor(ServerCursor):
        def __next__(self):
            row = super().__next__()
            fetched.append((self.pgresult.ntuples, wire_size(row[4])))
            return row

    with protocol.database.connect(runtime=True) as db:
        db.server_cursor_factory = ObservedCursor
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        page = Page(
            Request({"type": "http", "query_string": b"limit=1"}),
            b"p" * 32,
            protocol.session,
            [],
            "model-connections",
        )
        result = ModelConnections(db, None, protocol.session).listing(page)
        assert len(result["items"]) == 1 and result["next_cursor"]
        assert db.execute("SELECT count(*) FROM pg_cursors").fetchone() == (0,)
    assert len(fetched) == 2 and all(count == 1 for count, _ in fetched)


def test_migration_preserves_existing_rows_and_fails_atomically_without_history(monkeypatch):
    migration = importlib.import_module("ai_support.db.migrate")
    original = migration_function("migrate_models")
    original_configurations = migration_function("migrate_model_configurations")
    original_credentials = migration_function("migrate_model_credentials")
    original_identity = migration_function("migrate_deployment_identity")
    original_evidence = migration_function("migrate_configuration_evidence")
    original_messages = migration_function("migrate_case_messages")
    original_message_application = migration_function("migrate_case_message_application")
    original_publication = migration_function("migrate_configuration_publication")
    original_qualifications = migration_function("migrate_model_qualifications")
    original_gateway = migration_function("migrate_model_gateway")
    original_user_sessions = migration_function("migrate_user_sessions")
    original_disablement = migration_function("migrate_federation_disablement")
    original_custom_roles = migration_function("migrate_custom_roles")
    original_model_disablement = migration_function("migrate_model_disablement")
    original_native_disablement = migration_function("migrate_native_profile_disablement")
    original_connection_disconnection = migration_function("migrate_connection_disconnection")
    original_catalog_checks = migration_function("migrate_model_catalog_checks")
    original_database = migration_function("migrate_original_database")
    monkeypatch.setattr(migration_module("migrate_models"), "migrate_models", lambda *_: None)
    monkeypatch.setattr(
        migration_module("migrate_model_configurations"),
        "migrate_model_configurations",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_credentials"), "migrate_model_credentials", lambda *_: None
    )
    # Migrations 15 and 31 through 36 require the deliberately absent predecessor chain.
    # Omit them during fixture setup. M43 stays excluded: this historical M7
    # conversion deliberately imports active project rows that M43 must reject.
    monkeypatch.setattr(
        migration_module("migrate_deployment_identity"),
        "migrate_deployment_identity",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_configuration_evidence"),
        "migrate_configuration_evidence",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_case_messages"), "migrate_case_messages", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_case_message_application"),
        "migrate_case_message_application",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_configuration_publication"),
        "migrate_configuration_publication",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_qualifications"),
        "migrate_model_qualifications",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_gateway"), "migrate_model_gateway", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_user_sessions"), "migrate_user_sessions", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_federation_disablement"),
        "migrate_federation_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_custom_roles"), "migrate_custom_roles", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_model_disablement"), "migrate_model_disablement", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_native_profile_disablement"),
        "migrate_native_profile_disablement",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_connection_disconnection"),
        "migrate_connection_disconnection",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_model_connection_disablement"),
        "migrate_model_connection_disablement",
        lambda *_: None,
    )
    # M48 cannot run while its M44 predecessor is omitted by this fixture.
    monkeypatch.setattr(
        migration_module("migrate_retained_workspace_lifecycle"),
        "migrate_retained_workspace_lifecycle",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_workspace_lifecycle"),
        "migrate_workspace_lifecycle",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_case_cancellation"), "migrate_case_cancellation", lambda *_: None
    )
    # M52 references the omitted model revisions; M53 requires M52.
    monkeypatch.setattr(
        migration_module("migrate_model_catalog_checks"),
        "migrate_model_catalog_checks",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_original_database"), "migrate_original_database", lambda *_: None
    )
    with fixture.DatabaseFixture() as database, fixture.ProtocolFixture(database) as protocol:
        monkeypatch.setattr(migration_module("migrate_models"), "migrate_models", original)
        monkeypatch.setattr(
            migration_module("migrate_model_configurations"),
            "migrate_model_configurations",
            original_configurations,
        )
        monkeypatch.setattr(
            migration_module("migrate_model_credentials"),
            "migrate_model_credentials",
            original_credentials,
        )
        monkeypatch.setattr(
            migration_module("migrate_deployment_identity"),
            "migrate_deployment_identity",
            original_identity,
        )
        monkeypatch.setattr(
            migration_module("migrate_configuration_evidence"),
            "migrate_configuration_evidence",
            original_evidence,
        )
        monkeypatch.setattr(
            migration_module("migrate_case_messages"), "migrate_case_messages", original_messages
        )
        monkeypatch.setattr(
            migration_module("migrate_case_message_application"),
            "migrate_case_message_application",
            original_message_application,
        )
        monkeypatch.setattr(
            migration_module("migrate_configuration_publication"),
            "migrate_configuration_publication",
            original_publication,
        )
        monkeypatch.setattr(
            migration_module("migrate_model_qualifications"),
            "migrate_model_qualifications",
            original_qualifications,
        )
        monkeypatch.setattr(
            migration_module("migrate_model_gateway"), "migrate_model_gateway", original_gateway
        )
        monkeypatch.setattr(
            migration_module("migrate_user_sessions"),
            "migrate_user_sessions",
            original_user_sessions,
        )
        monkeypatch.setattr(
            migration_module("migrate_federation_disablement"),
            "migrate_federation_disablement",
            original_disablement,
        )
        monkeypatch.setattr(
            migration_module("migrate_custom_roles"), "migrate_custom_roles", original_custom_roles
        )
        monkeypatch.setattr(
            migration_module("migrate_model_disablement"),
            "migrate_model_disablement",
            original_model_disablement,
        )
        monkeypatch.setattr(
            migration_module("migrate_native_profile_disablement"),
            "migrate_native_profile_disablement",
            original_native_disablement,
        )
        monkeypatch.setattr(
            migration_module("migrate_connection_disconnection"),
            "migrate_connection_disconnection",
            original_connection_disconnection,
        )
        monkeypatch.setattr(
            migration_module("migrate_model_catalog_checks"),
            "migrate_model_catalog_checks",
            original_catalog_checks,
        )
        monkeypatch.setattr(
            migration_module("migrate_original_database"),
            "migrate_original_database",
            original_database,
        )
        assert protocol.login()[0].status_code == 303
        protocol.session = protocol.client.get("/v1/session").json()
        created = post(
            protocol, f"/v1/tenants/{protocol.tenant}/projects", {"display_name": "Migration"}
        )
        assert created.status_code == 202
        project = created.json()["application_project_id"]
        grant(protocol, "run-operator", project)
        record = {
            "tenant_id": protocol.tenant,
            "application_project_id": project,
            "owner_scope": "project",
            "connection_id": "existing-model",
            "revision": 2,
            "settings": settings(),
            "candidate_digest": hashlib.sha256(canonical_json(settings())).hexdigest(),
            "credential_connection_id": "retained-credential",
            "credential_generation": 4,
            "active_revision": 1,
            "state": "active",
            "blocking_codes": [],
        }
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
            db.execute(
                "INSERT INTO aep.model_connections VALUES (%s,%s,%s,%s)",
                (protocol.tenant, project, record["connection_id"], Jsonb(record)),
            )
        with pytest.raises(ValueError, match="cannot be reconstructed"):
            migration.migrate(database.migration_urls, database.bindings)
        assert database.observe("SELECT record FROM aep.model_connections") == [(record,)]
        assert database.observe("SELECT to_regclass('aep.model_connection_revisions')") == [(None,)]
        record["active_revision"] = 2
        with database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            db.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
            db.execute("UPDATE aep.model_connections SET record=%s", (Jsonb(record),))
        migration.migrate(database.migration_urls, database.bindings)
        migration.migrate(database.migration_urls, database.bindings)
        location = (
            f"/v1/tenants/{protocol.tenant}/projects/{project}/model-connections/existing-model"
        )
        assert protocol.client.get(location).json() == record
        assert database.observe(
            "SELECT revision,settings,credential_connection_id FROM aep.model_connection_revisions"
        ) == [(2, record["settings"], "retained-credential")]
