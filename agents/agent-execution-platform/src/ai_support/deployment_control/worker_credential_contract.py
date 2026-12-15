"""Closed local worker-credential protocol; parsing supplies no authority."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Literal

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from ai_support.contracts import canonical_json, strict_json

from .inputs import identity, timestamp
from .worker_inputs import WorkerInputs, parse_worker_inputs
from .worker_purposes import INITIAL_CREATE, WorkerPurpose, checked_purpose, purpose_from_operation

SCHEMA_VERSION = 1
WORKER_UID = WORKER_GID = 65532
PYTHON_EXECUTABLE = "/opt/aep/venv/bin/python"
MODULE = "ai_support.deployment_control.worker_credentials"
IDENTITY_MOUNT = "/run/aep/worker-identity"
PRIVATE_DIRECTORY = IDENTITY_MOUNT + "/private"
ISSUER_BUNDLE = "/run/aep/worker-trust/issuer.pem"
POD_UID_ENV = "AEP_POD_UID"
MAX_REQUEST_BYTES = 98304
MAX_CHAIN_BYTES = 65536
MAX_CSR_BYTES = 16384
MAX_RESPONSE_BYTES = 32768
MAX_CUSTODY_BYTES = 262144
LOCAL_SECONDS = 5.0
_BINDING = {
    "schema_version",
    "operation",
    "registration_id",
    "pod_uid",
    "enrollment_digest",
    "issuer_trust_digest",
    "expires_at",
}
_ECHO = _BINDING - {"issuer_trust_digest"}
PURPOSE_FIELD = "credential_purpose"
_PEM = re.compile(rb"-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----")


class CredentialContractError(ValueError):
    """Fixed diagnostic without certificate or command contents."""


def _require(value: object) -> None:
    if not value:
        raise CredentialContractError("Invalid worker credential protocol")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _digest(value: object) -> str:
    _require(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None)
    return str(value)


def _utc(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _certificates(pem: bytes) -> list[x509.Certificate]:
    _require(type(pem) is bytes and 0 < len(pem) <= MAX_CHAIN_BYTES)
    blocks = _PEM.findall(pem)
    _require(1 <= len(blocks) <= 8 and not _PEM.sub(b"", pem).strip())
    certificates = [x509.load_pem_x509_certificate(block) for block in blocks]
    fingerprints = [_sha(cert.public_bytes(Encoding.DER)) for cert in certificates]
    _require(len(set(fingerprints)) == len(fingerprints))
    return certificates


def certificate_chain_digest(pem: bytes) -> str:
    try:
        return _sha(
            canonical_json([_sha(c.public_bytes(Encoding.DER)) for c in _certificates(pem)])
        )
    except (ValueError, TypeError, UnicodeError):
        raise CredentialContractError("Invalid worker certificate chain") from None


def encode_enrollment(expected: WorkerInputs) -> bytes:
    """The complete existing enrollment normalization, without authority."""
    purpose = checked_purpose(expected.purpose)
    value: dict[str, object] = {
        "schema_version": 1,
        "command_id": expected.command_id,
        "registration_id": expected.registration_id,
        "expected_revision": 0,
        "service_role": purpose.service_role,
        "audience": purpose.audience,
        "operation": purpose.operation,
        "expires_at": _utc(expected.expires_at),
    }
    for name in (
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
    ):
        value[name] = getattr(expected, name)
    for name in ("namespace", "deployment", "replica_set", "pod"):
        pin = getattr(expected, name)
        value[name] = {"name": pin.name, "uid": pin.uid}
    value["pod"] = {
        "name": expected.pod.name,
        "uid": expected.pod.uid,
        "container_name": expected.container_name,
        "service_account_name": expected.service_account_name,
        "image": expected.image,
    }
    raw = canonical_json(value)
    parse_worker_inputs(raw)
    return raw


def enrollment_digest(expected: WorkerInputs) -> str:
    return _sha(encode_enrollment(expected))


@dataclass(frozen=True, slots=True, repr=False)
class CredentialRequest:
    purpose: WorkerPurpose
    operation: Literal["prepare", "install"]
    registration_id: str
    pod_uid: str
    enrollment_digest: str
    issuer_trust_digest: str
    expires_at: datetime
    csr_sha256: str | None
    certificate_chain_pem: bytes | None
    request_digest: str


@dataclass(frozen=True, slots=True, repr=False)
class CredentialResponse:
    document: Mapping[str, str | int]

    def as_dict(self) -> dict[str, str | int]:
        return dict(self.document)


def parse_request(raw: bytes) -> CredentialRequest:
    try:
        value = strict_json(raw, max_bytes=MAX_REQUEST_BYTES)
        _require(type(value) is dict)
        operation = value.get("operation")
        _require(operation in ("prepare", "install"))
        extra = {"csr_sha256", "certificate_chain_pem"} if operation == "install" else set()
        if PURPOSE_FIELD in value:
            purpose = purpose_from_operation(value[PURPOSE_FIELD])
            _require(purpose != INITIAL_CREATE)
            extra.add(PURPOSE_FIELD)
        else:
            # This exact original wire variant remains canonical, not an optional
            # field default for the two explicitly discriminated variants.
            purpose = INITIAL_CREATE
        _require(set(value) == _BINDING | extra)
        _require(type(value["schema_version"]) is int and value["schema_version"] == 1)
        for name in ("registration_id", "pod_uid"):
            identity(value[name])
        for name in ("enrollment_digest", "issuer_trust_digest"):
            _digest(value[name])
        expires = timestamp(value["expires_at"])
        chain = None
        intent = dict(value)
        if operation == "install":
            _digest(value["csr_sha256"])
            _require(type(value["certificate_chain_pem"]) is str)
            chain = value["certificate_chain_pem"].encode("ascii")
            intent.pop("certificate_chain_pem")
            intent["certificate_chain_digest"] = certificate_chain_digest(chain)
        return CredentialRequest(
            purpose,
            operation,
            value["registration_id"],
            value["pod_uid"],
            value["enrollment_digest"],
            value["issuer_trust_digest"],
            expires,
            value.get("csr_sha256"),
            chain,
            _sha(canonical_json(intent)),
        )
    except (ValueError, TypeError, UnicodeError, KeyError, RecursionError):
        raise CredentialContractError("Invalid worker credential request") from None


def _document(request: CredentialRequest) -> dict:
    value: dict[str, object] = {
        "schema_version": 1,
        "operation": request.operation,
        "registration_id": request.registration_id,
        "pod_uid": request.pod_uid,
        "enrollment_digest": request.enrollment_digest,
        "issuer_trust_digest": request.issuer_trust_digest,
        "expires_at": _utc(request.expires_at),
    }
    value.update(_purpose_document(request.purpose))
    if request.operation == "install":
        if request.certificate_chain_pem is None:
            raise CredentialContractError("Invalid worker credential request")
        value.update(
            csr_sha256=request.csr_sha256,
            certificate_chain_pem=request.certificate_chain_pem.decode("ascii"),
        )
    return value


def encode_request(request: CredentialRequest) -> bytes:
    raw = canonical_json(_document(request))
    _require(parse_request(raw) == request)
    return raw


def prepare_request(expected: WorkerInputs, issuer_trust_digest: str) -> CredentialRequest:
    return parse_request(
        canonical_json(
            {
                "schema_version": 1,
                "operation": "prepare",
                "registration_id": expected.registration_id,
                "pod_uid": expected.pod.uid,
                "enrollment_digest": enrollment_digest(expected),
                "issuer_trust_digest": issuer_trust_digest,
                "expires_at": _utc(expected.expires_at),
                **_purpose_document(expected.purpose),
            }
        )
    )


def install_request(
    expected: WorkerInputs, issuer_trust_digest: str, csr_sha256: str, certificate_chain_pem: bytes
) -> CredentialRequest:
    value = _document(prepare_request(expected, issuer_trust_digest))
    value.update(
        operation="install",
        csr_sha256=csr_sha256,
        certificate_chain_pem=certificate_chain_pem.decode("ascii"),
    )
    return parse_request(canonical_json(value))


def parse_response(raw: bytes, expected: CredentialRequest) -> CredentialResponse:
    try:
        value = strict_json(raw, max_bytes=MAX_RESPONSE_BYTES)
        extra = (
            {"csr_pem"}
            if expected.operation == "prepare"
            else {"certificate_sha256", "certificate_chain_digest"}
        )
        echo_fields = _ECHO | set(_purpose_document(expected.purpose))
        _require(
            type(value) is dict
            and set(value)
            == echo_fields
            | {
                "request_digest",
                "csr_sha256",
                "spki_sha256",
            }
            | extra
        )
        echo = _document(expected)
        for name in echo_fields:
            _require(type(value[name]) is type(echo[name]) and value[name] == echo[name])
        _require(value["request_digest"] == expected.request_digest)
        for name in ("csr_sha256", "spki_sha256"):
            _digest(value[name])
        if expected.operation == "prepare":
            _require(type(value["csr_pem"]) is str)
            pem = value["csr_pem"].encode("ascii")
            _require(0 < len(pem) <= MAX_CSR_BYTES)
            csr = x509.load_pem_x509_csr(pem)
            _require(csr.is_signature_valid and csr.public_bytes(Encoding.PEM) == pem)
            public = csr.public_key()
            _require(
                isinstance(public, ec.EllipticCurvePublicKey)
                and isinstance(public.curve, ec.SECP256R1)
            )
            _require(_sha(csr.public_bytes(Encoding.DER)) == value["csr_sha256"])
            _require(
                _sha(csr.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo))
                == value["spki_sha256"]
            )
        else:
            _require(value["csr_sha256"] == expected.csr_sha256)
            if expected.certificate_chain_pem is None:
                raise CredentialContractError("Invalid worker credential response")
            chain = _certificates(expected.certificate_chain_pem)
            _require(
                value["certificate_chain_digest"]
                == certificate_chain_digest(expected.certificate_chain_pem)
            )
            _require(value["certificate_sha256"] == _sha(chain[0].public_bytes(Encoding.DER)))
            _require(
                value["spki_sha256"]
                == _sha(
                    chain[0]
                    .public_key()
                    .public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
                )
            )
        return CredentialResponse(MappingProxyType(value))
    except (ValueError, TypeError, UnicodeError, KeyError, RecursionError):
        raise CredentialContractError("Invalid worker credential response") from None


def encode_response(document: Mapping[str, object], expected: CredentialRequest) -> bytes:
    raw = canonical_json(dict(document))
    parse_response(raw, expected)
    return raw


def _purpose_document(purpose: WorkerPurpose) -> dict[str, str]:
    selected = checked_purpose(purpose)
    return {} if selected == INITIAL_CREATE else {PURPOSE_FIELD: selected.operation}


def custody_directory(purpose: WorkerPurpose) -> Path:
    selected = checked_purpose(purpose)
    if selected == INITIAL_CREATE:
        return Path(PRIVATE_DIRECTORY)
    return Path(IDENTITY_MOUNT) / selected.directory_name


def check_transport_binding(
    scope: dict, expected: WorkerInputs, installed: CredentialRequest, response: bytes
) -> None:
    """Check actual TLS peer correspondence only; never current registration or authority."""
    from .transport import peer_from_scope

    try:
        _require(installed.operation == "install")
        _require(installed == parse_request(encode_request(installed)))
        _require(
            (
                installed.purpose,
                installed.registration_id,
                installed.pod_uid,
                installed.enrollment_digest,
                installed.expires_at,
            )
            == (
                checked_purpose(expected.purpose),
                expected.registration_id,
                expected.pod.uid,
                enrollment_digest(expected),
                expected.expires_at,
            )
        )
        receipt = parse_response(response, installed).as_dict()
        peer = peer_from_scope(scope)
        _require(peer.fingerprint == receipt["certificate_sha256"])
        _require(peer.not_before <= datetime.now(UTC) < min(peer.not_after, installed.expires_at))
    except (ValueError, TypeError, KeyError, AttributeError):
        raise CredentialContractError("Worker credential transport mismatch") from None
