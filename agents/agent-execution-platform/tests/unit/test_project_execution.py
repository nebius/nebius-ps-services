"""Supplied controller observations. No namespace, identity, quota or Pod is created."""

import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from tests.unit.test_task_resource_view import NOW, snapshot

from ai_support.contracts import canonical_json
from ai_support.project_execution import (
    NamespaceBaseline,
    NamespaceObservation,
    PlacementPins,
    assess_placement,
    project_namespace,
)
from ai_support.task_context.inputs import sha
from ai_support.task_context.records import WorkingStateError


@pytest.fixture(scope="module")
def records():
    rows = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_bytes()
    )["fixtures"]
    return {
        row["name"]: row["value"]
        for row in rows
        if row["name"] in ("TaskLaunch-valid", "DeploymentProfile-valid")
    }


@pytest.fixture
def case(records):
    return placement_case(records)


def placement_case(records):
    # The public schema example repeats a placeholder. The foundation
    # compiler requires distinct static namespace assignments.
    example = records["DeploymentProfile-valid"]
    shared = {role: "shared-" + role for role in example["spec"]["namespace_bindings"]}
    profile = {**example, "spec": {**example["spec"], "namespace_bindings": shared}}
    policy = profile["spec"]["project_execution"]
    resource_policy = profile["spec"]["resource_management"]
    launch = records["TaskLaunch-valid"] | {
        "resource_policy_digest": sha(canonical_json(resource_policy))
    }
    scope = launch["binding"]
    tenant, project = scope["tenant_id"], scope["application_project_id"]
    name = project_namespace(policy["namespace_prefix"], "deployment", tenant, project)
    access = {
        "tenant_id": tenant,
        "application_project_id": project,
        "display_name": "Example",
        "status": "active",
        "revision": 3,
        "authorization_revision": scope["project_authorization_revision"],
        "creation_receipt_id": "original",
        "execution_binding_id": "ready",
        "blocking_codes": [],
    }
    execution = {
        "binding_id": "ready",
        "tenant_id": tenant,
        "application_project_id": project,
        "deployment_id": "deployment",
        "cluster_binding_id": profile["spec"]["cluster_binding"],
        "namespace": name,
        "namespace_uid": "ns-uid",
        "owner": "project-lifecycle",
        "policy_digest": policy["baseline_policy_digest"],
        "revision": 2,
        "project_revision": 3,
        "project_authorization_revision": access["authorization_revision"],
        "readiness": "ready",
    }
    expected = NamespaceBaseline(
        execution["cluster_binding_id"],
        name,
        "ns-uid",
        "1" * 64,
        "coordinator",
        "service-uid",
        "2" * 64,
        "3" * 64,
        "4" * 64,
    )
    resources = runtime_capacity(launch)
    raw = {
        k: canonical_json(v)
        for k, v in dict(profile=profile, project=access, binding=execution, launch=launch).items()
    }
    pins = PlacementPins(
        "deployment",
        sha(raw["profile"]),
        sha(raw["project"]),
        sha(raw["binding"]),
        sha(raw["launch"]),
        sha(resources.decision),
        expected,
    )
    observed = NamespaceObservation(
        NOW, pins.binding_sha256, sha(canonical_json(policy)), expected, True, False
    )
    return dict(**raw, pins=pins, observed=observed, resources=resources, now=NOW)


def runtime_capacity(launch, profile="runtime-test", work="new_task"):
    return replace(
        snapshot(launch, allowed_work_classes=[work], profile_id=profile), profile_id=profile
    )


def rewrite(case, key, **changes):
    value = canonical_json(json.loads(case[key]) | changes)
    case[key] = value
    case["pins"] = replace(case["pins"], **{key + "_sha256": sha(value)})


def denied(case):
    with pytest.raises(WorkingStateError):
        assess_placement(**case)


def test_current_binding_supplies_only_the_original_execution_coordinates(case):
    value = assess_placement(**case)
    assert value.namespace == case["observed"].baseline.namespace
    assert value.namespace_uid == "ns-uid" and value.service_account == "coordinator"
    assert value.service_account_uid == "service-uid"
    assert value.launch_sha256 == sha(case["launch"]) and value.binding_sha256 == sha(
        case["binding"]
    )
    assert value.qualified_for_runtime is False
    assert "coordinator" not in repr(value)


@pytest.mark.parametrize(
    "change",
    [
        {"readiness": "pending"},
        {"readiness": "fenced"},
        {"tenant_id": "other"},
        {"application_project_id": "other"},
        {"project_revision": 4},
        {"project_authorization_revision": 2},
        {"binding_id": "other"},
        {"cluster_binding_id": "other"},
        {"deployment_id": "other"},
        {"namespace": "other"},
        {"namespace_uid": "recreated"},
        {"policy_digest": "f" * 64},
        {"revision": True},
    ],
)
def test_even_a_pinned_record_must_join_the_current_project(case, change):
    rewrite(case, "binding", **change)
    case["observed"] = replace(case["observed"], binding_sha256=case["pins"].binding_sha256)
    denied(case)


@pytest.mark.parametrize(
    "change",
    [
        {"status": "suspended"},
        {"status": "provisioning_failed"},
        {"status": "provisioning"},
        {"authorization_revision": 2},
        {"revision": 2},
        {"blocking_codes": ["waiting"]},
        {"execution_binding_id": None},
        {"tenant_id": "foreign"},
        {"application_project_id": "foreign"},
    ],
)
def test_suspension_or_policy_change_blocks_a_previous_placement(case, change):
    rewrite(case, "project", **change)
    denied(case)


@pytest.mark.parametrize(
    "change",
    [
        {"cluster_binding_id": "other"},
        {"namespace": "foreign"},
        {"namespace_uid": "replaced"},
        {"ownership_sha256": "0" * 64},
        {"service_account": "default"},
        {"service_account_uid": "new-account"},
        {"workload_identity_sha256": "e" * 64},
        {"network_policy_sha256": "5" * 64},
        {"quota_sha256": "b" * 64},
    ],
)
def test_unchanged_namespace_name_cannot_replace_current_owner_observations(case, change):
    observation = case["observed"]
    case["observed"] = replace(observation, baseline=replace(observation.baseline, **change))
    denied(case)


@pytest.mark.parametrize(
    "change",
    [
        {"active": False},
        {"deleting": True},
        {"active": 1},
        {"checked_at": NOW - timedelta(microseconds=1)},
    ],
)
def test_only_a_current_active_observation_can_support_placement(case, change):
    case["observed"] = replace(case["observed"], **change)
    denied(case)


@pytest.mark.parametrize("key", ["profile", "binding", "project", "launch"])
def test_replaced_original_is_never_adopted(case, key):
    case["pins"] = replace(case["pins"], **{key + "_sha256": "0" * 64})
    denied(case)


def test_existing_work_capacity_cannot_admit_a_new_coordinator(case):
    decision = runtime_capacity(json.loads(case["launch"]), work="existing_bounded")
    case.update(
        resources=decision, pins=replace(case["pins"], resource_sha256=sha(decision.decision))
    )
    denied(case)


def test_matching_but_default_service_identity_is_never_accepted(case):
    baseline = replace(case["pins"].baseline, service_account="default")
    case.update(
        pins=replace(case["pins"], baseline=baseline),
        observed=replace(case["observed"], baseline=baseline),
    )
    denied(case)


def test_same_namespace_after_policy_rollover_needs_a_new_observation(case):
    profile = json.loads(case["profile"])
    profile["spec"]["project_execution"]["baseline_policy_digest"] = "f" * 64
    rewrite(case, "profile", spec=profile["spec"])
    rewrite(case, "binding", policy_digest="f" * 64, revision=3)
    denied(case)
    case["observed"] = replace(case["observed"], binding_sha256=sha(case["binding"]))
    denied(case)
    case["observed"] = replace(
        case["observed"], policy_sha256=sha(canonical_json(profile["spec"]["project_execution"]))
    )
    assert assess_placement(**case).namespace_uid == "ns-uid"


def test_new_binding_revision_alone_invalidates_readiness(case):
    rewrite(case, "binding", revision=3)
    denied(case)


def test_live_evidence_from_a_previous_quota_configuration_cannot_be_carried_forward(case):
    profile = json.loads(case["profile"])
    profile["spec"]["project_execution"]["tenant_budget_policy_digest"] = "c" * 64
    rewrite(case, "profile", spec=profile["spec"])
    denied(case)


def test_expired_launch_deadline_never_expands_with_current_quota(case):
    budget = json.loads(case["launch"])["budget"] | {"deadline": NOW.isoformat()}
    rewrite(case, "launch", budget=budget)
    denied(case)


def test_new_resource_observation_requires_matching_owner_pin(case):
    case["pins"] = replace(case["pins"], resource_sha256="f" * 64)
    denied(case)


@pytest.mark.parametrize("issue", ["prior_policy", "unknown_profile", "different_class", "unsafe"])
def test_decision_and_launch_agreement_cannot_override_deployed_capacity(case, issue):
    spec = json.loads(case["profile"])["spec"]
    policy = spec["resource_management"]
    selected = policy["workload_profiles"][0]
    if issue == "prior_policy":
        policy["policy_id"] = "replacement"
    if issue == "different_class":
        selected["workload_class"] = "workspace"
    if issue == "unsafe":
        selected["requests"]["memory_bytes"] = selected["limits"]["memory_bytes"] - 1
    rewrite(case, "profile", spec=spec)
    if issue != "prior_policy":
        rewrite(case, "launch", resource_policy_digest=sha(canonical_json(policy)))
    capacity = runtime_capacity(
        json.loads(case["launch"]), "missing" if issue == "unknown_profile" else "runtime-test"
    )
    case.update(
        resources=capacity, pins=replace(case["pins"], resource_sha256=sha(capacity.decision))
    )
    denied(case)


def test_scope_components_are_unambiguous_and_never_used_verbatim():
    prefix = "p" * 20
    name = project_namespace(prefix, "deployment", "private-tenant", "private-project")
    assert name.startswith(prefix + "-") and len(name) <= 63 and "private" not in name
    assert (
        len(
            {
                project_namespace(prefix, *parts)
                for parts in [("ab", "c", "d"), ("a", "bc", "d"), ("a", "b", "cd")]
            }
        )
        == 3
    )
    for bad in ("", "Team", "p" * 21, "a\n", "a.b"):
        with pytest.raises(WorkingStateError):
            project_namespace(bad, "a", "b", "c")


@pytest.mark.parametrize("name", ["default", "-bad", "bad-", "x..y", "x/y", "\n", "a" * 254])
def test_rejects_non_dedicated_or_invalid_service_accounts_even_when_pins_agree(case, name):
    baseline = replace(case["pins"].baseline, service_account=name)
    case.update(
        pins=replace(case["pins"], baseline=baseline),
        observed=replace(case["observed"], baseline=baseline),
    )
    denied(case)


@pytest.mark.parametrize(
    "collision",
    ["aep-project", "aep-project-shared", "shared-data", "Aep", "ns.", "a" * 64, "ns\n", "-ns"],
)
def test_shared_namespaces_are_valid_distinct_and_outside_the_project_prefix(case, collision):
    spec = json.loads(case["profile"])["spec"]
    spec["namespace_bindings"]["control"] = collision
    rewrite(case, "profile", spec=spec)
    denied(case)


def test_expired_resource_decision_cannot_be_refreshed_by_a_new_namespace_check(case):
    now = NOW + timedelta(seconds=5)
    case.update(observed=replace(case["observed"], checked_at=now), now=now)
    denied(case)


def test_matching_untrusted_ownership_field_type_does_not_count_as_evidence(case):
    updated = replace(case["pins"].baseline, ownership_sha256=False)
    case.update(
        pins=replace(case["pins"], baseline=updated),
        observed=replace(case["observed"], baseline=updated),
    )
    denied(case)
