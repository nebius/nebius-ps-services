"""Current authorization and atomic pending admissions; no workflow activation."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from psycopg import sql
from psycopg.types.json import Jsonb

from ai_support.access.journal import access_change
from ai_support.contracts import DATA, canonical_json
from ai_support.db.transaction import tenant_transaction
from ai_support.login_freshness import CurrentSession
from ai_support.security import digest, unseal

COOKIE = "__Host-aep-session"


def identifier():
    return secrets.token_hex(16)


def fail(status):
    raise HTTPException(status_code=status)


class Domain:
    def __init__(self, pool, registry, secret, identity, recovery):
        self.pool = pool
        self.registry = registry
        self.secret = secret
        self.identity = identity
        self.recovery = recovery
        self.roles = {
            r["role_id"]: r
            for r in json.loads((DATA / "human-access.json").read_text())["builtin_roles"]
        }

    def csrf(self, token):
        return hmac.new(self.secret, ("csrf:" + token).encode(), hashlib.sha256).hexdigest()

    def current_session(self, db, tenant, session_id, *, lock=False):
        """Resolve private session authority in the caller's tenant transaction.

        The caller locks the tenant guard first. Final reauthentication also
        locks the predecessor so logout and competing rotations serialize.
        Missing creation metadata never acquires authority from current rows.
        """
        row = db.execute(
            "SELECT s.principal_id,s.identity_provider_id,s.provider_revision,"
            "p.authorization_revision,p.issuer,p.subject,s.expires_at,s.authentication_metadata "
            "FROM aep.sessions s JOIN aep.principals p USING (tenant_id,principal_id) "
            "JOIN aep.identity_providers i ON i.tenant_id=s.tenant_id "
            "AND i.identity_provider_id=s.identity_provider_id "
            "WHERE s.tenant_id=%s AND s.session_hash=%s AND NOT s.revoked "
            "AND s.expires_at>now() AND i.state='active' AND i.revision=s.provider_revision "
            "AND p.identity_provider_id=s.identity_provider_id "
            "AND p.issuer=i.connection->>'issuer' "
            "AND p.access_state IN ('active','awaiting_assignment')"
            + (" FOR UPDATE OF s FOR SHARE OF p,i" if lock else ""),
            (tenant, session_id),
        ).fetchone()
        if row is None:
            fail(401)
        person, provider, revision, authorization, issuer, subject, expires, metadata = row
        if (
            not isinstance(metadata, dict)
            or set(metadata)
            != {"authorization_revision", "recovery_generation", "sensitive_authentication_proof"}
            or type(metadata["authorization_revision"]) is not int
            or metadata["authorization_revision"] != authorization
            or metadata["recovery_generation"] != self.recovery.recovery_generation
        ):
            fail(401)
        return CurrentSession(
            tenant,
            person,
            session_id,
            provider,
            revision,
            authorization,
            metadata["recovery_generation"],
            issuer,
            subject,
            expires,
        )

    @contextmanager
    def session(
        self,
        request,
        project=None,
        tenant=None,
        *,
        resource=None,
        authorization_write=False,
        content=False,
    ):
        token = request.cookies.get(COOKIE, "")
        try:
            envelope = unseal(self.secret, "session", token)
            own_tenant = envelope["tenant_id"]
            if not isinstance(own_tenant, str):
                fail(401)
        except (ValueError, KeyError, TypeError):
            fail(401)
        if tenant is not None and tenant != own_tenant:
            fail(404)
        with (
            self.pool.connection() as connection,
            tenant_transaction(
                connection,
                tenant_id=own_tenant,
                principal_id="session-resolution",
                application_project_id=project,
            ),
        ):
            # Acquire the strongest guard first, then resolve current grants
            # in a fresh statement after any wait. Avoid shared-lock upgrades.
            guard = "FOR UPDATE" if authorization_write else "FOR SHARE"
            connection.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s " + guard,
                (own_tenant,),
            ).fetchone()
            self.current_session(connection, own_tenant, digest(token))
            row = connection.execute(
                "SELECT s.principal_id, s.identity_provider_id, s.expires_at, s.validated_at, p.display_name, p.access_state, t.display_name, t.authorization_revision FROM aep.sessions s JOIN aep.principals p USING (tenant_id, principal_id) JOIN aep.identity_providers i ON i.tenant_id=s.tenant_id AND i.identity_provider_id=s.identity_provider_id JOIN aep.tenants t ON t.tenant_id=s.tenant_id WHERE s.session_hash=%s AND NOT s.revoked AND s.expires_at>now() AND i.state='active' AND i.revision=s.provider_revision AND p.access_state IN ('active','awaiting_assignment')",
                (digest(token),),
            ).fetchone()
            if row is None:
                fail(401)
            person, provider, expires, validated, name, access, tenant_name, revision = row
            connection.execute("SELECT set_config('aep.principal_id', %s, true)", (person,))
            grants = connection.execute(
                "SELECT a.role_id, a.application_project_id FROM aep.role_assignments a JOIN aep.group_memberships m USING (tenant_id, group_id) JOIN aep.groups g USING (tenant_id, group_id) WHERE m.user_id=%s AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id)",
                (person,),
            ).fetchall()
            governance = set()
            permissions = set()
            visible = set()
            if access == "active":
                for role_id, scope in grants:
                    role = self.roles.get(role_id)
                    if role is None:
                        continue
                    if role["scope"] == "tenant" and scope is None:
                        governance.update(role["permissions"])
                    elif role["scope"] == "project" and scope is not None:
                        visible.add(scope)
                        if scope == project:
                            permissions.update(role["permissions"])
            if resource is not None:
                project = self.resource_project(connection, resource, visible)
                permissions = {
                    permission
                    for role_id, scope in grants
                    if scope == project
                    and role_id in self.roles
                    and self.roles[role_id]["scope"] == "project"
                    for permission in self.roles[role_id]["permissions"]
                }
            project_revision = revision
            if project:
                record = connection.execute(
                    "SELECT record FROM aep.access_projects WHERE application_project_id=%s",
                    (project,),
                ).fetchone()
                if record is None or (
                    project not in visible and "tenant.projects.manage" not in governance
                ):
                    fail(404)
                if content and record[0]["status"] == "suspended":
                    fail(403)
                project_revision = record[0]["authorization_revision"]
            view = {
                "principal_display_name": name,
                "tenant_display_name": tenant_name,
                "csrf_token": self.csrf(token),
                "expires_at": expires.isoformat(),
                "principal_id": person,
                "tenant_id": own_tenant,
                "principal_type": "tenant_user",
                "authentication_method": "oidc",
                "authorization_revision": revision,
                "identity_validated_at": validated.isoformat(),
                "reauthentication_due_at": expires.isoformat(),
                "access_state": access,
                "identity_provider_id": provider,
                "governance_permissions": sorted(governance),
                "project_permissions": {
                    "application_project_id": project,
                    "authorization_revision": project_revision,
                    "permissions": sorted(permissions),
                }
                if project
                else None,
                "contract_identity": self.identity,
            }
            self.registry.validate("SessionView", view)
            yield connection, view, visible

    def resource_project(self, connection, resource, visible):
        """Resolve stored ownership only through currently granted project scopes."""
        tables = {
            "task": ("task_permission_heads", "task_id"),
            "approval": ("approvals", "approval_id"),
            "command": ("commands", "command_id"),
        }
        kind, identity = resource
        if kind not in tables or re.fullmatch(r"[A-Za-z0-9_-]{1,512}", identity) is None:
            fail(404)
        table, key = tables[kind]
        found = []
        for candidate in sorted(visible):
            connection.execute("SELECT set_config('aep.project_id', %s, true)", (candidate,))
            row = connection.execute(
                sql.SQL(
                    "SELECT application_project_id FROM aep.{} WHERE {}=%s AND application_project_id=%s"
                ).format(sql.Identifier(table), sql.Identifier(key)),
                (identity, candidate),
            ).fetchone()
            if row is not None:
                found.append(row[0])
        if len(found) != 1:
            fail(404)
        connection.execute("SELECT set_config('aep.project_id', %s, true)", (found[0],))
        return found[0]

    def contract_identity(self, request):
        values = request.headers.getlist("x-aep-contract-identity")
        if len(values) != 1 or re.fullmatch(r"[a-f0-9]{64}", values[0]) is None:
            fail(422)
        expected = hashlib.sha256(canonical_json(self.identity)).hexdigest()
        if not hmac.compare_digest(values[0], expected):
            raise HTTPException(status_code=409, detail="contract_mismatch")

    def mutation(self, request, session, permission, origin):
        if request.headers.get("origin") != origin or not hmac.compare_digest(
            request.headers.get("x-csrf-token", ""), session["csrf_token"]
        ):
            fail(403)
        permissions = session["governance_permissions"] + (
            session["project_permissions"]["permissions"] if session["project_permissions"] else []
        )
        if permission not in permissions:
            fail(403)
        self.contract_identity(request)
        key = request.headers.get("idempotency-key", "")
        if re.fullmatch(r"[A-Za-z0-9_.~-]{16,128}", key) is None:
            fail(400)
        return key

    def admitted(self, connection, session, key, operation, target, body, produce):
        tenant, person = session["tenant_id"], session["principal_id"]
        request_digest = hashlib.sha256(
            canonical_json({"operation": operation, "target": target, "body": body})
        ).hexdigest()
        scope = (tenant, person, operation, target, key)
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
        )
        previous = connection.execute(
            "SELECT request_digest,status,response,location,expires_at FROM aep.idempotency_requests WHERE tenant_id=%s AND principal_id=%s AND operation=%s AND target=%s AND retry_key=%s",
            scope,
        ).fetchone()
        if previous:
            if previous[0] != request_digest:
                fail(409)
            if previous[4] <= datetime.now(UTC):
                raise HTTPException(410, headers={"Location": previous[3]})
            return previous[1], previous[2], previous[3], previous[4]
        status, record, location = produce(request_digest)
        expires = datetime.now(UTC) + timedelta(hours=24)
        connection.execute(
            "INSERT INTO aep.idempotency_requests(tenant_id,principal_id,operation,target,retry_key,request_digest,status,response,location,expires_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (*scope, request_digest, status, Jsonb(record), location, expires),
        )
        return status, record, location, expires

    def create_project(self, connection, session, body, request_digest):
        tenant, person = session["tenant_id"], session["principal_id"]
        project, receipt, group = identifier(), identifier(), identifier()
        assignments = [identifier(), identifier()]
        record = {
            "tenant_id": tenant,
            "application_project_id": project,
            "display_name": body["display_name"],
            "status": "provisioning",
            "revision": 1,
            "authorization_revision": 1,
            "creation_receipt_id": receipt,
            "execution_binding_id": None,
            "blocking_codes": [],
        }
        self.registry.validate("AccessProject", record)
        connection.execute(
            "INSERT INTO aep.access_projects VALUES (%s,%s,%s)", (tenant, project, Jsonb(record))
        )
        connection.execute(
            "INSERT INTO aep.groups VALUES (%s,%s,%s,%s,1)",
            (tenant, group, "Project administrators", project),
        )
        connection.execute(
            "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)", (tenant, group, person)
        )
        for assignment, role in zip(assignments, ("project-administrator", "user"), strict=True):
            connection.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,%s,%s,1)",
                (tenant, assignment, group, role, project),
            )
        result = {
            "tenant_id": tenant,
            "application_project_id": project,
            "receipt_id": receipt,
            "request_digest": request_digest,
            "requester_id": person,
            "expected_project_revision": 1,
            "expected_authorization_revision": 1,
            "state": "accepted",
            "bootstrap_assignment_ids": assignments,
            "blocking_codes": [],
            "operation": "create",
        }
        self.registry.validate("ProjectProvisioningReceipt", result)
        connection.execute(
            "INSERT INTO aep.project_provisioning_receipts VALUES (%s,%s,%s,%s)",
            (tenant, project, receipt, Jsonb(result)),
        )
        self.access_change(
            connection,
            session,
            project,
            "create_access_project",
            project,
            1,
            set(self.roles["project-administrator"]["permissions"])
            | set(self.roles["user"]["permissions"]),
            bootstrap=True,
            users=[person],
        )
        return 202, result, f"/v1/tenants/{tenant}/projects/{project}/provisioning/{receipt}"

    def access_change(
        self, connection, session, project, operation, resource, revision, permissions=(), **options
    ):
        return access_change(
            connection,
            self.registry,
            session,
            project,
            operation,
            resource,
            revision,
            permissions,
            **options,
        )

    def model(self, connection, session, project, settings, previous=None):
        tenant = session["tenant_id"]
        connection_id = identifier() if previous is None else previous["connection_id"]
        record = {
            "connection_id": connection_id,
            "tenant_id": tenant,
            "application_project_id": project,
            "owner_scope": "project",
            "revision": 1 if previous is None else previous["revision"] + 1,
            "candidate_digest": hashlib.sha256(canonical_json(settings)).hexdigest(),
            "settings": settings,
            "credential_connection_id": identifier()
            if previous is None
            else previous["credential_connection_id"],
            "credential_generation": None,
            "active_revision": None,
            "state": "draft",
            "blocking_codes": ["provider_not_qualified"],
        }
        self.registry.validate("ModelConnection", record)
        if previous is None:
            connection.execute(
                "INSERT INTO aep.model_connections VALUES (%s,%s,%s,%s)",
                (tenant, project, connection_id, Jsonb(record)),
            )
        else:
            connection.execute(
                "UPDATE aep.model_connections SET record=%s WHERE tenant_id=%s AND application_project_id=%s AND connection_id=%s",
                (Jsonb(record), tenant, project, connection_id),
            )
        return (
            201 if previous is None else 200,
            record,
            f"/v1/tenants/{tenant}/projects/{project}/model-connections/{connection_id}",
        )
