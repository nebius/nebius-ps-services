"""Atomic local draft disablement and originating-actor operation status."""

from urllib.parse import quote

from psycopg.types.json import Jsonb

from ai_support.domain import COOKIE, CurrentAuthorityError, fail, identifier
from ai_support.security import digest

OPERATION = "disable_nativeintegrationprofile"
PERMISSIONS = frozenset({"project.integrations.manage", "project.credentials.manage"})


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
        "SELECT principal_id,record FROM aep.native_profile_disablements "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (service.tenant, service.project, operation["operation_id"]),
    ).fetchone()
    if row is None or row[0] != service.session["principal_id"]:
        fail(404)
    if row[1] != operation:
        raise ValueError("Native disablement receipt differs from immutable operation")


def disable_profile(service, request, identity, command):
    scope = service.tenant, service.project, identity
    head = service.db.execute(
        "SELECT revision,environment_id FROM aep.native_profile_heads "
        "WHERE tenant_id=%s AND application_project_id=%s AND profile_id=%s FOR UPDATE",
        scope,
    ).fetchone()
    if head is None:
        fail(404)
    if head[0] != command["expected_revision"]:
        fail(409)
    if service.db.execute(
        "SELECT 1 FROM aep.native_profile_disablements "
        "WHERE tenant_id=%s AND application_project_id=%s AND profile_id=%s",
        scope,
    ).fetchone():
        fail(409)
    original = service.db.execute(
        "SELECT record FROM aep.native_profile_revisions WHERE tenant_id=%s "
        "AND application_project_id=%s AND profile_id=%s AND revision=%s",
        (*scope, head[0]),
    ).fetchone()
    if original is None:
        raise ValueError("Native disablement revision is absent")
    if (
        original[0]["state"] != "draft"
        or original[0]["qualification_evidence_ref"] is not None
        or original[0]["configuration_review_evidence_ref"] is not None
    ):
        fail(409)
    authority = current_authority(service, request)
    operation_id = identifier()
    now = service.db.execute("SELECT clock_timestamp()").fetchone()[0].isoformat()
    operation = {
        "operation_id": operation_id,
        "tenant_id": service.tenant,
        "application_project_id": service.project,
        "environment_id": head[1],
        "resource_id": identity,
        "kind": "disable_native_resource",
        "state": "succeeded",
        "blocking_codes": [],
        "created_at": now,
        "native_resource_kind": "native_integration_profile",
        "expected_revision": head[0],
    }
    service.domain.registry.validate("AdminOperation", operation)
    event = {
        "event_id": operation_id,
        "tenant_id": service.tenant,
        "actor_id": authority.current_session.principal_id,
        "operation": OPERATION,
        "outcome": "succeeded",
        "resource_id": identity,
        "revision": head[0],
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
        (service.tenant, service.project, operation_id, Jsonb({**event, **metadata})),
    )
    service.db.execute(
        "INSERT INTO aep.native_profile_disablements "
        "(tenant_id,application_project_id,profile_id,environment_id,revision,operation_id,principal_id,record) "
        "VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            *scope,
            head[1],
            head[0],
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
