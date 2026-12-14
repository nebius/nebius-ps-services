"""Tenant custom-role commands within the current authorization transaction."""

import hashlib
from urllib.parse import quote

from psycopg.types.json import Jsonb

from ai_support.access.journal import tenant_role_change
from ai_support.access.principals import reconcile_role
from ai_support.access.roles import MAX_REVISION, validate_custom
from ai_support.access.tenant import validate_assignment_command, validate_identity
from ai_support.domain import fail, identifier


class CustomRoles:
    def __init__(self, db, domain, session):
        self.db, self.domain, self.session = db, domain, session
        self.tenant = session["tenant_id"]

    def validate(self, value, role, operation):
        if role is not None:
            validate_identity(role)
            if role in self.domain.roles:
                fail(403)
            # Tombstones retain ownership for exact historical receipt replay.
            if (
                self.db.execute(
                    "SELECT 1 FROM aep.custom_access_roles WHERE tenant_id=%s AND role_id=%s",
                    (self.tenant, role),
                ).fetchone()
                is None
            ):
                fail(404)
            validate_assignment_command(value, revoke=True)
        if operation != "delete_accessrole":
            validate_identity(value["name"])
            record = self.record(value, role or "new-role", 1)
            try:
                validate_custom(self.domain.registry, self.domain.roles, self.tenant, record)
            except ValueError:
                fail(422)

    def record(self, value, role, revision):
        return {
            "tenant_id": self.tenant,
            "role_id": role,
            "kind": "custom",
            "name": value["name"],
            "scope": value["scope"],
            "permissions": value["permissions"],
            "revision": revision,
        }

    def change(self, value, role, operation):
        previous = None
        if role is not None:
            previous = self.domain.current_roles(self.db, self.tenant, [role]).get(role)
            if previous is None:
                fail(404)
            if (
                previous["revision"] != value["expected_revision"]
                or previous["revision"] >= MAX_REVISION
            ):
                fail(409)
            if (
                operation == "delete_accessrole" or value["scope"] != previous["scope"]
            ) and self.db.execute(
                "SELECT 1 FROM aep.role_assignments WHERE tenant_id=%s AND role_id=%s LIMIT 1",
                (self.tenant, role),
            ).fetchone():
                fail(409)
        else:
            role = "role-" + identifier()
        revision = 1 if previous is None else previous["revision"] + 1
        deleted = operation == "delete_accessrole"
        record = self.record(previous if deleted else value, role, revision)
        validate_custom(self.domain.registry, self.domain.roles, self.tenant, record)
        if previous is None:
            self.db.execute(
                "INSERT INTO aep.custom_access_roles(tenant_id,role_id,scope,revision,deleted,record,page_key) "
                "VALUES(%s,%s,%s,%s,false,%s,%s)",
                (
                    self.tenant,
                    role,
                    record["scope"],
                    revision,
                    Jsonb(record),
                    hashlib.sha256(role.encode()).digest(),
                ),
            )
        else:
            self.db.execute(
                "UPDATE aep.custom_access_roles SET scope=%s,revision=%s,deleted=%s,record=%s "
                "WHERE tenant_id=%s AND role_id=%s",
                (record["scope"], revision, deleted, Jsonb(record), self.tenant, role),
            )
            reconcile_role(self.db, self.domain, self.tenant, role)
            # EXISTS updates each affected project exactly once, preserving lifecycle state.
            self.db.execute(
                "UPDATE aep.access_projects p SET record=jsonb_set(record,'{authorization_revision}',"
                "to_jsonb((record->>'authorization_revision')::bigint+1)) "
                "WHERE p.tenant_id=%s AND EXISTS (SELECT 1 FROM aep.role_assignments a "
                "WHERE a.tenant_id=p.tenant_id AND a.application_project_id=p.application_project_id "
                "AND a.role_id=%s)",
                (self.tenant, role),
            )
        before = set(previous["permissions"]) if previous else set()
        after = set() if deleted else set(record["permissions"])
        authorization = tenant_role_change(
            self.db,
            self.domain.registry,
            self.session,
            operation,
            record,
            previous,
            sorted(before ^ after),
            sorted(before - after),
        )
        location = f"/v1/tenants/{quote(self.tenant, safe='')}/access/roles/{quote(role, safe='')}"
        result = (
            {"resource_id": role, "revision": revision, "authorization_revision": authorization}
            if deleted
            else record
        )
        self.domain.registry.validate("AccessMutationReceipt" if deleted else "AccessRole", result)
        return 200, result, location
