"""Authenticated fresh-consumption reader; historical bytes alone grant nothing."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control.configuration_evidence import _transaction
from ai_support.deployment_control.registry import _binding, _clock, _guard
from ai_support.model_configurations.qualification import (
    ModelQualification,
    _integer,
    _sha,
    _text,
    _time,
    decode_model_qualification,
)
from ai_support.model_configurations.qualification_publication import (
    PublisherAdmission,
    lock_model_heads,
    lock_project_authorities,
)


@dataclass(frozen=True, repr=False)
class RetainedModelQualification:
    qualification: ModelQualification
    approval_bytes: bytes

    @property
    def canonical_bytes(self):
        return self.qualification.canonical_bytes

    @property
    def digest(self):
        return self.qualification.digest

    @property
    def record(self):
        return self.qualification.record


def _original_authority(connection, q, current):
    p, a = q["project_revision"], q["authority"]
    row = connection.execute(
        "SELECT p.authorization_revision,p.access_state,p.identity_provider_id,i.revision,i.state "
        "FROM aep.principals p JOIN aep.identity_providers i "
        "ON i.tenant_id=p.tenant_id AND i.identity_provider_id=p.identity_provider_id "
        "WHERE p.tenant_id=%s AND p.principal_id=%s",
        (p["tenant_id"], a["principal_id"]),
    ).fetchone()
    if (
        row
        != (
            a["principal_revision"],
            "active",
            a["authentication_provider_id"],
            a["authentication_provider_revision"],
            "active",
        )
        or current.tenant_authorization_revision != a["tenant_revision"]
        or current.project_authorization_revision != a["project_revision"]
        or current.current_session.recovery_generation != a["recovery_generation"]
    ):
        raise ValueError("Model qualification authority changed")
    if (
        p["requires_credentials_manage"]
        and "project.credentials.manage" not in current.project_permissions
    ):
        raise ValueError("Model qualification authority denied")


def _mapping(q):
    p = q["project_revision"]
    return {
        "tenant_id": p["tenant_id"],
        "application_project_id": p["application_project_id"],
        "configuration_id": p["configuration_id"],
        "configuration_revision": p["revision"],
        "environment_id": p["environment_id"],
        "candidate_digest": p["candidate_digest"],
        "settings": p["settings"],
        "source_pins": p["source_pins"],
    }


def _read_retained_qualification(
    connection,
    *,
    deployment_id,
    environment_id,
    qualification_id,
    tenant_id,
    application_project_id,
    configuration_id,
    revision,
    candidate_digest,
):
    """Private SQL-only read after actual publisher/migration authentication."""
    row = connection.execute(
        "SELECT qualification_bytes,qualification_sha256,approval_bytes,request_bytes,response_bytes,"
        "transcript_bytes,observation_bytes,completion_sha256,valid_until "
        "FROM aep.project_model_qualifications WHERE tenant_id=%s AND application_project_id=%s "
        "AND qualification_id=%s AND deployment_id=%s AND environment_id=%s "
        "AND configuration_id=%s AND revision=%s",
        (
            tenant_id,
            application_project_id,
            qualification_id,
            deployment_id,
            environment_id,
            configuration_id,
            revision,
        ),
    ).fetchone()
    if row is None:
        raise ValueError("Model qualification unavailable")
    decoded = decode_model_qualification(bytes(row[0]))
    q, p = decoded.record, decoded.record["project_revision"]
    if (
        decoded.digest != row[1]
        or p["candidate_digest"] != candidate_digest
        or (
            p["tenant_id"],
            p["application_project_id"],
            p["configuration_id"],
            p["revision"],
            p["environment_id"],
        )
        != (tenant_id, application_project_id, configuration_id, revision, environment_id)
        or (q["deployment_id"], q["environment_id"], q["qualification_id"])
        != (deployment_id, environment_id, qualification_id)
        or q["status"] != "succeeded"
        or _time(q["valid_until"]) != row[8]
        or q["completion"]["receipt_sha256"] != row[7]
    ):
        raise ValueError("Model qualification differs")
    approval_bytes = bytes(row[2])
    approvals = strict_json(approval_bytes)
    ContractRegistry().validate("ModelConfigurationDraftApprovals", approvals)
    if (
        canonical_json(approvals) != approval_bytes
        or hashlib.sha256(approval_bytes).hexdigest() != p["source_pins"]["approval_policy_sha256"]
        or approvals["deployment_profile_sha256"] != p["source_pins"]["deployment_profile_sha256"]
    ):
        raise ValueError("Model qualification approvals differ")
    request, response, transcript, observations = (
        bytes(row[3]),
        row[4],
        bytes(row[5]),
        bytes(row[6]),
    )
    transcript_record = strict_json(transcript, max_bytes=65536)
    if (
        hashlib.sha256(transcript).hexdigest() != q["executor_transcript_sha256"]
        or hashlib.sha256(observations).hexdigest() != q["independent_observations_sha256"]
        or transcript_record["request_sha256"] != hashlib.sha256(request).hexdigest()
        or response is None
        or transcript_record["response_sha256"] != hashlib.sha256(bytes(response)).hexdigest()
    ):
        raise ValueError("Model qualification evidence differs")
    return RetainedModelQualification(decoded, approval_bytes)


def _read_current_qualification(
    connection,
    *,
    admission: PublisherAdmission,
    deployment_id,
    environment_id,
    qualification_id,
    tenant_id,
    application_project_id,
    configuration_id,
    revision,
    candidate_digest,
):
    # Imported lazily so the independently owned M34 dependency has one canonical owner.
    from ai_support.deployment_control.configuration_verification import (
        _read_completed_verification,
    )

    scopes = [(tenant_id, application_project_id)]
    authorities = lock_project_authorities(connection, admission, scopes)
    result = _read_retained_qualification(
        connection,
        deployment_id=deployment_id,
        environment_id=environment_id,
        qualification_id=qualification_id,
        tenant_id=tenant_id,
        application_project_id=application_project_id,
        configuration_id=configuration_id,
        revision=revision,
        candidate_digest=candidate_digest,
    )
    q = result.record
    _original_authority(connection, q, authorities[(tenant_id, application_project_id)])
    completed = _read_completed_verification(
        connection,
        deployment_id=deployment_id,
        environment_id=environment_id,
        verification_id=q["grant"]["verification_id"],
        reservation_id=q["reservation"]["reservation_id"],
    )
    if (
        completed.grant.canonical_bytes != canonical_json(q["grant"])
        or completed.grant.digest != q["grant_sha256"]
        or canonical_json(completed.reservation) != canonical_json(q["reservation"])
        or canonical_json(completed.completion) != canonical_json(q["completion"])
        or completed.explicit_revocation
        or completed.recovery_generation != q["authority"]["recovery_generation"]
        or hashlib.sha256(completed.report_bytes).hexdigest() != q["completion"]["evidence_sha256"]
    ):
        raise ValueError("Model qualification predecessor changed")
    return result


def _read_model_qualification(connection, **kwargs):
    result = _read_current_qualification(connection, **kwargs)
    q = result.record
    heads = lock_model_heads(connection, [_mapping(q)])
    p = q["project_revision"]
    key = (p["tenant_id"], p["application_project_id"], p["configuration_id"])
    if heads[key]["revision"] != p["revision"]:
        raise ValueError("Model qualification candidate changed")
    if _clock(connection) >= _time(q["valid_until"]):
        raise ValueError("Model qualification expired")
    lock_project_authorities(
        connection, kwargs["admission"], [(p["tenant_id"], p["application_project_id"])]
    )
    if _clock(connection) >= _time(q["valid_until"]):
        raise ValueError("Model qualification expired")
    return result


def _read_active_model_qualification(connection, **kwargs):
    """Historical Q is usable only for the exact actual active predecessor entry."""
    from ai_support.deployment_control.configuration_publication import _read_active_configuration
    from ai_support.model_gateway.publication import _active_model_scopes

    scope = {key: kwargs[key] for key in ("deployment_id", "environment_id")}
    active = _read_active_configuration(connection, **scope)
    key = tuple(
        kwargs[name] for name in ("tenant_id", "application_project_id", "configuration_id")
    )
    entries = (
        [
            entry
            for entry in active.project_model_publications
            if tuple(
                entry[name] for name in ("tenant_id", "application_project_id", "configuration_id")
            )
            == key
        ]
        if active
        else []
    )
    if len(entries) != 1 or key not in _active_model_scopes(connection, **scope):
        raise ValueError("Active qualification predecessor unavailable")
    entry = entries[0]
    if (
        entry["qualification_record_id"] != kwargs["qualification_id"]
        or entry["configuration_revision"] != kwargs["revision"]
        or entry["candidate_digest"] != kwargs["candidate_digest"]
    ):
        raise ValueError("Active qualification predecessor differs")
    result = _read_current_qualification(connection, **kwargs)
    if result.digest != entry["qualification_digest"]:
        raise ValueError("Active qualification digest differs")
    heads = lock_model_heads(connection, [entry])
    if heads[key]["active_revision"] != entry["configuration_revision"]:
        raise ValueError("Active qualification association differs")
    return result


def read_model_qualification(
    connection,
    binding,
    *,
    admission: PublisherAdmission,
    deployment_id,
    environment_id,
    qualification_id,
    tenant_id,
    application_project_id,
    configuration_id,
    revision,
    candidate_digest,
):
    for value in (
        deployment_id,
        environment_id,
        qualification_id,
        tenant_id,
        application_project_id,
        configuration_id,
    ):
        _text(value)
    _integer(revision)
    _sha(candidate_digest)
    with _transaction(connection, _binding(binding)):
        # Current project guard precedes the deployment and model locks.
        lock_project_authorities(connection, admission, [(tenant_id, application_project_id)])
        _guard(connection, deployment_id, environment_id)
        return _read_model_qualification(
            connection,
            admission=admission,
            deployment_id=deployment_id,
            environment_id=environment_id,
            qualification_id=qualification_id,
            tenant_id=tenant_id,
            application_project_id=application_project_id,
            configuration_id=configuration_id,
            revision=revision,
            candidate_digest=candidate_digest,
        )
