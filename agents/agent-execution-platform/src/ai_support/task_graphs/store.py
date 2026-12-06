"""Participate in an owned transaction; never issue policy, admit a Run or commit.

The future Run owner must hold its current authority and resource checks in the
same transaction. A returned historical receipt cannot authorize any execution.
"""

from psycopg.pq import TransactionStatus

from ai_support.task_graphs.inputs import request_bytes


def append_revision(connection, request):
    raw = request_bytes(request)
    if connection.info.transaction_status != TransactionStatus.INTRANS:
        raise ValueError("Graph accounting requires an owned outer transaction")
    scope = connection.execute(
        "SELECT current_setting('aep.tenant_id',true),current_setting('aep.project_id',true),current_setting('aep.principal_id',true)"
    ).fetchone()
    if not scope or not all(scope):
        raise ValueError("Explicit graph scope required")
    tenant, project, _ = scope
    with connection.transaction():
        # The database trigger owns locking, immutable replay, topology and
        # lifetime accounting, including when INSERT is attempted directly.
        inserted = connection.execute(
            "INSERT INTO aep.task_graph_revisions (tenant_id,application_project_id,run_id,operation_id,request_bytes) "
            "VALUES (%s,%s,%s,%s,%s) RETURNING receipt",
            (tenant, project, request["run_id"], request["operation_id"], raw),
        ).fetchone()
        if inserted:
            return inserted[0]
        prior = connection.execute(
            "SELECT receipt FROM aep.task_graph_revisions WHERE tenant_id=%s AND application_project_id=%s AND run_id=%s AND operation_id=%s",
            (tenant, project, request["run_id"], request["operation_id"]),
        ).fetchone()
        if not prior:
            raise ValueError("Graph receipt unavailable")
        return prior[0]
