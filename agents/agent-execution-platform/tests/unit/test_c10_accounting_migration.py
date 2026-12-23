"""Closed current registration and immutable historical source evidence."""

import hashlib
import json
from importlib.resources import files
from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.db.migration_inventory import application_inventory, domain_inventory
from ai_support.deployment_control.c10_accounting_migration import migrate_c10_accounting
from ai_support.deployment_control.c10_accounting_schema import create_c10_accounting_schema
from ai_support.deployment_control.installation_domain_profiles import domain_profile


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def test_exact_current_registration_and_historical_104_source_pins():
    document = json.loads(
        files("ai_support").joinpath("data/application-migrations.json").read_bytes()
    )
    assert (
        hashlib.sha256(canonical(document["units"][:68])).hexdigest()
        == "c3bbc493c454df8da85a119a5c4eb5b7c6fa1343938f8b67ce9789e3f81df60b"
    )
    paths = {path for unit in document["units"][:68] for path in unit["source_paths"]}
    assert len(paths) == 104
    hashes = {
        path: hashlib.sha256(
            files("ai_support").joinpath(path.removeprefix("ai_support/")).read_bytes()
        ).hexdigest()
        for path in paths
    }
    assert (
        hashlib.sha256(canonical(hashes)).hexdigest()
        == "7ae6a9750e551ff83b8d1bc241175af4953a1c7fce7e9d56e6dc585dd5ca4b3e"
    )
    units = application_inventory()
    assert units[68].version == 69
    assert (
        units[68].entrypoint
        == "ai_support.deployment_control.c10_accounting_migration:migrate_c10_accounting"
    )
    assert set(units[68].source_paths) == set(units[67].source_paths) | {
        "ai_support/deployment_control/" + name + ".py"
        for name in (
            "c10_accounting_migration",
            "c10_accounting_schema",
            "c10_accounting_catalog",
            "c10_accounting_predecessor_schema",
        )
    }
    profile = domain_profile("application_db")
    assert (profile.target_version, profile.postconditions_version) == (72, 22)


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
def test_nonapp_stays_at_original_m67_closure(domain):
    units = domain_inventory(domain)
    assert units[-1].source_paths == application_inventory()[66].source_paths
    profile = domain_profile(domain)
    assert (profile.target_version, profile.postconditions_version) == (3, 2)


@pytest.mark.parametrize("state", ["IDLE", "INERROR", "ACTIVE", "UNKNOWN"])
def test_requires_original_usable_transaction_before_any_sql(state):
    class NoSQL:
        info = SimpleNamespace(transaction_status=getattr(TransactionStatus, state))

        def execute(self, *_):
            pytest.fail("invalid transaction reached SQL")

    with pytest.raises(ValueError):
        migrate_c10_accounting(NoSQL(), sql.Identifier("aep", "application_migrations"), "runtime")


@pytest.mark.parametrize("field", ["owner_role", "migration_role"])
@pytest.mark.parametrize("value", [None, True, "invalid role", "role'; SELECT 1"])
def test_declarations_reject_nonliteral_role_identity_before_sql(field, value):
    class NoSQL:
        def execute(self, *_):
            pytest.fail("invalid role reached SQL")

    binding = {"owner_role": "owner", "migration_role": "migration", field: value}
    with pytest.raises(ValueError):
        create_c10_accounting_schema(NoSQL(), binding)
