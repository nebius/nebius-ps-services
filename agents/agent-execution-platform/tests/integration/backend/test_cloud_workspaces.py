"""Actual HTTPS/PostgreSQL workspace metadata with independent storage observations."""

import hashlib
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import UTC, datetime

import pytest
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege, RaiseException
from psycopg.types.json import Jsonb
from tests.integration.backend.test_agent_drafts import database as database
from tests.integration.backend.test_agent_drafts import fixture

from ai_support.contracts import ContractRegistry, canonical_json

pytestmark = pytest.mark.local_network
TABLES = ("cloud_workspaces", "workspace_memberships", "workspace_capability_selections")


@pytest.fixture
def protocol(database):
    with fixture.ProtocolFixture(database) as result:
        assert result.login()[0].status_code == 303
        session = result.client.get("/v1/session").json()
        created = result.client.post(
            f"/v1/tenants/{result.tenant}/projects",
            json={"display_name": "Workspace trial"},
            headers=result.headers(session),
        )
        assert created.status_code == 202
        result.project = created.json()["application_project_id"]
        result.base = f"/v1/tenants/{result.tenant}/projects/{result.project}/workspaces"
        result.session = result.client.get(
            "/v1/session", params={"application_project_id": result.project}
        ).json()
        yield result


def create(protocol, value=None, headers=None):
    return protocol.client.post(
        protocol.base,
        json=value if value is not None else {"name": "Private research"},
        headers=headers or protocol.headers(protocol.session),
    )


def observed(protocol, table):
    return protocol.database.observe(
        f"SELECT record FROM aep.{table} WHERE tenant_id=%s AND application_project_id=%s",
        (protocol.tenant, protocol.project),
    )


def test_create_initial_state_atomic_receipt_and_no_execution(protocol):
    headers = protocol.headers(protocol.session)
    before = protocol.database.observe(
        "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s", (protocol.tenant,)
    )
    result = create(protocol, headers=headers)
    assert result.status_code == 201
    record = result.json()
    assert record["owner_principal_id"] == protocol.person
    assert record["visibility"] == "private" and record["state"] == "active"
    assert record["head_revision_id"] is None and record["accepted_specification_head"] is None
    assert record["lifecycle_revision"] == 0 and record["capability_selection_revision"] == 1
    assert observed(protocol, "cloud_workspaces") == [(record,)]
    membership = observed(protocol, "workspace_memberships")[0][0]
    assert membership["revision"] == 0
    assert membership["members"] == [{"principal_id": protocol.person, "role": "owner"}]
    selection = observed(protocol, "workspace_capability_selections")[0][0]
    assert selection["revision"] == 1 and selection["denial_generation"] == 0
    assert selection["installation_ids"] == selection["tool_selections"] == []
    digest = selection.pop("digest")
    assert digest == hashlib.sha256(canonical_json(selection)).hexdigest()
    assert protocol.client.get(result.headers["Location"]).json() == record
    assert protocol.client.get(protocol.base).json() == {"items": [record], "next_cursor": None}
    assert result.headers["Cache-Control"] == "no-store"
    assert result.headers["Idempotency-Key-Expires-At"]
    assert create(protocol, headers=headers).json() == record
    assert create(protocol, {"name": "Changed"}, headers).status_code == 409
    assert all(len(observed(protocol, table)) == 1 for table in TABLES)
    for table in ("access_audit", "access_outbox"):
        assert protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s AND record->>'operation'='create_cloud_workspace'",
            (protocol.tenant,),
        ) == [(1,)]
    assert (
        protocol.database.observe(
            "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s", (protocol.tenant,)
        )
        == before
    )
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.commands WHERE tenant_id=%s", (protocol.tenant,)
    ) == [(0,)]


@pytest.mark.parametrize(
    "value",
    [
        {"name": ""},
        {"name": " "},
        {"name": "x" * 121},
        {"name": "bad\x00name"},
        {"name": "Private", "visibility": "shared"},
        {"name": True},
    ],
)
def test_invalid_create_allocates_nothing(protocol, value):
    assert create(protocol, value).status_code == 422
    assert all(observed(protocol, table) == [] for table in TABLES)


def test_concurrent_same_key_creates_once(protocol):
    headers = protocol.headers(protocol.session)
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(create, protocol, headers=headers) for _ in range(2)]
        responses = [future.result(timeout=10) for future in futures]
    assert [response.status_code for response in responses] == [201, 201]
    assert responses[0].json() == responses[1].json()
    assert all(len(observed(protocol, table)) == 1 for table in TABLES)


@pytest.mark.parametrize(
    "table", [*TABLES, "access_audit", "access_outbox", "idempotency_requests"]
)
def test_initialization_failure_rolls_back_every_owned_row(protocol, table):
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_workspace() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Synthetic failure'; END $$"
        )
        db.execute(
            f"CREATE TRIGGER reject_workspace BEFORE INSERT ON aep.{table} FOR EACH ROW EXECUTE FUNCTION aep.reject_workspace()"
        )
    try:
        assert create(protocol).status_code == 500
        assert all(observed(protocol, name) == [] for name in TABLES)
        assert protocol.database.observe(
            "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND operation='create_cloud_workspace'",
            (protocol.tenant,),
        ) == [(0,)]
        for journal in ("access_audit", "access_outbox"):
            assert protocol.database.observe(
                f"SELECT count(*) FROM aep.{journal} WHERE tenant_id=%s AND record->>'operation'='create_cloud_workspace'",
                (protocol.tenant,),
            ) == [(0,)]
    finally:
        with protocol.database.connect() as db:
            db.execute(f"DROP TRIGGER reject_workspace ON aep.{table}")
            db.execute("DROP FUNCTION aep.reject_workspace()")


def become_peer(protocol, role):
    person, subject, group = (secrets.token_hex(16) for _ in range(3))
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "INSERT INTO aep.principals SELECT tenant_id,%s,identity_provider_id,issuer,%s,email,display_name,'active',1 "
            "FROM aep.principals WHERE tenant_id=%s AND principal_id=%s",
            (person, subject, protocol.tenant, protocol.person),
        )
        db.execute(
            "INSERT INTO aep.groups VALUES (%s,%s,'Peer group',%s,1)",
            (protocol.tenant, group, protocol.project),
        )
        db.execute(
            "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
            (protocol.tenant, group, person),
        )
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
            (protocol.tenant, secrets.token_hex(16), group, role, protocol.project),
        )
    assert protocol.login(claims={"sub": subject})[0].status_code == 303
    protocol.session = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()
    assert protocol.session["principal_id"] == person
    return person


def grant_peer_run_operator(protocol):
    """Explicit fixture authority setup, outside every graded denial/read window."""
    person = protocol.session["principal_id"]
    assert person != protocol.person
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        groups = db.execute(
            "SELECT m.group_id FROM aep.group_memberships m JOIN aep.groups g "
            "ON g.tenant_id=m.tenant_id AND g.group_id=m.group_id "
            "WHERE m.tenant_id=%s AND m.user_id=%s AND g.application_project_id=%s",
            (protocol.tenant, person, protocol.project),
        ).fetchall()
        assert len(groups) == 1
        db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'run-operator',%s,1)",
            (protocol.tenant, secrets.token_hex(16), groups[0][0], protocol.project),
        )
    # This scoped session GET is a product exercise after the fixture grant.
    protocol.session = protocol.client.get(
        "/v1/session", params={"application_project_id": protocol.project}
    ).json()
    assert protocol.session["principal_id"] == person


@pytest.mark.parametrize("role", ["user", "project-administrator"])
def test_project_peer_or_administrator_cannot_read_private_workspace(protocol, role):
    owner = create(protocol)
    assert owner.status_code == 201
    become_peer(protocol, role)
    if role == "user":
        assert (
            "project.workspaces.read" not in protocol.session["project_permissions"]["permissions"]
        )
        before = metadata_read_state(protocol)
        assert protocol.client.get(owner.headers["Location"]).status_code == 403
        assert protocol.client.get(protocol.base).status_code == 403
        assert create(protocol).status_code == 403
        assert metadata_read_state(protocol) == before
        grant_peer_run_operator(protocol)
    assert {"project.workspaces.read", "project.workspaces.create"} <= set(
        protocol.session["project_permissions"]["permissions"]
    )
    before = metadata_read_state(protocol)
    assert protocol.client.get(owner.headers["Location"]).status_code == 404
    assert protocol.client.get(protocol.base).json() == {"items": [], "next_cursor": None}
    assert metadata_read_state(protocol) == before
    peer = create(protocol)
    assert peer.status_code == 201
    assert protocol.client.get(protocol.base).json()["items"] == [peer.json()]


@pytest.mark.parametrize(
    "change,status", [("project", 403), ("principal", 401), ("permission", 404)]
)
def test_current_authority_precedes_receipt_replay(protocol, change, status):
    headers = protocol.headers(protocol.session)
    assert create(protocol, headers=headers).status_code == 201
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        if change == "project":
            db.execute(
                "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}','\"suspended\"'::jsonb) WHERE tenant_id=%s AND application_project_id=%s",
                (protocol.tenant, protocol.project),
            )
        elif change == "principal":
            db.execute(
                "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
                (protocol.tenant, protocol.person),
            )
        else:
            db.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
                (protocol.tenant, protocol.project),
            )
    assert create(protocol, headers=headers).status_code == status
    assert all(len(observed(protocol, table)) == 1 for table in TABLES)


def runtime_scope(db, protocol, *, tenant=None, project=None, principal=None):
    for key, value in (
        ("aep.tenant_id", tenant or protocol.tenant),
        ("aep.project_id", project or protocol.project),
        ("aep.principal_id", principal or protocol.person),
    ):
        db.execute("SELECT set_config(%s,%s,true)", (key, value))


def test_forced_rls_is_principal_project_tenant_scoped_and_immutable(protocol):
    assert create(protocol).status_code == 201
    before = {table: observed(protocol, table) for table in TABLES}
    for context in ({}, {"principal": "foreign"}, {"project": "foreign"}, {"tenant": "foreign"}):
        with protocol.database.connect(runtime=True) as db:
            if context:
                runtime_scope(db, protocol, **context)
            for table in TABLES:
                assert db.execute(f"SELECT record FROM aep.{table}").fetchall() == []
            assert db.execute("UPDATE aep.cloud_workspaces SET record=record").rowcount == 0
    with protocol.database.connect(runtime=True) as db:
        runtime_scope(db, protocol)
        for table in TABLES:
            assert len(db.execute(f"SELECT record FROM aep.{table}").fetchall()) == 1
        # Migration 13 permits guarded owner file-head updates, including a no-op.
        assert db.execute("UPDATE aep.cloud_workspaces SET record=record").rowcount == 1
    assert {table: observed(protocol, table) for table in TABLES} == before
    with (
        pytest.raises(RaiseException, match="Workspace metadata is immutable"),
        protocol.database.connect(runtime=True) as db,
    ):
        runtime_scope(db, protocol)
        db.execute(
            "UPDATE aep.cloud_workspaces SET record=jsonb_set(record,'{name}',to_jsonb(%s::text))",
            ("Forbidden metadata change",),
        )
    with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
        runtime_scope(db, protocol)
        db.execute("DELETE FROM aep.workspace_memberships")
    assert {table: observed(protocol, table) for table in TABLES} == before


def test_initial_workspace_cannot_commit_without_membership_and_selection(protocol):
    record = create(protocol).json()
    identity = secrets.token_hex(16)
    record["cloud_workspace_id"] = identity
    with pytest.raises(ForeignKeyViolation), protocol.database.connect(runtime=True) as db:
        runtime_scope(db, protocol)
        db.execute(
            "INSERT INTO aep.cloud_workspaces VALUES (%s,%s,%s,%s,1,%s,%s)",
            (
                protocol.tenant,
                protocol.project,
                identity,
                protocol.person,
                Jsonb(record),
                hashlib.sha256(identity.encode()).digest(),
            ),
        )
    assert len(observed(protocol, "cloud_workspaces")) == 1


@pytest.mark.parametrize(
    "header,value,status",
    [
        ("Origin", "https://foreign.example.invalid", 403),
        ("X-CSRF-Token", "wrong", 403),
        ("X-AEP-Contract-Identity", "bad", 422),
        ("X-AEP-Contract-Identity", "0" * 64, 409),
        ("Idempotency-Key", "bad.key.with.dots", 400),
    ],
)
def test_invalid_mutation_headers_create_nothing(protocol, header, value, status):
    headers = protocol.headers(protocol.session)
    headers[header] = value
    assert create(protocol, headers=headers).status_code == status
    assert all(observed(protocol, table) == [] for table in TABLES)


def test_partial_oversized_query_and_foreign_scope_requests_are_rejected(protocol):
    headers = {**protocol.headers(protocol.session), "Content-Type": "application/json"}
    assert (
        protocol.client.post(protocol.base, content=b'{"name":', headers=headers).status_code == 400
    )
    assert (
        protocol.client.post(
            protocol.base, content=b" " * (1024 * 1024 + 1), headers=headers
        ).status_code
        == 413
    )
    assert (
        protocol.client.post(
            protocol.base + "?unknown=1", json={"name": "Private"}, headers=headers
        ).status_code
        == 400
    )
    foreign = protocol.base.replace(protocol.tenant, protocol.other_tenant)
    assert (
        protocol.client.post(foreign, json={"name": "Private"}, headers=headers).status_code == 404
    )
    assert protocol.client.get(foreign).status_code == 404
    assert all(observed(protocol, table) == [] for table in TABLES)


def test_pages_are_bounded_private_and_bound_to_current_principal(protocol):
    expected = {create(protocol, {"name": str(i)}).json()["cloud_workspace_id"] for i in range(7)}
    seen, cursor, first_cursor = set(), None, None
    for _ in range(3):
        page = protocol.client.get(
            protocol.base, params={"limit": 3, **({"cursor": cursor} if cursor else {})}
        )
        assert page.status_code == 200 and len(page.content) < 1024 * 1024
        value = page.json()
        assert len(value["items"]) <= 3
        identities = {item["cloud_workspace_id"] for item in value["items"]}
        assert not seen & identities
        seen |= identities
        cursor = value["next_cursor"]
        if first_cursor is None:
            first_cursor = cursor
    assert seen == expected and cursor is None
    for suffix in ("?limit=0", "?limit=101", "?limit=1&limit=2", "?cursor=invalid", "?other=1"):
        assert protocol.client.get(protocol.base + suffix).status_code == 400
    become_peer(protocol, "project-administrator")
    assert protocol.client.get(protocol.base, params={"cursor": first_cursor}).status_code == 400
    assert protocol.client.get(protocol.base).json()["items"] == []


def test_expired_session_after_idempotency_lock_wait_cannot_replay(protocol):
    headers = protocol.headers(protocol.session)
    assert create(protocol, headers=headers).status_code == 201
    scope = (
        protocol.tenant,
        protocol.person,
        "create_cloud_workspace",
        protocol.base,
        headers["Idempotency-Key"],
    )
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '0.6 seconds' WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),))
            pending = workers.submit(create, protocol, headers=headers)
            time.sleep(1.2)
            assert not pending.done()
        assert pending.result(timeout=10).status_code == 401
    assert all(len(observed(protocol, table)) == 1 for table in TABLES)


@pytest.mark.parametrize("replay", [False, True])
def test_logout_serializes_with_admission_and_replay(protocol, replay):
    headers = protocol.headers(protocol.session)
    if replay:
        assert create(protocol, headers=headers).status_code == 201
    scope = (
        protocol.tenant,
        protocol.person,
        "create_cloud_workspace",
        protocol.base,
        headers["Idempotency-Key"],
    )
    with ThreadPoolExecutor(max_workers=2) as workers:
        with protocol.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
            )
            pending = workers.submit(create, protocol, headers=headers)
            try:
                deadline = time.monotonic() + 5
                while not protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline, "Workspace request did not reach retry lock"
                    time.sleep(0.01)
                logout = workers.submit(
                    protocol.client.post, "/auth/logout", headers=protocol.headers(protocol.session)
                )
                completed, _ = wait([logout], timeout=0.3)
            finally:
                blocker.rollback()
        admitted = pending.result(timeout=5)
        logged_out = logout.result(timeout=5)
    assert not completed, (
        "Logout revoked the session while an admitted workspace request remained blocked"
    )
    assert admitted.status_code == 201 and logged_out.status_code == 303
    assert create(protocol, headers=headers).status_code == 401
    assert all(len(observed(protocol, table)) == 1 for table in TABLES)


def metadata_read_state(protocol, *, extra_tables=()):
    """Independent saved-row observer, never an API or authority mutation."""
    return {
        table: protocol.database.observe(
            f"SELECT to_jsonb(t) FROM aep.{table} t WHERE tenant_id=%s ORDER BY to_jsonb(t)::text",
            (protocol.tenant,),
        )
        for table in (
            *TABLES,
            "tenants",
            "access_projects",
            "access_audit",
            "access_outbox",
            "access_denials",
            "idempotency_requests",
            "commands",
            *extra_tables,
        )
    }


@pytest.mark.parametrize("head", [1, 2])
def test_metadata_reads_exact_records_and_selected_head_without_writes(protocol, head):
    identity = secrets.token_hex(16)
    scope = {
        "tenant_id": protocol.tenant,
        "application_project_id": protocol.project,
        "cloud_workspace_id": identity,
    }
    workspace = {
        **scope,
        "name": "Saved metadata fixture",
        "owner_principal_id": protocol.person,
        "visibility": "private",
        "state": "active",
        "head_revision_id": None,
        "accepted_specification_head": None,
        "capability_selection_revision": head,
        "lifecycle_revision": 0,
        "created_at": datetime.now(UTC).isoformat(),
    }
    membership = {
        **scope,
        "revision": 0,
        "members": [{"principal_id": protocol.person, "role": "owner"}],
    }
    selections = {}
    registry = ContractRegistry()
    registry.validate("CloudWorkspace", workspace)
    registry.validate("WorkspaceMembership", membership)
    for revision in (1, 2, 3):
        value = {
            **scope,
            "revision": revision,
            "installation_ids": [],
            "tool_selections": [],
            "denial_generation": revision - 1,
        }
        value["digest"] = hashlib.sha256(canonical_json(value)).hexdigest()
        registry.validate("WorkspaceCapabilitySelection", value)
        selections[revision] = value
    # Synthetic saved state, not a product create or selection transition. Existing
    # forced RLS and deferred ownership/head constraints remain active throughout.
    with protocol.database.connect() as db:
        runtime_scope(db, protocol)
        db.execute(
            "INSERT INTO aep.cloud_workspaces "
            "(tenant_id,application_project_id,cloud_workspace_id,owner_principal_id,"
            "capability_selection_revision,record,page_key) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (
                protocol.tenant,
                protocol.project,
                identity,
                protocol.person,
                head,
                Jsonb(workspace),
                hashlib.sha256(identity.encode()).digest(),
            ),
        )
        db.execute(
            "INSERT INTO aep.workspace_memberships VALUES (%s,%s,%s,%s,0,%s)",
            (protocol.tenant, protocol.project, identity, protocol.person, Jsonb(membership)),
        )
        for revision, value in selections.items():
            db.execute(
                "INSERT INTO aep.workspace_capability_selections VALUES (%s,%s,%s,%s,%s)",
                (protocol.tenant, protocol.project, identity, revision, Jsonb(value)),
            )
    # Independent committed-state verification precedes the GET-only window.
    assert observed(protocol, "cloud_workspaces") == [(workspace,)]
    assert observed(protocol, "workspace_memberships") == [(membership,)]
    assert protocol.database.observe(
        "SELECT revision,record FROM aep.workspace_capability_selections "
        "WHERE tenant_id=%s AND application_project_id=%s AND cloud_workspace_id=%s "
        "ORDER BY revision",
        (protocol.tenant, protocol.project, identity),
    ) == list(selections.items())
    before = metadata_read_state(protocol)
    for _ in range(2):
        for suffix, expected in (
            ("members", membership),
            ("capability-selection", selections[head]),
        ):
            result = protocol.client.get(protocol.base + "/" + identity + "/" + suffix)
            assert result.status_code == 200 and result.json() == expected
            assert result.headers["Cache-Control"] == "no-store"
            assert result.headers["X-Request-ID"]
    assert metadata_read_state(protocol) == before


@pytest.mark.parametrize("role", ["user", "project-administrator"])
def test_metadata_reads_hide_owner_records_from_project_peer_and_admin(protocol, role):
    created = create(protocol)
    assert created.status_code == 201
    become_peer(protocol, role)
    if role == "user":
        assert (
            "project.workspaces.read" not in protocol.session["project_permissions"]["permissions"]
        )
        before = metadata_read_state(protocol)
        for suffix in ("members", "capability-selection"):
            assert (
                protocol.client.get(created.headers["Location"] + "/" + suffix).status_code == 403
            )
        assert metadata_read_state(protocol) == before
        grant_peer_run_operator(protocol)
    assert "project.workspaces.read" in protocol.session["project_permissions"]["permissions"]
    before = metadata_read_state(protocol)
    for suffix in ("members", "capability-selection"):
        assert protocol.client.get(created.headers["Location"] + "/" + suffix).status_code == 404
    assert metadata_read_state(protocol) == before


@pytest.mark.parametrize(
    "change,status",
    [("project", 403), ("principal", 401), ("permission", 404), ("expired", 401), ("logout", 401)],
)
def test_metadata_reads_recheck_current_authority(protocol, change, status):
    created = create(protocol)
    assert created.status_code == 201
    for suffix in ("members", "capability-selection"):
        assert protocol.client.get(created.headers["Location"] + "/" + suffix).status_code == 200
    # Authority changes are explicit preconditions for the second, denied read window.
    if change == "logout":
        assert (
            protocol.client.post(
                "/auth/logout", headers=protocol.headers(protocol.session)
            ).status_code
            == 303
        )
    else:
        with protocol.database.connect() as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
            if change == "project":
                db.execute(
                    "UPDATE aep.access_projects SET record=jsonb_set(record,'{status}','\"suspended\"'::jsonb) "
                    "WHERE tenant_id=%s AND application_project_id=%s",
                    (protocol.tenant, protocol.project),
                )
            elif change == "principal":
                db.execute(
                    "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
                    (protocol.tenant, protocol.person),
                )
            elif change == "permission":
                db.execute(
                    "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s",
                    (protocol.tenant, protocol.project),
                )
            else:
                db.execute(
                    "UPDATE aep.sessions SET expires_at=clock_timestamp()-interval '1 second' WHERE tenant_id=%s",
                    (protocol.tenant,),
                )
    before = metadata_read_state(protocol)
    for suffix in ("members", "capability-selection"):
        assert protocol.client.get(created.headers["Location"] + "/" + suffix).status_code == status
    assert metadata_read_state(protocol) == before


def test_metadata_reads_reject_queries_bad_ids_and_foreign_scopes(protocol):
    created = create(protocol)
    assert created.status_code == 201
    path = created.headers["Location"]
    before = metadata_read_state(protocol)
    for suffix in ("members", "capability-selection"):
        for query in ("?revision=1", "?principal_id=peer", "?x=1&x=2"):
            assert protocol.client.get(path + "/" + suffix + query).status_code == 400
        for identity in ("bad%00id", "x" * 513):
            assert (
                protocol.client.get(protocol.base + "/" + identity + "/" + suffix).status_code
                == 422
            )
        for foreign in (
            path.replace(protocol.tenant, protocol.other_tenant),
            path.replace(protocol.project, "foreign-project"),
            protocol.base + "/unknown-workspace",
        ):
            assert protocol.client.get(foreign + "/" + suffix).status_code == 404
    assert metadata_read_state(protocol) == before


@pytest.mark.parametrize(
    "suffix,table",
    [
        ("members", "workspace_memberships"),
        ("capability-selection", "workspace_capability_selections"),
    ],
)
def test_metadata_reads_expiring_during_storage_wait_do_not_publish(protocol, suffix, table):
    created = create(protocol)
    assert created.status_code == 201
    with protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '2 seconds' WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    before = metadata_read_state(protocol)
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as blocker:
            blocker.execute(f"LOCK TABLE aep.{table} IN ACCESS EXCLUSIVE MODE")
            pending = workers.submit(
                protocol.client.get, created.headers["Location"] + "/" + suffix
            )
            deadline = time.monotonic() + 5
            try:
                while not protocol.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline, "Metadata read did not reach storage wait"
                    time.sleep(0.01)
                time.sleep(2.2)
                assert not pending.done()
            finally:
                blocker.rollback()
        assert pending.result(timeout=5).status_code == 401
    assert metadata_read_state(protocol) == before
