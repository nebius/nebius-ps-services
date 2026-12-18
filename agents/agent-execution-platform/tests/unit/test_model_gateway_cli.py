"""CLI and signal ownership checks; real installed/provider trials are separate."""

import asyncio
import builtins
import os
import signal
import threading
from types import MappingProxyType, SimpleNamespace

import pytest

from ai_support.model_gateway import catalog_runtime, catalog_startup, cli


@pytest.mark.parametrize("args", [["--help"], ["-h"], ["catalog", "--help"], ["catalog", "-h"]])
def test_help_reads_no_configuration_or_environment(monkeypatch, capsys, args):
    def denied(*_args, **_kwargs):
        pytest.fail("Help must not open configuration or enter the runtime")

    monkeypatch.setattr(builtins, "open", denied)
    monkeypatch.setattr(os, "open", denied)
    monkeypatch.setattr(cli, "run", denied)
    monkeypatch.setenv("AEP_CATALOG_CONFIG", "/never/read/this.json")
    assert cli.main(args) == 0
    captured = capsys.readouterr()
    assert "catalog --config" in captured.out and not captured.err
    assert "/never/read" not in captured.out


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["run"],
        ["catalog"],
        ["--config", "/private"],
        ["catalog", "--config"],
        ["catalog", "--config", "/private", "extra"],
        ["catalog", "--config=/private"],
        ["catalog", "--config", "/private", "--help"],
    ],
)
def test_unsupported_command_has_fixed_diagnostic(monkeypatch, capsys, args):
    def denied(*_args, **_kwargs):
        pytest.fail("An invalid command must not enter runtime")

    monkeypatch.setattr(cli, "run", denied)
    assert cli.main(args) == 2
    assert capsys.readouterr() == ("", "Catalog gateway command rejected.\n")


def test_relative_configuration_is_refused_without_echo(capsys):
    assert cli.main(["catalog", "--config", "private-input-name.json"]) == 1
    assert capsys.readouterr() == ("", "Catalog gateway unavailable.\n")


@pytest.fixture
def process_owner(monkeypatch):
    """A real owned loop, with a declared worker and controllable signal callbacks."""
    original = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    prior = {sig: (lambda *_: None) for sig in original}
    for sig, handler in prior.items():
        signal.signal(sig, handler)
    loop = asyncio.new_event_loop()
    callbacks, events = {}, []
    add, remove = loop.add_signal_handler, loop.remove_signal_handler

    def register(sig, callback, *args):
        callbacks[sig] = (callback, args)
        events.append(("register", sig))
        return add(sig, callback, *args)

    def invoke(coroutine):
        with asyncio.Runner(loop_factory=lambda: loop) as runner:
            return runner.run(coroutine)

    def load(_path):
        assert set(callbacks) == set(prior)
        events.append("load")
        return catalog_runtime.CatalogRuntime(MappingProxyType({}), 0.05)

    monkeypatch.setattr(loop, "add_signal_handler", register)
    monkeypatch.setattr(cli.asyncio, "run", invoke)
    monkeypatch.setattr(catalog_runtime, "load_catalog_runtime", load)
    owner = SimpleNamespace(
        loop=loop, callbacks=callbacks, events=events, prior=prior, add=add, remove=remove
    )
    try:
        yield owner
    finally:
        if not loop.is_closed():
            loop.close()
        for sig, handler in original.items():
            signal.signal(sig, handler)


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_signal_callback_stops_intake_and_joins_worker(process_owner, monkeypatch, capsys, signum):
    owner = process_owner

    async def worker(*, stop_event, poll_interval_seconds):
        assert poll_interval_seconds == 0.05 and not stop_event.is_set()
        owner.events.append("worker")
        callback, args = owner.callbacks[signum]
        owner.loop.call_soon(callback, *args)
        await asyncio.wait_for(stop_event.wait(), timeout=1)
        callback(*args)
        await asyncio.sleep(0)
        owner.events.append("joined")

    monkeypatch.setattr(catalog_startup, "run_catalog_gateway", worker)
    assert cli.main(["catalog", "--config", "/fixture/config.json"]) == 0
    assert owner.events == [
        ("register", signal.SIGINT),
        ("register", signal.SIGTERM),
        "load",
        "worker",
        "joined",
    ]
    assert owner.loop.is_closed()
    assert {sig: signal.getsignal(sig) for sig in owner.prior} == owner.prior
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("phase", ["load", "worker", "partial-handler", "remove-handler"])
def test_failed_runtime_restores_handlers_after_loop_cleanup(
    process_owner, monkeypatch, capsys, phase
):
    owner = process_owner

    async def worker(**_kwargs):
        owner.events.append("worker")
        if phase == "worker":
            raise RuntimeError("protected-value-must-not-be-printed")

    monkeypatch.setattr(catalog_startup, "run_catalog_gateway", worker)
    if phase == "load":

        def load(_path):
            raise ValueError("protected-value-must-not-be-printed")

        monkeypatch.setattr(catalog_runtime, "load_catalog_runtime", load)
    elif phase == "partial-handler":

        def register(sig, callback, *args):
            if sig == signal.SIGTERM:
                raise NotImplementedError("protected-value-must-not-be-printed")
            return owner.add(sig, callback, *args)

        monkeypatch.setattr(owner.loop, "add_signal_handler", register)
    elif phase == "remove-handler":
        failed = False

        def remove(sig):
            nonlocal failed
            if not failed:
                failed = True
                raise RuntimeError("protected-value-must-not-be-printed")
            return owner.remove(sig)

        monkeypatch.setattr(owner.loop, "remove_signal_handler", remove)
    assert cli.main(["catalog", "--config", "/fixture/config.json"]) == 1
    assert owner.loop.is_closed()
    assert {sig: signal.getsignal(sig) for sig in owner.prior} == owner.prior
    if phase in {"load", "partial-handler"}:
        assert "worker" not in owner.events
    assert capsys.readouterr() == ("", "Catalog gateway unavailable.\n")


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_signal_during_gated_loading_prevents_boot(process_owner, monkeypatch, capsys, signum):
    owner = process_owner
    entered, release = threading.Event(), threading.Event()
    observed = []

    def load(_path):
        entered.set()
        assert release.wait(2), "Declared loader gate was not released"
        return catalog_runtime.CatalogRuntime(MappingProxyType({}), 0.05)

    def interrupt():
        if entered.wait(2):
            os.kill(os.getpid(), signum)
        release.set()

    async def worker(*, stop_event, **_kwargs):
        observed.append(stop_event.is_set())

    monkeypatch.setattr(catalog_runtime, "load_catalog_runtime", load)
    monkeypatch.setattr(catalog_startup, "run_catalog_gateway", worker)
    sender = threading.Thread(target=interrupt)
    sender.start()
    try:
        assert cli.main(["catalog", "--config", "/fixture/config.json"]) == 0
    finally:
        release.set()
        sender.join(timeout=3)
        assert not sender.is_alive()
    assert observed == [True], "A received stop signal must fence the boot boundary"
    assert {sig: signal.getsignal(sig) for sig in owner.prior} == owner.prior
    assert capsys.readouterr() == ("", "")


def test_unrestorable_prior_handler_refuses_before_loading(process_owner, monkeypatch, capsys):
    owner = process_owner
    original = signal.getsignal
    monkeypatch.setattr(
        signal, "getsignal", lambda sig: None if sig == signal.SIGTERM else original(sig)
    )

    async def worker(**_kwargs):
        owner.events.append("worker")

    monkeypatch.setattr(catalog_startup, "run_catalog_gateway", worker)
    assert cli.main(["catalog", "--config", "/fixture/config.json"]) == 1
    assert "load" not in owner.events and "worker" not in owner.events
    assert capsys.readouterr() == ("", "Catalog gateway unavailable.\n")


def test_cancelled_startup_joins_owned_loader_before_return(process_owner, monkeypatch):
    owner = process_owner
    entered = asyncio.Event()
    release, finished = threading.Event(), threading.Event()

    def load(_path):
        owner.loop.call_soon_threadsafe(entered.set)
        try:
            assert release.wait(2), "Declared loader gate was not released"
            return catalog_runtime.CatalogRuntime(MappingProxyType({}), 0.05)
        finally:
            finished.set()

    async def worker(**_kwargs):
        pytest.fail("A cancelled startup must not enter the worker")

    async def scenario():
        task = asyncio.create_task(cli.run("/fixture/config.json"))
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            task.cancel()
            await asyncio.sleep(0)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done() and not finished.is_set()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=3)
        assert finished.is_set()

    monkeypatch.setattr(catalog_runtime, "load_catalog_runtime", load)
    monkeypatch.setattr(catalog_startup, "run_catalog_gateway", worker)
    asyncio.run(scenario())
