"""Local never-active configuration disablement; no provider or credential I/O."""

from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json
from ai_support.domain import COOKIE, CurrentAuthorityError, fail, identifier
from ai_support.model_configurations.qualification_store import authority_record
from ai_support.security import digest


def current_disablement_authority(service, session_hash):
    """Translate current-session denial at the HTTP command/status boundary."""
    try:
        return service.domain.current_project_authority(
            service.db, service.tenant, session_hash, service.project, content=True
        )
    except CurrentAuthorityError as error:
        fail(error.status)


def disable_configuration(service, request, identity, command):
    db = service.db
    scope = (service.tenant, service.project, identity)
    # This narrowing command needs neither connection locks nor provider approval.
    # It never takes those locks after the head, preserving the existing order.
    head = db.execute(
        "SELECT revision,environment_id,active_revision,credential_generation,state,blocking_codes "
        "FROM aep.project_model_configurations WHERE tenant_id=%s AND application_project_id=%s "
        "AND configuration_id=%s FOR UPDATE",
        scope,
    ).fetchone()
    if head is None:
        fail(404)
    original = db.execute(
        "SELECT candidate_digest FROM aep.project_model_revisions WHERE tenant_id=%s "
        "AND application_project_id=%s AND configuration_id=%s AND revision=%s",
        (*scope, head[0]),
    ).fetchone()
    if original is None:
        raise ValueError("Model disablement candidate is absent")
    if (
        head[0] != command["expected_revision"]
        or original[0] != command["candidate_digest"]
        or head[2] is not None
        or head[4] in ("active", "disabled", "revoked")
    ):
        fail(409)
    session_hash = digest(request.cookies.get(COOKIE, ""))
    authority = current_disablement_authority(service, session_hash)
    if "project.models.manage" not in authority.project_permissions:
        fail(403)
    now = db.execute("SELECT clock_timestamp()").fetchone()[0].isoformat()
    operation_id = identifier()
    record = {
        "operation_id": operation_id,
        "tenant_id": service.tenant,
        "application_project_id": service.project,
        "configuration_id": identity,
        "revision": head[0],
        "candidate_digest": original[0],
        "kind": "disable",
        "state": "succeeded",
        "blocking_codes": [],
        "created_at": now,
    }
    service.domain.registry.validate("ProjectModelOperation", record)
    context = canonical_json(
        {
            "kind": "disable",
            "authority": authority_record(authority),
            "previous_state": head[4],
            "previous_blocking_codes": head[5],
            "credential_generation": head[3],
            "active_revision": head[2],
        }
    )
    db.execute(
        "INSERT INTO aep.project_model_operations "
        "(tenant_id,application_project_id,configuration_id,revision,operation_id,candidate_digest,"
        "principal_id,session_hash,environment_id,kind,state,context_bytes,record) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'disable','succeeded',%s,%s)",
        (
            *scope,
            head[0],
            operation_id,
            original[0],
            authority.current_session.principal_id,
            session_hash,
            head[1],
            context,
            Jsonb(record),
        ),
    )
    event = {
        "event_id": operation_id,
        "tenant_id": service.tenant,
        "actor_id": authority.current_session.principal_id,
        "operation": "disable_project_model_configuration",
        "outcome": "succeeded",
        "resource_id": identity,
        "revision": head[0],
        "occurred_at": now,
        "changed_permissions": [],
    }
    service.domain.registry.validate("AccessAuditEvent", event)
    for table in ("project_model_disablement_audit", "project_model_disablement_outbox"):
        db.execute(
            "INSERT INTO aep." + table + " VALUES(%s,%s,%s,%s,%s,%s)",
            (*scope, head[0], operation_id, Jsonb(event)),
        )
    db.execute(
        "UPDATE aep.project_model_configurations SET state='disabled',blocking_codes=%s "
        "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s",
        (Jsonb(["configuration_disabled"]), *scope),
    )
    # No authorization-expiry window after any SQL trigger or journal wait.
    current = current_disablement_authority(service, session_hash)
    if (
        "project.models.manage" not in current.project_permissions
        or current.current_session.principal_id != authority.current_session.principal_id
    ):
        fail(403)
    return 202, record, service.location("operations") + "/" + operation_id
