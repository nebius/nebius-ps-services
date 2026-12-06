"""Closed inert declarations, ownership joins, digest and transaction preparation."""

import copy
import hashlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.native_profiles.service import (
    MAX_REVISION,
    NativeProfiles,
    validate_configuration,
    validate_identity,
    validate_revision,
)


def configuration(**changes):
    return {
        "target": {"kind": "git", "definition_id": "unresolved-git"},
        "transport": "https",
        "authentication_profile_id": "unresolved-authentication",
        "connection_id": None,
        "endpoint_policy": {
            "destination_binding_id": "unresolved-destination",
            "approved_origin_ids": ["unresolved-origin"],
            "trust_bundle_ref": "unresolved-trust",
            "ssh_host_key_fingerprints": [],
            "authentication_origin_ids": [],
            "private_route_binding_id": None,
            "credentials_in_urls": False,
            "unapproved_redirects": False,
            "metadata_access": False,
        },
        "resource_allowlist": ["unresolved-resource"],
        "operations": ["fetch"],
        "max_concurrency": 1,
        "deadline_seconds": 60,
        "environment_id": "environment",
        **changes,
    }


class Capture:
    def __init__(self, head=None, connection=None):
        self.calls, self.head, self.connection = [], head, connection

    def execute(self, statement, values):
        self.calls.append((statement, values))
        if any(
            table in statement
            for table in ("aep.native_profile_disablements", "aep.connection_disconnections")
        ):
            return SimpleNamespace(fetchone=lambda: None)
        result = (
            self.connection
            if "SELECT record FROM aep.credential_connections" in statement
            else self.head
        )
        return SimpleNamespace(fetchone=lambda: result)


def service(db=None):
    return NativeProfiles(
        db or Capture(),
        SimpleNamespace(registry=ContractRegistry()),
        {
            "tenant_id": "tenant",
            "principal_id": "actor",
            "project_permissions": {"application_project_id": "project"},
            "expires_at": (datetime.now(UTC) + timedelta(minutes=5)).isoformat(),
        },
    )


def validated(value):
    ContractRegistry().validate("NativeIntegrationProfileCreate", value)
    validate_configuration(value)
    return value


@pytest.mark.parametrize("kind", ["git", "provider_api", "oci_registry", "helm_repository"])
def test_unresolved_create_is_exact_ten_field_digest_and_inert(kind):
    value = validated(configuration(target={"kind": kind, "definition_id": "unresolved"}))
    owner = service()
    status, record, location = owner.save(value)
    assert status == 201 and location.endswith(record["profile_id"])
    assert record["revision"] == 1 and record["state"] == "draft"
    assert record["configuration_digest"] == hashlib.sha256(canonical_json(value)).hexdigest()
    assert (
        record["qualification_evidence_ref"] is record["configuration_review_evidence_ref"] is None
    )
    assert {key: record[key] for key in value} == value
    assert len(value) == 10
    assert [statement.split()[2] for statement, _ in owner.db.calls] == [
        "aep.native_profile_revisions",
        "aep.native_profile_heads",
        "aep.access_audit",
        "aep.access_outbox",
    ]
    event = owner.db.calls[2][1][-2].obj
    assert event["changed_permissions"] == [] and event["revision"] == 1
    assert (
        not {"target", "authentication_profile_id", "configuration_digest", "connection_id"}
        & event.keys()
    )


def test_revision_preserves_owner_and_uses_configuration_only():
    owner = service(Capture(head=(1, "environment")))
    value = validated(configuration(max_concurrency=2))
    status, record, _ = owner.save({"expected_revision": 1, "configuration": value}, "profile")
    assert status == 200 and record["revision"] == 2 and record["profile_id"] == "profile"
    assert record["configuration_digest"] == hashlib.sha256(canonical_json(value)).hexdigest()
    assert owner.db.calls[0][0].endswith("FOR UPDATE")
    assert record["state"] == "draft"


@pytest.mark.parametrize(
    "head,expected,environment,status",
    [
        (None, 1, "environment", 404),
        ((2, "environment"), 1, "environment", 409),
        ((MAX_REVISION, "environment"), MAX_REVISION, "environment", 409),
        ((1, "environment"), 1, "different", 409),
    ],
)
def test_revision_failure_precedes_any_writes(head, expected, environment, status):
    owner = service(Capture(head=head))
    with pytest.raises(HTTPException) as error:
        owner.save(
            {
                "expected_revision": expected,
                "configuration": configuration(environment_id=environment),
            },
            "profile",
        )
    assert error.value.status_code == status
    assert all(statement.startswith("SELECT") for statement, _ in owner.db.calls)


def connection(**changes):
    return {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "environment_id": "environment",
        "owner_scope": "project",
        "state": "reserved",
        "integration_profile_id": "profile",
        "target": configuration()["target"],
        "authentication_profile_id": "unresolved-authentication",
        "destination_binding_id": "unresolved-destination",
        "auth_profile": "service_api_key",
        **changes,
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "foreign"),
        ("application_project_id", "foreign"),
        ("environment_id", "foreign"),
        ("owner_scope", "tenant"),
        ("state", "active"),
        ("integration_profile_id", "other-profile"),
        ("target", {"kind": "git", "definition_id": "different"}),
        ("target", {"kind": "provider_api", "definition_id": "unresolved-git"}),
        ("authentication_profile_id", "other-auth"),
        ("destination_binding_id", "other-destination"),
        ("auth_profile", "ssh_key"),
    ],
)
def test_connection_joins_are_independent_and_do_not_rebind(field, value):
    owner = service(Capture(head=(1, "environment"), connection=(connection(**{field: value}),)))
    with pytest.raises(HTTPException) as error:
        owner.save(
            {"expected_revision": 1, "configuration": configuration(connection_id="connection")},
            "profile",
        )
    assert error.value.status_code == 409
    assert all(statement.startswith("SELECT") for statement, _ in owner.db.calls)


def test_connection_missing_is_hidden_and_ssh_exact_metadata_can_attach():
    owner = service(Capture(head=(1, "environment")))
    with pytest.raises(HTTPException) as error:
        owner.save(
            {"expected_revision": 1, "configuration": configuration(connection_id="missing")},
            "profile",
        )
    assert error.value.status_code == 404
    value = configuration(connection_id="connection", transport="ssh")
    value["endpoint_policy"]["ssh_host_key_fingerprints"] = ["unqualified-fingerprint"]
    validated(value)
    binding = connection(auth_profile="ssh_key")
    before = copy.deepcopy(binding)
    owner = service(Capture(head=(1, "environment"), connection=(binding,)))
    assert owner.save({"expected_revision": 1, "configuration": value}, "profile")[0] == 200
    assert binding == before
    assert not any(
        "UPDATE aep.credential_connections" in statement for statement, _ in owner.db.calls
    )


@pytest.mark.parametrize("value", [True, False, 1.0, 0, -1, 2**53, "1", None])
def test_exact_safe_revision(value):
    with pytest.raises(HTTPException) as error:
        validate_revision(value)
    assert error.value.status_code == 422


@pytest.mark.parametrize("value", [1, MAX_REVISION])
def test_safe_revision_boundaries(value):
    validate_revision(value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("state", "draft"),
        ("profile_id", "forged"),
        ("revision", 1),
        ("configuration_digest", "0" * 64),
        ("qualification_evidence_ref", None),
        ("configuration_review_evidence_ref", None),
        ("tenant_id", "tenant"),
        ("application_project_id", "project"),
        ("max_concurrency", True),
        ("max_concurrency", 1.0),
        ("max_concurrency", 1001),
        ("deadline_seconds", 0),
        ("deadline_seconds", 3601),
        ("deadline_seconds", 1.0),
        ("operations", ["fetch", "fetch"]),
        ("resource_allowlist", ["resource", "resource"]),
        ("resource_allowlist", []),
        ("operations", ["unsupported"]),
        ("authentication_profile_id", "a\0b"),
        ("environment_id", "a\ud800b"),
        ("target", {"kind": "smtp", "definition_id": "smtp"}),
        ("target", {"kind": "git", "definition_id": "git", "extra": True}),
        ("transport", "ssh"),
    ],
)
def test_closed_bounds_and_forged_fields(field, value):
    with pytest.raises((ValueError, HTTPException)):
        validated(configuration(**{field: value}))


@pytest.mark.parametrize("value", ["", "space id", "a\0b", "a" * 513, "a\udfff", None])
def test_path_identity(value):
    with pytest.raises(HTTPException):
        validate_identity(value)


def test_expiry_after_head_lock_rejects_before_writes():
    owner = service(Capture(head=(1, "environment")))
    owner.session["expires_at"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    with pytest.raises(HTTPException) as error:
        owner.save({"expected_revision": 1, "configuration": configuration()}, "profile")
    assert error.value.status_code == 401
    assert len(owner.db.calls) == 1
