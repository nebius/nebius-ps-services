"""Distinct activate admission originals; the absent relay keeps HTTP closed."""

from psycopg.types.json import Jsonb
from starlette.requests import Request

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain import COOKIE, Domain, fail, identifier
from ai_support.security import digest as session_digest

from .qualification import _integer, _sha, _text
from .qualification_publication import PublisherAdmission, lock_project_authorities
from .qualification_store import authority_record, capture_candidate, operation_context


def validate_command(identity, command):
    _text(identity)
    if type(command) is not dict or set(command) != {"expected_revision", "candidate_digest"}:
        fail(422)
    try:
        _integer(command["expected_revision"])
        _sha(command["candidate_digest"])
    except (TypeError, ValueError):
        fail(422)


def admit_publication(service, request, identity, command):
    """Public adapter stays closed until the fixed publication relay is wired."""
    service.require("project.models.manage")
    validate_command(identity, command)
    # No availability argument, callback, model-probe relay or environment switch
    # can turn this source contribution into successful activation admission.
    fail(503)


def _prepare_operation(owner, lease, service, request, identity, command):
    """Read the actual candidate after fixed gateway/connection/model ordering."""
    from ai_support.deployment_control.c10_source_guard import _assert_current

    from .service import ModelConfigurations

    _assert_current(owner, lease)
    if (
        type(service) is not ModelConfigurations
        or type(service.domain) is not Domain
        or not isinstance(request, Request)
        or service.db is not owner._opened_connection
    ):
        raise ValueError("publication_admission_unavailable")
    service.require("project.models.manage")
    validate_command(identity, command)
    tenant, token = service.domain.request_session(request, service.tenant)
    if tenant != service.tenant or token != request.cookies.get(COOKIE, ""):
        fail(401)
    session_hash = session_digest(token)
    publisher = PublisherAdmission.restore(
        service.domain,
        canonical_json(dict(schema_version=1, tenant_id=tenant, session_hash=session_hash)),
    )
    current = lock_project_authorities(service.db, publisher, [(tenant, service.project)])[
        (tenant, service.project)
    ]
    if current.current_session.principal_id != service.session["principal_id"]:
        fail(403)
    captured = capture_candidate(service, identity, command)
    current = lock_project_authorities(service.db, publisher, [(tenant, service.project)])[
        (tenant, service.project)
    ]
    project = captured["project_revision"]
    if (
        project["requires_credentials_manage"]
        and "project.credentials.manage" not in current.project_permissions
    ):
        fail(403)
    captured["authority"] = authority_record(current)
    now = service.db.execute("SELECT clock_timestamp()").fetchone()[0]
    record = dict(
        operation_id=identifier(),
        tenant_id=tenant,
        application_project_id=service.project,
        configuration_id=identity,
        revision=project["revision"],
        candidate_digest=project["candidate_digest"],
        kind="activate",
        state="accepted",
        blocking_codes=[],
        created_at=now.isoformat(),
    )
    captured["admitted_at"] = record["created_at"]
    service.domain.registry.validate("ProjectModelOperation", record)
    raw = canonical_json(captured)
    if len(raw) > 256 * 1024:
        fail(413)
    operation_context(raw)
    _assert_current(owner, lease)
    return current.current_session.principal_id, session_hash, raw, canonical_json(record)


def _capture_operation(owner, lease, change, service, request, identity, command):
    """Write only the fixed controller's prepared original in its active section."""
    from ai_support.deployment_control.c10_source_delta import _assert_change
    from ai_support.deployment_control.domain_enrollment_authority import _original_owner
    from ai_support.deployment_control.publication_profile_plan import _pending_admission

    _original_owner(owner)
    _assert_change(owner, lease, change)
    call = _pending_admission(owner, lease)
    if (
        call.service is not service
        or call.request is not request
        or call.configuration != identity
        or call.command != command
    ):
        raise ValueError("publication_admission_unavailable")
    principal, session_hash, raw, record_raw = call.reference
    record = strict_json(record_raw)
    project = operation_context(raw)["project_revision"]
    service.db.execute(
        "INSERT INTO aep.project_model_operations "
        "(tenant_id,application_project_id,configuration_id,revision,operation_id,candidate_digest,"
        "principal_id,session_hash,environment_id,kind,state,context_bytes,record) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'activate','accepted',%s,%s)",
        (
            service.tenant,
            service.project,
            identity,
            project["revision"],
            record["operation_id"],
            project["candidate_digest"],
            principal,
            session_hash,
            project["environment_id"],
            raw,
            Jsonb(record),
        ),
    )
    return 202, record, service.location("operations") + "/" + record["operation_id"]


def _operation_reference(connection, selector, *, lock=False):
    """Read only this retained operation; caller owns foundation and later locks."""
    for key in ("tenant_id", "application_project_id", "operation_id"):
        _text(selector[key])
    for name, value in (
        ("aep.tenant_id", selector["tenant_id"]),
        ("aep.project_id", selector["application_project_id"]),
    ):
        connection.execute("SELECT set_config(%s,%s,true)", (name, value))
    row = connection.execute(
        "SELECT principal_id,session_hash,context_bytes,record,send_claimed_at FROM aep.project_model_operations "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s"
        + (" FOR UPDATE" if lock else ""),
        tuple(selector[key] for key in ("tenant_id", "application_project_id", "operation_id")),
    ).fetchone()
    if row is None:
        fail(404)
    principal, session_hash, raw, record, sent = row
    _text(principal)
    _sha(session_hash)
    raw = bytes(raw)
    context = operation_context(raw)
    record = strict_json(canonical_json(record))
    ContractRegistry().validate("ProjectModelOperation", record)
    project = context["project_revision"]
    if (
        sent is not None
        or record["kind"] != "activate"
        or record["state"] != "accepted"
        or record["blocking_codes"]
        or context["authority"]["principal_id"] != principal
        or any(record[key] != selector[key] for key in selector)
        or any(
            record[key] != project[key]
            for key in (
                "tenant_id",
                "application_project_id",
                "configuration_id",
                "revision",
                "candidate_digest",
            )
        )
        or record["created_at"] != context["admitted_at"]
    ):
        raise ValueError("publication_operation_changed")
    return principal, session_hash, raw, canonical_json(record)


def _publisher(domain, selector, reference):
    return PublisherAdmission.restore(
        domain,
        canonical_json(
            dict(schema_version=1, tenant_id=selector["tenant_id"], session_hash=reference[1])
        ),
    )
