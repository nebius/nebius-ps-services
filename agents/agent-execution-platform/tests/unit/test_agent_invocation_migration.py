"""Ordinary invocation successor and preserved historical enrollment closure."""

import json
from importlib.resources import files

import pytest

from ai_support.db.migration_inventory import MigrationUnit, application_inventory, domain_inventory
from ai_support.deployment_control.installation_domain_profiles import domain_profile


def test_current_application_is_72_22():
    assert application_inventory()[-1].version == 72
    profile = domain_profile("application_db")
    assert (profile.target_version, profile.postconditions_version) == (72, 22)


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
def test_nonapp_coupling_remains_exact_m67_when_application_has_successor(monkeypatch, domain):
    original = application_inventory()
    enrolled = next(unit for unit in original if unit.version == 67)
    successor = MigrationUnit(
        68,
        "ai_support.agents.invocation_migration:migrate_agent_invocations",
        ("ai_support/agents/invocation_migration.py",),
    )
    monkeypatch.setattr(
        "ai_support.db.migration_inventory.application_inventory",
        lambda: (*original[:67], successor),
    )
    units = domain_inventory(domain)
    assert units[-1].source_paths == enrolled.source_paths
    assert (
        domain_profile(domain).target_version,
        domain_profile(domain).postconditions_version,
    ) == (3, 2)


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
@pytest.mark.parametrize("fault", ["missing", "duplicate", "wrong_entry", "wrong_closure"])
def test_nonapp_requires_exact_registered_m67(monkeypatch, domain, fault):
    from dataclasses import replace

    inventory = list(application_inventory())
    original = inventory[66]
    if fault == "missing":
        del inventory[66]
    elif fault == "duplicate":
        inventory.append(original)
    elif fault == "wrong_entry":
        inventory[66] = replace(
            original, entrypoint="ai_support.agents.invocation_migration:migrate_agent_invocations"
        )
    else:
        inventory[66] = replace(original, source_paths=inventory[-1].source_paths)
    monkeypatch.setattr(
        "ai_support.db.migration_inventory.application_inventory", lambda: tuple(inventory)
    )
    with pytest.raises(ValueError, match="domain_migration_inventory"):
        domain_inventory(domain)


def test_every_historical_unit_and_source_byte_is_preserved():
    import hashlib

    document = json.loads(
        files("ai_support").joinpath("data/application-migrations.json").read_bytes()
    )
    historical = json.dumps(document["units"][:67], sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(historical).hexdigest()
        == "b1bed5842fc621ac78ba4f5b9564fd958328f1a713746ef0676467a762b5a46b"
    )
    paths = {p for unit in document["units"][:67] for p in unit["source_paths"]}
    hashes = {
        p: hashlib.sha256(
            files("ai_support").joinpath(p.removeprefix("ai_support/")).read_bytes()
        ).hexdigest()
        for p in paths
    }
    raw = json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "1ca88a0ecf72b22b269b0eb1a78f864058039a999ad450978b4dd6886dc86b8a"
    )
    current = application_inventory()[67]
    assert current.entrypoint == "ai_support.agents.invocation_migration:migrate_agent_invocations"
    predecessor = application_inventory()[66]
    assert set(current.source_paths) == set(predecessor.source_paths) | {
        "ai_support/agents/" + name + ".py"
        for name in (
            "invocation_migration",
            "invocation_predecessor_schema",
            "invocation_catalog",
            "invocation_schema",
        )
    }
    assert not set(current.source_paths) & {
        "ai_support/db/application_migrations.py",
        "ai_support/db/installation_schema.py",
        "ai_support/db/migration_inventory.py",
        "ai_support/deployment_control/installation_domain_profiles.py",
    }


@pytest.mark.parametrize("status", ["IDLE", "INERROR", "ACTIVE", "UNKNOWN"])
def test_forward_refuses_outside_usable_transaction_before_sql(status):
    from types import SimpleNamespace

    from psycopg import sql
    from psycopg.pq import TransactionStatus

    from ai_support.agents.invocation_migration import migrate_agent_invocations

    class NoSQL:
        info = SimpleNamespace(transaction_status=getattr(TransactionStatus, status))

        def execute(self, *_):
            pytest.fail("invalid transaction reached SQL")

    with pytest.raises(ValueError):
        migrate_agent_invocations(
            NoSQL(), sql.Identifier("aep", "application_migrations"), "runtime"
        )


def test_invocation_ddl_bytes_change_only_the_new_artifact_unit():
    from tests.fixtures.migration_wheel import package_files, wheel

    from ai_support.contracts import strict_json
    from ai_support.migration_artifacts import produce_migration_artifact

    contents = package_files()
    path = "ai_support/agents/invocation_schema.py"
    first = strict_json(produce_migration_artifact(wheel(contents), "wheel:aep-python"))
    changed = {**contents, path: contents[path] + b"\n# changed source witness\n"}
    second = strict_json(produce_migration_artifact(wheel(changed), "wheel:aep-python"))
    assert first["units"][:67] == second["units"][:67]
    assert first["units"][67]["checksum"] != second["units"][67]["checksum"]
