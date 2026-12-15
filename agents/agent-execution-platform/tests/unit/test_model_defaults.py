"""Authored wire intent is strict before canonical retry identity exists."""

from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.model_defaults import ModelDefaults
from ai_support.model_defaults_records import (
    MAX_REVISION,
    PURPOSES,
    ModelReference,
    validate_update,
)

REGISTRY = ContractRegistry()


def selection(identity="configuration"):
    return {
        "configuration_id": identity,
        "caching": None,
        "settings": {"reasoning_effort": None, "temperature": None, "max_output_tokens": None},
        "settings_capability_digest": None,
    }


def update(revision=0):
    return {"expected_revision": revision, "purpose_defaults": dict.fromkeys(PURPOSES)}


@pytest.mark.parametrize("revision", [0, 1, MAX_REVISION])
def test_exact_revision_boundaries_and_complete_nullable_intent(revision):
    value = update(revision)
    assert validate_update(REGISTRY, value) == value
    assert len(value["purpose_defaults"]) == 8


@pytest.mark.parametrize("revision", [True, False, 0.0, 1.0, 1.5, -1, MAX_REVISION + 1, "0", None])
def test_wire_integer_refusal_prevents_equal_canonical_retry_collisions(revision):
    with pytest.raises(HTTPException) as error:
        validate_update(REGISTRY, update(revision))
    assert error.value.status_code == 422
    assert canonical_json(update(0)) == canonical_json(update(0.0))


@pytest.mark.parametrize("purpose", PURPOSES)
def test_every_purpose_is_required_even_when_all_others_are_null(purpose):
    value = update()
    del value["purpose_defaults"][purpose]
    with pytest.raises(HTTPException) as error:
        validate_update(REGISTRY, value)
    assert error.value.status_code == 422


@pytest.mark.parametrize(
    "field", ["configuration_id", "caching", "settings", "settings_capability_digest"]
)
def test_nonnull_selection_is_complete_replacement_not_partial_patch(field):
    value = update()
    value["purpose_defaults"]["general"] = selection()
    del value["purpose_defaults"]["general"][field]
    with pytest.raises(HTTPException):
        validate_update(REGISTRY, value)


@pytest.mark.parametrize("tokens", [True, 1.0, 1.5, 0, 1_000_001])
def test_nested_token_integer_intent_is_not_normalized(tokens):
    value = update()
    value["purpose_defaults"]["general"] = selection()
    value["purpose_defaults"]["general"]["settings"]["max_output_tokens"] = tokens
    with pytest.raises(HTTPException) as error:
        validate_update(REGISTRY, value)
    assert error.value.status_code == 422


def test_selection_preserves_authored_settings_without_resolution():
    value = update()
    value["purpose_defaults"]["general"] = selection()
    value["purpose_defaults"]["general"]["settings"].update(
        reasoning_effort="authored-choice", temperature=0.5, max_output_tokens=100
    )
    assert validate_update(REGISTRY, value) == value
    assert value["purpose_defaults"]["general"]["settings_capability_digest"] is None
    reference = ModelReference("configuration", 3, "a" * 64)
    with pytest.raises(FrozenInstanceError):
        reference.revision = 4


@pytest.mark.parametrize(
    "extra", ["tenant_id", "principal_id", "revision", "client_request_id", "qualified_for_runtime"]
)
def test_request_accepts_no_scope_authority_or_retry_alias(extra):
    value = update()
    value[extra] = "untrusted"
    with pytest.raises(HTTPException) as error:
        validate_update(REGISTRY, value)
    assert error.value.status_code == 422


def test_exhausted_revision_refuses_before_model_locks_or_writes():
    # A bounded pure head oracle covers exhaustion without inventing trillions
    # of persisted revisions or claiming this as SQL history evidence.
    calls = []

    class ExhaustedHead:
        def execute(self, statement, parameters):
            calls.append(statement)
            assert len(calls) <= 2
            return self

        def fetchone(self):
            return (MAX_REVISION,)

    authority = SimpleNamespace(
        current_session=SimpleNamespace(tenant_id="tenant"),
        application_project_id="project",
        project_permissions={"project.models.manage"},
    )
    service = ModelDefaults(ExhaustedHead(), None, authority, lambda: authority)
    with pytest.raises(HTTPException) as error:
        service.save(update(MAX_REVISION), "a" * 64)
    assert error.value.status_code == 409
    assert len(calls) == 2
