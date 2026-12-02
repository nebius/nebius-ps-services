"""Unsafe binding/configuration rejection precedes provisioning effects."""

import configparser
import copy
import json
from pathlib import Path

import pytest

from aep_deployment.domain_storage import (
    provision_domain_databases,
    render_object_policies,
    render_pooler,
    validate_bindings,
)
from aep_deployment.foundation import compile_profile


def profile():
    fixtures = json.loads(
        (Path(__file__).parents[4] / "docs/contracts/fixtures/domain.json").read_text()
    )["fixtures"]
    return copy.deepcopy(
        next(row["value"] for row in fixtures if row["name"] == "DeploymentProfile-valid")
    )


@pytest.mark.parametrize(
    "case", ["role", "overlap", "wildcard", "secret", "ledger", "pool", "database"]
)
def test_invalid_binding_has_no_provisioning_side_effect(case, monkeypatch):
    import aep_deployment.domain_storage as module

    bindings = profile()["spec"]["domain_databases"]
    app, other = bindings["application"], bindings["knowledge"]
    if case == "role":
        app["runtime_role"] = other["migration_role"]
    elif case == "overlap":
        app["object_namespace"] = other["object_namespace"] + "/child"
    elif case == "wildcard":
        app["object_namespace"] += "/*"
    elif case == "secret":
        app["runtime_secret_ref"] = other["migration_secret_ref"]
    elif case == "ledger":
        app["migration_ledger"] = "aep.x;drop"
    elif case == "pool":
        app["pool_limit"] = False
    else:
        app["database_name"] = "postgres"

    def forbidden(*args, **kwargs):
        pytest.fail("Binding rejection must precede any connection")

    monkeypatch.setattr(module.psycopg, "connect", forbidden)
    with pytest.raises(ValueError):
        provision_domain_databases("unused", bindings, {})


def test_binding_validation_preserves_input_and_profile_cluster_budget():
    value = profile()
    original = copy.deepcopy(value)
    assert validate_bindings(value["spec"]["domain_databases"]) == value["spec"]["domain_databases"]
    assert value == original
    value["spec"]["capacity"]["application_pool_limit"] = 30
    with pytest.raises(ValueError, match="cluster connection budget"):
        compile_profile(value)


@pytest.mark.parametrize(
    "host,port,path",
    [
        ("upstream\n[databases]", 5432, "/run/auth"),
        ("upstream", True, "/run/auth"),
        ("upstream", 5432, "/run/../auth"),
        ("upstream", 5432, "/run/auth\nadmin_users=admin"),
    ],
)
def test_pooler_rejects_configuration_injection(host, port, path):
    with pytest.raises(ValueError):
        render_pooler(
            profile()["spec"]["domain_databases"]["application"],
            upstream_host=host,
            upstream_port=port,
            auth_file=path,
        )


@pytest.mark.parametrize("domain", ["application", "knowledge", "memory"])
def test_pooler_targets_local_118_with_bounded_isolated_transaction_settings(domain):
    binding = profile()["spec"]["domain_databases"][domain]
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(
        render_pooler(
            binding,
            upstream_host="postgres",
            upstream_port=5432,
            auth_file="/run/domain/auth.txt",
        )
    )
    limit = str(binding["pool_limit"])
    assert config.sections() == ["databases", "pgbouncer"]
    assert dict(config["databases"]) == {
        binding["database_name"]: (
            f"host=postgres port=5432 dbname={binding['database_name']} "
            f"user={binding['runtime_role']} pool_size={limit} max_db_connections={limit}"
        )
    }
    pooler = config["pgbouncer"]
    assert "max_prepared_statements" not in pooler  # Added in PgBouncer 1.21.
    assert pooler["pool_mode"] == "transaction"
    for setting in (
        "default_pool_size",
        "max_db_connections",
        "max_user_connections",
        "max_client_conn",
    ):
        assert pooler[setting] == limit
    assert pooler["min_pool_size"] == pooler["reserve_pool_size"] == "0"
    assert pooler["auth_type"] == "scram-sha-256"
    assert pooler["auth_file"] == "/run/domain/auth.txt"
    assert pooler["server_reset_query"] == "DISCARD ALL"
    assert pooler["server_reset_query_always"] == "1"
    assert "auth_user" not in pooler


def test_object_policy_never_grants_bucket_root_or_foreign_namespace():
    bindings = profile()["spec"]["domain_databases"]
    policies = render_object_policies(bindings, bucket="example-artifacts")
    for name, policy in policies.items():
        prefix = bindings[name]["object_namespace"]
        listing = next(row for row in policy["Statement"] if "s3:ListBucket" in row["Action"])
        assert listing["Condition"] == {"StringLike": {"s3:prefix": [prefix + "/", prefix + "/*"]}}
        objects = next(row for row in policy["Statement"] if "s3:PutObject" in row["Action"])
        assert objects["Resource"] == ["arn:aws:s3:::example-artifacts/" + prefix + "/*"]
        assert "*" not in objects["Action"]
