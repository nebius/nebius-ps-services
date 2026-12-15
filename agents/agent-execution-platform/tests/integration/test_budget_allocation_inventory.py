"""Genuine original-custody controls; execution and catalog composition are separate.

The positive trial requires the separately installed inventory catalog amendment.
No test adds policies, fabricates imports, bypasses RLS or replaces owner checks.
Run with --assert=plain; this file is authored but not executed in the offline unit lane.
"""

import asyncio

import pytest
from tests.fixtures.configuration_import import ImportPeer
from tests.fixtures.installation_target import protected
from tests.integration.test_configuration_database import admin, opened, provision
from tests.integration.test_configuration_database import connections as connections
from tests.integration.test_configuration_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import trial as trial
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_configuration_import import desired_state
from tests.integration.test_original_journal_observation import snapshot

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import budget_allocation_inventory as product
from ai_support.deployment_control.budget_allocation_authority import _load
from ai_support.deployment_control.configuration_database import ConfigurationDatabaseError
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.deployment_control.coordination import coordination

pytestmark = pytest.mark.local_network


def provision_purpose(root, owner, imported, raw_global):
    """Explicit custodian fixture setup, before the observed product operation."""
    payload = strict_json(owner._lineage.payload_raw)
    initial = owner._lineage.originals.journal.installation
    global_policy = strict_json(raw_global)
    evidence = imported.record["review_evidence"]
    value = {
        "format": "aep.installation-budget-allocation-authority.v1",
        "purpose": "configuration-verification-allocation-v1",
        "profile": "configuration-verification-only-v1",
        "operation_id": "allocation-inventory-fixture",
        "original_authority_sha256": digest(initial.raw),
        "database_origin_sha256": digest(canonical_json(payload["origin"])),
        "schema_origin_sha256": digest(canonical_json(payload["schema"]["origin"])),
        "installation_operation_id": initial.value["intent"]["operation_id"],
        "identity": payload["origin"]["identity"],
        "binding_sha256": digest(canonical_json(payload["binding"])),
        "global_policy_sha256": digest(raw_global),
        "authority_id": global_policy["authority_id"],
        "window_id": global_policy["window_id"],
        "window_start": "2020-01-01T00:00:00.000000Z",
        "window_end": "2099-01-01T00:00:00.000000Z",
        "review_sources": [
            {
                "source_environment_id": evidence["environment_id"],
                "repository_binding_id": evidence["repository_binding_id"],
                "review_policy_digest": evidence["review_policy_digest"],
            }
        ],
    }
    protected(root / "budget-allocation-authority.json", canonical_json(value))


def test_genuine_table_owner_credentials_without_purpose_are_insufficient(trial, connections):
    root = provision(trial)
    before = snapshot(trial, root)

    async def run():
        async with opened(trial, root, connections) as (owner, _):
            with pytest.raises(ConfigurationDatabaseError):
                await owner.observe_budget_allocation_inventory()

    asyncio.run(run())
    assert snapshot(trial, root) == before


def test_signed_import_and_installed_catalog_produce_only_application_observation(
    trial, connections, monkeypatch
):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)

    async def run():
        async with opened(trial, root, connections) as (owner, values):
            path = peer.intent_file(values["private_directory"])
            async with coordination(trial.journal.target.runtime, path) as coordinator:
                assert (await coordinator.acquire()).state == "prepared"
                imported = await owner.import_configuration(**peer.arguments(coordinator))
                await coordinator.release()
            provision_purpose(root, owner, imported, peer.original.raw_global_budget_policy)
            before, desired = snapshot(trial, root), desired_state(trial)
            first = await owner.observe_budget_allocation_inventory()
            second = await owner.observe_budget_allocation_inventory()
            assert first.record["source_sha256"] == second.record["source_sha256"]
            assert first.record["coverage"] == "application_only"
            assert first.record["complete_allocation_accounting"] is False
            assert first.record["qualified_for_runtime"] is False
            assert first.record["row_counts"]["aep.configuration_publication_imports"] == 1
            assert first.record["source_bytes"] == first.record["closure_reserved_rows"] == 0
            assert first.record["verification_maxima"] == []
            assert snapshot(trial, root) == before and desired_state(trial) == desired

    asyncio.run(run())


@pytest.mark.parametrize("alteration", ("bytes", "replacement", "mode"))
def test_original_purpose_recheck_refuses_changed_custodian_file(
    trial, connections, monkeypatch, alteration
):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)

    async def run():
        async with opened(trial, root, connections) as (owner, values):
            async with coordination(
                trial.journal.target.runtime, peer.intent_file(values["private_directory"])
            ) as coordinator:
                assert (await coordinator.acquire()).state == "prepared"
                imported = await owner.import_configuration(**peer.arguments(coordinator))
                await coordinator.release()
            provision_purpose(root, owner, imported, peer.original.raw_global_budget_policy)
            authority = _load(owner)
            path = root / "budget-allocation-authority.json"
            # Deliberate negative fixture intervention, never positive observation evidence.
            if alteration == "bytes":
                protected(path, b"{}")
            elif alteration == "mode":
                path.chmod(0o644)
            else:
                replacement = root / "allocation-negative-replacement"
                protected(replacement, path.read_bytes())
                replacement.replace(path)
            with pytest.raises(ValueError):
                authority.recheck()

    asyncio.run(run())


def test_installed_inventory_policy_is_exactly_select_for_original_session(trial, connections):
    root = provision(trial)

    async def run():
        async with opened(trial, root, connections) as (owner, _):
            with owner._allocation_inventory_transaction() as connection:
                payload = strict_json(owner._lineage.payload_raw)
                assert product._verify_catalog(connection, payload, owner._local) == digest(
                    canonical_json(product._catalog(payload))
                )
            # Independent catalog observation; never creates or modifies the policy.
            with admin(trial) as connection:
                for table in product._TABLES:
                    if table.global_visibility != "allocation_inventory_original":
                        continue
                    assert connection.execute(
                        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid=to_regclass(%s)",
                        (table.name,),
                    ).fetchone() == (True, True)
                    assert connection.execute(
                        "SELECT count(*) FROM pg_policy WHERE polrelid=to_regclass(%s) AND polname='allocation_inventory_original' AND polcmd='r' AND polwithcheck IS NULL",
                        (table.name,),
                    ).fetchone() == (1,)

    asyncio.run(run())


def test_original_inventory_sees_a_competing_tenant_hidden_from_runtime_scope(
    trial, connections, monkeypatch
):
    from psycopg import sql
    from psycopg.types.json import Jsonb
    from tests.unit.test_foundation_contract import budget_policy

    from ai_support.configuration import _tenant_budget_policy
    from ai_support.contracts import ContractRegistry

    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    competing = budget_policy()
    competing["tenant_id"] = "inventory-competing-tenant"
    ContractRegistry().validate("TenantBudgetPolicy", competing)
    _tenant_budget_policy(competing)
    # Declared fixture-only retained content, not an enrollment or signed import.
    # The product must report this content as unsupported ownership.
    with admin(trial) as connection:
        connection.execute(
            "INSERT INTO aep.tenants(tenant_id,slug,display_name,authorization_revision) VALUES(%s,%s,%s,0)",
            (competing["tenant_id"], competing["tenant_id"], "Inventory competing fixture"),
        )
        connection.execute(
            "INSERT INTO aep.tenant_budget_policies(tenant_id,policy_id,revision,record) VALUES(%s,%s,%s,%s)",
            (
                competing["tenant_id"],
                competing["policy_id"],
                competing["revision"],
                Jsonb(competing),
            ),
        )
        connection.execute(
            sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(trial.binding["runtime_role"]))
        )
        assert connection.execute("SELECT count(*) FROM aep.tenant_budget_policies").fetchone() == (
            0,
        )

    async def run():
        async with opened(trial, root, connections) as (owner, values):
            async with coordination(
                trial.journal.target.runtime, peer.intent_file(values["private_directory"])
            ) as coordinator:
                assert (await coordinator.acquire()).state == "prepared"
                imported = await owner.import_configuration(**peer.arguments(coordinator))
                await coordinator.release()
            provision_purpose(root, owner, imported, peer.original.raw_global_budget_policy)
            before = snapshot(trial, root)
            result = await owner.observe_budget_allocation_inventory()
            assert result.record["row_counts"]["aep.tenant_budget_policies"] == 1
            assert "tenant_policy_claim" in result.record["unsupported_owners"]
            assert result.complete_allocation_accounting is result.qualified_for_runtime is False
            assert snapshot(trial, root) == before

    asyncio.run(run())
