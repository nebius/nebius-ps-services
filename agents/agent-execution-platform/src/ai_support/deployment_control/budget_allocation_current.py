"""Strict retained metadata reads; no detached record is current authority."""

import psycopg
from psycopg import pq, sql

from . import budget_allocation_records as records
from .budget_allocation_authority import _require
from .budget_allocation_publication import AllocationSnapshot, validate_snapshot
from .budget_allocation_schema import COLUMNS, PREFIX, verify_schema
from .configuration_inputs import digest


def _held(connection, deployment):
    _require(
        type(connection) is psycopg.Connection
        and not connection.closed
        and connection.info.transaction_status == pq.TransactionStatus.INTRANS
    )
    _require(
        connection.execute(
            "SELECT EXISTS(SELECT 1 FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory' "
            "AND granted AND mode='ExclusiveLock' AND objsubid=1 "
            "AND classid::bigint=((hashtextextended(%s,0)>>32)&4294967295) "
            "AND objid::bigint=(hashtextextended(%s,0)&4294967295))",
            ("aep.budget.allocation:" + deployment,) * 2,
        ).fetchone()
        == (True,),
        "budget_allocation_guard_unavailable",
    )


def _read_snapshot(connection, binding, deployment):
    """Mechanics reader on an existing guarded transaction; acquires no locks.

    This is not a consumer admission or an authority-producing API. The actual
    current consumer remains closed until its genuine continuation is selected.
    """
    records._text(deployment)
    _held(connection, deployment)
    verify_schema(connection, binding)
    rows = {}
    for kind, limit in (
        ("authorities", 1),
        ("heads", 1),
        ("publications", 256),
        ("operations", 1024),
        ("verifications", 1022),
    ):
        names = [name for name, _type, _null in COLUMNS[kind]]
        result = connection.execute(
            sql.SQL("SELECT {} FROM {} WHERE deployment_id=%s LIMIT %s").format(
                sql.SQL(",").join(map(sql.Identifier, names)), sql.Identifier("aep", PREFIX + kind)
            ),
            (deployment, limit + 1),
        )
        values = result.fetchmany(limit + 1)
        _require(len(values) <= limit, "budget_allocation_capacity")
        rows[kind] = [dict(zip(names, row, strict=True)) for row in values]
    if not rows["authorities"]:
        _require(not any(rows.values()))
        return None
    _require(len(rows["heads"]) == 1)
    authority, head = rows["authorities"][0], rows["heads"][0]
    purpose = records.purpose(authority["purpose"])
    registration = records.registration(authority["registration"])
    _require(authority["purpose_sha256"] == digest(authority["purpose"]))
    _require(authority["registration_sha256"] == digest(authority["registration"]))
    _require(authority["registration_operation_id"] == registration["registration_operation_id"])
    _require(authority["registration_request_sha256"] == registration["request_sha256"])
    _require(purpose["identity"]["deployment_id"] == deployment)
    for kind, parser in (
        ("heads", records.head),
        ("publications", records.publication),
        ("verifications", records.verification),
    ):
        for row in rows[kind]:
            value = parser(row["record"])
            _require(row["record_sha256"] == digest(row["record"]))
            for name in row:
                if name not in ("record", "record_sha256"):
                    _require(row[name] == value[name], "budget_allocation_projection")
    for row in rows["operations"]:
        command, receipt = records.command(row["command"]), records.receipt(row["receipt"])
        _require(row["request_sha256"] == digest(row["command"]))
        _require(row["receipt_sha256"] == digest(row["receipt"]))
        _require(row["operation_id"] == command["operation_id"] == receipt["operation_id"])
        _require(row["action"] == command["action"] == receipt["action"])
        _require(row["deployment_id"] == receipt["deployment_id"] == deployment)
    snapshot = AllocationSnapshot(
        authority["purpose"],
        authority["registration"],
        head["record"],
        tuple(
            row["record"] for row in sorted(rows["publications"], key=lambda row: row["revision"])
        ),
        tuple((row["command"], row["receipt"]) for row in rows["operations"]),
        tuple(row["record"] for row in rows["verifications"]),
    )
    return validate_snapshot(snapshot)


def prepare_model_allocation(phase, *, operation_id, plan_sha256):
    """No existing current phase has a genuine supported Domain continuation."""
    _require(False, "budget_allocation_domain_original_unavailable")


def bind_model_grant(lease, *, verification_id):
    """Retained records/DTOs cannot manufacture a live allocation lease."""
    _require(False, "budget_allocation_domain_original_unavailable")
