"""Opaque diagnostic extraction from the actual completed C10 attempt owner.

This participant neither issues a grant nor dispatches or completes verification.
Its current synthetic evidence cannot issue settings or cache capabilities.
"""

import hashlib
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from psycopg.pq import TransactionStatus

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import configuration_verification as verification
from ai_support.deployment_control.configuration_publication import _transaction
from ai_support.deployment_control.registry import _clock, _guard
from ai_support.model_configurations import qualification_probe
from ai_support.model_configurations.capability_records import (
    EVIDENCE_CLASS,
    MAX_BYTES,
    _hash,
    _material,
    _require,
    _usage,
    decode_capability_material,
)
from ai_support.model_configurations.qualification import PROFILE, _integer, _object, _text, _time
from ai_support.model_configurations.qualification_reader import (
    _original_authority,
    _read_retained_qualification,
)

_TOKEN = object()
_LIVE = set()


def _matches_selectors(attempt, identities):
    for key in ("operation_id", "verification_id", "reservation_id"):
        _require(_text(attempt[key]) == _text(identities[key]))


def _completion_current(completed, q, now):
    """Pure comparison only; the protected reader obtains both original inputs."""
    _require(type(completed) is verification.CompletedVerification)
    _require(completed.explicit_revocation is False)
    _require(completed.recovery_generation == q["authority"]["recovery_generation"])
    for left, right in (
        (q["grant"], completed.grant.record),
        (q["reservation"], completed.reservation),
        (q["completion"], completed.completion),
    ):
        _require(canonical_json(left) == canonical_json(right))
    _require(
        hashlib.sha256(completed.report_bytes).hexdigest() == q["completion"]["evidence_sha256"]
    )
    _require(
        now
        < min(
            _time(q["valid_until"]),
            _time(q["grant"]["expires_at"]),
            _time(q["grant"]["budget"]["deadline"]),
        )
    )


def _identities(owner, operation_id, verification_id, reservation_id):
    for value in (operation_id, verification_id, reservation_id):
        _text(value)
    _require(
        type(owner) is verification.VerificationAttemptOwner and owner in verification._ATTEMPTS
    )
    identities = {
        "deployment_id": owner._deployment_id,
        "environment_id": owner._environment_id,
        "operation_id": operation_id,
        "verification_id": verification_id,
        "reservation_id": reservation_id,
    }
    owner._identities(**identities)
    return identities


def _transaction_identity(owner):
    connection = owner._connection
    _require(
        not connection.closed and connection.info.transaction_status == TransactionStatus.INTRANS
    )
    row = connection.execute("SELECT pg_current_xact_id()::text").fetchone()
    _require(row is not None and type(row[0]) is str and bool(row[0]))
    return row[0]


def _current(owner, identities, transaction_id, operation, q):
    _identities(
        owner,
        identities["operation_id"],
        identities["verification_id"],
        identities["reservation_id"],
    )
    _require(_transaction_identity(owner) == transaction_id)
    owner._admit_current_operation(owner._connection)
    project = operation["context"]["project_revision"]
    admission = owner._admission
    actor = admission._domain.current_project_authority(
        owner._connection,
        project["tenant_id"],
        admission._session_hash,
        project["application_project_id"],
        content=True,
    )
    _original_authority(owner._connection, q, actor)
    _require(actor.current_session.principal_id == q["authority"]["principal_id"])
    _require(_clock(owner._connection) < _time(q["valid_until"]))


def _records(q, chosen, attempt, claim, claim_digest, report, transcript):
    """Pure projection of checked originals, never a public issuer seam."""
    project, connection, selected, base = (
        q[key] for key in ("project_revision", "connection_revision", "selected", "base")
    )
    manifest = chosen["manifest"]
    subject = {
        "schema_version": 1,
        "kind": "model_capability_subject",
        "qualification_profile": PROFILE,
        "tenant_id": project["tenant_id"],
        "application_project_id": project["application_project_id"],
        "deployment_id": q["deployment_id"],
        "environment_id": q["environment_id"],
        "configuration": {
            "configuration_id": project["configuration_id"],
            "revision": project["revision"],
            "candidate_digest": project["candidate_digest"],
        },
        "connection": {
            "connection_id": connection["connection_id"],
            "revision": connection["revision"],
            "owner_project_id": connection["application_project_id"],
            "credential_connection_id": connection["credential_connection_id"],
            "credential_generation": selected["credential_generation"],
            "grant_id": selected["connection_grant_id"],
            "grant_revision": selected["connection_grant_revision"],
        },
        "profile": {
            "provider_profile_id": project["settings"]["provider_profile_id"],
            "provider_revision": project["settings"]["provider_revision"],
            "model_profile_id": project["settings"]["model_profile_id"],
            "model_profile_digest": selected["model_profile_digest"],
            "model_id": chosen["model"]["model_id"],
            "protocol": chosen["model"]["protocol"],
            "effective_binding_sha256": project["source_pins"]["effective_binding_sha256"],
            **{
                key: selected[key]
                for key in (
                    "provider_binding_digest",
                    "authentication_profile_id",
                    "authentication_profile_digest",
                    "auth_profile",
                )
            },
        },
        "release": {
            **{
                key: base[key]
                for key in (
                    "release_manifest_digest",
                    "profile_sha256",
                    "schema_sha256",
                    "import_receipt_sha256",
                )
            },
            **{
                key: base["desired_revision"][key] for key in ("configuration_digest", "generation")
            },
            **{
                key: selected[key]
                for key in (
                    "wire_contract_id",
                    "wire_contract_digest",
                    "request_schema_sha256",
                    "event_schema_sha256",
                    "execution_policy_sha256",
                    "client_tool_manifest_sha256",
                    "runtime_lock_sha256",
                )
            },
            "declared_runtime_digest": selected["runtime_digest"],
            "adapter_digest": None,
            "serializer_digest": None,
        },
        "request": {
            "request_sha256": attempt["request_sha256"],
            "fixture_manifest_id": manifest["fixture_manifest_id"],
            "fixture_manifest_sha256": q["fixture_manifest_sha256"],
            "target_binding_id": manifest["target_binding_id"],
            "fixture_implementation_sha256": manifest["implementation_sha256"],
            "executor_implementation_sha256": manifest["executor_sha256"],
        },
    }
    _usage(report["usage"])
    observation = {
        "schema_version": 1,
        "kind": "model_capability_observation",
        "evidence_class": EVIDENCE_CLASS,
        "subject_digest": _hash(subject),
        "qualification_id": q["qualification_id"],
        "qualification_digest": _hash(q),
        **{
            key: attempt[key]
            for key in (
                "operation_id",
                "verification_id",
                "reservation_id",
                "attempt_id",
                "request_id",
            )
        },
        "completion_digest": q["completion"]["receipt_sha256"],
        "claim_digest": claim_digest,
        "verifier_report_digest": q["completion"]["evidence_sha256"],
        "executor_transcript_digest": q["executor_transcript_sha256"],
        "independent_observations_digest": q["independent_observations_sha256"],
        "verifier": {
            "profile": q["verification_rule_profile"],
            "version": 1,
            "implementation_sha256": q["verifier_implementation_sha256"],
        },
        "cases": [
            {
                "case_id": manifest["fixture_manifest_id"],
                "request_sha256": attempt["request_sha256"],
                "response_sha256": report["response_sha256"],
                "executor_report_sha256": q["executor_transcript_sha256"],
                "independent_report_sha256": q["independent_observations_sha256"],
            }
        ],
        "authority": q["authority"],
        "admitted_at": q["admitted_at"],
        "claimed_at": claim["claimed_at"],
        "started_at": q["started_at"],
        "finished_at": transcript["finished_at"],
        "verified_at": report["observed_at"],
        "completed_at": q["completed_at"],
        "execution_deadline": claim["execution_deadline"],
        "qualification_valid_until": q["valid_until"],
        "grant_expires_at": q["grant"]["expires_at"],
        "budget_deadline": q["grant"]["budget"]["deadline"],
        "valid_until": min(
            (q["valid_until"], q["grant"]["expires_at"], q["grant"]["budget"]["deadline"]),
            key=_time,
        ),
        "usage": report["usage"],
        "execution": {
            "allocation": None,
            "process_generation": None,
            "gateway_designation": None,
            "gateway_boot": None,
            "gateway_load": None,
        },
    }
    return _material(subject, observation)


def _read_original(owner, identities, transaction_id):
    connection = owner._connection
    _identities(
        owner,
        identities["operation_id"],
        identities["verification_id"],
        identities["reservation_id"],
    )
    _require(_transaction_identity(owner) == transaction_id)
    owner._admit_current_operation(connection)
    operation = owner.read_model_probe_operation(**identities)
    project = operation["context"]["project_revision"]
    attempt = _object(
        owner.read_model_probe_attempt(**identities),
        "attempt_id operation_id verification_id reservation_id request_id fixture_manifest_id target_binding_id request_sha256",
    )
    _matches_selectors(attempt, identities)
    plan = owner.read_model_probe_plan(**identities)
    chosen = qualification_probe.selected_probe_inputs(plan)
    _require(plan.selected_settings_bytes == canonical_json(project["settings"]))
    _guard(connection, identities["deployment_id"], identities["environment_id"])
    grant_ids = {
        key: identities[key] for key in ("deployment_id", "environment_id", "verification_id")
    }
    grant, state = verification._read_verification_grant(connection, **grant_ids)
    verification._current(connection, grant, state, _clock(connection), dispatch=False)
    _require(
        state["state"] == "completed"
        and type(state["settled_cost_microunits"]) is int
        and state["settled_cost_microunits"] == 0
    )
    _require(
        state["operation_id"] == identities["operation_id"]
        and state["attempt_id"] == attempt["attempt_id"]
    )
    _require(
        state["request_sha256"]
        == attempt["request_sha256"]
        == hashlib.sha256(plan.request_bytes).hexdigest()
    )
    claim_raw = state["claim_receipt"]
    _require(type(claim_raw) is bytes and 0 < len(claim_raw) <= MAX_BYTES)
    claim = _object(
        strict_json(claim_raw, max_bytes=MAX_BYTES),
        "schema_version attempt_id reservation claimed_at execution_deadline plan_sha256 grant_sha256",
    )
    _require(type(claim["schema_version"]) is int and claim["schema_version"] == 1)
    _require(canonical_json(claim) == claim_raw and claim["attempt_id"] == attempt["attempt_id"])
    _require(
        claim["plan_sha256"] == hashlib.sha256(owner._raw_plan).hexdigest()
        and claim["grant_sha256"] == grant.digest
    )
    expected_cutoff = min(
        _time(grant.record["grant"]["expires_at"]),
        _time(grant.record["grant"]["budget"]["deadline"]),
        _time(claim["claimed_at"])
        + timedelta(seconds=_integer(project["settings"]["deadline_seconds"])),
    )
    _require(_time(claim["execution_deadline"]) == expected_cutoff)
    completed = verification._read_completed_verification(
        connection, **grant_ids, reservation_id=identities["reservation_id"]
    )
    _integer(claim["reservation"]["reservation_revision"])
    _require(canonical_json(claim["reservation"]) == canonical_json(completed.reservation))
    row = connection.execute(
        "SELECT qualification_id FROM aep.project_model_qualifications WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (project["tenant_id"], project["application_project_id"], identities["operation_id"]),
    ).fetchone()
    _require(row is not None)
    retained = _read_retained_qualification(
        connection,
        deployment_id=identities["deployment_id"],
        environment_id=identities["environment_id"],
        qualification_id=row[0],
        tenant_id=project["tenant_id"],
        application_project_id=project["application_project_id"],
        configuration_id=project["configuration_id"],
        revision=project["revision"],
        candidate_digest=project["candidate_digest"],
    )
    q = retained.record
    _require(q["operation_id"] == identities["operation_id"])
    _require(
        q["fixture_manifest_sha256"] == hashlib.sha256(plan.fixture_manifest_bytes).hexdigest()
    )
    for name in ("project_revision", "connection_revision", "authority"):
        _require(canonical_json(q[name]) == canonical_json(operation["context"][name]))
    for left, right in ((q["base"], plan.imported.reference), (q["selected"], chosen["selected"])):
        _require(canonical_json(left) == canonical_json(right))
    _completion_current(completed, q, _clock(connection))
    _require(
        q["verifier_implementation_sha256"]
        == hashlib.sha256(Path(qualification_probe.__file__).read_bytes()).hexdigest()
    )
    report = _object(
        strict_json(completed.report_bytes, max_bytes=MAX_BYTES), " ".join(verification.REPORT_KEYS)
    )
    _require(canonical_json(report) == completed.report_bytes)
    _require(type(report["schema_version"]) is int and report["schema_version"] == 1)
    _require(
        type(report["observed_request_count"]) is int and report["observed_request_count"] == 1
    )
    _require(type(report["observed_effect_count"]) is int and report["observed_effect_count"] == 0)
    _require(
        report["profile"] == PROFILE
        and report["status"] == "succeeded"
        and report["blocking_codes"] == []
        and report["cleanup_status"] == "quiescent"
    )
    for name in (
        "operation_id",
        "verification_id",
        "reservation_id",
        "request_id",
        "fixture_manifest_id",
        "request_sha256",
    ):
        _require(report[name] == attempt[name])
    for left, right in (
        (report["executor_transcript_sha256"], q["executor_transcript_sha256"]),
        (report["independent_observations_sha256"], q["independent_observations_sha256"]),
        (report["model_profile_digest"], q["selected"]["model_profile_digest"]),
        (report["wire_contract_digest"], q["selected"]["wire_contract_digest"]),
    ):
        _require(left == right)
    raw = connection.execute(
        "SELECT transcript_bytes FROM aep.project_model_qualifications WHERE tenant_id=%s AND application_project_id=%s AND qualification_id=%s",
        (project["tenant_id"], project["application_project_id"], q["qualification_id"]),
    ).fetchone()
    _require(
        raw is not None
        and hashlib.sha256(bytes(raw[0])).hexdigest() == q["executor_transcript_sha256"]
    )
    transcript = strict_json(bytes(raw[0]), max_bytes=MAX_BYTES)
    _require(transcript["response_sha256"] == report["response_sha256"])
    result = _records(
        q, chosen, attempt, claim, hashlib.sha256(claim_raw).hexdigest(), report, transcript
    )
    _current(owner, identities, transaction_id, operation, q)
    # Re-read revocation/recovery after any authority wait; replay cannot extend expiry.
    fresh = verification._read_completed_verification(
        connection, **grant_ids, reservation_id=identities["reservation_id"]
    )
    _completion_current(fresh, q, _clock(connection))
    _require(
        fresh._completion_bytes == completed._completion_bytes
        and fresh.report_bytes == completed.report_bytes
    )
    _require(_clock(connection) < _time(result.record["observation"]["valid_until"]))
    return result


@dataclass(frozen=True, slots=True, repr=False, init=False)
class CurrentModelCapabilityOriginal:
    _owner: verification.VerificationAttemptOwner
    _connection: object
    _binding_bytes: bytes
    _identities_bytes: bytes
    _transaction_id: str
    _material_bytes: bytes
    _lifetime: object

    def __init__(self, token, owner, identities, transaction_id, material, lifetime):
        _require(token is _TOKEN and lifetime in _LIVE)
        for name, value in (
            ("_owner", owner),
            ("_connection", owner._connection),
            ("_binding_bytes", canonical_json(owner._binding)),
            ("_identities_bytes", canonical_json(identities)),
            ("_transaction_id", transaction_id),
            ("_material_bytes", material.canonical_bytes),
            ("_lifetime", lifetime),
        ):
            object.__setattr__(self, name, value)

    def __reduce__(self):
        raise TypeError("Current model capability original is not serializable")

    def recheck(self):
        _require(self._lifetime in _LIVE)
        _require(self._owner._connection is self._connection)
        _require(canonical_json(self._owner._binding) == self._binding_bytes)
        current = _read_original(
            self._owner, strict_json(self._identities_bytes), self._transaction_id
        )
        _require(current.canonical_bytes == self._material_bytes)
        return self

    @property
    def material(self):
        self.recheck()
        return decode_capability_material(self._material_bytes)


@contextmanager
def read_model_capability_original(owner, *, operation_id, verification_id, reservation_id):
    """Yield only within the genuine completed owner's protected transaction."""
    identities = _identities(owner, operation_id, verification_id, reservation_id)
    connection, binding = owner._connection, canonical_json(owner._binding)
    with _transaction(connection, strict_json(binding)):
        transaction_id = _transaction_identity(owner)
        material = _read_original(owner, identities, transaction_id)
        _require(owner._connection is connection and canonical_json(owner._binding) == binding)
        lifetime = object()
        _LIVE.add(lifetime)
        try:
            result = CurrentModelCapabilityOriginal(
                _TOKEN, owner, identities, transaction_id, material, lifetime
            )
            yield result
            result.recheck()
        finally:
            _LIVE.remove(lifetime)
