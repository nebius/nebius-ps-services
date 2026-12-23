"""Closed inert Case-worker custody records; parsing never authenticates a producer."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from ai_support.contracts import canonical_json, strict_json

from . import worker_credential_contract as credential
from .inputs import MAX_REVISION, identity
from .ownership_inputs import _IMAGE, _name, bounded_text, parse_ownership_inputs
from .worker_inputs import parse_worker_inputs
from .worker_purposes import INITIAL_CREATE

MAX_ENROLLMENT_BYTES = 8192
MAX_EVIDENCE_BYTES = 32768
MAX_RECEIPT_BYTES = 4096
EVIDENCE_FIELDS = frozenset(
    {
        "schema_version",
        "enrollment_sha256",
        "issuer_trust_digest",
        "csr_sha256",
        "spki_sha256",
        "certificate_sha256",
        "certificate_chain_digest",
        "install_response",
        "worker_before",
        "worker_after",
        "installer_observation",
        "installer_inputs_sha256",
        "recovery_generation",
    }
)
RECEIPT_FIELDS = frozenset(
    {
        "command_id",
        "request_sha256",
        "registration_id",
        "action",
        "deployment_id",
        "environment_id",
        "expected_revision",
        "revision",
        "migration_role",
        "recorded_at",
        "enrollment_sha256",
        "certificate_sha256",
        "evidence_sha256",
    }
)
WORKER_FIELDS = frozenset(
    {
        "registration_id",
        "registration_instance_id",
        "deployment_id",
        "environment_id",
        "tenant_id",
        "application_project_id",
        "cluster_binding",
        "temporal_namespace",
        "worker_deployment_name",
        "worker_build_id",
        "release_manifest_digest",
        "configuration_digest",
        "recovery_generation",
        "namespace",
        "deployment",
        "replica_set",
        "pod",
        "deployment_generation",
        "replica_set_generation",
        "container_name",
        "service_account_name",
        "declared_image",
        "observed_image_id",
        "started_at",
        "completed_at",
        "expires_at",
    }
)
INSTALLER_FIELDS = frozenset(
    {
        "deployment_id",
        "environment_id",
        "owner_id",
        "cluster_binding",
        "operation_id",
        "deployment_lock_id",
        "release_manifest_digest",
        "registration_instance_id",
        "coordination_namespace",
        "workload_namespace",
        "lease",
        "job",
        "pod",
        "holder_identity",
        "lease_duration_seconds",
        "lease_transitions",
        "initial_renew_time",
        "latest_renew_time",
        "container_name",
        "service_account_name",
        "declared_image",
        "observed_image_id",
        "started_at",
        "completed_at",
        "expires_at",
    }
)
INSTALL_RESPONSE_FIELDS = frozenset(
    {
        "schema_version",
        "operation",
        "registration_id",
        "pod_uid",
        "enrollment_digest",
        "expires_at",
        "request_digest",
        "csr_sha256",
        "spki_sha256",
        "certificate_sha256",
        "certificate_chain_digest",
    }
)
_UTC6 = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")


class WorkerRegistrationRecordError(ValueError):
    """Static diagnostic; no retained record content crosses this boundary."""


def _require(value):
    if not value:
        raise WorkerRegistrationRecordError("Invalid worker registration record")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _closed(value, fields):
    _require(type(value) is dict and set(value) == fields)


def _digest(value):
    _require(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None)


def _integer(value, low=0, high=MAX_REVISION):
    _require(type(value) is int and low <= value <= high)


def _time(value):
    _require(type(value) is str and _UTC6.fullmatch(value) is not None)
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _require(result.strftime("%Y-%m-%dT%H:%M:%S.%fZ") == value)
    return result


def _read(raw, maximum):
    _require(type(raw) is bytes and 0 < len(raw) <= maximum)
    value = strict_json(raw, max_bytes=maximum, max_nodes=1024)
    _require(type(value) is dict and canonical_json(value) == raw)
    return value


def _encode(document, maximum):
    """Bound trusted encoding too; do not traverse custom values or aliased graphs."""
    _require(type(document) is dict)
    pending = [(document, 0)]
    seen = set()
    nodes = size = 0
    while pending:
        value, depth = pending.pop()
        nodes += 1
        _require(nodes <= 1024 and depth <= 32)
        if type(value) is dict:
            _require(id(value) not in seen and len(value) <= 1024)
            seen.add(id(value))
            for key, member in value.items():
                _require(type(key) is str and len(key) <= maximum)
                size += len(key.encode("utf-8"))
                pending.append((member, depth + 1))
        elif type(value) is str:
            _require(len(value) <= maximum)
            size += len(value.encode("utf-8"))
        else:
            _require(type(value) is int and 0 <= value <= MAX_REVISION)
            size += len(str(value))
        _require(size <= maximum)
    raw = canonical_json(document)
    _require(len(raw) <= maximum)
    return raw


@dataclass(frozen=True, slots=True, repr=False)
class EnrollmentRecord:
    canonical_bytes: bytes
    sha256: str

    def as_dict(self):
        return json.loads(self.canonical_bytes)


@dataclass(frozen=True, slots=True, repr=False)
class RegistrationEvidence:
    canonical_bytes: bytes
    sha256: str

    def as_dict(self):
        return json.loads(self.canonical_bytes)


@dataclass(frozen=True, slots=True, repr=False)
class RegistrationReceipt:
    canonical_bytes: bytes
    sha256: str

    def as_dict(self):
        return json.loads(self.canonical_bytes)


def parse_enrollment(raw: bytes) -> EnrollmentRecord:
    try:
        _read(raw, MAX_ENROLLMENT_BYTES)
        expected = parse_worker_inputs(raw)
        _require(expected.purpose == INITIAL_CREATE)
        _require(credential.encode_enrollment(expected) == raw)
        return EnrollmentRecord(raw, _sha(raw))
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        raise WorkerRegistrationRecordError("Invalid worker registration enrollment") from None


def _observed_object(value, *, namespace=False):
    _closed(value, {"name", "uid", "resource_version"})
    _name(value["name"], namespace=namespace)
    identity(value["uid"])
    bounded_text(value["resource_version"])


def _object(value, pin, *, namespace=False):
    _observed_object(value, namespace=namespace)
    _require(value["name"] == pin.name and value["uid"] == pin.uid)


def _interval(value):
    started, completed, expires = (
        _time(value[name]) for name in ("started_at", "completed_at", "expires_at")
    )
    _require(started <= completed < expires and completed - started <= timedelta(seconds=60))
    return started, completed, expires


def _worker(value, expected):
    _closed(value, WORKER_FIELDS)
    for name in (
        "registration_id",
        "deployment_id",
        "environment_id",
        "tenant_id",
        "application_project_id",
        "cluster_binding",
        "temporal_namespace",
        "worker_deployment_name",
        "worker_build_id",
        "recovery_generation",
    ):
        _require(identity(value[name]) == getattr(expected, name))
    for name in ("release_manifest_digest", "configuration_digest"):
        _digest(value[name])
        _require(value[name] == getattr(expected, name))
    for name in ("namespace", "deployment", "replica_set", "pod"):
        _object(value[name], getattr(expected, name), namespace=name == "namespace")
    _require(identity(value["registration_instance_id"]) == expected.pod.uid)
    _require(_name(value["container_name"], namespace=True) == expected.container_name)
    _require(_name(value["service_account_name"]) == expected.service_account_name)
    _require(value["declared_image"] == expected.image)
    bounded_text(value["observed_image_id"], 1024)
    for name in ("deployment_generation", "replica_set_generation"):
        _integer(value[name], 1)
    _, _, expires = _interval(value)
    _require(expires == expected.expires_at)


def _installer(value, enrollment):
    """Check retained structure and worker joins, never reconstruct protected inputs."""
    _closed(value, INSTALLER_FIELDS)
    for name in (
        "deployment_id",
        "environment_id",
        "owner_id",
        "cluster_binding",
        "operation_id",
        "deployment_lock_id",
        "registration_instance_id",
    ):
        identity(value[name])
    for name in ("deployment_id", "environment_id", "cluster_binding"):
        _require(value[name] == getattr(enrollment, name))
    _require(value["release_manifest_digest"] == "sha256:" + enrollment.release_manifest_digest)
    for name in ("coordination_namespace", "workload_namespace", "lease", "job", "pod"):
        _observed_object(value[name], namespace=name.endswith("namespace"))
    _object(value["workload_namespace"], enrollment.namespace, namespace=True)
    coordination, workload = value["coordination_namespace"], value["workload_namespace"]
    if coordination["name"] == workload["name"]:
        _require(coordination["uid"] == workload["uid"])
    _require(value["registration_instance_id"] == value["pod"]["uid"])
    bounded_text(value["holder_identity"])
    _name(value["container_name"], namespace=True)
    _name(value["service_account_name"])
    _require(_IMAGE.fullmatch(bounded_text(value["declared_image"], 512)) is not None)
    bounded_text(value["observed_image_id"], 1024)
    _integer(value["lease_duration_seconds"], 1, 86400)
    _integer(value["lease_transitions"], 0, 2147483647)
    _interval(value)
    initial, latest = (_time(value[name]) for name in ("initial_renew_time", "latest_renew_time"))
    # The live owner observes a renewal monotonically. API clock values and the
    # protected expiry cannot reconstruct its omitted lease_remaining_seconds.
    _require(initial < latest)


def _original_installer(value, expected):
    """Compare a structurally validated observation with separately supplied originals."""
    for name in (
        "deployment_id",
        "environment_id",
        "owner_id",
        "cluster_binding",
        "operation_id",
        "deployment_lock_id",
        "registration_instance_id",
        "release_manifest_digest",
        "holder_identity",
        "container_name",
        "service_account_name",
    ):
        _require(value[name] == getattr(expected, name))
    for name in ("coordination_namespace", "workload_namespace", "lease", "job", "pod"):
        _object(value[name], getattr(expected, name), namespace=name.endswith("namespace"))
    _require(value["declared_image"] == expected.image)
    _require(_time(value["expires_at"]) == expected.expires_at)


def _install_response(value, enrollment, evidence):
    _closed(value, INSTALL_RESPONSE_FIELDS)
    _integer(value["schema_version"], 1, 1)
    _require(value["operation"] == "install")
    pairs = {
        "registration_id": enrollment["registration_id"],
        "pod_uid": enrollment["pod"]["uid"],
        "enrollment_digest": evidence["enrollment_sha256"],
        "expires_at": enrollment["expires_at"],
        **{
            name: evidence[name]
            for name in (
                "csr_sha256",
                "spki_sha256",
                "certificate_sha256",
                "certificate_chain_digest",
            )
        },
    }
    for name, expected in pairs.items():
        _require(type(value[name]) is str and value[name] == expected)
    intent = {
        "schema_version": 1,
        "operation": "install",
        "registration_id": value["registration_id"],
        "pod_uid": value["pod_uid"],
        "enrollment_digest": value["enrollment_digest"],
        "issuer_trust_digest": evidence["issuer_trust_digest"],
        "expires_at": value["expires_at"],
        "csr_sha256": evidence["csr_sha256"],
        "certificate_chain_digest": evidence["certificate_chain_digest"],
    }
    _digest(value["request_digest"])
    _require(value["request_digest"] == _sha(canonical_json(intent)))


def parse_evidence(raw: bytes, *, enrollment: bytes) -> RegistrationEvidence:
    """Parse retained structure; neither original inputs nor current identity are authenticated."""
    try:
        enrolled = parse_enrollment(enrollment)
        expected = parse_worker_inputs(enrollment)
        value = _read(raw, MAX_EVIDENCE_BYTES)
        _closed(value, EVIDENCE_FIELDS)
        _integer(value["schema_version"], 1, 1)
        for name in EVIDENCE_FIELDS - {
            "schema_version",
            "recovery_generation",
            "install_response",
            "worker_before",
            "worker_after",
            "installer_observation",
        }:
            _digest(value[name])
        _require(value["enrollment_sha256"] == enrolled.sha256)
        _require(identity(value["recovery_generation"]) == expected.recovery_generation)
        _worker(value["worker_before"], expected)
        _worker(value["worker_after"], expected)
        before, after = value["worker_before"], value["worker_after"]
        _require(_time(before["completed_at"]) <= _time(after["started_at"]))
        for name in ("deployment_generation", "replica_set_generation", "observed_image_id"):
            _require(before[name] == after[name])
        _installer(value["installer_observation"], expected)
        _install_response(value["install_response"], enrolled.as_dict(), value)
        return RegistrationEvidence(raw, _sha(raw))
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        raise WorkerRegistrationRecordError("Invalid worker registration evidence") from None


def validate_original_installer_inputs(
    evidence: bytes, *, enrollment: bytes, installer_inputs: bytes
) -> None:
    """Registrar-only association check against actual protected original bytes.

    The caller owns protected-file provenance. Success returns no grant and proves
    no current observation, certificate identity or authorization. Retained records
    and their input digest are never used to reconstruct the protected input.
    """
    try:
        retained = parse_evidence(evidence, enrollment=enrollment).as_dict()
        _require(
            type(installer_inputs) is bytes and 0 < len(installer_inputs) <= MAX_ENROLLMENT_BYTES
        )
        expected = parse_ownership_inputs(installer_inputs)
        _require(retained["installer_inputs_sha256"] == _sha(installer_inputs))
        _original_installer(retained["installer_observation"], expected)
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        raise WorkerRegistrationRecordError(
            "Invalid original installer input association"
        ) from None


def encode_evidence(document: dict, *, enrollment: bytes) -> bytes:
    try:
        raw = _encode(document, MAX_EVIDENCE_BYTES)
        return parse_evidence(raw, enrollment=enrollment).canonical_bytes
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        raise WorkerRegistrationRecordError("Invalid worker registration evidence") from None


def registration_request_digest(enrollment: bytes, evidence: bytes) -> str:
    """Fixed semantic retry identity, independent of fresh observation timestamps."""
    value = parse_evidence(evidence, enrollment=enrollment).as_dict()
    return registration_intent_digest(
        enrollment,
        **{
            name: value[name]
            for name in (
                "issuer_trust_digest",
                "certificate_sha256",
                "certificate_chain_digest",
                "installer_inputs_sha256",
                "recovery_generation",
            )
        },
    )


def registration_intent_digest(
    enrollment: bytes,
    *,
    issuer_trust_digest: str,
    certificate_sha256: str,
    certificate_chain_digest: str,
    installer_inputs_sha256: str,
    recovery_generation: str,
) -> str:
    """Protected-input retry identity; no observation or authority is manufactured."""
    selected = parse_enrollment(enrollment).as_dict()
    for value in (
        issuer_trust_digest,
        certificate_sha256,
        certificate_chain_digest,
        installer_inputs_sha256,
    ):
        _digest(value)
    _require(identity(recovery_generation) == selected["recovery_generation"])
    return _sha(
        canonical_json(
            {
                "schema_version": 1,
                "action": "register-case-worker",
                "enrollment": selected,
                "issuer_trust_digest": issuer_trust_digest,
                "certificate_sha256": certificate_sha256,
                "certificate_chain_digest": certificate_chain_digest,
                "installer_inputs_sha256": installer_inputs_sha256,
                "recovery_generation": recovery_generation,
            }
        )
    )


def parse_receipt(raw: bytes, *, enrollment: bytes, evidence: bytes) -> RegistrationReceipt:
    """Parse historical receipt joins only; no original-input or current-authority proof."""
    try:
        enrolled = parse_enrollment(enrollment)
        proof = parse_evidence(evidence, enrollment=enrollment)
        selected = enrolled.as_dict()
        value = _read(raw, MAX_RECEIPT_BYTES)
        _closed(value, RECEIPT_FIELDS)
        for name in ("command_id", "registration_id", "deployment_id", "environment_id"):
            _require(identity(value[name]) == selected[name])
        _integer(value["expected_revision"], 0, 0)
        _integer(value["revision"], 1, 1)
        _require(value["action"] == "register-case-worker")
        _require(
            type(value["migration_role"]) is str
            and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", value["migration_role"]) is not None
        )
        for name in (
            "request_sha256",
            "enrollment_sha256",
            "certificate_sha256",
            "evidence_sha256",
        ):
            _digest(value[name])
        _require(
            value["enrollment_sha256"] == enrolled.sha256
            and value["evidence_sha256"] == proof.sha256
        )
        _require(value["certificate_sha256"] == proof.as_dict()["certificate_sha256"])
        _require(value["request_sha256"] == registration_request_digest(enrollment, evidence))
        recorded = _time(value["recorded_at"])
        for name in ("worker_after", "installer_observation"):
            observation = proof.as_dict()[name]
            completed = _time(observation["completed_at"])
            _require(completed <= recorded < _time(observation["expires_at"]))
            _require(recorded < completed + timedelta(seconds=10))
        return RegistrationReceipt(raw, _sha(raw))
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        raise WorkerRegistrationRecordError("Invalid worker registration receipt") from None


def encode_receipt(document: dict, *, enrollment: bytes, evidence: bytes) -> bytes:
    try:
        raw = _encode(document, MAX_RECEIPT_BYTES)
        return parse_receipt(raw, enrollment=enrollment, evidence=evidence).canonical_bytes
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError, OverflowError):
        raise WorkerRegistrationRecordError("Invalid worker registration receipt") from None
