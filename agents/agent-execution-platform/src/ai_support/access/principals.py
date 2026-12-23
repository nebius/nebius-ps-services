"""Bounded candidate reads and reconciliation; membership never unsuspends users."""


def resolve_permissions(roles, grants, *, active):
    """Resolve current assignment policy without granting identity state."""
    governance, projects = set(), {}
    if not active:
        return governance, projects
    for role_id, scope in grants:
        role = roles.get(role_id)
        if role is None or not role["permissions"]:
            continue
        if role["scope"] == "tenant" and scope is None:
            governance.update(role["permissions"])
        elif role["scope"] == "project" and scope is not None:
            projects.setdefault(scope, set()).update(role["permissions"])
    return governance, projects


def member_candidates(db, tenant, query, limit):
    # Literal substring matching cannot turn a wildcard into a directory dump.
    rows = db.execute(
        "SELECT p.principal_id,p.display_name FROM aep.principals p "
        "JOIN aep.identity_providers i USING (tenant_id,identity_provider_id) "
        "WHERE p.tenant_id=%s AND p.access_state IN ('active','awaiting_assignment') "
        "AND i.state='active' AND strpos(lower(p.display_name),lower(%s))>0 "
        "ORDER BY p.display_name,p.principal_id LIMIT %s",
        (tenant, query, limit),
    ).fetchall()
    return {"items": [{"user_id": user, "display_name": name} for user, name in rows]}


def reconcile_users(db, domain, tenant, users, *, fence_suspended=False):
    _reconcile(db, domain, tenant, "p.principal_id=ANY(%s::text[])", users, fence_suspended)


def reconcile_group(db, domain, tenant, group):
    """The tenant guard pins this membership set without an application-side array."""
    _reconcile(
        db,
        domain,
        tenant,
        "EXISTS (SELECT 1 FROM aep.group_memberships affected "
        "WHERE affected.tenant_id=p.tenant_id AND affected.user_id=p.principal_id "
        "AND affected.group_id=%s)",
        group,
        True,
    )


def reconcile_role(db, domain, tenant, role):
    _reconcile(
        db,
        domain,
        tenant,
        "EXISTS (SELECT 1 FROM aep.group_memberships affected "
        "JOIN aep.role_assignments a USING (tenant_id,group_id) "
        "WHERE affected.tenant_id=p.tenant_id AND affected.user_id=p.principal_id "
        "AND a.role_id=%s)",
        role,
        True,
    )


def _reconcile(db, domain, tenant, predicate, selected, fence_suspended):
    # Pending users become active only with a valid explicit assignment.
    # Suspended users are never re-enabled by membership administration.
    assigned = db.execute(
        "SELECT DISTINCT a.role_id FROM aep.principals p "
        "JOIN aep.group_memberships m ON m.tenant_id=p.tenant_id AND m.user_id=p.principal_id "
        "JOIN aep.role_assignments a ON a.tenant_id=m.tenant_id AND a.group_id=m.group_id "
        "WHERE p.tenant_id=%s AND " + predicate,
        (tenant, selected),
    ).fetchall()
    roles = domain.current_roles(db, tenant, [role for (role,) in assigned])
    tenant_roles = [
        r["role_id"] for r in roles.values() if r["scope"] == "tenant" and r["permissions"]
    ]
    project_roles = [
        r["role_id"] for r in roles.values() if r["scope"] == "project" and r["permissions"]
    ]
    db.execute(
        "UPDATE aep.principals p SET authorization_revision=authorization_revision+1, "
        "access_state=CASE WHEN p.access_state NOT IN ('active','awaiting_assignment') "
        "THEN p.access_state WHEN EXISTS ("
        "SELECT 1 FROM aep.group_memberships m JOIN aep.groups g USING (tenant_id,group_id) "
        "JOIN aep.role_assignments a USING (tenant_id,group_id) "
        "WHERE m.tenant_id=p.tenant_id AND m.user_id=p.principal_id "
        "AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id) "
        "AND ((a.application_project_id IS NULL AND a.role_id=ANY(%s::text[])) "
        "OR (a.application_project_id IS NOT NULL AND a.role_id=ANY(%s::text[])))) "
        "THEN 'active' ELSE 'awaiting_assignment' END "
        "WHERE p.tenant_id=%s AND " + predicate + " "
        "AND (%s OR p.access_state IN ('active','awaiting_assignment'))",
        (tenant_roles, project_roles, tenant, selected, fence_suspended),
    )
