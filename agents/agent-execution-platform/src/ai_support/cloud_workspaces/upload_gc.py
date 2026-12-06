"""Opportunistic same-workspace retirement; uncertainty never frees accounting."""

from datetime import UTC, datetime, timedelta

from anyio import CancelScope
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from ai_support.cloud_workspaces import upload_attempts as attempts
from ai_support.cloud_workspaces.upload_store import SCOPE_SQL, UploadStore
from ai_support.cloud_workspaces.upload_types import (
    GC_BATCH_OBJECTS,
    GC_SECONDS,
    ORPHAN_GRACE_SECONDS,
    StorageVersion,
)
from ai_support.domain import identifier


class UploadCollector:
    def __init__(self, runtime):
        self.runtime, self.commands = runtime, runtime.commands

    def candidates(self, request, scope):
        domain = self.runtime.domain
        with domain.session(request, scope[1], scope[0], content=True) as (db, session, _):
            store = UploadStore(db, domain, session, scope[1], scope[2])
            store.authorize("project.workspaces.write")
            store.workspace()
            return [
                r[0]
                for r in db.execute(
                    "SELECT upload_id FROM aep.workspace_uploads WHERE "
                    + SCOPE_SQL
                    + " AND NOT committed AND gc_state='retained' AND charge_state='reserved' AND expires_at<=%s ORDER BY created_at,upload_id LIMIT %s",
                    (
                        *scope,
                        datetime.now(UTC) - timedelta(seconds=ORPHAN_GRACE_SECONDS),
                        GC_BATCH_OBJECTS,
                    ),
                ).fetchall()
            ]

    def prepare(self, request, scope, upload_id, worker):
        with self.commands.locked(request, scope) as (store, _):
            row = store.upload(upload_id, lock=True)
            if (
                row["committed"]
                or row["gc_state"] != "retained"
                or row["charge_state"] != "reserved"
                or row["expires_at"] > datetime.now(UTC) - timedelta(seconds=ORPHAN_GRACE_SECONDS)
                or (row["scan_state"] != "new" and not row["scan_quiescent"])
            ):
                return None
            if store.db.execute(
                "SELECT 1 FROM aep.workspace_upload_attempts WHERE "
                + SCOPE_SQL
                + " AND upload_id=%s AND state!='released' LIMIT 1",
                (*scope, upload_id),
            ).fetchone():
                return None
            if store.db.execute(
                "SELECT 1 FROM aep.workspace_revision_files WHERE "
                + SCOPE_SQL
                + " AND artifact_id=%s LIMIT 1",
                (*scope, row["artifact_id"]),
            ).fetchone():
                return None
            no_send = row["custody"] is None and (
                row["put_state"] in ("new", "prepared")
                or (row["put_state"] == "rejected" and row["writer_quiescent"])
            )
            if not no_send and (row["custody"] is None or not row["writer_quiescent"]):
                return None
            if not no_send:
                if row["intent"]["storage_binding_id"] != self.runtime.storage_binding_id:
                    return None
                try:
                    attempt, owned = attempts.reserve(
                        store, row, "gc", self.runtime.storage_binding_id, worker
                    )
                except HTTPException as error:
                    if error.status_code != 409:
                        raise
                    # Optional collection cannot consume unavailable capacity or
                    # prevent a fresh metadata admission that fits its quota.
                    return None
                if not owned or attempts.claim(store, attempt["attempt_id"], worker) is None:
                    return None
            # Publication locks this same row and rejects the retirement fence.
            store.db.execute(
                "UPDATE aep.workspace_uploads SET gc_state='retiring' WHERE "
                + SCOPE_SQL
                + " AND upload_id=%s",
                (*scope, upload_id),
            )
            if no_send:
                self.release_charge(store, row)
                store.audit("collect_workspace_upload", upload_id)
                return None
            return row, attempt

    @staticmethod
    def release_charge(store, row):
        store.db.execute(
            "UPDATE aep.workspace_uploads SET gc_state='deleted',charge_state='released' WHERE "
            + SCOPE_SQL
            + " AND upload_id=%s",
            (*store.scope, row["upload_id"]),
        )
        store.db.execute(
            "UPDATE aep.workspace_upload_quota SET reserved_bytes=reserved_bytes-%s WHERE "
            + SCOPE_SQL,
            (row["expected_bytes"], *store.scope),
        )

    def settle(self, request, scope, upload_id, attempt, worker, result):
        with self.commands.locked(request, scope) as (store, _):
            row = store.upload(upload_id, lock=True)
            if row["gc_state"] != "retiring" or row["committed"]:
                return
            if result.state == "absent" and result.local_quiescent:
                self.release_charge(store, row)
                attempts.release(store, attempt["attempt_id"], worker, quiescent=True, cleaned=True)
                store.audit("collect_workspace_upload", upload_id)
            # Unknown delete keeps the exact attempt, no-delete fence and charge.

    async def collect(self, request, scope):
        deadline = datetime.now(UTC) + timedelta(seconds=GC_SECONDS)
        for upload_id in await run_in_threadpool(self.candidates, request, scope):
            if datetime.now(UTC) >= deadline:
                break
            worker = identifier()
            prepared = await run_in_threadpool(self.prepare, request, scope, upload_id, worker)
            if prepared is None:
                continue
            row, attempt = prepared
            with CancelScope(shield=True):
                result = await run_in_threadpool(
                    self.runtime.storage.delete_exact,
                    StorageVersion(**row["custody"]["version"]),
                    min(deadline, attempt["deadline"]),
                )
            await run_in_threadpool(self.settle, request, scope, upload_id, attempt, worker, result)
