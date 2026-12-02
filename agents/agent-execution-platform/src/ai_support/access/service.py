"""Project access changes share one tenant guard and one domain transaction."""

from __future__ import annotations

import hashlib

from ai_support.domain import fail, identifier


class ProjectAccess:
    def __init__(self, db, domain, session, project):
        self.db = db
        self.domain = domain
        self.session = session
        self.tenant = session["tenant_id"]
        self.project = project

    def require_access(self):
        if "project.access.manage" not in self.session["project_permissions"]["permissions"]:
            fail(403)

    def owned_group(self, group):
        row = self.db.execute(
            "SELECT group_id,name,revision FROM aep.groups "
            "WHERE tenant_id=%s AND application_project_id=%s AND group_id=%s",
            (self.tenant, self.project, group),
        ).fetchone()
        if row is None:
            fail(404)
        return row

    def group_record(self, row):
        return {
            "tenant_id": self.tenant,
            "group_id": row[0],
            "name": row[1],
            "revision": row[2],
            "owner_scope": {"kind": "project", "application_project_id": self.project},
        }

    def assignment_record(self, row):
        return {
            "tenant_id": self.tenant,
            "assignment_id": row[0],
            "group_id": row[1],
            "role_id": row[2],
            "revision": row[3],
            "scope": {"kind": "project", "application_project_id": self.project},
        }

    def groups(self, page):
        rows = self.db.execute(
            "SELECT sha256(convert_to(group_id,'UTF8')) AS page_key,group_id,name,revision "
            "FROM aep.groups WHERE tenant_id=%s AND application_project_id=%s "
            "AND sha256(convert_to(group_id,'UTF8'))>%s ORDER BY page_key LIMIT %s",
            (self.tenant, self.project, page.after, page.limit + 1),
        ).fetchall()
        return page.response([(row[0], self.group_record(row[1:])) for row in rows])

    def members(self, page, group):
        self.owned_group(group)
        rows = self.db.execute(
            "SELECT sha256(convert_to(user_id,'UTF8')) AS page_key,user_id,revision "
            "FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s "
            "AND sha256(convert_to(user_id,'UTF8'))>%s ORDER BY page_key LIMIT %s",
            (self.tenant, group, page.after, page.limit + 1),
        ).fetchall()
        return page.response(
            [
                (
                    row[0],
                    {
                        "tenant_id": self.tenant,
                        "group_id": group,
                        "user_id": row[1],
                        "revision": row[2],
                    },
                )
                for row in rows
            ]
        )

    def assignments(self, page):
        rows = self.db.execute(
            "SELECT sha256(convert_to(a.assignment_id,'UTF8')) AS page_key,"
            "a.assignment_id,a.group_id,a.role_id,a.revision "
            "FROM aep.role_assignments a JOIN aep.groups g USING (tenant_id,group_id) "
            "WHERE a.tenant_id=%s AND a.application_project_id=%s AND g.application_project_id=%s "
            "AND sha256(convert_to(a.assignment_id,'UTF8'))>%s ORDER BY page_key LIMIT %s",
            (self.tenant, self.project, self.project, page.after, page.limit + 1),
        ).fetchall()
        return page.response([(row[0], self.assignment_record(row[1:])) for row in rows])

    def roles(self, page):
        rows = []
        for role in self.domain.roles.values():
            if role["scope"] != "project" or "project" not in role["assignable_scopes"]:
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
                            "scope": "project",
                            "permissions": role["permissions"],
                            "revision": 1,
                        },
                    )
                )
        return page.response(sorted(rows, key=lambda row: row[0]))

    def candidates(self, query, limit):
        # Literal substring matching cannot turn a wildcard into a directory dump.
        rows = self.db.execute(
            "SELECT p.principal_id,p.display_name FROM aep.principals p "
            "JOIN aep.identity_providers i USING (tenant_id,identity_provider_id) "
            "WHERE p.tenant_id=%s AND p.access_state IN ('active','awaiting_assignment') "
            "AND i.state='active' AND strpos(lower(p.display_name),lower(%s))>0 "
            "ORDER BY p.display_name,p.principal_id LIMIT %s",
            (self.tenant, query, limit),
        ).fetchall()
        return {"items": [{"user_id": user, "display_name": name} for user, name in rows]}

    def group_permissions(self, group):
        roles = self.db.execute(
            "SELECT role_id FROM aep.role_assignments "
            "WHERE tenant_id=%s AND application_project_id=%s AND group_id=%s",
            (self.tenant, self.project, group),
        ).fetchall()
        return sorted(
            {
                permission
                for (role,) in roles
                for permission in self.domain.roles.get(role, {}).get("permissions", [])
            }
        )

    def group_users(self, group):
        return [
            row[0]
            for row in self.db.execute(
                "SELECT user_id FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s",
                (self.tenant, group),
            ).fetchall()
        ]

    def reconcile_users(self, users):
        # Pending users become active only with a valid explicit assignment.
        # Suspended users are never re-enabled by membership administration.
        tenant_roles = [r["role_id"] for r in self.domain.roles.values() if r["scope"] == "tenant"]
        project_roles = [
            r["role_id"] for r in self.domain.roles.values() if r["scope"] == "project"
        ]
        self.db.execute(
            "UPDATE aep.principals p SET authorization_revision=authorization_revision+1, "
            "access_state=CASE WHEN EXISTS ("
            "SELECT 1 FROM aep.group_memberships m JOIN aep.groups g USING (tenant_id,group_id) "
            "JOIN aep.role_assignments a USING (tenant_id,group_id) "
            "WHERE m.tenant_id=p.tenant_id AND m.user_id=p.principal_id "
            "AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id) "
            "AND ((a.application_project_id IS NULL AND a.role_id=ANY(%s::text[])) "
            "OR (a.application_project_id IS NOT NULL AND a.role_id=ANY(%s::text[])))) "
            "THEN 'active' ELSE 'awaiting_assignment' END "
            "WHERE p.tenant_id=%s AND p.principal_id=ANY(%s::text[]) "
            "AND p.access_state IN ('active','awaiting_assignment')",
            (tenant_roles, project_roles, self.tenant, users),
        )

    def preserve_administrator(self):
        # Called after the proposed removal, before the enclosing transaction
        # commits. Failure rolls back the entire proposal, including fences.
        row = self.db.execute(
            "SELECT 1 FROM aep.principals p "
            "JOIN aep.identity_providers i USING (tenant_id,identity_provider_id) "
            "JOIN aep.group_memberships m ON m.tenant_id=p.tenant_id AND m.user_id=p.principal_id "
            "JOIN aep.groups g ON g.tenant_id=m.tenant_id AND g.group_id=m.group_id "
            "JOIN aep.role_assignments a ON a.tenant_id=g.tenant_id AND a.group_id=g.group_id "
            "WHERE p.tenant_id=%s AND p.access_state='active' AND i.state='active' "
            "AND a.role_id='project-administrator' AND a.application_project_id=%s "
            "AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id) LIMIT 1",
            (self.tenant, self.project),
        ).fetchone()
        if row is None:
            fail(409)

    def finish(self, operation, resource, revision, permissions=(), *, removed=False, users=()):
        authorization = self.domain.access_change(
            self.db,
            self.session,
            self.project,
            operation,
            resource,
            revision,
            permissions,
            removed=removed,
            users=users,
        )
        return {
            "resource_id": resource,
            "revision": revision,
            "authorization_revision": authorization,
        }

    def location(self, collection, resource):
        return f"/v1/tenants/{self.tenant}/projects/{self.project}/access/{collection}/{resource}"

    def create_group(self, body, _resource=None):
        group = identifier()
        self.db.execute(
            "INSERT INTO aep.groups VALUES (%s,%s,%s,%s,1)",
            (self.tenant, group, body["name"], self.project),
        )
        self.finish("project_create_accessgroup", group, 1)
        return 200, self.group_record((group, body["name"], 1)), self.location("groups", group)

    def update_group(self, body, group):
        row = self.owned_group(group)
        if row[2] != body["expected_revision"]:
            fail(409)
        revision = row[2] + 1
        self.db.execute(
            "UPDATE aep.groups SET name=%s,revision=%s WHERE tenant_id=%s AND group_id=%s",
            (body["name"], revision, self.tenant, group),
        )
        self.finish("project_update_accessgroup", group, revision)
        return (
            200,
            self.group_record((group, body["name"], revision)),
            self.location("groups", group),
        )

    def delete_group(self, body, group):
        row = self.owned_group(group)
        if row[2] != body["expected_revision"]:
            fail(409)
        users, permissions = self.group_users(group), self.group_permissions(group)
        self.db.execute(
            "DELETE FROM aep.access_membership_revisions WHERE tenant_id=%s AND group_id=%s",
            (self.tenant, group),
        )
        self.db.execute(
            "DELETE FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s",
            (self.tenant, group),
        )
        self.db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND group_id=%s",
            (self.tenant, group),
        )
        self.db.execute(
            "DELETE FROM aep.groups WHERE tenant_id=%s AND group_id=%s", (self.tenant, group)
        )
        self.reconcile_users(users)
        self.preserve_administrator()
        result = self.finish(
            "project_delete_accessgroup", group, row[2] + 1, permissions, removed=True, users=users
        )
        return 200, result, self.location("groups", group)

    def set_membership(self, body, group):
        self.owned_group(group)
        user = body["user_id"]
        eligible = self.db.execute(
            "SELECT p.principal_id FROM aep.principals p "
            "JOIN aep.identity_providers i USING (tenant_id,identity_provider_id) "
            "WHERE p.tenant_id=%s AND p.principal_id=%s "
            "AND p.access_state IN ('active','awaiting_assignment') AND i.state='active'",
            (self.tenant, user),
        ).fetchone()
        if body["member"] and eligible is None:
            fail(404)
        current = self.db.execute(
            "SELECT revision FROM aep.group_memberships WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
            (self.tenant, group, user),
        ).fetchone()
        if (current[0] if current else 0) != body["expected_revision"]:
            fail(409)
        if current is None and not body["member"]:
            fail(404)
        # Retain a tombstone fence so remove/re-add never reuses a revision.
        previous = self.db.execute(
            "SELECT revision FROM aep.access_membership_revisions WHERE tenant_id=%s AND group_id=%s AND user_id=%s",
            (self.tenant, group, user),
        ).fetchone()
        revision = max(current[0] if current else 0, previous[0] if previous else 0) + 1
        self.db.execute(
            "INSERT INTO aep.access_membership_revisions VALUES (%s,%s,%s,%s,%s) "
            "ON CONFLICT (tenant_id,group_id,user_id) DO UPDATE SET revision=EXCLUDED.revision",
            (self.tenant, self.project, group, user, revision),
        )
        if body["member"]:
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
        self.reconcile_users([user])
        if not body["member"]:
            self.preserve_administrator()
        result = self.finish(
            "project_set_access_membership",
            group,
            revision,
            self.group_permissions(group),
            removed=not body["member"],
            users=[user],
        )
        return 200, result, self.location("groups", group) + "/members"

    def create_assignment(self, body, _resource=None):
        group = body["group_id"]
        self.owned_group(group)
        role = self.domain.roles.get(body["role_id"])
        if (
            body["scope"] != {"kind": "project", "application_project_id": self.project}
            or role is None
            or role["scope"] != "project"
            or "project" not in role["assignable_scopes"]
        ):
            fail(403)
        if self.db.execute(
            "SELECT 1 FROM aep.role_assignments WHERE tenant_id=%s AND group_id=%s AND role_id=%s AND application_project_id=%s",
            (self.tenant, group, body["role_id"], self.project),
        ).fetchone():
            fail(409)
        assignment = identifier()
        self.db.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
            (self.tenant, assignment, group, body["role_id"], self.project),
        )
        users = self.group_users(group)
        self.reconcile_users(users)
        self.finish(
            "create_project_role_assignment", assignment, 1, role["permissions"], users=users
        )
        return (
            200,
            self.assignment_record((assignment, group, body["role_id"], 1)),
            self.location("role-assignments", assignment),
        )

    def revoke_assignment(self, body, assignment):
        row = self.db.execute(
            "SELECT a.group_id,a.role_id,a.revision FROM aep.role_assignments a "
            "JOIN aep.groups g USING (tenant_id,group_id) "
            "WHERE a.tenant_id=%s AND a.application_project_id=%s AND g.application_project_id=%s AND a.assignment_id=%s",
            (self.tenant, self.project, self.project, assignment),
        ).fetchone()
        if row is None:
            fail(404)
        if row[2] != body["expected_revision"]:
            fail(409)
        self.db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id=%s",
            (self.tenant, assignment),
        )
        users = self.group_users(row[0])
        self.reconcile_users(users)
        self.preserve_administrator()
        result = self.finish(
            "revoke_project_role_assignment",
            assignment,
            row[2] + 1,
            self.domain.roles[row[1]]["permissions"],
            removed=True,
            users=users,
        )
        return 200, result, self.location("role-assignments", assignment)
