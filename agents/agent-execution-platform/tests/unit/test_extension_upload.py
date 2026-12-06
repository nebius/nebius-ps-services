"""Closed configuration and transport boundaries for inert ZIP intake."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from ai_support.extensions.upload_custody import deadline_end, validate_intent, validate_version
from ai_support.extensions.upload_runtime import configure, headers
from ai_support.extensions.upload_types import MAX_BYTES, UploadIntent


def request(values, query=b""):
    return Request(
        {
            "type": "http",
            "headers": [(key.encode(), value.encode()) for key, value in values],
            "query_string": query,
        }
    )


@pytest.mark.parametrize(
    "values,status",
    [
        ([], 415),
        ([("content-type", "application/json")], 415),
        ([("content-type", "application/zip"), ("content-type", "application/zip")], 415),
        ([("content-type", "application/zip"), ("content-encoding", "gzip")], 415),
        ([("content-type", "application/zip"), ("content-length", "0")], 422),
        ([("content-type", "application/zip"), ("content-length", str(MAX_BYTES + 1))], 413),
        ([("content-type", "application/zip"), ("content-length", "-1")], 400),
        (
            [("content-type", "application/zip"), ("content-length", "1"), ("content-length", "1")],
            400,
        ),
    ],
)
def test_closed_headers(values, status):
    with pytest.raises(HTTPException) as caught:
        headers(request(values))
    assert caught.value.status_code == status


def test_streaming_length_optional_and_queries_refused():
    assert headers(request([("content-type", "application/zip")])) is None
    assert headers(request([("content-type", "application/zip"), ("content-length", "17")])) == 17
    with pytest.raises(HTTPException):
        headers(request([("content-type", "application/zip")], b"ignored=1"))


@pytest.mark.parametrize(
    "value", [{}, {"profile": "inert-zip-v1"}, True, [], {"profile": "legacy"}]
)
def test_partial_configuration_fails(value):
    with pytest.raises(ValueError):
        configure(value, None, "https://example.invalid")
    assert configure(None, None, "https://example.invalid") is None


@pytest.mark.parametrize(
    "change",
    [
        {"size_bytes": 0},
        {"size_bytes": True},
        {"size_bytes": MAX_BYTES + 1},
        {"sha256": "A" * 64},
        {"artifact_id": "../escape"},
        {"scope_digest": "wrong"},
    ],
)
def test_intent_boundaries(change):
    fields = {
        "artifact_id": "a" * 32,
        "sha256": "b" * 64,
        "scope_digest": "c" * 64,
        "size_bytes": 1,
    }
    with pytest.raises(ValueError):
        validate_intent(UploadIntent(**(fields | change)))
    validate_intent(UploadIntent(**fields))


@pytest.mark.parametrize("version", [None, "", "null", "a\nb", "x" * 1025])
def test_unusable_versions_refused(version):
    with pytest.raises(ValueError):
        validate_version(version)


@pytest.mark.parametrize("delta", [-1, 601])
def test_expired_or_unbounded_sdk_deadline_refused(delta):
    with pytest.raises(ValueError):
        deadline_end(datetime.now(UTC) + timedelta(seconds=delta))


@pytest.mark.parametrize("phase", ["admit", "seal"])
def test_direct_cancellation_joins_worker_before_claim_or_spool_release(monkeypatch, phase):
    import asyncio
    import threading
    from types import SimpleNamespace

    import ai_support.extensions.upload_runtime as runtime

    entered, finish, exited = threading.Event(), threading.Event(), threading.Event()
    seen = {"released": False, "unsafe_cleanup": False, "spool": None}

    def gated(function):
        entered.set()
        try:
            if not finish.wait(5):
                raise AssertionError("Owned test worker was not released")
            return function()
        finally:
            exited.set()

    class Store:
        def authorize(self, *_args):
            pass

        def collect_claim(self, *_args):
            return None

        def admit(self, *_args):
            claim = {"deadline": datetime.now(UTC) + timedelta(seconds=10), "row": {}}
            return gated(lambda: claim) if phase == "admit" else claim

        def spooled(self, *_args):
            pass

        def release(self, *_args, cleaned, quiescent):
            assert cleaned and quiescent
            seen["released"] = True

    original = runtime.Spool

    class Spool(original):
        def __init__(self, maximum):
            super().__init__(maximum)
            seen["spool"] = self

        def seal(self, sha256, size):
            return gated(lambda: super(Spool, self).seal(sha256, size))

        def cleanup(self):
            if entered.is_set() and not exited.is_set():
                seen["unsafe_cleanup"] = True
            return super().cleanup()

    monkeypatch.setattr(runtime, "Spool", Spool)
    upload = runtime.ExtensionUploads(None, "https://example.invalid", {}, SimpleNamespace())
    upload.store = Store()

    async def run():
        async def receive():
            return {"type": "http.request", "body": b"inert", "more_body": False}

        req = Request(
            {
                "type": "http",
                "headers": [(b"content-type", b"application/zip")],
                "query_string": b"",
            },
            receive,
        )
        task = asyncio.create_task(upload.upload(req, ("tenant", "project")))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            task.cancel()
            await asyncio.sleep(0.05)
            early_release = seen["released"]
        finally:
            finish.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert await asyncio.to_thread(exited.wait, 3)
        assert not early_release
        assert seen["released"]
        assert not seen["unsafe_cleanup"]
        if seen["spool"] is not None:
            assert not seen["spool"].directory.exists()

    asyncio.run(run())


def test_anyio_cancellation_shields_join_without_repeated_delivery():
    import asyncio
    import threading

    import anyio

    from ai_support.extensions.upload_calls import Calls

    entered, finish = threading.Event(), threading.Event()

    class Counting(Calls):
        cancellations = 0

        def __setattr__(self, name, value):
            if name == "cancelled" and value is True:
                self.cancellations += 1
            super().__setattr__(name, value)

    def work():
        entered.set()
        assert finish.wait(5)
        return "owned-result"

    async def run():
        calls = Counting()
        with pytest.raises(asyncio.CancelledError), anyio.CancelScope() as scope:

            async def cancel():
                assert await asyncio.to_thread(entered.wait, 3)
                scope.cancel()
                await asyncio.sleep(0.05)
                finish.set()

            controller = asyncio.create_task(cancel())
            try:
                assert await calls.run(work) == "owned-result"
                calls.check()
            finally:
                finish.set()
                with anyio.CancelScope(shield=True):
                    await controller
        assert calls.cancelled
        assert calls.cancellations == 1

    asyncio.run(run())
