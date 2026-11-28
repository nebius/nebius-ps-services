"""Atomic authorization fences and append-only tenant-governance journals."""

from datetime import UTC, datetime
from secrets import token_hex

from psycopg.types.json import Jsonb


def access_change(
    db,
    registry,
    session,
    project,
    operation,
    resource,
    revision,
    permissions=(),
    *,
    removed=False,
    bootstrap=False,
    users=(),
):
    tenant = session["tenant_id"]
    tenant_revision = db.execute(
        "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 "
        "WHERE tenant_id=%s RETURNING authorization_revision",
        (tenant,),
    ).fetchone()[0]
    if bootstrap:
        authorization = db.execute(
            "SELECT (record->>'authorization_revision')::bigint FROM aep.access_projects "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (tenant, project),
        ).fetchone()[0]
    else:
        authorization = db.execute(
            "UPDATE aep.access_projects SET record=jsonb_set(record,'{authorization_revision}',"
            "to_jsonb((record->>'authorization_revision')::bigint+1)) "
            "WHERE tenant_id=%s AND application_project_id=%s "
            "RETURNING (record->>'authorization_revision')::bigint",
            (tenant, project),
        ).fetchone()[0]
    event_id = token_hex(16)
    event = {
        "event_id": event_id,
        "tenant_id": tenant,
        "actor_id": session["principal_id"],
        "operation": operation,
        "outcome": "succeeded",
        "resource_id": resource,
        "revision": revision,
        "occurred_at": datetime.now(UTC).isoformat(),
        "changed_permissions": sorted(set(permissions)),
    }
    registry.validate("AccessAuditEvent", event)
    # Keep the public audit event exact. Scope and before/after fences are
    # separate metadata; the outbox and denial history bind the same event.
    metadata = {
        "application_project_id": project,
        "previous_authorization_revision": 0 if bootstrap else authorization - 1,
        "authorization_revision": authorization,
        "previous_tenant_authorization_revision": tenant_revision - 1,
        "tenant_authorization_revision": tenant_revision,
        "affected_user_ids": sorted(set(users)),
    }
    delivery = {**event, **metadata}
    db.execute(
        "INSERT INTO aep.access_audit(tenant_id,application_project_id,event_id,record,metadata) "
        "VALUES (%s,%s,%s,%s,%s)",
        (tenant, project, event_id, Jsonb(event), Jsonb(metadata)),
    )
    db.execute(
        "INSERT INTO aep.access_outbox(tenant_id,application_project_id,event_id,record) VALUES (%s,%s,%s,%s)",
        (tenant, project, event_id, Jsonb(delivery)),
    )
    if removed:
        db.execute(
            "INSERT INTO aep.access_denials(tenant_id,application_project_id,event_id,record) VALUES (%s,%s,%s,%s)",
            (tenant, project, event_id, Jsonb(delivery)),
        )
    return authorization
