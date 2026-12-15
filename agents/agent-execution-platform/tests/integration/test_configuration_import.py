"""Actual signed initial desired import; controlled peers are not cloud proof.

Run with --assert=plain. Fixture setup establishes existing namespace metadata;
product initialization, coordination acquisition and import perform their own
transitions. Protected snapshots remain in memory and never assertion reports.
"""

import asyncio
import base64
import time
from dataclasses import replace
from functools import partial

import pytest
from tests.fixtures.configuration_import import ImportPeer
from tests.integration.test_configuration_database import admin, opened, provision
from tests.integration.test_configuration_database import connections as connections
from tests.integration.test_configuration_database import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_configuration_database import objects as objects
from tests.integration.test_configuration_database import package_resources as package_resources
from tests.integration.test_configuration_database import trial as trial
from tests.integration.test_configuration_database import verifier as verifier
from tests.integration.test_original_journal_observation import snapshot

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control.configuration_inputs import digest
from ai_support.deployment_control.coordination import coordination
from ai_support.deployment_control.registry import _guard

pytestmark = pytest.mark.local_network


@pytest.fixture
def partition_trial(request, monkeypatch):
    """Declare private partition bytes before the genuine original signing chain."""
    from tests.fixtures import reviewed_installation_originals
    from tests.fixtures.product_preview_originals import produce

    rows = [
        {
            "domain": "application_db",
            "application_project_id": "partition-project",
            "limits": {"tokens": 5, "tool_calls": 4, "model_calls": 3, "cost_microunits": 2},
        }
    ]
    monkeypatch.setattr(
        reviewed_installation_originals, "produce", partial(produce, project_partitions=rows)
    )
    return request.getfixturevalue("trial")


def desired_state(trial):
    return {
        "imports": trial.database.observe(
            "SELECT generation,operation_id,record,record_sha256,original_inputs,original_inputs_sha256 "
            "FROM aep.configuration_publication_imports ORDER BY generation"
        ),
        "heads": trial.database.observe(
            "SELECT revision,desired_generation,active_generation,fence,recovery_generation,policy_sha256 "
            "FROM aep.configuration_publication_heads"
        ),
        "authority": [
            trial.database.observe("SELECT count(*) FROM aep." + name)[0][0]
            for name in (
                "configuration_verification_budgets",
                "configuration_verification_grants",
                "configuration_pending_publications",
                "configuration_publication_activations",
            )
        ],
    }


def test_real_initial_import_and_exact_replay_remain_inert(
    partition_trial, connections, monkeypatch
):
    trial = partition_trial
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    original_before = snapshot(trial, root)
    before = desired_state(trial)
    assert before == {"imports": [], "heads": [], "authority": [0, 0, 0, 0]}

    async def run():
        async with opened(trial, root, connections) as (owner, values):
            path = peer.intent_file(values["private_directory"])
            async with coordination(trial.journal.target.runtime, path) as coordinator:
                acquired = await coordinator.acquire()
                assert acquired.state == "prepared"
                result = await owner.import_configuration(**peer.arguments(coordinator))
                # Replays and conflicting retries require no retained lease.
                await coordinator.release()
                after = desired_state(trial)
                replay = await owner.import_configuration(**peer.arguments(coordinator))
                assert replay.canonical_bytes == result.canonical_bytes
                assert desired_state(trial) == after
                changed = peer.arguments(coordinator)
                policy = strict_json(changed["original"].raw_tenant_budget_policy)
                policy["project_partitions"][0]["limits"]["tokens"] += 1
                changed["original"] = replace(
                    changed["original"], raw_tenant_budget_policy=canonical_json(policy)
                )
                with pytest.raises(ValueError, match="^configuration_operation_conflict$"):
                    await owner.import_configuration(**changed)
                assert desired_state(trial) == after
                return result

    result = asyncio.run(run())
    state = desired_state(trial)
    assert len(state["imports"]) == len(state["heads"]) == 1
    generation, operation, raw, sha, inputs, inputs_sha = state["imports"][0]
    assert (generation, operation) == (1, peer.operation_id)
    assert bytes(raw) == result.canonical_bytes and sha == result.digest
    assert digest(bytes(inputs)) == inputs_sha
    retained = strict_json(bytes(inputs), max_bytes=32 * 1024**2)
    assert set(retained) == {"bytes", "public", "artifacts"}
    assert base64.b64decode(retained["bytes"]["raw_global_budget_policy"], validate=True) == (
        trial.journal.original.raw_global_budget_policy
    )
    retained_policy = base64.b64decode(retained["bytes"]["raw_tenant_budget_policy"], validate=True)
    assert retained_policy == trial.journal.original.raw_tenant_budget_policy
    assert strict_json(retained_policy)["project_partitions"] == [
        {
            "domain": "application_db",
            "application_project_id": "partition-project",
            "limits": {"tokens": 5, "tool_calls": 4, "model_calls": 3, "cost_microunits": 2},
        }
    ]
    credential = peer.original.review_inputs["reader_credential"]
    assert credential not in bytes(inputs) and base64.b64encode(credential) not in bytes(inputs)
    assert b"reader_credential" not in bytes(inputs)
    assert state["heads"][0][:4] == (1, 1, None, 1)
    assert state["heads"][0][4] == trial.journal.scope.recovery_generation
    assert state["heads"][0][5] == digest(trial.journal.original.raw_tenant_budget_policy)
    assert state["authority"] == [0, 0, 0, 0]
    assert result.record["qualified_for_runtime"] is False
    original_after = snapshot(trial, root)
    for table in ("configuration_publication_imports", "configuration_publication_heads"):
        assert original_before["all_application_rows"].pop(table) == []
        assert len(original_after["all_application_rows"].pop(table)) == 1
    assert original_after == original_before
    leases = [row for row in peer.server.objects.values() if row["kind"] == "Lease"]
    receipts = [row for row in peer.server.objects.values() if row["kind"] == "ConfigMap"]
    assert len(leases) == len(receipts) == 1
    assert leases[0]["spec"]["holderIdentity"] == ""
    assert receipts[0]["data"]["state"] == "prepared"


@pytest.mark.parametrize("fault", ["repository", "coordination-operation", "unacquired"])
def test_original_or_coordination_mismatch_cannot_seed_desired(
    trial, connections, monkeypatch, fault
):
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    before = desired_state(trial)
    original_before = snapshot(trial, root)
    changes = {}
    if fault == "repository":
        assembly = dict(peer.original.assembly_inputs)
        assembly["expected_repository_binding_id"] = "foreign"
        peer.original = replace(peer.original, assembly_inputs=assembly)
    elif fault == "coordination-operation":
        changes["operation_id"] = "foreign-operation"

    async def run():
        async with opened(trial, root, connections) as (owner, values):
            path = peer.intent_file(values["private_directory"], **changes)
            async with coordination(trial.journal.target.runtime, path) as coordinator:
                if fault != "unacquired":
                    await coordinator.acquire()
                with pytest.raises(ValueError):
                    await owner.import_configuration(**peer.arguments(coordinator))
                if (
                    not coordinator._blocked
                    and not coordinator._released
                    and coordinator._lease is not None
                ):
                    await coordinator.release()

    asyncio.run(run())
    assert desired_state(trial) == before
    assert snapshot(trial, root) == original_before


def test_import_platform_read_does_not_deadlock_lifecycle_history(trial, connections, monkeypatch):
    """Declared two-connection contention, not a new historical grant producer."""
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)

    async def run():
        async with opened(trial, root, connections) as (owner, values):
            path = peer.intent_file(values["private_directory"])
            async with coordination(trial.journal.target.runtime, path) as coordinator:
                await coordinator.acquire()
                action = None
                try:
                    # Model the existing history path's lifecycle-then-platform
                    # read with real PostgreSQL locks. It grants no permission.
                    with admin(trial) as history:
                        key = trial.journal.scope.key()
                        _guard(history, *key)
                        action = asyncio.create_task(
                            owner.import_configuration(**peer.arguments(coordinator))
                        )
                        deadline = time.monotonic() + 15
                        while not trial.database.observe(
                            "SELECT 1 FROM pg_stat_activity WHERE pid=%s "
                            "AND wait_event_type='Lock' AND wait_event='advisory'",
                            (owner._opened_connection.info.backend_pid,),
                        ):
                            assert not action.done() and time.monotonic() < deadline
                            await asyncio.sleep(0.01)
                        # A conflicting platform-row lock would block this read
                        # while the importer waits on history's lifecycle guard.
                        history.execute("SET LOCAL statement_timeout='500ms'")
                        row = history.execute(
                            "SELECT recovery_generation FROM aep.local_platforms "
                            "WHERE deployment_id=%s AND environment_id=%s FOR SHARE",
                            key,
                        ).fetchone()
                        assert row == (trial.journal.scope.recovery_generation,)
                    result = await action
                    assert result.record["desired_revision"]["generation"] == 1
                    await coordinator.release()
                finally:
                    if action is not None:
                        if not action.done():
                            action.cancel()
                        await asyncio.gather(action, return_exceptions=True)

    asyncio.run(run())
    assert desired_state(trial)["heads"][0][:4] == (1, 1, None, 1)


def test_cancellation_during_final_head_insert_rolls_back_both_rows(
    trial, connections, monkeypatch
):
    """A declared SQL contention fault never pre-satisfies a product transition."""
    peer = ImportPeer(trial, monkeypatch)
    root = provision(trial)
    before = snapshot(trial, root)

    async def run():
        async with opened(trial, root, connections) as (owner, values):
            path = peer.intent_file(values["private_directory"])
            async with coordination(trial.journal.target.runtime, path) as coordinator:
                await coordinator.acquire()
                with admin(trial) as blocker:
                    # SHARE permits initial/head reads but blocks the final insert.
                    blocker.execute("LOCK TABLE aep.configuration_publication_heads IN SHARE MODE")
                    action = asyncio.create_task(
                        owner.import_configuration(**peer.arguments(coordinator))
                    )
                    try:
                        deadline = time.monotonic() + 30
                        while not trial.database.observe(
                            "SELECT 1 FROM pg_stat_activity WHERE pid=%s "
                            "AND wait_event_type='Lock' AND query LIKE %s",
                            (
                                owner._opened_connection.info.backend_pid,
                                "INSERT INTO aep.configuration_publication_heads%",
                            ),
                        ):
                            assert not action.done() and time.monotonic() < deadline
                            await asyncio.sleep(0.01)
                        assert desired_state(trial)["imports"] == []
                        action.cancel()
                        while not owner._stop.is_set():
                            assert not action.done()
                            await asyncio.sleep(0.001)
                        assert owner._workers and not owner._opened_connection.closed
                        assert trial.database.observe(
                            "SELECT clock_timestamp()-query_start < interval '1 second' "
                            "FROM pg_stat_activity WHERE pid=%s AND wait_event_type='Lock'",
                            (owner._opened_connection.info.backend_pid,),
                        ) == [(True,)]
                        # Resume SQL before its two-second lock timeout. Cancellation
                        # must roll back the resumed insert and preceding import row.
                        blocker.commit()
                        with pytest.raises(asyncio.CancelledError):
                            await action
                        assert not owner._workers and owner._stop.is_set()
                    finally:
                        if not action.done():
                            action.cancel()
                        await asyncio.gather(action, return_exceptions=True)
                await coordinator.release()

    asyncio.run(run())
    assert desired_state(trial) == {"imports": [], "heads": [], "authority": [0, 0, 0, 0]}
    assert snapshot(trial, root) == before
