"""Atomic project suspension; readiness and activation remain separate owners."""

from urllib.parse import quote

from psycopg.types.json import Jsonb

from .domain import fail, identifier


def suspend_project(db, domain, session, project, body, request_digest):
    """Caller holds the tenant authorization write lock and current authority."""
    tenant = session["tenant_id"]
    row = db.execute(
        "SELECT record FROM aep.access_projects WHERE tenant_id=%s "
        "AND application_project_id=%s FOR UPDATE",
        (tenant, project),
    ).fetchone()
    if row is None:
        fail(404)
    record = row[0]
    expected = (body["expected_revision"], body["expected_authorization_revision"])
    current = (record["revision"], record["authorization_revision"])
    state, codes = "suspended", []
    if expected != current:
        state, codes = "fenced", ["revision_conflict"]
    elif record["status"] == "suspended":
        state, codes = "failed", ["project_already_suspended"]
    elif record["status"] not in {"provisioning", "active", "provisioning_failed"}:
        fail(503)
    if state == "suspended":
        record = {**record, "status": "suspended", "revision": record["revision"] + 1}
        domain.registry.validate("AccessProject", record)
        db.execute(
            "UPDATE aep.access_projects SET record=%s WHERE tenant_id=%s "
            "AND application_project_id=%s",
            (Jsonb(record), tenant, project),
        )
        authorization = domain.access_change(
            db,
            session,
            project,
            "change_project_lifecycle",
            project,
            record["revision"],
            removed=True,
        )
        expected = (record["revision"], authorization)
    receipt_id = identifier()
    result = {
        "tenant_id": tenant,
        "application_project_id": project,
        "receipt_id": receipt_id,
        "request_digest": request_digest,
        "requester_id": session["principal_id"],
        "expected_project_revision": expected[0],
        "expected_authorization_revision": expected[1],
        "state": state,
        "bootstrap_assignment_ids": [],
        "blocking_codes": codes,
        "operation": "suspend",
    }
    domain.registry.validate("ProjectProvisioningReceipt", result)
    db.execute(
        "INSERT INTO aep.project_provisioning_receipts VALUES (%s,%s,%s,%s)",
        (tenant, project, receipt_id, Jsonb(result)),
    )
    location = (
        f"/v1/tenants/{quote(tenant, safe='')}/projects/{quote(project, safe='')}"
        f"/provisioning/{quote(receipt_id, safe='')}"
    )
    return 202, result, location
