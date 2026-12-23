"""Pure protected-input and clipped-deadline controls, never registration proof."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from tests.unit.test_current_worker_registration_records import current_fixture
from tests.unit.test_worker_registration_records import fixture

from ai_support.contracts import canonical_json
from ai_support.deployment_control import current_worker_registration_records as current_records
from ai_support.deployment_control import worker_registration as registrar
from ai_support.deployment_control import worker_registration_io as custody
from ai_support.deployment_control import worker_registration_records as records
from ai_support.deployment_control.inputs import command


def test_protected_intent_matches_retained_digest_without_inventing_observations():
    enrollment, _, evidence, _ = fixture()
    parsed = records.parse_evidence(canonical_json(evidence), enrollment=enrollment).as_dict()
    fields = {
        name: parsed[name]
        for name in (
            "issuer_trust_digest",
            "certificate_sha256",
            "certificate_chain_digest",
            "installer_inputs_sha256",
            "recovery_generation",
        )
    }
    assert records.registration_intent_digest(
        enrollment, **fields
    ) == records.registration_request_digest(enrollment, canonical_json(evidence))
    fields["recovery_generation"] = "changed"
    with pytest.raises(ValueError):
        records.registration_intent_digest(enrollment, **fields)


@pytest.mark.parametrize(
    "field",
    [
        "issuer_trust_digest",
        "certificate_sha256",
        "certificate_chain_digest",
        "installer_inputs_sha256",
    ],
)
def test_retry_identity_changes_for_every_original_digest(field):
    enrollment, _, evidence, _ = fixture()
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
    first = records.registration_intent_digest(enrollment, **values)
    values[field] = "f" * 64
    assert records.registration_intent_digest(enrollment, **values) != first
    values[field] = True
    with pytest.raises(ValueError):
        records.registration_intent_digest(enrollment, **values)


@pytest.mark.parametrize("wall,monotonic", [(0, 0), (1, -1), (-1, 1)])
def test_wall_or_monotonic_expiry_is_independently_closed(monkeypatch, wall, monotonic):
    now = datetime.now(UTC)
    monkeypatch.setattr(custody.time, "monotonic", lambda: 100)
    observed = custody.Observed(b"inert", now + timedelta(seconds=wall), 100 + monotonic)
    with pytest.raises(ValueError, match="expired"):
        observed.check(now)


def test_prepare_rejects_unprotected_output_parent_before_external_work(tmp_path):
    tmp_path.chmod(0o755)
    with pytest.raises(ValueError):
        asyncio.run(registrar.prepare(None, None, None, tmp_path / "csr"))
    assert not (tmp_path / "csr").exists()


def test_generic_lifecycle_parser_does_not_inherit_worker_role():
    value = {
        "command_id": "one",
        "registration_id": "one",
        "expected_revision": 0,
        "deployment_id": "one",
        "environment_id": "one",
        "service_role": "asa-case-worker",
        "instance_id": "pod",
        "expires_at": "2026-12-13T00:00:00Z",
    }
    with pytest.raises(ValueError):
        command("register", canonical_json(value))


def test_message_retry_identity_uses_current_original_owner_and_purpose():
    enrollment, _, evidence, _ = current_fixture()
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
    assert custody.records is registrar.records is current_records
    assert current_records.registration_intent_digest(
        enrollment, **values
    ) == current_records.registration_request_digest(enrollment, canonical_json(evidence))
    with pytest.raises(records.WorkerRegistrationRecordError):
        records.parse_enrollment(enrollment)
