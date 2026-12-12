"""Closed inert Run owner data; no issuance, current authority, storage or dispatch."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass

from ai_support import human_lease_records
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

_MAX_INTEGER = 9007199254740991


@dataclass(frozen=True, slots=True, repr=False)
class DependencyOriginal:
    schema_version: int
    kind: str
    original_id: str
    tenant_id: str
    application_project_id: str
    revision: int | None
    sha256: str
    canonical_bytes: bytes

    def __repr__(self) -> str:
        return "DependencyOriginal()"


@dataclass(frozen=True, slots=True, repr=False)
class RunCommandHandoff:
    schema_version: int
    state: str
    workflow_binding_id: str
    command_id: str
    sequence: int
    handoff_kind: str
    start_expires_at: str | None

    def __repr__(self) -> str:
        return "RunCommandHandoff()"


@dataclass(frozen=True, slots=True, repr=False)
class RunCommandTuple:
    schema_version: int
    workflow_binding_bytes: bytes
    command_bytes: bytes
    receipt_bytes: bytes
    handoff_bytes: bytes

    def __repr__(self) -> str:
        return "RunCommandTuple()"


@dataclass(frozen=True, slots=True, repr=False)
class RunControlInput:
    schema_version: int
    tenant_id: str
    application_project_id: str
    run_id: str
    command_id: str
    source_operation: str
    canonical_target: str
    request_bytes: bytes
    semantic_sha256: str
    kind: str
    expected_objective_revision: int
    expected_cancellation_generation: int | None
    expected_authorization_revision: int | None
    expected_execution_epoch: None
    authority_reference_bytes: bytes
    deadline: str
    created_at: str

    def __repr__(self) -> str:
        return "RunControlInput()"


@dataclass(frozen=True, slots=True, repr=False)
class RunHead:
    schema_version: int
    tenant_id: str
    application_project_id: str
    run_id: str
    head_revision: int
    admission_sha256: str
    run_projection_bytes: bytes
    current_root_epoch: int | None
    authority_original_id: str
    pending_steer_command_id: str | None
    cancellation_command_id: str | None
    deadline: str
    last_history_id: str

    def __repr__(self) -> str:
        return "RunHead()"


@dataclass(frozen=True, slots=True, repr=False)
class RunLeaseHead:
    schema_version: int
    tenant_id: str
    application_project_id: str
    run_id: str
    task_id: str
    execution_epoch: int
    epoch_original_sha256: str
    lease_bytes: bytes
    renewal_revision: int
    controller_original_id: str
    controller_fence: int
    last_history_id: str

    def __repr__(self) -> str:
        return "RunLeaseHead()"


@dataclass(frozen=True, slots=True, repr=False)
class RunOriginalHumanReference:
    schema_version: int
    tenant_id: str
    application_project_id: str
    principal_id: str
    session_hash: str
    identity_provider_id: str
    provider_revision: int
    recovery_generation: str
    original_session_expires_at: str
    identity_validated_at: str
    tenant_authorization_revision: int
    project_authorization_revision: int
    source_operation: str
    canonical_target: str
    required_permissions: tuple[str, ...]

    def __repr__(self) -> str:
        return "RunOriginalHumanReference()"


@dataclass(frozen=True, slots=True, repr=False)
class RunOwnerCustody:
    schema_version: int
    tenant_id: str
    application_project_id: str
    revision: int
    originals_count: int
    history_records: int
    charged_bytes: int
    ordinary_records_limit: int
    ordinary_bytes_limit: int
    closure_records_limit: int
    closure_bytes_limit: int

    def __repr__(self) -> str:
        return "RunOwnerCustody()"


@dataclass(frozen=True, slots=True, repr=False)
class RunResumeClaim:
    schema_version: int
    tenant_id: str
    application_project_id: str
    run_id: str
    authorization_block_revision: int
    command_id: str
    semantic_bytes: bytes
    semantic_sha256: str
    source_operation: str
    canonical_target: str
    state: str
    outcome_history_id: str | None
    successor_epoch: int | None

    def __repr__(self) -> str:
        return "RunResumeClaim()"


@dataclass(frozen=True, slots=True, repr=False)
class RunWorkflowBinding:
    schema_version: int
    tenant_id: str
    application_project_id: str
    workflow_binding_id: str
    run_id: str
    case_id: str | None
    generation: int | None
    objective_revision: int
    admission_open: bool
    next_sequence: int
    deadline: str
    controller_registration_original_id: str

    def __repr__(self) -> str:
        return "RunWorkflowBinding()"


# Closed trusted field descriptions; no caller annotations or dynamic schema lookup.
_SPECS = {
    "DependencyOriginal": (
        ("schema_version", {"type": "V1"}),
        (
            "kind",
            {
                "enum": [
                    "agent_settings_revision",
                    "resource_management_policy",
                    "agent_budget_profile",
                    "distributed_execution_policy",
                    "human_identity_lease",
                ],
                "type": "ENUM",
            },
        ),
        ("original_id", {"type": "ID512"}),
        ("tenant_id", {"type": "ID512"}),
        ("application_project_id", {"type": "ID512"}),
        ("revision", {"type": "NONNEG|null"}),
        ("sha256", {"type": "SHA256"}),
        ("canonical_bytes", {"decoded_maximum_bytes": 1048576, "type": "BYTES"}),
    ),
    "RunCommandHandoff": (
        ("schema_version", {"type": "V1"}),
        ("state", {"enum": ["pending"], "type": "ENUM"}),
        ("workflow_binding_id", {"type": "ID512"}),
        ("command_id", {"type": "ID512"}),
        ("sequence", {"type": "POS"}),
        ("handoff_kind", {"enum": ["start", "cancel", "resume_authorization"], "type": "ENUM"}),
        ("start_expires_at", {"type": "UTC6|null"}),
    ),
    "RunCommandTuple": (
        ("schema_version", {"type": "V1"}),
        ("workflow_binding_bytes", {"decoded_maximum_bytes": 65536, "type": "BYTES"}),
        ("command_bytes", {"decoded_maximum_bytes": 65536, "type": "BYTES"}),
        ("receipt_bytes", {"decoded_maximum_bytes": 65536, "type": "BYTES"}),
        ("handoff_bytes", {"decoded_maximum_bytes": 65536, "type": "BYTES"}),
    ),
    "RunControlInput": (
        ("schema_version", {"type": "V1"}),
        ("tenant_id", {"type": "ID512"}),
        ("application_project_id", {"type": "ID512"}),
        ("run_id", {"type": "ID512"}),
        ("command_id", {"type": "ID512"}),
        (
            "source_operation",
            {
                "subset": ["cancel_project_run", "resume_project_run_authorization"],
                "type": "OPERATION",
            },
        ),
        ("canonical_target", {"type": "TARGET"}),
        ("request_bytes", {"decoded_maximum_bytes": 65536, "type": "BYTES"}),
        ("semantic_sha256", {"type": "SHA256"}),
        ("kind", {"enum": ["cancel", "resume_authorization"], "type": "ENUM"}),
        ("expected_objective_revision", {"type": "POS"}),
        ("expected_cancellation_generation", {"type": "NONNEG|null"}),
        ("expected_authorization_revision", {"type": "NONNEG|null"}),
        ("expected_execution_epoch", {"type": "null"}),
        ("authority_reference_bytes", {"decoded_maximum_bytes": 65536, "type": "BYTES"}),
        ("deadline", {"type": "UTC6"}),
        ("created_at", {"type": "UTC6"}),
    ),
    "RunHead": (
        ("schema_version", {"type": "V1"}),
        ("tenant_id", {"type": "ID512"}),
        ("application_project_id", {"type": "ID512"}),
        ("run_id", {"type": "ID512"}),
        ("head_revision", {"type": "POS"}),
        ("admission_sha256", {"type": "SHA256"}),
        ("run_projection_bytes", {"decoded_maximum_bytes": 1048576, "type": "BYTES"}),
        ("current_root_epoch", {"type": "POS|null"}),
        ("authority_original_id", {"type": "ID512"}),
        ("pending_steer_command_id", {"type": "ID512|null"}),
        ("cancellation_command_id", {"type": "ID512|null"}),
        ("deadline", {"type": "UTC6"}),
        ("last_history_id", {"type": "ID512"}),
    ),
    "RunLeaseHead": (
        ("schema_version", {"type": "V1"}),
        ("tenant_id", {"type": "ID512"}),
        ("application_project_id", {"type": "ID512"}),
        ("run_id", {"type": "ID512"}),
        ("task_id", {"type": "ID512"}),
        ("execution_epoch", {"type": "POS"}),
        ("epoch_original_sha256", {"type": "SHA256"}),
        ("lease_bytes", {"decoded_maximum_bytes": 1048576, "type": "BYTES"}),
        ("renewal_revision", {"type": "POS"}),
        ("controller_original_id", {"type": "ID512"}),
        ("controller_fence", {"type": "POS"}),
        ("last_history_id", {"type": "ID512"}),
    ),
    "RunOriginalHumanReference": (
        ("schema_version", {"type": "V1"}),
        ("tenant_id", {"type": "ID512"}),
        ("application_project_id", {"type": "ID512"}),
        ("principal_id", {"type": "ID512"}),
        ("session_hash", {"type": "SHA256"}),
        ("identity_provider_id", {"type": "ID512"}),
        ("provider_revision", {"type": "NONNEG"}),
        ("recovery_generation", {"type": "ID512"}),
        ("original_session_expires_at", {"type": "UTC6"}),
        ("identity_validated_at", {"type": "UTC6"}),
        ("tenant_authorization_revision", {"type": "NONNEG"}),
        ("project_authorization_revision", {"type": "NONNEG"}),
        ("source_operation", {"type": "OPERATION"}),
        ("canonical_target", {"type": "TARGET"}),
        ("required_permissions", {"type": "PermissionKeys"}),
    ),
    "RunOwnerCustody": (
        ("schema_version", {"type": "V1"}),
        ("tenant_id", {"type": "ID512"}),
        ("application_project_id", {"type": "ID512"}),
        ("revision", {"type": "NONNEG"}),
        ("originals_count", {"maximum": 4096, "type": "NONNEG"}),
        ("history_records", {"maximum": 4096, "type": "NONNEG"}),
        ("charged_bytes", {"maximum": 134217728, "type": "NONNEG"}),
        ("ordinary_records_limit", {"constant": 3840, "type": "NONNEG"}),
        ("ordinary_bytes_limit", {"constant": 117440512, "type": "NONNEG"}),
        ("closure_records_limit", {"constant": 256, "type": "NONNEG"}),
        ("closure_bytes_limit", {"constant": 16777216, "type": "NONNEG"}),
    ),
    "RunResumeClaim": (
        ("schema_version", {"type": "V1"}),
        ("tenant_id", {"type": "ID512"}),
        ("application_project_id", {"type": "ID512"}),
        ("run_id", {"type": "ID512"}),
        ("authorization_block_revision", {"type": "NONNEG"}),
        ("command_id", {"type": "ID512"}),
        ("semantic_bytes", {"decoded_maximum_bytes": 65536, "type": "BYTES"}),
        ("semantic_sha256", {"type": "SHA256"}),
        ("source_operation", {"subset": ["resume_project_run_authorization"], "type": "OPERATION"}),
        ("canonical_target", {"type": "TARGET"}),
        (
            "state",
            {"enum": ["pending", "applied", "rejected", "expired", "canceled"], "type": "ENUM"},
        ),
        ("outcome_history_id", {"type": "ID512|null"}),
        ("successor_epoch", {"type": "POS|null"}),
    ),
    "RunWorkflowBinding": (
        ("schema_version", {"type": "V1"}),
        ("tenant_id", {"type": "ID512"}),
        ("application_project_id", {"type": "ID512"}),
        ("workflow_binding_id", {"type": "ID512"}),
        ("run_id", {"type": "ID512"}),
        ("case_id", {"type": "ID512|null"}),
        ("generation", {"type": "POS|null"}),
        ("objective_revision", {"type": "POS"}),
        ("admission_open", {"type": "BOOL"}),
        ("next_sequence", {"type": "POS"}),
        ("deadline", {"type": "UTC6"}),
        ("controller_registration_original_id", {"type": "ID512"}),
    ),
}

_MAX_KIND_LENGTH = max(len(name) for name in _SPECS)

_CAPS = {
    "DependencyOriginal": 1048576,
    "RunCommandHandoff": 65536,
    "RunCommandTuple": 1048576,
    "RunControlInput": 65536,
    "RunHead": 1048576,
    "RunLeaseHead": 1048576,
    "RunOriginalHumanReference": 65536,
    "RunOwnerCustody": 65536,
    "RunResumeClaim": 65536,
    "RunWorkflowBinding": 65536,
}

_PERMISSIONS = {
    "cancel_project_run": ("project.runs.cancel",),
    "create_project_run": ("project.agents.read", "project.models.use", "project.runs.create"),
    "resume_project_run_authorization": (
        "project.agents.read",
        "project.models.use",
        "project.runs.create",
        "project.runs.read",
    ),
}

_SEMANTIC_FIELDS = (
    "schema_version",
    "tenant_id",
    "application_project_id",
    "run_id",
    "kind",
    "expected_objective_revision",
    "expected_cancellation_generation",
    "expected_authorization_revision",
    "expected_execution_epoch",
)


_GRAPH_CEILINGS = {
    "max_tasks_per_run": 10000,
    "max_groups_per_run": 100,
    "max_dependency_edges_per_run": 40000,
    "max_dependency_depth": 32,
    "max_graph_revisions_per_run": 100,
    "max_pending_runs_per_project": 1000,
    "max_pending_runs_per_tenant": _MAX_INTEGER,
    "max_pending_runs_global": _MAX_INTEGER,
}


def _require(condition):
    if not condition:
        raise ValueError("run_owner_input")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _integer(value, minimum=0, maximum=_MAX_INTEGER):
    _require(type(value) is int)
    _require(minimum <= value <= maximum)
    return value


def _text(value, *, byte_limit=None):
    _require(type(value) is str)
    _require(1 <= len(value) <= (byte_limit if byte_limit is not None else 512))
    _require("\0" not in value)
    encoded = value.encode("utf-8", errors="strict")
    if byte_limit is not None:
        _require(len(encoded) <= byte_limit)
    return value


def _digest(value):
    _require(type(value) is str)
    _require(len(value) == 64 and re.fullmatch(r"[0-9a-f]{64}", value) is not None)
    return value


def _instant(value, *, private=False):
    """Integer Gregorian seconds and an exact fractional string; never a clock read."""
    _require(type(value) is str)
    if private:
        _require(len(value) == 27)
        pattern = (
            r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})\.([0-9]{6})(Z)"
        )
    else:
        pattern = r"([0-9]{4})-([0-9]{2})-([0-9]{2})[Tt]([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]+))?([Zz]|[+-][0-9]{2}:[0-9]{2})"
    match = re.fullmatch(pattern, value)
    _require(match is not None)
    year, month, day, hour, minute, second = (int(match[i]) for i in range(1, 7))
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    months = (31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    _require(1 <= year <= 9999 and 1 <= month <= 12)
    _require(1 <= day <= months[month - 1])
    _require(0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59)
    prior = year - 1
    ordinal = prior * 365 + prior // 4 - prior // 100 + prior // 400
    ordinal += sum(months[: month - 1]) + day - 1
    whole = ordinal * 86400 + hour * 3600 + minute * 60 + second
    zone = match[8]
    if zone not in ("Z", "z"):
        zh, zm = int(zone[1:3]), int(zone[4:6])
        _require(zh <= 23 and zm <= 59)
        whole -= (1 if zone[0] == "+" else -1) * (zh * 3600 + zm * 60)
    return whole, match[7] or ""


def _compare(left, right):
    a, af = _instant(left)
    b, bf = _instant(right)
    if a != b:
        return -1 if a < b else 1
    width = max(len(af), len(bf))
    af, bf = af.ljust(width, "0"), bf.ljust(width, "0")
    return (af > bf) - (af < bf)


def _closed(data, fields):
    _require(type(data) is dict)
    _require(len(data) == len(fields))
    _require(all(type(key) is str for key in data))
    _require(set(data) == set(fields))
    return data


def _document(raw, cap):
    _require(type(raw) is bytes)
    _require(1 <= len(raw) <= cap)
    data = strict_json(raw, max_bytes=cap, max_nodes=100000)
    _require(type(data) is dict and canonical_json(data) == raw)
    return data


def _public(raw, cap, definition, registry):
    data = _document(raw, cap)
    ContractRegistry.validate(registry, definition, data)
    return data


def _unpack_bytes(value, cap):
    _closed(value, ("encoding", "sha256", "data"))
    _require(type(value["encoding"]) is str and value["encoding"] == "base64")
    _digest(value["sha256"])
    text = value["data"]
    _require(type(text) is str)
    _require(len(text) <= 4 * ((cap + 2) // 3))
    encoded = text.encode("ascii", errors="strict")
    raw = base64.b64decode(encoded, validate=True)
    _require(1 <= len(raw) <= cap)
    _require(base64.b64encode(raw) == encoded and _sha(raw) == value["sha256"])
    return raw


def _pack_bytes(raw):
    return {
        "encoding": "base64",
        "sha256": _sha(raw),
        "data": base64.b64encode(raw).decode("ascii"),
    }


def _field(value, spec, *, native):
    typ = spec["type"]
    if value is None:
        _require("null" in typ.split("|"))
        return None
    typ = typ.split("|")[0]
    if typ == "BYTES":
        cap = spec["decoded_maximum_bytes"]
        if not native:
            return _unpack_bytes(value, cap)
        _require(type(value) is bytes)
        _require(1 <= len(value) <= cap)
    elif typ in ("POS", "NONNEG", "V1"):
        _integer(value, 1 if typ in ("POS", "V1") else 0, 1 if typ == "V1" else _MAX_INTEGER)
        if "constant" in spec:
            _require(value == spec["constant"])
        if "maximum" in spec:
            _require(value <= spec["maximum"])
    elif typ == "ID512":
        _text(value)
    elif typ in ("ID128", "TARGET"):
        _text(value, byte_limit=128 if typ == "ID128" else 4096)
    elif typ == "SHA256":
        _digest(value)
    elif typ == "BOOL":
        _require(type(value) is bool)
    elif typ == "UTC6":
        _instant(value, private=True)
    elif typ in ("ENUM", "OPERATION"):
        _require(type(value) is str)
        choices = spec["enum"] if typ == "ENUM" else spec.get("subset", tuple(_PERMISSIONS))
        _require(value in choices)
    elif typ == "PermissionKeys":
        _require(type(value) is (tuple if native else list))
        _require(1 <= len(value) <= 64)
        previous = None
        for item in value:
            _text(item)
            if previous is not None:
                _require(previous < item)
            previous = item
        return tuple(value)
    else:
        _require(False)
    return value


def _fields(kind, data, *, native):
    specs = _SPECS[kind]
    _closed(data, tuple(name for name, _ in specs))
    return {name: _field(data[name], spec, native=native) for name, spec in specs}


def _same(left, right, keys):
    for key in keys:
        _require(left[key] == right[key])


def _dependency(data, registry):
    raw, kind = data["canonical_bytes"], data["kind"]
    _require(data["sha256"] == _sha(raw))
    if kind == "human_identity_lease":
        validated = human_lease_records._validate_original(raw, registry=registry)
        _require(type(validated) is bytes and validated == raw)
        # The accepted original owner alone validates this payload. Inspect only joins.
        body = json.loads(validated)
        _require(data["revision"] is None)
        _require(data["original_id"] == body["lease_id"] and data["tenant_id"] == body["tenant_id"])
        return
    if kind == "agent_settings_revision":
        _integer(data["revision"], 1)
        _public(raw, 1048576, "AgentSettings", registry)
        return
    _require(data["revision"] is None)
    if kind == "resource_management_policy":
        body = _public(raw, 1048576, "ResourceManagementPolicy", registry)
        _require(data["original_id"] == body["policy_id"])
    elif kind == "agent_budget_profile":
        body = _public(raw, 1048576, "AgentBudgetProfile", registry)
        _require(data["original_id"] == body["profile_id"])
        _require(body["max_parallel_children"] <= body["max_children"])
    else:
        body = _public(raw, 4096, "DistributedExecutionPolicy", registry)
        _closed(body, tuple(_GRAPH_CEILINGS))
        for name, ceiling in _GRAPH_CEILINGS.items():
            _integer(body[name], 1, ceiling)
        _require(
            body["max_pending_runs_per_project"]
            <= body["max_pending_runs_per_tenant"]
            <= body["max_pending_runs_global"]
        )
        _require(data["original_id"] == data["sha256"])


def _human_reference(data):
    _require(data["required_permissions"] == _PERMISSIONS[data["source_operation"]])
    _require(_compare(data["identity_validated_at"], data["original_session_expires_at"]) < 0)


def _control_semantic(data):
    return {key: data[key] for key in _SEMANTIC_FIELDS}


def _control(data, registry):
    reference = _decode_data(
        "RunOriginalHumanReference", data["authority_reference_bytes"], registry
    )
    _same(
        data,
        reference,
        ("tenant_id", "application_project_id", "source_operation", "canonical_target"),
    )
    if data["kind"] == "cancel":
        _require(data["source_operation"] == "cancel_project_run")
        body = _public(data["request_bytes"], 65536, "RunCancel", registry)
        _require(
            data["expected_cancellation_generation"] is None
            and data["expected_authorization_revision"] is None
        )
        _require(data["expected_objective_revision"] == body["expected_objective_revision"])
    else:
        _require(data["source_operation"] == "resume_project_run_authorization")
        body = _public(data["request_bytes"], 65536, "RunResumeAuthorization", registry)
        _same(
            data,
            body,
            (
                "expected_objective_revision",
                "expected_cancellation_generation",
                "expected_authorization_revision",
            ),
        )
        _integer(data["expected_cancellation_generation"])
        _integer(data["expected_authorization_revision"])
    _require(data["semantic_sha256"] == _sha(canonical_json(_control_semantic(data))))
    _require(_compare(reference["identity_validated_at"], data["created_at"]) <= 0)
    _require(_compare(data["created_at"], data["deadline"]) < 0)
    _require(_compare(data["deadline"], reference["original_session_expires_at"]) <= 0)


def _command_tuple(data, registry):
    binding = _decode_data("RunWorkflowBinding", data["workflow_binding_bytes"], registry)
    handoff = _decode_data("RunCommandHandoff", data["handoff_bytes"], registry)
    command = _public(data["command_bytes"], 65536, "Command", registry)
    receipt = _public(data["receipt_bytes"], 65536, "CommandReceipt", registry)
    _require(command["kind"] in ("create", "cancel", "resume_authorization"))
    expected_handoff = "start" if command["kind"] == "create" else command["kind"]
    _require(handoff["handoff_kind"] == expected_handoff)
    _same(command, handoff, ("command_id", "workflow_binding_id", "sequence"))
    _same(
        command,
        receipt,
        ("command_id", "workflow_binding_id", "sequence", "case_id", "generation", "run_id"),
    )
    _same(
        command,
        binding,
        (
            "tenant_id",
            "application_project_id",
            "run_id",
            "case_id",
            "generation",
            "workflow_binding_id",
        ),
    )
    _require(command["run_id"] is not None and command["payload_ref"] == command["command_id"])
    _digest(command["payload_digest"])
    _require(command["expected_objective_revision"] == binding["objective_revision"])
    sequence = _integer(command["sequence"], 1)
    _require(sequence < _MAX_INTEGER and binding["next_sequence"] == sequence + 1)
    _require(
        receipt["status"] == "received"
        and receipt["projection_version"] == 0
        and "reason_code" not in receipt
    )
    _require(_compare(command["received_at"], command["deadline"]) < 0)
    _require(_compare(command["deadline"], binding["deadline"]) <= 0)
    if expected_handoff == "start":
        _require(_compare(command["received_at"], handoff["start_expires_at"]) < 0)
        _require(_compare(handoff["start_expires_at"], command["deadline"]) <= 0)
        _require(_compare(handoff["start_expires_at"], binding["deadline"]) <= 0)


def _head(data, registry):
    run = _public(data["run_projection_bytes"], 1048576, "Run", registry)
    _same(data, run, ("tenant_id", "application_project_id", "run_id"))
    _require((data["cancellation_command_id"] is None) == (run["cancellation_generation"] == 0))
    steering = run["steering"]
    expected = (
        steering["command_id"]
        if steering is not None and steering["state"] in ("pending", "blocked")
        else None
    )
    _require(data["pending_steer_command_id"] == expected)


def _lease_head(data, registry):
    lease = _public(data["lease_bytes"], 1048576, "CoordinatorLease", registry)
    _same(
        data,
        lease["binding"],
        ("tenant_id", "application_project_id", "run_id", "task_id", "execution_epoch"),
    )


def _claim(data):
    semantic = _document(data["semantic_bytes"], 65536)
    _closed(semantic, _SEMANTIC_FIELDS)
    specs = dict(_SPECS["RunControlInput"])
    semantic = {key: _field(value, specs[key], native=False) for key, value in semantic.items()}
    _same(data, semantic, ("tenant_id", "application_project_id", "run_id"))
    _require(semantic["kind"] == "resume_authorization")
    _integer(semantic["expected_cancellation_generation"])
    _integer(semantic["expected_authorization_revision"])
    _require(semantic["expected_authorization_revision"] == data["authorization_block_revision"])
    _require(data["semantic_sha256"] == _sha(data["semantic_bytes"]))
    if data["state"] == "pending":
        _require(data["outcome_history_id"] is None and data["successor_epoch"] is None)
    elif data["state"] == "applied":
        _require(data["outcome_history_id"] is not None and data["successor_epoch"] is not None)
    else:
        _require(data["outcome_history_id"] is not None and data["successor_epoch"] is None)


def _intrinsic(kind, data, registry):
    if kind == "DependencyOriginal":
        _dependency(data, registry)
    elif kind == "RunOriginalHumanReference":
        _human_reference(data)
    elif kind == "RunWorkflowBinding":
        _require((data["case_id"] is None) == (data["generation"] is None))
    elif kind == "RunCommandHandoff":
        _require((data["start_expires_at"] is not None) == (data["handoff_kind"] == "start"))
    elif kind == "RunCommandTuple":
        _command_tuple(data, registry)
    elif kind == "RunControlInput":
        _control(data, registry)
    elif kind == "RunHead":
        _head(data, registry)
    elif kind == "RunLeaseHead":
        _lease_head(data, registry)
    elif kind == "RunResumeClaim":
        _claim(data)
    else:
        _require(data["originals_count"] + data["history_records"] <= 4096)


def _decode_data(kind, raw, registry):
    data = _fields(kind, _document(raw, _CAPS[kind]), native=False)
    _intrinsic(kind, data, registry)
    return data


def _wire_projection(kind, data):
    return {
        name: _pack_bytes(data[name])
        if spec["type"] == "BYTES"
        else list(data[name])
        if spec["type"] == "PermissionKeys"
        else data[name]
        for name, spec in _SPECS[kind]
    }


def _native_projection(record):

    if type(record) is DependencyOriginal:
        return "DependencyOriginal", {
            "schema_version": record.schema_version,
            "kind": record.kind,
            "original_id": record.original_id,
            "tenant_id": record.tenant_id,
            "application_project_id": record.application_project_id,
            "revision": record.revision,
            "sha256": record.sha256,
            "canonical_bytes": record.canonical_bytes,
        }

    elif type(record) is RunCommandHandoff:
        return "RunCommandHandoff", {
            "schema_version": record.schema_version,
            "state": record.state,
            "workflow_binding_id": record.workflow_binding_id,
            "command_id": record.command_id,
            "sequence": record.sequence,
            "handoff_kind": record.handoff_kind,
            "start_expires_at": record.start_expires_at,
        }

    elif type(record) is RunCommandTuple:
        return "RunCommandTuple", {
            "schema_version": record.schema_version,
            "workflow_binding_bytes": record.workflow_binding_bytes,
            "command_bytes": record.command_bytes,
            "receipt_bytes": record.receipt_bytes,
            "handoff_bytes": record.handoff_bytes,
        }

    elif type(record) is RunControlInput:
        return "RunControlInput", {
            "schema_version": record.schema_version,
            "tenant_id": record.tenant_id,
            "application_project_id": record.application_project_id,
            "run_id": record.run_id,
            "command_id": record.command_id,
            "source_operation": record.source_operation,
            "canonical_target": record.canonical_target,
            "request_bytes": record.request_bytes,
            "semantic_sha256": record.semantic_sha256,
            "kind": record.kind,
            "expected_objective_revision": record.expected_objective_revision,
            "expected_cancellation_generation": record.expected_cancellation_generation,
            "expected_authorization_revision": record.expected_authorization_revision,
            "expected_execution_epoch": record.expected_execution_epoch,
            "authority_reference_bytes": record.authority_reference_bytes,
            "deadline": record.deadline,
            "created_at": record.created_at,
        }

    elif type(record) is RunHead:
        return "RunHead", {
            "schema_version": record.schema_version,
            "tenant_id": record.tenant_id,
            "application_project_id": record.application_project_id,
            "run_id": record.run_id,
            "head_revision": record.head_revision,
            "admission_sha256": record.admission_sha256,
            "run_projection_bytes": record.run_projection_bytes,
            "current_root_epoch": record.current_root_epoch,
            "authority_original_id": record.authority_original_id,
            "pending_steer_command_id": record.pending_steer_command_id,
            "cancellation_command_id": record.cancellation_command_id,
            "deadline": record.deadline,
            "last_history_id": record.last_history_id,
        }

    elif type(record) is RunLeaseHead:
        return "RunLeaseHead", {
            "schema_version": record.schema_version,
            "tenant_id": record.tenant_id,
            "application_project_id": record.application_project_id,
            "run_id": record.run_id,
            "task_id": record.task_id,
            "execution_epoch": record.execution_epoch,
            "epoch_original_sha256": record.epoch_original_sha256,
            "lease_bytes": record.lease_bytes,
            "renewal_revision": record.renewal_revision,
            "controller_original_id": record.controller_original_id,
            "controller_fence": record.controller_fence,
            "last_history_id": record.last_history_id,
        }

    elif type(record) is RunOriginalHumanReference:
        return "RunOriginalHumanReference", {
            "schema_version": record.schema_version,
            "tenant_id": record.tenant_id,
            "application_project_id": record.application_project_id,
            "principal_id": record.principal_id,
            "session_hash": record.session_hash,
            "identity_provider_id": record.identity_provider_id,
            "provider_revision": record.provider_revision,
            "recovery_generation": record.recovery_generation,
            "original_session_expires_at": record.original_session_expires_at,
            "identity_validated_at": record.identity_validated_at,
            "tenant_authorization_revision": record.tenant_authorization_revision,
            "project_authorization_revision": record.project_authorization_revision,
            "source_operation": record.source_operation,
            "canonical_target": record.canonical_target,
            "required_permissions": record.required_permissions,
        }

    elif type(record) is RunOwnerCustody:
        return "RunOwnerCustody", {
            "schema_version": record.schema_version,
            "tenant_id": record.tenant_id,
            "application_project_id": record.application_project_id,
            "revision": record.revision,
            "originals_count": record.originals_count,
            "history_records": record.history_records,
            "charged_bytes": record.charged_bytes,
            "ordinary_records_limit": record.ordinary_records_limit,
            "ordinary_bytes_limit": record.ordinary_bytes_limit,
            "closure_records_limit": record.closure_records_limit,
            "closure_bytes_limit": record.closure_bytes_limit,
        }

    elif type(record) is RunResumeClaim:
        return "RunResumeClaim", {
            "schema_version": record.schema_version,
            "tenant_id": record.tenant_id,
            "application_project_id": record.application_project_id,
            "run_id": record.run_id,
            "authorization_block_revision": record.authorization_block_revision,
            "command_id": record.command_id,
            "semantic_bytes": record.semantic_bytes,
            "semantic_sha256": record.semantic_sha256,
            "source_operation": record.source_operation,
            "canonical_target": record.canonical_target,
            "state": record.state,
            "outcome_history_id": record.outcome_history_id,
            "successor_epoch": record.successor_epoch,
        }

    elif type(record) is RunWorkflowBinding:
        return "RunWorkflowBinding", {
            "schema_version": record.schema_version,
            "tenant_id": record.tenant_id,
            "application_project_id": record.application_project_id,
            "workflow_binding_id": record.workflow_binding_id,
            "run_id": record.run_id,
            "case_id": record.case_id,
            "generation": record.generation,
            "objective_revision": record.objective_revision,
            "admission_open": record.admission_open,
            "next_sequence": record.next_sequence,
            "deadline": record.deadline,
            "controller_registration_original_id": record.controller_registration_original_id,
        }

    raise ValueError("run_owner_input")


def _construct(kind, data):

    if kind == "DependencyOriginal":
        return DependencyOriginal(**data)

    elif kind == "RunCommandHandoff":
        return RunCommandHandoff(**data)

    elif kind == "RunCommandTuple":
        return RunCommandTuple(**data)

    elif kind == "RunControlInput":
        return RunControlInput(**data)

    elif kind == "RunHead":
        return RunHead(**data)

    elif kind == "RunLeaseHead":
        return RunLeaseHead(**data)

    elif kind == "RunOriginalHumanReference":
        return RunOriginalHumanReference(**data)

    elif kind == "RunOwnerCustody":
        return RunOwnerCustody(**data)

    elif kind == "RunResumeClaim":
        return RunResumeClaim(**data)

    elif kind == "RunWorkflowBinding":
        return RunWorkflowBinding(**data)

    raise ValueError("run_owner_input")


def _decode_run_owner_record(
    kind: str, raw: bytes, *, registry: ContractRegistry
) -> (
    DependencyOriginal
    | RunCommandHandoff
    | RunCommandTuple
    | RunControlInput
    | RunHead
    | RunLeaseHead
    | RunOriginalHumanReference
    | RunOwnerCustody
    | RunResumeClaim
    | RunWorkflowBinding
):
    """Validate an inert original representation without looking up any current owner."""
    try:
        _require(type(registry) is ContractRegistry)
        _require(type(kind) is str)
        _require(1 <= len(kind) <= _MAX_KIND_LENGTH)
        _require(kind in _SPECS)
        return _construct(kind, _decode_data(kind, raw, registry))
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        raise ValueError("run_owner_input") from None


def _encode_run_owner_record(
    record: DependencyOriginal
    | RunCommandHandoff
    | RunCommandTuple
    | RunControlInput
    | RunHead
    | RunLeaseHead
    | RunOriginalHumanReference
    | RunOwnerCustody
    | RunResumeClaim
    | RunWorkflowBinding,
    *,
    registry: ContractRegistry,
) -> bytes:
    """Revalidate even directly constructed/forged fields before fixed projection."""
    try:
        _require(type(registry) is ContractRegistry)
        kind, raw_fields = _native_projection(record)
        data = _fields(kind, raw_fields, native=True)
        _intrinsic(kind, data, registry)
        raw = canonical_json(_wire_projection(kind, data))
        _require(len(raw) <= _CAPS[kind])
        return raw
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        raise ValueError("run_owner_input") from None
