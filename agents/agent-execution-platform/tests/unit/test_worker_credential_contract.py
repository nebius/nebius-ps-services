"""Wire-contract controls using real local CSR/certificate encodings, no network."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from tests.unit.test_kubernetes_worker_ownership import expectations

from ai_support.contracts import canonical_json
from ai_support.deployment_control import worker_credential_contract as contract
from ai_support.deployment_control.worker_inputs import parse_worker_inputs
from ai_support.deployment_control.worker_purposes import PURPOSES


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def expected():
    return parse_worker_inputs(canonical_json(expectations(datetime.now(UTC))))


def csr(key=None):
    key = key or ec.generate_private_key(ec.SECP256R1())
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "worker")]))
        .sign(key, hashes.SHA256())
    )
    return key, request


def issuer():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "controlled issuer")])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    return key, certificate


def issue(request, authority, *, expired=False, ca=False, client=True):
    key, parent = authority
    now = datetime.now(UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(request.subject)
        .issuer_name(parent.subject)
        .public_key(request.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=2))
        .not_valid_after(now + timedelta(minutes=-1 if expired else 30))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True)
        .add_extension(
            x509.KeyUsage(True, False, False, False, False, ca, ca, False, False), critical=True
        )
        .add_extension(
            x509.ExtendedKeyUsage(
                [ExtendedKeyUsageOID.CLIENT_AUTH if client else ExtendedKeyUsageOID.SERVER_AUTH]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )


def pem(certificate):
    return certificate.public_bytes(serialization.Encoding.PEM)


def prepared(request, signing_request):
    document = json.loads(contract.encode_request(request))
    document.pop("issuer_trust_digest")
    document.update(
        request_digest=request.request_digest,
        csr_pem=pem(signing_request).decode(),
        csr_sha256=sha(signing_request.public_bytes(serialization.Encoding.DER)),
        spki_sha256=sha(
            signing_request.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        ),
    )
    return document


def test_complete_enrollment_digest_and_immutable_wire_round_trip():
    raw = expectations(datetime.now(UTC))
    encoded = contract.encode_enrollment(parse_worker_inputs(canonical_json(raw)))
    assert encoded == canonical_json(raw)
    assert contract.enrollment_digest(parse_worker_inputs(canonical_json(raw))) == sha(
        canonical_json(raw)
    )
    request = contract.prepare_request(expected(), "a" * 64)
    assert contract.parse_request(contract.encode_request(request)) == request
    _, signing_request = csr()
    response = contract.parse_response(
        contract.encode_response(prepared(request, signing_request), request), request
    )
    with pytest.raises(TypeError):
        response.document["pod_uid"] = "changed"
    assert "BEGIN" not in repr(request) + repr(response)


def test_enrollment_encoding_retains_complete_pod_and_fixed_normalization():
    value = expectations(datetime(2026, 12, 4, tzinfo=UTC))
    original = canonical_json(value)
    expected = parse_worker_inputs(original)
    assert contract.encode_enrollment(expected) == original
    assert contract.enrollment_digest(expected) == sha(original)
    for field in ("name", "uid", "container_name", "service_account_name", "image"):
        changed = json.loads(original)
        changed["pod"][field] = (
            "registry.example/other/image@sha256:" + "a" * 64 if field == "image" else "different"
        )
        candidate = parse_worker_inputs(canonical_json(changed))
        assert contract.encode_enrollment(candidate) == canonical_json(changed)
        assert contract.enrollment_digest(candidate) != contract.enrollment_digest(expected)


@pytest.mark.parametrize(
    "change",
    [
        lambda v: v.update(extra=True),
        lambda v: v.update(schema_version=True),
        lambda v: v.update(operation="reset"),
        lambda v: v.update(pod_uid="bad\n"),
        lambda v: v.update(enrollment_digest="A" * 64),
        lambda v: v.update(expires_at="2030-01-01"),
    ],
)
def test_closed_request_refuses_malformed_fields(change):
    value = json.loads(contract.encode_request(contract.prepare_request(expected(), "a" * 64)))
    change(value)
    with pytest.raises(contract.CredentialContractError):
        contract.parse_request(canonical_json(value))


def test_duplicate_keys_and_bounded_requests():
    for raw in (
        b'{"schema_version":1,"schema_version":1}',
        b" " * (contract.MAX_REQUEST_BYTES + 1),
    ):
        with pytest.raises(contract.CredentialContractError):
            contract.parse_request(raw)


def test_chain_order_and_pem_format_are_semantic():
    authority = issuer()
    _, signing_request = csr()
    chain = pem(issue(signing_request, authority)) + pem(authority[1])
    first = contract.install_request(expected(), "a" * 64, "b" * 64, chain)
    changed_format = chain.replace(b"\n", b"\r\n")
    second = contract.parse_request(
        contract.encode_request(first).replace(
            chain.decode().replace("\n", "\\n").encode(),
            changed_format.decode().replace("\r", "\\r").replace("\n", "\\n").encode(),
        )
    )
    assert second.request_digest == first.request_digest
    assert contract.certificate_chain_digest(chain) != contract.certificate_chain_digest(
        pem(authority[1]) + pem(issue(signing_request, authority))
    )
    for invalid in (
        chain + b"garbage",
        pem(authority[1]) * 2,
        b" " * (contract.MAX_CHAIN_BYTES + 1),
    ):
        with pytest.raises(contract.CredentialContractError):
            contract.certificate_chain_digest(invalid)


@pytest.mark.parametrize(
    "field",
    [
        "request_digest",
        "csr_sha256",
        "spki_sha256",
        "registration_id",
        "pod_uid",
        "enrollment_digest",
        "expires_at",
    ],
)
def test_response_cannot_rebind_or_fabricate_csr(field):
    request = contract.prepare_request(expected(), "a" * 64)
    _, signing_request = csr()
    value = prepared(request, signing_request)
    value[field] = "wrong"
    with pytest.raises(contract.CredentialContractError):
        contract.parse_response(canonical_json(value), request)


@pytest.mark.parametrize("purpose", PURPOSES)
@pytest.mark.parametrize("fault", ["missing", "crossed", "unexpected"])
def test_profile_response_echo_is_closed_and_cannot_be_rebound(purpose, fault):
    request = contract.prepare_request(replace(expected(), purpose=purpose), "a" * 64)
    _, signing_request = csr()
    value = prepared(request, signing_request)
    assert contract.parse_response(contract.encode_response(value, request), request)
    if fault == "missing":
        value.pop(contract.PURPOSE_FIELD if contract.PURPOSE_FIELD in value else "registration_id")
    elif fault == "crossed":
        other = next(p for p in PURPOSES if p != purpose)
        value[contract.PURPOSE_FIELD] = other.operation
    else:
        value["audience"] = purpose.audience
    with pytest.raises(contract.CredentialContractError):
        contract.parse_response(canonical_json(value), request)
