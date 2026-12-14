"""Transaction participant for physical reservations, not a Run admission API.

The future C-20 owner must hold its current Run/auth/profile/source checks in the
same outer transaction. This module neither creates that authority nor commits it.
"""

from __future__ import annotations

import json

from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support.resource_reservations.inputs import MAX_QUANTITY, request_bytes


def _scope(connection):
    if connection.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("Reservation kernel requires an owned outer transaction")
    row = connection.execute(
        "SELECT current_setting('aep.tenant_id',true),current_setting('aep.project_id',true),current_setting('aep.principal_id',true)"
    ).fetchone()
    if not row or not all(row):
        raise ValueError("Explicit reservation scope required")
    connection.execute("SELECT set_config('aep.resource_pool','physical-v1',true)")
    return row


def _locks(connection, tenant, project, request):
    pools = sorted(item["pool_id"] for item in request["reservations"])
    # Separate sorted passes: all physical pools, then tenant and project
    # partitions, before any vector or parent row. No lease/window reset exists.
    for pool in pools:
        if not connection.execute(
            "SELECT pool_id FROM aep.resource_pools WHERE pool_id=%s FOR UPDATE", (pool,)
        ).fetchone():
            raise ValueError("Physical capacity unavailable")
    for pool in pools:
        if not connection.execute(
            "SELECT pool_id FROM aep.resource_tenant_allocations WHERE pool_id=%s AND tenant_id=%s FOR UPDATE",
            (pool, tenant),
        ).fetchone():
            raise ValueError("Tenant capacity unavailable")
    for pool in pools:
        if not connection.execute(
            "SELECT allocation_id FROM aep.resource_project_allocations WHERE pool_id=%s AND tenant_id=%s AND application_project_id=%s FOR UPDATE",
            (pool, tenant, project),
        ).fetchone():
            raise ValueError("Project capacity unavailable")


def _records(connection, tenant, project, operation):
    rows = connection.execute(
        "SELECT record,consumed,uncertain,state,release_reason,release_receipt_id FROM aep.resource_reservations "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s ORDER BY pool_id",
        (tenant, project, operation),
    ).fetchall()
    return [
        dict(
            row[0],
            **dict(
                zip(
                    ("consumed", "uncertain", "state", "release_reason", "release_receipt_id"),
                    row[1:],
                    strict=True,
                )
            ),
        )
        for row in rows
    ]


def reserve(connection, request):
    raw = request_bytes(request)
    request = json.loads(raw)
    tenant, project, principal = _scope(connection)
    binding = request["reservations"][0]["record"]["binding"]
    if (binding["tenant_id"], binding["application_project_id"], binding["principal_id"]) != (
        tenant,
        project,
        principal,
    ):
        raise ValueError("Reservation binding scope mismatch")
    operation = request["operation_id"]
    with connection.transaction():
        _locks(connection, tenant, project, request)
        inserted = connection.execute(
            "INSERT INTO aep.resource_vectors (tenant_id,application_project_id,operation_id,request_bytes) "
            "VALUES (%s,%s,%s,%s) ON CONFLICT (tenant_id,application_project_id,operation_id) DO NOTHING RETURNING operation_id",
            (tenant, project, operation, raw),
        ).fetchone()
        if not inserted:
            prior = connection.execute(
                "SELECT request_bytes FROM aep.resource_vectors WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s FOR UPDATE",
                (tenant, project, operation),
            ).fetchone()
            if not prior or bytes(prior[0]) != raw:
                raise ValueError("Reservation operation identity conflicts")
        else:
            for item in request["reservations"]:
                row = item["record"]
                parent = row["parent_reservation_id"]
                connection.execute(
                    "INSERT INTO aep.resource_reservations (tenant_id,application_project_id,operation_id,pool_id,reservation_id,allocation_parent_id,parent_id,record,reserved) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        tenant,
                        project,
                        operation,
                        item["pool_id"],
                        row["reservation_id"],
                        parent if parent.startswith("pa:") else None,
                        parent if parent.startswith("rr:") else None,
                        Jsonb(row),
                        row["reserved"],
                    ),
                )
        # Admission receipts are historical and exact even after occupancy or
        # release changes. Returning one never reauthorizes execution.
        return [item["record"] for item in request["reservations"]]


def _vector(connection, tenant, project, operation):
    row = connection.execute(
        "SELECT request FROM aep.resource_vectors WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (tenant, project, operation),
    ).fetchone()
    if not row:
        raise ValueError("Reservation vector unavailable")
    _locks(connection, tenant, project, row[0])
    connection.execute(
        "SELECT operation_id FROM aep.resource_vectors WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s FOR UPDATE",
        (tenant, project, operation),
    )
    return row[0]


def retain(connection, operation_id, reservation_id, *, consumed, uncertain, state):
    if any(
        type(value) is not int or not 0 <= value <= MAX_QUANTITY for value in (consumed, uncertain)
    ) or state not in {"reserved", "active", "draining", "unknown"}:
        raise ValueError("Invalid physical ownership observation")
    tenant, project, _ = _scope(connection)
    with connection.transaction():
        _vector(connection, tenant, project, operation_id)
        changed = connection.execute(
            "UPDATE aep.resource_reservations SET consumed=%s,uncertain=%s,state=%s WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s AND reservation_id=%s RETURNING reservation_id",
            (consumed, uncertain, state, tenant, project, operation_id, reservation_id),
        ).fetchone()
        if not changed:
            raise ValueError("Reservation unavailable")
        return _records(connection, tenant, project, operation_id)


def release(connection, operation_id, evidence_id):
    tenant, project, _ = _scope(connection)
    with connection.transaction():
        _vector(connection, tenant, project, operation_id)
        connection.execute(
            "UPDATE aep.resource_vectors SET release_evidence_id=%s WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
            (evidence_id, tenant, project, operation_id),
        )
        return _records(connection, tenant, project, operation_id)
