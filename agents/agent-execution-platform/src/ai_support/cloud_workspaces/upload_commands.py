"""Short authorization/claim/settlement transactions for upload I/O."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from ai_support.cloud_workspaces import upload_attempts as attempts
from ai_support.cloud_workspaces.upload_store import SCOPE_SQL, UploadStore, digest
from ai_support.cloud_workspaces.upload_types import (
    CLASSIFICATION,
    PROFILE_DIGEST,
    SCAN_SECONDS,
    ScanIntent,
    valid_provider_version,
)
from ai_support.db.transaction import tenant_transaction
from ai_support.domain import fail, identifier


def document(value):
    value = asdict(value)
    if isinstance(value.get("deadline"), datetime):
        value["deadline"] = value["deadline"].isoformat()
    return value


class UploadCommands:
    def __init__(self, domain, runtime, origin):
        self.domain, self.runtime, self.origin = domain, runtime, origin

    @contextmanager
    def locked(self, request, scope, *, write=True):
        tenant, project, workspace = scope
        with self.domain.session(
            request, project, tenant, content=True, authorization_write=True
        ) as (db, session, _):
            store = UploadStore(db, self.domain, session, project, workspace)
            store.authorize("project.workspaces.write" if write else "project.workspaces.read")
            key = None
            if write:
                key = self.domain.mutation(
                    request, session, "project.workspaces.write", self.origin
                )
                if (
                    len(request.headers.getlist("idempotency-key")) != 1
                    or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key) is None
                ):
                    fail(422)
            store.workspace(lock=True)
            store.quota(self.runtime.quota)
            yield store, key
            store.admission_fresh()

    def previous(self, store, request, key, operation, value):
        scope = (store.scope[0], store.person, operation, request.url.path, key)
        store.db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
        )
        row = store.db.execute(
            "SELECT request_digest,status,response,location,expires_at FROM aep.idempotency_requests "
            "WHERE tenant_id=%s AND principal_id=%s AND operation=%s AND target=%s AND retry_key=%s",
            scope,
        ).fetchone()
        if row is None:
            return None
        if row[0] != digest({"operation": operation, "target": request.url.path, "body": value}):
            fail(409)
        if row[4] <= datetime.now(UTC):
            raise HTTPException(410, headers={"Location": row[3]})
        return row[1], row[2], row[3], row[4]

    def prepare(self, request, scope, upload_id, worker, purpose, *, operation=None, value=None):
        with self.locked(request, scope, write=purpose != "download") as (store, key):
            if purpose == "download":
                source = store.sources([upload_id])[upload_id]
                upload_id = source["upload_id"]
            row = store.upload(upload_id, lock=True)
            if purpose != "download":
                store.live(row)
            if row["intent"]["storage_binding_id"] != self.runtime.storage_binding_id:
                fail(503)
            if value is not None and (
                type(value["bytes"]) is not int
                or any(
                    value[f] != row["record"]["admitted_request"][f] for f in ("sha256", "bytes")
                )
            ):
                fail(422)
            semantic = value or {
                f: row["record"]["admitted_request"][f] for f in ("sha256", "bytes")
            }
            if operation:
                receipt = self.previous(store, request, key, operation, semantic)
                if receipt:
                    return {"receipt": receipt, "row": row, "semantic": semantic}
            if purpose == "put" and row["put_state"] in ("dispatched", "verified"):
                return {"row": row, "semantic": semantic, "owned": False}
            if purpose == "put" and row["put_state"] == "rejected":
                fail(409)
            attempt, owned = attempts.reserve(
                store, row, purpose, self.runtime.storage_binding_id, worker
            )
            if owned and purpose == "put":
                store.db.execute(
                    "UPDATE aep.workspace_uploads SET put_state='prepared' WHERE "
                    + SCOPE_SQL
                    + " AND upload_id=%s",
                    (*scope, upload_id),
                )
            return {"row": row, "semantic": semantic, "attempt": attempt, "owned": owned}

    def dispatch(self, request, scope, upload_id, attempt, worker, *, scan=False, download=False):
        with self.locked(request, scope, write=not download) as (store, _):
            row = store.upload(upload_id, lock=True)
            if download:
                store.sources([row["file_id"]])
            else:
                store.live(row)
            permit = attempts.claim(store, attempt["attempt_id"], worker)
            if permit and attempt["purpose"] in ("put", "scan"):
                column = "scan_state" if scan else "put_state"
                store.db.execute(
                    "UPDATE aep.workspace_uploads SET "
                    + column
                    + "='dispatched' WHERE "
                    + SCOPE_SQL
                    + " AND upload_id=%s",
                    (*scope, upload_id),
                )
            return permit

    def spooled(self, request, scope, upload_id, attempt, worker, binding, *, download=False):
        with self.locked(request, scope, write=not download) as (store, _):
            row = store.upload(upload_id, lock=True)
            if not download:
                store.live(row)
            owned = store.db.execute(
                "SELECT state,worker_token,context FROM aep.workspace_upload_attempts WHERE "
                + SCOPE_SQL
                + " AND attempt_id=%s FOR UPDATE",
                (*scope, attempt["attempt_id"]),
            ).fetchone()
            if not owned or owned[0] != "prepared" or owned[1] != worker or "spool" in owned[2]:
                fail(409)
            store.db.execute(
                "UPDATE aep.workspace_upload_attempts SET context=%s WHERE "
                + SCOPE_SQL
                + " AND attempt_id=%s",
                (Jsonb({**owned[2], "spool": binding}), *scope, attempt["attempt_id"]),
            )

    def custody(self, request, scope, upload_id, observation, *, writer_quiescent=False):
        with self.locked(request, scope) as (store, _):
            row = store.upload(upload_id, lock=True)
            store.live(row)
            if observation.state != "verified" or observation.custody is None:
                return
            result, intent = document(observation.custody), row["intent"]
            version = result["version"]
            if (
                version["storage_binding_id"] != intent["storage_binding_id"]
                or version["object_id"] != intent["object_id"]
                or not valid_provider_version(version["provider_version_id"])
                or result["operation_id"] != intent["operation_id"]
                or result["intent_digest"] != intent["intent_digest"]
                or result["sha256"] != intent["expected_sha256"]
                or type(result["bytes"]) is not int
                or result["bytes"] != intent["expected_bytes"]
                or result["media_type"] != intent["media_type"]
                or (row["custody"] is not None and row["custody"] != result)
            ):
                fail(409)
            record = row["record"]
            if record["state"] == "staged":
                record.update(state="uploaded", blocking_codes=[])
            store.db.execute(
                "UPDATE aep.workspace_uploads SET custody=%s,put_state='verified',writer_quiescent=writer_quiescent OR %s,record=%s WHERE "
                + SCOPE_SQL
                + " AND upload_id=%s",
                (Jsonb(result), writer_quiescent is True, Jsonb(record), *scope, upload_id),
            )

    def put_finished(self, request, scope, upload_id, observation):
        with self.locked(request, scope) as (store, _):
            row = store.upload(upload_id, lock=True)
            store.live(row)
            known = observation.local_quiescent and observation.dispatched is not None
            record = row["record"]
            put_state = row["put_state"]
            if row["put_state"] == "verified":
                pass  # A delayed writer result cannot downgrade verified custody.
            elif observation.dispatched is False and observation.local_quiescent:
                put_state = "rejected"
                record.update(state="blocked", blocking_codes=["custody_rejected"])
            elif observation.state == "rejected":
                record.update(state="blocked", blocking_codes=["custody_rejected"])
            elif observation.state != "candidate":
                record["blocking_codes"] = ["custody_reconciliation_required"]
            store.db.execute(
                "UPDATE aep.workspace_uploads SET writer_quiescent=writer_quiescent OR %s,record=%s,put_state=%s WHERE "
                + SCOPE_SQL
                + " AND upload_id=%s",
                (known, Jsonb(record), put_state, *scope, upload_id),
            )

    def put_not_dispatched(self, scope, person, upload_id, captured_attempt, observation):
        """Retain exact local no-send proof without reviving public authority."""
        if not (
            observation.dispatched is False
            and observation.local_quiescent is True
            and observation.version is None
        ):
            return False
        with self.resource_locked(scope, person) as store:
            row = store.upload(upload_id, lock=True)
            attempt = attempts.current(store, upload_id, "put")
            if (
                not attempt
                or attempt["attempt_id"] != captured_attempt["attempt_id"]
                or attempt["worker_token"] != captured_attempt["worker_token"]
                or attempt["binding_id"] != row["intent"]["storage_binding_id"]
                or attempt["state"] != "dispatched"
                or row["put_state"] != "dispatched"
                or row["custody"] is not None
                or row["gc_state"] != "retained"
            ):
                return False
            record = row["record"]
            record.update(state="blocked", blocking_codes=["custody_rejected"])
            self.domain.registry.validate("UploadAdmission", record)
            store.db.execute(
                "UPDATE aep.workspace_uploads SET put_state='rejected',writer_quiescent=true,record=%s WHERE "
                + SCOPE_SQL
                + " AND upload_id=%s",
                (Jsonb(record), *scope, upload_id),
            )
            # The transfer claim remains held until actual local spool cleanup.
            return True

    def finish(self, request, scope, upload_id, operation, semantic):
        with self.locked(request, scope) as (store, key):
            row = store.upload(upload_id, lock=True)
            store.live(row)
            value = store.admission(row)
            self.domain.registry.validate("UploadAdmission", value)

            def produce(_digest):
                store.audit(operation, upload_id)
                return 201, value, store.location("uploads/" + upload_id)

            return self.domain.admitted(
                store.db, store.session, key, operation, request.url.path, semantic, produce
            )

    def scan_prepare(self, request, scope, upload_id, worker):
        with self.locked(request, scope) as (store, _):
            row = store.upload(upload_id, lock=True)
            store.live(row)
            if row["custody"] is None:
                fail(409)
            if row["scan_state"] == "cleaned":
                return row, None, False
            attempt, owned = attempts.reserve(
                store, row, "scan", self.runtime.scanner.binding.engine_identity, worker, scan=True
            )
            if attempt["binding_id"] != self.runtime.scanner.binding.engine_identity:
                fail(503)
            if row["scan_intent"] is None:
                intent = ScanIntent(
                    scan_id=identifier(),
                    engine_binding_id=self.runtime.scanner.binding.binding_id,
                    custody_identity=digest(row["custody"]),
                    input_binding_digest=digest(
                        {"scope": scope, "upload_id": upload_id, "custody": row["custody"]}
                    ),
                    expected_sha256=row["intent"]["expected_sha256"],
                    expected_bytes=row["expected_bytes"],
                    media_type=row["intent"]["media_type"],
                    policy_digest=PROFILE_DIGEST,
                    scanner_profile_digest=PROFILE_DIGEST,
                    image_digest=self.runtime.scanner.binding.image_digest,
                    deadline=min(
                        row["expires_at"], datetime.now(UTC) + timedelta(seconds=SCAN_SECONDS)
                    ),
                )
                row["scan_intent"] = document(intent)
                store.db.execute(
                    "UPDATE aep.workspace_uploads SET scan_intent=%s,scan_state='prepared' WHERE "
                    + SCOPE_SQL
                    + " AND upload_id=%s",
                    (Jsonb(row["scan_intent"]), *scope, upload_id),
                )
            elif (
                row["scan_intent"]["engine_binding_id"] != self.runtime.scanner.binding.binding_id
                or row["scan_intent"]["image_digest"] != self.runtime.scanner.binding.image_digest
                or row["scan_intent"]["scanner_profile_digest"] != PROFILE_DIGEST
            ):
                fail(503)
            return row, attempt, owned

    def scan_observed(self, request, scope, upload_id, observation, handle=None):
        with self.locked(request, scope) as (store, _):
            row = store.upload(upload_id, lock=True)
            store.live(row)
            return self.observe_scan(store, row, observation, handle)

    def scan_resource_observed(
        self, scope, person, upload_id, captured_attempt, observation, handle
    ):
        with self.resource_locked(scope, person) as store:
            row = store.upload(upload_id, lock=True)
            attempt = attempts.current(store, upload_id, "scan")
            if (
                not attempt
                or attempt["attempt_id"] != captured_attempt["attempt_id"]
                or attempt["worker_token"] != captured_attempt["worker_token"]
                or observation.phase != "exited"
                or observation.quiescent is not True
            ):
                return False
            return self.observe_scan(store, row, observation, handle)

    def scan_not_dispatched(self, scope, person, upload_id, captured_attempt, started):
        if not (
            started.dispatched is False
            and started.local_quiescent is True
            and started.handle is None
        ):
            return False
        with self.resource_locked(scope, person) as store:
            row = store.upload(upload_id, lock=True)
            attempt = attempts.current(store, upload_id, "scan")
            if (
                not attempt
                or attempt["attempt_id"] != captured_attempt["attempt_id"]
                or attempt["worker_token"] != captured_attempt["worker_token"]
                or attempt["state"] != "dispatched"
                or row["scan_state"] != "dispatched"
                or row["scan_handle"] is not None
                or row["scan_observation"] is not None
            ):
                return False
            record = row["record"]
            record.update(
                state="blocked",
                file_id=None,
                ready_artifact=None,
                blocking_codes=["scan_not_dispatched"],
            )
            self.domain.registry.validate("UploadAdmission", record)
            store.db.execute(
                "UPDATE aep.workspace_uploads SET scan_state='cleaned',scan_quiescent=true,record=%s WHERE "
                + SCOPE_SQL
                + " AND upload_id=%s",
                (Jsonb(record), *scope, upload_id),
            )
            if not attempts.release(
                store, attempt["attempt_id"], attempt["worker_token"], quiescent=True, cleaned=True
            ):
                fail(409)
            return True

    def observe_scan(self, store, row, observation, handle):
        upload_id = row["upload_id"]
        if row["scan_state"] == "cleaned" or (
            row["scan_state"] == "terminal" and row["scan_observation"]["quiescent"]
        ):
            return False
        intent = row["scan_intent"]
        attempt = attempts.current(store, upload_id, "scan")
        if (
            intent is None
            or attempt is None
            or observation.engine_identity != attempt["binding_id"]
            or any(
                getattr(observation, field) != intent[source]
                for field, source in (
                    ("scan_id", "scan_id"),
                    ("input_binding_digest", "input_binding_digest"),
                    ("policy_digest", "policy_digest"),
                    ("scanner_profile_digest", "scanner_profile_digest"),
                )
            )
        ):
            fail(409)
        if handle is not None and (
            handle.scan_id != intent["scan_id"]
            or handle.engine_identity != attempt["binding_id"]
            or handle.runtime_identity != observation.runtime_identity
        ):
            fail(409)
        terminal = observation.phase == "exited"
        if observation.verdict == "accepted" and (
            observation.actual_sha256 != intent["expected_sha256"]
            or type(observation.actual_bytes) is not int
            or observation.actual_bytes != intent["expected_bytes"]
        ):
            fail(409)
        record = row["record"]
        record.update(
            state="scanning",
            blocking_codes=[] if terminal else ["scan_reconciliation_required"],
        )
        store.db.execute(
            "UPDATE aep.workspace_uploads SET scan_observation=%s,scan_handle=COALESCE(%s,scan_handle),scan_state=%s,record=%s WHERE "
            + SCOPE_SQL
            + " AND upload_id=%s",
            (
                Jsonb(document(observation)),
                Jsonb(document(handle)) if handle else None,
                "terminal" if terminal else row["scan_state"],
                Jsonb(record),
                *store.scope,
                upload_id,
            ),
        )
        return terminal

    @staticmethod
    def cleanup_matches(row, attempt, cleanup):
        intent, observed = row["scan_intent"], row["scan_observation"]
        return bool(
            observed
            and intent
            and attempt
            and cleanup.cleaned is True
            and cleanup.quiescent is True
            and observed["quiescent"] is True
            and observed["scan_id"] == cleanup.scan_id == intent["scan_id"]
            and observed["engine_identity"] == cleanup.engine_identity == attempt["binding_id"]
            and cleanup.runtime_identity == observed["runtime_identity"]
        )

    def scan_cleaned(self, request, scope, upload_id, cleanup):
        with self.locked(request, scope) as (store, _):
            row = store.upload(upload_id, lock=True)
            store.live(row)
            attempt = attempts.current(store, upload_id, "scan")
            return self.settle_scan(store, row, attempt, cleanup, admit=True)

    def settle_scan(self, store, row, attempt, cleanup, *, admit):
        if row["scan_state"] != "terminal" or not self.cleanup_matches(row, attempt, cleanup):
            return False
        record, observed = row["record"].copy(), row["scan_observation"]
        file_id = None
        if admit and observed["verdict"] == "accepted":
            file_id = identifier()
            artifact = {
                "artifact_id": row["artifact_id"],
                "tenant_id": store.scope[0],
                "application_project_id": store.scope[1],
                "object_version": row["object_version"],
                "sha256": row["intent"]["expected_sha256"],
                "bytes": row["expected_bytes"],
                "media_type": row["intent"]["media_type"],
                "classification": CLASSIFICATION,
                "lineage_id": "original-upload-" + row["upload_id"],
            }
            record.update(
                state="ready", file_id=file_id, ready_artifact=artifact, blocking_codes=[]
            )
            store.checked_artifact(
                {
                    **row,
                    "record": record,
                    "file_id": file_id,
                    "scan_state": "cleaned",
                    "scan_quiescent": True,
                }
            )
        else:
            record.update(
                state="blocked",
                file_id=None,
                ready_artifact=None,
                blocking_codes=[
                    (observed["blocking_code"] or "format_rejected")
                    if admit
                    else "scan_cleanup_only"
                ],
            )
        self.domain.registry.validate("UploadAdmission", record)
        store.db.execute(
            "UPDATE aep.workspace_uploads SET scan_state='cleaned',scan_quiescent=true,file_id=%s,record=%s WHERE "
            + SCOPE_SQL
            + " AND upload_id=%s",
            (file_id, Jsonb(record), *store.scope, row["upload_id"]),
        )
        if not attempts.release(
            store, attempt["attempt_id"], attempt["worker_token"], quiescent=True, cleaned=True
        ):
            fail(409)
        return True

    def scan_resource_cleaned(self, scope, person, upload_id, captured_attempt, cleanup):
        """Settle only exact terminal resource cleanup, never user admission."""
        with self.resource_locked(scope, person) as store:
            row = store.upload(upload_id, lock=True)
            attempt = attempts.record(
                store.db.execute(
                    "SELECT "
                    + attempts.ATTEMPT_COLUMNS
                    + " FROM aep.workspace_upload_attempts WHERE "
                    + SCOPE_SQL
                    + " AND upload_id=%s AND attempt_id=%s FOR UPDATE",
                    (*scope, upload_id, captured_attempt["attempt_id"]),
                ).fetchone()
            )
            if (
                not attempt
                or attempt["purpose"] != "scan"
                or attempt["worker_token"] != captured_attempt["worker_token"]
                or not self.cleanup_matches(row, attempt, cleanup)
            ):
                return False
            if row["scan_state"] == "cleaned" and attempt["state"] == "released":
                # Fresh durable read resolves an ambiguous previous settlement.
                return True
            return self.settle_scan(store, row, attempt, cleanup, admit=False)

    @contextmanager
    def resource_locked(self, scope, person):
        """Exact local resource ownership survives user-session expiry."""
        with (
            self.domain.pool.connection() as db,
            tenant_transaction(
                db, tenant_id=scope[0], principal_id=person, application_project_id=scope[1]
            ),
        ):
            db.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (scope[0],)
            ).fetchone()
            store = UploadStore(
                db, self.domain, {"tenant_id": scope[0], "principal_id": person}, scope[1], scope[2]
            )
            store.workspace(lock=True)
            store.quota(self.runtime.quota)
            yield store

    def release(self, scope, person, upload_id, attempt, worker, *, quiescent, cleaned):
        """Resource-owner cleanup remains possible after user-session revocation.

        This path can only release an exact owned local claim. It never admits
        content, changes a public receipt, or confers user authorization.
        """
        with self.resource_locked(scope, person) as store:
            store.upload(upload_id, lock=True)
            return attempts.release(
                store, attempt["attempt_id"], worker, quiescent=quiescent, cleaned=cleaned
            )
