"""Closed tenant status dispatcher with originating actor and project authority."""

from fastapi import Request
from psycopg import sql

from ai_support.credential_connections import disconnection
from ai_support.credential_connections.service import ConnectionReservations
from ai_support.domain import fail
from ai_support.integration_identities.service import require
from ai_support.native_profiles import disablement
from ai_support.native_profiles.service import NativeProfiles, validate_identity

OWNERS = {
    disablement.OPERATION: ("native_profile_disablements", NativeProfiles, disablement),
    disconnection.OPERATION: ("connection_disconnections", ConnectionReservations, disconnection),
}


def install_routes(app, domain, *, query, output):
    @app.get(
        "/v1/tenants/{tenant_id}/agent-administration/administration-operations/{id}",
        operation_id="tenant_get_administration_operation",
    )
    def administration_status(request: Request, tenant_id: str, id: str):
        query(request)
        validate_identity(id)
        # Tenant-governance metadata resolves only the originating actor's owner.
        with domain.session(request, tenant=tenant_id) as (db, session, _):
            row = db.execute(
                "SELECT application_project_id,record->>'operation' FROM aep.access_audit "
                "WHERE tenant_id=%s AND event_id=%s AND record->>'actor_id'=%s",
                (tenant_id, id, session["principal_id"]),
            ).fetchone()
            if row is None or row[1] not in OWNERS:
                fail(404)
            project, operation = row
        table, service_type, owner = OWNERS[operation]
        with domain.session(request, project, tenant_id, content=True) as (db, session, _):
            for permission in owner.PERMISSIONS:
                require(session, permission)
            row = db.execute(
                sql.SQL(
                    "SELECT record FROM aep.{} WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s"
                ).format(sql.Identifier(table)),
                (tenant_id, project, id),
            ).fetchone()
            if row is None:
                fail(404)
            owner.authorize_operation(service_type(db, domain, session), request, row[0])
            return output("AdminOperation", row[0])
