"""Startup approval and source-bound draft intent without provider qualification."""

import copy
import json
from pathlib import Path

import pytest
from fastapi import HTTPException

from ai_support.contracts import ContractRegistry
from ai_support.model_configurations.policy import (
    candidate_digest,
    digest,
    load_approvals,
    resolve_settings,
    source_pins,
    unavailable_views,
)

REGISTRY = ContractRegistry()
CONTRACTS = Path(__file__).resolve().parents[2] / "docs/contracts"
PURPOSES = (
    "general",
    "code",
    "investigation",
    "decision",
    "troubleshooting",
    "judging",
    "review",
    "verification",
)


def startup(tenant="tenant", project="project", origin="https://aep.example.invalid"):
    domain = json.loads((CONTRACTS / "fixtures/domain.json").read_text())
    profile = next(
        row["value"] for row in domain["fixtures"] if row["name"] == "DeploymentProfile-valid"
    )
    profile["spec"]["public_origin"] = origin
    model = profile["spec"]["model_profiles"][0]
    model.update(max_output_tokens=100, max_cost_microunits=20, deadline_seconds=30)
    profile["spec"]["services"].append(
        {
            "binding_id": model["binding_id"],
            "kind": "model",
            "endpoint": "https://model.example.invalid",
            "secret_refs": [],
            "scope_profile_id": "model-scope",
            "capability_profile_id": "model-capability",
            "residency": "declared-region",
        }
    )
    approvals = {
        "deployment_profile_sha256": digest(profile),
        "approvals": [
            {
                "tenant_id": tenant,
                "application_project_id": project,
                "environment_id": "environment",
                "provider_profile_id": "provider",
                "model_profile_id": model["profile_id"],
                "purpose": purpose,
            }
            for purpose in PURPOSES
        ],
    }
    return profile, approvals


def settings(connection="connection", purpose="general"):
    return {
        "provider_profile_id": "provider",
        "model_profile_id": "main-agent",
        "provider_revision": "synthetic-example",
        "purpose": purpose,
        "max_output_tokens": 100,
        "max_cost_microunits": 20,
        "deadline_seconds": 30,
        "connection_id": connection,
        "connection_grant_id": None,
        "cache_policy": None,
    }


def resolve(snapshot, value=None, **scope):
    return resolve_settings(
        snapshot,
        value or settings(),
        tenant=scope.get("tenant", "tenant"),
        project=scope.get("project", "project"),
        environment=scope.get("environment", "environment"),
    )


def test_detached_minimal_startup_snapshot_and_exact_digests():
    profile, approvals = startup()
    snapshot = load_approvals(approvals, profile, REGISTRY)
    assert isinstance(snapshot, bytes)
    parsed = json.loads(snapshot)
    assert parsed["approval_policy_sha256"] == digest(approvals)
    assert parsed["deployment_profile_sha256"] == digest(profile)
    assert len(parsed["admitted"]) == 8
    assert b"endpoint" not in snapshot and b"secret_refs" not in snapshot
    assert b"cache_capabilities" not in snapshot and b"supported_settings" not in snapshot
    original = resolve(snapshot)
    profile["spec"]["model_profiles"][0]["max_output_tokens"] = 1
    approvals["approvals"][0]["tenant_id"] = "other"
    original[0]["admitted"].clear()
    assert len(resolve(snapshot)[0]["admitted"]) == 8


@pytest.mark.parametrize("purpose", PURPOSES)
def test_each_existing_agent_purpose_is_explicitly_admitted(purpose):
    profile, approvals = startup()
    resolve(load_approvals(approvals, profile, REGISTRY), settings(purpose=purpose))


@pytest.mark.parametrize(
    "case",
    [
        "missing_profile",
        "missing_binding",
        "wrong_kind",
        "duplicate_profile",
        "duplicate_binding",
        "empty_roles",
        "embeddings",
        "typed_scoring",
        "missing_profile_input",
        "digest",
        "duplicate_approval",
        "foreign_field",
        "service_purpose",
    ],
)
def test_malformed_or_ineligible_startup_fails(case):
    profile, approvals = startup()
    model = profile["spec"]["model_profiles"][0]
    if case == "missing_profile":
        approvals["approvals"][0]["model_profile_id"] = "missing"
    elif case == "missing_binding":
        model["binding_id"] = "missing"
    elif case == "wrong_kind":
        profile["spec"]["services"][-1]["kind"] = "mcp"
    elif case == "duplicate_profile":
        profile["spec"]["model_profiles"].append(copy.deepcopy(model))
    elif case == "duplicate_binding":
        profile["spec"]["services"].append(copy.deepcopy(profile["spec"]["services"][-1]))
    elif case == "empty_roles":
        model["role_ids"] = []
    elif case in ("embeddings", "typed_scoring"):
        model["protocol"] = case
        if case == "typed_scoring":
            model["service_purposes"] = ["scoring"]
    elif case == "missing_profile_input":
        profile = None
    elif case == "duplicate_approval":
        approvals["approvals"].append(copy.deepcopy(approvals["approvals"][0]))
    elif case == "foreign_field":
        approvals["verified"] = True
    elif case == "service_purpose":
        approvals["approvals"][0]["purpose"] = "memory"
    approvals["deployment_profile_sha256"] = digest(profile) if case != "digest" else "0" * 64
    with pytest.raises(ValueError):
        load_approvals(approvals, profile, REGISTRY)


@pytest.mark.parametrize(
    "field",
    [
        "max_output_tokens",
        "max_cost_microunits",
        "deadline_seconds",
        "max_context_tokens",
        "max_concurrency",
    ],
)
@pytest.mark.parametrize("value", [True, 1.0, float("inf"), 2**53])
def test_declared_limits_are_canonical_exact_bounded_integers(field, value):
    profile, approvals = startup()
    profile["spec"]["model_profiles"][0][field] = value
    with pytest.raises(ValueError):
        approvals["deployment_profile_sha256"] = digest(profile)
        load_approvals(approvals, profile, REGISTRY)


@pytest.mark.parametrize("field", ["max_output_tokens", "max_cost_microunits", "deadline_seconds"])
@pytest.mark.parametrize("value", [True, 1.0, float("inf"), 2**53, 101, -1])
def test_requested_limits_reject_wrong_types_or_declared_overflow(field, value):
    profile, approvals = startup()
    requested = settings()
    requested[field] = value
    with pytest.raises(HTTPException) as caught:
        resolve(load_approvals(approvals, profile, REGISTRY), requested)
    assert caught.value.status_code == 422


@pytest.mark.parametrize(
    "field,value,status",
    [
        ("provider_revision", "different", 422),
        ("connection_grant_id", "unimplemented-grant", 422),
        ("model_profile_id", "different", 403),
        ("provider_profile_id", "different", 403),
        ("purpose", "routing", 403),
        ("purpose", "memory", 403),
    ],
)
def test_exact_declared_identity_without_name_aliases(field, value, status):
    profile, approvals = startup()
    request = settings()
    request[field] = value
    with pytest.raises(HTTPException) as caught:
        resolve(load_approvals(approvals, profile, REGISTRY), request)
    assert caught.value.status_code == status


def test_absent_policy_and_foreign_scope_fail_closed():
    assert load_approvals(None, None, REGISTRY) is None
    with pytest.raises(HTTPException) as caught:
        resolve(None)
    assert caught.value.status_code == 503
    profile, approvals = startup()
    for scope in ("tenant", "project", "environment"):
        with pytest.raises(HTTPException) as caught:
            resolve(load_approvals(approvals, profile, REGISTRY), **{scope: "foreign"})
        assert caught.value.status_code == 403


def pins_inputs():
    profile, approvals = startup()
    policy, binding = resolve(load_approvals(approvals, profile, REGISTRY))
    connection = (
        1,
        {
            "name": "display",
            "provider_metadata": {
                "kind": "managed",
                "region": "region",
                "provider_project_ref": "provider-project",
                "billing_owner_ref": "billing",
            },
        },
        "credential-reference",
    )
    return {
        "policy": policy,
        "tenant": "tenant",
        "project": "project",
        "environment": "environment",
        "settings": settings(),
        "connection": connection,
        "binding_digest": binding,
    }


def test_digest_binds_every_pin_and_complete_scope_and_settings():
    args = pins_inputs()
    pins = source_pins(**args)
    preimage = {key: args[key] for key in ("tenant", "project", "environment", "settings")}
    original = candidate_digest(**preimage, pins=pins)
    for field in pins:
        changed = {**pins, field: 2 if field == "connection_revision" else "0" * 64}
        assert candidate_digest(**preimage, pins=changed) != original
    for field in ("tenant", "project", "environment"):
        assert candidate_digest(**{**preimage, field: "different"}, pins=pins) != original
    assert (
        candidate_digest(
            **{**preimage, "settings": {**settings(), "max_output_tokens": 99}}, pins=pins
        )
        != original
    )


def test_effective_binding_excludes_display_revision_and_model_intent():
    args = pins_inputs()
    expected = source_pins(**args)
    original = expected["effective_binding_sha256"]
    for field in ("tenant", "project", "environment", "binding_digest"):
        assert source_pins(**{**args, field: "different"})["effective_binding_sha256"] != original
    changed = copy.deepcopy(args)
    changed["connection"] = (2, {**args["connection"][1], "name": "Renamed"}, args["connection"][2])
    assert source_pins(**changed)["effective_binding_sha256"] == original
    assert source_pins(**changed)["connection_revision"] == 2
    for field in (
        "model_profile_id",
        "purpose",
        "max_output_tokens",
        "max_cost_microunits",
        "deadline_seconds",
        "cache_policy",
    ):
        changed = copy.deepcopy(args)
        changed["settings"][field] = "different"
        assert source_pins(**changed)["effective_binding_sha256"] == original
    for change in ("metadata", "credential", "connection"):
        changed = copy.deepcopy(args)
        if change == "metadata":
            changed["connection"][1]["provider_metadata"]["region"] = "another"
        elif change == "credential":
            changed["connection"] = (*changed["connection"][:2], "another")
        else:
            changed["settings"]["connection_id"] = "another"
        assert source_pins(**changed)["effective_binding_sha256"] != original


def test_unavailable_views_are_truthful_detached_and_schema_valid():
    views = unavailable_views()
    REGISTRY.validate("SupportedModelSettings", views["supported_settings"])
    REGISTRY.validate("PromptCacheOptionsView", views["cache_options"])
    views["cache_options"]["options"].append({})
    assert unavailable_views()["cache_options"]["options"] == []
    for field in ("endpoint", "secret_refs", "verified"):
        invalid = {**unavailable_views()["supported_settings"], field: "untrusted"}
        with pytest.raises(ValueError):
            REGISTRY.validate("SupportedModelSettings", invalid)


def test_messages_explicit_zero_cost_and_maximum_safe_integer_are_admitted():
    profile, approvals = startup()
    model = profile["spec"]["model_profiles"][0]
    model.update(protocol="messages", max_output_tokens=2**53 - 1, max_cost_microunits=0)
    approvals["deployment_profile_sha256"] = digest(profile)
    value = {**settings(), "max_output_tokens": 2**53 - 1, "max_cost_microunits": 0}
    resolve(load_approvals(approvals, profile, REGISTRY), value)
