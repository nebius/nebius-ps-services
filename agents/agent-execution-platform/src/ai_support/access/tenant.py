"""Tenant-owned discovery and membership commands under the existing tenant guard."""

import hashlib
from urllib.parse import quote

from ai_support.access.journal import (
    tenant_access_change,
    tenant_assignment_change,
    tenant_catalog_change,
)
from ai_support.access.principals import member_candidates, reconcile_group, reconcile_users
from ai_support.domain import fail, identifier

MAX_REVISION = 9007199254740991


def validate_identity(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 512 or "\x00" in value:
        fail(422)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        fail(422)


def validate_assignment_command(value, *, revoke):
    if revoke:
        if (
            type(value["expected_revision"]) is not int
            or not 0 <= value["expected_revision"] < MAX_REVISION
        ):
            fail(422)
    else:
        validate_identity(value["group_id"])
        validate_identity(value["role_id"])
        if value["scope"]["application_project_id"] is not None:
            validate_identity(value["scope"]["application_project_id"])


def validate_group_command(value, *, rename):
    name = value["name"]
    if not 1 <= len(name) <= 512 or "\x00" in name:
        fail(422)
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        fail(422)
    if rename and (
        type(value["expected_revision"]) is not int
        or not 0 <= value["expected_revision"] < MAX_REVISION
    ):
        fail(422)


def validate_membership_command(value):
    # JSON Schema integers include integral floats; canonical receipt intent does not.
    if (
        type(value["expected_revision"]) is not int
        or not 0 <= value["expected_revision"] <= MAX_REVISION
    ):
        fail(422)


class TenantAccess:
    def __init__(self, db, domain, session):
        self.db, self.domain, self.session = db, domain, session
        self.tenant = session["tenant_id"]

    def require_access(self):
        if "tenant.access.manage" not in self.session["governance_permissions"]:
            fail(403)

    def groups(self, page):
        rows = self.db.execute(
            "SELECT sha256(convert_to(group_id,'UTF8')) AS page_key,group_id,name,revision "
            "FROM aep.groups WHERE tenant_id=%s AND application_project_id IS NULL "
            "AND sha256(convert_to(group_id,'UTF8'))>%s ORDER BY page_key LIMIT %s",
            (self.tenant, page.after, page.limit + 1),
        ).fetchall()
        return page.response(
            [
                (
                    key,
                    {
                        "tenant_id": self.tenant,
                        "group_id": group,
                        "name": name,
                        "revision": revision,
                        "owner_scope": {"kind": "tenant", "application_project_id": None},
                    },
                )
                for key, group, name, revision in rows
            ]
        )

    def candidates(self, query, limit):
        return member_candidates(self.db, self.tenant, query, limit)

    def roles(self, page):
        rows = []
        for role in self.domain.roles.values():
            if (
                role["scope"] not in {"tenant", "project"}
                or role["scope"] not in role["assignable_scopes"]
            ):
                continue
            key = hashlib.sha256(role["role_id"].encode()).digest()
            if key > page.after:
                rows.append(
                    (
                        key,
                        {
                            "tenant_id": None,
                            "role_id": role["role_id"],
                            "name": role["name"],
                            "kind": "builtin",
                            "scope": role["scope"],
                            "permissions": role["permissions"],
                            "revision": 1,
                        },
                    )
                )
        return page.response(sorted(rows, key=lambda row: row[0]))

    def assignment_record(self, row):
        assignment, group, role, project, revision = row
        return {
            "tenant_id": self.tenant,
            "assignment_id": assignment,
            "group_id": group,
            "role_id": role,
            "revision": revision,
            "scope": {
                "kind": "tenant" if project is None else "project",
                "application_project_id": project,
            },
        }

    def assignments(self, page):
        rows = self.db.execute(
            "SELECT sha256(convert_to(a.assignment_id,'UTF8')) AS page_key,"
            "a.assignment_id,a.group_id,a.role_id,a.application_project_id,a.revision "
            "FROM aep.role_assignments a JOIN aep.groups g USING (tenant_id,group_id) "
            "WHERE a.tenant_id=%s AND g.application_project_id IS NULL "
            "AND sha256(convert_to(a.assignment_id,'UTF8'))>%s ORDER BY page_key LIMIT %s",
            (self.tenant, page.after, page.limit + 1),
        ).fetchall()
        return page.response([(row[0], self.assignment_record(row[1:])) for row in rows])

    def assignment_location(self, assignment):
        return f"/v1/tenants/{quote(self.tenant, safe='')}/access/role-assignments/{quote(assignment, safe='')}"

    def create_assignment(self, value):
        group, role_id = value["group_id"], value["role_id"]
        self.owned_group(group)
        role = self.domain.roles.get(role_id)
        scope = value["scope"]
        project = scope["application_project_id"]
        if (
            role is None
            or role["scope"] != scope["kind"]
            or scope["kind"] not in role["assignable_scopes"]
        ):
            fail(403)
        if (
            project is not None
            and self.db.execute(
                "SELECT 1 FROM aep.access_projects WHERE tenant_id=%s AND application_project_id=%s",
                (self.tenant, project),
            ).fetchone()
            is None
        ):
            fail(404)
        if self.db.execute(
            "SELECT 1 FROM aep.role_assignments WHERE tenant_id=%s AND group_id=%s AND role_id=%s "
            "AND application_project_id IS NOT DISTINCT FROM %s",
            (self.tenant, group, role_id, project),
        ).fetchone():
            fail(409)
        assignment = identifier()
        self.db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
            (self.tenant, assignment, group, role_id, project),
        )
        reconcile_group(self.db, self.domain.roles, self.tenant, group)
        tenant_assignment_change(
            self.db,
            self.domain.registry,
            self.session,
            "create_tenant_role_assignment",
            assignment,
            group,
            role_id,
            project,
            1,
            role["permissions"],
        )
        return (
            200,
            self.assignment_record((assignment, group, role_id, project, 1)),
            self.assignment_location(assignment),
        )

    def revoke_assignment(self, value, assignment):
        # Resolve only on first execution: an exact authorized replay survives deletion.
        row = self.db.execute(
            "SELECT a.group_id,a.role_id,a.application_project_id,a.revision "
            "FROM aep.role_assignments a JOIN aep.groups g USING (tenant_id,group_id) "
            "WHERE a.tenant_id=%s AND a.assignment_id=%s AND g.application_project_id IS NULL",
            (self.tenant, assignment),
        ).fetchone()
        if row is None:
            fail(404)
        group, role_id, project, revision = row
        role = self.domain.roles.get(role_id)
        kind = "tenant" if project is None else "project"
        if role is None or role["scope"] != kind or kind not in role["assignable_scopes"]:
            fail(403)
        if revision != value["expected_revision"] or revision >= MAX_REVISION:
            fail(409)
        self.db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id=%s",
            (self.tenant, assignment),
        )
        reconcile_group(self.db, self.domain.roles, self.tenant, group)
        self.preserve_assignment_administrators(project)
        authorization = tenant_assignment_change(
            self.db,
            self.domain.registry,
            self.session,
            "revoke_tenant_role_assignment",
            assignment,
            group,
            role_id,
            project,
            revision + 1,
            role["permissions"],
        )
        return (
            200,
            {
                "resource_id": assignment,
                "revision": revision + 1,
                "authorization_revision": authorization,
            },
            self.assignment_location(assignment),
        )

    def preserve_assignment_administrators(self, project):
        usable = (
            "SELECT 1 FROM aep.principals p JOIN aep.identity_providers i USING (tenant_id,identity_provider_id) "
            "JOIN aep.group_memberships m ON m.tenant_id=p.tenant_id AND m.user_id=p.principal_id "
            "JOIN aep.groups g ON g.tenant_id=m.tenant_id AND g.group_id=m.group_id "
            "JOIN aep.role_assignments a ON a.tenant_id=g.tenant_id AND a.group_id=g.group_id "
            "WHERE p.tenant_id=%s AND p.access_state='active' AND i.state='active' "
        )
        if (
            self.db.execute(
                usable + "AND a.role_id='tenant-administrator' "
                "AND a.application_project_id IS NULL AND g.application_project_id IS NULL LIMIT 1",
                (self.tenant,),
            ).fetchone()
            is None
        ):
            fail(409)
        if (
            project is not None
            and self.db.execute(
                usable + "AND a.role_id='project-administrator' "
                "AND a.application_project_id=%s AND (g.application_project_id IS NULL "
                "OR g.application_project_id=a.application_project_id) LIMIT 1",
                (self.tenant, project),
            ).fetchone()
            is None
        ):
            fail(409)

    def location(self, group):
        return f"/v1/tenants/{quote(self.tenant, safe='')}/access/groups/{quote(group, safe='')}"

    def group_record(self, group, name, revision):
        return {
            "tenant_id": self.tenant,
            "group_id": group,
            "name": name,
            "owner_scope": {"kind": "tenant", "application_project_id": None},
            "revision": revision,
        }

    def create_group(self, value):
        group = identifier()
        self.db.execute(
            "INSERT INTO aep.groups VALUES (%s,%s,%s,NULL,1)",
            (self.tenant, group, value["name"]),
        )
        return self.finish_group("create_accessgroup", group, value["name"], 1)

    def update_group(self, value, group):
        revision = self.db.execute(
            "UPDATE aep.groups SET name=%s,revision=revision+1 "
            "WHERE tenant_id=%s AND group_id=%s AND application_project_id IS NULL "
            "AND revision=%s AND revision<%s RETURNING revision",
            (value["name"], self.tenant, group, value["expected_revision"], MAX_REVISION),
        ).fetchone()
        if revision is None:
            fail(409)
        return self.finish_group("update_accessgroup", group, value["name"], revision[0])

    def finish_group(self, operation, group, name, revision):
        tenant_catalog_change(
            self.db, self.domain.registry, self.session, operation, group, revision
        )
        return (
            200,
            self.group_record(group, name, revision),
            self.location(group),
        )

    def owned_group(self, group):
        if (
            self.db.execute(
                "SELECT 1 FROM aep.groups WHERE tenant_id=%s AND group_id=%s "
                "AND application_project_id IS NULL",
                (self.tenant, group),
            ).fetchone()
            is None
        ):
            fail(404)

    def members(self, page, group):
        self.owned_group(group)
        rows = self.db.execute(
            "SELECT sha256(convert_to(m.user_id,'UTF8')) AS page_key,m.user_id,m.revision,"
            "p.display_name FROM aep.group_memberships m JOIN aep.principals p "
            "ON p.tenant_id=m.tenant_id AND p.principal_id=m.user_id "
            "WHERE m.tenant_id=%s AND m.group_id=%s "
            "AND sha256(convert_to(m.user_id,'UTF8'))>%s ORDER BY page_key LIMIT %s",
            (self.tenant, group, page.after, page.limit + 1),
        ).fetchall()
        return page.response(
            [
                (
                    key,
                    {
                        "tenant_id": self.tenant,
                        "group_id": group,
                        "user_id": user,
                        "revision": revision,
                        "display_name": display_name,
                    },
                )
                for key, user, revision, display_name in rows
            ]
        )

    def preserve_administrators(self, group):
        # One guarded anti-join checks every explicit project without materializing a fanout.
        usable = (
            "SELECT 1 FROM aep.principals p "
            "JOIN aep.identity_providers i USING (tenant_id,identity_provider_id) "
            "JOIN aep.group_memberships m ON m.tenant_id=p.tenant_id AND m.user_id=p.principal_id "
            "JOIN aep.groups g ON g.tenant_id=m.tenant_id AND g.group_id=m.group_id "
            "JOIN aep.role_assignments a ON a.tenant_id=g.tenant_id AND a.group_id=g.group_id "
            "WHERE p.tenant_id=%s AND p.access_state='active' AND i.state='active' "
        )
        if (
            self.db.execute(
                usable
                + "AND a.role_id='tenant-administrator' AND a.application_project_id IS NULL "
                "AND g.application_project_id IS NULL LIMIT 1",
                (self.tenant,),
            ).fetchone()
            is None
        ):
            fail(409)
        missing = self.db.execute(
            "SELECT 1 FROM aep.role_assignments affected "
            "WHERE affected.tenant_id=%s AND affected.group_id=%s "
            "AND affected.application_project_id IS NOT NULL AND NOT EXISTS ("
            + usable
            + "AND a.role_id='project-administrator' "
            "AND a.application_project_id=affected.application_project_id "
            "AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id)) LIMIT 1",
            (self.tenant, group, self.tenant),
        ).fetchone()
        if missing is not None:
            fail(409)

    def permissions(self, group):
        roles = self.db.execute(
            "SELECT DISTINCT role_id,application_project_id IS NULL FROM aep.role_assignments "
            "WHERE tenant_id=%s AND group_id=%s AND role_id=ANY(%s::text[])",
            (self.tenant, group, list(self.domain.roles)),
        ).fetchall()
        return sorted(
            {
                permission
                for role_id, tenant_scope in roles
                if (role := self.domain.roles.get(role_id)) is not None
                and role["scope"] == ("tenant" if tenant_scope else "project")
                for permission in role["permissions"]
            }
        )

    def set_membership(self, value, group):
        self.owned_group(group)
        user = value["user_id"]
        if (
            value["member"]
            and self.db.execute(
                "SELECT 1 FROM aep.principals p JOIN aep.identity_providers i "
                "USING (tenant_id,identity_provider_id) WHERE p.tenant_id=%s AND p.principal_id=%s "
                "AND p.access_state IN ('active','awaiting_assignment') AND i.state='active'",
                (self.tenant, user),
            ).fetchone()
            is None
        ):
            fail(404)
        current = self.db.execute(
            "SELECT revision FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
            (self.tenant, group, user),
        ).fetchone()
        if (current[0] if current else 0) != value["expected_revision"]:
            fail(409)
        if current is None and not value["member"]:
            fail(404)
        previous = self.db.execute(
            "SELECT revision FROM aep.tenant_access_membership_revisions "
            "WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
            (self.tenant, group, user),
        ).fetchone()
        revision = max(current[0] if current else 0, previous[0] if previous else 0) + 1
        if revision > MAX_REVISION:
            fail(409)
        self.db.execute(
            "INSERT INTO aep.tenant_access_membership_revisions VALUES (%s,%s,%s,%s) "
            "ON CONFLICT (tenant_id,group_id,user_id) DO UPDATE SET revision=EXCLUDED.revision",
            (self.tenant, group, user, revision),
        )
        if value["member"]:
            self.db.execute(
                "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,%s) "
                "ON CONFLICT (tenant_id,group_id,user_id) DO UPDATE SET revision=EXCLUDED.revision",
                (self.tenant, group, user, revision),
            )
        else:
            self.db.execute(
                "DELETE FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
                (self.tenant, group, user),
            )
        reconcile_users(self.db, self.domain.roles, self.tenant, [user], fence_suspended=True)
        if not value["member"]:
            self.preserve_administrators(group)
        authorization = tenant_access_change(
            self.db,
            self.domain.registry,
            self.session,
            group,
            user,
            revision,
            self.permissions(group),
            removed=not value["member"],
        )
        return (
            200,
            {"resource_id": group, "revision": revision, "authorization_revision": authorization},
            self.location(group) + "/members",
        )
