"""Scoped model-operation admission and protected qualification persistence."""

from __future__ import annotations

import hashlib
from dataclasses import asdict
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain import COOKIE, fail, identifier
from ai_support.model_configurations.policy import (
    candidate_digest,
    digest,
    resolve_settings,
    source_pins,
)
from ai_support.model_configurations.qualification import _integer, _sha, _text
from ai_support.security import digest as session_digest


def reconstruct_approvals(snapshot: bytes, expected_digest: str) -> bytes:
    """Losslessly recover the original canonical document, never selected-only rows."""
    value = strict_json(snapshot)
    if type(value) is not dict or set(value) != {
        "approval_policy_sha256",
        "deployment_profile_sha256",
        "admitted",
    }:
        raise ValueError("Original model approvals unavailable")
    rows = value["admitted"]
    if type(rows) is not list or not 1 <= len(rows) <= 256:
        raise ValueError("Original model approvals unavailable")
    approvals = []
    for row in rows:
        if type(row) is not dict or set(row) != {
            "approval",
            "provider_revision",
            "limits",
            "service_binding_sha256",
        }:
            raise ValueError("Original model approvals unavailable")
        approvals.append(row["approval"])
    document = {
        "deployment_profile_sha256": value["deployment_profile_sha256"],
        "approvals": approvals,
    }
    ContractRegistry().validate("ModelConfigurationDraftApprovals", document)
    raw = canonical_json(document)
    if digest(document) != value["approval_policy_sha256"] or digest(document) != expected_digest:
        raise ValueError("Original model approvals differ")
    return raw


def authority_record(authority) -> dict[str, Any]:
    current = authority.current_session
    return {
        "principal_id": current.principal_id,
        "principal_revision": current.authorization_revision,
        "tenant_revision": authority.tenant_authorization_revision,
        "project_revision": authority.project_authorization_revision,
        "authentication_provider_id": current.provider_id,
        "authentication_provider_revision": current.provider_revision,
        "recovery_generation": current.recovery_generation,
    }


def capture_candidate(service, identity: str, value: dict) -> dict:
    """Read exact immutable scope, then connection before model, and recheck CAS."""
    _text(identity)
    _integer(value["expected_revision"])
    _sha(value["candidate_digest"])
    row = service.db.execute(
        "SELECT h.environment_id,r.settings FROM aep.project_model_configurations h "
        "JOIN aep.project_model_revisions r USING(tenant_id,application_project_id,configuration_id,revision) "
        "WHERE h.tenant_id=%s AND h.application_project_id=%s AND h.configuration_id=%s",
        (service.tenant, service.project, identity),
    ).fetchone()
    if row is None:
        fail(404)
    environment, settings = row
    connection = service.connection(settings, environment)
    head = service.db.execute(
        "SELECT revision,environment_id,credential_generation,state FROM aep.project_model_configurations "
        "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s FOR UPDATE",
        (service.tenant, service.project, identity),
    ).fetchone()
    if head is None:
        fail(404)
    if head[0] != value["expected_revision"] or head[1] != environment:
        fail(409)
    if head[3] in ("disabled", "revoked"):
        fail(409)
    original = service.db.execute(
        "SELECT settings,candidate_digest,source_pins,requires_credentials_manage,connection_id,connection_revision "
        "FROM aep.project_model_revisions WHERE tenant_id=%s AND application_project_id=%s "
        "AND configuration_id=%s AND revision=%s",
        (service.tenant, service.project, identity, head[0]),
    ).fetchone()
    if original is None:
        raise ValueError("Model candidate unavailable")
    if original[0] != settings or original[1] != value["candidate_digest"]:
        fail(409)
    if original[3]:
        service.require("project.credentials.manage")
    policy, binding = resolve_settings(
        service.approvals,
        settings,
        tenant=service.tenant,
        project=service.project,
        environment=environment,
    )
    pins = source_pins(
        policy,
        tenant=service.tenant,
        project=service.project,
        environment=environment,
        settings=settings,
        connection=connection,
        binding_digest=binding,
    )
    if (
        pins != original[2]
        or connection[0] != original[5]
        or settings["connection_id"] != original[4]
        or candidate_digest(
            tenant=service.tenant,
            project=service.project,
            environment=environment,
            settings=settings,
            pins=pins,
        )
        != original[1]
    ):
        fail(409)
    if head[2] is not None or settings["connection_grant_id"] is not None:
        fail(422)
    return {
        "approval_document": strict_json(
            reconstruct_approvals(service.approvals, pins["approval_policy_sha256"])
        ),
        "project_revision": {
            "tenant_id": service.tenant,
            "application_project_id": service.project,
            "environment_id": environment,
            "configuration_id": identity,
            "revision": head[0],
            "settings": settings,
            "candidate_digest": original[1],
            "source_pins": pins,
            "connection_id": original[4],
            "connection_revision": original[5],
            "requires_credentials_manage": original[3],
        },
        "connection_revision": {
            "tenant_id": service.tenant,
            "application_project_id": service.project,
            "connection_id": settings["connection_id"],
            "revision": connection[0],
            "settings": connection[1],
            "candidate_digest": digest(connection[1]),
            "credential_connection_id": connection[2],
        },
    }


class ModelOperations:
    def __init__(self, service, request):
        self.service, self.request = service, request

    def authorize(self, record):
        service = self.service
        service.require("project.models.manage")
        row = service.db.execute(
            "SELECT principal_id,kind FROM aep.project_model_operations WHERE tenant_id=%s "
            "AND application_project_id=%s AND operation_id=%s",
            (service.tenant, service.project, record["operation_id"]),
        ).fetchone()
        if row is None or row[0] != service.session["principal_id"]:
            fail(404)
        if row[1] == "disable":
            from ai_support.model_configurations.disablement import current_disablement_authority

            current = current_disablement_authority(
                service, session_digest(self.request.cookies.get(COOKIE, ""))
            )
            if (
                "project.models.manage" not in current.project_permissions
                or current.current_session.principal_id != row[0]
            ):
                fail(403)
            original = service.db.execute(
                "SELECT candidate_digest FROM aep.project_model_revisions WHERE tenant_id=%s "
                "AND application_project_id=%s AND configuration_id=%s AND revision=%s",
                (service.tenant, service.project, record["configuration_id"], record["revision"]),
            ).fetchone()
            if (
                original is None
                or original[0] != record["candidate_digest"]
                or record["kind"] != "disable"
            ):
                raise ValueError("Model disablement receipt differs")
            return
        service.authorize_result(record)

    def get(self, identity):
        service = self.service
        service.require("project.models.manage")
        _text(identity)
        row = service.db.execute(
            "SELECT record FROM aep.project_model_operations WHERE tenant_id=%s "
            "AND application_project_id=%s AND operation_id=%s",
            (service.tenant, service.project, identity),
        ).fetchone()
        if row is None:
            fail(404)
        self.authorize(row[0])
        return row[0]

    def admit(self, kind, identity, command, *, relay=None):
        """The availability branch admits work only; it never grants a send or Q."""
        service = self.service
        service.require("project.models.manage")
        if kind == "disable":
            from ai_support.model_configurations.disablement import disable_configuration

            return disable_configuration(service, self.request, identity, command)
        if kind not in ("validate", "probe"):
            raise ValueError("Unknown model operation")
        available = False
        if kind == "probe" and relay is not None:
            from ai_support.model_configurations.qualification_relay import QualificationRelay

            if type(relay) is not QualificationRelay:
                raise ValueError("Invalid model qualification relay")
            available = True
        captured = capture_candidate(service, identity, command)
        p = captured["project_revision"]
        session_hash = session_digest(self.request.cookies.get(COOKIE, ""))
        authority = service.domain.current_project_authority(
            service.db, service.tenant, session_hash, service.project, content=True
        )
        if "project.models.manage" not in authority.project_permissions:
            fail(403)
        if (
            p["requires_credentials_manage"]
            and "project.credentials.manage" not in authority.project_permissions
        ):
            fail(403)
        captured["authority"] = authority_record(authority)
        now = service.db.execute("SELECT clock_timestamp()").fetchone()[0]
        operation_id = identifier()
        record = {
            "operation_id": operation_id,
            "tenant_id": service.tenant,
            "application_project_id": service.project,
            "configuration_id": identity,
            "revision": p["revision"],
            "candidate_digest": p["candidate_digest"],
            "kind": kind,
            "state": "succeeded" if kind == "validate" else "accepted" if available else "failed",
            "blocking_codes": []
            if kind == "validate" or available
            else ["qualification_unavailable"],
            "created_at": now.isoformat(),
        }
        captured["admitted_at"] = record["created_at"]
        service.domain.registry.validate("ProjectModelOperation", record)
        raw = canonical_json(captured)
        if len(raw) > 256 * 1024:
            fail(413)
        service.db.execute(
            "INSERT INTO aep.project_model_operations "
            "(tenant_id,application_project_id,configuration_id,revision,operation_id,candidate_digest,"
            "principal_id,session_hash,environment_id,kind,state,context_bytes,record) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                service.tenant,
                service.project,
                identity,
                p["revision"],
                operation_id,
                p["candidate_digest"],
                authority.current_session.principal_id,
                session_hash,
                p["environment_id"],
                kind,
                record["state"],
                raw,
                Jsonb(record),
            ),
        )
        # The model head/settings/active pointer are untouched by operation admission.
        return 202, record, service.location("operations") + "/" + operation_id


def operation_context(raw: bytes) -> dict:
    value = strict_json(raw, max_bytes=256 * 1024)
    if type(value) is not dict or set(value) != {
        "project_revision",
        "connection_revision",
        "authority",
        "admitted_at",
        "approval_document",
    }:
        raise ValueError("Model operation context rejected")
    if canonical_json(value) != raw:
        raise ValueError("Model operation context rejected")
    return value


def _read_probe_operation(
    connection, *, admission, tenant_id, application_project_id, operation_id
):
    """Read original admitted intent under current actor rights in an owned transaction.

    This SQL-only seam neither creates an operation nor grants a provider send.
    The protected C10 caller must authenticate its migration connection and own
    the transaction before calling it, before taking the deployment guard.
    """
    from ai_support.model_configurations.qualification_publication import lock_project_authorities

    authority = lock_project_authorities(
        connection, admission, [(tenant_id, application_project_id)]
    )[(tenant_id, application_project_id)]
    row = connection.execute(
        "SELECT principal_id,context_bytes,record FROM aep.project_model_operations "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (_text(tenant_id), _text(application_project_id), _text(operation_id)),
    ).fetchone()
    if row is None or row[0] != authority.current_session.principal_id:
        fail(404)
    context = operation_context(bytes(row[1]))
    project = context["project_revision"]
    record = strict_json(canonical_json(row[2]))
    ContractRegistry().validate("ProjectModelOperation", record)
    if (
        record["tenant_id"] != tenant_id
        or record["application_project_id"] != application_project_id
        or record["operation_id"] != operation_id
        or record["kind"] != "probe"
        or record["configuration_id"] != project["configuration_id"]
        or record["revision"] != project["revision"]
        or record["candidate_digest"] != project["candidate_digest"]
        or project["tenant_id"] != tenant_id
        or project["application_project_id"] != application_project_id
    ):
        raise ValueError("Model operation identity differs")
    if (
        project["requires_credentials_manage"]
        and "project.credentials.manage" not in authority.project_permissions
    ):
        fail(403)
    return {"record": record, "context": context}


def recheck_probe_candidate(connection, *, admission, operation):
    """Recheck original fences after deployment guard; connection precedes model."""
    from ai_support.model_configurations.qualification_publication import lock_model_heads
    from ai_support.model_configurations.qualification_reader import _mapping, _original_authority

    captured = operation["context"]
    project = captured["project_revision"]
    # Re-resolve directly without introducing a later tenant lock acquisition.
    authority = admission._domain.current_project_authority(
        connection,
        project["tenant_id"],
        admission._session_hash,
        project["application_project_id"],
        content=True,
    )
    if (
        "project.models.manage" not in authority.project_permissions
        or authority.current_session.principal_id != captured["authority"]["principal_id"]
    ):
        fail(403)
    _original_authority(connection, captured, authority)
    heads = lock_model_heads(connection, [_mapping(captured)])
    key = (project["tenant_id"], project["application_project_id"], project["configuration_id"])
    if heads[key]["revision"] != project["revision"]:
        fail(409)
    original = connection.execute(
        "SELECT settings,credential_connection_id,candidate_digest FROM aep.model_connection_revisions "
        "WHERE tenant_id=%s AND owner_key=%s AND connection_id=%s AND revision=%s",
        (key[0], key[1], project["connection_id"], project["connection_revision"]),
    ).fetchone()
    expected = captured["connection_revision"]
    if (
        original is None
        or canonical_json(original[0]) != canonical_json(expected["settings"])
        or original[1] != expected["credential_connection_id"]
        or original[2] != expected["candidate_digest"]
        or original[0]["provider_metadata"]["kind"] != "self_hosted"
    ):
        fail(409)
    return captured


def _claim_probe_operation(connection, *, admission, operation):
    """M35 status follows the same transaction as the genuine M34 send claim."""
    p = operation["context"]["project_revision"]
    row = connection.execute(
        "SELECT state,context_bytes,record,send_claimed_at FROM aep.project_model_operations "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s FOR UPDATE",
        (p["tenant_id"], p["application_project_id"], operation["record"]["operation_id"]),
    ).fetchone()
    if (
        row is None
        or row[0] != "accepted"
        or row[3] is not None
        or bytes(row[1]) != canonical_json(operation["context"])
    ):
        raise ValueError("Model operation already claimed or changed")
    recheck_probe_candidate(connection, admission=admission, operation=operation)
    record = {**row[2], "state": "running", "blocking_codes": []}
    connection.execute(
        "UPDATE aep.project_model_operations SET state='running',record=%s,send_claimed_at=clock_timestamp() "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (Jsonb(record), p["tenant_id"], p["application_project_id"], record["operation_id"]),
    )


def _mark_probe_unknown(connection, *, operation):
    p = operation["context"]["project_revision"]
    row = connection.execute(
        "SELECT state,record FROM aep.project_model_operations WHERE tenant_id=%s "
        "AND application_project_id=%s AND operation_id=%s FOR UPDATE",
        (p["tenant_id"], p["application_project_id"], operation["record"]["operation_id"]),
    ).fetchone()
    if row is None or row[0] not in ("running", "reconciliation_required"):
        raise ValueError("Model operation reconciliation unavailable")
    if row[0] == "running":
        record = {
            **row[1],
            "state": "reconciliation_required",
            "blocking_codes": ["qualification_unavailable"],
        }
        connection.execute(
            "UPDATE aep.project_model_operations SET state='reconciliation_required',record=%s "
            "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
            (Jsonb(record), p["tenant_id"], p["application_project_id"], record["operation_id"]),
        )


def _recheck_probe_actor(connection, *, admission, operation):
    """Current actor rights after waits, without a new tenant/model lock or fresh-use test."""
    from ai_support.domain import Domain
    from ai_support.model_configurations.qualification_publication import PublisherAdmission, _scope

    p = operation["context"]["project_revision"]
    if (
        type(admission) is not PublisherAdmission
        or type(admission._domain) is not Domain
        or admission._tenant != p["tenant_id"]
        or operation["record"]["kind"] != "probe"
    ):
        raise ValueError("Model operation refusal authority unavailable")
    _scope(connection, p["tenant_id"], p["application_project_id"])

    authority = admission._domain.current_project_authority(
        connection,
        p["tenant_id"],
        admission._session_hash,
        p["application_project_id"],
        content=True,
    )
    if (
        authority.current_session.principal_id != operation["context"]["authority"]["principal_id"]
        or "project.models.manage" not in authority.project_permissions
        or (
            p["requires_credentials_manage"]
            and "project.credentials.manage" not in authority.project_permissions
        )
    ):
        fail(403)


def _fail_probe_preclaim(connection, *, admission, operation):
    """Persist fixed unavailable refusal before any send claim; caller owns SQL transaction."""
    p = operation["context"]["project_revision"]
    _recheck_probe_actor(connection, admission=admission, operation=operation)
    row = connection.execute(
        "SELECT state,context_bytes,record,send_claimed_at FROM aep.project_model_operations "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s FOR UPDATE",
        (p["tenant_id"], p["application_project_id"], operation["record"]["operation_id"]),
    ).fetchone()
    if (
        row is None
        or row[3] is not None
        or bytes(row[1]) != canonical_json(operation["context"])
        or canonical_json({k: v for k, v in row[2].items() if k not in ("state", "blocking_codes")})
        != canonical_json(
            {k: v for k, v in operation["record"].items() if k not in ("state", "blocking_codes")}
        )
    ):
        raise ValueError("Model operation refusal context changed or already claimed")
    _recheck_probe_actor(connection, admission=admission, operation=operation)
    record = {**row[2], "state": "failed", "blocking_codes": ["qualification_unavailable"]}
    ContractRegistry().validate("ProjectModelOperation", record)
    if row[0] == "failed" and canonical_json(row[2]) == canonical_json(record):
        return record
    if row[0] != "accepted":
        raise ValueError("Model operation refusal is not preclaim")
    connection.execute(
        "UPDATE aep.project_model_operations SET state='failed',record=%s "
        "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
        (Jsonb(record), p["tenant_id"], p["application_project_id"], record["operation_id"]),
    )
    _recheck_probe_actor(connection, admission=admission, operation=operation)
    return record


def _qualification_record(*, operation, plan, completed, raw, observations):
    """Construct canonical Q from owner records; this pure constructor grants nothing."""
    from ai_support.model_configurations.qualification import (
        PROFILE,
        _hash,
        _time,
        decode_model_qualification,
    )
    from ai_support.model_configurations.qualification_probe import selected_probe_inputs

    context = operation["context"]
    report = strict_json(completed.report_bytes)
    transcript = strict_json(raw.executor_transcript_bytes)
    selected = selected_probe_inputs(plan)
    approval_bytes = canonical_json(context["approval_document"])
    ContractRegistry().validate("ModelConfigurationDraftApprovals", context["approval_document"])
    if (
        plan.selected_settings_bytes != canonical_json(context["project_revision"]["settings"])
        or hashlib.sha256(approval_bytes).hexdigest()
        != context["project_revision"]["source_pins"]["approval_policy_sha256"]
    ):
        raise ValueError("Model qualification original settings or approval differs")
    grant = completed.grant.record
    record = {
        "schema_version": 1,
        "qualification_profile": PROFILE,
        "operation_id": operation["record"]["operation_id"],
        "deployment_id": grant["deployment_id"],
        "environment_id": grant["environment_id"],
        "project_revision": context["project_revision"],
        "connection_revision": context["connection_revision"],
        "selected": selected["selected"],
        "base": plan.imported.reference,
        "grant": grant,
        "grant_sha256": completed.grant.digest,
        "fixture_manifest_sha256": hashlib.sha256(plan.fixture_manifest_bytes).hexdigest(),
        "target_scope_id": selected["manifest"]["target_scope_id"],
        "reservation": completed.reservation,
        "completion": completed.completion,
        "authority": context["authority"],
        "executor_transcript_sha256": hashlib.sha256(raw.executor_transcript_bytes).hexdigest(),
        "independent_observations_sha256": hashlib.sha256(observations).hexdigest(),
        "verification_rule_profile": PROFILE,
        "verifier_implementation_sha256": hashlib.sha256(
            Path(__file__).with_name("qualification_probe.py").read_bytes()
        ).hexdigest(),
        "status": report["status"],
        "blocking_codes": report["blocking_codes"],
        "admitted_at": context["admitted_at"],
        "started_at": transcript["started_at"],
        "completed_at": completed.completion["completed_at"],
        "valid_until": min((grant["expires_at"], grant["budget"]["deadline"]), key=_time),
        "cleanup_status": report["cleanup_status"],
    }
    record["qualification_id"] = "pmq:" + _hash(
        {
            "profile": PROFILE,
            "operation_id": record["operation_id"],
            "completion_receipt_sha256": completed.completion["receipt_sha256"],
        }
    )
    if (
        report["operation_id"] != record["operation_id"]
        or report["executor_transcript_sha256"] != record["executor_transcript_sha256"]
        or report["independent_observations_sha256"] != record["independent_observations_sha256"]
        or hashlib.sha256(completed.report_bytes).hexdigest()
        != completed.completion["evidence_sha256"]
        or report["request_sha256"] != hashlib.sha256(raw.request_bytes).hexdigest()
        or raw.response_bytes is None
        or report["response_sha256"] != hashlib.sha256(raw.response_bytes).hexdigest()
    ):
        raise ValueError("Model qualification completion evidence differs")
    return decode_model_qualification(canonical_json(record))


def record_model_qualification(
    connection,
    binding,
    *,
    owner,
    deployment_id,
    environment_id,
    verification_id,
    reservation_id,
    operation_id,
):
    """Retain Q from the actual completed C10 operation, never a supplied result."""
    from ai_support.deployment_control.configuration_publication import _transaction
    from ai_support.deployment_control.configuration_verification import (
        VerificationAttemptOwner,
        _read_completed_verification,
    )
    from ai_support.deployment_control.registry import _clock, _guard
    from ai_support.model_configurations.qualification import _time

    if (
        type(owner) is not VerificationAttemptOwner
        or owner._connection is not connection
        or owner._binding != binding
    ):
        raise ValueError("Model qualification owner unavailable")
    identities = dict(
        deployment_id=deployment_id,
        environment_id=environment_id,
        verification_id=verification_id,
        reservation_id=reservation_id,
        operation_id=operation_id,
    )
    original = owner.read_model_probe_operation(**identities)
    project = original["context"]["project_revision"]
    scope = dict(
        tenant_id=project["tenant_id"],
        application_project_id=project["application_project_id"],
        operation_id=operation_id,
    )

    def replay(operation):
        from ai_support.model_configurations.qualification import decode_model_qualification

        _recheck_probe_actor(connection, admission=owner._admission, operation=operation)
        existing = connection.execute(
            "SELECT qualification_bytes,qualification_sha256 FROM aep.project_model_qualifications "
            "WHERE tenant_id=%s AND application_project_id=%s AND operation_id=%s",
            (project["tenant_id"], project["application_project_id"], operation_id),
        ).fetchone()
        if existing is None:
            return None
        retained = decode_model_qualification(bytes(existing[0]))
        retained_project = retained.record["project_revision"]
        if (
            retained.digest != existing[1]
            or retained.record["deployment_id"] != deployment_id
            or retained.record["environment_id"] != environment_id
            or retained.record["operation_id"] != operation_id
            or retained.record["grant"]["verification_id"] != verification_id
            or retained.record["reservation"]["reservation_id"] != reservation_id
            or canonical_json(retained_project) != canonical_json(project)
        ):
            raise ValueError("Model qualification replay differs")
        return retained

    with _transaction(connection, binding):
        operation = _read_probe_operation(connection, admission=owner._admission, **scope)
        _guard(connection, deployment_id, environment_id)
        existing = replay(operation)
        if existing is not None:
            return existing
    # Live observation retrieval is outside SQL; no target or child can remain active.
    plan = owner.read_model_probe_plan(**identities)
    raw, lifecycle = owner.read_model_probe_evidence(**identities)
    observations = canonical_json(
        {"target": strict_json(raw.target_observation_bytes), "lifecycle": asdict(lifecycle)}
    )
    with _transaction(connection, binding):
        operation = _read_probe_operation(connection, admission=owner._admission, **scope)
        if canonical_json(operation["context"]) != canonical_json(original["context"]):
            raise ValueError("Model operation original context differs")
        _guard(connection, deployment_id, environment_id)
        # Another writer may have completed Q during the outside-SQL observation read.
        # The deployment guard serializes its insertion; historical replay precedes
        # fresh candidate/recovery/deadline predicates in this transaction as well.
        existing = replay(operation)
        if existing is not None:
            return existing
        recheck_probe_candidate(connection, admission=owner._admission, operation=operation)
        completed = _read_completed_verification(
            connection,
            deployment_id=deployment_id,
            environment_id=environment_id,
            verification_id=verification_id,
            reservation_id=reservation_id,
        )
        if (
            completed.explicit_revocation
            or completed.recovery_generation
            != operation["context"]["authority"]["recovery_generation"]
        ):
            raise ValueError("Model qualification current fence differs")
        q = _qualification_record(
            operation=operation, plan=plan, completed=completed, raw=raw, observations=observations
        )
        row = connection.execute(
            "SELECT state,record FROM aep.project_model_operations WHERE tenant_id=%s "
            "AND application_project_id=%s AND operation_id=%s FOR UPDATE",
            (project["tenant_id"], project["application_project_id"], operation_id),
        ).fetchone()
        if row is None or row[0] not in ("running", "reconciliation_required"):
            raise ValueError("Model operation cannot complete")
        recheck_probe_candidate(connection, admission=owner._admission, operation=operation)
        if _clock(connection) >= _time(q.record["valid_until"]):
            raise ValueError("Model qualification expired")
        record = {
            **row[1],
            "state": "succeeded" if q.record["status"] == "succeeded" else "failed",
            "blocking_codes": q.record["blocking_codes"],
        }
        connection.execute(
            "INSERT INTO aep.project_model_qualifications "
            "(tenant_id,application_project_id,configuration_id,revision,operation_id,qualification_id,"
            "deployment_id,environment_id,completion_sha256,qualification_bytes,qualification_sha256,approval_bytes,"
            "request_bytes,response_bytes,transcript_bytes,observation_bytes,valid_until) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                project["tenant_id"],
                project["application_project_id"],
                project["configuration_id"],
                project["revision"],
                operation_id,
                q.record["qualification_id"],
                deployment_id,
                environment_id,
                completed.completion["receipt_sha256"],
                q.canonical_bytes,
                q.digest,
                canonical_json(operation["context"]["approval_document"]),
                raw.request_bytes,
                raw.response_bytes,
                raw.executor_transcript_bytes,
                observations,
                _time(q.record["valid_until"]),
            ),
        )
        connection.execute(
            "UPDATE aep.project_model_operations SET state=%s,record=%s WHERE tenant_id=%s "
            "AND application_project_id=%s AND operation_id=%s",
            (
                record["state"],
                Jsonb(record),
                project["tenant_id"],
                project["application_project_id"],
                operation_id,
            ),
        )
        recheck_probe_candidate(connection, admission=owner._admission, operation=operation)
        if _clock(connection) >= _time(q.record["valid_until"]):
            raise ValueError("Model qualification expired")
        return q
