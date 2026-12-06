"""Coordinator oracle for finite configuration; this is not live qualification."""

import copy
import hashlib
import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

CONTRACTS = Path(__file__).resolve().parents[3] / "docs/contracts"


def candidate_profile():
    fixtures = json.loads((CONTRACTS / "fixtures/domain.json").read_text())["fixtures"]
    profile = copy.deepcopy(
        next(x["value"] for x in fixtures if x["name"] == "DeploymentProfile-valid")
    )
    profile["spec"]["namespace_bindings"] = {
        key: "fixture-" + key for key in profile["spec"]["namespace_bindings"]
    }
    # The input is a structural development candidate. Synthetic evidence IDs
    # must never turn model/provider/cluster dependencies into qualified ones.
    return profile


def test_profile_compiles_distinct_finite_domains_without_claiming_readiness():
    module = importlib.import_module("aep_deployment.foundation")
    profile = candidate_profile()
    before = copy.deepcopy(profile)
    result = module.compile_profile(profile)
    assert profile == before
    assert result["qualified_for_runtime"] is False
    assert set(result["domain_databases"]) == {"application", "knowledge", "memory"}
    domains = list(result["domain_databases"].values())
    for field in (
        "database_name",
        "owner_role",
        "runtime_role",
        "migration_role",
        "migration_ledger",
    ):
        assert len({d[field] for d in domains}) == 3
    for domain in domains:
        assert type(domain["pool_limit"]) is int and domain["pool_limit"] > 0
        assert len({domain[k] for k in ("owner_role", "runtime_role", "migration_role")}) == 3
        assert domain["runtime_database_access"] == [domain["database_name"]]
    assert {"model", "temporal", "kubernetes", "cnpg", "redis", "agent_runtime"} <= set(
        result["unavailable_capabilities"]
    )
    # Independent canonicalization for this ASCII/integer-only fixture's stable
    # configuration identity is supplied by the compiler's serialized bytes.
    content = result["canonical_profile"]
    assert isinstance(content, bytes)
    assert json.loads(content) == profile
    assert result["profile_sha256"] == hashlib.sha256(content).hexdigest()


@pytest.mark.parametrize(
    "case",
    [
        "shared_runtime",
        "shared_ledger",
        "owner_runtime",
        "cross_database",
        "zero_pool",
        "boolean_pool",
        "unbounded",
        "shared_namespace",
        "http_origin",
        "unknown_field",
    ],
)
def test_profile_rejects_unsafe_or_ambiguous_configuration(case):
    compile_profile = importlib.import_module("aep_deployment.foundation").compile_profile
    profile = candidate_profile()
    spec = profile["spec"]
    app = spec["domain_databases"]["application"]
    knowledge = spec["domain_databases"]["knowledge"]
    if case == "shared_runtime":
        knowledge["runtime_role"] = app["runtime_role"]
    elif case == "shared_ledger":
        knowledge["migration_ledger"] = app["migration_ledger"]
    elif case == "owner_runtime":
        app["runtime_role"] = app["owner_role"]
    elif case == "cross_database":
        app["runtime_database_access"].append(knowledge["database_name"])
    elif case == "zero_pool":
        app["pool_limit"] = 0
    elif case == "boolean_pool":
        app["pool_limit"] = True
    elif case == "unbounded":
        spec["capacity"]["max_agent_tasks"] = None
    elif case == "shared_namespace":
        spec["namespace_bindings"]["data"] = spec["namespace_bindings"]["control"]
    elif case == "http_origin":
        spec["public_origin"] = "http://example.invalid"
    else:
        spec["skip_qualification"] = True
    with pytest.raises(ValueError):
        compile_profile(profile)


def test_foundation_cli_help_has_no_runtime_effects():
    result = subprocess.run(
        [sys.executable, "-m", "aep_deployment.foundation", "--help"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0
    assert "usage:" in result.stdout.lower()
    assert not result.stderr


@pytest.mark.parametrize(
    "options",
    [
        ["--release-manifest", "manifest.json"],
        ["--resource-profile-id", "runtime-test"],
        ["--runtime-content-output", "out.json"],
        ["--release-manifest", "manifest.json", "--resource-profile-id", "runtime-test"],
        ["--release-manifest", "manifest.json", "--runtime-content-output", "out.json"],
        ["--resource-profile-id", "runtime-test", "--runtime-content-output", "out.json"],
    ],
)
def test_runtime_options_are_all_or_none_before_input_io(options, monkeypatch, tmp_path):
    module = importlib.import_module("aep_deployment.foundation")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["foundation", "missing-profile.json", *options])
    with pytest.raises(SystemExit) as stopped:
        module.main()
    assert stopped.value.code == 2
    assert not list(tmp_path.iterdir())


def test_profile_only_cli_preserved(monkeypatch, tmp_path, capsys):
    module = importlib.import_module("aep_deployment.foundation")
    path = tmp_path / "profile.json"
    profile = candidate_profile()
    path.write_text(json.dumps(profile))
    monkeypatch.setattr(sys, "argv", ["foundation", str(path)])
    module.main()
    expected = module.compile_profile(profile)
    expected.pop("canonical_profile")
    assert json.loads(capsys.readouterr().out) == expected


QUOTA_ROLES = ("control", "integrations", "data", "temporal", "observability")
QUOTA_PATHS = (
    ("requests", "cpu_millicores"),
    ("requests", "memory_bytes"),
    ("requests", "ephemeral_bytes"),
    ("limits", "cpu_millicores"),
    ("limits", "memory_bytes"),
    ("limits", "ephemeral_bytes"),
    ("nonterminal_pods",),
    ("job_objects",),
    ("persistent_volume_claims",),
    ("requested_storage_bytes",),
)


def test_namespace_quotas_render_exact_objects_order_units_and_detach():
    compile_profile = importlib.import_module("aep_deployment.foundation").compile_profile
    profile = candidate_profile()
    expected = []
    for index, role in enumerate(QUOTA_ROLES, 1):
        profile["spec"]["namespace_quotas"][role] = {
            "requests": {
                "cpu_millicores": index,
                "memory_bytes": index + 10,
                "ephemeral_bytes": index + 20,
            },
            "limits": {
                "cpu_millicores": index + 30,
                "memory_bytes": index + 40,
                "ephemeral_bytes": index + 50,
            },
            "nonterminal_pods": index + 60,
            "job_objects": index + 70,
            "persistent_volume_claims": index + 80,
            "requested_storage_bytes": index + 90,
        }
        expected.append(
            {
                "apiVersion": "v1",
                "kind": "ResourceQuota",
                "metadata": {"name": "aep-foundation-quota", "namespace": "fixture-" + role},
                "spec": {
                    "hard": {
                        "requests.cpu": f"{index}m",
                        "limits.cpu": f"{index + 30}m",
                        "requests.memory": str(index + 10),
                        "limits.memory": str(index + 40),
                        "requests.ephemeral-storage": str(index + 20),
                        "limits.ephemeral-storage": str(index + 50),
                        "pods": str(index + 60),
                        "count/jobs.batch": str(index + 70),
                        "persistentvolumeclaims": str(index + 80),
                        "requests.storage": str(index + 90),
                    }
                },
            }
        )
    original = copy.deepcopy(profile)
    compiled = compile_profile(profile)
    assert compiled["namespace_resource_quotas"] == expected
    assert compiled["qualified_for_runtime"] is False
    assert profile == original
    # JSON member order must not choose a different namespace or resource order.
    profile["spec"]["namespace_quotas"] = dict(
        reversed(list(profile["spec"]["namespace_quotas"].items()))
    )
    profile["spec"]["namespace_bindings"] = dict(
        reversed(list(profile["spec"]["namespace_bindings"].items()))
    )
    assert compile_profile(profile) == compiled
    compiled["namespace_resource_quotas"][0]["spec"]["hard"]["pods"] = "changed"
    compiled["namespace_resource_quotas"][1]["metadata"]["namespace"] = "changed"
    assert compile_profile(original)["namespace_resource_quotas"] == expected
    assert profile == original


@pytest.mark.parametrize("value", [0, 9007199254740991])
def test_namespace_quota_exact_integer_endpoints(value):
    profile = candidate_profile()
    for allocation in profile["spec"]["namespace_quotas"].values():
        for path in QUOTA_PATHS:
            target = allocation if len(path) == 1 else allocation[path[0]]
            target[path[-1]] = value
    result = importlib.import_module("aep_deployment.foundation").compile_profile(profile)
    assert len(result["namespace_resource_quotas"]) == 5
    for quota in result["namespace_resource_quotas"]:
        hard = quota["spec"]["hard"]
        assert len(hard) == 10
        assert all(v == str(value) + ("m" if k.endswith(".cpu") else "") for k, v in hard.items())


@pytest.mark.parametrize("path", QUOTA_PATHS)
@pytest.mark.parametrize("value", [True, False, -1, 1.0, 0.5, 9007199254740992, "1", None])
def test_namespace_quota_rejects_non_exact_or_unbounded_quantities(path, value):
    profile = candidate_profile()
    allocation = profile["spec"]["namespace_quotas"]["control"]
    target = allocation if len(path) == 1 else allocation[path[0]]
    target[path[-1]] = value
    with pytest.raises(ValueError):
        importlib.import_module("aep_deployment.foundation").compile_profile(profile)


@pytest.mark.parametrize("role", QUOTA_ROLES)
@pytest.mark.parametrize("dimension", ["cpu_millicores", "memory_bytes", "ephemeral_bytes"])
def test_namespace_quota_requests_cannot_exceed_limits(role, dimension):
    profile = candidate_profile()
    allocation = profile["spec"]["namespace_quotas"][role]
    allocation["requests"][dimension] = allocation["limits"][dimension] + 1
    with pytest.raises(ValueError, match="requests exceed limits"):
        importlib.import_module("aep_deployment.foundation").compile_profile(profile)


@pytest.mark.parametrize("role", QUOTA_ROLES)
def test_namespace_quota_rejects_each_missing_namespace(role):
    profile = candidate_profile()
    del profile["spec"]["namespace_quotas"][role]
    with pytest.raises(ValueError):
        importlib.import_module("aep_deployment.foundation").compile_profile(profile)


@pytest.mark.parametrize("path", QUOTA_PATHS)
def test_namespace_quota_rejects_each_missing_quantity(path):
    profile = candidate_profile()
    allocation = profile["spec"]["namespace_quotas"]["control"]
    target = allocation if len(path) == 1 else allocation[path[0]]
    del target[path[-1]]
    with pytest.raises(ValueError):
        importlib.import_module("aep_deployment.foundation").compile_profile(profile)


@pytest.mark.parametrize(
    "case",
    [
        "absent",
        "null",
        "foreign-role",
        "physical-role",
        "scope",
        "extra-dimension",
        "missing-requests",
        "missing-limits",
    ],
)
def test_namespace_quota_requires_closed_complete_deployment_input(case):
    profile = candidate_profile()
    quotas = profile["spec"]["namespace_quotas"]
    if case == "absent":
        del profile["spec"]["namespace_quotas"]
    elif case == "null":
        profile["spec"]["namespace_quotas"] = None
    elif case == "foreign-role":
        quotas["project"] = copy.deepcopy(quotas["control"])
    elif case == "physical-role":
        quotas["fixture-control"] = quotas.pop("control")
    elif case == "scope":
        quotas["control"]["scopes"] = ["BestEffort"]
    elif case == "extra-dimension":
        quotas["control"]["requests"]["pids"] = 1
    elif case == "missing-requests":
        del quotas["control"]["requests"]
    elif case == "missing-limits":
        del quotas["control"]["limits"]
    with pytest.raises(ValueError):
        importlib.import_module("aep_deployment.foundation").compile_profile(profile)


@pytest.mark.parametrize(
    "name",
    [
        "Upper",
        "has_underscore",
        "x" * 64,
        "two/names",
        "-bad",
        "control\n",
        "project",
        "project-one",
    ],
)
def test_foundation_quota_rejects_unsafe_or_reserved_static_names(name):
    profile = candidate_profile()
    profile["spec"]["project_execution"]["namespace_prefix"] = "project"
    profile["spec"]["namespace_bindings"]["control"] = name
    with pytest.raises(ValueError):
        importlib.import_module("aep_deployment.foundation").compile_profile(profile)


def test_namespace_quota_changes_profile_identity_without_claiming_capacity():
    module = importlib.import_module("aep_deployment.foundation")
    profile = candidate_profile()
    before = module.compile_profile(profile)
    profile["spec"]["namespace_quotas"]["data"]["requested_storage_bytes"] += 1
    after = module.compile_profile(profile)
    assert after["canonical_profile"] != before["canonical_profile"]
    assert after["profile_sha256"] != before["profile_sha256"]
    assert (
        after["namespace_resource_quotas"][2]["spec"]["hard"]["requests.storage"] == "17179869185"
    )
    assert after["qualified_for_runtime"] is False
    assert after["unavailable_capabilities"] == before["unavailable_capabilities"]


def test_namespace_quota_schema_mirrors_are_exact():
    project = CONTRACTS.parent.parent
    expected = (CONTRACTS / "schemas/domain.schema.json").read_bytes()
    for name in (
        "src/ai_support/data/schemas/domain.schema.json",
        "deployment/src/aep_deployment/data/domain.schema.json",
    ):
        assert (project / name).read_bytes() == expected


def test_current_deployment_fixtures_retain_their_declared_schema_outcomes():
    schema = json.loads((CONTRACTS / "schemas/domain.schema.json").read_bytes())
    validator = Draft202012Validator(
        {**schema, "$ref": "#/$defs/DeploymentProfile"}, format_checker=FormatChecker()
    )
    fixtures = json.loads((CONTRACTS / "fixtures/domain.json").read_bytes())["fixtures"]
    selected = [row for row in fixtures if row["definition"] == "DeploymentProfile"]
    assert len(selected) == 5
    for row in selected:
        assert validator.is_valid(row["value"]) == row["expected_valid"], row["name"]
