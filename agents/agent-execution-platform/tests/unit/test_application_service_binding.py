"""Exact service-binding structure, joins and pure compilation boundaries."""

import copy
import hashlib
import json
from itertools import combinations
from pathlib import Path

import pytest

from ai_support.configuration import agent_configuration_profiles
from ai_support.contracts import ContractRegistry, canonical_json
from ai_support.db.application_service_binding import (
    FIELDS,
    PREFIXES,
    validate_binding,
    validate_profile_binding,
)


def profile():
    rows = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_text()
    )["fixtures"]
    return copy.deepcopy(
        next(row["value"] for row in rows if row["name"] == "DeploymentProfile-valid")
    )


def check(binding, value):
    return validate_binding(
        binding,
        value["spec"]["domain_databases"],
        deployment_id=value["metadata"]["name"],
        environment_id="sample-staging",
    )


def test_exact_binding_detached_and_original_serialization_unchanged():
    value = profile()
    domains = value["spec"]["domain_databases"]
    before = canonical_json(domains)
    binding = value["spec"]["application_service_database_binding"]
    result = check(binding, value)
    assert result == binding and result is not binding
    assert (
        result["case_jira_producer_database_access"]
        is not binding["case_jira_producer_database_access"]
    )
    assert (
        result["domain_binding_sha256"]
        == hashlib.sha256(canonical_json(domains["application"])).hexdigest()
    )
    assert canonical_json(domains) == before
    ContractRegistry().validate("ApplicationServiceDatabaseBinding", result)


@pytest.mark.parametrize("field", sorted(FIELDS))
def test_every_field_is_required(field):
    value = profile()
    binding = value["spec"]["application_service_database_binding"]
    del binding[field]
    with pytest.raises(ValueError):
        check(binding, value)
    with pytest.raises(ValueError):
        ContractRegistry().validate("ApplicationServiceDatabaseBinding", binding)


@pytest.mark.parametrize("field", ["schema_version", *(p + "_pool_limit" for p in PREFIXES)])
@pytest.mark.parametrize("number", [True, False, 1.0, 0, -1, 2**53, "1", None])
def test_exact_scalar_denials(field, number):
    value = profile()
    binding = value["spec"]["application_service_database_binding"]
    binding[field] = number
    with pytest.raises(ValueError):
        check(binding, value)


@pytest.mark.parametrize(
    "field", ["deployment_id", "environment_id", *(p + "_secret_ref" for p in PREFIXES)]
)
@pytest.mark.parametrize("text", ["", "a" * 513, "bad\x00value", "bad\ud800value", 12, None])
def test_plain_bounded_strings(field, text):
    value = profile()
    binding = value["spec"]["application_service_database_binding"]
    binding[field] = text
    with pytest.raises(ValueError):
        check(binding, value)


@pytest.mark.parametrize(
    "kind",
    [
        "extra",
        "domain",
        "deployment",
        "environment",
        "digest",
        "role_collision",
        "old_role_collision",
        "reference_collision",
        "old_reference_collision",
        "sql_role",
        "access",
        "pool",
    ],
)
def test_identity_scope_digest_and_authority_denials(kind):
    value = profile()
    binding = value["spec"]["application_service_database_binding"]
    if kind == "extra":
        binding["enabled"] = True
    elif kind == "domain":
        binding["database_name"] = "knowledge_db"
    elif kind == "deployment":
        binding["deployment_id"] = "other"
    elif kind == "environment":
        binding["environment_id"] = "other"
    elif kind == "digest":
        binding["domain_binding_sha256"] = "f" * 64
    elif kind == "role_collision":
        binding["effect_control_role"] = binding["case_jira_producer_role"]
    elif kind == "old_role_collision":
        binding["effect_control_role"] = value["spec"]["domain_databases"]["memory"]["owner_role"]
    elif kind == "reference_collision":
        binding["effect_control_secret_ref"] = binding["case_jira_producer_secret_ref"]
    elif kind == "old_reference_collision":
        binding["effect_control_secret_ref"] = value["spec"]["domain_databases"]["knowledge"][
            "migration_secret_ref"
        ]
    elif kind == "sql_role":
        binding["effect_control_role"] = "unsafe;role"
    elif kind == "access":
        binding["effect_control_database_access"] = ["application_db", "memory_db"]
    else:
        binding["effect_control_pool_limit"] = 2**53
    with pytest.raises(ValueError):
        check(binding, value)


def test_pure_profile_cannot_authenticate_environment_and_never_defaults_field():
    value = profile()
    value["spec"]["application_service_database_binding"]["environment_id"] = (
        "explicit-other-environment"
    )
    assert validate_profile_binding(value)["environment_id"] == "explicit-other-environment"
    with pytest.raises(ValueError, match="environment"):
        check(value["spec"]["application_service_database_binding"], value)
    del value["spec"]["application_service_database_binding"]
    with pytest.raises(ValueError):
        ContractRegistry().validate("DeploymentProfile", value)


def test_service_pools_are_included_in_profile_budget():
    value = profile()
    spec = value["spec"]
    total = (
        sum(x["pool_limit"] for x in spec["domain_databases"].values())
        + sum(spec["application_service_database_binding"][p + "_pool_limit"] for p in PREFIXES)
        + spec["capacity"]["reserved_critical_connections"]
    )
    spec["capacity"]["application_pool_limit"] = total
    validate_profile_binding(value)
    spec["capacity"]["application_pool_limit"] -= 1
    with pytest.raises(ValueError, match="cluster connection budget"):
        validate_profile_binding(value)


def test_current_configuration_compiler_accepts_complete_profile():
    resources, budgets = agent_configuration_profiles(profile())
    assert resources and budgets


def test_schema_required_profile_and_original_binding_definition():
    registry = ContractRegistry()
    assert (
        "application_service_database_binding"
        in registry.schema["$defs"]["DeploymentProfile"]["properties"]["spec"]["required"]
    )
    assert not any(
        any(prefix in key for prefix in PREFIXES)
        for key in registry.schema["$defs"]["DomainDatabaseBinding"]["properties"]
    )


def identity_paths(kind):
    suffixes = ("owner", "runtime", "migration") if kind == "role" else ("runtime", "migration")
    return [
        ("domain_databases", domain, suffix + "_" + kind)
        for domain in ("application", "knowledge", "memory")
        for suffix in suffixes
    ] + [("application_service_database_binding", prefix + "_" + kind) for prefix in PREFIXES]


@pytest.mark.parametrize("kind", ["role", "secret_ref"])
def test_every_pair_of_declared_identities_and_references_must_differ(kind):
    paths = identity_paths(kind)
    assert len(paths) == (13 if kind == "role" else 10)
    for left, right in combinations(paths, 2):
        value = profile()
        spec = value["spec"]
        first, second = spec, spec
        for key in left[:-1]:
            first = first[key]
        for key in right[:-1]:
            second = second[key]
        first[left[-1]] = second[right[-1]]
        binding = spec["application_service_database_binding"]
        binding["domain_binding_sha256"] = hashlib.sha256(
            canonical_json(spec["domain_databases"]["application"])
        ).hexdigest()
        with pytest.raises(ValueError):
            check(binding, value)


def test_service_policy_is_only_an_inert_action_template_shape():
    registry = ContractRegistry()
    rows = json.loads(
        (Path(__file__).parents[2] / "docs/contracts/fixtures/domain.json").read_text()
    )["fixtures"]
    human_modes = ["task_scope", "human_gated", "prohibited"]
    for name in ("ActionTemplate", "ActionProposal", "ActionView"):
        definition = registry.schema["$defs"][name]["properties"]["approval_requirement"]
        assert definition["enum"] == human_modes + (
            ["service_policy"] if name == "ActionTemplate" else []
        )
        assert "default" not in definition
        value = copy.deepcopy(next(row["value"] for row in rows if row["name"] == name + "-valid"))
        value["approval_requirement"] = "service_policy"
        if name == "ActionTemplate":
            registry.validate(name, value)
        else:
            with pytest.raises(ValueError):
                registry.validate(name, value)
