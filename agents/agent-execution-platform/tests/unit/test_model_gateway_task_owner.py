"""Real gateway task-owner controls; no SQL, TLS or executor facsimiles."""

import asyncio
import inspect
import threading
from contextlib import suppress

import pytest

from ai_support.model_gateway.app import _owned_call


def test_task_creation_rejection_closes_unstarted_thread_coroutine(monkeypatch):
    allocated = []
    effects = []
    rejection = RuntimeError("Task creation refused before allocation")

    def refuse(coroutine):
        assert inspect.iscoroutine(coroutine)
        assert coroutine.cr_code.co_name == "to_thread"
        assert inspect.getcoroutinestate(coroutine) == inspect.CORO_CREATED
        allocated.append(coroutine)
        raise rejection

    async def scenario():
        with monkeypatch.context() as patch:
            patch.setattr(asyncio, "create_task", refuse)
            with pytest.raises(RuntimeError) as caught:
                await _owned_call(lambda: effects.append("unexpected effect"))
        assert caught.value is rejection
        assert len(allocated) == 1 and not effects
        assert inspect.getcoroutinestate(allocated[0]) == inspect.CORO_CLOSED

    try:
        asyncio.run(scenario())
    finally:
        # The original failing control leaves this unstarted coroutine open.
        # Close it only after observing the failure, without changing that oracle.
        for coroutine in allocated:
            coroutine.close()


def test_task_owner_returns_real_thread_result_and_arguments():
    caller_thread = threading.get_ident()

    def work(first, second):
        return first + second, threading.get_ident()

    result, worker_thread = asyncio.run(_owned_call(work, 20, 22))
    assert result == 42 and worker_thread != caller_thread


def test_task_owner_preserves_worker_exception():
    error = ValueError("Owned worker failed")

    def work():
        raise error

    with pytest.raises(ValueError) as caught:
        asyncio.run(_owned_call(work))
    assert caught.value is error


@pytest.mark.parametrize("worker_fails", [False, True])
def test_repeated_cancellation_waits_for_actual_worker_cleanup(worker_fails):
    released, completed = threading.Event(), threading.Event()

    async def scenario():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()

        def work():
            loop.call_soon_threadsafe(started.set)
            try:
                if not released.wait(2):
                    raise TimeoutError("Fixture owner release deadline exceeded")
                if worker_fails:
                    raise ValueError("Owned worker failed during cleanup")
                return "completed"
            finally:
                completed.set()

        owner = asyncio.create_task(_owned_call(work))
        try:
            await asyncio.wait_for(started.wait(), 1)
            for _ in range(3):
                owner.cancel()
                await asyncio.sleep(0)
                assert not owner.done() and not completed.is_set()
            released.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(owner), 3)
            assert owner.cancelled() and completed.is_set()
        finally:
            released.set()
            if not owner.done():
                with suppress(asyncio.CancelledError):
                    await asyncio.wait_for(asyncio.shield(owner), 3)

    asyncio.run(scenario())
