"""Model staging wire/startup shapes; not runtime custody or provider qualification."""

import copy
import json
from pathlib import Path
from urllib.parse import urljoin

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

PROJECT = Path(__file__).resolve().parents[2]
CONTRACTS = PROJECT / "docs/contracts"
MAX_INTEGER = 9007199254740991
APPROVAL_SCHEMA = "model-credential-approvals.schema.json"


def profile():
    return {
        "profile_id": "authentication-example",
        "target": {"kind": "model_provider", "definition_id": "target-example"},
        "auth_profile": "service_api_key",
        "credential_scheme": "bearer_api_key",
        "identity_verifier_id": "verifier-reference-not-qualification",
        "issuer_binding_id": None,
        "client_registration": "none",
        "allowed_destination_binding_ids": ["model-service-example"],
        "allowed_resource_ids": [],
        "scope_ceiling": [],
        "refresh_policy": "none",
        "qualification_evidence_ref": "reference-not-qualification",
    }


def approval(scope="tenant"):
    return {
        "schema_version": 1,
        "deployment_profile_sha256": "a" * 64,
        "approvals": [
            {
                "tenant_id": "tenant-example",
                "owner_scope": scope,
                "application_project_id": "project-example" if scope == "project" else None,
                "environment_id": "environment-example",
                "provider_profile_id": "provider-selector-distinct-from-target",
                "model_service_binding_id": "model-service-example",
                "authentication_profile": profile(),
            }
        ],
    }


@pytest.fixture(params=["docs/contracts/schemas", "src/ai_support/data/schemas"])
def startup_validator(request):
    root = PROJECT / request.param
    domain = json.loads((root / "domain.schema.json").read_text())
    schema = json.loads((root / APPROVAL_SCHEMA).read_text())
    registry = (
        Registry()
        .with_resource(
            urljoin(schema["$id"], "domain.schema.json"),
            Resource.from_contents(domain, default_specification=DRAFT202012),
        )
        .crawl()
    )
    return Draft202012Validator(schema, registry=registry)


@pytest.mark.parametrize("scope", ["tenant", "project"])
def test_complete_startup_approval_uses_full_profile(startup_validator, scope):
    value = approval(scope)
    assert startup_validator.is_valid(value)
    # The provider selector is an explicit association, not target/profile ID equality.
    assert (
        len(
            {
                value["approvals"][0]["provider_profile_id"],
                profile()["profile_id"],
                profile()["target"]["definition_id"],
            }
        )
        == 3
    )
    assert startup_validator.is_valid({**value, "approvals": []})


def test_startup_deployment_digest_is_exactly_64_hex_characters(startup_validator):
    value = approval()
    value["deployment_profile_sha256"] += "\n"
    assert not startup_validator.is_valid(value)


@pytest.mark.parametrize("field", list(profile()))
def test_complete_authentication_profile_is_required(startup_validator, field):
    value = approval()
    del value["approvals"][0]["authentication_profile"][field]
    assert not startup_validator.is_valid(value)


@pytest.mark.parametrize(
    "mutation",
    [
        "root_extra",
        "row_extra",
        "profile_extra",
        "wrong_version",
        "bad_digest",
        "too_many",
        "duplicate_row",
        "missing_selector",
        "empty_selector",
        "tenant_project",
        "project_null",
        "wrong_auth",
        "wrong_scheme",
        "wrong_target",
        "registration",
        "refresh",
        "partial_profile",
    ],
)
def test_startup_approval_fails_closed(startup_validator, mutation):
    value = approval()
    row = value["approvals"][0]
    auth = row["authentication_profile"]
    if mutation.endswith("_extra"):
        {"root_extra": value, "row_extra": row, "profile_extra": auth}[mutation]["unexpected"] = (
            True
        )
    elif mutation == "wrong_version":
        value["schema_version"] = 2
    elif mutation == "bad_digest":
        value["deployment_profile_sha256"] = "untrusted"
    elif mutation == "too_many":
        value["approvals"] = [
            {**copy.deepcopy(row), "tenant_id": f"tenant-{n}"} for n in range(101)
        ]
    elif mutation == "duplicate_row":
        value["approvals"].append(copy.deepcopy(row))
    elif mutation == "missing_selector":
        del row["model_service_binding_id"]
    elif mutation == "empty_selector":
        row["provider_profile_id"] = ""
    elif mutation == "tenant_project":
        row["application_project_id"] = "project-example"
    elif mutation == "project_null":
        row["owner_scope"] = "project"
    elif mutation == "wrong_auth":
        auth["auth_profile"] = "service_oauth"
    elif mutation == "wrong_scheme":
        auth["credential_scheme"] = "basic_user_token"
    elif mutation == "wrong_target":
        auth["target"]["kind"] = "mcp"
    elif mutation == "registration":
        auth["client_registration"] = "pre_registered"
    elif mutation == "refresh":
        auth["refresh_policy"] = "provider_issued"
    else:
        row["authentication_profile"] = {"profile_id": "incomplete"}
    assert not startup_validator.is_valid(value)


def domain_validator(name):
    domain = json.loads((CONTRACTS / "schemas/domain.schema.json").read_text())
    return Draft202012Validator({"$defs": domain["$defs"], "$ref": "#/$defs/" + name})


@pytest.mark.parametrize("name", ["ProjectModelCredentialSubmission", "ModelConnectionCommand"])
def test_credential_command_positive_integer_bounds(name):
    value = {"expected_revision": 1, "candidate_digest": "a" * 64}
    if name == "ProjectModelCredentialSubmission":
        value.update(expected_credential_generation=None, secret_value="unaltered \n value")
    validate = domain_validator(name).is_valid
    assert validate(value)
    for field in ("expected_revision", "expected_credential_generation"):
        if field not in value:
            continue
        for good in (1, MAX_INTEGER):
            assert validate({**value, field: good})
        for bad in (0, -1, True, "1", 1.5, MAX_INTEGER + 1):
            assert not validate({**value, field: bad})
    if "secret_value" in value:
        assert validate({**value, "secret_value": "x" * 65536})
        assert not validate({**value, "secret_value": "x" * 65537})


def test_credential_operation_states_preserve_other_operation_kinds():
    value = {
        "operation_id": "operation",
        "tenant_id": "tenant",
        "application_project_id": None,
        "owner_scope": "tenant",
        "connection_id": "connection",
        "revision": 1,
        "kind": "credentials",
        "state": "accepted",
        "blocking_codes": [],
        "created_at": "2026-12-04T00:00:00Z",
    }
    validate = domain_validator("ModelConnectionOperation").is_valid
    for state in ("accepted", "reconciliation_required", "succeeded", "failed"):
        assert validate({**value, "state": state})
    assert not validate({**value, "state": "running"})
    assert validate({**value, "kind": "validate", "state": "running"})
    assert not validate({**value, "application_project_id": "foreign-project"})
    assert not validate({**value, "owner_scope": "project"})


@pytest.mark.parametrize("scope", ["tenant", "project"])
def test_owner_scoped_recovery_routes_and_permissions(scope):
    api = json.loads((CONTRACTS / "openapi.json").read_text())
    mappings = json.loads((CONTRACTS / "human-access.json").read_text())["api_operations"]
    base = "/v1/tenants/{tenant_id}"
    if scope == "project":
        base += "/projects/{application_project_id}"
    base += "/model-connections"
    for suffix, method, operation_id, status in [
        (
            "/{id}/credentials/operations/{operation_key}",
            "get",
            f"get_{scope}_model_credential_operation",
            "200",
        ),
        (
            "/operations/{id}/reconcile",
            "post",
            f"reconcile_{scope}_model_connection_operation",
            "200",
        ),
    ]:
        op = api["paths"][base + suffix][method]
        assert op["operationId"] == operation_id
        assert op["security"] == [{"session": []}]
        assert op["x-access-permissions"] == [f"{scope}.credentials.manage"]
        assert op["x-access-match"] == "all"
        assert not any(p["in"] == "query" for p in op["parameters"])
        response = op["responses"][status]
        assert response["content"]["application/json"]["schema"] == {
            "$ref": "schemas/domain.schema.json#/$defs/ModelConnectionOperation"
        }
        assert response["headers"]["Cache-Control"]["schema"] == {"const": "no-store"}
        assert (
            len(
                [
                    m
                    for m in mappings
                    if m["operation_id"] == operation_id
                    and m["path"] == base + suffix
                    and m["permissions"] == [f"{scope}.credentials.manage"]
                ]
            )
            == 1
        )
        if method == "get":
            assert "requestBody" not in op
            assert not any(p["in"] == "header" for p in op["parameters"])
            assert "Location" in response["headers"]
        else:
            assert op["requestBody"]["content"]["application/json"]["schema"] == {
                "$ref": "schemas/domain.schema.json#/$defs/ModelConnectionCommand"
            }
            assert {p["name"] for p in op["parameters"] if p["in"] == "header"} == {
                "Idempotency-Key",
                "X-CSRF-Token",
                "X-AEP-Contract-Identity",
            }
    ingress = api["paths"][base + "/{id}/credentials"]["post"]
    assert "202" in ingress["responses"]
    assert "Location" in ingress["responses"]["409"]["headers"]
    assert ingress["x-access-permissions"] == [f"{scope}.credentials.manage"]
    polling = api["paths"][base + "/operations/{id}"]["get"]
    assert polling["x-access-match"] == "originating_operation"
    assert polling["x-access-permissions"] == []
