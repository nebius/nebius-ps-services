"""Inert retained-record controls; no registrar, database or Kubernetes proof."""

import copy
import dataclasses
import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives import serialization
from tests.unit.test_kubernetes_ownership import expectations as installer_expectations
from tests.unit.test_kubernetes_worker_ownership import expectations
from tests.unit.test_worker_credential_contract import csr, issue, issuer, pem

from ai_support.contracts import canonical_json
from ai_support.deployment_control import worker_credential_contract as credential
from ai_support.deployment_control import worker_registration_records as records
from ai_support.deployment_control.kubernetes_ownership import KubernetesOwnershipObservation
from ai_support.deployment_control.kubernetes_worker_ownership import KubernetesWorkerObservation
from ai_support.deployment_control.worker_inputs import parse_worker_inputs

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def utc(seconds=0):
    return (NOW + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def fixture():
    enrollment = expectations(NOW)
    inputs = installer_expectations(NOW)
    inputs.update(deployment_id=enrollment["deployment_id"])
    inputs["workload_namespace"] = copy.deepcopy(enrollment["namespace"])
    enrollment_raw, installer_raw = canonical_json(enrollment), canonical_json(inputs)
    expected = parse_worker_inputs(enrollment_raw)
    _, request = csr()
    authority = issuer()
    certificate = issue(request, authority)
    chain = pem(certificate) + pem(authority[1])
    install = credential.install_request(
        expected, "a" * 64, sha(request.public_bytes(serialization.Encoding.DER)), chain
    )
    install_response = json.loads(credential.encode_request(install))
    install_response.pop("issuer_trust_digest")
    install_response.pop("certificate_chain_pem")
    install_response.update(
        request_digest=install.request_digest,
        spki_sha256=sha(
            request.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        ),
        certificate_sha256=sha(certificate.public_bytes(serialization.Encoding.DER)),
        certificate_chain_digest=credential.certificate_chain_digest(chain),
    )
    credential.parse_response(canonical_json(install_response), install)
    worker = {
        name: enrollment[name]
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
            "release_manifest_digest",
            "configuration_digest",
            "recovery_generation",
        )
    }
    worker.update(
        registration_instance_id=expected.pod.uid,
        **{
            name: dict(
                name=enrollment[name]["name"],
                uid=enrollment[name]["uid"],
                resource_version="opaque/1",
            )
            for name in ("namespace", "deployment", "replica_set", "pod")
        },
        deployment_generation=1,
        replica_set_generation=1,
        container_name=expected.container_name,
        service_account_name=expected.service_account_name,
        declared_image=expected.image,
        observed_image_id="runtime://opaque-image-id",
        started_at=utc(),
        completed_at=utc(1),
        expires_at=utc(120),
    )
    after = copy.deepcopy(worker)
    after.update(started_at=utc(2), completed_at=utc(3))
    after["pod"]["resource_version"] = "opaque/2"
    installer = {
        name: inputs[name]
        for name in (
            "deployment_id",
            "environment_id",
            "owner_id",
            "cluster_binding",
            "operation_id",
            "deployment_lock_id",
            "release_manifest_digest",
            "registration_instance_id",
        )
    }
    installer.update(
        **{
            name: dict(
                name=inputs[name]["name"],
                uid=inputs[name]["uid"],
                resource_version="opaque/installer",
            )
            for name in ("coordination_namespace", "workload_namespace", "lease", "job", "pod")
        },
        holder_identity=inputs["lease"]["holder_identity"],
        lease_duration_seconds=120,
        lease_transitions=0,
        initial_renew_time=utc(),
        latest_renew_time=utc(2),
        container_name=inputs["pod"]["container_name"],
        service_account_name=inputs["pod"]["service_account_name"],
        declared_image=inputs["pod"]["image"],
        observed_image_id="runtime://installer-image",
        started_at=utc(1),
        completed_at=utc(4),
        expires_at=utc(120),
    )
    evidence = dict(
        schema_version=1,
        enrollment_sha256=sha(enrollment_raw),
        issuer_trust_digest="a" * 64,
        **{
            name: install_response[name]
            for name in (
                "csr_sha256",
                "spki_sha256",
                "certificate_sha256",
                "certificate_chain_digest",
            )
        },
        install_response=install_response,
        worker_before=worker,
        worker_after=after,
        installer_observation=installer,
        installer_inputs_sha256=sha(installer_raw),
        recovery_generation=expected.recovery_generation,
    )
    evidence_raw = canonical_json(evidence)
    receipt = dict(
        command_id=expected.command_id,
        request_sha256=records.registration_request_digest(enrollment_raw, evidence_raw),
        registration_id=expected.registration_id,
        action="register-case-worker",
        deployment_id=expected.deployment_id,
        environment_id=expected.environment_id,
        expected_revision=0,
        revision=1,
        migration_role="fixture_migration",
        recorded_at=utc(5),
        enrollment_sha256=sha(enrollment_raw),
        certificate_sha256=evidence["certificate_sha256"],
        evidence_sha256=sha(evidence_raw),
    )
    return enrollment_raw, installer_raw, evidence, receipt


def parse_evidence(raw, enrollment, installer):
    records.validate_original_installer_inputs(
        raw, enrollment=enrollment, installer_inputs=installer
    )
    return records.parse_evidence(raw, enrollment=enrollment)


def test_complete_canonical_round_trip_and_detached_immutable_records():
    enrollment, installer, evidence, receipt = fixture()
    raw = records.encode_evidence(evidence, enrollment=enrollment)
    proof = parse_evidence(raw, enrollment, installer)
    encoded = records.encode_receipt(receipt, enrollment=enrollment, evidence=raw)
    result = records.parse_receipt(encoded, enrollment=enrollment, evidence=raw)
    assert raw == canonical_json(evidence) and proof.sha256 == sha(raw)
    assert result.canonical_bytes == canonical_json(receipt)
    exposed = proof.as_dict()
    exposed["worker_before"]["pod"]["uid"] = "changed"
    assert proof.as_dict() == evidence
    for record in (records.parse_enrollment(enrollment), proof, result):
        with pytest.raises(dataclasses.FrozenInstanceError):
            record.sha256 = "changed"
        assert "tenant-one" not in repr(record) and not hasattr(record, "__dict__")
    assert {f.name for f in dataclasses.fields(KubernetesWorkerObservation)} - {
        "elapsed_seconds"
    } == records.WORKER_FIELDS
    assert {f.name for f in dataclasses.fields(KubernetesOwnershipObservation)} - {
        "elapsed_seconds",
        "lease_remaining_seconds",
    } == records.INSTALLER_FIELDS


@pytest.mark.parametrize("part", ["enrollment", "evidence", "receipt"])
@pytest.mark.parametrize(
    "kind", ["space", "duplicate", "bytearray", "overflow", "invalid_utf8", "non_object"]
)
def test_exact_wire_bytes_reject_aliases_and_oversize(part, kind):
    enrollment, installer, evidence, receipt = fixture()
    proof = canonical_json(evidence)
    raw = {"enrollment": enrollment, "evidence": proof, "receipt": canonical_json(receipt)}[part]
    maximum = {"enrollment": 8192, "evidence": 32768, "receipt": 4096}[part]
    bad = {
        "space": raw + b" ",
        "duplicate": b'{"x":1,"x":1}',
        "bytearray": bytearray(raw),
        "overflow": b" " * (maximum + 1),
        "invalid_utf8": b'"\xff"',
        "non_object": b"[]",
    }[kind]
    with pytest.raises(records.WorkerRegistrationRecordError):
        if part == "enrollment":
            records.parse_enrollment(bad)
        elif part == "evidence":
            parse_evidence(bad, enrollment, installer)
        else:
            records.parse_receipt(bad, enrollment=enrollment, evidence=proof)


@pytest.mark.parametrize(
    "path,value",
    [
        (("schema_version",), True),
        (("extra",), "value"),
        (("enrollment_sha256",), "0" * 64),
        (("installer_inputs_sha256",), "0" * 64),
        (("recovery_generation",), "other"),
        (("install_response", "operation"), "prepare"),
        (("install_response", "request_digest"), "0" * 64),
        (("install_response", "spki_sha256"), "0" * 64),
        (("install_response", "expires_at"), "2026-12-04T00:02:00+00:00"),
        (("worker_before", "tenant_id"), "other"),
        (("worker_after", "pod", "uid"), "other"),
        (("worker_after", "pod", "resource_version"), ""),
        (("worker_after", "deployment_generation"), True),
        (("worker_after", "deployment_generation"), 2),
        (("worker_after", "replica_set_generation"), 0),
        (("worker_after", "observed_image_id"), "changed"),
        (("worker_after", "started_at"), utc(0)),
        (("worker_after", "completed_at"), utc(120)),
        (("worker_after", "expires_at"), utc(121)),
        (("worker_after", "started_at"), "2026-12-04T00:00:02Z"),
        (("worker_after", "elapsed_seconds"), 1),
        (("worker_after", "pod", "extra"), "hidden"),
        (("installer_observation", "lease_duration_seconds"), True),
        (("installer_observation", "lease_duration_seconds"), 0),
        (("installer_observation", "lease_transitions"), -1),
        (("installer_observation", "latest_renew_time"), utc()),
        (("installer_observation", "expires_at"), utc(119)),
        (("installer_observation", "workload_namespace", "uid"), "other"),
        (("installer_observation", "release_manifest_digest"), "1" * 64),
        (("installer_observation", "container_name"), "other"),
    ],
)
def test_evidence_refuses_detached_or_malformed_original_associations(path, value):
    enrollment, installer, evidence, _ = fixture()
    at = evidence
    for name in path[:-1]:
        at = at[name]
    at[path[-1]] = value
    with pytest.raises(records.WorkerRegistrationRecordError):
        parse_evidence(canonical_json(evidence), enrollment, installer)


@pytest.mark.parametrize(
    "field,value",
    [
        ("revision", True),
        ("revision", 2),
        ("expected_revision", 1),
        ("action", "register"),
        ("migration_role", "_not_binding_role"),
        ("migration_role", "owner;SQL"),
        ("request_sha256", "0" * 64),
        ("evidence_sha256", "0" * 64),
        ("certificate_sha256", "0" * 64),
        ("command_id", "different"),
        ("recorded_at", utc(3)),
        ("recorded_at", utc(13)),
    ],
)
def test_receipt_associations_and_original_observation_deadlines(field, value):
    enrollment, installer, evidence, receipt = fixture()
    receipt[field] = value
    with pytest.raises(records.WorkerRegistrationRecordError):
        records.parse_receipt(
            canonical_json(receipt),
            enrollment=enrollment,
            evidence=canonical_json(evidence),
        )


def test_fresh_observation_times_do_not_change_semantic_retry_identity():
    enrollment, installer, evidence, _ = fixture()
    before = records.registration_request_digest(enrollment, canonical_json(evidence))
    for name in ("worker_before", "worker_after", "installer_observation"):
        for field in ("started_at", "completed_at"):
            previous = datetime.fromisoformat(evidence[name][field].replace("Z", "+00:00"))
            evidence[name][field] = (previous + timedelta(seconds=10)).strftime(
                "%Y-%m-%dT%H:%M:%S.%fZ"
            )
        evidence[name]["pod"]["resource_version"] = "new-observation-version"
    after = records.registration_request_digest(enrollment, canonical_json(evidence))
    assert before == after


def test_installer_original_digest_is_exact_bytes_not_normalized_json():
    enrollment, installer, evidence, _ = fixture()
    with pytest.raises(records.WorkerRegistrationRecordError):
        parse_evidence(canonical_json(evidence), enrollment, installer + b"\n")
    evidence["installer_inputs_sha256"] = sha(installer + b"\n")
    assert parse_evidence(canonical_json(evidence), enrollment, installer + b"\n")


@pytest.mark.parametrize("kind", ["alias", "cycle", "deep", "large", "custom", "boolean"])
def test_encoder_bounds_input_graph_before_serializing(kind):
    enrollment, installer, evidence, _ = fixture()
    if kind == "alias":
        evidence["worker_after"] = evidence["worker_before"]
    elif kind == "cycle":
        evidence["worker_after"] = evidence
    elif kind == "deep":
        value = {}
        evidence["worker_after"] = value
        for _ in range(33):
            value["nested"] = {}
            value = value["nested"]
    elif kind == "large":
        evidence["worker_after"] = "x" * (records.MAX_EVIDENCE_BYTES + 1)
    elif kind == "custom":

        class Custom:
            def __str__(self):
                raise AssertionError("custom serialization was invoked")

        evidence["worker_after"] = Custom()
    else:
        evidence["schema_version"] = True
    with pytest.raises(records.WorkerRegistrationRecordError) as error:
        records.encode_evidence(evidence, enrollment=enrollment)
    assert str(error.value) == "Invalid worker registration evidence"


@pytest.mark.parametrize("renewal_offset", [0, 3600])
def test_installer_protected_expiry_does_not_reconstruct_monotonic_lease(renewal_offset):
    enrollment, installer, evidence, _ = fixture()
    observation = evidence["installer_observation"]
    observation.update(
        lease_duration_seconds=5,
        initial_renew_time=utc(renewal_offset),
        latest_renew_time=utc(renewal_offset + 2),
    )
    # The owner measures renewal freshness monotonically; API renewal clocks
    # and the protected input expiry cannot reconstruct that live deadline.
    result = parse_evidence(canonical_json(evidence), enrollment, installer)
    assert result.as_dict()["installer_observation"]["expires_at"] == utc(120)


def test_retained_records_parse_without_original_installer_material(monkeypatch):
    enrollment, _, evidence, receipt = fixture()
    raw = canonical_json(evidence)

    def unavailable_original(*args, **kwargs):
        raise AssertionError("structural parsing attempted to reconstruct original inputs")

    monkeypatch.setattr(records, "parse_ownership_inputs", unavailable_original)
    retained = records.parse_evidence(raw, enrollment=enrollment)
    result = records.parse_receipt(canonical_json(receipt), enrollment=enrollment, evidence=raw)
    assert retained.canonical_bytes == raw
    assert records.encode_evidence(evidence, enrollment=enrollment) == raw
    assert result.canonical_bytes == canonical_json(receipt)
    assert records.encode_receipt(receipt, enrollment=enrollment, evidence=raw) == canonical_json(
        receipt
    )
    for value in (retained, result):
        assert {field.name for field in dataclasses.fields(value)} == {"canonical_bytes", "sha256"}


@pytest.mark.parametrize("changed", ["digest", "owner", "expiry"])
def test_structural_parse_does_not_authenticate_original_inputs(changed):
    enrollment, installer, evidence, receipt = fixture()
    if changed == "digest":
        evidence["installer_inputs_sha256"] = "0" * 64
    elif changed == "owner":
        evidence["installer_observation"]["owner_id"] = "other-owner"
    else:
        evidence["installer_observation"]["expires_at"] = utc(119)
    raw = records.encode_evidence(evidence, enrollment=enrollment)
    assert records.parse_evidence(raw, enrollment=enrollment).as_dict() == evidence
    receipt.update(
        evidence_sha256=sha(raw),
        request_sha256=records.registration_request_digest(enrollment, raw),
    )
    assert records.parse_receipt(canonical_json(receipt), enrollment=enrollment, evidence=raw)
    with pytest.raises(records.WorkerRegistrationRecordError) as error:
        records.validate_original_installer_inputs(
            raw, enrollment=enrollment, installer_inputs=installer
        )
    assert str(error.value) == "Invalid original installer input association"


@pytest.mark.parametrize(
    "path,value",
    [
        (("owner_id",), ""),
        (("operation_id",), True),
        (("deployment_lock_id",), "x" * 129),
        (("cluster_binding",), "other"),
        (("registration_instance_id",), "different-pod"),
        (("holder_identity",), "contains whitespace"),
        (("holder_identity",), "x" * 129),
        (("container_name",), "INVALID"),
        (("service_account_name",), "invalid/sa"),
        (("declared_image",), "registry.example/installer:mutable"),
        (("observed_image_id",), "x" * 1025),
        (("coordination_namespace", "name"), "invalid.name"),
        (("job", "uid"), ""),
        (("lease", "resource_version"), ""),
        (("pod", "extra"), "hidden"),
        (("expires_at",), "2026-12-04T00:02:00Z"),
        (("expires_at",), utc(4)),
        (("lease_remaining_seconds",), 1),
    ],
)
def test_structural_installer_parser_still_refuses_malformed_retained_fields(path, value):
    enrollment, _, evidence, _ = fixture()
    at = evidence["installer_observation"]
    for name in path[:-1]:
        at = at[name]
    at[path[-1]] = value
    with pytest.raises(records.WorkerRegistrationRecordError):
        records.parse_evidence(canonical_json(evidence), enrollment=enrollment)


@pytest.mark.parametrize(
    "path,value",
    [
        (("deployment_id",), "different"),
        (("environment_id",), "different"),
        (("owner_id",), "different"),
        (("cluster_binding",), "different"),
        (("operation_id",), "different"),
        (("deployment_lock_id",), "different"),
        (("registration_instance_id",), "different"),
        (("release_manifest_digest",), "sha256:" + "b" * 64),
        (("expires_at",), "2026-12-04T00:01:59Z"),
        (("coordination_namespace", "name"), "different"),
        (("coordination_namespace", "uid"), "different"),
        (("workload_namespace", "name"), "different"),
        (("workload_namespace", "uid"), "different"),
        (("lease", "name"), "different"),
        (("lease", "uid"), "different"),
        (("lease", "holder_identity"), "different"),
        (("job", "name"), "different"),
        (("job", "uid"), "different"),
        (("pod", "name"), "different"),
        (("pod", "uid"), "different"),
        (("pod", "container_name"), "different"),
        (("pod", "service_account_name"), "different"),
        (("pod", "image"), "registry.example/different/installer@sha256:" + "b" * 64),
    ],
)
def test_original_validator_checks_every_retained_input_pin_even_with_matching_digest(path, value):
    enrollment, installer, evidence, _ = fixture()
    supplied = json.loads(installer)
    at = supplied
    for name in path[:-1]:
        at = at[name]
    at[path[-1]] = value
    if path in (("registration_instance_id",), ("pod", "uid")):
        supplied["registration_instance_id"] = supplied["pod"]["uid"] = value
    actual = canonical_json(supplied)
    # These are well-formed, distinct input bytes, not malformed input shortcuts.
    records.parse_ownership_inputs(actual)
    evidence["installer_inputs_sha256"] = sha(actual)
    raw = records.encode_evidence(evidence, enrollment=enrollment)
    with pytest.raises(records.WorkerRegistrationRecordError) as error:
        records.validate_original_installer_inputs(
            raw, enrollment=enrollment, installer_inputs=actual
        )
    assert str(error.value) == "Invalid original installer input association"


@pytest.mark.parametrize("kind", ["empty", "bytearray", "oversize", "wrong_hash"])
def test_original_validator_refuses_missing_unbounded_or_changed_actual_bytes(kind):
    enrollment, installer, evidence, _ = fixture()
    actual = {
        "empty": b"",
        "bytearray": bytearray(installer),
        "oversize": installer + b" " * records.MAX_ENROLLMENT_BYTES,
        "wrong_hash": installer + b"\n",
    }[kind]
    with pytest.raises(records.WorkerRegistrationRecordError):
        records.validate_original_installer_inputs(
            canonical_json(evidence), enrollment=enrollment, installer_inputs=actual
        )


def test_original_association_returns_no_authority_and_does_not_mutate_retained_records():
    enrollment, installer, evidence, _ = fixture()
    raw = canonical_json(evidence)
    parsed = records.parse_evidence(raw, enrollment=enrollment)
    assert (
        records.validate_original_installer_inputs(
            raw, enrollment=enrollment, installer_inputs=installer
        )
        is None
    )
    assert parsed.canonical_bytes == raw and parsed.sha256 == sha(raw)
    assert {field.name for field in dataclasses.fields(parsed)} == {"canonical_bytes", "sha256"}


@pytest.mark.parametrize("identity", ["different_names", "same_identity", "contradictory_uid"])
def test_retained_installer_namespace_identity_relation(identity):
    enrollment, _, evidence, _ = fixture()
    observed = evidence["installer_observation"]
    coordination, workload = observed["coordination_namespace"], observed["workload_namespace"]
    if identity != "different_names":
        coordination["name"] = workload["name"]
        coordination["uid"] = (
            workload["uid"] if identity == "same_identity" else "contradictory-uid"
        )
    raw = canonical_json(evidence)
    if identity == "contradictory_uid":
        with pytest.raises(records.WorkerRegistrationRecordError):
            records.parse_evidence(raw, enrollment=enrollment)
    else:
        assert records.parse_evidence(raw, enrollment=enrollment).canonical_bytes == raw
