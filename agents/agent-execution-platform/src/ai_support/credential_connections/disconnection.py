"""Local authorization fence for never-enrolled immutable reservations."""

from urllib.parse import quote

from psycopg.types.json import Jsonb

from ai_support.domain import COOKIE, CurrentAuthorityError, fail, identifier
from ai_support.security import digest

OPERATION = "tenant_disconnect_connection"
PERMISSIONS = frozenset({"project.credentials.manage"})


def current_authority(service, request):
    try:
        authority = service.domain.current_project_authority(
            service.db,
            service.tenant,
            digest(request.cookies.get(COOKIE, "")),
            service.project,
            content=True,
        )
    except CurrentAuthorityError as error:
        fail(error.status)
    if not authority.project_permissions >= PERMISSIONS:
        fail(403)
    if authority.current_session.principal_id != service.session["principal_id"]:
        fail(404)
    return authority


def authorize_operation(service, request, operation):
    current_authority(service, request)
    row = service.db.execute(
        "SELECT principal_id,record FROM aep.connection_disconnections "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (service.tenant, service.project, operation["operation_id"]),
    ).fetchone()
    if row is None or row[0] != service.session["principal_id"]:
        fail(404)
    if row[1] != operation:
        raise ValueError("Connection disconnect receipt differs from immutable operation")


def disconnect_reservation(service, request, identity, command):
    scope = service.tenant, service.project, identity
    row = service.db.execute(
        "SELECT record FROM aep.credential_connections WHERE tenant_id=%s "
        "AND application_project_id=%s AND connection_id=%s FOR UPDATE",
        scope,
    ).fetchone()
    if row is None:
        fail(404)
    original = row[0]
    if (
        original["generation"] != command["expected_generation"]
        or original["authorization_generation"] != command["expected_authorization_generation"]
        or original["generation"] != 1
        or original["authorization_generation"] != 1
        or original["state"] != "reserved"
        or any(
            original[key] is not None
            for key in (
                "approved_configuration_digest",
                "credential_generation",
                "credential_ref",
                "verified_subject",
                "verified_provider_tenant",
                "expires_at",
                "last_verified_at",
                "workload_identity_binding_id",
            )
        )
        or original["granted_scopes"]
        or original["refresh_supported"]
        or original["upstream_revocation"] != "not_requested"
    ):
        fail(409)
    # A fresh statement after the immutable reservation lock sees a prior waiter winner.
    if service.db.execute(
        "SELECT 1 FROM aep.connection_disconnections WHERE tenant_id=%s "
        "AND application_project_id=%s AND connection_id=%s",
        scope,
    ).fetchone():
        fail(409)
    authority = current_authority(service, request)
    operation_id = identifier()
    now = service.db.execute("SELECT clock_timestamp()").fetchone()[0].isoformat()
    operation = {
        "operation_id": operation_id,
        "tenant_id": service.tenant,
        "application_project_id": service.project,
        "environment_id": original["environment_id"],
        "resource_id": identity,
        "kind": "disconnect",
        "state": "succeeded",
        "blocking_codes": [],
        "created_at": now,
    }
    service.domain.registry.validate("AdminOperation", operation)
    event = {
        "event_id": operation_id,
        "tenant_id": service.tenant,
        "actor_id": authority.current_session.principal_id,
        "operation": OPERATION,
        "outcome": "succeeded",
        "resource_id": identity,
        "revision": 2,
        "occurred_at": now,
        "changed_permissions": [],
    }
    service.domain.registry.validate("AccessAuditEvent", event)
    metadata = {"application_project_id": service.project}
    service.db.execute(
        "INSERT INTO aep.access_audit VALUES(%s,%s,%s,%s,%s)",
        (
            service.tenant,
            service.project,
            operation_id,
            Jsonb(event),
            Jsonb(metadata),
        ),
    )
    service.db.execute(
        "INSERT INTO aep.access_outbox VALUES(%s,%s,%s,%s)",
        (
            service.tenant,
            service.project,
            operation_id,
            Jsonb(event | metadata),
        ),
    )
    service.db.execute(
        "INSERT INTO aep.connection_disconnections "
        "(tenant_id,application_project_id,connection_id,environment_id,generation,"
        "previous_authorization_generation,authorization_generation,operation_id,principal_id,record) "
        "VALUES(%s,%s,%s,%s,1,1,2,%s,%s,%s)",
        (
            *scope,
            original["environment_id"],
            operation_id,
            authority.current_session.principal_id,
            Jsonb(operation),
        ),
    )
    current_authority(service, request)
    return (
        202,
        operation,
        (
            f"/v1/tenants/{quote(service.tenant, safe='')}/agent-administration/"
            f"administration-operations/{quote(operation_id, safe='')}"
        ),
    )
