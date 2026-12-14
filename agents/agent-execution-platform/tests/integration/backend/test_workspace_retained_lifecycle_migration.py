"""M48 forward upgrade preserves populated content and rolls back atomic DDL."""

import importlib

import pytest
from psycopg import sql
from tests.integration.backend import test_workspace_lifecycle as lifecycle
from tests.integration.backend.test_workspace_retained_lifecycle_native import children
from tests.integration.backend.test_workspace_upload_storage import QUOTA, manifest, ready, store
from tests.integration.backend.test_workspace_upload_storage import workspace as workspace
from tests.integration.migration_support import migration_module

from ai_support.cloud_workspaces.retained_lifecycle_migration import (
    migrate_retained_workspace_lifecycle,
)

pytestmark = pytest.mark.local_network
workspace_protocol = lifecycle.workspace_protocol
protocol = lifecycle.protocol


@pytest.fixture
def database(monkeypatch, record_testsuite_property):
    monkeypatch.setattr(
        migration_module("migrate_agent_tool_setup"), "migrate_agent_tool_setup", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_task_graphs"), "migrate_task_graphs", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_model_catalog_checks"),
        "migrate_model_catalog_checks",
        lambda *_: None,
    )
    monkeypatch.setattr(
        migration_module("migrate_original_database"), "migrate_original_database", lambda *_: None
    )
    monkeypatch.setattr(
        migration_module("migrate_retained_workspace_lifecycle"),
        "migrate_retained_workspace_lifecycle",
        lambda *_: None,
    )
    # Current HTTPS setup keeps independent session-activity migration 49.
    # This trial qualifies the target-table predecessor, not an old release.
    with lifecycle.workspace_tests.fixture.DatabaseFixture() as result:
        record_testsuite_property("retained_fixture_directory", str(result.directory))
        record_testsuite_property("retained_database_container", result.container_id)
        for volume in result.volume_ids:
            record_testsuite_property("retained_database_volume", volume)
        yield result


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
def test_m48_populated_upgrade_rollback_idempotency_and_current_admission(
    workspace, monkeypatch, fault
):
    source = ready(workspace)
    with store(workspace) as service:
        service.publish(
            {"expected_head_revision_id": None, "manifest": manifest(source)}, quota_limit=QUOTA
        )
    before = snapshot(workspace)
    assert [row[0] for row in before["ledger"][-2:]] == [47, 49]
    owner = importlib.import_module("ai_support.db.migrate")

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
        monkeypatch.setattr(
            migration_module("migrate_retained_workspace_lifecycle"),
            "migrate_retained_workspace_lifecycle",
            lambda db, ledger, runtime: migrate_retained_workspace_lifecycle(
                Fault(db), ledger, runtime
            ),
        )
        with pytest.raises(RuntimeError, match="Declared M48 ledger fault"):
            owner.migrate(workspace.database.migration_urls, workspace.database.bindings)
        assert snapshot(workspace) == before
    monkeypatch.setattr(
        migration_module("migrate_retained_workspace_lifecycle"),
        "migrate_retained_workspace_lifecycle",
        migrate_retained_workspace_lifecycle,
    )
    owner.migrate(workspace.database.migration_urls, workspace.database.bindings)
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
    owner.migrate(workspace.database.migration_urls, workspace.database.bindings)
    assert snapshot(workspace) == after
    saved = workspace.client.get(workspace.base + "/" + workspace.workspace).json()
    assert saved["head_revision_id"]
    assert lifecycle.suspend(workspace, saved).status_code == 202
    assert children(workspace) == before["content"]
