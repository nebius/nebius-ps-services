"""Read existing application projections without choosing or applying outcomes."""

import copy
import hashlib

from ai_support.cases.authority import LIMIT, require
from ai_support.cases.contracts import MAX_INTEGER
from ai_support.contracts import canonical_json


def read_projection(db, registry, session, initial, command):
    """Return one committed M30/M33 snapshot after the caller authorizes access.

    The existing deferred storage constraints own receipt/transition/Event
    consistency. A single nonlocking SELECT keeps the head and selected immutable
    projection in the same PostgreSQL snapshot, including concurrent application.
    Current identity, source/audience checks and cursor issuance stay with Cases.
    """
    rows = db.execute(
        "SELECT h.generation,h.workflow_binding_id,h.command_id,h.projection_version,"
        "h.event_sequence,p.record,p.canonical_bytes,p.record_digest "
        "FROM aep.case_application_heads h LEFT JOIN aep.case_projections p "
        "ON p.tenant_id=h.tenant_id AND p.application_project_id=h.application_project_id "
        "AND p.case_id=h.case_id AND p.generation=h.generation "
        "AND p.workflow_binding_id=h.workflow_binding_id "
        "AND p.projection_version=h.projection_version "
        "WHERE h.tenant_id=%s AND h.application_project_id=%s AND h.case_id=%s LIMIT 2",
        (
            session["tenant_id"],
            session["project_permissions"]["application_project_id"],
            initial["case_id"],
        ),
    ).fetchall()
    require(len(rows) <= 1)
    if not rows:
        return copy.deepcopy(initial)
    generation, binding, origin, version, event_sequence, record, raw, digest = rows[0]
    require(type(generation) is int and generation == initial["generation"] == 1)
    require(binding == command["workflow_binding_id"] and origin == command["command_id"])
    require(type(version) is int and 0 <= version <= MAX_INTEGER)
    require(type(event_sequence) is int and event_sequence == version)
    if version == 0:
        require(record is None and raw is None and digest is None)
        return copy.deepcopy(initial)
    require(isinstance(raw, (bytes, memoryview)))
    raw = bytes(raw)
    require(0 < len(raw) <= LIMIT and canonical_json(record) == raw)
    require(hashlib.sha256(raw).hexdigest() == digest)
    registry.validate("Case", record)
    require(
        all(
            record[key] == initial[key]
            for key in ("case_id", "application_project_id", "generation")
        )
        and record["projection_version"] == version
    )
    return copy.deepcopy(record)
