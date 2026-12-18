"""Current authorization and atomic pending admissions; no workflow activation."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import HTTPException
from psycopg import Connection, sql
from psycopg.errors import InsufficientPrivilege
from psycopg.types.json import Jsonb

from ai_support.access.journal import access_change
from ai_support.access.principals import resolve_permissions
from ai_support.access.roles import current_roles
from ai_support.contracts import canonical_json
from ai_support.db.transaction import tenant_transaction
from ai_support.human_access_catalog import capture_current_catalog
from ai_support.login_freshness import CurrentSession
from ai_support.security import digest, unseal
from ai_support.session_activity import (
    IdleSessionError,
    browser_activity,
    read_activity,
    record_activity,
)

COOKIE = "__Host-aep-session"


def identifier():
    return secrets.token_hex(16)


def fail(status):
    raise HTTPException(status_code=status)


class _ReceiptRejection(HTTPException):
    """An actor-scoped retry outcome obtained by a successful receipt read."""


class CurrentAuthorityError(Exception):
    """Private causal classification; the HTTP adapter retains its public status."""

    def __init__(self, outcome: Literal["expired", "denied", "unavailable"], status=401):
        super().__init__("Current authority unavailable")
        self.outcome, self.status = outcome, status


@dataclass(frozen=True, slots=True, repr=False)
class CurrentProjectAuthority:
    """Token-free current grants; session revision is the principal revision."""

    current_session: CurrentSession
    tenant_authorization_revision: int
    project_authorization_revision: int
    application_project_id: str | None
    access_state: str
    governance_permissions: frozenset[str]
    project_permissions: frozenset[str]
    visible_projects: frozenset[str]
    principal_display_name: str
    tenant_display_name: str
    tenant_slug: str
    identity_validated_at: datetime


@dataclass(frozen=True, slots=True, repr=False)
class SessionContext:
    db: Connection
    authority: CurrentProjectAuthority
    view: dict


class Domain:
    def assigned_permissions(self, connection, tenant, person, *, active):
        grants = connection.execute(
            "SELECT a.role_id, a.application_project_id FROM aep.role_assignments a JOIN aep.group_memberships m USING (tenant_id, group_id) JOIN aep.groups g USING (tenant_id, group_id) WHERE m.user_id=%s AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id)",
            (person,),
        ).fetchall()
        return resolve_permissions(
            self.current_roles(connection, tenant, [role for role, _ in grants]),
            grants,
            active=active,
        )

    def current_roles(self, db, tenant, identities):
        return current_roles(db, self.registry, self.roles, tenant, identities)

    def __init__(self, pool, registry, secret, identity, recovery):
        self.pool = pool
        self.registry = registry
        self.secret = secret
        self.identity = identity
        self.recovery = recovery
        self.roles = {
            r["role_id"]: r for r in json.loads(capture_current_catalog())["builtin_roles"]
        }

    def csrf(self, token):
        return hmac.new(self.secret, ("csrf:" + token).encode(), hashlib.sha256).hexdigest()

    def current_session(self, db, tenant, session_id, *, lock=False):
        """Ordinary HTTP projection of the private session resolver."""
        try:
            return self.resolve_current_session(db, tenant, session_id, lock=lock)
        except CurrentAuthorityError as error:
            fail(error.status)

    @staticmethod
    def check_activity(db, tenant, session_id, expires):
        try:
            read_activity(db, tenant, session_id, expires)
        except IdleSessionError as error:
            raise CurrentAuthorityError(error.outcome) from None

    def observe_browser_activity(self, connection, request, tenant, session_id):
        # One short transaction on the existing connection. Its activity lock
        # never spans command/resource waits, and no extra pool slot is needed.
        with tenant_transaction(connection, tenant_id=tenant, principal_id="session-activity"):
            connection.execute(
                "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (tenant,)
            ).fetchone()
            current = self.resolve_current_session(connection, tenant, session_id)
            try:
                record_activity(connection, current)
            except IdleSessionError as error:
                raise CurrentAuthorityError(error.outcome) from None
        request.scope["aep.activity_recorded"] = True

    def resolve_current_session(self, db, tenant, session_id, *, lock=False):
        """Resolve and classify private authority under the caller's tenant guard.

        Keep session, provider, principal lock order. Missing or malformed
        evidence is unavailable, never evidence of a known revocation.
        """
        guarded = db.execute(
            "SELECT principal_id,identity_provider_id,expires_at,revoked FROM aep.sessions "
            "WHERE tenant_id=%s AND session_hash=%s" + (" FOR UPDATE" if lock else " FOR SHARE"),
            (tenant, session_id),
        ).fetchone()
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        if guarded is None:
            raise CurrentAuthorityError("unavailable")
        if guarded[2] <= now:
            raise CurrentAuthorityError("expired")
        if guarded[3]:
            raise CurrentAuthorityError("denied")
        if lock:
            db.execute(
                "SELECT identity_provider_id FROM aep.identity_providers "
                "WHERE tenant_id=%s AND identity_provider_id=%s FOR SHARE",
                (tenant, guarded[1]),
            ).fetchone()
            db.execute(
                "SELECT principal_id FROM aep.principals "
                "WHERE tenant_id=%s AND principal_id=%s FOR SHARE",
                (tenant, guarded[0]),
            ).fetchone()
        row = db.execute(
            "SELECT s.principal_id,s.identity_provider_id,s.provider_revision,"
            "p.authorization_revision,p.issuer,p.subject,s.expires_at,s.authentication_metadata,"
            "s.revoked,i.state,i.revision,p.identity_provider_id,i.connection->>'issuer',"
            "p.access_state "
            "FROM aep.sessions s LEFT JOIN aep.principals p USING (tenant_id,principal_id) "
            "LEFT JOIN aep.identity_providers i ON i.tenant_id=s.tenant_id "
            "AND i.identity_provider_id=s.identity_provider_id "
            "WHERE s.tenant_id=%s AND s.session_hash=%s",
            (tenant, session_id),
        ).fetchone()
        now = db.execute("SELECT clock_timestamp()").fetchone()[0]
        if row is None:
            raise CurrentAuthorityError("unavailable")
        (
            person,
            provider,
            revision,
            authorization,
            issuer,
            subject,
            expires,
            metadata,
            revoked,
            provider_state,
            provider_revision,
            principal_provider,
            provider_issuer,
            access,
        ) = row
        if expires <= now:
            raise CurrentAuthorityError("expired")
        if revoked:
            raise CurrentAuthorityError("denied")
        if any(
            item is None
            for item in (
                authorization,
                issuer,
                subject,
                provider_state,
                provider_revision,
                principal_provider,
                provider_issuer,
                access,
            )
        ):
            raise CurrentAuthorityError("unavailable")
        if (
            provider_state != "active"
            or provider_revision != revision
            or principal_provider != provider
            or issuer != provider_issuer
            or access not in {"active", "awaiting_assignment"}
        ):
            raise CurrentAuthorityError("denied")
        if (
            not isinstance(metadata, dict)
            or set(metadata)
            != {"authorization_revision", "recovery_generation", "sensitive_authentication_proof"}
            or type(metadata["authorization_revision"]) is not int
            or not 0 <= metadata["authorization_revision"] <= authorization
        ):
            raise CurrentAuthorityError("unavailable")
        if metadata["recovery_generation"] != self.recovery.recovery_generation:
            raise CurrentAuthorityError("denied")
        self.check_activity(db, tenant, session_id, expires)
        # Creation metadata is immutable; ordinary access uses current grants.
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

    def current_project_authority(
        self,
        connection,
        tenant,
        session_hash,
        project=None,
        *,
        resource=None,
        authorization_write=False,
        session_write=False,
        content=False,
    ) -> CurrentProjectAuthority:
        """Single token-free resolver within an already scoped tenant transaction."""
        guard = "FOR UPDATE" if authorization_write else "FOR SHARE"
        connection.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s " + guard, (tenant,)
        ).fetchone()
        current = self.resolve_current_session(connection, tenant, session_hash, lock=session_write)
        row = connection.execute(
            "SELECT s.principal_id, s.identity_provider_id, s.expires_at, s.validated_at, "
            "p.display_name, p.access_state, t.display_name, t.authorization_revision, t.slug "
            "FROM aep.sessions s JOIN aep.principals p USING (tenant_id, principal_id) "
            "JOIN aep.tenants t ON t.tenant_id=s.tenant_id "
            "WHERE s.tenant_id=%s AND s.session_hash=%s",
            (tenant, session_hash),
        ).fetchone()
        if row is None:
            raise CurrentAuthorityError("unavailable")
        person, _, _, validated, name, access, tenant_name, revision, tenant_slug = row
        connection.execute("SELECT set_config('aep.principal_id', %s, true)", (person,))
        governance, project_permissions = self.assigned_permissions(
            connection, tenant, person, active=access == "active"
        )
        visible = frozenset(project_permissions)
        if resource is not None:
            try:
                project = self.resource_project(connection, resource, visible)
            except HTTPException as error:
                if error.status_code != 404:
                    raise
                raise CurrentAuthorityError("denied", 404) from None
        permissions = project_permissions.get(project, set())
        project_revision = revision
        if project:
            record = connection.execute(
                "SELECT record FROM aep.access_projects WHERE application_project_id=%s", (project,)
            ).fetchone()
            if record is None:
                raise CurrentAuthorityError("unavailable", 404)
            if project not in visible and "tenant.projects.manage" not in governance:
                raise CurrentAuthorityError("denied", 404)
            if content and record[0]["status"] == "suspended":
                raise CurrentAuthorityError("denied", 403)
            project_revision = record[0]["authorization_revision"]
        if current.expires_at <= connection.execute("SELECT clock_timestamp()").fetchone()[0]:
            raise CurrentAuthorityError("expired")
        self.check_activity(connection, tenant, session_hash, current.expires_at)
        return CurrentProjectAuthority(
            current,
            revision,
            project_revision,
            project,
            access,
            frozenset(governance),
            frozenset(permissions),
            visible,
            name,
            tenant_name,
            tenant_slug,
            validated,
        )

    def session_view(self, authority: CurrentProjectAuthority, token):
        """Format the existing public contract separately from private authority."""
        current = authority.current_session
        view = {
            "principal_display_name": authority.principal_display_name,
            "tenant_display_name": authority.tenant_display_name,
            "tenant_slug": authority.tenant_slug,
            "csrf_token": self.csrf(token),
            "expires_at": current.expires_at.isoformat(),
            "principal_id": current.principal_id,
            "tenant_id": current.tenant_id,
            "principal_type": "tenant_user",
            "authentication_method": "oidc",
            "authorization_revision": authority.tenant_authorization_revision,
            "identity_validated_at": authority.identity_validated_at.isoformat(),
            "reauthentication_due_at": current.expires_at.isoformat(),
            "access_state": authority.access_state,
            "identity_provider_id": current.provider_id,
            "governance_permissions": sorted(authority.governance_permissions),
            "project_permissions": {
                "application_project_id": authority.application_project_id,
                "authorization_revision": authority.project_authorization_revision,
                "permissions": sorted(authority.project_permissions),
            }
            if authority.application_project_id
            else None,
            "contract_identity": self.identity,
        }
        self.registry.validate("SessionView", view)
        return view

    def request_session(self, request, tenant=None):
        """Decode the actual browser cookie; this alone grants no SQL authority."""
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
        return own_tenant, token

    @contextmanager
    def session_context(
        self,
        request,
        project=None,
        tenant=None,
        *,
        resource=None,
        authorization_write=False,
        session_write=False,
        content=False,
        activity=True,
        _bounded=False,
    ):
        if type(_bounded) is not bool or (_bounded and activity):
            raise ValueError("Private bounded admission cannot record activity")
        own_tenant, token = self.request_session(request, tenant)
        checkout = self.pool._bounded_connection if _bounded else self.pool.connection
        with checkout() as connection:
            try:
                if activity and browser_activity(request):
                    self.observe_browser_activity(connection, request, own_tenant, digest(token))
                with tenant_transaction(
                    connection,
                    tenant_id=own_tenant,
                    principal_id="session-resolution",
                    application_project_id=project,
                ):
                    authority = self.current_project_authority(
                        connection,
                        own_tenant,
                        digest(token),
                        project,
                        resource=resource,
                        authorization_write=authorization_write,
                        session_write=session_write,
                        content=content,
                    )
                    activity_scope = (
                        connection,
                        own_tenant,
                        digest(token),
                        authority.current_session.expires_at,
                    )
                    try:
                        yield SessionContext(
                            connection, authority, self.session_view(authority, token)
                        )
                    except _ReceiptRejection:
                        # Conflict and expiry also disclose receipt state, including
                        # the original Location. Never query an aborted transaction.
                        self.check_activity(*activity_scope)
                        raise
                    self.check_activity(*activity_scope)
            except CurrentAuthorityError as error:
                fail(error.status)

    @contextmanager
    def session(
        self,
        request,
        project=None,
        tenant=None,
        *,
        resource=None,
        authorization_write=False,
        session_write=False,
        content=False,
        activity=True,
    ):
        """Unchanged three-item public HTTP adapter over the typed context."""
        with self.session_context(
            request,
            project,
            tenant,
            resource=resource,
            authorization_write=authorization_write,
            session_write=session_write,
            content=content,
            activity=activity,
        ) as context:
            yield context.db, context.view, set(context.authority.visible_projects)

    def resource_project(self, connection, resource, visible):
        """Resolve stored ownership only through currently granted project scopes."""
        tables = {
            "task": ("task_permission_heads", "task_id"),
            "approval": ("approvals", "approval_id"),
            "command": ("commands", "command_id"),
            "case": ("cases", "case_id"),
            "integration_identity": ("integration_identities", "identity_id"),
            "credential_connection": ("credential_connections", "connection_id"),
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
        keys = request.headers.getlist("idempotency-key")
        if len(keys) != 1 or re.fullmatch(r"[A-Za-z0-9_-]{16,128}", keys[0]) is None:
            fail(400)
        return keys[0]

    @staticmethod
    def lookup_admission(
        connection,
        session,
        key,
        operation,
        target,
        body,
        *,
        validate_after_lock=None,
    ):
        """Look up a locked receipt without creating one or performing external I/O."""
        tenant, person = session["tenant_id"], session["principal_id"]
        request_digest = hashlib.sha256(
            canonical_json({"operation": operation, "target": target, "body": body})
        ).hexdigest()
        scope = (tenant, person, operation, target, key)
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (json.dumps(scope),)
        )
        if validate_after_lock is not None:
            validate_after_lock()
        previous = connection.execute(
            "SELECT request_digest,status,response,location,expires_at FROM aep.idempotency_requests WHERE tenant_id=%s AND principal_id=%s AND operation=%s AND target=%s AND retry_key=%s",
            scope,
        ).fetchone()
        if previous:
            if previous[0] != request_digest:
                raise _ReceiptRejection(409)
            if previous[4] <= datetime.now(UTC):
                raise _ReceiptRejection(410, headers={"Location": previous[3]})
            return request_digest, (previous[1], previous[2], previous[3], previous[4])
        return request_digest, None

    def admitted(
        self,
        connection,
        session,
        key,
        operation,
        target,
        body,
        produce,
        *,
        validate_after_lock=None,
    ):
        request_digest, previous = Domain.lookup_admission(
            connection,
            session,
            key,
            operation,
            target,
            body,
            validate_after_lock=validate_after_lock,
        )
        if previous is not None:
            return previous
        scope = (session["tenant_id"], session["principal_id"], operation, target, key)
        status, record, location = produce(request_digest)
        expires = datetime.now(UTC) + timedelta(hours=24)
        try:
            # Emit the persisted representation even on the first response.
            # JSONB can normalize numbers (for example, a signed zero).
            saved = connection.execute(
                "INSERT INTO aep.idempotency_requests(tenant_id,principal_id,operation,target,"
                "retry_key,request_digest,status,response,location,expires_at) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING response",
                (*scope, request_digest, status, Jsonb(record), location, expires),
            ).fetchone()
        except InsufficientPrivilege:
            # The service cannot persist its required receipt. Propagate through
            # the caller's transaction so the provisional mutation rolls back.
            raise HTTPException(status_code=503) from None
        if saved is None:
            raise HTTPException(status_code=503)
        return status, saved[0], location, expires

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
        connection.execute(
            "INSERT INTO aep.access_membership_revisions "
            "(tenant_id,application_project_id,group_id,user_id,revision) VALUES (%s,%s,%s,%s,1)",
            (tenant, project, group, person),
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
