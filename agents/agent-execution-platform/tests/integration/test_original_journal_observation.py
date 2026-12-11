"""Genuine published originals followed by observation, with declared fault trials.

Run --assert=plain: full state and protected bytes remain in memory only. Product
publication precedes the observation checkpoint; faults never settle or resend.
Return oracles run before fallback cleanup, fixture teardown or loop shutdown.
"""

from __future__ import annotations

import asyncio
import base64
import json
import secrets
import threading
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import pytest
from tests.fixtures.installation_target import protected
from tests.integration.test_original_local_operators import arguments, assert_publication, manifest
from tests.integration.test_original_runtime_journal import assert_quiet, invoke, pending, prepared
from tests.integration.test_original_runtime_journal import child_returns as child_returns
from tests.integration.test_original_runtime_journal import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_original_runtime_journal import objects as objects
from tests.integration.test_original_runtime_journal import package_resources as package_resources
from tests.integration.test_original_runtime_journal import trial as trial
from tests.integration.test_original_runtime_journal import verifier as verifier
from tests.integration.test_runtime_observation import snapshot as original_snapshot

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import runtime_journal as operation
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.installation import lock_platform
from ai_support.local_operators.runtime_journal_io import RuntimeJournalChildOwner

pytestmark = pytest.mark.local_network


def snapshot(trial, root):
    """Independent SELECTs and exact-version reads; no criterion-relevant writes."""
    result = original_snapshot(trial, root)
    with trial.database.observation_session() as read:
        tables = read("SELECT tablename FROM pg_tables WHERE schemaname='aep' ORDER BY tablename")
        result["all_application_rows"] = {
            name: read(
                'SELECT row_to_json(t)::text FROM aep."'
                + name.replace('"', '""')
                + '" t ORDER BY row_to_json(t)::text'
            )
            for (name,) in tables
        }
    peer = trial.journal.witness_peer
    page = peer.observer.list_object_versions(Bucket=peer.binding.bucket)
    assert not page.get("IsTruncated")
    result["object_versions"] = sorted(
        (row["Key"], row["VersionId"], row["IsLatest"], row["ETag"], row["Size"])
        for row in page.get("Versions", [])
    )
    result["delete_markers"] = sorted(
        (row["Key"], row["VersionId"], row["IsLatest"]) for row in page.get("DeleteMarkers", [])
    )
    return result


def published(trial, child_returns):
    root = prepared(trial)
    result = invoke(trial, root, child_returns)
    assert result.state == "verified" and result.local_quiescent
    receipt = strict_json(result.receipt)
    assert_publication(trial, receipt)
    assert not (root / "database-password").exists()
    assert not (root / "local-key-authority.json").exists()
    return root, receipt


def observe(trial, root, child_returns, action, *args):
    values, start = arguments(trial, root), child_returns.mark()

    async def run():
        owner = None
        try:
            try:
                async with operation.original_journal_observation(**values) as service:
                    owner = service._owner
                    result = await getattr(service, action)(*args)
                    with pytest.raises(LocalOperatorError):
                        await getattr(service, action)(*args)
            finally:
                if owner is not None:
                    assert_quiet(owner, values)
                child_returns(start)
            return result
        finally:
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    return asyncio.run(run())


def test_actual_cli_reads_and_reconciles_without_persistent_effects(
    trial, child_returns, monkeypatch, capsys, record_property
):
    root, receipt = published(trial, child_returns)
    record_property("journal_observer_product_origin", str(Path(operation.__file__).resolve()))
    actual, owners = operation.original_journal_observation, []

    @asynccontextmanager
    async def observed(**values):
        start = child_returns.mark()
        try:
            async with actual(**values) as service:
                owners.append(service._owner)
                yield service
        finally:
            assert owners
            assert_quiet(owners[-1], values)
            child_returns(start)

    monkeypatch.setattr(operation, "original_journal_observation", observed)
    before = snapshot(trial, root)
    for action, command in (
        ("journal-read", {"object_version": receipt["entry"], "sequence": 1}),
        ("journal-reconcile", {"operation_id": "publish-1"}),
    ):
        input_file, directory = manifest(trial, root)
        document = strict_json(input_file.read_bytes())
        document["format"] = "aep.original-local-journal-observation-inputs.v1"
        protected(input_file, canonical_json(document))
        command_file = directory / "command.json"
        protected(command_file, canonical_json(command))
        assert (
            main(
                [
                    action,
                    "--installation-inputs-file",
                    str(input_file),
                    "--command-file",
                    str(command_file),
                ]
            )
            == 0
        )
        printed = capsys.readouterr()
        assert not printed.err
        result = json.loads(printed.out)
        if action == "journal-read":
            assert result["sequence"] == 1 and result["event_sha256"] == receipt["event_sha256"]
        else:
            assert result["state"] == "verified" and result["local_quiescent"]
            assert result["receipt"] == receipt and result["operation_id"] == "publish-1"
        assert snapshot(trial, root) == before
    assert len(owners) == 2


def test_pending_lost_head_reply_is_observed_without_settlement_or_resend(trial, child_returns):
    root = prepared(trial)
    journal, dropped = trial.journal, []

    def lose(request, reply):
        if request.method == "PUT" and request.key == journal.head_key and reply.status == 200:
            dropped.append(True)
            return False
        return None

    journal.witness_peer.after_response = lose
    try:
        publication = invoke(trial, root, child_returns)
    finally:
        journal.witness_peer.after_response = None
    assert dropped == [True] and publication.state == "unknown"
    pending(trial)
    # This is the known product-supported checkpoint, after publisher quiescence.
    before = snapshot(trial, root)
    result = observe(trial, root, child_returns, "reconcile_publication", "publish-1")
    assert result.state == "verified" and result.local_quiescent
    assert result.operation_id == "publish-1"
    receipt = strict_json(result.receipt)
    assert receipt["sequence"] == 1
    pending(trial)
    assert snapshot(trial, root) == before


@pytest.mark.parametrize("fault", ["namespace", "storage-material"])
def test_post_get_custody_drift_withholds_verified_entry(trial, child_returns, fault):
    root, receipt = published(trial, child_returns)
    journal, changed = trial.journal, []
    before = snapshot(trial, root)

    def drift(request, reply):
        if (
            not changed
            and request.method == "GET"
            and reply.status == 200
            and request.key == receipt["entry"]["key"]
            and request.version_id == receipt["entry"]["version_id"]
        ):
            changed.append(True)
            if fault == "namespace":
                journal.target.objects["/api/v1/namespaces/" + journal.target.runtime.namespace][
                    "metadata"
                ]["uid"] = "declared-observer-namespace-drift"
            else:
                ref = journal.binding.values()["credential_secret_ref"]
                path = journal.target.secrets[ref["secret_name"]]
                secret = strict_json(path.read_bytes())
                credential = strict_json(base64.b64decode(secret["data"][ref["key"]]))
                credential["secret_access_key"] = secrets.token_urlsafe(32)
                secret["data"][ref["key"]] = base64.b64encode(canonical_json(credential)).decode()
                protected(path, canonical_json(secret))
        return None

    journal.witness_peer.after_response = drift
    try:
        with pytest.raises(ValueError):
            observe(trial, root, child_returns, "read_verified_entry", receipt["entry"], 1)
    finally:
        journal.witness_peer.after_response = None
    assert changed == [True]
    # The declared namespace/credential fixture mutation is outside this snapshot;
    # SQL, versioned objects, original files, Git, PUTs and POSTs must be unchanged.
    assert snapshot(trial, root) == before


def test_actual_observation_sql_wait_cancellation_reaps_before_return(
    trial, child_returns, monkeypatch
):
    root, _ = published(trial, child_returns)
    values, start = arguments(trial, root), child_returns.mark()
    before, actual = snapshot(trial, root), RuntimeJournalChildOwner.run

    def blocked(owner, payload, action, *args):
        assert action == "observe"
        with trial.database.connect() as connection:
            lock_platform(connection, trial.journal.scope.key())
            return actual(owner, payload, action, *args)

    monkeypatch.setattr(RuntimeJournalChildOwner, "run", blocked)

    async def run():
        holder = {}

        async def action():
            async with operation.original_journal_observation(**values) as service:
                holder["owner"] = service._owner
                return await service.reconcile_publication("publish-1")

        task = asyncio.create_task(action())
        try:
            end = time.monotonic() + 240
            while True:
                assert not task.done() and time.monotonic() < end
                waiting = await asyncio.to_thread(
                    trial.database.observe,
                    "SELECT pid FROM pg_stat_activity WHERE application_name='aep-runtime-journal' AND wait_event='advisory'",
                )
                if waiting and "owner" in holder:
                    break
                await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 20)
            assert_quiet(holder["owner"], values)
            child_returns(start)
            assert not trial.database.observe(
                "SELECT pid FROM pg_stat_activity WHERE application_name='aep-runtime-journal'"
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


def test_actual_sdk_get_cancellation_joins_worker_before_return(trial, child_returns):
    root, receipt = published(trial, child_returns)
    journal, values = trial.journal, arguments(trial, root)
    start, before = child_returns.mark(), snapshot(trial, root)
    entered, release = threading.Event(), threading.Event()

    def hold(request, reply):
        if (
            request.method == "GET"
            and reply.status == 200
            and request.key == receipt["entry"]["key"]
            and request.version_id == receipt["entry"]["version_id"]
        ):
            entered.set()
            assert release.wait(10)
        return None

    journal.witness_peer.after_response = hold

    async def run():
        holder = {}

        async def action():
            async with operation.original_journal_observation(**values) as service:
                holder["owner"] = service._owner
                return await service.read_verified_entry(receipt["entry"], 1)

        task = asyncio.create_task(action())
        try:
            end = time.monotonic() + 240
            while not entered.is_set():
                assert not task.done() and time.monotonic() < end
                await asyncio.sleep(0.025)
            owner = holder["owner"]
            task.cancel()
            await asyncio.sleep(0.1)
            assert not task.done() and owner._workers and owner.stop.is_set()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 20)
            assert_quiet(owner, values)
            child_returns(start)
        finally:
            release.set()
            if not task.done():
                task.cancel()
                with suppress(BaseException):
                    await task
            if "owner" in holder:
                assert await holder["owner"].close()
            assert values["witness"].close()

    try:
        asyncio.run(run())
    finally:
        release.set()
        journal.witness_peer.after_response = None
    assert snapshot(trial, root) == before
