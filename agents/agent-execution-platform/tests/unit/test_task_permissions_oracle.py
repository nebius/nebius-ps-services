"""Independent TP-02 typed manifest and immutable review integrity oracle.

Implementation seam: ai_support.task_permissions.validate_review(review,
binding=..., agent_instance_id=..., target_scopes=..., operation_profiles=...)
returns None or raises ValueError, without mutation or network/process effects.
The trusted registries are exact resolved profiles; choosing a narrower profile
requires its separately registered identity. Validation is not current grant
admission, and expired/unknown reviews remain inspectable by authorized readers.
"""

from __future__ import annotations

import copy
import importlib
import importlib.util
import socket
import subprocess
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "aep_task_permission_unit_fixture", PROJECT / "tests/fixtures/task_permissions.py"
)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def invoke(review, context):
    subject = importlib.import_module("ai_support.task_permissions")
    before = copy.deepcopy((review, context))
    try:
        return subject.validate_review(
            review,
            binding=context["binding"],
            agent_instance_id=context["agent_instance_id"],
            target_scopes=context["target_scopes"],
            operation_profiles=context["operation_profiles"],
        )
    finally:
        assert (review, context) == before


def change(value, path, replacement):
    parts = path.split(".")
    for part in parts[:-1]:
        value = value[int(part)] if isinstance(value, list) else value[part]
    key = int(parts[-1]) if isinstance(value, list) else parts[-1]
    value[key] = copy.deepcopy(replacement)


def resign(review):
    manifest = review["manifest"]
    unsigned = {k: v for k, v in manifest.items() if k != "manifest_digest"}
    manifest["manifest_digest"] = fixture.digest(unsigned)
    review["assessment"]["manifest_digest"] = manifest["manifest_digest"]
    for row in review["approval_challenges"]:
        row["proposal_digest"] = fixture.digest(
            {
                "purpose": row["purpose"],
                "manifest_digest": manifest["manifest_digest"],
                "assessment_digest": fixture.digest(review["assessment"]),
                "review_text": row["review_text"],
                "action_ids": [],
            }
        )


def test_fixture_records_satisfy_canonical_source():
    review, _ = fixture.records()
    fixture.source_validate("TaskPermissionFullReview", review)
    for row in review["approval_challenges"]:
        fixture.source_validate("TaskPermissionApprovalChallenge", row)
    assert review["version"] not in {
        row["expected_version"] for row in review["approval_challenges"]
    }


def test_complete_binding_and_exact_registered_profiles_without_effects(monkeypatch):
    review, context = fixture.records()
    importlib.import_module("ai_support.task_permissions")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Pure record validation attempted an external effect")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    assert invoke(review, context) is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tenant_id", "foreign-tenant"),
        ("case_id", "foreign-case"),
        ("generation", 2),
        ("task_id", "child-task"),
        ("objective_revision", 2),
        ("execution_epoch", 2),
        ("recovery_generation", "foreign-recovery"),
        ("principal_id", "foreign-principal"),
        ("audience_id", "foreign-audience"),
        ("application_project_id", "foreign-project"),
        ("project_authorization_revision", 2),
        ("run_id", "foreign-run"),
    ],
)
def test_every_binding_field_is_exact(field, value):
    review, context = fixture.records()
    review["manifest"]["binding"][field] = value
    review["assessment"]["binding"][field] = value
    resign(review)
    with pytest.raises(ValueError):
        invoke(review, context)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("manifest.agent_instance_id", "foreign-agent"),
        ("assessment.binding.task_id", "foreign-task"),
        ("assessment.manifest_digest", "f" * 64),
        ("manifest.targets.0.tenant_id", "foreign-tenant"),
        ("manifest.targets.0.resource_ids", ["foreign-resource"]),
        ("manifest.targets.0.environment", "nonproduction"),
        ("manifest.targets.0.resolution_digest", "f" * 64),
        ("manifest.operations.0.operation_profile_id", "arbitrary-iam-role"),
        ("manifest.operations.0.target_scope_id", "unknown-target"),
        ("manifest.operations.0.definition_digest", "f" * 64),
        ("manifest.operations.0.max_calls", 6),
        ("manifest.operations.0.authority_fields_digest", "f" * 64),
        ("manifest.operations.0.constraints_digest", "f" * 64),
    ],
)
def test_untrusted_record_substitution_denied(path, value):
    review, context = fixture.records()
    change(review, path, value)
    if path.startswith("manifest."):
        resign(review)
    with pytest.raises(ValueError):
        invoke(review, context)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("manifest.schema_version", True),
        ("manifest.revision", True),
        ("manifest.binding.execution_epoch", True),
        ("manifest.operations.0.max_calls", True),
        ("assessment.visibility_complete", 1),
        ("version", True),
        ("approval_challenges.0.expected_version", True),
        ("approval_challenges.0.decision_eligible", 1),
        ("manifest.expires_at", "2030-13-01T00:00:00Z"),
        ("approval_challenges.0.expires_at", "not-a-timestamp"),
    ],
)
def test_scalar_types_and_timestamp_shapes_are_strict(path, value):
    review, context = fixture.records()
    change(review, path, value)
    with pytest.raises(ValueError):
        invoke(review, context)


@pytest.mark.parametrize("field", ["iam_role", "credential_selector", "command_prefix"])
def test_arbitrary_authority_selectors_are_rejected(field):
    review, context = fixture.records()
    review["manifest"]["operations"][0][field] = "synthetic-forbidden"
    resign(review)
    with pytest.raises(ValueError):
        invoke(review, context)


def test_duplicate_purposes_or_approval_ids_are_rejected():
    for field in ("purpose", "approval_id"):
        review, context = fixture.records()
        review["approval_challenges"][1][field] = review["approval_challenges"][0][field]
        with pytest.raises(ValueError):
            invoke(review, context)


def test_manifest_content_cannot_change_behind_digest():
    review, context = fixture.records()
    review["manifest"]["objective"] = "Changed synthetic objective"
    with pytest.raises(ValueError):
        invoke(review, context)


def test_full_unknown_or_expired_review_is_valid_data_not_a_grant():
    review, context = fixture.records()
    review["state"] = "expired"
    review["assessment"]["visibility_complete"] = False
    review["assessment"]["status"] = "unknown"
    review["approval_challenges"] = []
    review["manifest"]["expires_at"] = fixture.timestamp(-30)
    resign(review)
    assert invoke(review, context) is None


def test_standalone_run_binding_does_not_manufacture_case():
    review, context = fixture.records()
    for binding in (
        context["binding"],
        review["manifest"]["binding"],
        review["assessment"]["binding"],
    ):
        binding["case_id"] = binding["generation"] = None
    resign(review)
    assert invoke(review, context) is None
