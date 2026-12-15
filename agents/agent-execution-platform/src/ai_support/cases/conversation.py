"""Read generation-one applied human originals; never apply commands or mint authority."""

import hashlib

from fastapi import HTTPException

from ai_support.cases.authority import LIMIT, integer, require, sha
from ai_support.cases.contracts import InitiatingAuthority
from ai_support.cases.initial_original import read_initial_create_original
from ai_support.cases.message_authority import _input as validate_message_input
from ai_support.contracts import canonical_json

SCAN_LIMIT = 200
INPUT_BYTES = 16 * 1024 * 1024
RESPONSE_BYTES = 512 * 1024

# LEFT JOIN deliberately retains malformed/missing associations for refusal.
# Explicit aliases avoid ambiguous USING columns after the original-seed join.
_JOIN = """
FROM aep.case_messages m
LEFT JOIN aep.commands c ON c.tenant_id=m.tenant_id
 AND c.application_project_id=m.application_project_id AND c.command_id=coalesce(m.command_id,%s)
LEFT JOIN aep.command_inputs i ON i.tenant_id=c.tenant_id
 AND i.application_project_id=c.application_project_id AND i.command_id=c.command_id
LEFT JOIN aep.command_receipts r ON r.tenant_id=c.tenant_id
 AND r.application_project_id=c.application_project_id AND r.command_id=c.command_id
LEFT JOIN aep.case_transitions t ON t.tenant_id=c.tenant_id
 AND t.application_project_id=c.application_project_id AND t.command_id=c.command_id
LEFT JOIN aep.workflow_bindings b ON b.tenant_id=c.tenant_id
 AND b.application_project_id=c.application_project_id AND b.workflow_binding_id=c.workflow_binding_id
WHERE m.tenant_id=%s AND m.application_project_id=%s AND m.case_id=%s
"""
_FIELDS = """
to_jsonb(m)-ARRAY['record','canonical_bytes','record_digest'],m.record,m.canonical_bytes,m.record_digest,
to_jsonb(c)-'record',c.record,i.input_kind,i.record,i.canonical_bytes,r.record,
to_jsonb(t)-ARRAY['record','canonical_bytes','record_digest'],t.record,t.canonical_bytes,t.record_digest,b.record
"""
_LENGTHS = ",".join(
    "octet_length(" + field + ")"
    for field in (
        "m.canonical_bytes",
        "m.record::text",
        "c.record::text",
        "i.canonical_bytes",
        "i.record::text",
        "r.record::text",
        "t.canonical_bytes",
        "t.record::text",
        "b.record::text",
    )
)


def _canonical(record, raw, digest):
    require(isinstance(raw, (bytes, memoryview)))
    raw = bytes(raw)
    require(0 < len(raw) <= LIMIT and canonical_json(record) == raw)
    require(hashlib.sha256(raw).hexdigest() == digest)


def decode_original(row, registry, session, case_id, initial, snapshot):
    """Validate original bytes and all stored joins before any content authorization."""
    (
        m,
        record,
        raw,
        digest,
        c,
        command,
        kind,
        payload,
        input_raw,
        receipt,
        t,
        final,
        final_raw,
        final_digest,
        binding,
    ) = row
    tenant, project = session["tenant_id"], session["project_permissions"]["application_project_id"]
    version, high = snapshot
    require(
        all(type(v) is dict for v in (m, record, c, command, payload, receipt, t, final, binding))
    )
    _canonical(record, raw, digest)
    _canonical(payload, input_raw, command["payload_digest"])
    _canonical(final, final_raw, final_digest)
    registry.validate("Command", command)
    registry.validate("CommandReceipt", receipt)
    require(receipt == final and receipt["status"] == "applied")
    sequence = integer(m["conversation_sequence"])
    require(sequence <= high and integer(m["generation"]) == 1)
    require(m["revision_id"] == digest)
    for stored in (m, c, t, command):
        require(stored["tenant_id"] == tenant and stored["application_project_id"] == project)
    require(m["case_id"] == t["case_id"] == command["case_id"] == payload["case_id"] == case_id)
    require(command["command_id"] == c["command_id"] == t["command_id"] == command["payload_ref"])
    require(
        command["workflow_binding_id"]
        == c["workflow_binding_id"]
        == t["workflow_binding_id"]
        == initial["workflow_binding_id"]
    )
    require(
        integer(command["sequence"])
        == c["sequence"]
        == t["command_sequence"]
        == t["transition_sequence"]
    )
    require(command["generation"] == t["generation"] == 1 and command["run_id"] is None)
    require(command["principal_id"] == payload["actor_principal_id"])
    require(command["received_at"] == payload["received_at"])
    require(payload["expires_at"] == command["deadline"])
    require(
        InitiatingAuthority.from_mapping(payload["initiating_authority"]).principal_id
        == command["principal_id"]
    )
    require(payload["source_context"]["principal_id"] == command["principal_id"])
    require(
        payload["source_context"]["tenant_id"] == tenant
        and payload["source_context"]["application_project_id"] == project
    )
    require(
        payload["registration"]["tenant_id"] == tenant
        and payload["registration"]["application_project_id"] == project
    )
    require(
        binding["case_id"] == case_id and binding["generation"] == 1 and binding["run_id"] is None
    )
    require(binding["objective_revision"] == command["expected_objective_revision"])
    for key in ("registration", "registration_observation_digest", "policy"):
        require(binding[key] == payload[key])
    for key in ("command_id", "case_id", "generation", "sequence", "workflow_binding_id", "run_id"):
        require(receipt[key] == command[key])
    require(
        integer(receipt["projection_version"])
        == t["projection_version"]
        == t["event_sequence"]
        == sequence
    )
    require(sequence <= version)
    if sequence == 1:
        require(command == initial and command["sequence"] == 1)
        require(
            (kind, command["kind"], payload["source_operation"])
            == ("case_create", "create", "create_case")
        )
        require(
            all(m[k] is None for k in ("command_id", "workflow_binding_id", "transition_sequence"))
        )
        registry.validate("CaseCreate", payload["request"])
        require(payload["request"]["application_project_id"] == project)
    else:
        require(
            (kind, command["kind"], payload["source_operation"])
            == ("case_message", "message", "messages_case")
        )
        require(command["sequence"] > 1)
        require(
            all(m[k] == t[k] for k in ("command_id", "workflow_binding_id", "transition_sequence"))
        )
        validate_message_input(registry, command, payload)
        require(
            t["decision_digest"]
            == sha(
                {
                    "schema_version": 1,
                    "operation": "commit_case_message",
                    "tenant_id": tenant,
                    "application_project_id": project,
                    "case_id": case_id,
                    "generation": 1,
                    "workflow_binding_id": command["workflow_binding_id"],
                    "command_id": command["command_id"],
                    "input_digest": command["payload_digest"],
                    "expected_objective_revision": command["expected_objective_revision"],
                    "transition_sequence": t["transition_sequence"],
                }
            )
        )
    require(
        record
        == {
            "message_id": m["message_id"],
            "case_id": case_id,
            "principal_id": command["principal_id"],
            "message": payload["request"]["message"],
            "created_at": payload["received_at"],
        }
    )
    message = {
        "message_id": m["message_id"],
        "revision_id": digest,
        "case_id": case_id,
        "generation": 1,
        "sequence": sequence,
        "created_at": record["created_at"],
        "author_kind": "human",
        "content_status": "available",
        "content": record["message"],
        "resource_ids": [],
        "run_id": None,
    }
    registry.validate("ConversationMessage", message)
    return message, payload


def visible_original(authority, payload):
    """Retain the current source lease, or omit denied existence; unavailable refuses."""
    try:
        context = authority.historical_source(payload)
        if authority.principal != payload["actor_principal_id"]:
            require(
                any(
                    m["principal_id"] == authority.principal
                    for m in context.record["audience"]["members"]
                )
            )
        return context
    except HTTPException as error:
        if error.status_code != 404:
            raise
        return None
    except ValueError:
        return None


def read_conversation_page(db, registry, session, *, case_id, initial_command, cursor, limit):
    """Retain one high watermark; immutable rows can be read across later commits."""
    require(1 <= integer(limit) <= 100)
    scope = (
        session["tenant_id"],
        session["project_permissions"]["application_project_id"],
        case_id,
    )
    head = db.execute(
        "SELECT h.generation,h.workflow_binding_id,h.command_id,h.projection_version,"
        "r.record->>'status',(SELECT max(m.conversation_sequence) FROM aep.case_messages m "
        "WHERE m.tenant_id=h.tenant_id AND m.application_project_id=h.application_project_id AND m.case_id=h.case_id) "
        "FROM aep.case_application_heads h JOIN aep.command_receipts r "
        "USING(tenant_id,application_project_id,command_id) "
        "WHERE h.tenant_id=%s AND h.application_project_id=%s AND h.case_id=%s LIMIT 2",
        scope,
    ).fetchall()
    require(len(head) <= 1)
    current = (0, 0)
    if head:
        generation, binding, command, version, status, high = head[0]
        require(
            integer(generation) == 1
            and binding == initial_command["workflow_binding_id"]
            and command == initial_command["command_id"]
        )
        integer(version, 0)
        if status == "applied":
            require(integer(high) <= version)
            current = (version, high)
        else:
            require(
                status in {"received", "reconciliation_required", "rejected", "expired"}
                and version == 0
            )
    after = 0
    if cursor is not None:
        version, high, after = cursor
        require(version <= current[0] and high <= current[1])
        snapshot = (version, high)
    else:
        snapshot = current
    if snapshot[1] == 0:
        return snapshot, [], after, False
    birth = read_initial_create_original(
        db, registry, tenant_id=scope[0], application_project_id=scope[1], case_id=case_id
    )
    require(
        birth.command_id == initial_command["command_id"]
        and birth.input_digest == initial_command["payload_digest"]
    )
    args = (initial_command["command_id"], *scope)
    rows = db.execute(
        "SELECT m.conversation_sequence,"
        + _LENGTHS
        + _JOIN
        + " AND m.conversation_sequence>%s AND m.conversation_sequence<=%s ORDER BY m.conversation_sequence LIMIT %s",
        (*args, after, snapshot[1], SCAN_LIMIT + 1),
    ).fetchall()
    require(len(rows) <= SCAN_LIMIT + 1)
    originals, total = [], 0
    if after:
        # Every continuation still requires the exact applied birth original.
        lengths = db.execute(
            "SELECT " + _LENGTHS + _JOIN + " AND m.conversation_sequence=1", args
        ).fetchone()
        require(lengths is not None and all(type(n) is int and 0 < n <= LIMIT for n in lengths))
        total = sum(lengths)
        require(total <= INPUT_BYTES)
        seed = db.execute(
            "SELECT " + _FIELDS + _JOIN + " AND m.conversation_sequence=1", args
        ).fetchone()
        require(seed is not None)
        decode_original(seed, registry, session, case_id, initial_command, snapshot)
    # Materialize at most one bounded scan; authorization remains with Cases.
    for lengths in rows[:SCAN_LIMIT]:
        sequence = integer(lengths[0])
        require(sequence == after + 1)
        require(all(type(n) is int and 0 < n <= LIMIT for n in lengths[1:]))
        size = sum(lengths[1:])
        if total + size > INPUT_BYTES and originals:
            break
        require(total + size <= INPUT_BYTES)
        row = db.execute(
            "SELECT " + _FIELDS + _JOIN + " AND m.conversation_sequence=%s", (*args, sequence)
        ).fetchone()
        require(row is not None)
        message, payload = decode_original(
            row, registry, session, case_id, initial_command, snapshot
        )
        originals.append((message, payload))
        after, total = sequence, total + size
    require(originals or after == snapshot[1])
    return snapshot, originals, after, after < snapshot[1]
