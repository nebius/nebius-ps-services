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


def tenant_catalog_change(db, registry, session, operation, group, revision):
    """Catalog changes fence tenant discovery, never principal/project grants."""
    tenant = session["tenant_id"]
    authorization = db.execute(
        "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 "
        "WHERE tenant_id=%s RETURNING authorization_revision",
        (tenant,),
    ).fetchone()[0]
    event_id = token_hex(16)
    event = {
        "event_id": event_id,
        "tenant_id": tenant,
        "actor_id": session["principal_id"],
        "operation": operation,
        "outcome": "succeeded",
        "resource_id": group,
        "revision": revision,
        "occurred_at": datetime.now(UTC).isoformat(),
        "changed_permissions": [],
    }
    registry.validate("AccessAuditEvent", event)
    metadata = {
        "scope": {"kind": "tenant"},
        "group_id": group,
        "affected_user_id": None,
        "previous_tenant_authorization_revision": authorization - 1,
        "tenant_authorization_revision": authorization,
        "authority_scope": "tenant_catalog",
    }
    db.execute(
        "INSERT INTO aep.tenant_access_audit(tenant_id,event_id,group_id,user_id,record,metadata) "
        "VALUES (%s,%s,%s,NULL,%s,%s)",
        (tenant, event_id, group, Jsonb(event), Jsonb(metadata)),
    )
    db.execute(
        "INSERT INTO aep.tenant_access_outbox(tenant_id,event_id,group_id,user_id,record) "
        "VALUES (%s,%s,%s,NULL,%s)",
        (tenant, event_id, group, Jsonb({**event, **metadata})),
    )


def tenant_session_change(db, registry, session, user, revision):
    """One closed user event; grants and project revisions are unchanged."""
    tenant = session["tenant_id"]
    authorization = db.execute(
        "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 "
        "WHERE tenant_id=%s RETURNING authorization_revision",
        (tenant,),
    ).fetchone()[0]
    event_id = token_hex(16)
    event = {
        "event_id": event_id,
        "tenant_id": tenant,
        "actor_id": session["principal_id"],
        "operation": "revoke_access_user_sessions",
        "outcome": "succeeded",
        "resource_id": user,
        "revision": revision,
        "occurred_at": datetime.now(UTC).isoformat(),
        "changed_permissions": [],
    }
    registry.validate("AccessAuditEvent", event)
    metadata = {
        "scope": {"kind": "tenant"},
        "group_id": None,
        "affected_user_id": user,
        "authority_scope": "tenant_user_sessions",
        "previous_tenant_authorization_revision": authorization - 1,
        "tenant_authorization_revision": authorization,
        "previous_principal_authorization_revision": revision - 1,
        "principal_authorization_revision": revision,
    }
    db.execute(
        "INSERT INTO aep.tenant_access_audit(tenant_id,event_id,group_id,user_id,record,metadata) "
        "VALUES (%s,%s,NULL,%s,%s,%s)",
        (tenant, event_id, user, Jsonb(event), Jsonb(metadata)),
    )
    delivery = Jsonb({**event, **metadata})
    db.execute(
        "INSERT INTO aep.tenant_access_outbox(tenant_id,event_id,group_id,user_id,record) "
        "VALUES (%s,%s,NULL,%s,%s)",
        (tenant, event_id, user, delivery),
    )
    db.execute(
        "INSERT INTO aep.tenant_access_denials(tenant_id,event_id,group_id,user_id,record) "
        "VALUES (%s,%s,NULL,%s,%s)",
        (tenant, event_id, user, delivery),
    )
    return authorization


def tenant_assignment_change(
    db, registry, session, operation, assignment, group, role, project, revision, permissions
):
    """One assignment-wide event binds its original scope, including after deletion."""
    tenant = session["tenant_id"]
    authorization = db.execute(
        "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 "
        "WHERE tenant_id=%s RETURNING authorization_revision",
        (tenant,),
    ).fetchone()[0]
    project_revision = None
    if project is not None:
        project_revision = db.execute(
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
        "resource_id": assignment,
        "revision": revision,
        "occurred_at": datetime.now(UTC).isoformat(),
        "changed_permissions": sorted(set(permissions)),
    }
    registry.validate("AccessAuditEvent", event)
    metadata = {
        "scope": {"kind": "tenant"},
        "group_id": group,
        "affected_user_id": None,
        "previous_tenant_authorization_revision": authorization - 1,
        "tenant_authorization_revision": authorization,
        "authority_scope": "tenant_role_assignment",
        "assignment_id": assignment,
        "role_id": role,
        "assignment_scope": {
            "kind": "tenant" if project is None else "project",
            "application_project_id": project,
        },
        "previous_project_authorization_revision": None
        if project_revision is None
        else project_revision - 1,
        "project_authorization_revision": project_revision,
    }
    db.execute(
        "INSERT INTO aep.tenant_access_audit(tenant_id,event_id,group_id,user_id,record,metadata) "
        "VALUES (%s,%s,%s,NULL,%s,%s)",
        (tenant, event_id, group, Jsonb(event), Jsonb(metadata)),
    )
    delivery = Jsonb({**event, **metadata})
    db.execute(
        "INSERT INTO aep.tenant_access_outbox(tenant_id,event_id,group_id,user_id,record) "
        "VALUES (%s,%s,%s,NULL,%s)",
        (tenant, event_id, group, delivery),
    )
    if operation == "revoke_tenant_role_assignment":
        db.execute(
            "INSERT INTO aep.tenant_access_denials(tenant_id,event_id,group_id,user_id,record) "
            "VALUES (%s,%s,%s,NULL,%s)",
            (tenant, event_id, group, delivery),
        )
    return authorization


def tenant_access_change(db, registry, session, group, user, revision, permissions, *, removed):
    """One bounded tenant event fences all projections of the affected principal."""
    tenant = session["tenant_id"]
    authorization = db.execute(
        "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 "
        "WHERE tenant_id=%s RETURNING authorization_revision",
        (tenant,),
    ).fetchone()[0]
    db.execute(
        "UPDATE aep.access_projects p SET record=jsonb_set(record,'{authorization_revision}',"
        "to_jsonb((record->>'authorization_revision')::bigint+1)) "
        "WHERE p.tenant_id=%s AND EXISTS (SELECT 1 FROM aep.role_assignments a "
        "WHERE a.tenant_id=p.tenant_id AND a.application_project_id=p.application_project_id "
        "AND a.group_id=%s)",
        (tenant, group),
    )
    event_id = token_hex(16)
    event = {
        "event_id": event_id,
        "tenant_id": tenant,
        "actor_id": session["principal_id"],
        "operation": "set_access_membership",
        "outcome": "succeeded",
        "resource_id": group,
        "revision": revision,
        "occurred_at": datetime.now(UTC).isoformat(),
        "changed_permissions": permissions,
    }
    registry.validate("AccessAuditEvent", event)
    metadata = {
        "scope": {"kind": "tenant"},
        "group_id": group,
        "affected_user_id": user,
        "previous_tenant_authorization_revision": authorization - 1,
        "tenant_authorization_revision": authorization,
        "authority_scope": "tenant_and_project_projections",
    }
    db.execute(
        "INSERT INTO aep.tenant_access_audit(tenant_id,event_id,group_id,user_id,record,metadata) "
        "VALUES (%s,%s,%s,%s,%s,%s)",
        (tenant, event_id, group, user, Jsonb(event), Jsonb(metadata)),
    )
    delivery = Jsonb({**event, **metadata})
    db.execute(
        "INSERT INTO aep.tenant_access_outbox(tenant_id,event_id,group_id,user_id,record) "
        "VALUES (%s,%s,%s,%s,%s)",
        (tenant, event_id, group, user, delivery),
    )
    if removed:
        db.execute(
            "INSERT INTO aep.tenant_access_denials(tenant_id,event_id,group_id,user_id,record) "
            "VALUES (%s,%s,%s,%s,%s)",
            (tenant, event_id, group, user, delivery),
        )
    return authorization


def tenant_role_change(db, registry, session, operation, record, previous, changed, removed):
    """One role-definition event; assignment propagation shares this transaction."""
    tenant = session["tenant_id"]
    authorization = db.execute(
        "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 "
        "WHERE tenant_id=%s RETURNING authorization_revision",
        (tenant,),
    ).fetchone()[0]
    event = {
        "event_id": token_hex(16),
        "tenant_id": tenant,
        "actor_id": session["principal_id"],
        "operation": operation,
        "outcome": "succeeded",
        "resource_id": record["role_id"],
        "revision": record["revision"],
        "occurred_at": datetime.now(UTC).isoformat(),
        "changed_permissions": changed,
    }
    registry.validate("AccessAuditEvent", event)
    metadata = {
        "scope": {"kind": "tenant"},
        "group_id": None,
        "affected_user_id": None,
        "authority_scope": "tenant_role_definition",
        "role_id": record["role_id"],
        "role_scope": record["scope"],
        "previous_role_scope": previous["scope"] if previous else None,
        "previous_role_revision": previous["revision"] if previous else 0,
        "removed_permissions": removed,
        "previous_tenant_authorization_revision": authorization - 1,
        "tenant_authorization_revision": authorization,
    }
    db.execute(
        "INSERT INTO aep.tenant_access_audit(tenant_id,event_id,group_id,user_id,record,metadata) "
        "VALUES(%s,%s,NULL,NULL,%s,%s)",
        (tenant, event["event_id"], Jsonb(event), Jsonb(metadata)),
    )
    delivery = Jsonb({**event, **metadata})
    db.execute(
        "INSERT INTO aep.tenant_access_outbox(tenant_id,event_id,group_id,user_id,record) "
        "VALUES(%s,%s,NULL,NULL,%s)",
        (tenant, event["event_id"], delivery),
    )
    if removed:
        db.execute(
            "INSERT INTO aep.tenant_access_denials(tenant_id,event_id,group_id,user_id,record) "
            "VALUES(%s,%s,NULL,NULL,%s)",
            (tenant, event["event_id"], delivery),
        )
    return authorization
