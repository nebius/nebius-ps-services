"""Private initial-Case history, never a current authorization capability."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from ai_support.contracts import canonical_json, strict_json

LIMIT = 2 * 1024 * 1024
MAX_INTEGER = 2**53 - 1
_JSON_ONLY = object()


class InitialOriginalError(ValueError):
    """The requested original is absent, ambiguous or inconsistent."""


@dataclass(frozen=True, slots=True)
class OriginalRecord:
    canonical_bytes: bytes
    digest: str


@dataclass(frozen=True, slots=True)
class InitialCreateOriginal:
    tenant_id: str
    application_project_id: str
    case_id: str
    generation: int
    workflow_binding_id: str
    command_id: str
    input_digest: str
    decision_digest: str
    input: OriginalRecord
    receipt: OriginalRecord
    transition: OriginalRecord
    projection: OriginalRecord
    event: OriginalRecord


# The JSON-only predecessor owners have no canonical-byte columns. The receipt
# must equal the immutable transition's retained bytes; no new original is made.
# Every join has full tenant/project identity, and every version selects one.
_SELECT = """
SELECT to_jsonb(i)-'canonical_bytes',i.canonical_bytes,
       to_jsonb(c),to_jsonb(q)-'canonical_bytes',q.canonical_bytes,
       to_jsonb(r),to_jsonb(b),to_jsonb(h),
       to_jsonb(t)-'canonical_bytes',t.canonical_bytes,
       to_jsonb(p)-'canonical_bytes',p.canonical_bytes,
       to_jsonb(e)-'canonical_bytes',e.canonical_bytes,
       to_jsonb(a)-'canonical_bytes',a.canonical_bytes
FROM aep.case_intakes i
JOIN aep.cases a ON a.tenant_id=i.tenant_id
 AND a.application_project_id=i.application_project_id AND a.case_id=i.case_id
JOIN aep.commands c ON c.tenant_id=i.tenant_id
 AND c.application_project_id=i.application_project_id AND c.command_id=i.command_id
 AND c.workflow_binding_id=i.workflow_binding_id AND c.sequence=1
JOIN aep.command_inputs q ON q.tenant_id=i.tenant_id
 AND q.application_project_id=i.application_project_id AND q.command_id=i.command_id
JOIN aep.command_receipts r ON r.tenant_id=i.tenant_id
 AND r.application_project_id=i.application_project_id AND r.command_id=i.command_id
JOIN aep.workflow_bindings b ON b.tenant_id=i.tenant_id
 AND b.application_project_id=i.application_project_id
 AND b.workflow_binding_id=i.workflow_binding_id
JOIN aep.case_application_heads h ON h.tenant_id=i.tenant_id
 AND h.application_project_id=i.application_project_id AND h.case_id=i.case_id
 AND h.workflow_binding_id=i.workflow_binding_id AND h.command_id=i.command_id
JOIN aep.case_transitions t ON t.tenant_id=i.tenant_id
 AND t.application_project_id=i.application_project_id AND t.case_id=i.case_id
 AND t.workflow_binding_id=i.workflow_binding_id AND t.command_id=i.command_id
 AND t.generation=h.generation AND t.transition_sequence=1 AND t.command_sequence=1
JOIN aep.case_projections p ON p.tenant_id=i.tenant_id
 AND p.application_project_id=i.application_project_id AND p.case_id=i.case_id
 AND p.workflow_binding_id=i.workflow_binding_id AND p.command_id=i.command_id
 AND p.generation=h.generation AND p.transition_sequence=1 AND p.projection_version=1
JOIN aep.case_events e ON e.tenant_id=i.tenant_id
 AND e.application_project_id=i.application_project_id AND e.case_id=i.case_id
 AND e.workflow_binding_id=i.workflow_binding_id AND e.command_id=i.command_id
 AND e.generation=h.generation AND e.transition_sequence=1
 AND e.projection_version=1 AND e.event_sequence=1
WHERE i.tenant_id=%s AND i.application_project_id=%s AND i.case_id=%s
LIMIT 2
"""


def _require(condition):
    if not condition:
        raise InitialOriginalError("Initial Case original unavailable")


def _text(value):
    _require(type(value) is str and 1 <= len(value) <= 512 and "\x00" not in value)
    value.encode("utf-8", errors="strict")
    return value


def _integer(value, minimum=1):
    _require(type(value) is int and minimum <= value <= MAX_INTEGER)
    return value


def _one(value):
    _require(_integer(value) == 1)


def _digest(value):
    _require(type(value) is str and re.fullmatch("[a-f0-9]{64}", value) is not None)
    return value


def _record(row, raw=_JSON_ONLY, *, stored_digest=False):
    _require(type(row) is dict and type(row["record"]) is dict)
    retained = raw is not _JSON_ONLY
    if not retained:
        raw = canonical_json(row["record"])
    _require(type(raw) in (bytes, memoryview) and 0 < len(raw) <= LIMIT)
    raw = bytes(raw)
    value = strict_json(raw, max_bytes=LIMIT)
    _require(type(value) is dict and canonical_json(value) == raw)
    _require(canonical_json(row["record"]) == raw)
    digest = hashlib.sha256(raw).hexdigest()
    if stored_digest:
        _require(_digest(row["record_digest"]) == digest)
    return value if retained else row["record"], OriginalRecord(raw, digest)


def _association(value, expected):
    _require(type(value) is dict)
    for name, identity in expected.items():
        _require(_text(value[name]) == identity)


def read_initial_create_original(db, registry, *, tenant_id, application_project_id, case_id):
    """Read one retained tuple in one nonlocking SQL statement.

    The caller owns its connection, scope and current authorization. No session,
    clock, current policy, fence, operation or authority resolver is consulted.
    This reader changes no transaction mode and issues no business writes.
    Database/system/cancellation failures propagate to that caller.
    """
    try:
        scope = {
            "tenant_id": _text(tenant_id),
            "application_project_id": _text(application_project_id),
        }
        case_id = _text(case_id)
        rows = db.execute(_SELECT, (*scope.values(), case_id)).fetchall()
        _require(len(rows) == 1 and len(rows[0]) == 16)
        i, iraw, c, q, qraw, r, b, h, t, traw, p, praw, e, eraw, a, araw = rows[0]
        for row in (i, c, q, r, b, h, t, p, e, a):
            _association(row, scope)
        identity = {
            "case_id": case_id,
            "workflow_binding_id": _text(i["workflow_binding_id"]),
            "command_id": _text(i["command_id"]),
        }
        for row in (i, h, t, p, e):
            _association(row, identity)
        _association(a, {"case_id": case_id})
        _association(c, {key: identity[key] for key in ("command_id", "workflow_binding_id")})
        for row in (q, r):
            _association(row, {"command_id": identity["command_id"]})
        _association(b, {"workflow_binding_id": identity["workflow_binding_id"]})
        intake, _ = _record(i, iraw, stored_digest=True)
        _require(intake == identity)
        command, _ = _record(c)
        payload, input_record = _record(q, qraw)
        receipt, _ = _record(r)
        binding, _ = _record(b)
        transition, transition_record = _record(t, traw, stored_digest=True)
        projection, projection_record = _record(p, praw, stored_digest=True)
        event, event_record = _record(e, eraw, stored_digest=True)
        initial, _ = _record(a, araw, stored_digest=True)
        for name, value in (
            ("Command", command),
            ("CommandReceipt", receipt),
            ("Case", initial),
            ("Case", projection),
            ("Event", event),
            ("CaseCreate", payload["request"]),
        ):
            registry.validate(name, value)
        for row in (h, t, p, e):
            _one(row["generation"])
        for row in (t, p, e):
            _one(row["transition_sequence"])
            _one(row["projection_version"])
        for row in (c, command, receipt, event):
            _one(row["sequence"])
        for row in (command, receipt, event):
            _one(row["schema_version"])
            _one(row["generation"])
            _require(row["run_id"] is None)
        _one(t["command_sequence"])
        _one(t["event_sequence"])
        _one(e["event_sequence"])
        _one(receipt["projection_version"])
        _one(event["projection_version"])
        _association(command, scope | identity)
        _association(receipt, identity)
        _association(
            event, scope | {key: identity[key] for key in ("case_id", "workflow_binding_id")}
        )
        _require(command["kind"] == "create" and q["input_kind"] == "case_create")
        _require(q["approval_id"] is None and q["expected_version"] is None)
        _require(command["payload_ref"] == identity["command_id"])
        _require(_digest(command["payload_digest"]) == input_record.digest)
        _require(payload["source_operation"] == "create_case" and payload["case_id"] == case_id)
        _require(payload["actor_principal_id"] == command["principal_id"])
        _association(payload["initiating_authority"], {"principal_id": command["principal_id"]})
        _association(payload["source_context"], scope | {"principal_id": command["principal_id"]})
        _require(payload["request"]["application_project_id"] == application_project_id)
        _require(
            payload["received_at"] == command["received_at"]
            and payload["expires_at"] == command["deadline"]
        )
        _require(
            receipt["status"] == "applied"
            and canonical_json(receipt) == transition_record.canonical_bytes
        )
        _require(transition == receipt)
        _association(binding, {"case_id": case_id})
        _one(binding["generation"])
        _require(binding["run_id"] is None)
        _require(_integer(binding["next_sequence"]) > _integer(h["last_applied_sequence"]))
        _require(_integer(h["last_applied_sequence"]) == _integer(h["last_transition_sequence"]))
        _require(
            _integer(h["projection_version"])
            == _integer(h["event_sequence"])
            <= h["last_transition_sequence"]
        )
        _require(_text(h["recovery_generation"]) == _text(t["recovery_generation"]))
        for key in ("registration", "policy", "registration_observation_digest"):
            _require(canonical_json(payload[key]) == canonical_json(binding[key]))
        _association(payload["registration"], scope)
        for value, version in ((initial, 0), (projection, 1)):
            _association(
                value, {"case_id": case_id, "application_project_id": application_project_id}
            )
            _one(value["generation"])
            _one(value["objective_revision"])
            _require(_integer(value["projection_version"], 0) == version)
            _require(value["phase"] == "received" and value["delivery_status"] == "not_requested")
            _require(
                all(
                    value[key] is None
                    for key in ("run_id", "investigation_command_id", "authorization", "steering")
                )
            )
        _one(command["expected_objective_revision"])
        _require(
            {
                key: value
                for key, value in initial.items()
                if key not in ("updated_at", "projection_version")
            }
            == {
                key: value
                for key, value in projection.items()
                if key not in ("updated_at", "projection_version")
            }
        )
        _require(event["event_type"] == "case_created" and event["actor_kind"] == "workflow")
        _require(_text(e["event_id"]) == event["event_id"])
        _require(
            event["correlation_id"] == identity["workflow_binding_id"]
            and event["causation_id"] == identity["command_id"]
        )
        _require(event["committed_at"] == projection["updated_at"])
        decision = {
            "schema_version": 1,
            "operation": "commit_initial_create",
            **scope,
            **identity,
            "generation": 1,
            "input_digest": input_record.digest,
            "transition_sequence": 1,
        }
        decision_digest = hashlib.sha256(canonical_json(decision)).hexdigest()
        _require(_digest(t["decision_digest"]) == decision_digest)
        return InitialCreateOriginal(
            **scope,
            **identity,
            generation=1,
            input_digest=input_record.digest,
            decision_digest=decision_digest,
            input=input_record,
            receipt=transition_record,
            transition=transition_record,
            projection=projection_record,
            event=event_record,
        )
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise InitialOriginalError("Initial Case original unavailable") from None
