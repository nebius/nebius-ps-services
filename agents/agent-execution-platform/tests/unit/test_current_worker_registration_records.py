"""Detached current record correspondence, never original or current authority."""

import copy
import dataclasses
import hashlib
import json

import pytest
from tests.unit.test_worker_registration_records import fixture

from ai_support.contracts import canonical_json
from ai_support.deployment_control import current_worker_registration_records as current
from ai_support.deployment_control import worker_registration_records as historical
from ai_support.deployment_control.current_worker_purposes import (
    CASE_MESSAGE,
    INITIAL_CREATE,
    LOAD_COMMANDS,
    PURPOSES,
    SEAL_GENERATION,
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def current_fixture(purpose=CASE_MESSAGE):
    enrollment, installer, evidence, receipt = fixture()
    selected = json.loads(enrollment)
    selected["operation"] = purpose.operation
    selected["audience"] = purpose.audience
    enrollment = canonical_json(selected)
    evidence["enrollment_sha256"] = sha(enrollment)
    response = evidence["install_response"]
    response["enrollment_digest"] = sha(enrollment)
    intent = {
        "schema_version": 1,
        "operation": "install",
        "registration_id": response["registration_id"],
        "pod_uid": response["pod_uid"],
        "enrollment_digest": sha(enrollment),
        "issuer_trust_digest": evidence["issuer_trust_digest"],
        "expires_at": response["expires_at"],
        "csr_sha256": evidence["csr_sha256"],
        "certificate_chain_digest": evidence["certificate_chain_digest"],
    }
    if purpose != INITIAL_CREATE:
        response["credential_purpose"] = purpose.operation
        intent["credential_purpose"] = purpose.operation
    response["request_digest"] = sha(canonical_json(intent))
    proof = canonical_json(evidence)
    receipt.update(
        enrollment_sha256=sha(enrollment),
        evidence_sha256=sha(proof),
        request_sha256=current.registration_request_digest(enrollment, proof),
    )
    return enrollment, installer, evidence, receipt


def test_initial_all_record_bytes_hashes_errors_and_value_types_are_identical():
    enrollment, installer, evidence, receipt = fixture()
    proof = canonical_json(evidence)
    raw = canonical_json(receipt)
    assert current.parse_enrollment(enrollment) == historical.parse_enrollment(enrollment)
    assert current.parse_evidence(proof, enrollment=enrollment) == historical.parse_evidence(
        proof, enrollment=enrollment
    )
    assert current.parse_receipt(
        raw, enrollment=enrollment, evidence=proof
    ) == historical.parse_receipt(raw, enrollment=enrollment, evidence=proof)
    assert current.encode_evidence(evidence, enrollment=enrollment) == proof
    assert current.encode_receipt(receipt, enrollment=enrollment, evidence=proof) == raw
    assert current.registration_request_digest(
        enrollment, proof
    ) == historical.registration_request_digest(enrollment, proof)
    current.validate_original_installer_inputs(
        proof, enrollment=enrollment, installer_inputs=installer
    )
    for name in (
        "EnrollmentRecord",
        "RegistrationEvidence",
        "RegistrationReceipt",
        "WorkerRegistrationRecordError",
    ):
        assert getattr(current, name) is getattr(historical, name)


@pytest.mark.parametrize("purpose", [INITIAL_CREATE, CASE_MESSAGE, LOAD_COMMANDS, SEAL_GENERATION])
def test_current_owner_is_closed_immutable_and_does_not_call_historical_parsers(
    purpose, monkeypatch
):
    enrollment, installer, evidence, receipt = current_fixture(purpose)

    def forbidden(*_, **__):
        pytest.fail("current owner called a historical parser")

    for name in (
        "parse_enrollment",
        "parse_evidence",
        "parse_receipt",
        "registration_intent_digest",
    ):
        monkeypatch.setattr(historical, name, forbidden)
    raw = current.encode_evidence(evidence, enrollment=enrollment)
    proof = current.parse_evidence(raw, enrollment=enrollment)
    current.validate_original_installer_inputs(
        raw, enrollment=enrollment, installer_inputs=installer
    )
    result = current.parse_receipt(
        current.encode_receipt(receipt, enrollment=enrollment, evidence=raw),
        enrollment=enrollment,
        evidence=raw,
    )
    for record in (current.parse_enrollment(enrollment), proof, result):
        detached = record.as_dict()
        detached.clear()
        assert record.as_dict()
        with pytest.raises(dataclasses.FrozenInstanceError):
            record.sha256 = "changed"
        assert not hasattr(record, "__dict__") and "tenant-one" not in repr(record)


@pytest.mark.parametrize(
    "purpose",
    [
        p
        for p in PURPOSES
        if p not in (INITIAL_CREATE, CASE_MESSAGE, LOAD_COMMANDS, SEAL_GENERATION)
    ],
)
def test_other_preparation_profiles_never_become_enrollment(purpose):
    enrollment, *_ = fixture()
    document = json.loads(enrollment)
    document.update(operation=purpose.operation, audience=purpose.audience)
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.parse_enrollment(canonical_json(document))


@pytest.mark.parametrize("part", ["enrollment", "evidence", "receipt"])
@pytest.mark.parametrize(
    "fault", ["space", "bytearray", "duplicate", "overflow", "invalid_utf8", "array"]
)
def test_message_records_require_exact_bounded_canonical_bytes(part, fault):
    enrollment, _, evidence, receipt = current_fixture()
    proof = canonical_json(evidence)
    raw = {"enrollment": enrollment, "evidence": proof, "receipt": canonical_json(receipt)}[part]
    maximum = {"enrollment": 8192, "evidence": 32768, "receipt": 4096}[part]
    bad = {
        "space": raw + b" ",
        "bytearray": bytearray(raw),
        "duplicate": b'{"x":1,"x":1}',
        "overflow": b" " * (maximum + 1),
        "invalid_utf8": b'"\xff"',
        "array": b"[]",
    }[fault]
    with pytest.raises(current.WorkerRegistrationRecordError):
        if part == "enrollment":
            current.parse_enrollment(bad)
        elif part == "evidence":
            current.parse_evidence(bad, enrollment=enrollment)
        else:
            current.parse_receipt(bad, enrollment=enrollment, evidence=proof)


@pytest.mark.parametrize(
    "path,value",
    [
        (("schema_version",), True),
        (("schema_version",), 1.0),
        (("install_response", "credential_purpose"), "commit_initial_create"),
        (("install_response", "credential_purpose"), "load_case_commands"),
        (("install_response", "credential_purpose"), None),
        (("install_response", "request_digest"), "0" * 64),
        (("install_response", "enrollment_digest"), "0" * 64),
        (("install_response", "schema_version"), True),
        (("install_response", "operation"), "prepare"),
        (("install_response", "unexpected"), "value"),
        (("issuer_trust_digest",), "0" * 64),
        (("worker_before", "tenant_id"), "other"),
        (("worker_after", "pod", "uid"), "other"),
        (("worker_after", "deployment_generation"), True),
        (("worker_after", "deployment_generation"), 2),
        (("recovery_generation",), "other"),
    ],
)
def test_message_evidence_rejects_crossed_purpose_digest_type_and_original_joins(path, value):
    enrollment, _, evidence, _ = current_fixture()
    changed = copy.deepcopy(evidence)
    target = changed
    for name in path[:-1]:
        target = target[name]
    target[path[-1]] = value
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.parse_evidence(
            json.dumps(changed, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(),
            enrollment=enrollment,
        )


@pytest.mark.parametrize("purpose", [INITIAL_CREATE, CASE_MESSAGE, LOAD_COMMANDS, SEAL_GENERATION])
def test_purpose_discriminator_is_required_only_for_noninitial_enrollment(purpose):
    enrollment, _, evidence, _ = current_fixture(purpose)
    if purpose != INITIAL_CREATE:
        evidence["install_response"].pop("credential_purpose")
    else:
        evidence["install_response"]["credential_purpose"] = purpose.operation
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.encode_evidence(evidence, enrollment=enrollment)


@pytest.mark.parametrize(
    "field",
    [
        "issuer_trust_digest",
        "certificate_sha256",
        "certificate_chain_digest",
        "installer_inputs_sha256",
        "recovery_generation",
    ],
)
def test_message_intent_preserves_every_original_pin(field):
    enrollment, installer, evidence, _ = current_fixture()
    proof = canonical_json(evidence)
    values = {
        name: evidence[name]
        for name in (
            "issuer_trust_digest",
            "certificate_sha256",
            "certificate_chain_digest",
            "installer_inputs_sha256",
            "recovery_generation",
        )
    }
    original = current.registration_request_digest(enrollment, proof)
    values[field] = "different" if field == "recovery_generation" else "f" * 64
    if field == "recovery_generation":
        with pytest.raises(ValueError):
            current.registration_intent_digest(enrollment, **values)
    else:
        assert current.registration_intent_digest(enrollment, **values) != original
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.validate_original_installer_inputs(
            proof, enrollment=enrollment, installer_inputs=installer + b" "
        )


def test_system_errors_are_not_normalized_or_swallowed(monkeypatch):
    enrollment, *_ = fixture()

    def failed(*_, **__):
        raise OSError("declared system failure")

    monkeypatch.setattr(current, "parse_worker_inputs", failed)
    with pytest.raises(OSError, match="declared system failure"):
        current.parse_enrollment(enrollment)


@pytest.mark.parametrize("replacement", [CASE_MESSAGE.operation, "seal_case_generation", None])
def test_loader_evidence_rejects_wrong_purpose_even_with_recomputed_request_digest(replacement):
    enrollment, _, evidence, _ = current_fixture(LOAD_COMMANDS)
    response = evidence["install_response"]
    response["credential_purpose"] = replacement
    intent = {
        "schema_version": 1,
        "operation": "install",
        "registration_id": response["registration_id"],
        "pod_uid": response["pod_uid"],
        "enrollment_digest": response["enrollment_digest"],
        "issuer_trust_digest": evidence["issuer_trust_digest"],
        "expires_at": response["expires_at"],
        "csr_sha256": evidence["csr_sha256"],
        "certificate_chain_digest": evidence["certificate_chain_digest"],
        "credential_purpose": replacement,
    }
    response["request_digest"] = sha(canonical_json(intent))
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.parse_evidence(canonical_json(evidence), enrollment=enrollment)


@pytest.mark.parametrize("part", ["service_role", "audience", "operation"])
def test_loader_enrollment_requires_the_complete_closed_tuple(part):
    enrollment, *_ = current_fixture(LOAD_COMMANDS)
    changed = json.loads(enrollment)
    changed[part] = "foreign"
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.parse_enrollment(canonical_json(changed))


def test_loader_evidence_and_receipt_cannot_substitute_message_enrollment():
    enrollment, _, evidence, receipt = current_fixture(LOAD_COMMANDS)
    message = json.loads(enrollment)
    message["operation"] = CASE_MESSAGE.operation
    raw = canonical_json(message)
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.parse_evidence(canonical_json(evidence), enrollment=raw)
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.parse_receipt(
            canonical_json(receipt), enrollment=raw, evidence=canonical_json(evidence)
        )


def test_seal_enrollment_evidence_receipt_and_originals_are_closed():
    enrollment, installer, evidence, receipt = current_fixture(SEAL_GENERATION)
    assert current.parse_enrollment(enrollment).canonical_bytes == enrollment
    proof = canonical_json(evidence)
    assert current.encode_evidence(evidence, enrollment=enrollment) == proof
    assert current.encode_receipt(receipt, enrollment=enrollment, evidence=proof) == canonical_json(
        receipt
    )
    current.validate_original_installer_inputs(
        proof, enrollment=enrollment, installer_inputs=installer
    )
    assert evidence["install_response"]["credential_purpose"] == SEAL_GENERATION.operation


@pytest.mark.parametrize(
    "replacement", [INITIAL_CREATE.operation, CASE_MESSAGE.operation, LOAD_COMMANDS.operation, None]
)
def test_seal_refuses_crossed_purpose_with_recomputed_request_digest(replacement):
    enrollment, _, evidence, _ = current_fixture(SEAL_GENERATION)
    response = evidence["install_response"]
    response["credential_purpose"] = replacement
    intent = {
        name: response[name]
        for name in (
            "schema_version",
            "operation",
            "registration_id",
            "pod_uid",
            "enrollment_digest",
            "expires_at",
            "csr_sha256",
            "certificate_chain_digest",
            "credential_purpose",
        )
    }
    intent["issuer_trust_digest"] = evidence["issuer_trust_digest"]
    response["request_digest"] = sha(canonical_json(intent))
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.parse_evidence(canonical_json(evidence), enrollment=enrollment)


@pytest.mark.parametrize("part", ["service_role", "audience", "operation"])
def test_seal_enrollment_requires_the_complete_existing_tuple(part):
    enrollment, *_ = current_fixture(SEAL_GENERATION)
    changed = json.loads(enrollment)
    changed[part] = "foreign"
    with pytest.raises(current.WorkerRegistrationRecordError):
        current.parse_enrollment(canonical_json(changed))
