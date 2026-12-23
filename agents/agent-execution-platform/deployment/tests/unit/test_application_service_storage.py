"""Independent deployment distribution rejects unsafe service declarations early."""

import copy
import json
from pathlib import Path

import pytest

from aep_deployment import application_service_storage as product
from aep_deployment.foundation import compile_profile


def profile():
    rows = json.loads(
        (Path(__file__).parents[3] / "docs/contracts/fixtures/domain.json").read_text()
    )["fixtures"]
    return copy.deepcopy(
        next(row["value"] for row in rows if row["name"] == "DeploymentProfile-valid")
    )


@pytest.mark.parametrize(
    "kind",
    [
        "missing",
        "missing_environment",
        "scope",
        "digest",
        "role",
        "service_role",
        "ref",
        "float",
        "access",
    ],
)
@pytest.mark.parametrize("prefix", product.PREFIXES)
def test_unsafe_binding_never_connects_or_reads_credentials(kind, prefix, monkeypatch):
    value = profile()
    binding = value["spec"]["application_service_database_binding"]
    if kind == "missing":
        del binding[prefix + "_role"]
    elif kind == "missing_environment":
        del binding["environment_id"]
    elif kind == "scope":
        binding["environment_id"] = "other"
    elif kind == "digest":
        binding["domain_binding_sha256"] = "0" * 64
    elif kind == "role":
        binding[prefix + "_role"] = value["spec"]["domain_databases"]["memory"]["owner_role"]
    elif kind == "service_role":
        other = next(name for name in product.PREFIXES if name != prefix)
        binding[prefix + "_role"] = binding[other + "_role"]
    elif kind == "ref":
        binding[prefix + "_secret_ref"] = value["spec"]["domain_databases"]["application"][
            "runtime_secret_ref"
        ]
    elif kind == "float":
        binding[prefix + "_pool_limit"] = 1.0
    else:
        binding[prefix + "_database_access"] = ["knowledge_db"]

    def forbidden(*args, **kwargs):
        pytest.fail("Rejected input must precede provisioning")

    monkeypatch.setattr(product.psycopg, "connect", forbidden)
    monkeypatch.setattr("aep_deployment.foundation._credential", forbidden)
    with pytest.raises(ValueError):
        product.provision_application_service_roles(
            "unused",
            value["spec"]["domain_databases"],
            binding,
            {},
            deployment_id=value["metadata"]["name"],
            environment_id="sample-staging",
        )


def test_compile_profile_is_detached_and_unqualified_with_service_capacity():
    value = profile()
    value["spec"]["namespace_bindings"] = {
        name: "fixture-" + name for name in value["spec"]["namespace_bindings"]
    }
    result = compile_profile(value)
    assert result["qualified_for_runtime"] is False
    assert (
        result["application_service_database_binding"]
        == value["spec"]["application_service_database_binding"]
    )
    result["application_service_database_binding"]["effect_control_database_access"].clear()
    assert value["spec"]["application_service_database_binding"][
        "effect_control_database_access"
    ] == ["application_db"]
    value["spec"]["capacity"]["application_pool_limit"] = (
        sum(row["pool_limit"] for row in value["spec"]["domain_databases"].values())
        + value["spec"]["capacity"]["reserved_critical_connections"]
    )
    with pytest.raises(ValueError, match="cluster connection budget"):
        compile_profile(value)


def test_binding_validator_requires_explicit_enclosing_scope():
    value = profile()
    binding = value["spec"]["application_service_database_binding"]
    with pytest.raises(TypeError):
        product.validate_binding(binding, value["spec"]["domain_databases"])
    assert (
        product.validate_binding(
            binding,
            value["spec"]["domain_databases"],
            deployment_id=value["metadata"]["name"],
            environment_id="sample-staging",
        )
        == binding
    )
