"""Closed reservation declarations never become verification or credential authority."""

import copy
import hashlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.credential_connections.service import ConnectionReservations, validate_configuration


def configuration(**changes):
    return {
        "environment_id": "environment",
        "target": {"kind": "mcp", "definition_id": "unresolved-definition"},
        "integration_profile_id": "unresolved-integration",
        "identity_id": "identity",
        "authentication_profile_id": "unresolved-authentication",
        "auth_profile": "service_api_key",
        "destination_binding_id": "unresolved-destination",
        "application_project_id": "project",
        "smtp_profile": None,
        **changes,
    }


class Capture:
    def __init__(self):
        self.calls = []

    def execute(self, statement, values):
        self.calls.append((statement, values))


def reserve(value):
    registry = ContractRegistry()
    registry.validate("ConnectionCreate", value)
    validate_configuration(value)
    db = Capture()
    service = ConnectionReservations(
        db,
        SimpleNamespace(registry=registry),
        {
            "tenant_id": "tenant",
            "principal_id": "actor",
            "project_permissions": {"application_project_id": "project"},
        },
    )
    pins = (
        None
        if value["identity_id"] is None
        else {"identity_id": "identity", "generation": 1, "intent_digest": "a" * 64}
    )
    result = service.create(value, pins)
    return result, db.calls


def disconnected_reservation():
    (_, record, _), _ = reserve(configuration())
    return {
        **record,
        "state": "disconnected",
        "authorization_generation": 2,
        "blocking_codes": ["connection_disconnected"],
    }


def test_packaged_contract_accepts_never_enrolled_disconnected_reservation():
    record = disconnected_reservation()
    assert ContractRegistry().validate("CredentialConnection", record) == record


@pytest.mark.parametrize(
    "changes",
    [
        {"generation": 2},
        {"authorization_generation": 1},
        {"credential_generation": 1},
        {"credential_ref": "unresolved-material"},
        {"granted_scopes": ["read"]},
        {"refresh_supported": True},
        {"blocking_codes": []},
    ],
)
def test_packaged_disconnected_reservation_does_not_infer_enrollment(changes):
    with pytest.raises(ValueError, match="Contract rejected"):
        ContractRegistry().validate(
            "CredentialConnection", {**disconnected_reservation(), **changes}
        )


@pytest.mark.parametrize("kind", ["mcp", "git", "provider_api", "oci_registry", "helm_repository"])
def test_request_is_retained_as_reserved_metadata(kind):
    value = configuration(target={"kind": kind, "definition_id": "unresolved-definition"})
    (status, record, location), calls = reserve(value)
    assert status == 201 and location.endswith(record["connection_id"])
    assert {key: record[key] for key in value} == value
    assert record["state"] == "reserved"
    assert record["generation"] == record["authorization_generation"] == 1
    assert record["owner_scope"] == "project" and record["tenant_id"] == "tenant"
    for field in [
        "approved_configuration_digest",
        "credential_generation",
        "credential_ref",
        "workload_identity_binding_id",
        "verified_subject",
        "verified_provider_tenant",
        "expires_at",
        "last_verified_at",
    ]:
        assert record[field] is None
    assert record["granted_scopes"] == [] and record["refresh_supported"] is False
    assert record["blocking_codes"] == ["configuration_review_required"]
    assert record["upstream_revocation"] == "not_requested"
    assert len(calls) == 3
    row = calls[0][1]
    assert canonical_json(value) in row
    assert hashlib.sha256(canonical_json(value)).digest() in row
    assert [q.split()[2] for q, _ in calls] == [
        "aep.credential_connections",
        "aep.access_audit",
        "aep.access_outbox",
    ]
    assert set(calls[1][1][-1].obj) == {"application_project_id"}
    audit = calls[1][1][-2].obj
    assert audit["changed_permissions"] == [] and audit["revision"] == 1
    assert "identity_id" not in audit and "target" not in audit


def test_anonymous_has_no_identity_pin_or_credentials():
    (_, record, _), calls = reserve(configuration(auth_profile="none", identity_id=None))
    assert record["identity_id"] is None
    assert calls[0][1][-3:-1] == (None, None)


@pytest.mark.parametrize(
    "field,value",
    [
        ("target", {"kind": "model_provider", "definition_id": "model"}),
        ("identity_id", "bad\x00id"),
        ("credential_ref", None),
        ("state", "reserved"),
        ("generation", 1),
        ("secret_value", "synthetic-not-material"),
    ],
)
def test_invalid_or_forged_configuration_rejects_before_storage(field, value):
    with pytest.raises((ValueError, HTTPException)):
        reserve(configuration(**{field: value}))


def smtp_configuration(auth_profile="smtp_password", kind="password", **authentication_changes):
    authentication = {
        "kind": kind,
        "username": "declared-user",
        "mechanism": "PLAIN" if kind in {"password", "app_password"} else "XOAUTH2",
    }
    if kind == "oauth":
        authentication["oauth_connection_id"] = "unresolved-oauth"
    else:
        authentication["secret_ref"] = {
            "namespace_ref": "unresolved-namespace",
            "secret_name": "unresolved-secret",
            "key": "declared-key",
            "consumer_id": "unresolved-consumer",
        }
    if kind == "expiring_token":
        authentication["expires_at"] = "2030-01-01T00:00:00Z"
    authentication.update(authentication_changes)
    return configuration(
        target={"kind": "smtp", "definition_id": "unresolved-smtp"},
        auth_profile=auth_profile,
        smtp_profile={
            "profile_id": "declared-smtp",
            "revision": 1,
            "host": "smtp.example.invalid",
            "port": 587,
            "tls_mode": "starttls_required",
            "minimum_tls": "1.2",
            "trust_profile_id": "unresolved-trust",
            "destination_policy_id": "unresolved-policy",
            "authentication": authentication,
            "header_from": "sender@example.invalid",
            "display_name": "Declared sender",
            "envelope_from": "sender@example.invalid",
            "reply_to": None,
            "recipient_policy_id": "unresolved-recipients",
            "max_message_bytes": 1024,
            "max_recipients": 1,
            "max_messages_per_minute": 1,
            "connection_timeout_seconds": 1,
            "phase_timeout_seconds": 2,
            "attempt_timeout_seconds": 3,
            "smtp_utf8": False,
            "qualification_evidence_ids": [],
        },
    )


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
def test_smtp_references_remain_only_metadata(top, nested):
    value = smtp_configuration(top, nested)
    before = copy.deepcopy(value)
    (_, record, _), calls = reserve(value)
    assert record["smtp_profile"] == value["smtp_profile"]
    assert record["credential_ref"] is record["expires_at"] is None
    assert record["state"] == "reserved" and len(calls) == 3
    assert value == before
    if nested == "oauth":
        assert (
            record["connection_id"]
            != value["smtp_profile"]["authentication"]["oauth_connection_id"]
        )


@pytest.mark.parametrize("top,nested", [("smtp_password", "password"), ("service_oauth", "oauth")])
def test_empty_smtp_display_name_preserves_original_canonical_reservation(top, nested):
    value = smtp_configuration(top, nested)
    value["smtp_profile"]["display_name"] = ""
    before = copy.deepcopy(value)
    (status, record, _), calls = reserve(value)
    assert status == 201 and value == before
    assert record["smtp_profile"] == before["smtp_profile"]
    assert canonical_json(before) in calls[0][1]
    assert record["credential_ref"] is record["credential_generation"] is None
    assert record["expires_at"] is record["verified_provider_tenant"] is None
    assert record["state"] == "reserved" and len(calls) == 3


@pytest.mark.parametrize(
    "top,nested",
    [
        ("service_oauth", "password"),
        ("delegated_oauth", "expiring_token"),
        ("smtp_password", "oauth"),
        ("smtp_app_password", "password"),
        ("smtp_expiring_token", "app_password"),
    ],
)
def test_smtp_top_level_authentication_cannot_disagree(top, nested):
    with pytest.raises((ValueError, HTTPException)):
        reserve(smtp_configuration(top, nested))


@pytest.mark.parametrize(
    "timestamp",
    [
        "2030-02-31T00:00:00Z",
        "2030-01-01T24:00:00Z",
        "2030-01-01T00:00:60Z",
        "2030-01-01",
        "2030-01-01T00:00:00",
        "2030-01-01T00:00:00+24:00",
    ],
)
def test_smtp_expiry_is_a_calendar_timestamp(timestamp):
    with pytest.raises((ValueError, HTTPException)):
        reserve(smtp_configuration("smtp_expiring_token", "expiring_token", expires_at=timestamp))


@pytest.mark.parametrize(
    "timestamp",
    [
        "2000-02-29T00:00:00Z",
        "2032-02-29T00:00:00Z",
        "2030-01-01t00:00:00z",
        "2030-01-01T00:00:00.123+01:30",
        "2030-01-01T00:00:00." + "1" * 600 + "Z",
    ],
)
def test_valid_smtp_expiry_does_not_verify_or_expire_the_reservation(timestamp):
    (_, record, _), _ = reserve(
        smtp_configuration("smtp_expiring_token", "expiring_token", expires_at=timestamp)
    )
    assert record["expires_at"] is None
    assert record["smtp_profile"]["authentication"]["expires_at"] == timestamp


@pytest.mark.parametrize("auth,identity", [("none", "identity"), ("service_api_key", None)])
def test_anonymous_and_authenticated_identity_shapes_cannot_mix(auth, identity):
    with pytest.raises(ValueError):
        reserve(configuration(auth_profile=auth, identity_id=identity))


def test_schema_bounded_smtp_metadata_fits_reserved_response():
    value = smtp_configuration()
    value["smtp_profile"]["qualification_evidence_ids"] = [str(i) + "🌱" * 509 for i in range(100)]
    # Schema-valid maximum input remains bounded; the response also remains bounded.
    (_, record, _), _ = reserve(value)
    assert len(canonical_json(record)) < 1024 * 1024
