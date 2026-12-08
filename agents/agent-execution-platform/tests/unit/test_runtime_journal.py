"""Constructor, dispatch and actual thread lifetime refusal models."""

import asyncio
import threading
from time import monotonic
from types import SimpleNamespace

import pytest

from ai_support.deployment_control.runtime_journal import _JournalOwner
from ai_support.local_operators.__main__ import main
from ai_support.local_operators.inputs import LocalOperatorError
from ai_support.local_operators.journal import LocalJournal
from ai_support.local_operators.runtime_journal import LocalJournalPublisher


def test_facade_requires_exact_live_original_owner():
    for value in (None, object(), SimpleNamespace(local=lambda: None)):
        with pytest.raises(LocalOperatorError):
            LocalJournalPublisher(value)
    with pytest.raises(TypeError):
        LocalJournal(None, None, None, None, None, pool=object())
    assert not hasattr(LocalJournal, "publish_next")


@pytest.mark.parametrize(
    "flag",
    [
        "database",
        "binding",
        "profile",
        "recovery-generation",
        "command",
        "journal-binding",
        "journal-installation",
    ],
)
def test_publish_cli_rejects_removed_raw_inputs_before_any_loading(flag, monkeypatch):
    from ai_support.local_operators import original_inputs

    def forbidden(*_):
        raise AssertionError("Parser accepted a removed credential flag")

    monkeypatch.setattr(original_inputs, "load_journal_publication_inputs", forbidden)
    with pytest.raises(SystemExit) as error:
        main(
            [
                "journal-publish",
                "--installation-inputs-file",
                "/unused",
                "--" + flag + "-file",
                "/unused",
            ]
        )
    assert error.value.code == 2


def test_actual_thread_is_joined_before_cancellation_returns():
    owner = _JournalOwner.__new__(_JournalOwner)
    owner._workers = set()
    owner.cancel, owner.stop = threading.Event(), threading.Event()
    owner.end = monotonic() + 5
    owner.local = lambda: None
    entered, release, completed = threading.Event(), threading.Event(), threading.Event()

    def effect():
        entered.set()
        assert release.wait(4)
        completed.set()

    async def run():
        task = asyncio.create_task(owner.threaded(effect))
        try:
            while not entered.is_set():
                await asyncio.sleep(0.01)
            task.cancel()
            await asyncio.sleep(0.05)
            assert not task.done() and owner._workers and owner.stop.is_set()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert completed.is_set() and not owner._workers
        finally:
            release.set()
            if not task.done():
                with pytest.raises(asyncio.CancelledError):
                    await task

    asyncio.run(run())


def test_completed_sql_cleanup_preserves_simultaneous_cancellation(monkeypatch):
    owner = _JournalOwner.__new__(_JournalOwner)
    owner.active, owner.stop = True, threading.Event()
    owner._workers, owner._sql_close = set(), None
    owner.sql = SimpleNamespace(close=lambda: True)
    actual_wait = asyncio.wait_for

    async def completion_cancel(awaitable, timeout):
        await actual_wait(awaitable, timeout)
        asyncio.current_task().cancel()
        await asyncio.sleep(0)

    monkeypatch.setattr(asyncio, "wait_for", completion_cancel)

    async def run():
        with pytest.raises(asyncio.CancelledError):
            await owner.close()
        assert owner._sql_close.done() and owner._sql_close.result() is True
        assert not owner.active and owner.stop.is_set()

    asyncio.run(run())
