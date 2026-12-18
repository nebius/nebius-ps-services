"""Pure Case Jira preparation, retained replay comparison and readback matching.

No function here commits an operation, authenticates an owner, reserves a budget
or permits a send. C13/C15 must check current denial before preparation or replay.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar

from ai_support.cases.initial_original import InitialCreateOriginal, OriginalRecord
from ai_support.cases.jira_qualification import (
    WORKING_LIMIT,
    CaseJiraAuthoritySnapshot,
    CaseJiraError,
    CaseJiraQualification,
    CaseJiraQualificationHead,
    SchemaDocument,
    _Record,
    artifact_scope,
    at,
    digest,
    identifier,
    insert,
    instant,
    integer,
    json_bytes,
    parse,
    require,
    sha,
    supplied_eligibility,
    validate,
    without,
)
from ai_support.contracts import canonical_json

_SCHEMAS = {"create_input", "create_output", "readback_input", "readback_output"}


def operation_identity(value):
    """Canonical identity has no retry, payload, policy or qualification inputs."""
    return digest(
        {
            "schema_version": 1,
            "kind": "case_jira_operation_id",
            "tenant_id": value["tenant_id"],
            "application_project_id": value["application_project_id"],
            "case_id": value["case_id"],
            "generation": 1,
            "workflow_binding_id": value["workflow_binding_id"],
            "transition_sequence": 1,
            "operation": "jira_create",
        }
    )


def payload_identity(operation_id):
    return digest(
        {"schema_version": 1, "kind": "case_jira_payload_id", "operation_id": operation_id}
    )


@dataclass(frozen=True, slots=True, repr=False)
class CaseJiraPayload(_Record):
    definition: ClassVar[str] = "CaseJiraPayload"
    limit: ClassVar[int] = 65536


@dataclass(frozen=True, slots=True, repr=False)
class CaseJiraOperationBinding(_Record):
    definition: ClassVar[str] = "CaseJiraOperationBinding"
    limit: ClassVar[int] = 32768

    def _check(self, value):
        require(value["operation_id"] == operation_identity(value))
        require(value["payload_manifest_id"] == payload_identity(value["operation_id"]))
        require(
            value["policy_id"] == value["authority"]["policy_id"]
            and value["policy_digest"] == value["authority"]["policy_digest"]
        )
        CaseJiraAuthoritySnapshot.from_mapping(value["authority"])
        instant(value["expires_at"])


@dataclass(frozen=True, slots=True, repr=False)
class CaseJiraCandidate(_Record):
    definition: ClassVar[str] = "CaseJiraCandidate"
    limit: ClassVar[int] = 98304

    def _check(self, value):
        binding = CaseJiraOperationBinding.from_mapping(value["binding"]).record
        payload = CaseJiraPayload.from_mapping(value["payload"]).record
        require(value["binding_digest"] == digest(binding))
        require(
            binding["payload_digest"] == digest(payload)
            and binding["operation_id"] == payload["operation_id"]
        )


@dataclass(frozen=True, slots=True, repr=False)
class CaseJiraOperation(_Record):
    """Parsed supplied committed record, never evidence that this code committed."""

    definition: ClassVar[str] = "CaseJiraOperation"
    limit: ClassVar[int] = 32768

    def _check(self, value):
        binding = CaseJiraOperationBinding.from_mapping(value["binding"]).record
        require(value["binding_digest"] == digest(binding))
        require(value["operation_digest"] == digest(without(value, "operation_digest")))
        require(instant(value["committed_at"]) < instant(binding["expires_at"]))


@dataclass(frozen=True, slots=True, repr=False)
class CaseJiraPreparationInput:
    qualification: CaseJiraQualification
    qualification_head: CaseJiraQualificationHead
    deployment_profile: dict
    registry_bundle: dict
    connection: dict
    identity: dict
    authority: CaseJiraAuthoritySnapshot
    schemas: dict[str, SchemaDocument]
    now: str
    generation_deadline: str


def _original(original):
    require(
        type(original) is InitialCreateOriginal
        and type(original.generation) is int
        and original.generation == 1
    )
    scope = {
        key: identifier(getattr(original, key))
        for key in (
            "tenant_id",
            "application_project_id",
            "case_id",
            "workflow_binding_id",
            "command_id",
        )
    }
    records, total = {}, 0
    for field in ("input", "receipt", "transition", "projection", "event"):
        record = getattr(original, field)
        require(type(record) is OriginalRecord)
        value = parse(record.canonical_bytes, 2 * 1024 * 1024)
        require(record.digest == sha(record.canonical_bytes))
        records[field] = value
        total += len(record.canonical_bytes)
    require(original.input_digest == original.input.digest)
    require(original.receipt.canonical_bytes == original.transition.canonical_bytes)
    receipt = records["receipt"]
    validate("CommandReceipt", receipt)
    validate("Case", records["projection"])
    validate("Event", records["event"])
    require(
        receipt["status"] == "applied"
        and receipt["run_id"] is None
        and receipt["generation"] == receipt["sequence"] == receipt["projection_version"] == 1
    )
    for key in ("case_id", "workflow_binding_id", "command_id"):
        require(receipt[key] == scope[key])
    projection = records["projection"]
    require(
        projection["case_id"] == scope["case_id"]
        and projection["application_project_id"] == scope["application_project_id"]
        and projection["generation"] == projection["projection_version"] == 1
    )
    require(projection["run_id"] is None and projection["investigation_command_id"] is None)
    event = records["event"]
    for key in ("tenant_id", "application_project_id", "case_id", "workflow_binding_id"):
        require(event[key] == scope[key])
    require(
        event["event_type"] == "case_created"
        and event["run_id"] is None
        and event["generation"] == event["sequence"] == event["projection_version"] == 1
    )
    require(event["causation_id"] == scope["command_id"])
    decision = {
        "schema_version": 1,
        "operation": "commit_initial_create",
        **scope,
        "generation": 1,
        "input_digest": original.input_digest,
        "transition_sequence": 1,
    }
    require(original.decision_digest == digest(decision))
    return scope, records, total


def _existing_time(value):
    """Existing record schemas retain RFC3339; new records use canonical UTC T."""
    try:
        require(type(value) is str)
        result = datetime.fromisoformat(value.upper())
        require(result.tzinfo is not None)
        return result.astimezone(UTC)
    except ValueError:
        raise CaseJiraError("Case Jira input unavailable") from None


def _qualified_payload(scope, qualification, schemas):
    operation_id = operation_identity(scope)
    capability = qualification["capability"]
    mapping = capability["mapping"]
    create, readback = (
        capability["create_static_arguments"],
        capability["readback_static_arguments"],
    )
    insert(create, mapping["create_summary_path"], "Case " + scope["case_id"])
    insert(create, mapping["create_correlation_path"], operation_id)
    insert(readback, mapping["readback_correlation_argument_path"], operation_id)
    schemas["create_input"].validate(create)
    schemas["readback_input"].validate(readback)
    payload = CaseJiraPayload.from_mapping(
        {
            "schema_version": 1,
            "kind": "case_jira_payload",
            "operation_id": operation_id,
            "create_arguments": create,
            "readback_arguments": readback,
        }
    )
    require(len(payload.canonical_bytes) <= capability["limits"]["payload_bytes"])
    return payload


def prepare_case_jira(
    original: InitialCreateOriginal, inputs: CaseJiraPreparationInput
) -> CaseJiraCandidate:
    """Return detached eligibility only; authentication and final fences are external."""
    require(type(inputs) is CaseJiraPreparationInput)
    for field, expected in (
        ("qualification", CaseJiraQualification),
        ("qualification_head", CaseJiraQualificationHead),
        ("authority", CaseJiraAuthoritySnapshot),
    ):
        require(type(getattr(inputs, field)) is expected)
    require(type(inputs.schemas) is dict and inputs.schemas.keys() == _SCHEMAS)
    schemas = dict(inputs.schemas)
    require(all(type(document) is SchemaDocument for document in schemas.values()))
    now, deadline = instant(inputs.now), instant(inputs.generation_deadline)
    scope, originals, total = _original(original)
    snapshots = {}
    for field, definition in (
        ("deployment_profile", "DeploymentProfile"),
        ("registry_bundle", "RegistryBundle"),
        ("connection", "CredentialConnection"),
        ("identity", "IntegrationIdentity"),
    ):
        raw = json_bytes(getattr(inputs, field), 1024 * 1024, existing=True)
        validate(definition, getattr(inputs, field))
        snapshots[field] = parse(raw, 1024 * 1024, existing=True)
        total += len(raw)
    total += sum(
        len(document.raw_bytes) + len(document._artifact_bytes) for document in schemas.values()
    )
    total += sum(
        len(getattr(inputs, field).canonical_bytes)
        for field in ("qualification", "qualification_head", "authority")
    )
    require(total <= WORKING_LIMIT)
    q, authority = inputs.qualification.record, inputs.authority.record
    for key in ("tenant_id", "application_project_id"):
        require(q[key] == scope[key])
    require(authority["principal_id"] == originals["input"]["actor_principal_id"])
    require(
        authority["source_binding_id"] == originals["input"]["request"].get("source_binding_id")
    )
    policy = supplied_eligibility(
        inputs.qualification,
        inputs.qualification_head,
        snapshots["deployment_profile"],
        snapshots["registry_bundle"],
        snapshots["connection"],
        snapshots["identity"],
        inputs.authority,
        schemas,
        now,
    )
    connection, identity = snapshots["connection"], snapshots["identity"]
    expiries = [
        deadline,
        instant(q["expires_at"]),
        _existing_time(identity["review_due_at"]),
        instant(authority["producer_enrollment_expires_at"]),
    ]
    if connection["expires_at"] is not None:
        expiries.append(_existing_time(connection["expires_at"]))
    if authority["source_expires_at"] is not None:
        expiries.append(instant(authority["source_expires_at"]))
    expiry = min(expiries)
    require(now < expiry)
    require(instant(q["expires_at"]) <= _existing_time(identity["review_due_at"]))
    if connection["expires_at"] is not None:
        require(instant(q["expires_at"]) <= _existing_time(connection["expires_at"]))
    require(
        connection["last_verified_at"] is not None
        and _existing_time(connection["last_verified_at"]) <= now
    )
    require(
        (now - _existing_time(connection["last_verified_at"])).total_seconds()
        <= integer(policy["max_entitlement_age_seconds"])
    )
    operation_id = operation_identity(scope)
    payload = _qualified_payload(scope, q, schemas)
    binding = {
        "schema_version": 1,
        "owner_kind": "case_jira",
        "operation": "jira_create",
        "operation_id": operation_id,
        **scope,
        "generation": 1,
        "transition_sequence": 1,
        "input_digest": original.input_digest,
        "decision_digest": original.decision_digest,
        "receipt_digest": original.receipt.digest,
        "projection_digest": original.projection.digest,
        "event_digest": original.event.digest,
        "policy_id": policy["policy_id"],
        "policy_digest": policy["digest"],
        "action_template_id": q["execution"]["action_template_id"],
        "action_template_digest": q["execution"]["action_template_digest"],
        "qualification_id": q["qualification_id"],
        "qualification_generation": q["qualification_generation"],
        "qualification_digest": q["qualification_digest"],
        "destination_binding_id": q["destination"]["destination_binding_id"],
        "payload_manifest_id": payload_identity(operation_id),
        "payload_digest": sha(payload.canonical_bytes),
        "authority": authority,
        "expires_at": expiry.isoformat(timespec="microseconds").removesuffix("+00:00") + "Z",
    }
    return CaseJiraCandidate.from_mapping(
        {"binding": binding, "binding_digest": digest(binding), "payload": payload.record}
    )


class CaseJiraReplayConflict(CaseJiraError):
    """The retained binding cannot be renewed or retargeted."""


def compare_case_jira_replay(
    candidate: CaseJiraCandidate, saved: CaseJiraOperation
) -> CaseJiraOperation:
    """Caller reauthorizes first. Equality returns the unchanged original object."""
    require(type(candidate) is CaseJiraCandidate and type(saved) is CaseJiraOperation)
    if canonical_json(candidate.record["binding"]) != canonical_json(saved.record["binding"]):
        raise CaseJiraReplayConflict("Case Jira binding conflict")
    return saved


def match_case_jira_readback(
    candidate: CaseJiraCandidate,
    qualification: CaseJiraQualification,
    schemas: dict[str, SchemaDocument],
    readback_bytes: bytes,
    *,
    create_response_bytes: bytes | None = None,
) -> str | None:
    """Return the unique matching issue ID, or unresolved. Never authorizes create."""
    require(type(candidate) is CaseJiraCandidate and type(qualification) is CaseJiraQualification)
    require(
        type(schemas) is dict
        and schemas.keys() == _SCHEMAS
        and all(type(document) is SchemaDocument for document in schemas.values())
    )
    value, q = candidate.record, qualification.record
    binding = value["binding"]
    for key in (
        "tenant_id",
        "application_project_id",
        "qualification_id",
        "qualification_generation",
        "qualification_digest",
    ):
        require(binding[key] == q[key])
    require(binding["destination_binding_id"] == q["destination"]["destination_binding_id"])
    for key in ("action_template_id", "action_template_digest"):
        require(binding[key] == q["execution"][key])
    mapping, limit = q["capability"]["mapping"], q["capability"]["limits"]["observation_bytes"]
    for key in _SCHEMAS:
        artifact_scope(schemas[key].artifact, q)
        require(schemas[key].artifact["sha256"] == q["execution"][key + "_schema_digest"])
    require(
        _qualified_payload(binding, q, schemas).canonical_bytes == canonical_json(value["payload"])
    )
    try:
        response = parse(readback_bytes, limit, canonical=False)
        schemas["readback_output"].validate(response)
        items = at(response, mapping["readback_items_path"])
        total = at(response, mapping["readback_total_count_path"])
        require(type(items) is list and len(items) == 1 and type(total) is int and total == 1)
        require(at(response, mapping["readback_next_cursor_path"]) is None)
        item, arguments = items[0], value["payload"]["create_arguments"]
        issue_id = identifier(at(item, mapping["item_issue_id_path"]))
        for field in ("site", "project", "issue_type", "summary", "correlation"):
            require(
                canonical_json(at(item, mapping["item_" + field + "_path"]))
                == canonical_json(at(arguments, mapping["create_" + field + "_path"]))
            )
        for row in mapping["reviewed_fields"]:
            require(
                canonical_json(at(item, row["item_path"]))
                == canonical_json(at(arguments, row["create_path"]))
            )
        if create_response_bytes is not None:
            try:
                created = parse(create_response_bytes, limit, canonical=False)
                schemas["create_output"].validate(created)
                created_id = identifier(at(created, mapping["create_result_issue_id_path"]))
            except CaseJiraError:
                created_id = None
            require(created_id is None or created_id == issue_id)
        return issue_id
    except CaseJiraError:
        return None
