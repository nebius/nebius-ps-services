"""Explicit complete approvals, detached source pins, and unavailable boundaries."""

import copy
import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.model_connections.credential_policy import (
    hash_document,
    load_approvals,
    resolve_approval,
)

REGISTRY = ContractRegistry()
ROOT = Path(__file__).resolve().parents[2]


def startup(tenant="tenant", project=None, origin="https://aep.example.invalid"):
    fixtures = json.loads((ROOT / "docs/contracts/fixtures/domain.json").read_text())
    deployment = next(
        row["value"] for row in fixtures["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    deployment["spec"]["public_origin"] = origin
    binding = {
        "binding_id": "model-staging",
        "kind": "model",
        "endpoint": "https://model.example.invalid",
        "secret_refs": [],
        "scope_profile_id": "scope",
        "capability_profile_id": "capability",
        "residency": "declared",
    }
    deployment["spec"]["services"].append(binding)
    profile = {
        "profile_id": "authentication-profile",
        "target": {"kind": "model_provider", "definition_id": "independent-target"},
        "auth_profile": "service_api_key",
        "credential_scheme": "bearer_api_key",
        "identity_verifier_id": "unqualified-verifier",
        "issuer_binding_id": None,
        "client_registration": "none",
        "allowed_destination_binding_ids": [binding["binding_id"]],
        "allowed_resource_ids": [],
        "scope_ceiling": [],
        "refresh_policy": "none",
        "qualification_evidence_ref": "unqualified-evidence",
    }
    approvals = {
        "schema_version": 1,
        "deployment_profile_sha256": hash_document(deployment),
        "approvals": [
            {
                "tenant_id": tenant,
                "owner_scope": "tenant" if project is None else "project",
                "application_project_id": project,
                "environment_id": "environment",
                "provider_profile_id": "provider",
                "model_service_binding_id": binding["binding_id"],
                "authentication_profile": profile,
            }
        ],
    }
    return deployment, approvals


def resolve(snapshot, tenant="tenant", project=None):
    return resolve_approval(
        snapshot,
        tenant=tenant,
        project=project,
        settings={"environment_id": "environment", "provider_profile_id": "provider"},
    )


def test_complete_inputs_and_all_four_pins_are_detached():
    deployment, approvals = startup()
    snapshot = load_approvals(approvals, deployment, REGISTRY)
    result = resolve(snapshot)
    row = approvals["approvals"][0]
    assert result == {
        "approval_sha256": hash_document(row),
        "authentication_profile_sha256": hash_document(row["authentication_profile"]),
        "service_binding_sha256": hash_document(deployment["spec"]["services"][-1]),
        "deployment_profile_sha256": hash_document(deployment),
    }
    assert row["provider_profile_id"] != row["authentication_profile"]["target"]["definition_id"]
    row["authentication_profile"]["scope_ceiling"].append("changed")
    assert resolve(snapshot) == result
    assert b"endpoint" not in snapshot and b"qualification_evidence_ref" not in snapshot


@pytest.mark.parametrize(
    "case",
    [
        "unknown",
        "duplicate",
        "schema_float",
        "schema_bool",
        "partial_profile",
        "bad_scheme",
        "wrong_target",
        "wrong_destination",
        "workload",
        "wrong_binding",
        "ambiguous_binding",
        "missing_deployment",
        "wrong_digest",
        "bad_tenant_project",
        "control",
        "too_many",
    ],
)
def test_configured_malformed_or_ambiguous_approvals_fail_startup(case):
    deployment, approvals = startup()
    row = approvals["approvals"][0]
    if case == "unknown":
        approvals["extra"] = True
    elif case == "duplicate":
        approvals["approvals"].append(copy.deepcopy(row))
    elif case == "schema_float":
        approvals["schema_version"] = 1.0
    elif case == "schema_bool":
        approvals["schema_version"] = True
    elif case == "partial_profile":
        del row["authentication_profile"]["qualification_evidence_ref"]
    elif case == "bad_scheme":
        row["authentication_profile"]["credential_scheme"] = "basic_user_token"
    elif case == "wrong_target":
        row["authentication_profile"]["target"]["kind"] = "mcp"
    elif case == "wrong_destination":
        row["authentication_profile"]["allowed_destination_binding_ids"] = ["another-binding"]
    elif case == "workload":
        deployment["spec"]["services"][-1]["workload_identity_binding_id"] = "workload"
    elif case == "wrong_binding":
        deployment["spec"]["services"][-1]["kind"] = "mcp"
    elif case == "ambiguous_binding":
        deployment["spec"]["services"].append(copy.deepcopy(deployment["spec"]["services"][-1]))
    elif case == "missing_deployment":
        deployment = None
    elif case == "wrong_digest":
        approvals["deployment_profile_sha256"] = "0" * 64
    elif case == "bad_tenant_project":
        row["application_project_id"] = "project"
    elif case == "control":
        row["provider_profile_id"] += "\x00"
    elif case == "too_many":
        approvals["approvals"] *= 101
    if case in {"workload", "wrong_binding", "ambiguous_binding"}:
        approvals["deployment_profile_sha256"] = hash_document(deployment)
    with pytest.raises(ValueError, match="Invalid model credential approvals"):
        load_approvals(approvals, deployment, REGISTRY)


def test_serialized_duplicate_keys_are_rejected():
    deployment, approvals = startup()
    encoded = canonical_json(approvals)
    assert load_approvals(encoded, deployment, REGISTRY) == load_approvals(
        approvals, deployment, REGISTRY
    )
    with pytest.raises(ValueError, match="Duplicate JSON"):
        load_approvals(encoded[:-1] + b',"schema_version":1}', deployment, REGISTRY)


def test_missing_approval_and_other_owner_remain_unavailable():
    assert load_approvals(None, None, REGISTRY) is None
    deployment, approvals = startup(project="project")
    snapshot = load_approvals(approvals, deployment, REGISTRY)
    assert resolve(snapshot, project="project")
    for value, tenant, project in (
        (None, "tenant", None),
        (snapshot, "other", "project"),
        (snapshot, "tenant", None),
        (snapshot, "tenant", "other"),
    ):
        with pytest.raises(HTTPException) as caught:
            resolve(value, tenant, project)
        assert caught.value.status_code == 503
