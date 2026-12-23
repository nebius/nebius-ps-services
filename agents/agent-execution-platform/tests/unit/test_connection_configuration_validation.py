"""Shared declaration checks preserve schema ownership and unresolved reservations."""

import copy

import pytest
from fastapi import HTTPException
from tests.unit.test_credential_connections import configuration, reserve, smtp_configuration

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.credential_connections.configuration_validation import (
    _validate_connection_text,
    _validate_smtp_configuration,
)
from ai_support.credential_connections.service import validate_configuration


@pytest.mark.parametrize(
    "value",
    ["", "Declared sender", "🌱 café", "x" * 4096, ["", None, 1, False], {"text": [""]}],
)
def test_text_validation_does_not_impose_global_nonempty_or_length_rules(value):
    before = copy.deepcopy(value)
    assert _validate_connection_text(value) is None
    assert value == before


@pytest.mark.parametrize("bad", ["sensitive\x00text", "sensitive\ud800text", "sensitive\udffftext"])
@pytest.mark.parametrize("shape", ["scalar", "list", "dictionary", "nested"])
def test_invalid_text_values_reject_without_content_or_input_mutation(bad, shape):
    value = {
        "scalar": bad,
        "list": [bad],
        "dictionary": {"field": bad},
        "nested": {"outer": [None, {"field": bad}]},
    }[shape]
    before = copy.deepcopy(value)
    try:
        with pytest.raises(ValueError, match="^connection_configuration$") as denied:
            _validate_connection_text(value)
        assert type(denied.value) is ValueError
        assert denied.value.__cause__ is None and denied.value.__suppress_context__
        assert "sensitive" not in repr(denied.value)
    finally:
        assert value == before


def test_schema_valid_empty_display_name_remains_an_unchanged_reservation():
    value = smtp_configuration()
    value["smtp_profile"]["display_name"] = ""
    before = copy.deepcopy(value)
    assert ContractRegistry().validate("ConnectionCreate", value) == before
    assert _validate_connection_text(value) is None
    assert _validate_smtp_configuration(value) is None
    (status, record, _), calls = reserve(value)
    assert status == 201 and value == before
    assert record["smtp_profile"] == before["smtp_profile"]
    assert record["state"] == "reserved"
    assert record["generation"] == record["authorization_generation"] == 1
    assert record["credential_ref"] is record["credential_generation"] is None
    assert record["expires_at"] is record["approved_configuration_digest"] is None
    assert canonical_json(before) in calls[0][1]
    assert len(calls) == 3


@pytest.mark.parametrize(
    "field",
    [
        "environment_id",
        "integration_profile_id",
        "identity_id",
        "authentication_profile_id",
        "destination_binding_id",
        "application_project_id",
    ],
)
def test_required_identifier_emptiness_remains_the_original_schema_responsibility(field):
    value = configuration(**{field: ""})
    before = copy.deepcopy(value)
    assert _validate_connection_text(value) is None
    with pytest.raises(ValueError, match="Contract rejected"):
        ContractRegistry().validate("ConnectionCreate", value)
    assert value == before


@pytest.mark.parametrize(
    "top,nested",
    [
        ("smtp_password", "password"),
        ("smtp_app_password", "app_password"),
        ("smtp_expiring_token", "expiring_token"),
        ("service_oauth", "oauth"),
        ("delegated_oauth", "oauth"),
    ],
)
def test_all_declared_smtp_modes_share_the_existing_schema_and_service_mapping(top, nested):
    value = smtp_configuration(top, nested)
    before = copy.deepcopy(value)
    ContractRegistry().validate("ConnectionCreate", value)
    assert _validate_smtp_configuration(value) is None
    assert validate_configuration(value) is None
    assert value == before


@pytest.mark.parametrize(
    "top,nested",
    [
        ("service_oauth", "password"),
        ("delegated_oauth", "expiring_token"),
        ("smtp_password", "oauth"),
        ("smtp_app_password", "password"),
        ("smtp_expiring_token", "app_password"),
        ("service_api_key", "password"),
        ("none", "oauth"),
    ],
)
def test_mode_mismatch_keeps_fixed_pure_error_and_service_422(top, nested):
    value = smtp_configuration(top, nested)
    before = copy.deepcopy(value)
    try:
        with pytest.raises(ValueError, match="^connection_configuration$"):
            _validate_smtp_configuration(value)
        with pytest.raises(HTTPException) as denied:
            validate_configuration(value)
        assert denied.value.status_code == 422
    finally:
        assert value == before


@pytest.mark.parametrize(
    "timestamp",
    [
        "2000-02-29T00:00:00Z",
        "2032-02-29T00:00:00Z",
        "2030-01-01t00:00:00z",
        "2030-01-01T00:00:00.123456789123+01:30",
        "2030-01-01T00:00:00-23:59",
    ],
)
def test_calendar_validation_does_not_make_an_expiry_or_precision_decision(timestamp):
    value = smtp_configuration("smtp_expiring_token", "expiring_token", expires_at=timestamp)
    before = copy.deepcopy(value)
    assert _validate_smtp_configuration(value) is None
    assert validate_configuration(value) is None
    (_, record, _), _ = reserve(value)
    assert record["smtp_profile"]["authentication"]["expires_at"] == timestamp
    assert record["expires_at"] is record["credential_ref"] is None
    assert record["state"] == "reserved" and value == before


@pytest.mark.parametrize(
    "timestamp",
    [
        "2030-02-29T00:00:00Z",
        "2030-02-31T00:00:00Z",
        "0000-01-01T00:00:00Z",
        "2030-13-01T00:00:00Z",
        "2030-01-01T24:00:00Z",
        "2030-01-01T00:60:00Z",
        "2030-01-01T00:00:60Z",
        "2030-01-01",
        "2030-01-01T00:00:00",
        "2030-01-01T00:00:00+24:00",
        "2030-01-01T00:00:00+01:60",
        "2030-01-01 00:00:00Z",
        "2030-01-01T00:00:00.Z",
        "2030-01-01T00:00:00Z\n",
    ],
)
def test_invalid_calendar_and_lexical_timestamps_keep_pure_and_http_failures(timestamp):
    value = smtp_configuration("smtp_expiring_token", "expiring_token", expires_at=timestamp)
    before = copy.deepcopy(value)
    try:
        with pytest.raises(ValueError, match="^connection_configuration$") as pure_denied:
            _validate_smtp_configuration(value)
        assert pure_denied.value.__cause__ is None and pure_denied.value.__suppress_context__
        assert timestamp not in str(pure_denied.value)
        with pytest.raises(HTTPException) as service_denied:
            validate_configuration(value)
        assert service_denied.value.status_code == 422
    finally:
        assert value == before


@pytest.mark.parametrize("top", ["service_oauth", "delegated_oauth"])
def test_oauth_reference_stays_unresolved_and_distinct_from_new_connection_id(top):
    value = smtp_configuration(top, "oauth")
    value["smtp_profile"]["authentication"]["oauth_connection_id"] = "unresolved-proposal-reference"
    before = copy.deepcopy(value)
    assert _validate_smtp_configuration(value) is None
    (_, record, _), calls = reserve(value)
    assert record["smtp_profile"] == before["smtp_profile"]
    assert record["connection_id"] != "unresolved-proposal-reference"
    assert record["state"] == "reserved"
    assert record["credential_ref"] is record["credential_generation"] is None
    assert record["verified_subject"] is record["verified_provider_tenant"] is None
    assert record["expires_at"] is record["last_verified_at"] is None
    assert record["granted_scopes"] == [] and record["refresh_supported"] is False
    assert value == before and len(calls) == 3


@pytest.mark.parametrize("bad", ["declared\x00sender", "declared\ud800sender"])
def test_service_maps_invalid_text_to_422_without_changing_the_request(bad):
    value = smtp_configuration()
    value["smtp_profile"]["display_name"] = bad
    before = copy.deepcopy(value)
    try:
        with pytest.raises(HTTPException) as denied:
            validate_configuration(value)
        assert denied.value.status_code == 422 and bad not in str(denied.value)
    finally:
        assert value == before


def test_model_provider_refusal_remains_with_service_and_non_smtp_is_unchanged():
    ordinary = configuration()
    before = copy.deepcopy(ordinary)
    assert _validate_smtp_configuration(ordinary) is None
    assert validate_configuration(ordinary) is None
    assert ordinary == before
    model = configuration(target={"kind": "model_provider", "definition_id": "declared-model"})
    before = copy.deepcopy(model)
    ContractRegistry().validate("ConnectionCreate", model)
    assert _validate_connection_text(model) is None
    assert _validate_smtp_configuration(model) is None
    with pytest.raises(HTTPException) as denied:
        validate_configuration(model)
    assert denied.value.status_code == 422 and model == before
