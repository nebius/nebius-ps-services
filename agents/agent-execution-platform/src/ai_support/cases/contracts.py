"""Closed, immutable ticket-intake declarations, never current-authority grants."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime, timedelta

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.login_freshness import CurrentSession

MAX_INTEGER = 2**53 - 1
WORKFLOW_TYPE = "CaseWorkflow"
TASK_QUEUE = "support-control"


class CaseIntakeError(ValueError):
    """Fixed diagnostics for invalid private declarations."""


def _require(condition: object) -> None:
    if not condition:
        raise CaseIntakeError("Invalid Case intake declaration")


def _text(value: object) -> str:
    if not (type(value) is str and 1 <= len(value) <= 512 and "\x00" not in value):
        raise CaseIntakeError("Invalid Case intake declaration")
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        raise CaseIntakeError("Invalid Case intake declaration") from None
    return value


def _integer(value: object, minimum: int = 1) -> int:
    if not (type(value) is int and minimum <= value <= MAX_INTEGER):
        raise CaseIntakeError("Invalid Case intake declaration")
    return value


def _digest(value: object) -> str:
    if not (type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None):
        raise CaseIntakeError("Invalid Case intake declaration")
    return value


def _closed(value: object, expected: set[str]) -> dict:
    if not (type(value) is dict and len(value) == len(expected)):
        raise CaseIntakeError("Invalid Case intake declaration")
    _require(all(type(key) is str for key in value) and set(value) == expected)
    return value


def _schema(name: str, value: object) -> dict:
    if type(value) is not dict:
        raise CaseIntakeError("Invalid Case intake declaration")
    try:
        ContractRegistry().validate(name, value)
    except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise CaseIntakeError("Invalid Case intake declaration") from None
    return value


def _sha(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def _instant(value: object) -> datetime:
    if not (type(value) is datetime and value.utcoffset() == timedelta(0)):
        raise CaseIntakeError("Invalid Case intake declaration")
    return value.astimezone(UTC)


def _seconds(value: object) -> int:
    seconds = _integer(value)
    try:
        timedelta(seconds=seconds)
    except OverflowError:
        raise CaseIntakeError("Case deadline exceeds supported range") from None
    return seconds


@dataclass(frozen=True, slots=True, repr=False)
class InitiatingAuthority:
    """Private lookup reference, never a bearer credential or current grant."""

    session_hash: str
    principal_id: str
    identity_provider_id: str
    provider_revision: int
    recovery_generation: str
    original_session_expires_at: datetime

    def __post_init__(self) -> None:
        _digest(self.session_hash)
        _text(self.principal_id)
        _text(self.identity_provider_id)
        _integer(self.provider_revision)
        _text(self.recovery_generation)
        _instant(self.original_session_expires_at)

    @classmethod
    def from_current_session(cls, current: CurrentSession) -> InitiatingAuthority:
        _require(type(current) is CurrentSession)
        return cls(
            current.session_id,
            current.principal_id,
            current.provider_id,
            current.provider_revision,
            current.recovery_generation,
            current.expires_at,
        )

    @classmethod
    def from_mapping(cls, value: object) -> InitiatingAuthority:
        row = _closed(value, {field.name for field in fields(cls)})
        expiry = row["original_session_expires_at"]
        _require(
            type(expiry) is str
            and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", expiry)
            is not None
        )
        try:
            expires_at = _instant(datetime.fromisoformat(expiry.replace("Z", "+00:00")))
        except ValueError:
            raise CaseIntakeError("Invalid Case intake declaration") from None
        return cls(
            row["session_hash"],
            row["principal_id"],
            row["identity_provider_id"],
            row["provider_revision"],
            row["recovery_generation"],
            expires_at,
        )

    def to_mapping(self) -> dict:
        return {
            "session_hash": self.session_hash,
            "principal_id": self.principal_id,
            "identity_provider_id": self.identity_provider_id,
            "provider_revision": self.provider_revision,
            "recovery_generation": self.recovery_generation,
            "original_session_expires_at": self.original_session_expires_at.isoformat(),
        }


@dataclass(frozen=True, slots=True, repr=False)
class CaseWorkflowRegistration:
    registration_id: str
    tenant_id: str
    application_project_id: str
    environment_id: str
    deployment_id: str
    revision: int
    configuration_digest: str
    release_manifest_digest: str
    policy_id: str
    policy_digest: str
    intake_audience_id: str
    temporal_namespace: str
    worker_deployment_name: str
    worker_build_id: str
    start_intent_ttl_seconds: int
    max_pending_commands: int
    max_pending_command_bytes: int
    reserved_control_commands: int
    reserved_control_bytes: int

    @classmethod
    def from_mapping(cls, value: object) -> CaseWorkflowRegistration:
        row = _closed(value, {field.name for field in fields(cls)})
        registration = cls(
            registration_id=_text(row["registration_id"]),
            tenant_id=_text(row["tenant_id"]),
            application_project_id=_text(row["application_project_id"]),
            environment_id=_text(row["environment_id"]),
            deployment_id=_text(row["deployment_id"]),
            revision=_integer(row["revision"]),
            configuration_digest=_digest(row["configuration_digest"]),
            release_manifest_digest=_digest(row["release_manifest_digest"]),
            policy_id=_text(row["policy_id"]),
            policy_digest=_digest(row["policy_digest"]),
            intake_audience_id=_text(row["intake_audience_id"]),
            temporal_namespace=_text(row["temporal_namespace"]),
            worker_deployment_name=_text(row["worker_deployment_name"]),
            worker_build_id=_text(row["worker_build_id"]),
            start_intent_ttl_seconds=_integer(row["start_intent_ttl_seconds"]),
            max_pending_commands=_integer(row["max_pending_commands"]),
            max_pending_command_bytes=_integer(row["max_pending_command_bytes"]),
            reserved_control_commands=_integer(row["reserved_control_commands"]),
            reserved_control_bytes=_integer(row["reserved_control_bytes"]),
        )
        _seconds(registration.start_intent_ttl_seconds)
        _require(registration.reserved_control_commands < registration.max_pending_commands)
        _require(registration.reserved_control_bytes < registration.max_pending_command_bytes)
        return registration

    @property
    def digest(self) -> str:
        return _sha(asdict(self))


@dataclass(frozen=True, slots=True, repr=False)
class CaseIntakeSettings:
    registrations: tuple[CaseWorkflowRegistration, ...]
    deployment_id: str
    environment_id: str
    deployment_profile_digest: str
    max_case_seconds: int


def load_case_intake_settings(
    raw: object, deployment_profile: object, environment_id: object
) -> CaseIntakeSettings | None:
    """Load an already strict-JSON-decoded setting; absence disables new intake."""
    if raw is None:
        return None
    value = _closed(raw, {"schema_version", "registrations"})
    _require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    rows = value["registrations"]
    _require(type(rows) is list and 1 <= len(rows) <= 100)
    registrations = tuple(CaseWorkflowRegistration.from_mapping(row) for row in rows)
    deployment_profile = _schema("DeploymentProfile", deployment_profile)
    environment = _text(environment_id)
    deployment = _text(deployment_profile["metadata"]["name"])
    spec = deployment_profile["spec"]
    repositories = spec["configuration_repositories"]
    _require(len({row["binding_id"] for row in repositories}) == len(repositories))
    _require(any(row["environment_id"] == environment for row in repositories))
    configuration_digest = _digest(spec["configuration_digest"])
    release_digest = _digest(spec["release_manifest_digest"])
    max_case_seconds = _seconds(spec["objectives"]["max_case_seconds"])
    scopes: set[tuple[str, str]] = set()
    identities: set[tuple[str, str]] = set()
    namespaces: set[str] = set()
    for registration in registrations:
        scope = (registration.tenant_id, registration.application_project_id)
        identity = (registration.tenant_id, registration.registration_id)
        _require(scope not in scopes and identity not in identities)
        scopes.add(scope)
        identities.add(identity)
        namespaces.add(registration.temporal_namespace)
        _require(registration.deployment_id == deployment)
        _require(registration.environment_id == environment)
        _require(registration.configuration_digest == configuration_digest)
        _require(registration.release_manifest_digest == release_digest)
    _require(len(namespaces) == 1)
    return CaseIntakeSettings(
        registrations, deployment, environment, _sha(deployment_profile), max_case_seconds
    )


def _policy(registration: CaseWorkflowRegistration, value: object) -> dict:
    _require(type(registration) is CaseWorkflowRegistration)
    CaseWorkflowRegistration.from_mapping(asdict(registration))
    value = _schema("PolicyProfile", value)
    _require(value["policy_id"] == registration.policy_id)
    _require(value["digest"] == registration.policy_digest)
    for key in (
        "version",
        "max_entitlement_age_seconds",
        "max_approval_seconds",
        "max_case_seconds",
        "max_task_seconds",
        "max_notification_seconds",
    ):
        _integer(value[key])
    _integer(value["max_cost_microunits"], 0)
    return value


@dataclass(frozen=True, slots=True)
class CaseDeadlines:
    generation_deadline: datetime
    start_expires_at: datetime


def case_deadlines(
    settings: CaseIntakeSettings,
    registration: CaseWorkflowRegistration,
    policy: object,
    admitted_at: datetime,
    *,
    hard_deadline: datetime | None = None,
) -> CaseDeadlines:
    """Compute absolute instants; never read a clock or renew existing deadlines."""
    _require(type(settings) is CaseIntakeSettings and registration in settings.registrations)
    selected = _policy(registration, policy)
    start = _instant(admitted_at)
    duration = min(_seconds(settings.max_case_seconds), _seconds(selected["max_case_seconds"]))
    try:
        generation = start + timedelta(seconds=duration)
        expires = start + timedelta(seconds=registration.start_intent_ttl_seconds)
    except OverflowError:
        raise CaseIntakeError("Case deadline exceeds supported range") from None
    if hard_deadline is not None:
        hard = _instant(hard_deadline)
        _require(hard > start)
        generation = min(generation, hard)
    return CaseDeadlines(generation, min(expires, generation))


@dataclass(frozen=True, slots=True, repr=False)
class CaseSourceBinding:
    schema_version: int
    source_binding_id: str
    tenant_id: str
    application_project_id: str
    revision: int
    source_profile_id: str
    source_profile_digest: str
    source_reference_bytes: bytes
    output_audience_id: str
    authorization_epoch: int
    recovery_generation: str
    revoked_at: str | None

    @property
    def source_reference(self) -> dict:
        """Return a detached projection of the retained immutable reference."""
        return strict_json(self.source_reference_bytes)

    @classmethod
    def from_mapping(cls, value: object) -> CaseSourceBinding:
        names = {field.name for field in fields(cls)} - {"source_reference_bytes"}
        row = _closed(value, names | {"source_reference"})
        _require(type(row["schema_version"]) is int and row["schema_version"] == 1)
        reference = _schema("ExternalEvidenceReference", row["source_reference"])
        _integer(reference["authorization_epoch"], 0)
        _integer(reference["recorded_from_seq"])
        for key, item in reference.items():
            if key not in {"authorization_epoch", "recorded_from_seq"}:
                _text(item)
        revoked = row["revoked_at"]
        if revoked is not None:
            _require(
                type(revoked) is str
                and re.fullmatch(
                    r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", revoked
                )
                is not None
            )
            try:
                _instant(datetime.fromisoformat(revoked.replace("Z", "+00:00")))
            except ValueError:
                raise CaseIntakeError("Invalid Case intake declaration") from None
        binding = cls(
            schema_version=1,
            source_binding_id=_text(row["source_binding_id"]),
            tenant_id=_text(row["tenant_id"]),
            application_project_id=_text(row["application_project_id"]),
            revision=_integer(row["revision"]),
            source_profile_id=_text(row["source_profile_id"]),
            source_profile_digest=_digest(row["source_profile_digest"]),
            source_reference_bytes=canonical_json(reference),
            output_audience_id=_text(row["output_audience_id"]),
            authorization_epoch=_integer(row["authorization_epoch"], 0),
            recovery_generation=_text(row["recovery_generation"]),
            revoked_at=revoked,
        )
        _require(reference["tenant_id"] == binding.tenant_id)
        _require(reference["application_project_id"] == binding.application_project_id)
        return binding


def load_case_source_binding(
    raw: object,
    registration: CaseWorkflowRegistration,
    source_profile: object,
    policy: object,
) -> CaseSourceBinding | None:
    """Join declared pins only; no source, audience or revocation lookup occurs."""
    selected = _policy(registration, policy)
    if raw is None:
        _require(source_profile is None)
        return None
    binding = CaseSourceBinding.from_mapping(raw)
    source_profile = _schema("SourceProfile", source_profile)
    _require(binding.tenant_id == registration.tenant_id == source_profile["tenant_id"])
    _require(binding.application_project_id == registration.application_project_id)
    _require(source_profile["application_project_id"] == registration.application_project_id)
    _require(binding.source_profile_id == source_profile["source_profile_id"])
    _require(binding.source_profile_digest == _sha(source_profile))
    _require(binding.source_profile_id in selected["allowed_source_profile_ids"])
    for key in ("max_acl_age_seconds", "content_freshness_seconds", "retention_days"):
        _integer(source_profile[key])
    return binding
