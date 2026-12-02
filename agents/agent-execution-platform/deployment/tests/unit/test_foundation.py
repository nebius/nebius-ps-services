"""Coordinator oracle for finite configuration; this is not live qualification."""

import copy
import hashlib
import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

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
