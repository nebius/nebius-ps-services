"""Actual quiescence at product return, before fixture or event-loop cleanup."""

import asyncio
import json
import os
import subprocess
from pathlib import Path

import pytest
from tests.integration.test_installation_observation import (
    current_package_resources as current_package_resources,
)
from tests.integration.test_installation_observation import initialize, snapshot
from tests.integration.test_installation_observation import objects as objects
from tests.integration.test_installation_observation import package_resources as package_resources
from tests.integration.test_installation_observation import trial as trial
from tests.integration.test_installation_observation import verifier as verifier

from ai_support.deployment_control import installation_observation as owner

pytestmark = pytest.mark.local_network


def test_product_returns_only_after_owned_cleanup(trial, monkeypatch, record_property):
    root = trial.provision()
    initialize(trial, root)
    before = snapshot(trial, root)
    arguments = trial.arguments(root)
    processes, directories, sessions = [], set(), []
    actual_popen, actual_session = subprocess.Popen, owner._Observation

    def spawned(*args, **kwargs):
        child = actual_popen(*args, **kwargs)
        processes.append((child.pid, kwargs.get("start_new_session") is True))
        directory = Path(kwargs.get("cwd") or ".").resolve()
        if directory.name.startswith((".installation-git-", "database-")):
            directories.add(directory)
        return child

    def session(*args, **kwargs):
        value = actual_session(*args, **kwargs)
        sessions.append(value)
        return value

    monkeypatch.setattr(subprocess, "Popen", spawned)
    monkeypatch.setattr(owner, "_Observation", session)
    record_property("installation_observer_product_origin", str(Path(owner.__file__).resolve()))

    async def execute():
        try:
            async with asyncio.timeout(450):
                result = await owner.observe_original_installation(**arguments)
                observed_processes = tuple(processes)
                observed_directories = frozenset(directories)
                assert result.state == "observed"
                assert observed_processes and any(group for _, group in observed_processes)
                assert any(
                    path.name.startswith(".installation-git-") for path in observed_directories
                )
                assert any(path.name.startswith("database-") for path in observed_directories)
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
