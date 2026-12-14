"""Local disablement for never-active project model connection heads."""

from urllib.parse import quote

from psycopg.types.json import Jsonb

from ai_support.domain import COOKIE, CurrentAuthorityError, fail, identifier
from ai_support.security import digest

OPERATION = "disable_project_model_connection"
PERMISSIONS = frozenset({"project.models.manage"})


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
        "SELECT principal_id,record FROM aep.project_model_connection_disablements "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (service.tenant, service.project, operation["operation_id"]),
    ).fetchone()
    if row is None or row[0] != service.session["principal_id"]:
        fail(404)
    if row[1] != operation:
        raise ValueError("Model connection disable receipt differs from immutable operation")


def disable_connection(service, request, identity, command):
    scope = service.tenant, service.project, identity
    row = service.db.execute(
        "SELECT revision,active_revision,credential_generation,state,blocking_codes FROM aep.model_connections "
        "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s FOR UPDATE",
        scope,
    ).fetchone()
    if row is None:
        fail(404)
    original = service.db.execute(
        "SELECT candidate_digest FROM aep.model_connection_revisions WHERE tenant_id=%s "
        "AND owner_key=%s AND connection_id=%s AND revision=%s",
        (*scope, row[0]),
    ).fetchone()
    if original is None:
        raise ValueError("Model connection head has no owned revision")
    if (
        service.project is None
        or row[0] != command["expected_revision"]
        or original[0] != command["candidate_digest"]
        or row[1] is not None
        or row[2] is not None
        or row[3] != "draft"
        or row[4] != ["provider_not_qualified"]
    ):
        fail(409)
    authority = current_authority(service, request)
    operation_id = identifier()
    now = service.db.execute("SELECT clock_timestamp()").fetchone()[0].isoformat()
    operation = {
        "operation_id": operation_id,
        "tenant_id": service.tenant,
        "application_project_id": service.project,
        "owner_scope": "project",
        "connection_id": identity,
        "revision": row[0],
        "kind": "disable",
        "state": "succeeded",
        "blocking_codes": [],
        "created_at": now,
    }
    service.domain.registry.validate("ModelConnectionOperation", operation)
    event = {
        "event_id": operation_id,
        "tenant_id": service.tenant,
        "actor_id": authority.current_session.principal_id,
        "operation": OPERATION,
        "outcome": "succeeded",
        "resource_id": identity,
        "revision": row[0],
        "occurred_at": now,
        "changed_permissions": [],
    }
    service.domain.registry.validate("AccessAuditEvent", event)
    metadata = {"application_project_id": service.project}
    service.db.execute(
        "INSERT INTO aep.access_audit VALUES(%s,%s,%s,%s,%s)",
        (service.tenant, service.project, operation_id, Jsonb(event), Jsonb(metadata)),
    )
    service.db.execute(
        "INSERT INTO aep.access_outbox VALUES(%s,%s,%s,%s)",
        (service.tenant, service.project, operation_id, Jsonb(event | metadata)),
    )
    service.db.execute(
        "INSERT INTO aep.project_model_connection_disablements "
        "(tenant_id,application_project_id,connection_id,revision,candidate_digest,operation_id,principal_id,record) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            *scope,
            row[0],
            original[0],
            operation_id,
            authority.current_session.principal_id,
            Jsonb(operation),
        ),
    )
    service.db.execute(
        "UPDATE aep.model_connections SET state='disabled',blocking_codes=%s "
        "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s",
        (Jsonb(["connection_disabled"]), *scope),
    )
    current_authority(service, request)
    return 202, operation, service.location("operations") + "/" + quote(operation_id, safe="")
