"""Genuine original seal workflow and explicit wire/lock faults; run --assert=plain.

Protected snapshots remain in memory. Fixture custody never precreates a seal;
each return oracle precedes fallback cleanup and event-loop shutdown.
"""

import asyncio
import copy
import json
import time
from contextlib import suppress

import pytest
from tests.fixtures.installation_database import CommitReplyProxy
from tests.fixtures.installation_journal import versions
from tests.fixtures.installation_target import protected
from tests.integration import test_original_local_authentication as authentication_tests
from tests.integration.test_original_journal_observation import snapshot
from tests.integration.test_original_local_authentication import invoke as authenticate
from tests.integration.test_original_local_operators import (
    arguments,
    confirm_native,
    prepare_native,
    provision,
)
from tests.integration.test_original_migration_journal import (
    assert_quiet,
    cli,
    observe_cli_owners,
)
from tests.integration.test_original_migration_journal import child_returns as child_returns
from tests.integration.test_original_migration_journal import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_original_migration_journal import objects as objects
from tests.integration.test_original_migration_journal import package_resources as package_resources
from tests.integration.test_original_migration_journal import trial as trial
from tests.integration.test_original_migration_journal import verifier as verifier
from tests.integration.test_original_runtime_journal import invoke as publish

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import migration_journal as operation
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.installation import lock_platform
from ai_support.local_operators.journal import digest
from ai_support.local_operators.migration_journal_io import MigrationJournalChildOwner
from ai_support.local_operators.runtime_transaction_io import RuntimeAuthenticationChildOwner

pytestmark = pytest.mark.local_network
authentication_returns = authentication_tests.child_returns


def invoke(trial, root, child_returns, *, observe=False):
    values, start = arguments(trial, root), child_returns.mark()
    factory = (
        operation.original_mutation_seal_observation
        if observe
        else operation.original_mutation_seal
    )

    async def run():
        owner = None
        try:
            try:
                async with factory(**values) as service:
                    owner = service._owner
                    method = service.observe_seal if observe else service.seal_source
                    result = await method()
                    for forbidden in ("attach", "pin", "reserve", "settle"):
                        with pytest.raises(LocalOperatorError):
                            await owner.call(forbidden)
                    with pytest.raises(LocalOperatorError):
                        await owner.freeze_head()
                    with pytest.raises(LocalOperatorError):
                        await method()
            finally:
                if owner is not None:
                    assert_quiet(owner, values)
                child_returns(start, migration=owner is not None)
            return result
        finally:
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    return asyncio.run(run())


def seal_delta(before, after, seal):
    """Only mutation_seal in the existing original row may change."""
    normalized = copy.deepcopy(after)
    for collection in ("rows", "all_application_rows"):
        values = normalized[collection]["local_platforms"]
        assert len(values) == 1
        row = json.loads(values[0][0])
        prior = json.loads(before[collection]["local_platforms"][0][0])
        assert prior["mutation_seal"] is None and row["mutation_seal"] == seal
        row["mutation_seal"] = None
        assert row == prior
        normalized[collection]["local_platforms"] = before[collection]["local_platforms"]
    assert normalized == before


def runtime_custody(trial, root):
    """Custodian input only; retain migration and factor custody for mixed trials."""
    protected(
        root / "runtime-database-custody.json",
        canonical_json(
            {
                "format": "aep.runtime-database-custody.v1",
                "database_authority_sha256": digest(
                    (root / "database-authority.json").read_bytes()
                ),
                "profile_sha256": trial.authority["profile_sha256"],
                "runtime_secret_ref": trial.binding["runtime_secret_ref"],
            }
        ),
    )
    protected(
        root / "runtime-database-password",
        trial.database.credential_files[trial.binding["runtime_secret_ref"]].read_bytes(),
    )


def test_actual_cli_seal_and_separate_observation_change_only_original_anchor(
    trial, child_returns, monkeypatch, capsys
):
    root = provision(trial)
    before = snapshot(trial, root)
    observed = observe_cli_owners(monkeypatch, child_returns, "original_mutation_seal_observation")
    sealed = observe_cli_owners(monkeypatch, child_returns, "original_mutation_seal")
    assert cli(trial, root, "source-seal-observe", {}) == 0
    assert json.loads(capsys.readouterr().out) == {"state": "open", "seal": None}
    assert snapshot(trial, root) == before
    assert cli(trial, root, "source-seal", {}) == 0
    output = capsys.readouterr()
    assert not output.err
    result = json.loads(output.out)
    assert result["state"] == "sealed"
    after = snapshot(trial, root)
    seal_delta(before, after, result["seal"])
    assert cli(trial, root, "source-seal", {}) == 1
    output = capsys.readouterr()
    assert not output.out and output.err == "Local operator command rejected.\n"
    assert cli(trial, root, "source-seal-observe", {}) == 0
    assert json.loads(capsys.readouterr().out) == result
    assert snapshot(trial, root) == after
    assert len(observed) == len(sealed) == 2


def test_seal_refuses_late_operator_confirmation_without_refunding_pending_state(
    trial, child_returns
):
    root = provision(trial)
    pending = prepare_native(trial, root)
    assert invoke(trial, root, child_returns)["state"] == "sealed"
    before = snapshot(trial, root)
    with pytest.raises(ValueError):
        confirm_native(trial, root, pending)
    assert snapshot(trial, root) == before


def test_seal_blocks_runtime_authentication_but_allows_exact_journal_drain(
    trial, child_returns, authentication_returns
):
    root = provision(trial)
    enrolled = prepare_native(trial, root)
    confirm_native(trial, root, enrolled)
    runtime_custody(trial, root)
    # Establish a real runtime transaction before the mutation boundary.
    challenge = authenticate(
        trial, root, "challenge", "pre-seal-browser", child_returns=authentication_returns
    )
    assert challenge["challenge_id"]
    assert invoke(trial, root, child_returns)["state"] == "sealed"
    before = snapshot(trial, root)
    with pytest.raises(ValueError):
        authenticate(
            trial, root, "challenge", "post-seal-browser", child_returns=authentication_returns
        )
    assert snapshot(trial, root) == before
    pending = trial.database.observe(
        "SELECT sequence FROM aep.local_outbox WHERE external_acknowledgment='pending' ORDER BY sequence"
    )
    assert pending
    for (sequence,) in pending:
        result = publish(trial, root, child_returns)
        assert result.state == "verified" and result.local_quiescent
        receipt = strict_json(result.receipt)
        assert receipt["sequence"] == sequence
        rows = trial.database.observe(
            "SELECT sequence,event_sha256,external_acknowledgment FROM aep.local_outbox ORDER BY sequence"
        )
        assert next(row for row in rows if row[0] == sequence) == (
            sequence,
            receipt["event_sha256"],
            "verified",
        )
        assert all(row[2] == ("verified" if row[0] <= sequence else "pending") for row in rows)
        heads = trial.journal.head_versions()
        assert sorted(row[1]["sequence"] for row in heads) == list(range(sequence + 1))
        current = trial.journal.witness_peer.observer.head_object(
            Bucket=trial.journal.witness_peer.binding.bucket, Key=trial.journal.head_key
        )
        active = next(row[1] for row in heads if row[0] == current["VersionId"])
        assert active["sequence"] == sequence and active["event_sha256"] == receipt["event_sha256"]
        entries = versions(trial.journal.witness_peer, receipt["entry"]["key"])
        assert len(entries) == 1 and entries[0][0] == receipt["entry"]["version_id"]
        assert entries[0][1]["event_sha256"] == receipt["event_sha256"]
    after = snapshot(trial, root)
    for name, rows in before["all_application_rows"].items():
        if name not in {"local_outbox", "local_journal_operations"}:
            assert after["all_application_rows"][name] == rows
    assert not trial.database.observe(
        "SELECT sequence FROM aep.local_outbox WHERE external_acknowledgment<>'verified'"
    )
    assert after["protected"] == before["protected"]


def test_lost_real_seal_commit_reply_is_observed_without_repeating_write(trial, child_returns):
    with CommitReplyProxy(trial.database, operation="journal_reserve") as proxy:
        proxy.transaction_markers = (b"INERT_UNARMED_TRANSACTION",)
        trial.authority["target"]["port"] = proxy.port
        root = provision(trial)
        before = snapshot(trial, root)
        proxy.transaction_markers = (b"UPDATE AEP.LOCAL_PLATFORMS SET MUTATION_SEAL=",)
        with pytest.raises(ValueError):
            invoke(trial, root, child_returns)
        assert proxy.committed.is_set() and proxy.dropped == proxy.matched_commits == 1
        after = snapshot(trial, root)
        result = invoke(trial, root, child_returns, observe=True)
        assert result["state"] == "sealed"
        seal_delta(before, after, result["seal"])
        assert snapshot(trial, root) == after and proxy.matched_commits == 1


def test_late_password_result_cannot_settle_after_concurrent_original_seal(
    trial, child_returns, authentication_returns, monkeypatch
):
    root = provision(trial)
    enrolled = prepare_native(trial, root)
    confirm_native(trial, root, enrolled)
    runtime_custody(trial, root)
    challenge = authenticate(
        trial, root, "challenge", "late-password-browser", child_returns=authentication_returns
    )
    actual, cut = RuntimeAuthenticationChildOwner.run, []

    def concurrent_seal(owner, payload, action, *args):
        if action == "password_finish":
            assert not cut
            # Declared second product workflow between the real factor result
            # and its actual SQL completion. No fixture-created state transition.
            result = invoke(trial, root, child_returns)
            assert result["state"] == "sealed"
            cut.append(snapshot(trial, root))
        return actual(owner, payload, action, *args)

    monkeypatch.setattr(RuntimeAuthenticationChildOwner, "run", concurrent_seal)
    with pytest.raises(ValueError):
        authenticate(
            trial,
            root,
            "password",
            challenge["challenge_id"],
            "late-password-browser",
            "operator",
            enrolled[2],
            trusted_ip="192.0.2.22",
            child_returns=authentication_returns,
        )
    assert len(cut) == 1 and snapshot(trial, root) == cut[0]
    assert trial.database.observe(
        "SELECT status FROM aep.local_attempts WHERE kind='password'"
    ) == [("pending",)]


def test_actual_seal_sql_wait_cancellation_reaps_before_return(trial, child_returns, monkeypatch):
    root = provision(trial)
    values, before = arguments(trial, root), snapshot(trial, root)
    start = child_returns.mark()
    actual = MigrationJournalChildOwner.run

    def blocked(owner, payload, action, *args):
        if action != "seal":
            return actual(owner, payload, action, *args)
        with trial.database.connect() as connection:
            lock_platform(connection, trial.journal.scope.key())
            return actual(owner, payload, action, *args)

    monkeypatch.setattr(MigrationJournalChildOwner, "run", blocked)

    async def run():
        holder = {}

        async def action():
            async with operation.original_mutation_seal(**values) as service:
                holder["owner"] = service._owner
                return await service.seal_source()

        task = asyncio.create_task(action())
        try:
            end = time.monotonic() + 240
            while True:
                assert not task.done() and time.monotonic() < end
                waiting = await asyncio.to_thread(
                    trial.database.observe,
                    "SELECT pid FROM pg_stat_activity WHERE application_name='aep-migration-journal' AND wait_event='advisory'",
                )
                if waiting and "owner" in holder:
                    break
                await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 20)
            assert_quiet(holder["owner"], values)
            child_returns(start, migration=True)
            assert not trial.database.observe(
                "SELECT pid FROM pg_stat_activity WHERE application_name='aep-migration-journal'"
            )
        finally:
            if not task.done():
                task.cancel()
                with suppress(BaseException):
                    await task
            if "owner" in holder:
                assert await holder["owner"].close()
            assert values["witness"].close()

    asyncio.run(run())
    assert snapshot(trial, root) == before
