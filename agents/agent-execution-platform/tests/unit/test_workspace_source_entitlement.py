"""Private source entitlement with retained records, local spools and fixture storage."""

import asyncio
import hashlib
import os
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from tests.fixtures.workspace_source import accepted_scan

from ai_support.cloud_workspaces.upload_commands import UploadCommands
from ai_support.cloud_workspaces.upload_runtime import WorkspaceUploads
from ai_support.cloud_workspaces.upload_store import UPLOAD_COLUMNS, UploadStore, digest
from ai_support.cloud_workspaces.upload_types import CustodyObservation, ScanCleanup
from ai_support.contracts import ContractRegistry


class SourceRows:
    """Return selected journal columns to the real source reader."""

    def __init__(self, row):
        self.row = row
        self.references = []
        self.published = True

    def execute(self, sql, args):
        if "FROM aep.workspace_revision_files" in sql:
            self.references.append(args)
            return self
        assert sql.startswith("SELECT " + UPLOAD_COLUMNS)
        assert args == ("tenant", "project", "workspace", ["file"])
        return self

    def fetchone(self):
        return (1,) if self.published else None

    def fetchall(self):
        return [tuple(self.row.get(field) for field in UPLOAD_COLUMNS.split(","))]


@pytest.fixture(scope="module")
def registry():
    return ContractRegistry()


@pytest.fixture
def original(registry):
    scope = ("tenant", "project", "workspace")
    session = {"tenant_id": "tenant", "principal_id": "person"}
    expired = datetime.now(UTC) - timedelta(minutes=2)
    request = {
        "display_name": "note.md",
        "purpose": "task_input",
        "bytes": 1,
        "sha256": hashlib.sha256(b"x").hexdigest(),
        "media_type": "text/markdown",
    }
    fields = {
        "storage_binding_id": "binding",
        "object_id": "object",
        "operation_id": "operation",
        "expected_sha256": request["sha256"],
        "expected_bytes": 1,
        "media_type": request["media_type"],
    }
    intent = {
        **fields,
        "intent_digest": digest(
            {
                "scope": scope,
                "principal": "person",
                "upload_id": "upload",
                "artifact_id": "artifact",
                **fields,
            }
        ),
    }
    held = {
        "version": {
            "storage_binding_id": "binding",
            "object_id": "object",
            "provider_version_id": "version",
        },
        "operation_id": "operation",
        "intent_digest": intent["intent_digest"],
        "sha256": request["sha256"],
        "bytes": 1,
        "media_type": request["media_type"],
    }
    artifact = {
        "artifact_id": "artifact",
        "tenant_id": "tenant",
        "application_project_id": "project",
        "object_version": "application-version",
        "sha256": request["sha256"],
        "bytes": 1,
        "media_type": request["media_type"],
        "classification": "evidence",
        "lineage_id": "original-upload-upload",
    }
    record = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "cloud_workspace_id": "workspace",
        "upload_id": "upload",
        "state": "ready",
        "expires_at": expired.isoformat(),
        "staging_artifact_id": "artifact",
        "file_id": "file",
        "ready_artifact": artifact,
        "blocking_codes": [],
        "admitted_request": request,
        "admitted_request_digest": digest(request),
        "initiating_principal_id": "person",
    }
    row = {
        "upload_id": "upload",
        "file_id": "file",
        "principal_id": "person",
        "artifact_id": "artifact",
        "object_version": "application-version",
        "record": record,
        "expected_bytes": 1,
        "expires_at": expired,
        "intent": intent,
        "custody": held,
        "put_state": "verified",
        "scan_state": "cleaned",
        "scan_quiescent": True,
        "gc_state": "retained",
        "committed": True,
        "charge_state": "retained",
    }
    row["scan_intent"], row["scan_handle"], row["scan_observation"] = accepted_scan(
        scope, row, held
    )
    return UploadStore(
        SourceRows(row), SimpleNamespace(registry=registry), session, "project", "workspace"
    ), row


def test_retained_original_keeps_history_after_upload_expiry(original):
    store, row = original
    before = deepcopy(row)
    assert store.admission(row) == before["record"]
    assert store.sources(["file"])["file"]["record"] == before["record"]
    assert store.sources(["file"], publishing=True)["file"]["record"] == before["record"]
    assert row == before


@pytest.mark.parametrize(
    "path,value",
    [
        ("record.initiating_principal_id", "other"),
        ("record.cloud_workspace_id", "other"),
        ("record.staging_artifact_id", "other"),
        ("record.ready_artifact.bytes", True),
        ("intent.expected_bytes", True),
        ("intent.expected_bytes", 1.0),
        ("record.ready_artifact.bytes", 1.0),
        ("scan_intent.image_digest", "unbound"),
        ("scan_intent.deadline", "2099-01-01T00:00:00+00:00"),
        ("scan_intent.deadline", "yesterday"),
        ("scan_observation.untrusted_setting", True),
        ("record.blocking_codes", ["format_rejected"]),
        ("intent.expected_sha256", "b" * 64),
        ("intent.media_type", "text/plain"),
        ("expected_bytes", 2),
        ("put_state", "prepared"),
        ("custody.version.provider_version_id", "changed"),
        ("scan_intent", None),
        ("scan_intent.custody_identity", "b" * 64),
        ("scan_intent.input_binding_digest", "c" * 64),
        ("scan_intent.expected_bytes", True),
        ("scan_intent.expected_sha256", "f" * 64),
        ("scan_intent.media_type", "text/plain"),
        ("scan_handle.runtime_identity", "substituted"),
        ("scan_handle.engine_identity", "substituted"),
        ("scan_observation", None),
        ("scan_observation.phase", "unknown"),
        ("scan_observation.verdict", "blocked"),
        ("scan_observation.quiescent", 1),
        ("scan_observation.scan_id", "other"),
        ("scan_observation.actual_bytes", True),
        ("scan_observation.actual_sha256", "d" * 64),
        ("scan_observation.input_binding_digest", "e" * 64),
        ("scan_observation.policy_digest", "f" * 64),
        ("scan_observation.scanner_profile_digest", "f" * 64),
        ("scan_observation.blocking_code", "format_rejected"),
    ],
)
def test_changed_original_never_returns_ready_metadata_or_source(original, path, value):
    store, row = original
    target = row
    *parents, key = path.split(".")
    for parent in parents:
        target = target[parent]
    target[key] = value
    before = deepcopy(row)
    for read in (
        lambda: store.sources(["file"]),
        lambda: store.sources(["file"], publishing=True),
        lambda: store.admission(row),
    ):
        with pytest.raises(HTTPException) as error:
            read()
        assert error.value.status_code == 409
    assert row == before


def test_scan_bound_to_original_custody_even_if_retained_fields_agree(original):
    store, row = original
    row["custody"]["version"]["provider_version_id"] = "switched"
    row["scan_intent"]["custody_identity"] = digest(row["custody"])
    with pytest.raises(HTTPException) as error:
        store.sources(["file"])
    assert error.value.status_code == 409


def test_wrong_user_and_unpublished_file_stay_inaccessible(original):
    store, row = original
    row["principal_id"] = "other"
    with pytest.raises(HTTPException) as error:
        store.sources(["file"])
    assert error.value.status_code == 404
    row["principal_id"] = "person"
    row["committed"] = False
    assert store.admission(row)["state"] == "expired"
    with pytest.raises(HTTPException) as error:
        store.sources(["file"])
    assert error.value.status_code == 404


def test_terminal_discovery_does_not_require_a_start_receipt(original):
    store, row = original
    row["scan_handle"] = None
    assert store.sources(["file"])["file"]["file_id"] == "file"
    row["scan_observation"]["runtime_identity"] = None
    with pytest.raises(HTTPException) as error:
        store.sources(["file"])
    assert error.value.status_code == 409


class Transfer:
    """Return independently valid records on successive authority checks."""

    binding = SimpleNamespace(storage_binding_id="binding")

    def __init__(self, store, row, change):
        self.store = store
        self.row = row
        self.change = change
        self.authorizations = self.reads = 0
        self.paths = []
        self.released = []
        self.owner = WorkspaceUploads(store.domain, "fixture", 1024, self, None)
        self.owner.commands = self

    def switch(self):
        self.store.db.row = deepcopy(self.row)
        current = self.store.db.row
        current["custody"]["version"]["provider_version_id"] = "new-version"
        current["scan_intent"], current["scan_handle"], current["scan_observation"] = accepted_scan(
            self.store.scope, current, current["custody"]
        )

    @contextmanager
    def locked(self, request, scope, *, write):
        assert not write and scope == self.store.scope
        self.authorizations += 1
        if self.change == f"read-{self.authorizations}":
            self.switch()
        yield self.store, None

    def prepare(self, request, scope, file_id, worker, purpose):
        assert purpose == "download" and file_id == "file"
        if self.change == "prepare":
            self.switch()
        return {
            "owned": True,
            "row": self.store.sources([file_id])[file_id],
            "attempt": {"deadline": datetime.now(UTC) + timedelta(seconds=30)},
        }

    def spooled(self, request, scope, upload_id, attempt, worker, binding, *, download):
        assert download
        self.paths.append(Path(binding["directory"]))

    def dispatch(self, *args, download):
        assert download
        return True

    def read_verified(self, held, fd, deadline):
        self.reads += 1
        content = b"x"
        if self.change == "body":
            content = b"y"
            held = replace(held, sha256=hashlib.sha256(content).hexdigest())
        if self.change == "spool":
            content = b"y"
        if self.change == "float":
            held = replace(held, bytes=1.0)
        if self.change == "version":
            held = replace(held, version=replace(held.version, provider_version_id="new-version"))
        if self.change == "length":
            held = replace(held, bytes=True)
        if self.change == "operation":
            held = replace(held, operation_id="another")
        assert os.pwrite(fd, content, 0) == len(content)
        return CustodyObservation(state="verified", custody=held, local_quiescent=True)

    def release(self, scope, person, upload_id, attempt, worker, *, quiescent, cleaned):
        self.released.append((person, upload_id, quiescent, cleaned))

    async def read(self, mode):
        if mode == "document":
            return await self.owner.read_specification_document(None, self.store.scope, "file")
        response = await self.owner.download(None, *self.store.scope, "file")
        try:
            return b"".join([part async for part in response.body_iterator])
        finally:
            await response.body_iterator.aclose()
            await response.cleanup()

    def assert_released(self):
        assert self.released == [("person", "upload", True, True)]
        assert not any(path.exists() for path in self.paths)


@pytest.mark.parametrize("mode", ["document", "attachment"])
def test_transfer_rechecks_published_artifact_and_cleans_spool(original, mode):
    transfer = Transfer(*original, None)
    assert asyncio.run(transfer.read(mode)) == b"x"
    assert transfer.reads == 1
    transfer.assert_released()
    assert transfer.store.db.references == [(*transfer.store.scope, "file", "artifact")] * 3


@pytest.mark.parametrize("mode", ["document", "attachment"])
@pytest.mark.parametrize(
    "change",
    ["prepare", "version", "body", "operation", "length", "float", "spool", "read-2", "read-3"],
)
def test_transfer_never_delivers_changed_source_or_version(original, mode, change):
    transfer = Transfer(*original, change)
    with pytest.raises(HTTPException) as error:
        asyncio.run(transfer.read(mode))
    assert error.value.status_code == (
        409 if change == "prepare" or change.startswith("read-") else 503
    )
    assert transfer.reads == (0 if change == "prepare" else 1)
    transfer.assert_released()


def test_no_publication_no_storage_read(original):
    transfer = Transfer(*original, None)
    transfer.store.db.published = False
    with pytest.raises(HTTPException) as error:
        asyncio.run(transfer.read("document"))
    assert error.value.status_code == 404
    assert transfer.reads == 0 and transfer.released == []


@pytest.mark.parametrize("version", [True, "null", " ", "a" * 1025, "x\ny"])
def test_invalid_version_is_not_rescued_by_matching_scan(original, version):
    store, row = original
    row["custody"]["version"]["provider_version_id"] = version
    row["scan_intent"], row["scan_handle"], row["scan_observation"] = accepted_scan(
        store.scope, row, row["custody"]
    )
    with pytest.raises(HTTPException) as error:
        store.sources(["file"])
    assert error.value.status_code == 409


def test_first_publication_is_limited_to_live_admissions(original):
    store, row = original
    row.update(committed=False, charge_state="reserved")
    with pytest.raises(HTTPException) as error:
        store.sources(["file"], publishing=True)
    assert error.value.status_code == 410
    row["expires_at"] = datetime.now(UTC) + timedelta(minutes=5)
    row["record"]["expires_at"] = row["expires_at"].isoformat()
    assert store.sources(["file"], publishing=True)["file"]["record"]["state"] == "ready"
    with pytest.raises(HTTPException) as error:
        store.sources(["file"])
    assert error.value.status_code == 404


def test_terminal_acceptance_is_checked_before_writing_ready(original):
    store, row = original
    row.update(
        scan_state="terminal",
        scan_quiescent=False,
        file_id=None,
        committed=False,
        charge_state="reserved",
    )
    row["record"].update(state="scanning", file_id=None, ready_artifact=None)
    commands = UploadCommands(store.domain, None, None)
    cleanup = ScanCleanup(**row["scan_handle"], cleaned=True, quiescent=True, blocking_code=None)
    attempt = {"binding_id": cleanup.engine_identity}
    row["scan_handle"] = None
    assert commands.cleanup_matches(row, attempt, cleanup)
    row["scan_observation"]["engine_identity"] = "other"
    assert not commands.cleanup_matches(row, attempt, cleanup)
    row["scan_observation"]["engine_identity"] = cleanup.engine_identity
    row["scan_observation"]["actual_bytes"] = True
    before = deepcopy(row)
    with pytest.raises(HTTPException) as error:
        commands.settle_scan(store, row, attempt, cleanup, admit=True)
    assert error.value.status_code == 409 and row == before


@pytest.mark.parametrize("location", ["custody", "version"])
def test_additional_storage_fields_do_not_reach_the_adapter(original, location):
    store, row = original
    held = row["custody"]
    (held if location == "custody" else held["version"])["extra"] = "unexpected"
    row["scan_intent"], row["scan_handle"], row["scan_observation"] = accepted_scan(
        store.scope, row, held
    )
    with pytest.raises(HTTPException) as error:
        store.sources(["file"])
    assert error.value.status_code == 409
