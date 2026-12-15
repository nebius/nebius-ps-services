"""Inert record joins only; actual transport/currentness requires native tests."""

import copy
from datetime import datetime, timedelta

import pytest
from tests.unit.test_worker_registration_records import NOW, fixture

from ai_support.contracts import canonical_json
from ai_support.deployment_control.worker_registration_current import binding_record
from ai_support.deployment_control.worker_registration_records import (
    parse_enrollment,
    parse_evidence,
)


def row():
    enrollment, _, evidence, _ = fixture()
    selected = parse_enrollment(enrollment)
    proof = parse_evidence(canonical_json(evidence), enrollment=enrollment)
    e = selected.as_dict()
    return [
        e["registration_id"],
        evidence["certificate_sha256"],
        e["deployment_id"],
        e["environment_id"],
        "asa-case-worker",
        e["pod"]["uid"],
        1,
        NOW - timedelta(seconds=1),
        NOW + timedelta(hours=1),
        NOW + timedelta(seconds=5),
        datetime.fromisoformat(e["expires_at"].replace("Z", "+00:00")),
        None,
        e["tenant_id"],
        e["application_project_id"],
        e,
        enrollment,
        selected.sha256,
        proof.as_dict(),
        proof.canonical_bytes,
        proof.sha256,
    ]


def test_inert_binding_validation_returns_detached_records_only():
    original = row()
    selected, proof = binding_record(original)
    original[14]["tenant_id"] = "changed"
    assert selected.as_dict()["tenant_id"] == "tenant-one"
    assert proof.canonical_bytes == original[18]


@pytest.mark.parametrize(
    "index,value",
    [
        (0, "other"),
        (1, "f" * 64),
        (2, "other"),
        (3, "other"),
        (4, "lifecycle-jobs"),
        (5, "other"),
        (6, 3),
        (9, NOW + timedelta(seconds=14)),
        (10, NOW + timedelta(seconds=200)),
        (11, NOW),
        (12, "other"),
        (13, "other"),
        (16, "f" * 64),
        (19, "f" * 64),
        (15, b"{}"),
        (18, b"{}"),
        (14, {}),
        (17, {}),
    ],
)
def test_inert_shared_or_original_association_change_refuses(index, value):
    changed = copy.deepcopy(row())
    changed[index] = value
    with pytest.raises(ValueError):
        binding_record(changed)


def test_message_binding_is_detached_data_for_reconciliation_only():
    from tests.unit.test_current_worker_registration_records import current_fixture

    from ai_support.deployment_control import current_worker_registration_records as records

    enrollment, _, evidence, _ = current_fixture()
    proof = records.parse_evidence(canonical_json(evidence), enrollment=enrollment)
    selected = records.parse_enrollment(enrollment)
    value = row()
    value[1] = evidence["certificate_sha256"]
    value[14:20] = [
        selected.as_dict(),
        enrollment,
        selected.sha256,
        proof.as_dict(),
        proof.canonical_bytes,
        proof.sha256,
    ]
    found, retained = binding_record(value)
    assert found == selected and retained == proof
    assert found.as_dict()["operation"] == "commit_case_message"
