"""M48 forward upgrade preserves populated content and rolls back atomic DDL."""

import hashlib
import secrets

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.integration.backend import test_workspace_lifecycle as lifecycle
from tests.integration.backend import test_workspace_lifecycle_migration as lifecycle_migration
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase
from tests.integration.backend.test_workspace_lifecycle_migration import (
    create_historical_workspace,
    migrate_component,
    prepare_historical,
)
from tests.integration.backend.test_workspace_retained_lifecycle_native import children
from tests.integration.backend.test_workspace_upload_storage import QUOTA, manifest, ready, store

from ai_support.cloud_workspaces.retained_lifecycle_migration import (
    migrate_retained_workspace_lifecycle,
)
from ai_support.contracts import canonical_json

pytestmark = pytest.mark.local_network
protocol = lifecycle_migration.protocol


@pytest.fixture
def workspace(protocol):
    protocol.workspace = create_historical_workspace(protocol)["cloud_workspace_id"]
    return protocol


@pytest.fixture
def database():
    with OwnedDatabase(migrate_schemas=False) as result:
        prepare_historical(result, 47)
        yield result


def historical_suspend(protocol, saved, *, receipt_key=None):
    """Declared M48 SQL fixture/transition; never current API workflow evidence."""
    scope = protocol.tenant, protocol.project, saved["cloud_workspace_id"]
    with protocol.database.connect(runtime=True) as db:
        lifecycle.runtime_scope(db, protocol)
        db.execute(
            "SELECT record FROM aep.cloud_workspaces WHERE tenant_id=%s AND application_project_id=%s AND cloud_workspace_id=%s FOR UPDATE",
            scope,
        )
        assert db.execute("SELECT aep.workspace_suspendable(%s,%s,%s)", scope).fetchone() == (True,)
        operation_id = secrets.token_hex(16)
        now = db.execute("SELECT clock_timestamp()").fetchone()[0].isoformat()
        operation = {
            "tenant_id": protocol.tenant,
            "application_project_id": protocol.project,
            "operation_id": operation_id,
            "kind": "workspace_lifecycle",
            "target_id": saved["cloud_workspace_id"],
            "originating_operation_id": "change_workspace_lifecycle",
            "originating_principal_id": protocol.person,
            "state": "succeeded",
            "result_artifact_id": None,
            "reason_code": None,
            "created_at": now,
            "updated_at": now,
        }
        event = {
            "event_id": operation_id,
            "tenant_id": protocol.tenant,
            "actor_id": protocol.person,
            "operation": "change_workspace_lifecycle",
            "outcome": "succeeded",
            "resource_id": saved["cloud_workspace_id"],
            "revision": 1,
            "occurred_at": now,
            "changed_permissions": [],
        }
        metadata = {"application_project_id": protocol.project}
        db.execute(
            "INSERT INTO aep.access_audit VALUES(%s,%s,%s,%s,%s)",
            (protocol.tenant, protocol.project, operation_id, Jsonb(event), Jsonb(metadata)),
        )
        db.execute(
            "INSERT INTO aep.access_outbox VALUES(%s,%s,%s,%s)",
            (protocol.tenant, protocol.project, operation_id, Jsonb(event | metadata)),
        )
        db.execute(
            "INSERT INTO aep.workspace_suspensions (tenant_id,application_project_id,cloud_workspace_id,principal_id,operation_id,record) VALUES(%s,%s,%s,%s,%s,%s)",
            (*scope, protocol.person, operation_id, Jsonb(operation)),
        )
        db.execute(
            "UPDATE aep.cloud_workspaces SET record=%s WHERE tenant_id=%s AND application_project_id=%s AND cloud_workspace_id=%s",
            (Jsonb({**saved, "state": "suspended", "lifecycle_revision": 1}), *scope),
        )
        if receipt_key is not None:
            target = protocol.base + "/" + saved["cloud_workspace_id"] + "/lifecycle"
            request_digest = hashlib.sha256(
                canonical_json(
                    {
                        "operation": "change_workspace_lifecycle",
                        "target": target,
                        "body": lifecycle.command(saved),
                    }
                )
            ).hexdigest()
            location = (
                protocol.base.rsplit("/workspaces", 1)[0] + "/work-operations/" + operation_id
            )
            db.execute(
                "INSERT INTO aep.idempotency_requests (tenant_id,principal_id,operation,target,retry_key,request_digest,status,response,location,expires_at) VALUES(%s,%s,%s,%s,%s,%s,202,%s,%s,clock_timestamp()+interval '24 hours')",
                (
                    protocol.tenant,
                    protocol.person,
                    "change_workspace_lifecycle",
                    target,
                    receipt_key,
                    request_digest,
                    Jsonb(operation),
                    location,
                ),
            )
    return operation


def snapshot(workspace):
    database = workspace.database
    return {
        "content": children(workspace),
        "heads": database.observe(
            "SELECT row_to_json(r) FROM aep.cloud_workspaces r ORDER BY row_to_json(r)::text"
        ),
        "ledger": database.observe(
            "SELECT version,applied_at FROM aep.application_migrations ORDER BY version"
        ),
        "functions": database.observe(
            "SELECT proname,pg_get_functiondef(oid),proacl FROM pg_proc "
            "WHERE pronamespace='aep'::regnamespace AND proname IN "
            "('workspace_empty_initial','workspace_suspendable','workspace_only_head',"
            "'check_workspace_suspension','complete_workspace_suspension') ORDER BY proname"
        ),
        "rls": database.observe(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.cloud_workspaces'::regclass"
        ),
    }


@pytest.mark.parametrize("fault", [False, True])
def test_m48_populated_upgrade_rollback_replay_and_historical_transition(
    workspace, monkeypatch, fault
):
    source = ready(workspace)
    with store(workspace) as service:
        service.publish(
            {"expected_head_revision_id": None, "manifest": manifest(source)}, quota_limit=QUOTA
        )
    before = snapshot(workspace)
    assert [row[0] for row in before["ledger"][-2:]] == [47, 49]

    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, statement, *args):
            text = (
                statement.as_string(self.db) if isinstance(statement, sql.Composable) else statement
            )
            if 'INSERT INTO "aep"."application_migrations" (version) VALUES (48)' in text:
                raise RuntimeError("Declared M48 ledger fault")
            return self.db.execute(statement, *args)

    if fault:
        with pytest.raises(RuntimeError, match="Declared M48 ledger fault"):
            migrate_component(workspace.database, migrate_retained_workspace_lifecycle, Fault)
        assert snapshot(workspace) == before
    migrate_component(workspace.database, migrate_retained_workspace_lifecycle)
    after = snapshot(workspace)
    assert {k: v for k, v in before.items() if k not in {"ledger", "functions"}} == {
        k: v for k, v in after.items() if k not in {"ledger", "functions"}
    }
    assert [row for row in after["ledger"] if row[0] != 48] == before["ledger"]
    assert sum(row[0] == 48 for row in after["ledger"]) == 1
    assert workspace.database.observe(
        "SELECT to_regprocedure('aep.workspace_empty_initial(text,text,text)')"
    ) == [(None,)]
    runtime = workspace.database.bindings["application"]["runtime_role"]
    assert workspace.database.observe(
        "SELECT provolatile,prosecdef,proconfig,has_function_privilege(%s,oid,'EXECUTE') "
        "FROM pg_proc WHERE oid='aep.workspace_suspendable(text,text,text)'::regprocedure",
        (runtime,),
    ) == [("v", False, ["search_path=pg_catalog, aep"], True)]
    assert workspace.database.observe(
        "SELECT count(*) FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) a "
        "WHERE p.oid='aep.workspace_suspendable(text,text,text)'::regprocedure AND a.grantee=0"
    ) == [(0,)]
    migrate_component(workspace.database, migrate_retained_workspace_lifecycle)
    assert snapshot(workspace) == after
    saved = workspace.database.observe(
        "SELECT record FROM aep.cloud_workspaces WHERE cloud_workspace_id=%s",
        (workspace.workspace,),
    )[0][0]
    assert saved["head_revision_id"]
    historical_suspend(workspace, saved)
    assert workspace.database.observe(
        "SELECT record->>'state' FROM aep.cloud_workspaces WHERE cloud_workspace_id=%s",
        (workspace.workspace,),
    ) == [("suspended",)]
    assert children(workspace) == before["content"]
