"""Concrete protected model-probe composition; no caller plans or effect callbacks.

The original import owner still refuses unavailable installation provenance.
Template presence and authenticated content are prerequisites, not qualifications.
"""

from __future__ import annotations

import base64
import threading
from dataclasses import dataclass
from pathlib import Path

import psycopg

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.binding import validate_connection
from ai_support.domain import Domain

from .configuration_inputs import (
    MODEL_PROFILE,
    ConfigurationOriginalInputs,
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
    _transaction,
    import_revision,
)
from .coordination import _Coordinator
from .registry import _binding, _clock, _guard
from .transport import peer_from_scope


@dataclass(frozen=True, slots=True, repr=False)
class ModelProbeProfile:
    """Protected startup inputs; none can originate in an HTTP selector."""

    original: ConfigurationOriginalInputs
    model_profile_id: str
    import_operation_id: str
    review_evidence_id: str
    evidence_artifact_id: str
    expected_prior_generation: int | None
    template_artifact_id: str
    template_sha256: str
    ca_file: Path
    certificate_file: Path
    private_key_file: Path

    def __post_init__(self):
        require(type(self.original) is ConfigurationOriginalInputs)
        for value in (
            self.model_profile_id,
            self.import_operation_id,
            self.review_evidence_id,
            self.evidence_artifact_id,
            self.template_artifact_id,
        ):
            identity(value)
        hex_digest(self.template_sha256)
        if self.expected_prior_generation is not None:
            integer(self.expected_prior_generation)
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
            "max_cost_microunits",
            "request_base64",
            "response_base64",
        ),
    )
    require(
        canonical_json(value) == raw
        and type(value["schema_version"]) is int
        and value["schema_version"] == 1
        and value["profile"] == MODEL_PROFILE
    )
    from ai_support.model_configurations.qualification_fixture import parse_fixture_manifest

    manifest = parse_fixture_manifest(canonical_json(value["fixture_manifest"]))
    integer(value["max_tokens"])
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
        "schema_version": 1,
        "profile": MODEL_PROFILE,
        "operation_id": operation["record"]["operation_id"],
        "model_profile_id": fixture["model_profile_id"],
        "target_scope_id": fixture["target_scope_id"],
        "tenant_id": fixture["tenant_id"],
        "fixture_manifest": fixture,
        "expires_at": template["grant_expires_at"],
        "budget": {
            "max_tokens": template["max_tokens"],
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
        require(
            digest(bytes(prior[0])) == prior[1]
            and prior[2] == profile.template_sha256
            and prior[3] == context_hash
            and prior[4] == digest(imported.canonical_bytes),
            "configuration_verification_plan_changed",
        )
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


@dataclass(frozen=True, slots=True, repr=False)
class _RelayAdmission:
    peer: object
    deployment_id: str
    environment_id: str
    registration: tuple

    def check(self, connection):
        require(
            _relay_registration(connection, self.peer, self.deployment_id, self.environment_id)
            == self.registration,
            "configuration_relay_changed",
        )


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
    """Only the existing protected application owner may construct this boundary."""

    def __init__(
        self, binding, url, deployment_id, environment_id, *, domain, profile, coordination_owner
    ):
        require(
            type(domain) is Domain
            and type(profile) is ModelProbeProfile
            and type(coordination_owner) is _Coordinator
        )
        self._binding = _binding(binding)
        validate_connection(self._binding, url, "migration")
        self._url, self._domain, self._profile = url, domain, profile
        self._deployment, self._environment = identity(deployment_id), identity(environment_id)
        self._coordination = coordination_owner

    def _operation(self, connection, selector, relay):
        from ai_support.model_configurations.qualification_publication import PublisherAdmission
        from ai_support.model_configurations.qualification_store import _read_probe_operation

        relay.check(connection)
        # Protected role only: derive the reference from the actual admitted row,
        # then reauthenticate it before disclosing any operation result.
        for name, value in (
            ("aep.tenant_id", selector["tenant_id"]),
            ("aep.project_id", selector["application_project_id"]),
        ):
            connection.execute("SELECT set_config(%s,%s,true)", (name, value))
        row = connection.execute(
            "SELECT session_hash FROM aep.project_model_operations WHERE tenant_id=%s "
            "AND application_project_id=%s AND operation_id=%s",
            (selector["tenant_id"], selector["application_project_id"], selector["operation_id"]),
        ).fetchone()
        require(row is not None, "configuration_operation_unavailable")
        admission = PublisherAdmission.restore(
            self._domain,
            canonical_json(
                {"schema_version": 1, "tenant_id": selector["tenant_id"], "session_hash": row[0]}
            ),
        )
        operation = _read_probe_operation(connection, admission=admission, **selector)
        require(operation["context"]["project_revision"]["environment_id"] == self._environment)
        relay.check(connection)
        return admission, operation

    def _refusal(self, selector, relay):
        from ai_support.model_configurations.qualification_relay import validate_operation
        from ai_support.model_configurations.qualification_store import _fail_probe_preclaim

        with (
            psycopg.connect(self._url, autocommit=True, connect_timeout=5) as connection,
            _transaction(connection, self._binding),
        ):
            admission, operation = self._operation(connection, selector, relay)
            _guard(connection, self._deployment, self._environment)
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
                    "record": _fail_probe_preclaim(
                        connection, admission=admission, operation=operation
                    ),
                }
            relay.check(connection)
            return validate_operation(canonical_json(operation["record"]), selector)

    async def execute(self, scope, raw_selector_bytes, cancel_event):
        from ai_support.model_configurations.qualification_relay import (
            decode_selector,
            validate_operation,
        )
        from ai_support.model_configurations.qualification_store import (
            recheck_probe_candidate,
            record_model_qualification,
        )

        from . import configuration_verification as verification

        require(
            type(cancel_event) is threading.Event and not cancel_event.is_set(),
            "configuration_cancelled",
        )
        peer = peer_from_scope(scope)
        selector = decode_selector(raw_selector_bytes)
        owner = None
        relay = None
        try:
            with psycopg.connect(self._url, autocommit=True, connect_timeout=5) as connection:
                with _transaction(connection, self._binding):
                    relay = _RelayAdmission(
                        peer,
                        self._deployment,
                        self._environment,
                        _relay_registration(connection, peer, self._deployment, self._environment),
                    )
                    admission, operation = self._operation(connection, selector, relay)
                    if operation["record"]["state"] != "accepted":
                        return validate_operation(canonical_json(operation["record"]), selector)
                require(not cancel_event.is_set(), "configuration_cancelled")
                profile = self._profile
                await import_revision(
                    connection,
                    self._binding,
                    operation_id=profile.import_operation_id,
                    review_evidence_id=profile.review_evidence_id,
                    evidence_artifact_id=profile.evidence_artifact_id,
                    original=profile.original,
                    model_profile_id=profile.model_profile_id,
                    expected_prior_generation=profile.expected_prior_generation,
                    coordination_owner=self._coordination,
                    cancel_event=cancel_event,
                )
                with _transaction(connection, self._binding):
                    admission, operation = self._operation(connection, selector, relay)
                    _guard(connection, self._deployment, self._environment)
                    head = _head(connection, self._deployment, self._environment, lock=True)
                    require(head is not None)
                    recheck_probe_candidate(connection, admission=admission, operation=operation)
                    imported = _read_imported_configuration(
                        connection,
                        deployment_id=self._deployment,
                        environment_id=self._environment,
                        generation=head["desired_generation"],
                    )
                    check_cancellation(cancel_event)
                    _store_plan(connection, imported=imported, profile=profile, operation=operation)
                    relay.check(connection)
                    check_cancellation(cancel_event)
                owner = verification.prepare_model_verification_attempt(
                    connection,
                    self._binding,
                    admission=admission,
                    deployment_id=self._deployment,
                    environment_id=self._environment,
                    operation_id=selector["operation_id"],
                    ca_file=profile.ca_file,
                    certificate_file=profile.certificate_file,
                    private_key_file=profile.private_key_file,
                    cancel_event=cancel_event,
                )
                owner._relay_admission = relay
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
                with _transaction(connection, self._binding):
                    _admission, operation = self._operation(connection, selector, relay)
                    result = validate_operation(canonical_json(operation["record"]), selector)
                verification.release_completed_attempt(owner, **ids)
                return result
        except ValueError as error:
            # Closed owner conditions only. A committed claim is never failed as
            # a pre-send refusal; the authoritative status remains reconciliation.
            if relay is not None and str(error) in {
                "configuration_installation_origin_unavailable",
                "configuration_current_policy_unavailable",
                "configuration_probe_template_unavailable",
                "configuration_verification_plan_changed",
                "configuration_verification_expired",
                "configuration_send_already_claimed",
            }:
                return self._refusal(selector, relay)
            raise
        except psycopg.Error:
            raise ValueError("configuration_model_control_unavailable") from None
        finally:
            if owner is not None and owner._attempt_bytes is None:
                # Listener-free preparation allocated no children or files.
                verification._ATTEMPTS.discard(owner)
