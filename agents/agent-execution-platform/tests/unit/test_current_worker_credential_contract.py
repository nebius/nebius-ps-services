"""Current preparation keeps historical bytes and shared immutable record identity."""

import hashlib
import json
from dataclasses import replace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from tests.unit.test_worker_credential_contract import csr, expected, issue, issuer, pem

from ai_support.contracts import canonical_json
from ai_support.deployment_control import current_worker_credential_contract as current
from ai_support.deployment_control import current_worker_inputs as inputs
from ai_support.deployment_control import current_worker_purposes as purposes
from ai_support.deployment_control import worker_credential_contract as historical
from ai_support.deployment_control import worker_inputs as historical_inputs
from ai_support.deployment_control import worker_purposes as historical_purposes


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def test_message_profile_binds_prepare_and_install_digests_and_distinct_custody():
    message = historical_purposes.WorkerPurpose(
        "asa-case-worker",
        "asa-case-application",
        "commit_case_message",
        "private-commit-case-message",
    )
    selected = replace(expected(), purpose=message)
    enrollment = current.encode_enrollment(selected)
    assert inputs.parse_worker_inputs(enrollment) == selected
    request = current.prepare_request(selected, "a" * 64)
    document = json.loads(current.encode_request(request))
    assert document["credential_purpose"] == "commit_case_message"
    assert request.request_digest == sha(canonical_json(document))
    assert current.custody_directory(message) != current.custody_directory(purposes.INITIAL_CREATE)
    authority = issuer()
    _, signing_request = csr()
    chain = pem(issue(signing_request, authority)) + pem(authority[1])
    install = current.install_request(
        selected, "a" * 64, sha(signing_request.public_bytes(Encoding.DER)), chain
    )
    intent = json.loads(current.encode_request(install))
    intent.pop("certificate_chain_pem")
    intent["certificate_chain_digest"] = current.certificate_chain_digest(chain)
    assert install.request_digest == sha(canonical_json(intent))
    intent.pop("credential_purpose")
    assert install.request_digest != sha(canonical_json(intent))


def prepared(request, signing_request):
    document = json.loads(current.encode_request(request))
    document.pop("issuer_trust_digest")
    document.update(
        request_digest=request.request_digest,
        csr_pem=pem(signing_request).decode(),
        csr_sha256=sha(signing_request.public_bytes(Encoding.DER)),
        spki_sha256=sha(
            signing_request.public_key().public_bytes(
                Encoding.DER, PublicFormat.SubjectPublicKeyInfo
            )
        ),
    )
    return document


def test_shared_value_types_and_original_constants_keep_exact_identity():
    for name in ("CredentialRequest", "CredentialResponse", "CredentialContractError"):
        assert getattr(current, name) is getattr(historical, name)
    assert inputs.WorkerInputs is historical_inputs.WorkerInputs
    assert purposes.WorkerPurpose is historical_purposes.WorkerPurpose
    for name in ("INITIAL_CREATE", "JIRA_PREPARE", "JIRA_EFFECT"):
        assert getattr(purposes, name) is getattr(historical_purposes, name)
    assert purposes.PURPOSES[:3] == historical_purposes.PURPOSES
    assert len(purposes.PURPOSES) == 6


@pytest.mark.parametrize("purpose", historical_purposes.PURPOSES)
def test_original_three_purposes_keep_enrollment_request_response_bytes_and_digests(purpose):
    selected = replace(expected(), purpose=purpose)
    raw = historical.encode_enrollment(selected)
    assert current.encode_enrollment(selected) == raw
    assert inputs.parse_worker_inputs(raw) == historical_inputs.parse_worker_inputs(raw) == selected
    assert current.enrollment_digest(selected) == historical.enrollment_digest(selected)
    authority = issuer()
    _, signing_request = csr()
    chain = pem(issue(signing_request, authority)) + pem(authority[1])
    trust = current.certificate_chain_digest(pem(authority[1]))
    assert trust == historical.certificate_chain_digest(pem(authority[1]))
    assert current.prepare_request(selected, trust) == historical.prepare_request(selected, trust)
    assert current.install_request(
        selected, trust, sha(signing_request.public_bytes(Encoding.DER)), chain
    ) == historical.install_request(
        selected, trust, sha(signing_request.public_bytes(Encoding.DER)), chain
    )
    for request in (
        historical.prepare_request(selected, trust),
        historical.install_request(
            selected, trust, sha(signing_request.public_bytes(Encoding.DER)), chain
        ),
    ):
        encoded = historical.encode_request(request)
        parsed = current.parse_request(encoded)
        assert type(parsed) is historical.CredentialRequest
        assert parsed == request
        assert current.encode_request(parsed) == encoded
        assert parsed.request_digest == request.request_digest
        if request.operation == "prepare":
            document = prepared(request, signing_request)
        else:
            document = json.loads(encoded)
            document.pop("issuer_trust_digest")
            document.pop("certificate_chain_pem")
            # The actual installed leaf is the first certificate in the frozen chain.
            leaf = x509.load_pem_x509_certificates(chain)[0]
            document.update(
                request_digest=request.request_digest,
                certificate_sha256=sha(leaf.public_bytes(Encoding.DER)),
                certificate_chain_digest=current.certificate_chain_digest(chain),
                spki_sha256=sha(
                    leaf.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
                ),
            )
        response = historical.encode_response(document, request)
        assert current.encode_response(document, parsed) == response
        assert current.parse_response(response, parsed) == historical.parse_response(
            response, request
        )
        assert type(current.parse_response(response, parsed)) is historical.CredentialResponse
        assert current.custody_directory(purpose) == historical.custody_directory(purpose)


@pytest.mark.parametrize(
    "purpose", [purposes.LOAD_COMMANDS, purposes.SEAL_GENERATION, purposes.CASE_MESSAGE]
)
def test_current_new_profiles_never_use_or_expand_historical_parsers(purpose, monkeypatch):
    selected = replace(expected(), purpose=purpose)
    raw = current.encode_enrollment(selected)
    with pytest.raises(ValueError):
        historical_inputs.parse_worker_inputs(raw)
    with pytest.raises(ValueError):
        historical.encode_enrollment(selected)

    def forbidden(*args, **kwargs):
        pytest.fail("current parser delegated to historical behavior")

    monkeypatch.setattr(historical_inputs, "parse_worker_inputs", forbidden)
    monkeypatch.setattr(historical, "parse_request", forbidden)
    monkeypatch.setattr(historical_purposes, "purpose_for", forbidden)
    assert inputs.parse_worker_inputs(raw) == selected
    request = current.prepare_request(selected, "a" * 64)
    assert current.parse_request(current.encode_request(request)) == request
    _, signing_request = csr()
    response = current.encode_response(prepared(request, signing_request), request)
    assert (
        current.parse_response(response, request).as_dict()["credential_purpose"]
        == purpose.operation
    )


@pytest.mark.parametrize("purpose", purposes.PURPOSES)
@pytest.mark.parametrize("fault", ["missing", "crossed", "unexpected"])
def test_current_six_profile_response_echoes_remain_closed(purpose, fault):
    request = current.prepare_request(replace(expected(), purpose=purpose), "a" * 64)
    _, signing_request = csr()
    document = prepared(request, signing_request)
    assert current.parse_response(current.encode_response(document, request), request)
    if fault == "missing":
        document.pop(
            current.PURPOSE_FIELD if current.PURPOSE_FIELD in document else "registration_id"
        )
    elif fault == "crossed":
        document[current.PURPOSE_FIELD] = next(
            p for p in purposes.PURPOSES if p != purpose
        ).operation
    else:
        document["audience"] = purpose.audience
    with pytest.raises(current.CredentialContractError):
        current.parse_response(canonical_json(document), request)
