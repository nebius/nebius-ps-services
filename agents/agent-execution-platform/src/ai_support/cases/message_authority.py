"""Private pending-message observations; no worker grant or business transition."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException
from psycopg import Error as DatabaseError

from ai_support.cases.authority import (
    HEAD_KEYS,
    LIMIT,
    CaseAuthority,
    CurrentRegistration,
    TicketSourceContext,
    _narrow_binding,
    _pending_time,
    _resolve_original_project_authority,
    _RevokedCaseAuthority,
    closed,
    digest,
    instant,
    integer,
    observation,
    require,
    require_uncanceled_case,
    scope,
    sha,
    text,
)
from ai_support.cases.contracts import (
    TASK_QUEUE,
    WORKFLOW_TYPE,
    CaseWorkflowRegistration,
    InitiatingAuthority,
)
from ai_support.contracts import canonical_json
from ai_support.domain import CurrentAuthorityError, CurrentProjectAuthority

INPUT_KEYS = {
    "source_operation",
    "initiating_authority",
    "case_id",
    "actor_principal_id",
    "request",
    "request_digest",
    "registration",
    "registration_head",
    "registration_observation_digest",
    "policy",
    "source_context",
    "received_at",
    "expires_at",
}


@dataclass(frozen=True, slots=True, repr=False)
class PendingMessageAuthority:
    """Current read observations, never authentication or permission to apply."""

    current_project_authority: CurrentProjectAuthority
    current_registration: CurrentRegistration
    source_context: TicketSourceContext


def _input(registry, command, payload):
    closed(payload, INPUT_KEYS)
    require(len(canonical_json(payload)) <= LIMIT)
    registry.validate("Command", command)
    registry.validate("CaseMessage", payload["request"])
    for key in ("schema_version", "generation", "sequence", "expected_objective_revision"):
        integer(command[key])
    request = payload["request"]
    integer(request["generation"])
    integer(request["expected_objective_revision"])
    require(command["kind"] == "message" and command["run_id"] is None)
    require(command["generation"] == request["generation"] == 1 and command["sequence"] > 1)
    require(command["expected_objective_revision"] == request["expected_objective_revision"])
    require(command["payload_ref"] == command["command_id"])
    require(command["payload_digest"] == sha(payload))
    require(command["case_id"] == payload["case_id"])
    require(command["principal_id"] == payload["actor_principal_id"])
    require(payload["source_operation"] == "messages_case")
    require("\x00" not in request["message"])
    request["message"].encode("utf-8", "strict")
    require(
        payload["request_digest"]
        == sha(
            {
                "operation": "messages_case",
                "target": "/v1/cases/" + command["case_id"] + "/messages",
                "body": request,
            }
        )
    )
    reference = InitiatingAuthority.from_mapping(payload["initiating_authority"])
    require(reference.principal_id == command["principal_id"])
    require(command["received_at"] == payload["received_at"])
    require(command["deadline"] == payload["expires_at"])
    require(instant(command["received_at"]) < instant(command["deadline"]))
    require(instant(command["deadline"]) <= reference.original_session_expires_at)
    registration = CaseWorkflowRegistration.from_mapping(payload["registration"])
    require(
        (registration.tenant_id, registration.application_project_id)
        == (command["tenant_id"], command["application_project_id"])
    )
    original = payload["source_context"]
    scope(original, command["tenant_id"], command["application_project_id"])
    require(original["principal_id"] == reference.principal_id)
    require(original["recovery_generation"] == reference.recovery_generation)
    require(original["audience"]["output_audience_id"] == command["audience_id"])
    require(original["audience_digest"] == sha(original["audience"]))
    head = closed(payload["registration_head"], HEAD_KEYS)
    scope(head, command["tenant_id"], command["application_project_id"])
    integer(head["revision"])
    text(head["observation_id"])
    digest(payload["registration_observation_digest"])
    require(head["observation_digest"] == payload["registration_observation_digest"])
    require(head["recovery_generation"] == reference.recovery_generation)
    require(head["deployment_id"] == registration.deployment_id)
    require(head["environment_id"] == registration.environment_id)
    require(instant(head["updated_at"]) <= instant(command["received_at"]))
    return reference, registration


def _target(authority, command, payload):
    """Read the existing Case and generation under the caller's ordered locks."""
    case_id = command["case_id"]
    case = authority.read("cases", "case_id", case_id)
    authority.domain.registry.validate("Case", case)
    require(case["case_id"] == case_id and case["application_project_id"] == authority.project)
    require(case["generation"] == command["generation"])
    intake = authority.read("case_intakes", "case_id", case_id)
    require(intake["case_id"] == case_id)
    require(intake["workflow_binding_id"] == command["workflow_binding_id"])
    row = authority.db.execute(
        "SELECT c.record,i.record,i.input_kind FROM aep.commands c JOIN aep.command_inputs i "
        "USING(tenant_id,application_project_id,command_id) WHERE c.tenant_id=%s "
        "AND c.application_project_id=%s AND c.command_id=%s",
        (authority.tenant, authority.project, intake["command_id"]),
    ).fetchone()
    require(row is not None)
    initial, original, kind = row
    authority.domain.registry.validate("Command", initial)
    authority.domain.registry.validate("CaseCreate", original["request"])
    require(kind == "case_create" and initial["kind"] == "create" and initial["sequence"] == 1)
    require(initial["command_id"] == initial["payload_ref"] == intake["command_id"])
    require(initial["payload_digest"] == sha(original))
    require(initial["principal_id"] == original["actor_principal_id"])
    require(original["source_operation"] == "create_case" and original["case_id"] == case_id)
    require(original["request"]["application_project_id"] == authority.project)
    for key in (
        "tenant_id",
        "application_project_id",
        "case_id",
        "generation",
        "run_id",
        "workflow_binding_id",
        "audience_id",
    ):
        require(initial[key] == command[key])
    for key in ("registration", "policy", "registration_observation_digest"):
        require(original[key] == payload[key])
    for table, key, identity in (
        ("case_fences", "case_id", case_id),
        ("workflow_bindings", "workflow_binding_id", command["workflow_binding_id"]),
    ):
        # Fixed table/key pairs; no caller-controlled identifiers.
        row = authority.db.execute(
            f"SELECT record FROM aep.{table} WHERE tenant_id=%s AND application_project_id=%s AND {key}=%s",
            (authority.tenant, authority.project, identity),
        ).fetchone()
        require(row is not None)
        if table == "case_fences":
            fence = row[0]
        else:
            binding = row[0]
    require(fence["case_id"] == binding["case_id"] == case_id)
    require(type(fence["generation"]) is int and type(binding["generation"]) is int)
    require(fence["generation"] == binding["generation"] == command["generation"])
    require(fence["recovery_generation"] == authority.recovery)
    require(type(binding["objective_revision"]) is int)
    require(binding["objective_revision"] == command["expected_objective_revision"])
    require(binding["run_id"] == command["run_id"])
    for key in ("registration", "policy", "registration_observation_digest"):
        require(binding[key] == payload[key])
    registration = CaseWorkflowRegistration.from_mapping(payload["registration"])
    for key, expected in (
        ("namespace", registration.temporal_namespace),
        ("workflow_type", WORKFLOW_TYPE),
        ("task_queue", TASK_QUEUE),
        ("release", registration.release_manifest_digest),
        ("worker_deployment_name", registration.worker_deployment_name),
        ("worker_build_id", registration.worker_build_id),
    ):
        require(binding[key] == expected)
    text(binding["workflow_id"])
    deadline = instant(binding["generation_deadline"])
    require(instant(fence["generation_deadline"]) == deadline >= instant(command["deadline"]))
    return initial, original, deadline


def _source_identity(authority, current, payload):
    original = payload["source_context"]
    binding = original["source_binding"]
    live = (
        None
        if binding is None
        else authority.read(
            "case_source_bindings", "source_binding_id", binding["source_binding_id"]
        )
    )
    # Establish the original source before treating a revocation as known denial.
    _narrow_binding(live, binding)
    if binding is None:
        require(original["source_profile"] is None)
    else:
        require(
            [
                s
                for s in current.observation["registry_bundle"]["sources"]
                if s["source_profile_id"] == binding["source_profile_id"]
            ]
            == [original["source_profile"]]
        )


def resolve_pending_message_authority(
    db, domain, settings, command, payload
) -> PendingMessageAuthority:
    """Observe the original contributor without applying or settling a command.

    The caller owns the tenant/RLS transaction and Case-before-binding locks and
    independently authenticates the worker, exact stored command/input, binding
    and build. Recheck observations and deadlines immediately before any later
    commit. Closed intake is not revocation, and START expiry is not a message
    deadline. No receipt, handoff, projection, Event or grant is written here.
    """
    deadlines: tuple[datetime, ...] | None = None
    try:
        reference, registration = _input(domain.registry, command, payload)
        deadlines = (reference.original_session_expires_at, instant(command["deadline"]))
        now = _pending_time(db, deadlines)
        require(instant(command["received_at"]) <= now)
        current_authority = _resolve_original_project_authority(
            db, domain, command, reference, {"chat.use", "case.contribute"}
        )
        deadlines += (current_authority.current_session.expires_at,)
        _pending_time(db, deadlines)
        authority = CaseAuthority(db, domain, current_authority, settings)
        initial, original, generation_deadline = _target(authority, command, payload)
        require_uncanceled_case(db, command)
        deadlines += (generation_deadline,)
        current = authority.current()
        require(current.registration == registration)
        require(sha(current.observation) == payload["registration_observation_digest"])
        require(
            current.observation["observation_id"] == payload["registration_head"]["observation_id"]
        )
        _, policy = observation(domain.registry, current.observation, authority.now())
        require(policy == payload["policy"])
        _source_identity(authority, current, original)
        _source_identity(authority, current, payload)
        original_context = authority.historical_source(original)
        if authority.principal != initial["principal_id"]:
            member = db.execute(
                "SELECT m.revision FROM aep.group_memberships m JOIN aep.groups g "
                "USING(tenant_id,group_id) WHERE m.tenant_id=%s AND g.application_project_id=%s "
                "AND g.group_id=%s AND m.user_id=%s",
                (authority.tenant, authority.project, command["audience_id"], authority.principal),
            ).fetchone()
            if member is None:
                raise CurrentAuthorityError("denied")
        context = authority.historical_source(payload)
        require(context.record["audience"]["output_audience_id"] == command["audience_id"])
        now = _pending_time(db, deadlines)
        if any(
            c.expires_at is not None and now >= c.expires_at for c in (original_context, context)
        ):
            raise CurrentAuthorityError("unavailable")
        return PendingMessageAuthority(current_authority, current, context)
    except _RevokedCaseAuthority as error:
        now = _pending_time(db, deadlines)
        if error.expires_at is not None and now >= error.expires_at:
            raise CurrentAuthorityError("unavailable") from None
        raise CurrentAuthorityError("denied") from None
    except CurrentAuthorityError:
        if deadlines is not None:
            _pending_time(db, deadlines)
        raise
    except (
        DatabaseError,
        HTTPException,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        IndexError,
    ):
        if deadlines is not None:
            _pending_time(db, deadlines)
        raise CurrentAuthorityError("unavailable") from None
