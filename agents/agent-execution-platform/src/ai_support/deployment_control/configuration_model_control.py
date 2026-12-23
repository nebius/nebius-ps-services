"""Concrete protected model-probe composition; no caller plans or effect callbacks.

Desired state must already be imported; current allocation authority remains unavailable.
Template presence and authenticated content are prerequisites, not qualifications.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path

import psycopg

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import Domain

from .configuration_inputs import (
    MODEL_PROFILE,
    check_cancellation,
    closed,
    digest,
    hex_digest,
    identity,
    integer,
    require,
    timestamp,
)
from .configuration_publication import (
    _head,
    _read_imported_configuration,
)
from .coordination import _Coordinator
from .registry import _binding, _clock
from .transport import _SCOPE_KEY, peer_from_scope


@dataclass(frozen=True, slots=True, repr=False)
class ModelProbeProfile:
    """Protected startup inputs; none can originate in an HTTP selector."""

    template_artifact_id: str
    template_sha256: str
    ca_file: Path
    certificate_file: Path
    private_key_file: Path

    def __post_init__(self):
        identity(self.template_artifact_id)
        hex_digest(self.template_sha256)
        for path in (self.ca_file, self.certificate_file, self.private_key_file):
            require(isinstance(path, Path) and path.is_absolute())


def _template(raw):
    value = closed(
        strict_json(raw, max_bytes=1024**2),
        (
            "schema_version",
            "profile",
            "fixture_manifest",
            "grant_expires_at",
            "budget_deadline",
            "max_tokens",
            "max_model_calls",
            "max_cost_microunits",
            "request_base64",
            "response_base64",
        ),
    )
    require(
        canonical_json(value) == raw
        and type(value["schema_version"]) is int
        and value["schema_version"] == 2
        and value["profile"] == MODEL_PROFILE
    )
    from ai_support.model_configurations.qualification_fixture import parse_fixture_manifest

    manifest = parse_fixture_manifest(canonical_json(value["fixture_manifest"]))
    integer(value["max_tokens"])
    require(integer(value["max_model_calls"]) <= 10000)
    integer(value["max_cost_microunits"], 0)
    require(timestamp(value["budget_deadline"]) <= timestamp(value["grant_expires_at"]))
    material = []
    for key, expected, maximum in (
        ("request_base64", "request_sha256", 65536),
        ("response_base64", "response_sha256", 1024**2),
    ):
        require(type(value[key]) is str)
        content = base64.b64decode(value[key], validate=True)
        require(0 < len(content) <= maximum and digest(content) == manifest[expected])
        material.append(content)
    return value, tuple(material)


def _authenticated_template(imported, profile):
    """Exact selected artifact must belong to the fully verified original inventory."""
    source = strict_json(imported.loader_inputs.transport_bytes, max_bytes=32 * 1024**2)
    manifest = strict_json(base64.b64decode(source["bytes"]["raw_manifest"], validate=True))
    rows = [
        row for row in manifest["artifacts"] if row["artifact_id"] == profile.template_artifact_id
    ]
    require(len(rows) == 1, "configuration_probe_template_unavailable")
    row = rows[0]
    require(
        row["kind"] == "policy"
        and row["digest_kind"] == "blob"
        and row["digest"] == profile.template_sha256
        and row["digest"] in imported.record["payload_digests"],
        "configuration_probe_template_unavailable",
    )
    artifacts = dict(imported.artifact_bytes_by_id)
    require(profile.template_artifact_id in artifacts, "configuration_probe_template_unavailable")
    raw = artifacts[profile.template_artifact_id]
    require(digest(raw) == profile.template_sha256)
    _template(raw)
    return raw


def _derive_plan(raw_template, operation, now):
    """Derive once from actual admission and immutable signed absolute ceilings."""
    from ai_support.model_configurations.qualification import MAX_EXECUTION_SECONDS

    from .configuration_verification import _plan

    template, _material = _template(raw_template)
    project = operation["context"]["project_revision"]
    settings = project["settings"]
    require(integer(settings["deadline_seconds"]) <= MAX_EXECUTION_SECONDS)
    fixture = template["fixture_manifest"]
    require(
        fixture["tenant_id"] == project["tenant_id"]
        and fixture["application_project_id"] == project["application_project_id"]
        and fixture["provider_profile_id"] == settings["provider_profile_id"]
    )
    require(now < timestamp(template["budget_deadline"]))
    value = {
        "schema_version": 2,
        "profile": MODEL_PROFILE,
        "operation_id": operation["record"]["operation_id"],
        "model_profile_id": fixture["model_profile_id"],
        "target_scope_id": fixture["target_scope_id"],
        "tenant_id": fixture["tenant_id"],
        "fixture_manifest": fixture,
        "expires_at": template["grant_expires_at"],
        "budget": {
            "max_tokens": template["max_tokens"],
            "max_model_calls": template["max_model_calls"],
            "max_cost_microunits": template["max_cost_microunits"],
            "deadline": template["budget_deadline"],
        },
    }
    raw = canonical_json(value)
    _plan(raw)
    return raw


def _read_plan_material(connection, *, deployment_id, environment_id, operation_id):
    row = connection.execute(
        "SELECT template_bytes,template_sha256 FROM aep.configuration_verification_plans "
        "WHERE deployment_id=%s AND environment_id=%s AND operation_id=%s",
        (deployment_id, environment_id, operation_id),
    ).fetchone()
    require(row is not None and digest(bytes(row[0])) == row[1])
    return _template(bytes(row[0]))[1]


def _store_plan(connection, *, imported, profile, operation):
    """Caller owns current authority, deployment and candidate locks."""
    scope = (
        imported.record["deployment_id"],
        imported.record["environment_id"],
        operation["record"]["operation_id"],
    )
    context_hash = digest(canonical_json(operation["context"]))
    prior = connection.execute(
        "SELECT record,record_sha256,template_sha256,context_sha256,import_sha256 FROM aep.configuration_verification_plans "
        "WHERE deployment_id=%s AND environment_id=%s AND operation_id=%s",
        scope,
    ).fetchone()
    if prior is not None:
        from .configuration_verification import _plan

        require(
            digest(bytes(prior[0])) == prior[1]
            and prior[2] == profile.template_sha256
            and prior[3] == context_hash
            and prior[4] == digest(imported.canonical_bytes),
            "configuration_verification_plan_changed",
        )
        require(_plan(bytes(prior[0]))["operation_id"] == scope[2])
        return bytes(prior[0])
    template = _authenticated_template(imported, profile)
    raw = _derive_plan(template, operation, _clock(connection))
    connection.execute(
        "INSERT INTO aep.configuration_verification_plans(deployment_id,environment_id,operation_id,"
        "record,record_sha256,template_bytes,template_sha256,context_sha256,import_sha256,generation) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            *scope,
            raw,
            digest(raw),
            template,
            profile.template_sha256,
            context_hash,
            digest(imported.canonical_bytes),
            imported.record["desired_revision"]["generation"],
        ),
    )
    return raw


def _relay_registration(connection, peer, deployment_id, environment_id):
    from .inputs import MODEL_PROBE_RELAY_ROLE

    row = connection.execute(
        "SELECT registration_id,revision FROM aep.lifecycle_registrations WHERE certificate_sha256=%s "
        "AND deployment_id=%s AND environment_id=%s AND service_role=%s AND revoked_at IS NULL "
        "AND certificate_not_before=%s AND certificate_not_after=%s "
        "AND certificate_not_before<=clock_timestamp() AND clock_timestamp()<expires_at "
        "AND clock_timestamp()<certificate_not_after",
        (
            peer.fingerprint,
            deployment_id,
            environment_id,
            MODEL_PROBE_RELAY_ROLE,
            peer.not_before,
            peer.not_after,
        ),
    ).fetchone()
    require(row is not None, "configuration_relay_unavailable")
    return tuple(row)


class ModelQualificationControl:
    """Fixed Q entry using the existing original owner's finite custody."""

    def __init__(self, original_owner, *, domain, profile, coordination_owner):
        from .domain_enrollment_authority import _original_owner
        from .installation_database_io import validate_payload

        _original_owner(original_owner)
        require(
            type(domain) is Domain
            and type(profile) is ModelProbeProfile
            and type(coordination_owner) is _Coordinator
        )
        payload = validate_payload(strict_json(original_owner._lineage.payload_raw))
        self._owner = original_owner
        self._binding = _binding(payload["binding"])
        self._domain, self._profile = domain, profile
        original = payload["origin"]["identity"]
        self._deployment, self._environment = (
            identity(original["deployment_id"]),
            identity(original["environment_id"]),
        )
        self._coordination = coordination_owner

    def _refusal(self, invocation):
        from ai_support.model_configurations.qualification_relay import (
            decode_selector,
            validate_operation,
        )
        from ai_support.model_configurations.qualification_store import _fail_probe_preclaim

        from .controller_authority import _phase

        selector = decode_selector(invocation.selector)
        with _phase(invocation) as phase:
            connection, operation = phase.connection, phase.operation
            row = connection.execute(
                "SELECT state FROM aep.configuration_verification_grants WHERE deployment_id=%s "
                "AND environment_id=%s AND operation_id=%s FOR UPDATE",
                (self._deployment, self._environment, selector["operation_id"]),
            ).fetchone()
            if (row is None or row[0] in ("issued", "held")) and operation["record"]["state"] in (
                "accepted",
                "failed",
            ):
                operation = {
                    **operation,
                    "record": _fail_probe_preclaim(connection, phase=phase, operation=operation),
                }
            phase.check()
            return validate_operation(canonical_json(operation["record"]), selector)

    async def execute(self, scope, raw_selector_bytes, cancel_event):
        # Retain the transport's actual wrapper; its Leaf alone is not authority.
        require(cancel_event is self._owner._cancel, "configuration_cancellation_owner_changed")
        check_cancellation(cancel_event)
        peer_from_scope(scope)
        peer = scope[_SCOPE_KEY]
        try:
            return await self._owner._execute_model_qualification(self, peer, raw_selector_bytes)
        except psycopg.Error:
            raise ValueError("configuration_model_control_unavailable") from None

    async def _execute_fixed(self, invocation):
        from ai_support.model_configurations.qualification_relay import (
            decode_selector,
            validate_operation,
        )
        from ai_support.model_configurations.qualification_store import record_model_qualification

        from . import configuration_verification as verification
        from .controller_authority import _binding as invocation_binding
        from .controller_authority import _phase

        invocation_binding(invocation)
        require(invocation.controller is self)
        connection, cancel_event = invocation.connection, self._owner._cancel
        selector = decode_selector(invocation.selector)
        owner = None
        admitted = False
        try:
            with _phase(invocation) as phase:
                operation = phase.operation
                admitted = True
                if operation["record"]["state"] != "accepted":
                    return validate_operation(canonical_json(operation["record"]), selector)
            check_cancellation(cancel_event)
            profile = self._profile
            with _phase(invocation) as phase:
                operation = phase.operation
                head = _head(connection, self._deployment, self._environment, lock=True)
                require(head is not None, "configuration_import_unavailable")
                imported = _read_imported_configuration(
                    connection,
                    deployment_id=self._deployment,
                    environment_id=self._environment,
                    generation=head["desired_generation"],
                )
                check_cancellation(cancel_event)
                _store_plan(connection, imported=imported, profile=profile, operation=operation)
                phase.check()
            owner = verification.prepare_model_verification_attempt(
                connection,
                self._binding,
                invocation=invocation,
                deployment_id=self._deployment,
                environment_id=self._environment,
                operation_id=selector["operation_id"],
                ca_file=profile.ca_file,
                certificate_file=profile.certificate_file,
                private_key_file=profile.private_key_file,
                cancel_event=cancel_event,
            )
            grant = await verification.issue_verification(
                connection,
                self._binding,
                deployment_id=self._deployment,
                environment_id=self._environment,
                operation_id=selector["operation_id"],
                coordination_owner=self._coordination,
                attempt_owner=owner,
                cancel_event=cancel_event,
            )
            ids = dict(
                deployment_id=self._deployment,
                environment_id=self._environment,
                verification_id=grant.record["grant"]["verification_id"],
                reservation_id=grant.record["grant"]["budget"]["reservation_id"],
                operation_id=selector["operation_id"],
            )
            await verification.execute_model_verification(
                owner,
                verification_id=ids["verification_id"],
                attempt_id="attempt:" + digest(canonical_json(ids)),
                request_id="request:" + digest(canonical_json(ids)),
                coordination_owner=self._coordination,
                cancel_event=cancel_event,
            )
            verification.complete_model_verification(owner, **ids)
            record_model_qualification(connection, self._binding, owner=owner, **ids)
            with _phase(invocation) as phase:
                result = validate_operation(canonical_json(phase.operation["record"]), selector)
            verification.release_completed_attempt(owner, **ids)
            return result
        except ValueError as error:
            if (
                admitted
                and (owner is None or owner._attempt_bytes is None)
                and str(error)
                in {
                    "configuration_import_unavailable",
                    "configuration_current_policy_unavailable",
                    "configuration_probe_template_unavailable",
                    "configuration_verification_plan_changed",
                    "configuration_verification_expired",
                    "configuration_send_already_claimed",
                }
            ):
                return self._refusal(invocation)
            raise
        except psycopg.Error:
            raise ValueError("configuration_model_control_unavailable") from None
        finally:
            if owner is not None and owner._attempt_bytes is None:
                verification._ATTEMPTS.discard(owner)
