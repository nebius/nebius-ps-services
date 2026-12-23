"""Real PostgreSQL publication/capacity boundary, with declared ready-file inputs.

Fixture-ready files isolate the manifest owner. These tests do not qualify S3,
scanner execution or the whole upload workflow; that requires the native trial.
"""

import asyncio
import hashlib
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from psycopg.errors import InsufficientPrivilege, RaiseException
from psycopg.types.json import Jsonb
from tests.fixtures.workspace_source import accepted_scan
from tests.integration.backend.test_agent_drafts import database as database
from tests.integration.backend.test_cloud_workspaces import create
from tests.integration.backend.test_cloud_workspaces import protocol as protocol

from ai_support.cloud_workspaces import upload_attempts as attempts
from ai_support.cloud_workspaces.upload_commands import UploadCommands
from ai_support.cloud_workspaces.upload_gc import UploadCollector
from ai_support.cloud_workspaces.upload_store import SCOPE_SQL, UploadStore
from ai_support.cloud_workspaces.upload_types import ScanCleanup, ScanHandle, ScanObservation
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.transaction import tenant_transaction

pytestmark = pytest.mark.local_network
QUOTA = 1024 * 1024


@pytest.fixture
def workspace(protocol):
    protocol.workspace = create(protocol).json()["cloud_workspace_id"]
    return protocol


@contextmanager
def store(protocol, *, person=None):
    with (
        protocol.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=protocol.tenant,
            principal_id=person or protocol.person,
            application_project_id=protocol.project,
        ),
    ):
        session = {**protocol.session, "principal_id": person or protocol.person}
        result = UploadStore(
            db,
            SimpleNamespace(registry=ContractRegistry()),
            session,
            protocol.project,
            protocol.workspace,
        )
        result.workspace(lock=True)
        yield result


def upload_value(content=b"first\n"):
    return {
        "display_name": "notes.md",
        "media_type": "text/markdown",
        "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "purpose": "task_input",
    }


def ready(protocol, content=b"first\n", *, storage_binding_id="fixture-storage"):
    with store(protocol) as service:
        record = service.admit(
            upload_value(content), quota_limit=QUOTA, storage_binding_id=storage_binding_id
        )[1]
        row = service.upload(record["upload_id"], lock=True)
        file_id = "file-" + record["upload_id"]
        artifact = {
            "artifact_id": row["artifact_id"],
            "tenant_id": protocol.tenant,
            "application_project_id": protocol.project,
            "object_version": row["object_version"],
            "sha256": row["intent"]["expected_sha256"],
            "bytes": len(content),
            "media_type": "text/markdown",
            "classification": "evidence",
            "lineage_id": "original-upload-" + row["upload_id"],
        }
        custody = {
            "version": {
                "storage_binding_id": storage_binding_id,
                "object_id": row["intent"]["object_id"],
                "provider_version_id": "fixture-concrete-version",
            },
            "operation_id": row["intent"]["operation_id"],
            "intent_digest": row["intent"]["intent_digest"],
            "sha256": artifact["sha256"],
            "bytes": len(content),
            "media_type": "text/markdown",
        }
        record.update(state="ready", file_id=file_id, ready_artifact=artifact)
        scan, handle, observed = accepted_scan(service.scope, row, custody)
        service.db.execute(
            "UPDATE aep.workspace_uploads SET record=%s,file_id=%s,custody=%s,put_state='verified',"
            "scan_intent=%s,scan_handle=%s,scan_observation=%s,"
            "scan_state='cleaned',scan_quiescent=true,writer_quiescent=true WHERE "
            + SCOPE_SQL
            + " AND upload_id=%s",
            (
                Jsonb(record),
                file_id,
                Jsonb(custody),
                Jsonb(scan),
                Jsonb(handle),
                Jsonb(observed),
                *service.scope,
                row["upload_id"],
            ),
        )
        return record


def manifest(*records):
    entries = [
        {
            "logical_path": f"notes/{index}.md",
            "file_id": record["file_id"],
            **{
                k: record["ready_artifact"][k]
                for k in ("artifact_id", "sha256", "bytes", "classification", "lineage_id")
            },
        }
        for index, record in enumerate(records)
    ]
    return {
        "schema_version": 1,
        "entries": entries,
        "total_bytes": sum(e["bytes"] for e in entries),
        "path_policy": "nfc-posix-relative-no-links-v1",
    }


def test_two_revisions_charge_each_file_once_and_store_exact_manifest_bytes(workspace):
    first, second = ready(workspace), ready(workspace, b"second\n")
    one, two = manifest(first), manifest(first, second)
    with store(workspace) as service:
        rev1 = service.publish(
            {"expected_head_revision_id": None, "manifest": one}, quota_limit=QUOTA
        )[1]
    with store(workspace) as service:
        rev2 = service.publish(
            {"expected_head_revision_id": rev1["revision_id"], "manifest": two}, quota_limit=QUOTA
        )[1]
        assert service.revision(rev1["revision_id"]) == rev1
        assert service.workspace()["head_revision_id"] == rev2["revision_id"]
        assert len(service.files(rev1["revision_id"])) == 1
        quota = service.quota(QUOTA)
        assert quota[1:] == (0, 13, len(canonical_json(one)) + len(canonical_json(two)), 2)
        with pytest.raises(InsufficientPrivilege), service.db.transaction():
            service.db.execute("UPDATE aep.workspace_revisions SET manifest_content='x'")
    rows = workspace.database.observe(
        "SELECT manifest_content,manifest_digest FROM aep.workspace_revisions WHERE tenant_id=%s ORDER BY created_at",
        (workspace.tenant,),
    )
    assert [(bytes(content), sha) for content, sha in rows] == [
        (canonical_json(m), hashlib.sha256(canonical_json(m)).hexdigest()) for m in (one, two)
    ]


def test_stale_head_rolls_back_manifest_and_charge(workspace):
    record = ready(workspace)
    value = {"expected_head_revision_id": None, "manifest": manifest(record)}
    with store(workspace) as service:
        service.publish(value, quota_limit=QUOTA)
    with pytest.raises(HTTPException) as error, store(workspace) as service:
        service.publish(value, quota_limit=QUOTA)
    assert error.value.status_code == 409
    assert workspace.database.observe(
        "SELECT revision_count FROM aep.workspace_upload_quota WHERE tenant_id=%s",
        (workspace.tenant,),
    ) == [(1,)]


@pytest.mark.parametrize(
    "field,value",
    [
        ("artifact_id", "other"),
        ("sha256", "a" * 64),
        ("bytes", True),
        ("classification", "public"),
        ("lineage_id", "other"),
    ],
)
def test_manifest_substitution_creates_no_revision(workspace, field, value):
    record = ready(workspace)
    value_manifest = manifest(record)
    value_manifest["entries"][0][field] = value
    with pytest.raises(HTTPException), store(workspace) as service:
        service.publish(
            {"expected_head_revision_id": None, "manifest": value_manifest}, quota_limit=QUOTA
        )
    assert workspace.database.observe(
        "SELECT count(*) FROM aep.workspace_revisions WHERE tenant_id=%s", (workspace.tenant,)
    ) == [(0,)]


def test_unpublished_file_is_unreadable_and_peer_isolation_is_forced(workspace):
    record = ready(workspace)
    with pytest.raises(HTTPException) as denied, store(workspace) as service:
        service.sources([record["file_id"]])
    assert denied.value.status_code == 404
    with pytest.raises(HTTPException) as peer, store(workspace, person="foreign-person"):
        pass
    assert peer.value.status_code == 404


def test_original_upload_identity_is_database_immutable(workspace):
    record = ready(workspace)
    with store(workspace) as service:
        with pytest.raises(RaiseException), service.db.transaction():
            service.db.execute(
                "UPDATE aep.workspace_uploads SET intent='{}' WHERE " + SCOPE_SQL, service.scope
            )
        assert service.upload(record["upload_id"])["record"] == record


def test_two_api_owners_share_capacity_and_unknown_claim_survives_restart(workspace):
    with store(workspace) as service:
        record = service.admit(
            upload_value(), quota_limit=QUOTA, storage_binding_id="shared-storage"
        )[1]
        row = service.upload(record["upload_id"], lock=True)
        first, _ = attempts.reserve(service, row, "put", "shared-storage", "owner-one")
        assert attempts.claim(service, first["attempt_id"], "owner-one")
    with store(workspace) as service:
        service.quota(QUOTA)
        row = service.upload(record["upload_id"], lock=True)
        second, _ = attempts.reserve(service, row, "recover", "shared-storage", "owner-two")
        assert attempts.claim(service, first["attempt_id"], "new-process") is None
        assert not attempts.release(
            service, first["attempt_id"], "owner-one", quiescent=False, cleaned=True
        )
        with pytest.raises(HTTPException), service.db.transaction():
            attempts.reserve(service, row, "download", "shared-storage", "owner-three")
        assert attempts.release(
            service, second["attempt_id"], "owner-two", quiescent=True, cleaned=True
        )
        assert attempts.reserve(service, row, "download", "shared-storage", "owner-three")[1]
    assert workspace.database.observe(
        "SELECT slots,bytes FROM aep.workspace_upload_capacity WHERE binding_id='shared-storage'"
    ) == [(2, 12)]


def test_four_outstanding_attempt_limit_preserves_prior_accounting(workspace):
    for _ in range(4):
        with store(workspace) as service:
            service.admit(upload_value(), quota_limit=QUOTA, storage_binding_id="limited-storage")
    with pytest.raises(HTTPException), store(workspace) as service:
        service.admit(upload_value(), quota_limit=QUOTA, storage_binding_id="limited-storage")
    assert workspace.database.observe(
        "SELECT reserved_bytes FROM aep.workspace_upload_quota WHERE tenant_id=%s",
        (workspace.tenant,),
    ) == [(24,)]


def test_disabled_upload_routes_authorize_before_unavailable(workspace):
    base = workspace.base + "/" + workspace.workspace
    result = workspace.client.post(
        base + "/uploads", json=upload_value(), headers=workspace.headers(workspace.session)
    )
    assert result.status_code == 503
    assert workspace.client.get(base + "/uploads/unknown").status_code == 503
    assert workspace.client.get(base + "/revisions/unknown").status_code == 503
    assert workspace.client.get(base + "/files").status_code == 503
    assert workspace.client.get(workspace.base + "/foreign/files").status_code == 404
    assert workspace.database.observe(
        "SELECT count(*) FROM aep.workspace_uploads WHERE tenant_id=%s", (workspace.tenant,)
    ) == [(0,)]


def command_fixture(protocol):
    runtime = SimpleNamespace(
        quota=QUOTA,
        scanner=SimpleNamespace(
            binding=SimpleNamespace(
                binding_id="approved-scanner",
                engine_identity="physical-engine-" + protocol.tenant,
                image_digest="sha256:" + "b" * 64,
            )
        ),
    )
    commands = UploadCommands(
        SimpleNamespace(
            registry=ContractRegistry(),
            pool=SimpleNamespace(connection=lambda: protocol.database.connect(runtime=True)),
        ),
        runtime,
        "unused",
    )

    @contextmanager
    def locked(_request, _scope, *, write=True):
        with store(protocol) as service:
            service.quota(QUOTA)
            yield service, "fixture-key"

    commands.locked = locked
    return commands


def scanning(protocol):
    # Below-scan custody is a declared fixture precondition for the DB state owner.
    with store(protocol) as service:
        record = service.admit(
            upload_value(), quota_limit=QUOTA, storage_binding_id="fixture-storage"
        )[1]
        row = service.upload(record["upload_id"])
        held = {
            "version": {
                "storage_binding_id": "fixture-storage",
                "object_id": row["intent"]["object_id"],
                "provider_version_id": "exact-version",
            },
            "operation_id": row["intent"]["operation_id"],
            "intent_digest": row["intent"]["intent_digest"],
            "sha256": row["intent"]["expected_sha256"],
            "bytes": row["expected_bytes"],
            "media_type": row["intent"]["media_type"],
        }
        service.db.execute(
            "UPDATE aep.workspace_uploads SET custody=%s,put_state='verified' WHERE "
            + SCOPE_SQL
            + " AND upload_id=%s",
            (Jsonb(held), *service.scope, row["upload_id"]),
        )
    commands = command_fixture(protocol)
    scope = protocol.tenant, protocol.project, protocol.workspace
    row, attempt, owned = commands.scan_prepare(None, scope, row["upload_id"], "scan-owner")
    assert owned
    assert row["scan_intent"]["engine_binding_id"] == "approved-scanner"
    assert attempt["binding_id"] == commands.runtime.scanner.binding.engine_identity
    assert commands.dispatch(None, scope, row["upload_id"], attempt, "scan-owner", scan=True)
    intent = row["scan_intent"]
    observed = ScanObservation(
        scan_id=intent["scan_id"],
        engine_identity=attempt["binding_id"],
        runtime_identity="exact-container",
        phase="exited",
        verdict="accepted",
        input_binding_digest=intent["input_binding_digest"],
        actual_sha256=intent["expected_sha256"],
        actual_bytes=intent["expected_bytes"],
        policy_digest=intent["policy_digest"],
        scanner_profile_digest=intent["scanner_profile_digest"],
        blocking_code=None,
        quiescent=True,
    )
    handle = ScanHandle(
        engine_identity=observed.engine_identity,
        scan_id=observed.scan_id,
        runtime_identity=observed.runtime_identity,
    )
    return commands, scope, row, observed, handle


def test_delayed_scan_observation_cannot_downgrade_ready_and_slot_release_is_atomic(workspace):
    commands, scope, row, observed, handle = scanning(workspace)
    assert commands.scan_observed(None, scope, row["upload_id"], observed, handle)
    cleanup = ScanCleanup(
        scan_id=observed.scan_id,
        engine_identity=observed.engine_identity,
        runtime_identity=observed.runtime_identity,
        cleaned=True,
        quiescent=True,
        blocking_code=None,
    )
    assert commands.scan_cleaned(None, scope, row["upload_id"], cleanup)
    with store(workspace) as service:
        first = service.upload(row["upload_id"])["record"]
        assert first["state"] == "ready"
    assert not commands.scan_observed(None, scope, row["upload_id"], observed, handle)
    assert not commands.scan_cleaned(None, scope, row["upload_id"], cleanup)
    with store(workspace) as service:
        assert service.upload(row["upload_id"])["record"] == first
        with pytest.raises(RaiseException), service.db.transaction():
            service.db.execute(
                "UPDATE aep.workspace_uploads SET scan_state='terminal' WHERE " + SCOPE_SQL, scope
            )
    assert workspace.database.observe(
        "SELECT slots FROM aep.workspace_upload_capacity WHERE kind='scan' AND binding_id=%s",
        (observed.engine_identity,),
    ) == [(0,)]


def test_verified_terminal_observation_is_not_replaced_by_late_unknown(workspace):
    commands, scope, row, observed, handle = scanning(workspace)
    assert commands.scan_observed(None, scope, row["upload_id"], observed, handle)
    assert not commands.scan_observed(
        None,
        scope,
        row["upload_id"],
        replace(observed, phase="unknown", verdict=None, quiescent=False),
        handle,
    )
    with store(workspace) as service:
        assert service.upload(row["upload_id"])["scan_observation"]["verdict"] == "accepted"


def test_terminal_execution_without_valid_verdict_cleans_but_never_becomes_ready(workspace):
    commands, scope, row, observed, handle = scanning(workspace)
    observed = replace(
        observed,
        verdict=None,
        actual_bytes=None,
        actual_sha256=None,
        blocking_code="scan_result_unverified",
    )
    assert commands.scan_observed(None, scope, row["upload_id"], observed, handle)
    cleanup = ScanCleanup(
        scan_id=observed.scan_id,
        engine_identity=observed.engine_identity,
        runtime_identity=observed.runtime_identity,
        cleaned=True,
        quiescent=True,
        blocking_code=None,
    )
    assert commands.scan_cleaned(None, scope, row["upload_id"], cleanup)
    with store(workspace) as service:
        record = service.upload(row["upload_id"])["record"]
        assert (
            record["state"] == "blocked"
            and record["ready_artifact"] is None
            and record["file_id"] is None
        )


@pytest.mark.parametrize(
    "field,value",
    [("engine_identity", "approved-scanner"), ("actual_sha256", "f" * 64), ("actual_bytes", True)],
)
def test_scan_evidence_cannot_substitute_engine_or_content(workspace, field, value):
    commands, scope, row, observed, handle = scanning(workspace)
    with pytest.raises(HTTPException):
        commands.scan_observed(
            None, scope, row["upload_id"], replace(observed, **{field: value}), handle
        )
    with store(workspace) as service:
        assert service.upload(row["upload_id"])["scan_observation"] is None


def test_publication_crossing_new_source_expiry_rolls_back(workspace, monkeypatch):
    record = ready(workspace)
    actual_sources = UploadStore.sources

    def near_expiry(self, file_ids, *, publishing=False):
        rows = actual_sources(self, file_ids, publishing=publishing)
        if publishing:
            # Freeze a source deadline at the owner's resolved-input boundary.
            for row in rows.values():
                row["expires_at"] = datetime.now(UTC) + timedelta(milliseconds=30)
        return rows

    actual_audit = UploadStore.audit

    def delayed_audit(self, *args, **kwargs):
        actual_audit(self, *args, **kwargs)
        time.sleep(0.04)

    monkeypatch.setattr(UploadStore, "sources", near_expiry)
    monkeypatch.setattr(UploadStore, "audit", delayed_audit)
    with pytest.raises(HTTPException) as expired, store(workspace) as service:
        service.publish(
            {"expected_head_revision_id": None, "manifest": manifest(record)}, quota_limit=QUOTA
        )
    assert expired.value.status_code == 410
    assert workspace.database.observe(
        "SELECT count(*) FROM aep.workspace_revisions WHERE tenant_id=%s", (workspace.tenant,)
    ) == [(0,)]
    assert workspace.database.observe(
        "SELECT reserved_bytes,retained_bytes,manifest_bytes,revision_count FROM aep.workspace_upload_quota WHERE tenant_id=%s",
        (workspace.tenant,),
    ) == [(6, 0, 0, 0)]


def old_ready(protocol, monkeypatch):
    import ai_support.cloud_workspaces.upload_store as module

    class AdmissionTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(hours=3)

    with monkeypatch.context() as context:
        context.setattr(module, "datetime", AdmissionTime)
        return ready(protocol, storage_binding_id="gc-storage-" + protocol.tenant)


@pytest.mark.parametrize("unavailable", ["capacity", "binding"])
def test_optional_collection_does_not_fence_without_usable_capacity_or_binding(
    workspace, monkeypatch, unavailable
):
    expired = old_ready(workspace, monkeypatch)
    commands = command_fixture(workspace)
    runtime = SimpleNamespace(
        commands=commands,
        storage_binding_id="other-binding"
        if unavailable == "binding"
        else "gc-storage-" + workspace.tenant,
    )
    scope = workspace.tenant, workspace.project, workspace.workspace
    if unavailable == "capacity":
        with store(workspace) as service:
            for index in range(2):
                record = service.admit(
                    upload_value(), quota_limit=QUOTA, storage_binding_id=runtime.storage_binding_id
                )[1]
                row = service.upload(record["upload_id"], lock=True)
                assert attempts.reserve(
                    service, row, "put", runtime.storage_binding_id, "held-" + str(index)
                )[1]
    assert UploadCollector(runtime).prepare(None, scope, expired["upload_id"], "collector") is None
    with store(workspace) as service:
        row = service.upload(expired["upload_id"])
        assert row["gc_state"] == "retained" and row["charge_state"] == "reserved"
        assert attempts.current(service, expired["upload_id"], "gc") is None


def test_collection_fences_exact_version_before_delete_and_keeps_unknown_result(
    workspace, monkeypatch
):
    from ai_support.cloud_workspaces.upload_types import DeleteObservation

    expired = old_ready(workspace, monkeypatch)
    commands = command_fixture(workspace)
    collector = UploadCollector(
        SimpleNamespace(commands=commands, storage_binding_id="gc-storage-" + workspace.tenant)
    )
    scope = workspace.tenant, workspace.project, workspace.workspace
    row, attempt = collector.prepare(None, scope, expired["upload_id"], "collector")
    assert row["custody"]["version"]["provider_version_id"] == "fixture-concrete-version"
    with store(workspace) as service:
        assert service.upload(expired["upload_id"])["gc_state"] == "retiring"
        assert attempts.current(service, expired["upload_id"], "gc")["state"] == "dispatched"
    collector.settle(
        None,
        scope,
        expired["upload_id"],
        attempt,
        "collector",
        DeleteObservation(
            state="unknown", blocking_code="delete_outcome_unknown", local_quiescent=True
        ),
    )
    assert collector.prepare(None, scope, expired["upload_id"], "another-owner") is None
    with store(workspace) as service:
        assert service.upload(expired["upload_id"])["charge_state"] == "reserved"
        assert attempts.current(service, expired["upload_id"], "gc") is not None


@pytest.mark.parametrize("authority", ["expiry", "logout"])
def test_exact_scan_cleanup_releases_engine_after_authority_ends_without_readiness(
    workspace, monkeypatch, authority
):
    commands, scope, row, observed, handle = scanning(workspace)
    assert commands.scan_observed(None, scope, row["upload_id"], observed, handle)
    cleanup = ScanCleanup(
        scan_id=observed.scan_id,
        engine_identity=observed.engine_identity,
        runtime_identity=observed.runtime_identity,
        cleaned=True,
        quiescent=True,
        blocking_code=None,
    )
    with store(workspace) as service:
        attempt = attempts.current(service, row["upload_id"], "scan")
    if authority == "expiry":
        import ai_support.cloud_workspaces.upload_store as module

        class ExpiredTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(hours=2)

        monkeypatch.setattr(module, "datetime", ExpiredTime)
    else:

        @contextmanager
        def revoked(*_args, **_kwargs):
            raise HTTPException(401)
            yield

        commands.locked = revoked
    with pytest.raises(HTTPException) as denied:
        commands.scan_cleaned(None, scope, row["upload_id"], cleanup)
    assert denied.value.status_code == (410 if authority == "expiry" else 401)
    assert commands.scan_resource_cleaned(
        scope, workspace.person, row["upload_id"], attempt, cleanup
    )
    with store(workspace) as service:
        settled = service.upload(row["upload_id"])
        assert settled["record"]["state"] == "blocked"
        assert settled["record"]["file_id"] is settled["record"]["ready_artifact"] is None
        assert settled["record"]["blocking_codes"] == ["scan_cleanup_only"]
        assert attempts.current(service, row["upload_id"], "scan") is None
    assert workspace.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND operation='complete_workspace_upload'",
        (workspace.tenant,),
    ) == [(0,)]
    assert workspace.database.observe(
        "SELECT slots FROM aep.workspace_upload_capacity WHERE kind='scan' AND binding_id=%s",
        (observed.engine_identity,),
    ) == [(0,)]


def test_unknown_scan_cleanup_keeps_engine_claim(workspace):
    commands, scope, row, observed, handle = scanning(workspace)
    assert commands.scan_observed(None, scope, row["upload_id"], observed, handle)
    with store(workspace) as service:
        attempt = attempts.current(service, row["upload_id"], "scan")
    cleanup = ScanCleanup(
        scan_id=observed.scan_id,
        engine_identity=observed.engine_identity,
        runtime_identity=observed.runtime_identity,
        cleaned=False,
        quiescent=False,
        blocking_code="cleanup_unknown",
    )
    assert not commands.scan_resource_cleaned(
        scope, workspace.person, row["upload_id"], attempt, cleanup
    )
    with store(workspace) as service:
        assert attempts.current(service, row["upload_id"], "scan") is not None
        assert service.upload(row["upload_id"])["record"]["ready_artifact"] is None


@pytest.mark.parametrize("authority", ["expiry", "logout"])
def test_terminal_proof_survives_authority_loss_before_observation_settlement(
    workspace, monkeypatch, authority
):
    commands, scope, row, observed, handle = scanning(workspace)
    with store(workspace) as service:
        attempt = attempts.current(service, row["upload_id"], "scan")
    if authority == "expiry":
        import ai_support.cloud_workspaces.upload_store as module

        class ExpiredTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(hours=2)

        monkeypatch.setattr(module, "datetime", ExpiredTime)
    else:

        @contextmanager
        def revoked(*_args, **_kwargs):
            raise HTTPException(401)
            yield

        commands.locked = revoked
    with pytest.raises(HTTPException):
        commands.scan_observed(None, scope, row["upload_id"], observed, handle)
    assert commands.scan_resource_observed(
        scope, workspace.person, row["upload_id"], attempt, observed, handle
    )
    cleanup = ScanCleanup(
        scan_id=observed.scan_id,
        engine_identity=observed.engine_identity,
        runtime_identity=observed.runtime_identity,
        cleaned=True,
        quiescent=True,
        blocking_code=None,
    )
    assert commands.scan_resource_cleaned(
        scope, workspace.person, row["upload_id"], attempt, cleanup
    )
    with store(workspace) as service:
        current = service.upload(row["upload_id"])
        assert current["record"]["state"] == "blocked"
        assert current["record"]["ready_artifact"] is None and current["file_id"] is None
        assert attempts.current(service, row["upload_id"], "scan") is None
    assert workspace.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND operation='complete_workspace_upload'",
        (workspace.tenant,),
    ) == [(0,)]


@pytest.mark.parametrize(
    "dispatched,quiescent,foreign,expected",
    [
        (False, True, False, True),
        (None, True, False, False),
        (True, True, False, False),
        (False, False, False, False),
        (False, True, True, False),
    ],
)
def test_only_exact_positive_scanner_no_send_can_release_claim(
    workspace, dispatched, quiescent, foreign, expected
):
    from ai_support.cloud_workspaces.upload_types import ScanStart

    commands, scope, row, _observed, _handle = scanning(workspace)
    with store(workspace) as service:
        attempt = attempts.current(service, row["upload_id"], "scan")
    if foreign:
        attempt = {**attempt, "worker_token": "not-the-owner"}
    assert (
        commands.scan_not_dispatched(
            scope,
            workspace.person,
            row["upload_id"],
            attempt,
            ScanStart(handle=None, dispatched=dispatched, local_quiescent=quiescent),
        )
        is expected
    )
    with store(workspace) as service:
        current = service.upload(row["upload_id"])
        assert (attempts.current(service, row["upload_id"], "scan") is None) is expected
        assert current["record"]["ready_artifact"] is None
        assert current["scan_observation"] is None
        if expected:
            assert current["record"]["blocking_codes"] == ["scan_not_dispatched"]


def test_actual_command_transaction_rolls_back_receipt_crossing_admission_expiry(
    workspace, monkeypatch
):
    import base64
    import json
    from pathlib import Path

    from starlette.requests import Request

    import ai_support.cloud_workspaces.upload_store as module
    from ai_support.domain import COOKIE, Domain
    from ai_support.login_freshness import load_recovery_generation

    class NearExpiry(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) - timedelta(hours=1) + timedelta(seconds=1)

    with monkeypatch.context() as context:
        context.setattr(module, "datetime", NearExpiry)
        record = ready(workspace)
    settings = json.loads((workspace.directory / "server.json").read_text())["settings"]
    domain = Domain(
        SimpleNamespace(connection=lambda: workspace.database.connect(runtime=True)),
        ContractRegistry(),
        base64.b64decode(settings["session_secret"]),
        workspace.session["contract_identity"],
        load_recovery_generation(Path(settings["recovery_generation_file"])),
    )
    commands = UploadCommands(domain, SimpleNamespace(quota=QUOTA), workspace.origin)
    headers = workspace.headers(workspace.session)
    headers["Cookie"] = COOKIE + "=" + workspace.client.cookies.get(COOKIE)
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "https",
            "server": ("fixture", 443),
            "path": workspace.base
            + "/"
            + workspace.workspace
            + "/uploads/"
            + record["upload_id"]
            + "/complete",
            "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
        }
    )
    admitted = domain.admitted

    def delayed_receipt(*args, **kwargs):
        result = admitted(*args, **kwargs)
        time.sleep(1.05)
        return result

    monkeypatch.setattr(domain, "admitted", delayed_receipt)
    with pytest.raises(HTTPException) as expired:
        commands.finish(
            request,
            (workspace.tenant, workspace.project, workspace.workspace),
            record["upload_id"],
            "complete_workspace_upload",
            {"bytes": 6, "sha256": record["admitted_request"]["sha256"]},
        )
    assert expired.value.status_code == 410
    for table, operation_field in (
        ("idempotency_requests", "operation"),
        ("access_audit", "record->>'operation'"),
    ):
        assert workspace.database.observe(
            f"SELECT count(*) FROM aep.{table} WHERE tenant_id=%s AND {operation_field}='complete_workspace_upload'",
            (workspace.tenant,),
        ) == [(0,)]


@pytest.mark.parametrize("authority", ["expiry", "logout"])
@pytest.mark.parametrize("dispatched", [False, None])
def test_upload_retains_exact_no_send_after_authority_loss_and_cleans_local_spool(
    workspace, monkeypatch, authority, dispatched
):
    from starlette.requests import Request

    import ai_support.cloud_workspaces.upload_store as module
    from ai_support.cloud_workspaces.upload_runtime import WorkspaceUploads
    from ai_support.cloud_workspaces.upload_types import PutObservation

    commands = command_fixture(workspace)
    commands.runtime.storage_binding_id = "no-send-" + workspace.tenant
    scope = workspace.tenant, workspace.project, workspace.workspace
    with store(workspace) as service:
        record = service.admit(
            upload_value(),
            quota_limit=QUOTA,
            storage_binding_id=commands.runtime.storage_binding_id,
        )[1]
    calls = []

    def put_once(intent, spool, deadline):
        calls.append((intent, spool.sha256, deadline))
        if authority == "expiry":

            class ExpiredTime(datetime):
                @classmethod
                def now(cls, tz=None):
                    return datetime.now(tz) + timedelta(hours=2)

            monkeypatch.setattr(module, "datetime", ExpiredTime)
        else:

            @contextmanager
            def revoked(*_args, **_kwargs):
                raise HTTPException(401)
                yield

            commands.locked = revoked
        return PutObservation(
            state="rejected" if dispatched is False else "unknown",
            dispatched=dispatched,
            local_quiescent=True,
        )

    runtime = WorkspaceUploads(
        commands.domain,
        "unused",
        QUOTA,
        SimpleNamespace(
            binding=SimpleNamespace(storage_binding_id=commands.runtime.storage_binding_id),
            put_once=put_once,
        ),
        commands.runtime.scanner,
    )
    runtime.commands = commands

    async def receive():
        return {"type": "http.request", "body": b"first\n", "more_body": False}

    request = Request(
        {
            "type": "http",
            "method": "PUT",
            "scheme": "https",
            "server": ("fixture", 443),
            "path": "/uploads/" + record["upload_id"] + "/content",
            "headers": [(b"content-type", b"application/octet-stream")],
        },
        receive,
    )
    with pytest.raises(HTTPException) as denied:
        asyncio.run(runtime.upload(request, *scope, record["upload_id"]))
    assert denied.value.status_code == (410 if authority == "expiry" else 401)
    assert len(calls) == 1
    with store(workspace) as service:
        row = service.upload(record["upload_id"])
        assert row["put_state"] == ("rejected" if dispatched is False else "dispatched")
        assert row["writer_quiescent"] is (dispatched is False)
        assert row["custody"] is None and row["record"]["ready_artifact"] is None
        assert attempts.current(service, record["upload_id"], "put") is None
    context = workspace.database.observe(
        "SELECT context FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND purpose='put'",
        (workspace.tenant,),
    )[0][0]
    assert not Path(context["spool"]["file"]).exists()
    assert not Path(context["spool"]["directory"]).exists()
    assert workspace.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE tenant_id=%s AND operation='upload_workspace_content'",
        (workspace.tenant,),
    ) == [(0,)]
    assert workspace.database.observe(
        "SELECT slots,bytes FROM aep.workspace_upload_capacity WHERE kind='transfer' AND binding_id=%s",
        (runtime.storage_binding_id,),
    ) == [(0, 0)]


@pytest.mark.parametrize("invalid", ["owner", "unreaped", "candidate"])
def test_put_resource_no_send_cannot_adopt_foreign_or_uncertain_evidence(workspace, invalid):
    from ai_support.cloud_workspaces.upload_types import PutObservation, StorageVersion

    commands = command_fixture(workspace)
    scope = workspace.tenant, workspace.project, workspace.workspace
    binding = "no-send-guard-" + workspace.tenant
    with store(workspace) as service:
        record = service.admit(upload_value(), quota_limit=QUOTA, storage_binding_id=binding)[1]
        row = service.upload(record["upload_id"])
        attempt, _ = attempts.reserve(service, row, "put", binding, "owner")
    commands.dispatch(None, scope, row["upload_id"], attempt, "owner")
    if invalid == "owner":
        attempt = {**attempt, "worker_token": "foreign"}
    observation = PutObservation(
        state="rejected",
        dispatched=False,
        local_quiescent=invalid != "unreaped",
        version=StorageVersion(
            storage_binding_id=binding,
            object_id=row["intent"]["object_id"],
            provider_version_id="candidate",
        )
        if invalid == "candidate"
        else None,
    )
    assert not commands.put_not_dispatched(
        scope, workspace.person, row["upload_id"], attempt, observation
    )
    with store(workspace) as service:
        current = service.upload(row["upload_id"])
        assert current["put_state"] == "dispatched" and not current["writer_quiescent"]
        assert attempts.current(service, row["upload_id"], "put") is not None


@contextmanager
def controlled_upload_http(protocol, monkeypatch, storage, scanner):
    """Actual TLS/API/PG with declared deterministic below-adapter observations."""
    import base64
    import json
    import socket
    import threading

    import httpx
    import uvicorn

    import ai_support.api as api
    from ai_support.cloud_workspaces.upload_runtime import WorkspaceUploads

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    origin = "https://127.0.0.1:" + str(listener.getsockname()[1])
    settings = json.loads((protocol.directory / "server.json").read_text())["settings"]
    settings["session_secret"] = base64.b64decode(settings["session_secret"])
    settings["public_origin"] = origin
    monkeypatch.setattr(
        api,
        "configure_uploads",
        lambda _profile, _storage, _scanner, _quota, domain, public_origin: WorkspaceUploads(
            domain, public_origin, QUOTA, storage, scanner
        ),
    )
    app = api.create_app(settings, cancel_event=threading.Event())
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            access_log=False,
            log_config=None,
            log_level="critical",
            ssl_certfile=str(protocol.directory / "tls.pem"),
            ssl_keyfile=str(protocol.directory / "tls-key.pem"),
        )
    )
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=False)
    try:
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            if not thread.is_alive() or time.monotonic() >= deadline:
                raise RuntimeError("Controlled upload API startup failed")
            time.sleep(0.01)
        with httpx.Client(
            base_url=origin,
            verify=protocol.context,
            cookies=protocol.client.cookies,
            timeout=10,
            trust_env=False,
        ) as client:
            yield client, origin
    finally:
        server.should_exit = True
        if thread.ident is not None:
            thread.join(timeout=10)
            assert not thread.is_alive(), "Owned controlled API did not stop"
        listener.close()


def test_lost_scanning_receipt_fresh_key_reconciles_same_scan_over_https(workspace, monkeypatch):
    """Controlled adapter phases prove commands; native tests qualify actual adapters."""
    import os

    from ai_support.cloud_workspaces.upload_types import (
        CustodyObservation,
        PutObservation,
        ScanStart,
        StorageVersion,
        VerifiedCustody,
    )

    content = b"first\n"
    storage_id = "controlled-storage-" + workspace.tenant
    engine = "controlled-engine-" + workspace.tenant

    class Storage:
        binding = SimpleNamespace(storage_binding_id=storage_id)
        sends = 0

        def put_once(self, intent, spool, _deadline):
            assert os.pread(spool.fd, spool.bytes, 0) == content
            self.sends += 1
            return PutObservation(state="candidate", dispatched=True, local_quiescent=True)

        def recover(self, intent, destination, _deadline):
            os.pwrite(destination, content, 0)
            return CustodyObservation(
                state="verified",
                local_quiescent=True,
                custody=VerifiedCustody(
                    version=StorageVersion(
                        storage_binding_id=storage_id,
                        object_id=intent.object_id,
                        provider_version_id="controlled-version",
                    ),
                    operation_id=intent.operation_id,
                    intent_digest=intent.intent_digest,
                    sha256=intent.expected_sha256,
                    bytes=intent.expected_bytes,
                    media_type=intent.media_type,
                ),
            )

        def close(self):
            pass

    class Scanner:
        binding = SimpleNamespace(
            binding_id="controlled-scanner",
            engine_identity=engine,
            image_digest="sha256:" + "d" * 64,
        )
        starts, observations = 0, 0
        intents = []

        def start(self, intent, _spool):
            self.starts += 1
            return ScanStart(
                handle=ScanHandle(
                    engine_identity=engine,
                    scan_id=intent.scan_id,
                    runtime_identity="controlled-runtime",
                ),
                dispatched=True,
                local_quiescent=True,
            )

        def observe(self, intent, _handle):
            self.intents.append(intent)
            self.observations += 1
            terminal = self.observations > 1
            return ScanObservation(
                scan_id=intent.scan_id,
                engine_identity=engine,
                runtime_identity="controlled-runtime",
                phase="exited" if terminal else "running",
                verdict="accepted" if terminal else None,
                input_binding_digest=intent.input_binding_digest,
                actual_sha256=intent.expected_sha256 if terminal else None,
                actual_bytes=intent.expected_bytes if terminal else None,
                policy_digest=intent.policy_digest,
                scanner_profile_digest=intent.scanner_profile_digest,
                blocking_code=None,
                quiescent=terminal,
            )

        def cleanup(self, intent, handle, _terminal):
            return ScanCleanup(
                scan_id=intent.scan_id,
                engine_identity=engine,
                runtime_identity=handle.runtime_identity,
                cleaned=True,
                quiescent=True,
                blocking_code=None,
            )

        def retire(self, _intent, _cleanup):
            pass

        def close(self):
            pass

    storage, scanner = Storage(), Scanner()
    with controlled_upload_http(workspace, monkeypatch, storage, scanner) as (client, origin):

        def headers():
            return {**workspace.headers(workspace.session), "Origin": origin}

        value = upload_value(content)
        admitted = client.post(
            workspace.base + "/" + workspace.workspace + "/uploads", json=value, headers=headers()
        )
        assert admitted.status_code == 201, admitted.text
        location, upload_id = admitted.headers["Location"], admitted.json()["upload_id"]
        uploaded = client.put(
            location + "/content",
            content=content,
            headers={**headers(), "Content-Type": "application/octet-stream"},
        )
        assert uploaded.status_code == 201 and uploaded.json()["state"] == "uploaded"
        complete = {key: value[key] for key in ("bytes", "sha256")}
        original_key = headers()
        # Deliberately close without consuming the first completion body.
        with client.stream(
            "POST", location + "/complete", json=complete, headers=original_key
        ) as lost:
            assert lost.status_code == 201
        before = workspace.database.observe(
            "SELECT response FROM aep.idempotency_requests WHERE tenant_id=%s AND operation='complete_workspace_upload'",
            (workspace.tenant,),
        )
        assert len(before) == 1 and before[0][0]["state"] == "scanning"
        current = client.get(location)
        assert current.status_code == 200 and current.json()["state"] == "scanning"
        reconciled = client.post(location + "/complete", json=complete, headers=headers())
        assert reconciled.status_code == 201 and reconciled.json()["state"] == "ready"
        historical = client.post(location + "/complete", json=complete, headers=original_key)
        assert historical.status_code == 201 and historical.json() == before[0][0]
        assert client.get(location).json() == reconciled.json()
        assert storage.sends == 1 and scanner.starts == 1
        assert len(scanner.intents) == 2 and scanner.intents[0] == scanner.intents[1]
        assert workspace.database.observe(
            "SELECT count(*) FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND upload_id=%s AND purpose='scan'",
            (workspace.tenant, upload_id),
        ) == [(1,)]
        assert workspace.database.observe(
            "SELECT count(*) FROM aep.workspace_upload_attempts WHERE tenant_id=%s AND state!='released'",
            (workspace.tenant,),
        ) == [(0,)]


@contextmanager
def aged_collector_clock(monkeypatch, scope):
    """Declared eligibility setup only: immutable rows and every other clock stay real.

    This is not evidence of naturally elapsed retention time. Activate only after
    setup writers finish and before the collection workflow begins.
    """
    from contextvars import ContextVar
    from functools import wraps

    import ai_support.cloud_workspaces.upload_gc as module

    selected = tuple(scope)
    aging = ContextVar("retention_eligibility_clock", default=False)
    real_datetime = module.datetime

    class CollectionTime(datetime):
        @classmethod
        def now(cls, tz=None):
            current = real_datetime.now(tz)
            return current + timedelta(hours=3) if aging.get() else current

    def eligibility(method):
        @wraps(method)
        def call(collector, request, current_scope, *args, **kwargs):
            token = aging.set(tuple(current_scope) == selected)
            try:
                return method(collector, request, current_scope, *args, **kwargs)
            finally:
                aging.reset(token)

        return call

    with monkeypatch.context() as context:
        context.setattr(module, "datetime", CollectionTime)
        context.setattr(UploadCollector, "candidates", eligibility(UploadCollector.candidates))
        context.setattr(UploadCollector, "prepare", eligibility(UploadCollector.prepare))
        yield


@pytest.mark.parametrize("first", ["publication", "retirement"])
def test_collection_publication_interleaving_and_exactly_once_release(
    workspace, monkeypatch, first
):
    """Actual SQL owners, synthetic ready custody; pause at the external-delete gap."""
    from ai_support.cloud_workspaces.upload_types import DeleteObservation

    binding = "gc-storage-" + workspace.tenant
    record = ready(workspace, storage_binding_id=binding)
    scope = workspace.tenant, workspace.project, workspace.workspace
    collector = UploadCollector(
        SimpleNamespace(commands=command_fixture(workspace), storage_binding_id=binding)
    )
    value = {"expected_head_revision_id": None, "manifest": manifest(record)}
    with aged_collector_clock(monkeypatch, scope):
        if first == "publication":
            with store(workspace) as service:
                service.publish(value, quota_limit=QUOTA)
            assert collector.prepare(None, scope, record["upload_id"], "collector") is None
            with store(workspace) as service:
                row = service.upload(record["upload_id"])
                assert row["committed"] and row["gc_state"] == "retained"
                assert row["charge_state"] == "retained"
                assert attempts.current(service, record["upload_id"], "gc") is None
                assert service.quota(QUOTA)[1:3] == (0, record["admitted_request"]["bytes"])
            return

        row, attempt = collector.prepare(None, scope, record["upload_id"], "collector")
        # The row is still unexpired on the unchanged publication clock. Denial
        # therefore proves the retirement fence, rather than ordinary expiry.
        assert row["expires_at"] > datetime.now(UTC)
        with pytest.raises(HTTPException) as error, store(workspace) as service:
            service.publish(value, quota_limit=QUOTA)
        assert error.value.status_code == 409
        absent = DeleteObservation(state="absent", blocking_code=None, local_quiescent=True)
        collector.settle(None, scope, record["upload_id"], attempt, "collector", absent)
        collector.settle(None, scope, record["upload_id"], attempt, "collector", absent)
        assert collector.prepare(None, scope, record["upload_id"], "later") is None
    with store(workspace) as service:
        row = service.upload(record["upload_id"])
        assert not row["committed"] and row["gc_state"] == "deleted"
        assert row["charge_state"] == "released"
        assert service.quota(QUOTA)[1:] == (0, 0, 0, 0)
    assert workspace.database.observe(
        "SELECT count(*) FROM aep.access_audit WHERE tenant_id=%s "
        "AND record->>'operation'='collect_workspace_upload'",
        (workspace.tenant,),
    ) == [(1,)]
    assert workspace.database.observe(
        "SELECT state,worker_quiescent,spool_cleaned FROM aep.workspace_upload_attempts "
        "WHERE tenant_id=%s AND purpose='gc'",
        (workspace.tenant,),
    ) == [("released", True, True)]


@pytest.mark.parametrize("unknown", ["writer", "outstanding_attempt"])
def test_collection_unknown_writer_keeps_original_charge(workspace, monkeypatch, unknown):
    """Explicit uncertain-writer fixture state, never a fabricated cleanup result."""
    binding = "gc-storage-" + workspace.tenant
    record = ready(workspace, storage_binding_id=binding)
    scope = workspace.tenant, workspace.project, workspace.workspace
    with store(workspace) as service:
        row = service.upload(record["upload_id"], lock=True)
        if unknown == "writer":
            service.db.execute(
                "UPDATE aep.workspace_uploads SET writer_quiescent=false WHERE "
                + SCOPE_SQL
                + " AND upload_id=%s",
                (*scope, record["upload_id"]),
            )
        else:
            pending, owned = attempts.reserve(service, row, "put", binding, "old-writer")
            assert owned
            assert attempts.claim(service, pending["attempt_id"], "old-writer") is not None
        before = service.quota(QUOTA)
    collector = UploadCollector(
        SimpleNamespace(commands=command_fixture(workspace), storage_binding_id=binding)
    )
    with aged_collector_clock(monkeypatch, scope):
        assert collector.prepare(None, scope, record["upload_id"], "collector") is None
    with store(workspace) as service:
        row = service.upload(record["upload_id"])
        assert row["gc_state"] == "retained" and row["charge_state"] == "reserved"
        assert service.quota(QUOTA) == before
        assert attempts.current(service, record["upload_id"], "gc") is None


@pytest.mark.parametrize("state,quiescent", [("unknown", True), ("absent", False)])
def test_collection_unproven_delete_keeps_fence_charge_and_attempt(
    workspace, monkeypatch, state, quiescent
):
    from ai_support.cloud_workspaces.upload_types import DeleteObservation

    binding = "gc-storage-" + workspace.tenant
    record = ready(workspace, storage_binding_id=binding)
    scope = workspace.tenant, workspace.project, workspace.workspace
    collector = UploadCollector(
        SimpleNamespace(commands=command_fixture(workspace), storage_binding_id=binding)
    )
    with store(workspace) as service:
        before = service.quota(QUOTA)
    with aged_collector_clock(monkeypatch, scope):
        _row, attempt = collector.prepare(None, scope, record["upload_id"], "collector")
        collector.settle(
            None,
            scope,
            record["upload_id"],
            attempt,
            "collector",
            DeleteObservation(
                state=state, blocking_code="delete_outcome_unknown", local_quiescent=quiescent
            ),
        )
        assert collector.prepare(None, scope, record["upload_id"], "later") is None
    with store(workspace) as service:
        row = service.upload(record["upload_id"])
        assert row["gc_state"] == "retiring" and row["charge_state"] == "reserved"
        assert not row["committed"] and service.quota(QUOTA) == before
        assert attempts.current(service, record["upload_id"], "gc")["state"] == "dispatched"
    assert workspace.database.observe(
        "SELECT count(*) FROM aep.access_audit WHERE tenant_id=%s "
        "AND record->>'operation'='collect_workspace_upload'",
        (workspace.tenant,),
    ) == [(0,)]


def test_retention_clock_preserves_actual_collect_io_deadline(monkeypatch):
    """Pure fixture control: actual collect(), no database, storage or resources."""
    import ai_support.cloud_workspaces.upload_gc as module
    from ai_support.cloud_workspaces.upload_types import GC_SECONDS, DeleteObservation

    scope = ("tenant", "project", "workspace")
    seen, deadlines = [], []

    def candidates(_collector, _request, _scope):
        seen.append(module.datetime.now(UTC))
        return ["orphan"]

    def prepare(_collector, _request, _scope, _upload, _worker):
        seen.append(module.datetime.now(UTC))
        return (
            {
                "custody": {
                    "version": {
                        "storage_binding_id": "binding",
                        "object_id": "object",
                        "provider_version_id": "exact-version",
                    }
                }
            },
            {"deadline": datetime.now(UTC) + timedelta(seconds=600)},
        )

    def delete(_version, deadline):
        deadlines.append(deadline)
        return DeleteObservation(state="absent", local_quiescent=True)

    monkeypatch.setattr(UploadCollector, "candidates", candidates)
    monkeypatch.setattr(UploadCollector, "prepare", prepare)
    monkeypatch.setattr(UploadCollector, "settle", lambda *_args: None)
    collector = UploadCollector(
        SimpleNamespace(commands=None, storage=SimpleNamespace(delete_exact=delete))
    )
    before = datetime.now(UTC)
    with aged_collector_clock(monkeypatch, scope):
        asyncio.run(collector.collect(None, scope))
    after = datetime.now(UTC)
    assert len(deadlines) == 1 and len(seen) == 2
    assert all(before + timedelta(hours=3) <= value <= after + timedelta(hours=3) for value in seen)
    assert (
        before + timedelta(seconds=GC_SECONDS)
        <= deadlines[0]
        <= after + timedelta(seconds=GC_SECONDS)
    )


def test_retention_clock_restores_after_eligibility_exception(monkeypatch):
    import ai_support.cloud_workspaces.upload_gc as module

    scope = ("tenant", "project", "workspace")
    original_clock = module.datetime
    seen = []

    def prepare(_collector, _request, _scope, *_args):
        seen.append(module.datetime.now(UTC))
        raise ValueError("declared eligibility failure")

    monkeypatch.setattr(UploadCollector, "prepare", prepare)
    collector = UploadCollector(SimpleNamespace(commands=None))
    before = datetime.now(UTC)
    with aged_collector_clock(monkeypatch, scope):
        with pytest.raises(ValueError, match="declared eligibility failure"):
            collector.prepare(None, scope, "upload", "worker")
        real_after_failure = module.datetime.now(UTC)
        with pytest.raises(ValueError, match="declared eligibility failure"):
            collector.prepare(None, ("tenant", "project", "other"), "upload", "worker")
    after = datetime.now(UTC)
    assert before <= real_after_failure <= after
    assert before + timedelta(hours=3) <= seen[0] <= after + timedelta(hours=3)
    assert before <= seen[1] <= after
    assert module.datetime is original_clock and UploadCollector.prepare is prepare


def test_retention_clock_does_not_age_concurrent_unrelated_calls(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    import ai_support.cloud_workspaces.upload_gc as module

    scope = ("tenant", "project", "workspace")
    entered, release = Event(), Event()

    def candidates(_collector, _request, current_scope):
        if tuple(current_scope) == scope:
            entered.set()
            if not release.wait(timeout=3):
                raise AssertionError("Declared eligibility release was not signalled")
        return [module.datetime.now(UTC)]

    monkeypatch.setattr(UploadCollector, "candidates", candidates)
    collector = UploadCollector(SimpleNamespace(commands=None))
    before = datetime.now(UTC)
    with aged_collector_clock(monkeypatch, scope), ThreadPoolExecutor(max_workers=1) as workers:
        selected = workers.submit(collector.candidates, None, scope)
        try:
            assert entered.wait(timeout=3)
            outside = module.datetime.now(UTC)
            foreign = collector.candidates(None, ("tenant", "project", "other"))[0]
        finally:
            release.set()
        shifted = selected.result(timeout=3)[0]
    after = datetime.now(UTC)
    assert before <= outside <= after and before <= foreign <= after
    assert before + timedelta(hours=3) <= shifted <= after + timedelta(hours=3)
