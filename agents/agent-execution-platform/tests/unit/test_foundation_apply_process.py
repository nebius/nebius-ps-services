"""Retained subprocess state controls using no native children or services."""

import asyncio
from types import SimpleNamespace

import pytest

from ai_support.deployment_control import foundation_process as owner
from ai_support.deployment_control.foundation_inputs import _Authority


@pytest.fixture
def harness(tmp_path, monkeypatch):
    state = SimpleNamespace(
        alive=False,
        running=False,
        failure=False,
        commands=[],
        signals=[],
        clock=0.0,
        output=b"metadata",
    )

    class Child:
        pid = 12345
        returncode = 0

        def poll(self):
            return None if state.running else self.returncode

        def wait(self):
            assert not state.alive
            return self.returncode

    def spawn(argv, **kwargs):
        state.commands.append((argv, kwargs))
        if state.failure:
            raise OSError("modeled exec failure")
        kwargs["stdout"].write(state.output)
        kwargs["stdout"].flush()
        return Child()

    def signal(group, sig):
        assert group == Child.pid
        if not state.alive:
            raise ProcessLookupError
        if sig:
            state.signals.append(sig)
            state.alive = state.running = False

    real_sleep = asyncio.sleep

    async def sleep(seconds):
        state.clock += seconds
        await real_sleep(0)

    monkeypatch.setattr(owner.subprocess, "Popen", spawn)
    monkeypatch.setattr(owner.os, "killpg", signal)
    monkeypatch.setattr(owner, "monotonic", lambda: state.clock)
    monkeypatch.setattr(owner.asyncio, "sleep", sleep)
    monkeypatch.setattr(_Authority, "check", lambda self: None)
    state.process = owner._Helm(tmp_path, object.__new__(_Authority))
    return state


def test_environment_is_closed_and_commands_are_exactly_once(harness, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "https://example.invalid")
    monkeypatch.setenv("HELM_PLUGINS", "/unrelated/plugins")

    async def run():
        for operation in ("show-installed", "show-archive", "template", "install"):
            assert await harness.process.run(operation, (operation,), deadline=10) == (
                0,
                b"metadata",
            )
        with pytest.raises(owner.FoundationProcessError):
            await harness.process.run("install", ("install",), deadline=10)

    asyncio.run(run())
    assert len(harness.commands) == 4
    assert harness.process.started and harness.process.quiet
    for _, options in harness.commands:
        assert options["start_new_session"] is True
        assert "HTTPS_PROXY" not in options["env"]
        assert options["env"]["HELM_PLUGINS"].endswith("/no-plugins")
        assert options["env"]["KUBECONFIG"].endswith("/no-cluster")
    assert harness.process._output is None


def test_direct_child_exit_with_active_group_never_satisfies_quiescence(harness):
    harness.alive = True
    with pytest.raises(owner.FoundationProcessError, match="child_group_active"):
        asyncio.run(harness.process.run("show-installed", ("show", "chart"), deadline=10))
    assert harness.signals == [owner.signal.SIGTERM]
    assert harness.process.quiet and harness.process._output is None


def test_timeout_stops_exact_owned_group_and_preserves_custody(harness):
    harness.alive = harness.running = True
    with pytest.raises(owner.FoundationProcessError, match="process_limit"):
        asyncio.run(harness.process.run("show-installed", ("show", "chart"), deadline=0.05))
    assert harness.signals == [owner.signal.SIGTERM]
    assert harness.process.quiet


def test_cancellation_waits_for_group_cleanup(harness):
    harness.alive = harness.running = True

    async def run():
        task = asyncio.create_task(
            harness.process.run("show-installed", ("show", "chart"), deadline=10)
        )
        while not harness.commands:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert harness.process.quiet and harness.signals == [owner.signal.SIGTERM]


def test_output_bound_is_not_an_unbounded_communicate(harness):
    harness.output = b"x" * 100
    with pytest.raises(owner.FoundationProcessError, match="process_limit"):
        asyncio.run(harness.process.run("show-installed", ("show", "chart"), deadline=10, limit=10))
    assert harness.process._output is None


def test_definite_spawn_failure_retains_distinct_no_child_fact(harness):
    harness.failure = True
    harness.process.commands = ["show-installed", "show-archive", "template"]
    with pytest.raises(OSError):
        asyncio.run(harness.process.run("install", ("install",), deadline=10))
    assert harness.process.spawn_failed and not harness.process.started
    assert harness.process.child is None and harness.process._output is None


def test_output_file_setup_cannot_extend_dispatch_deadline(harness, monkeypatch):
    original = owner.tempfile.TemporaryFile

    def delayed_output(**kwargs):
        result = original(**kwargs)
        harness.clock = 11
        return result

    monkeypatch.setattr(owner.tempfile, "TemporaryFile", delayed_output)
    with pytest.raises(owner.FoundationProcessError):
        asyncio.run(harness.process.run("show-installed", ("show", "chart"), deadline=10))
    assert harness.commands == []
    assert harness.process._output is None
