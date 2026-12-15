"""Current C5 registration preserves every historical unit and source byte."""

import hashlib
import json
from importlib.resources import files
from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.db.migration_inventory import application_inventory, domain_inventory
from ai_support.db.resource_control_migration import migrate_resource_control
from ai_support.deployment_control.installation_domain_profiles import domain_profile


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def test_m70_exact_closure_and_immutable_69_units_108_sources():
    document = json.loads(
        files("ai_support").joinpath("data/application-migrations.json").read_bytes()
    )
    assert hashlib.sha256(canonical(document["units"][:69])).hexdigest() == (
        "983cf394a8f7d1f545c36adecece018311c37db03f4bc9bce0227c6dfb545295"
    )
    paths = {path for unit in document["units"][:69] for path in unit["source_paths"]}
    assert len(paths) == 108
    hashes = {
        path: hashlib.sha256(
            files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
        ).hexdigest()
        for path in paths
    }
    assert hashlib.sha256(canonical(hashes)).hexdigest() == (
        "fd80b3117b50ae827d69e856f1dd1144cda5da25dad25d1a626ae83e039d4400"
    )
    units = application_inventory()
    assert [unit.version for unit in units] == list(range(1, 73))
    resource_control = units[69]
    assert (
        resource_control.entrypoint
        == "ai_support.db.resource_control_migration:migrate_resource_control"
    )
    assert len(resource_control.source_paths) == 59
    assert set(resource_control.source_paths) == set(units[68].source_paths) | {
        "ai_support/db/resource_control_migration.py",
        "ai_support/db/resource_control_predecessor_schema.py",
        *{
            "ai_support/" + name + ".py"
            for name in (
                "resource_control_schema",
                "resource_control_records",
                "resource_coverage",
                "resource_observation_candidates",
                "resource_policy",
                "resource_recovery",
            )
        },
    }
    profile = domain_profile("application_db")
    assert (profile.target_version, profile.postconditions_version) == (72, 22)


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
def test_nonapp_keeps_original_m67_source_closure_and_3_2(domain):
    assert domain_inventory(domain)[-1].source_paths == application_inventory()[66].source_paths
    profile = domain_profile(domain)
    assert (profile.target_version, profile.postconditions_version) == (3, 2)


@pytest.mark.parametrize("state", ["IDLE", "INERROR", "ACTIVE", "UNKNOWN"])
def test_unusable_transaction_refuses_before_sql(state):
    class NoSQL:
        info = SimpleNamespace(transaction_status=getattr(TransactionStatus, state))

        def execute(self, *_):
            pytest.fail("invalid transaction reached SQL")

    with pytest.raises(ValueError):
        migrate_resource_control(
            NoSQL(), sql.Identifier("aep", "application_migrations"), "runtime"
        )
