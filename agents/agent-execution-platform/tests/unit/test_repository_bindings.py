"""Closed repository command shapes and exact scalar limits."""

import pytest
from fastapi import HTTPException

from ai_support.contracts import ContractRegistry
from ai_support.repositories.service import (
    validate_configuration,
    validate_identity,
    validate_revision,
)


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
        ("allowed_refs", []),
        ("allowed_refs", ["a", "a"]),
        ("connection_id", "a\0b"),
        ("repository_resource_id", "a\udfff"),
        ("provider_api_connection_id", True),
    ],
)
def test_create_has_exact_four_fields_and_bounded_unicode(field, value):
    configuration = {
        "connection_id": "declared",
        "provider_api_connection_id": None,
        "repository_resource_id": "declared",
        "allowed_refs": ["refs/heads/main"],
        field: value,
    }
    with pytest.raises((ValueError, HTTPException)):
        ContractRegistry().validate("RepositoryBindingCreate", configuration)
        validate_configuration(configuration)
