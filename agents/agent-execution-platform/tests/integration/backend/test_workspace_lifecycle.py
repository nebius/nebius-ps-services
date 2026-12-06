"""Native empty-workspace suspension and retained immutable command evidence."""

import hashlib
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from queue import Queue

import pytest
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb
from tests.integration.backend import test_cloud_workspaces as workspace_tests
from tests.integration.backend.test_cloud_workspaces import create, runtime_scope
from tests.integration.backend.test_cloud_workspaces import database as database
from tests.integration.backend.test_model_connection_drafts import grant

pytestmark = pytest.mark.local_network
workspace_protocol = workspace_tests.protocol


@pytest.fixture
def protocol(workspace_protocol):
    result = workspace_protocol
    grant(result, "tenant-administrator")
    tenant_session = result.client.get("/v1/session").json()
    role = result.client.post(
        f"/v1/tenants/{result.tenant}/access/roles",
        json={
            "name": "Workspace lifecycle trial",
            "scope": "project",
            "permissions": ["project.workspaces.manage"],
        },
        headers=result.headers(tenant_session),
    )
    assert role.status_code == 200, role.status_code
    result.lifecycle_role = role.json()["role_id"]
    grant(result, result.lifecycle_role, result.project)
    result.session = result.client.get(
        "/v1/session", params={"application_project_id": result.project}
    ).json()
    yield result


def command(workspace, **changes):
    return {
        "action": "suspend",
        "expected_head_revision_id": workspace["head_revision_id"],
        "expected_lifecycle_revision": workspace["lifecycle_revision"],
        "active_work_disposition": "reject_if_active",
        **changes,
    }


def suspend(protocol, workspace, *, value=None, headers=None):
    return protocol.client.post(
        protocol.base + "/" + workspace["cloud_workspace_id"] + "/lifecycle",
        json=command(workspace) if value is None else value,
        headers=protocol.headers(protocol.session) if headers is None else headers,
    )


def test_empty_suspend_exact_replay_status_and_readable_metadata(protocol):
    created = create(protocol)
    assert created.status_code == 201
    workspace = created.json()
    headers = protocol.headers(protocol.session)
    response = suspend(protocol, workspace, headers=headers)
    assert response.status_code == 202, f"Suspension returned HTTP {response.status_code}"
    operation = response.json()
    assert operation["kind"] == "workspace_lifecycle"
    assert operation["state"] == "succeeded"
    assert operation["originating_operation_id"] == "change_workspace_lifecycle"
    assert operation["originating_principal_id"] == protocol.person
    assert operation["target_id"] == workspace["cloud_workspace_id"]
    assert operation["result_artifact_id"] is operation["reason_code"] is None
    assert protocol.client.get(response.headers["Location"]).json() == operation
    assert suspend(protocol, workspace, headers=headers).json() == operation
    assert suspend(protocol, workspace).status_code == 409
    saved = protocol.client.get(created.headers["Location"])
    assert saved.status_code == 200
    assert saved.json() == {**workspace, "state": "suspended", "lifecycle_revision": 1}
    assert protocol.client.get(protocol.base).json()["items"] == [saved.json()]
    for suffix in ("members", "capability-selection"):
        assert protocol.client.get(created.headers["Location"] + "/" + suffix).status_code == 200
    for table in ("access_audit", "access_outbox"):
        assert protocol.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s AND record->>'operation'='change_workspace_lifecycle'",
            (protocol.tenant,),
        ) == [(1,)]


@pytest.mark.parametrize(
    "changes,status",
    [
        ({"action": "archive"}, 409),
        ({"action": "restore"}, 409),
        ({"action": "delete"}, 409),
        ({"active_work_disposition": "cancel_and_drain"}, 409),
        ({"expected_head_revision_id": "unknown"}, 409),
        ({"expected_lifecycle_revision": 1}, 409),
        ({"expected_lifecycle_revision": True}, 422),
        ({"expected_lifecycle_revision": 9007199254740992}, 400),
    ],
)
def test_unsupported_or_stale_commands_have_no_transition(protocol, changes, status):
    workspace = create(protocol).json()
    response = suspend(protocol, workspace, value=command(workspace, **changes))
    assert response.status_code == status, f"Suspension returned HTTP {response.status_code}"
    assert (
        protocol.client.get(protocol.base + "/" + workspace["cloud_workspace_id"]).json()
        == workspace
    )


def snapshots(protocol):
    with protocol.database.connect() as db:
        runtime_scope(db, protocol)
        return {
            table: db.execute(
                f"SELECT row_to_json(r) FROM aep.{table} r WHERE tenant_id=%s ORDER BY row_to_json(r)::text",
                (protocol.tenant,),
            ).fetchall()
            for table in (
                "cloud_workspaces",
                "workspace_memberships",
                "workspace_capability_selections",
                "workspace_suspensions",
                "access_audit",
                "access_outbox",
                "idempotency_requests",
            )
        }


@pytest.mark.parametrize(
    "table",
    [
        "workspace_suspensions",
        "cloud_workspaces",
        "access_audit",
        "access_outbox",
        "idempotency_requests",
    ],
)
def test_failed_transaction_retains_original_and_has_no_partial_evidence(protocol, table):
    workspace = create(protocol).json()
    before = snapshots(protocol)
    with protocol.database.connect() as db:
        db.execute(
            "CREATE FUNCTION aep.reject_lifecycle_trial() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Synthetic lifecycle failure'; END $$"
        )
        db.execute(
            f"CREATE TRIGGER reject_lifecycle_trial BEFORE INSERT OR UPDATE ON aep.{table} FOR EACH ROW EXECUTE FUNCTION aep.reject_lifecycle_trial()"
        )
    try:
        assert suspend(protocol, workspace).status_code == 500
        assert snapshots(protocol) == before
    finally:
        with protocol.database.connect() as db:
            db.execute(f"DROP TRIGGER reject_lifecycle_trial ON aep.{table}")
            db.execute("DROP FUNCTION aep.reject_lifecycle_trial()")


def quota(db, protocol, workspace):
    db.execute(
        "INSERT INTO aep.workspace_upload_quota(tenant_id,application_project_id,cloud_workspace_id,limit_bytes) VALUES(%s,%s,%s,1048576)",
        (protocol.tenant, protocol.project, workspace["cloud_workspace_id"]),
    )


def wait_blocked(protocol, pid, count=1):
    deadline = time.monotonic() + 5
    while (
        protocol.database.observe(
            "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", (pid,)
        )[0][0]
        < count
    ):
        assert time.monotonic() < deadline, "Command did not reach the declared lock"
        time.sleep(0.01)


def test_settled_quota_writer_winner_preserves_quota_and_allows_suspend(protocol):
    workspace = create(protocol).json()
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect(runtime=True) as db:
            runtime_scope(db, protocol)
            quota(db, protocol, workspace)
            pending = workers.submit(suspend, protocol, workspace)
            wait_blocked(protocol, db.info.backend_pid)
        assert pending.result(timeout=10).status_code == 202
    assert protocol.client.get(protocol.base + "/" + workspace["cloud_workspace_id"]).json() == {
        **workspace,
        "state": "suspended",
        "lifecycle_revision": 1,
    }
    assert protocol.database.observe(
        "SELECT limit_bytes,reserved_bytes,retained_bytes,manifest_bytes,revision_count "
        "FROM aep.workspace_upload_quota WHERE cloud_workspace_id=%s",
        (workspace["cloud_workspace_id"],),
    ) == [(1048576, 0, 0, 0, 0)]


def test_suspend_winner_fences_waiting_direct_sql_writer(protocol):
    workspace = create(protocol).json()
    child_pid = Queue()

    def writer():
        with protocol.database.connect(runtime=True) as db:
            runtime_scope(db, protocol)
            child_pid.put(db.info.backend_pid)
            quota(db, protocol, workspace)

    with ThreadPoolExecutor(max_workers=2) as workers:
        with protocol.database.connect(runtime=True) as blocker:
            runtime_scope(blocker, protocol)
            blocker.execute(
                "SELECT record FROM aep.cloud_workspaces WHERE cloud_workspace_id=%s FOR UPDATE",
                (workspace["cloud_workspace_id"],),
            )
            pending = workers.submit(suspend, protocol, workspace)
            wait_blocked(protocol, blocker.info.backend_pid)
            child = workers.submit(writer)
            pid = child_pid.get(timeout=5)
            deadline = time.monotonic() + 5
            while (
                protocol.database.observe("SELECT cardinality(pg_blocking_pids(%s))", (pid,))[0][0]
                == 0
            ):
                assert time.monotonic() < deadline, (
                    "Child writer did not reach the workspace lock queue"
                )
                time.sleep(0.01)
        assert pending.result(timeout=10).status_code == 202
        with pytest.raises(CheckViolation):
            child.result(timeout=10)


def test_current_manage_permission_required_for_replay_and_status(protocol):
    workspace = create(protocol).json()
    headers = protocol.headers(protocol.session)
    response = suspend(protocol, workspace, headers=headers)
    assert response.status_code == 202
    with protocol.database.connect() as db:
        runtime_scope(db, protocol)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND role_id=%s",
            (protocol.tenant, protocol.lifecycle_role),
        )
    before = snapshots(protocol)
    assert suspend(protocol, workspace, headers=headers).status_code == 403
    assert protocol.client.get(response.headers["Location"]).status_code == 403
    assert snapshots(protocol) == before


@pytest.mark.parametrize("replay", [False, True])
def test_expiry_after_admission_lock_wait_cannot_write_or_replay(protocol, replay):
    workspace = create(protocol).json()
    headers = protocol.headers(protocol.session)
    if replay:
        assert suspend(protocol, workspace, headers=headers).status_code == 202
    before = snapshots(protocol)
    key = (
        protocol.tenant,
        protocol.person,
        "change_workspace_lifecycle",
        protocol.base + "/" + workspace["cloud_workspace_id"] + "/lifecycle",
        headers["Idempotency-Key"],
    )
    with protocol.database.connect() as db:
        runtime_scope(db, protocol)
        db.execute(
            "UPDATE aep.sessions SET expires_at=clock_timestamp()+interval '0.6 seconds' WHERE tenant_id=%s",
            (protocol.tenant,),
        )
    with ThreadPoolExecutor(max_workers=1) as workers:
        with protocol.database.connect() as blocker:
            blocker.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(key),)
            )
            pending = workers.submit(suspend, protocol, workspace, headers=headers)
            wait_blocked(protocol, blocker.info.backend_pid)
            time.sleep(0.8)
        assert pending.result(timeout=10).status_code == 401
    assert snapshots(protocol) == before


def test_sticky_head_child_guards_and_original_actor_rls(protocol):
    workspace = create(protocol).json()
    assert suspend(protocol, workspace).status_code == 202
    before = snapshots(protocol)
    for statement in (
        "UPDATE aep.cloud_workspaces SET record=record",
        "UPDATE aep.cloud_workspaces SET record=jsonb_set(record,'{state}','\"active\"'::jsonb)",
    ):
        with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
            runtime_scope(db, protocol)
            db.execute(statement)
    with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as db:
        runtime_scope(db, protocol)
        quota(db, protocol, workspace)
    with protocol.database.connect(runtime=True) as db:
        runtime_scope(db, protocol, principal="another-user")
        assert db.execute("SELECT record FROM aep.workspace_suspensions").fetchall() == []
    assert snapshots(protocol) == before


def test_initial_suspended_insert_and_wrong_selection_digest_fail_closed(protocol):
    original = create(protocol).json()
    for state in ("suspended", "active"):
        identity = secrets.token_hex(16)
        record = {**original, "cloud_workspace_id": identity, "state": state}
        scope = {
            "tenant_id": protocol.tenant,
            "application_project_id": protocol.project,
            "cloud_workspace_id": identity,
        }
        with protocol.database.connect(runtime=True) as db:
            runtime_scope(db, protocol)
            if state == "suspended":
                with pytest.raises(CheckViolation), db.transaction():
                    db.execute(
                        "INSERT INTO aep.cloud_workspaces VALUES(%s,%s,%s,%s,1,%s,%s)",
                        (
                            *scope.values(),
                            protocol.person,
                            Jsonb(record),
                            hashlib.sha256(identity.encode()).digest(),
                        ),
                    )
                continue
            db.execute(
                "INSERT INTO aep.cloud_workspaces VALUES(%s,%s,%s,%s,1,%s,%s)",
                (
                    *scope.values(),
                    protocol.person,
                    Jsonb(record),
                    hashlib.sha256(identity.encode()).digest(),
                ),
            )
            db.execute(
                "INSERT INTO aep.workspace_memberships VALUES(%s,%s,%s,%s,0,%s)",
                (
                    *scope.values(),
                    protocol.person,
                    Jsonb(
                        {
                            **scope,
                            "revision": 0,
                            "members": [{"principal_id": protocol.person, "role": "owner"}],
                        }
                    ),
                ),
            )
            db.execute(
                "INSERT INTO aep.workspace_capability_selections VALUES(%s,%s,%s,1,%s)",
                (
                    *scope.values(),
                    Jsonb(
                        {
                            **scope,
                            "revision": 1,
                            "denial_generation": 0,
                            "installation_ids": [],
                            "tool_selections": [],
                            "digest": "0" * 64,
                        }
                    ),
                ),
            )
            assert db.execute(
                "SELECT aep.workspace_suspendable(%s,%s,%s)", tuple(scope.values())
            ).fetchone() == (False,)
        assert suspend(protocol, record).status_code == 409
