"""Durable local work claims; elapsed time never releases capacity."""

from datetime import UTC, datetime, timedelta

from psycopg.types.json import Jsonb

from ai_support.cloud_workspaces.upload_store import SCOPE_SQL
from ai_support.cloud_workspaces.upload_types import (
    GC_SECONDS,
    SPOOL_BYTES,
    TRANSFER_SECONDS,
    TRANSFER_SLOTS,
)
from ai_support.domain import fail, identifier

ATTEMPT_COLUMNS = (
    "attempt_id,upload_id,purpose,worker_token,binding_id,capacity_kind,spool_bytes,"
    "state,context,created_at,deadline,worker_quiescent,spool_cleaned"
)


def record(row):
    return dict(zip(ATTEMPT_COLUMNS.split(","), row, strict=True)) if row else None


def current(store, upload_id, purpose):
    return record(
        store.db.execute(
            "SELECT "
            + ATTEMPT_COLUMNS
            + " FROM aep.workspace_upload_attempts WHERE "
            + SCOPE_SQL
            + " AND upload_id=%s AND purpose=%s AND state!='released' FOR UPDATE",
            (*store.scope, upload_id, purpose),
        ).fetchone()
    )


def capacity(store, binding, kind):
    # Global rows contain only capacity counts, never another tenant's identities.
    store.db.execute("SELECT set_config('aep.upload_capacity_binding',%s,true)", (binding,))
    store.db.execute(
        "INSERT INTO aep.workspace_upload_capacity(kind,binding_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
        (kind, binding),
    )
    return store.db.execute(
        "SELECT slots,bytes FROM aep.workspace_upload_capacity WHERE kind=%s AND binding_id=%s FOR UPDATE",
        (kind, binding),
    ).fetchone()


def reserve(store, upload, purpose, binding, worker, *, scan=False):
    """Caller already holds workspace, quota and upload locks, in that order."""
    if purpose != "download":
        previous = current(store, upload["upload_id"], purpose)
        if previous:
            return previous, False
    kind, amount = ("scan", 0) if scan else ("transfer", upload["expected_bytes"])
    if purpose == "gc":
        amount = 0
    used = capacity(store, binding, kind)
    if used[0] >= (1 if scan else TRANSFER_SLOTS) or used[1] + amount > SPOOL_BYTES:
        fail(409)
    now = datetime.now(UTC)
    deadline = min(upload["expires_at"], now + timedelta(seconds=TRANSFER_SECONDS))
    if purpose == "download":
        deadline = now + timedelta(seconds=TRANSFER_SECONDS)
    elif purpose == "gc":
        deadline = now + timedelta(seconds=GC_SECONDS)
    if deadline <= now:
        fail(410)
    result = {
        "attempt_id": identifier(),
        "upload_id": upload["upload_id"],
        "purpose": purpose,
        "worker_token": worker,
        "binding_id": binding,
        "capacity_kind": kind,
        "spool_bytes": amount,
        "state": "prepared",
        "context": {"scope": list(store.scope), "principal": store.person},
        "created_at": now,
        "deadline": deadline,
        "worker_quiescent": False,
        "spool_cleaned": False,
    }
    store.db.execute(
        "INSERT INTO aep.workspace_upload_attempts(tenant_id,application_project_id,cloud_workspace_id,"
        + ATTEMPT_COLUMNS
        + ") VALUES ("
        + ",".join(["%s"] * 16)
        + ")",
        (
            *store.scope,
            result["attempt_id"],
            result["upload_id"],
            purpose,
            worker,
            binding,
            kind,
            amount,
            "prepared",
            Jsonb(result["context"]),
            now,
            deadline,
            False,
            False,
        ),
    )
    store.db.execute(
        "UPDATE aep.workspace_upload_capacity SET slots=slots+1,bytes=bytes+%s WHERE kind=%s AND binding_id=%s",
        (amount, kind, binding),
    )
    return result, True


def claim(store, attempt_id, worker):
    row = store.db.execute(
        "SELECT "
        + ATTEMPT_COLUMNS
        + " FROM aep.workspace_upload_attempts WHERE "
        + SCOPE_SQL
        + " AND attempt_id=%s FOR UPDATE",
        (*store.scope, attempt_id),
    ).fetchone()
    attempt = record(row)
    if not attempt or attempt["worker_token"] != worker or attempt["state"] != "prepared":
        return None
    if attempt["deadline"] <= datetime.now(UTC):
        fail(410)
    store.db.execute(
        "UPDATE aep.workspace_upload_attempts SET state='dispatched' WHERE "
        + SCOPE_SQL
        + " AND attempt_id=%s",
        (*store.scope, attempt_id),
    )
    attempt["state"] = "dispatched"
    return attempt


def release(store, attempt_id, worker, *, quiescent, cleaned):
    """Exact owned cleanup may release capacity; no content result is admitted."""
    attempt = record(
        store.db.execute(
            "SELECT "
            + ATTEMPT_COLUMNS
            + " FROM aep.workspace_upload_attempts WHERE "
            + SCOPE_SQL
            + " AND attempt_id=%s FOR UPDATE",
            (*store.scope, attempt_id),
        ).fetchone()
    )
    if not attempt or attempt["worker_token"] != worker:
        return False
    if attempt["state"] == "released":
        return True
    if quiescent is not True or cleaned is not True:
        return False
    capacity(store, attempt["binding_id"], attempt["capacity_kind"])
    store.db.execute(
        "UPDATE aep.workspace_upload_attempts SET state='released',worker_quiescent=true,spool_cleaned=true "
        "WHERE " + SCOPE_SQL + " AND attempt_id=%s",
        (*store.scope, attempt_id),
    )
    store.db.execute(
        "UPDATE aep.workspace_upload_capacity SET slots=slots-1,bytes=bytes-%s WHERE kind=%s AND binding_id=%s",
        (attempt["spool_bytes"], attempt["capacity_kind"], attempt["binding_id"]),
    )
    return True
