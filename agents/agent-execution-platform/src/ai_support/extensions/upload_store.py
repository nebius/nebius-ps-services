"""Short transactions for extension quarantine, with no network or filesystem I/O."""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from datetime import timedelta

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ai_support.db.transaction import tenant_transaction
from ai_support.domain import fail, identifier
from ai_support.extensions.upload_types import (
    EXPIRY_SECONDS,
    MAX_BYTES,
    QUALIFICATION_SECONDS,
    TRANSFER_SECONDS,
)


def scope_digest(scope, artifact_id):
    return hashlib.sha256(
        json.dumps([*scope, artifact_id], separators=(",", ":")).encode()
    ).hexdigest()


def collection_cutoff(db):
    """Collection eligibility clock; never expires a writer or transfer claim."""
    return db.execute("SELECT clock_timestamp()").fetchone()[0]


class UploadStore:
    def __init__(self, domain, origin, configuration):
        self.domain, self.origin, self.configuration = domain, origin, configuration

    def authorize(self, request, scope):
        with self.authorized(request, scope):
            pass

    @contextmanager
    def authorized(self, request, scope):
        tenant, project = scope
        with self.domain.session(
            request, project, tenant, content=True, authorization_write=True
        ) as (db, session, _):
            key = self.domain.mutation(
                request,
                session,
                "project.tools.install" if project is not None else "tenant.tools.manage",
                self.origin,
            )
            yield db, session, key

    def pool(self, db):
        db.execute("SELECT set_config('aep.extension_pool','quarantine-v1',true)")
        config = self.configuration
        db.execute(
            "INSERT INTO aep.extension_quarantine_pool "
            "(singleton,configuration,byte_limit,object_limit,transfer_limit) VALUES (true,%s,%s,%s,%s) "
            "ON CONFLICT (singleton) DO NOTHING",
            (Jsonb(config), config["max_bytes"], config["max_objects"], config["max_transfers"]),
        )
        with db.cursor(row_factory=dict_row) as cursor:
            pool = cursor.execute(
                "SELECT * FROM aep.extension_quarantine_pool WHERE singleton FOR UPDATE"
            ).fetchone()
        if pool["configuration"] != config:
            fail(503)
        return pool

    @staticmethod
    def row(db, scope, artifact_id):
        with db.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "SELECT * FROM aep.extension_uploads WHERE tenant_id=%s "
                "AND application_project_id IS NOT DISTINCT FROM %s AND artifact_id=%s FOR UPDATE",
                (*scope, artifact_id),
            ).fetchone()
        if row is None:
            fail(404)
        return row

    @staticmethod
    def attempt(db, scope, artifact_id, worker):
        with db.cursor(row_factory=dict_row) as cursor:
            attempt = cursor.execute(
                "SELECT * FROM aep.extension_upload_attempts WHERE tenant_id=%s "
                "AND application_project_id IS NOT DISTINCT FROM %s "
                "AND artifact_id=%s AND worker=%s FOR UPDATE",
                (*scope, artifact_id, worker),
            ).fetchone()
        if attempt is None or attempt["released"]:
            fail(409)
        return attempt

    @staticmethod
    def live(db, row):
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        if row["expires_at"] <= now or row["gc_state"] != "retained":
            fail(410)
        if row["put_state"] == "failed":
            fail(409)
        return now

    def claim(self, db, pool, scope, row, purpose, now, worker):
        active = db.execute(
            "SELECT 1 FROM aep.extension_upload_attempts WHERE tenant_id=%s AND artifact_id=%s AND NOT released",
            (scope[0], row["artifact_id"]),
        ).fetchone()
        if active:
            fail(409)
        if pool["transfers"] >= pool["transfer_limit"]:
            fail(429)
        seconds = (
            60
            if purpose == "collect"
            else QUALIFICATION_SECONDS
            if purpose == "test"
            else TRANSFER_SECONDS
        )
        deadline = now + timedelta(seconds=seconds)
        db.execute(
            "INSERT INTO aep.extension_upload_attempts "
            "(tenant_id,application_project_id,artifact_id,worker,purpose,created_at,deadline) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (*scope, row["artifact_id"], worker, purpose, now, deadline),
        )
        return {"row": row, "worker": worker, "deadline": deadline, "purpose": purpose}

    def admit(self, request, scope, worker):
        with self.authorized(request, scope) as (db, session, key):
            pool = self.pool(db)
            with db.cursor(row_factory=dict_row) as cursor:
                row = cursor.execute(
                    "SELECT * FROM aep.extension_uploads WHERE tenant_id=%s "
                    "AND application_project_id IS NOT DISTINCT FROM %s "
                    "AND principal_id=%s AND retry_key=%s FOR UPDATE",
                    (*scope, session["principal_id"], key),
                ).fetchone()
            if row is not None:
                # Known body identities remain comparable after expiry. A
                # changed body is still a conflict; it never becomes new work.
                now = (
                    db.execute("SELECT clock_timestamp()").fetchone()[0]
                    if row["intent"] is not None
                    else self.live(db, row)
                )
                return self.claim(db, pool, scope, row, "retry", now, worker)
            if (
                pool["objects"] >= pool["object_limit"]
                or pool["bytes"] + MAX_BYTES > pool["byte_limit"]
            ):
                fail(429)
            now = db.execute("SELECT clock_timestamp()").fetchone()[0]
            artifact_id = identifier()
            db.execute(
                "INSERT INTO aep.extension_uploads "
                "(tenant_id,application_project_id,artifact_id,principal_id,retry_key,created_at,expires_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    *scope,
                    artifact_id,
                    session["principal_id"],
                    key,
                    now,
                    now + timedelta(seconds=EXPIRY_SECONDS),
                ),
            )
            row = self.row(db, scope, artifact_id)
            return self.claim(db, pool, scope, row, "upload", now, worker)

    def spooled(self, request, scope, claim, binding):
        with self.authorized(request, scope) as (db, _, _):
            self.pool(db)
            row = self.row(db, scope, claim["row"]["artifact_id"])
            if claim["purpose"] != "retry" or row["intent"] is None:
                self.live(db, row)
            self.attempt(db, scope, row["artifact_id"], claim["worker"])
            db.execute(
                "UPDATE aep.extension_upload_attempts SET spool=%s WHERE tenant_id=%s AND worker=%s",
                (Jsonb(binding), scope[0], claim["worker"]),
            )

    def prepare(self, request, scope, claim, sha256, size):
        with self.authorized(request, scope) as (db, _, _):
            self.pool(db)
            row = self.row(db, scope, claim["row"]["artifact_id"])
            now = db.execute("SELECT clock_timestamp()").fetchone()[0]
            attempt = self.attempt(db, scope, row["artifact_id"], claim["worker"])
            if attempt["deadline"] <= now or attempt["spool"] is None:
                fail(409)
            intent = {
                "artifact_id": row["artifact_id"],
                "sha256": sha256,
                "size_bytes": size,
                "scope_digest": scope_digest(scope, row["artifact_id"]),
            }
            if row["intent"] is not None and row["intent"] != intent:
                fail(409)
            self.live(db, row)
            if row["intent"] is None:
                if claim["purpose"] != "upload" or row["put_state"] != "receiving":
                    fail(409)
                db.execute(
                    "UPDATE aep.extension_uploads SET intent=%s,put_state='prepared' WHERE tenant_id=%s AND artifact_id=%s",
                    (Jsonb(intent), scope[0], row["artifact_id"]),
                )
            return self.row(db, scope, row["artifact_id"])

    def dispatch(self, request, scope, claim):
        with self.authorized(request, scope) as (db, _, _):
            self.pool(db)
            row = self.row(db, scope, claim["row"]["artifact_id"])
            now = self.live(db, row)
            attempt = self.attempt(db, scope, row["artifact_id"], claim["worker"])
            if (
                attempt["deadline"] <= now
                or row["put_state"] != "prepared"
                or claim["purpose"] != "upload"
            ):
                fail(409)
            db.execute(
                "UPDATE aep.extension_uploads SET put_state='dispatched' WHERE tenant_id=%s AND artifact_id=%s",
                (scope[0], row["artifact_id"]),
            )

    @contextmanager
    def owned(self, scope, claim):
        # Physical settlement must survive logout. This owner accepts only its
        # exact persisted claim, and cannot publish a receipt or gain authority.
        with (
            self.domain.pool.connection() as db,
            tenant_transaction(
                db,
                tenant_id=scope[0],
                principal_id=claim["row"]["principal_id"],
                application_project_id=scope[1],
            ),
        ):
            self.pool(db)
            row = self.row(db, scope, claim["row"]["artifact_id"])
            attempt = self.attempt(db, scope, row["artifact_id"], claim["worker"])
            yield db, row, attempt

    def observed(self, scope, claim, observation, *, put=False):
        with self.owned(scope, claim) as (db, row, _):
            if observation.version is not None:
                db.execute(
                    "UPDATE aep.extension_uploads SET version=%s,writer_settled=writer_settled OR %s "
                    "WHERE tenant_id=%s AND artifact_id=%s",
                    (
                        observation.version,
                        put and observation.sent is True,
                        scope[0],
                        row["artifact_id"],
                    ),
                )
            elif put and observation.sent is False:
                db.execute(
                    "UPDATE aep.extension_uploads SET writer_settled=true,put_state='failed' "
                    "WHERE tenant_id=%s AND artifact_id=%s",
                    (scope[0], row["artifact_id"]),
                )

    def publish(self, request, scope, claim, observation=None):
        with self.authorized(request, scope) as (db, _, _):
            self.pool(db)
            row = self.row(db, scope, claim["row"]["artifact_id"])
            now = self.live(db, row)
            attempt = self.attempt(db, scope, row["artifact_id"], claim["worker"])
            if attempt["deadline"] <= now:
                fail(409)
            if row["receipt"] is not None:
                return row["receipt"]
            if (
                observation is None
                or not observation.verified
                or observation.version != row["version"]
                or not observation.local_quiescent
            ):
                fail(503)
            receipt = {
                "artifact_id": row["artifact_id"],
                "tenant_id": scope[0],
                "application_project_id": scope[1],
                "sha256": row["intent"]["sha256"],
                "size_bytes": row["intent"]["size_bytes"],
                "expires_at": row["expires_at"].isoformat().replace("+00:00", "Z"),
            }
            self.domain.registry.validate("ExtensionUploadReceipt", receipt)
            db.execute(
                "UPDATE aep.extension_uploads SET receipt=%s,put_state='stored' WHERE tenant_id=%s AND artifact_id=%s",
                (Jsonb(receipt), scope[0], row["artifact_id"]),
            )
            return receipt

    def release(self, scope, claim, *, cleaned, quiescent, absent=False):
        if not cleaned or not quiescent:
            return
        with self.owned(scope, claim) as (db, row, attempt):
            if attempt["purpose"] == "upload" and row["put_state"] in ("receiving", "prepared"):
                db.execute(
                    "UPDATE aep.extension_uploads SET put_state='failed',writer_settled=true "
                    "WHERE tenant_id=%s AND artifact_id=%s",
                    (scope[0], row["artifact_id"]),
                )
                row = self.row(db, scope, row["artifact_id"])
            no_send = (
                row["put_state"] == "failed" and row["writer_settled"] and row["version"] is None
            )
            deleted = (
                attempt["purpose"] == "collect"
                and row["gc_state"] == "retiring"
                and absent
                and row["writer_settled"]
            )
            if row["charged"] and not row["referenced"] and (no_send or deleted):
                db.execute(
                    "UPDATE aep.extension_uploads SET charged=false,gc_state='deleted' WHERE tenant_id=%s AND artifact_id=%s",
                    (scope[0], row["artifact_id"]),
                )
            db.execute(
                "UPDATE aep.extension_upload_attempts SET released=true WHERE tenant_id=%s AND worker=%s",
                (scope[0], claim["worker"]),
            )

    def collect_claim(self, request, scope, worker):
        with self.authorized(request, scope) as (db, _, _):
            pool = self.pool(db)
            if pool["transfers"] >= pool["transfer_limit"]:
                return None
            with db.cursor(row_factory=dict_row) as cursor:
                row = cursor.execute(
                    "SELECT * FROM aep.extension_uploads u WHERE tenant_id=%s "
                    "AND application_project_id IS NOT DISTINCT FROM %s AND expires_at<=%s "
                    "AND charged AND NOT referenced AND writer_settled AND version IS NOT NULL "
                    "AND gc_state IN ('retained','retiring') AND NOT EXISTS "
                    "(SELECT 1 FROM aep.extension_upload_attempts a WHERE a.tenant_id=u.tenant_id "
                    "AND a.artifact_id=u.artifact_id AND NOT a.released) ORDER BY expires_at,artifact_id LIMIT 1 FOR UPDATE",
                    (*scope, collection_cutoff(db)),
                ).fetchone()
            if row is None:
                return None
            now = db.execute("SELECT clock_timestamp()").fetchone()[0]
            claim = self.claim(db, pool, scope, row, "collect", now, worker)
            db.execute(
                "UPDATE aep.extension_uploads SET gc_state='retiring' WHERE tenant_id=%s AND artifact_id=%s",
                (scope[0], row["artifact_id"]),
            )
            return claim
