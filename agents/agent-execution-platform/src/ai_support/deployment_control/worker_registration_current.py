"""Transaction-local mTLS reader; retained records alone never grant authority."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta

import psycopg
from psycopg.pq import TransactionStatus

from ai_support.db.binding import check_identity

from . import current_worker_registration_records as records
from . import registry
from .current_worker_inputs import parse_worker_inputs
from .current_worker_purposes import INITIAL_CREATE
from .inputs import identity
from .transport import peer_from_scope


@dataclass(frozen=True, slots=True, repr=False)
class CurrentWorker:
    registration_id: str
    revision: int
    certificate_sha256: str
    certificate_not_before: datetime
    certificate_not_after: datetime
    expires_at: datetime
    enrollment_bytes: bytes
    enrollment_sha256: str
    service_role: str = "asa-case-worker"
    audience: str = "asa-case-application"
    operation: str = "commit_initial_create"


def _require(value):
    if not value:
        raise ValueError("Current worker registration unavailable")


def binding_record(row):
    """Validate immutable joins. This internal parser returns data, not authority."""
    (
        registration_id,
        fingerprint,
        deployment,
        environment,
        role,
        instance,
        revision,
        not_before,
        not_after,
        registered,
        expires,
        revoked,
        tenant,
        project,
        enrollment_record,
        enrollment,
        enrollment_sha,
        evidence_record,
        evidence,
        evidence_sha,
    ) = row
    enrollment, evidence = bytes(enrollment), bytes(evidence)
    selected = records.parse_enrollment(enrollment)
    proof = records.parse_evidence(evidence, enrollment=enrollment)
    expected = parse_worker_inputs(enrollment)
    _require(selected.sha256 == enrollment_sha and proof.sha256 == evidence_sha)
    _require(selected.as_dict() == enrollment_record and proof.as_dict() == evidence_record)
    _require(
        (registration_id, deployment, environment, instance, tenant, project, expires)
        == (
            expected.registration_id,
            expected.deployment_id,
            expected.environment_id,
            expected.pod.uid,
            expected.tenant_id,
            expected.application_project_id,
            expected.expires_at,
        )
    )
    _require(role == "asa-case-worker" and fingerprint == proof.as_dict()["certificate_sha256"])
    _require(not_before <= registered < expires <= not_after)
    _require(expires <= registered + timedelta(hours=24))
    for name in ("worker_after", "installer_observation"):
        observation = proof.as_dict()[name]
        completed = datetime.fromisoformat(observation["completed_at"].replace("Z", "+00:00"))
        ended = datetime.fromisoformat(observation["expires_at"].replace("Z", "+00:00"))
        _require(completed <= registered < min(ended, completed + timedelta(seconds=10)))
    _require((revision == 1 and revoked is None) or (revision == 2 and revoked is not None))
    return selected, proof


SELECT_BINDING = (
    "SELECT r.registration_id,r.certificate_sha256,r.deployment_id,r.environment_id,"
    "r.service_role,r.instance_id,r.revision,r.certificate_not_before,r.certificate_not_after,"
    "r.registered_at,r.expires_at,r.revoked_at,b.tenant_id,b.application_project_id,"
    "b.enrollment_record,b.enrollment_bytes,b.enrollment_sha256,"
    "b.evidence_record,b.evidence_bytes,b.evidence_sha256 "
    "FROM aep.lifecycle_registrations r JOIN aep.case_worker_bindings b USING(registration_id) "
)


def read_current_worker(connection, scope, *, binding, deployment_id, environment_id):
    """Read only inside the caller transaction; the guard lasts until it ends."""
    try:
        _require(connection.info.transaction_status == TransactionStatus.INTRANS)
        _require(connection.execute("SHOW transaction_isolation").fetchone() == ("read committed",))
        checked = registry._binding(binding)
        deployment, environment = identity(deployment_id), identity(environment_id)
        peer = peer_from_scope(scope)
        check_identity(connection, checked, "runtime")
        registry._guard(connection, deployment, environment)
        row = connection.execute(
            SELECT_BINDING + "WHERE r.certificate_sha256=%s AND r.deployment_id=%s "
            "AND r.environment_id=%s",
            (peer.fingerprint, deployment, environment),
        ).fetchone()
        _require(row is not None)
        selected, _ = binding_record(row)
        # Registration reconciliation accepts two purposes. This existing reader
        # remains strictly initial-create-only and grants no message authority.
        _require(parse_worker_inputs(selected.canonical_bytes).purpose == INITIAL_CREATE)
        now = registry._clock(connection)
        _require(row[6] == 1 and row[11] is None)
        _require(row[7:9] == (peer.not_before, peer.not_after))
        _require(peer.not_before <= now < min(peer.not_after, row[10]))
        return CurrentWorker(
            row[0],
            row[6],
            peer.fingerprint,
            peer.not_before,
            peer.not_after,
            row[10],
            selected.canonical_bytes,
            hashlib.sha256(selected.canonical_bytes).hexdigest(),
        )
    except (psycopg.Error, ValueError, TypeError, KeyError, OverflowError):
        raise ValueError("Current worker registration unavailable") from None
