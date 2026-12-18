"""Genuine original producers and runtime publication, with declared wire faults.

Run --assert=plain. Fixture handoff and negative mutations are declared separately
from publication; cleanup oracles run before fixture recovery and loop shutdown.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import secrets
import subprocess
import threading
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import pytest
from tests.fixtures.installation_database import CommitReplyProxy
from tests.fixtures.installation_journal import versions
from tests.fixtures.installation_target import protected
from tests.integration.test_original_local_authentication import prepared_runtime
from tests.integration.test_original_local_operators import arguments, assert_publication, manifest
from tests.integration.test_original_local_operators import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_original_local_operators import objects as objects
from tests.integration.test_original_local_operators import package_resources as package_resources
from tests.integration.test_original_local_operators import trial as trial
from tests.integration.test_original_local_operators import verifier as verifier

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import runtime_journal as operation
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.installation import lock_platform
from ai_support.local_operators.runtime_journal_io import RuntimeJournalChildOwner

pytestmark = pytest.mark.local_network


def prepared(trial):
    root, _, _ = prepared_runtime(trial)
    # Fixture custodian retirement after real enrollment. Publication needs no key.
    (root / "local-key-authority.json").unlink()
    ref = strict_json(trial.journal.profile)["spec"]["human_access"]["local_binding_key_ref"]
    trial.journal.target.secrets.pop(ref["secret_name"]).unlink()
    return root


def assert_quiet(owner, values):
    assert not owner.active and owner.stop.is_set() and not owner._workers
    assert owner.quiet() and not owner.sql._lock.locked() and owner._sql_close.done()
    assert not owner.lineage.active
    assert not owner.lineage.owners.sql._pending and not owner.lineage.owners.sql._lock.locked()
    assert owner.lineage.journal.owners.resolver._client.is_closed
    assert not values["witness"]._active and values["witness"]._git is None
    assert not values["witness"]._lock.locked()
    assert not values["witness"]._storage._children._unreaped
    retained = owner.lineage.owners
    assert retained.client.quiet and retained.resolver._closed
    assert not retained.storage._children._unreaped
    for task in (
        owner._sql_close,
        retained._sql_close,
        retained._storage_close,
        retained._witness_close,
    ):
        assert task.done() and not task.cancelled() and task.exception() is None
        assert task.result() is True


@pytest.fixture
def child_returns(monkeypatch, record_property):
    observed, actual = [], subprocess.Popen

    def launch(argv, *args, **kwargs):
        child = actual(argv, *args, **kwargs)
        if isinstance(argv, list) and any(
            name in argv
            for name in (
                "ai_support.local_operators.runtime_journal_child",
                "ai_support.local_operators.journal_storage",
            )
        ):
            directory = (
                Path(kwargs["cwd"])
                if "ai_support.local_operators.runtime_journal_child" in argv
                else None
            )
            observed.append((child.pid, directory, bool(kwargs.get("start_new_session"))))
        return child

    monkeypatch.setattr(subprocess, "Popen", launch)

    def check(start=0):
        recent = observed[start:]
        assert recent and any(path is not None for _, path, _ in recent)
        assert any(path is None for _, path, _ in recent)
        for pid, directory, group in observed:
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
            if group:
                with pytest.raises(ProcessLookupError):
                    os.killpg(pid, 0)
            if directory is not None:
                assert not directory.exists()
        record_property(
            "runtime_journal_return_boundary",
            json.dumps(
                {
                    "absent_pids": [pid for pid, _, _ in observed],
                    "absent_process_groups": [pid for pid, _, group in observed if group],
                    "absent_attempt_directories": [
                        str(path) for _, path, _ in observed if path is not None
                    ],
                    "before_fixture_cleanup": True,
                    "before_event_loop_shutdown": True,
                }
            ),
        )

    check.mark = lambda: len(observed)
    return check


def invoke(trial, root, child_returns):
    values = arguments(trial, root)

    async def run():
        owner = None
        try:
            try:
                async with operation.original_runtime_journal(**values) as publisher:
                    owner = publisher._owner
                    result = await publisher.publish_next()
                    with pytest.raises(LocalOperatorError):
                        await publisher.publish_next()
            finally:
                if owner is not None:
                    assert_quiet(owner, values)
                assert not values["witness"]._active
                child_returns()
            return result
        finally:
            if owner is not None:
                assert await owner.close()
            assert values["witness"].close()

    return asyncio.run(run())


def publication_puts(trial):
    journal = trial.journal
    return [
        (request.key, status)
        for request, status in journal.witness_peer.events
        if request.method == "PUT"
        and request.key in (journal.head_key, journal.binding.entry_key(journal.scope, 1))
    ]


def pending(trial):
    assert trial.database.observe(
        "SELECT operation_id,state FROM aep.local_journal_operations"
    ) == [("publish-1", "pending")]
    assert all(
        row[0] == "pending"
        for row in trial.database.observe("SELECT external_acknowledgment FROM aep.local_outbox")
    )


def test_actual_cli_publishes_without_installer_bootstrap_or_key(
    trial, child_returns, monkeypatch, capsys, record_property
):
    root = prepared(trial)
    record_property("runtime_journal_product_origin", str(Path(operation.__file__).resolve()))
    input_file, _ = manifest(trial, root)
    document = strict_json(input_file.read_bytes())
    document["format"] = "aep.original-local-journal-publication-inputs.v1"
    protected(input_file, canonical_json(document))
    actual, owners = operation.original_runtime_journal, []

    @asynccontextmanager
    async def observed(**values):
        try:
            async with actual(**values) as service:
                owners.append(service._owner)
                yield service
        finally:
            if owners:
                assert_quiet(owners[-1], values)
            child_returns()

    monkeypatch.setattr(operation, "original_runtime_journal", observed)
    assert main(["journal-publish", "--installation-inputs-file", str(input_file)]) == 0
    printed = capsys.readouterr()
    assert not printed.err
    result = json.loads(printed.out)
    assert result["state"] == "verified" and result["local_quiescent"]
    assert_publication(trial, result["receipt"])
    assert owners and not (root / "database-password").exists()
    assert not (root / "local-key-authority.json").exists()


@pytest.mark.parametrize("fault", ["runtime-password", "storage-material", "namespace"])
def test_freshness_refuses_custody_drift_between_committed_phases(
    trial, child_returns, monkeypatch, fault
):
    root = prepared(trial)
    journal = trial.journal
    before = list(publication_puts(trial))
    changed = []

    def drift():
        changed.append(True)
        if fault == "runtime-password":
            protected(root / "runtime-database-password", secrets.token_bytes(32))
        elif fault == "namespace":
            journal.target.objects["/api/v1/namespaces/" + journal.target.runtime.namespace][
                "metadata"
            ]["uid"] = "declared-namespace-drift"
        else:
            ref = journal.binding.values()["credential_secret_ref"]
            path = journal.target.secrets[ref["secret_name"]]
            secret = strict_json(path.read_bytes())
            credential = strict_json(base64.b64decode(secret["data"][ref["key"]]))
            credential["secret_access_key"] = secrets.token_urlsafe(32)
            secret["data"][ref["key"]] = base64.b64encode(canonical_json(credential)).decode()
            protected(path, canonical_json(secret))

    if fault == "runtime-password":
        actual = operation._JournalOwner.call

        async def after_reserve(owner, action, **data):
            result = await actual(owner, action, **data)
            if action == "reserve":
                drift()
            return result

        monkeypatch.setattr(operation._JournalOwner, "call", after_reserve)
    else:

        def after_entry(request, reply):
            if (
                request.method == "PUT"
                and request.key == journal.binding.entry_key(journal.scope, 1)
                and reply.status == 200
            ):
                drift()
            return None

        journal.witness_peer.after_response = after_entry
    try:
        # A changed original can also reject the enclosing context's final check.
        try:
            result = invoke(trial, root, child_returns)
            assert result.state == "unknown"
        except ValueError:
            pass
        assert changed == [True]
        pending(trial)
        writes = publication_puts(trial)[len(before) :]
        assert len(writes) == (0 if fault == "runtime-password" else 1)
        assert all(value[1]["sequence"] == 0 for value in journal.head_versions())
    finally:
        journal.witness_peer.after_response = None


@pytest.mark.parametrize("phase", ["reserve", "settle"])
def test_lost_actual_commit_reply_never_resends_or_advances_dependent_phase(
    trial, child_returns, phase
):
    with CommitReplyProxy(trial.database, operation="journal_" + phase) as proxy:
        trial.authority["target"]["port"] = proxy.port
        root = prepared(trial)
        before = list(publication_puts(trial))
        result = invoke(trial, root, child_returns)
        assert result.state == "unknown" and result.local_quiescent
        assert proxy.committed.is_set() and proxy.dropped == proxy.matched_commits == 1
        writes = publication_puts(trial)[len(before) :]
        if phase == "reserve":
            assert not writes
            pending(trial)
        else:
            assert len(writes) == 2
            assert trial.database.observe("SELECT state FROM aep.local_journal_operations") == [
                ("verified",)
            ]
            assert trial.database.observe(
                "SELECT external_acknowledgment FROM aep.local_outbox WHERE sequence=1"
            ) == [("verified",)]
            assert sorted(value[1]["sequence"] for value in trial.journal.head_versions()) == [0, 1]


def test_lost_actual_head_reply_keeps_reservation_and_never_settles(trial, child_returns):
    root = prepared(trial)
    journal, dropped = trial.journal, []
    before = list(publication_puts(trial))

    def lose(request, reply):
        if request.method == "PUT" and request.key == journal.head_key and reply.status == 200:
            dropped.append(True)
            return False
        return None

    journal.witness_peer.after_response = lose
    try:
        result = invoke(trial, root, child_returns)
    finally:
        journal.witness_peer.after_response = None
    assert dropped == [True] and result.state == "unknown"
    assert len(publication_puts(trial)[len(before) :]) == 2
    assert sorted(value[1]["sequence"] for value in journal.head_versions()) == [0, 1]
    pending(trial)


def test_actual_sql_lock_wait_cancellation_reaps_before_return(trial, child_returns, monkeypatch):
    root = prepared(trial)
    values, before = arguments(trial, root), trial.rows()
    actual = RuntimeJournalChildOwner.run

    def blocked(owner, payload, action, *args):
        assert action == "pin"
        with trial.database.connect() as connection:
            lock_platform(connection, trial.journal.scope.key())
            return actual(owner, payload, action, *args)

    monkeypatch.setattr(RuntimeJournalChildOwner, "run", blocked)

    async def run():
        holder = {}

        async def action():
            async with operation.original_runtime_journal(**values) as service:
                holder["owner"] = service._owner
                return await service.publish_next()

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
            child_returns()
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
    assert trial.rows() == before


def test_actual_sdk_write_cancellation_joins_worker_before_return(trial, child_returns):
    root = prepared(trial)
    journal, values = trial.journal, arguments(trial, root)
    entered, release = threading.Event(), threading.Event()
    before = list(publication_puts(trial))

    def hold(request, reply):
        if (
            request.method == "PUT"
            and request.key == journal.binding.entry_key(journal.scope, 1)
            and reply.status == 200
        ):
            entered.set()
            assert release.wait(10)
        return None

    journal.witness_peer.after_response = hold

    async def run():
        holder = {}

        async def action():
            async with operation.original_runtime_journal(**values) as service:
                holder["owner"] = service._owner
                return await service.publish_next()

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
            child_returns()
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
    pending(trial)
    assert len(publication_puts(trial)[len(before) :]) == 1
    assert len(versions(journal.witness_peer, journal.binding.entry_key(journal.scope, 1))) == 1
    assert all(value[1]["sequence"] == 0 for value in journal.head_versions())
