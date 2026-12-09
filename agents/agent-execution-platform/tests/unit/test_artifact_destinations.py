"""Closed artifact destination command shapes and exact scalar limits."""

import pytest
from fastapi import HTTPException

from ai_support.artifact_destinations.service import (
    validate_configuration,
    validate_identity,
    validate_revision,
)
from ai_support.contracts import ContractRegistry


@pytest.mark.parametrize("value", [True, False, 1.0, 0, -1, 2**53, "1", None])
def test_revision_rejects_non_exact_or_unsafe_values(value):
    with pytest.raises(HTTPException):
        validate_revision(value)


@pytest.mark.parametrize("value", [1, 2**53 - 1])
def test_revision_boundaries(value):
    validate_revision(value)


@pytest.mark.parametrize("value", ["", "a b", "x\0y", "a" * 513, "a\udfff", None])
def test_identity_rejects_unsafe_path_values(value):
    with pytest.raises(HTTPException):
        validate_identity(value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("environment_id", "forged"),
        ("state", "active"),
        ("revision", 1),
        ("artifact_kind", "other"),
        ("visibility", "default"),
        ("connection_id", "a\0b"),
        ("repository_resource_id", "a\udfff"),
        ("conflict_control", "overwrite"),
        ("conflict_evidence_ref", "forged"),
        ("publisher_ownership_evidence_ref", "forged"),
        ("configuration_review_evidence_ref", "forged"),
    ],
)
def test_create_has_exact_five_fields_and_bounded_unicode(field, value):
    configuration = {
        "connection_id": "declared",
        "repository_resource_id": "declared",
        "artifact_kind": "oci_image",
        "visibility": "private",
        "conflict_control": "unqualified",
        field: value,
    }
    with pytest.raises((ValueError, HTTPException)):
        ContractRegistry().validate("ArtifactDestinationCreate", configuration)
        validate_configuration(configuration)
