"""Native database fences with declared custody/worker fixture preconditions.

These tests isolate quiescence admission and races. Actual object/scanner/spec
production is qualified separately by test_workspace_retained_lifecycle_native.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.integration.backend.test_workspace_lifecycle import database as database
from tests.integration.backend.test_workspace_lifecycle import protocol as protocol
from tests.integration.backend.test_workspace_lifecycle import suspend, wait_blocked
from tests.integration.backend.test_workspace_lifecycle import (
    workspace_protocol as workspace_protocol,
)
from tests.integration.backend.test_workspace_retained_lifecycle_native import children
from tests.integration.backend.test_workspace_upload_storage import (
    QUOTA,
    command_fixture,
    old_ready,
    ready,
    store,
    upload_value,
)
from tests.integration.backend.test_workspace_upload_storage import workspace as workspace

from ai_support.cloud_workspaces import upload_attempts as attempts
from ai_support.cloud_workspaces import upload_store
from ai_support.cloud_workspaces.upload_gc import UploadCollector
from ai_support.cloud_workspaces.upload_types import DeleteObservation

pytestmark = pytest.mark.local_network


def head(protocol):
    return protocol.client.get(protocol.base + "/" + protocol.workspace).json()


@pytest.mark.parametrize(
    "change",
    [
        {"put_state": "new"},
        {"put_state": "prepared"},
        {"put_state": "dispatched"},
        {"put_state": "rejected"},
        {"custody": None},
        {"writer_quiescent": False},
        {"scan_state": "new"},
        {"scan_state": "prepared"},
        {"scan_state": "dispatched"},
        {"scan_state": "terminal"},
        {"scan_quiescent": False},
        {"gc_state": "retiring"},
        {"charge_state": "released"},
        {"gc_state": "deleted", "charge_state": "reserved"},
        {"gc_state": "deleted", "charge_state": "released"},
    ],
)
def test_unsettled_or_inconsistent_upload_cannot_suspend_or_refund(workspace, change):
    with store(workspace) as service:
        record = service.admit(
            upload_value(), quota_limit=QUOTA, storage_binding_id="fixture-storage"
        )[1]
        values = {
            "put_state": "verified",
            "custody": Jsonb({"declared_fixture": True}),
            "writer_quiescent": True,
            "scan_state": "cleaned",
            "scan_quiescent": True,
            "gc_state": "retained",
            "charge_state": "reserved",
            **change,
        }
        service.db.execute(
            sql.SQL("UPDATE aep.workspace_uploads SET {} WHERE upload_id=%s").format(
                sql.SQL(",").join(sql.SQL("{}=%s").format(sql.Identifier(k)) for k in values)
            ),
            (*values.values(), record["upload_id"]),
        )
    original = head(workspace)
    before = children(workspace)
    assert suspend(workspace, original).status_code == 409
    assert head(workspace) == original and children(workspace) == before
    assert workspace.database.observe(
        "SELECT count(*) FROM aep.workspace_suspensions WHERE tenant_id=%s", (workspace.tenant,)
    ) == [(0,)]


@pytest.mark.parametrize("purpose", ["put", "recover", "scan", "download", "gc"])
@pytest.mark.parametrize("state", ["prepared", "dispatched", "quiescent"])
def test_every_attempt_requires_positive_release_before_suspend(workspace, purpose, state):
    record = ready(workspace)
    binding, worker = "physical-" + workspace.tenant, "declared-fixture-worker"
    with store(workspace) as service:
        row = service.upload(record["upload_id"], lock=True)
        attempt, owned = attempts.reserve(
            service, row, purpose, binding, worker, scan=purpose == "scan"
        )
        assert owned
        if state != "prepared":
            assert attempts.claim(service, attempt["attempt_id"], worker)
        if state == "quiescent":
            service.db.execute(
                "UPDATE aep.workspace_upload_attempts SET state='quiescent',worker_quiescent=true "
                "WHERE attempt_id=%s",
                (attempt["attempt_id"],),
            )
        assert not attempts.release(
            service, attempt["attempt_id"], worker, quiescent=True, cleaned=False
        )
    original = head(workspace)
    before = children(workspace)
    assert suspend(workspace, original).status_code == 409
    assert children(workspace) == before
    with store(workspace) as service:
        assert attempts.release(
            service, attempt["attempt_id"], worker, quiescent=True, cleaned=True
        )
    settled = children(workspace)
    assert suspend(workspace, original).status_code == 202
    assert children(workspace) == settled
    assert workspace.database.observe(
        "SELECT slots,bytes FROM aep.workspace_upload_capacity WHERE binding_id=%s", (binding,)
    ) == [(0, 0)]


def test_writer_winner_adds_claim_before_fresh_suspension_predicate(workspace):
    record = ready(workspace)
    original = head(workspace)
    with ThreadPoolExecutor(max_workers=1) as workers:
        with store(workspace) as service:
            row = service.upload(record["upload_id"], lock=True)
            assert attempts.reserve(
                service, row, "download", "physical-" + workspace.tenant, "fixture-reader"
            )[1]
            pending = workers.submit(suspend, workspace, original)
            wait_blocked(workspace, service.db.info.backend_pid)
        assert pending.result(timeout=10).status_code == 409
    assert head(workspace) == original


@pytest.mark.parametrize("collected", [False, True])
def test_expired_never_sent_admission_requires_collector_outcome(workspace, monkeypatch, collected):
    class OldTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(hours=3)

    with monkeypatch.context() as patch:
        patch.setattr(upload_store, "datetime", OldTime)
        with store(workspace) as service:
            record = service.admit(
                upload_value(), quota_limit=QUOTA, storage_binding_id="fixture-storage"
            )[1]
    original = head(workspace)
    assert suspend(workspace, original).status_code == 409
    if collected:
        collector = UploadCollector(SimpleNamespace(commands=command_fixture(workspace)))
        assert (
            collector.prepare(
                None,
                (workspace.tenant, workspace.project, workspace.workspace),
                record["upload_id"],
                "collector",
            )
            is None
        )
        before = children(workspace)
        assert suspend(workspace, original).status_code == 202
        assert children(workspace) == before
        assert workspace.database.observe(
            "SELECT gc_state,charge_state,custody,writer_quiescent,scan_quiescent "
            "FROM aep.workspace_uploads WHERE upload_id=%s",
            (record["upload_id"],),
        ) == [("deleted", "released", None, False, False)]


@pytest.mark.parametrize("outcome", ["unknown", "absent"])
def test_collection_requires_exact_deletion_and_settled_claim(workspace, monkeypatch, outcome):
    record = old_ready(workspace, monkeypatch)
    collector = UploadCollector(
        SimpleNamespace(
            commands=command_fixture(workspace), storage_binding_id="gc-storage-" + workspace.tenant
        )
    )
    scope = workspace.tenant, workspace.project, workspace.workspace
    row, attempt = collector.prepare(None, scope, record["upload_id"], "collector")
    original = head(workspace)
    assert row["custody"] and suspend(workspace, original).status_code == 409
    collector.settle(
        None,
        scope,
        record["upload_id"],
        attempt,
        "collector",
        DeleteObservation(
            state=outcome,
            blocking_code="delete_outcome_unknown" if outcome == "unknown" else None,
            local_quiescent=True,
        ),
    )
    before = children(workspace)
    assert suspend(workspace, original).status_code == (202 if outcome == "absent" else 409)
    assert children(workspace) == before
