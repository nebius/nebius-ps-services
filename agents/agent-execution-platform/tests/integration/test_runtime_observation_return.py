"""Actual quiescence at product return, before fixture or event-loop cleanup."""

import asyncio
import json
import os
import pickle
import subprocess
from pathlib import Path

import pytest
from tests.integration.test_runtime_observation import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_runtime_observation import initialize, snapshot
from tests.integration.test_runtime_observation import objects as objects
from tests.integration.test_runtime_observation import package_resources as package_resources
from tests.integration.test_runtime_observation import trial as trial
from tests.integration.test_runtime_observation import verifier as verifier

from ai_support.deployment_control import runtime_observation as owner

pytestmark = pytest.mark.local_network


def test_product_returns_only_after_owned_cleanup(trial, monkeypatch, record_property):
    root = trial.provision()
    initialize(trial, root)
    before = snapshot(trial, root)
    arguments = trial.arguments(root)
    processes, directories, sessions = [], set(), []
    actual_popen, actual_session = subprocess.Popen, owner._RuntimeOriginal

    def spawned(*args, **kwargs):
        child = actual_popen(*args, **kwargs)
        processes.append((child.pid, kwargs.get("start_new_session") is True))
        directory = Path(kwargs.get("cwd") or ".").resolve()
        if directory.name.startswith((".installation-git-", "runtime-database-")):
            directories.add(directory)
        return child

    def session(*args, **kwargs):
        value = actual_session(*args, **kwargs)
        sessions.append(value)
        return value

    monkeypatch.setattr(subprocess, "Popen", spawned)
    monkeypatch.setattr(owner, "_RuntimeOriginal", session)
    record_property("runtime_observer_product_origin", str(Path(owner.__file__).resolve()))

    async def execute():
        try:
            async with asyncio.timeout(450):
                result = await owner.observe_original_runtime(**arguments)
                observed_processes = tuple(processes)
                observed_directories = frozenset(directories)
                assert result.state == "observed"
                assert observed_processes and any(group for _, group in observed_processes)
                assert any(
                    path.name.startswith(".installation-git-") for path in observed_directories
                )
                assert any(
                    path.name.startswith("runtime-database-") for path in observed_directories
                )
                # Signal-zero and filesystem/lock/task-state reads do not reap,
                # wait, close or perform any part of the product's cleanup.
                for pid, group in observed_processes:
                    with pytest.raises(ProcessLookupError):
                        os.kill(pid, 0)
                    if group:
                        with pytest.raises(ProcessLookupError):
                            os.killpg(pid, 0)
                assert all(not path.exists() for path in observed_directories)
                assert len(sessions) == 1
                assert sessions[0].active is False
                with pytest.raises(TypeError):
                    pickle.dumps(sessions[0])
                with pytest.raises(ValueError):
                    sessions[0].before_effect()
                owners = sessions[0].owners
                witness = arguments["witness"]
                assert not witness._active and witness._git is None
                assert not witness._lock.locked()
                assert not owners.sql._lock.locked() and not owners.sql._pending
                assert not witness._storage._children._unreaped
                assert not owners.storage._children._unreaped
                for task in (owners._sql_close, owners._storage_close, owners._witness_close):
                    assert task.done() and not task.cancelled() and task.exception() is None
                    assert task.result() is True
                assert owners.resolver._closed and owners.resolver._client.is_closed
                task = owners.client.task
                assert task.done() and not task.cancelled() and task.exception() is None
                assert snapshot(trial, root) == before
                record_property(
                    "observer_return_boundary",
                    json.dumps(
                        {
                            "absent_pids": [pid for pid, _ in observed_processes],
                            "absent_groups": [pid for pid, group in observed_processes if group],
                            "absent_attempt_directories": sorted(map(str, observed_directories)),
                            "before_fixture_cleanup": True,
                            "before_event_loop_shutdown": True,
                        }
                    ),
                )
        finally:
            # Recovery/teardown follows the oracle and never converts its failure
            # into proof of cleanup at product return.
            for value in sessions:
                assert await value.owners.close()
            assert arguments["witness"].close()

    asyncio.run(execute())


def test_cancelled_runtime_lock_wait_is_joined_before_return(trial, monkeypatch, record_property):
    from time import monotonic

    root = trial.provision()
    initialize(trial, root)
    before = snapshot(trial, root)
    arguments = trial.arguments(root)
    processes, directories = [], []
    actual_popen = subprocess.Popen

    def spawned(*args, **kwargs):
        child = actual_popen(*args, **kwargs)
        argv = args[0] if args else kwargs.get("args", ())
        if "ai_support.deployment_control.runtime_database_child" in argv:
            processes.append(child.pid)
            directories.append(Path(kwargs["cwd"]))
        return child

    monkeypatch.setattr(subprocess, "Popen", spawned)
    query = (
        "SELECT pid,usename,wait_event FROM pg_stat_activity "
        "WHERE application_name='aep-runtime-original'"
    )

    async def cancel_blocked():
        task = asyncio.create_task(owner.observe_original_runtime(**arguments))
        try:
            end = monotonic() + 90
            while True:
                rows = await asyncio.to_thread(trial.database.observe, query)
                if rows and all(row[2] == "advisory" for row in rows):
                    break
                assert not task.done() and monotonic() < end
                await asyncio.sleep(0.02)
            assert len(rows) == 1 and rows[0][1] == trial.binding["runtime_role"]
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            # Observe before releasing the blocking fixture transaction or closing
            # witnesses/event loop. These checks do not reap or perform cleanup.
            assert processes and directories
            for pid in processes:
                with pytest.raises(ProcessLookupError):
                    os.kill(pid, 0)
            assert all(not path.exists() for path in directories)
            end = monotonic() + 5
            while await asyncio.to_thread(trial.database.observe, query):
                assert monotonic() < end
                await asyncio.sleep(0.02)
            assert not arguments["witness"]._active
            assert not arguments["witness"]._lock.locked()
            record_property("runtime_cancel_before_fixture_cleanup", True)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            assert arguments["witness"].close()

    # Declared contention fixture, established before the runtime trial.
    with trial.database.connect() as blocker:
        blocker.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration', 0))"
        )
        asyncio.run(cancel_blocked())
    assert snapshot(trial, root) == before
