"""Private spool sealing and cleanup; no custody or scanner qualification."""

import asyncio
import hashlib
import os
import stat
import time
from datetime import UTC, datetime, timedelta

import pytest

from ai_support.cloud_workspaces.upload_runtime import DownloadResponse, configure
from ai_support.cloud_workspaces.upload_spool import Spool


def test_sealed_spool_is_readonly_exact_and_has_no_offset_side_effects():
    content = b"Synthetic private input\n"
    spool = Spool(len(content))
    try:
        spool.write(content[:4])
        spool.write(content[4:])
        value = spool.seal(hashlib.sha256(content).hexdigest(), len(content))
        assert stat.S_IMODE(spool.directory.stat().st_mode) == 0o700
        assert stat.S_IMODE(os.fstat(value.fd).st_mode) == 0o400
        assert os.pread(value.fd, len(content), 0) == content
        assert os.lseek(value.fd, 0, os.SEEK_CUR) == 0
        with pytest.raises(OSError):
            os.write(value.fd, b"x")
        with pytest.raises(ValueError):
            spool.write(b"x")
    finally:
        assert spool.cleanup()


@pytest.mark.parametrize("kind", ["large", "short", "digest", "symlink"])
def test_bad_spool_cannot_be_sealed(kind, tmp_path):
    spool = Spool(4)
    try:
        if kind == "large":
            with pytest.raises(ValueError):
                spool.write(b"12345")
        else:
            spool.write(b"1234")
            if kind == "symlink":
                target = spool.directory / "old"
                spool.path.rename(target)
                spool.path.symlink_to(target)
                with pytest.raises((ValueError, OSError)):
                    spool.seal(hashlib.sha256(b"1234").hexdigest(), 4)
                spool.path.unlink()
                target.rename(spool.path)
            else:
                with pytest.raises(ValueError):
                    spool.seal(
                        "a" * 64 if kind == "digest" else hashlib.sha256(b"1234").hexdigest(),
                        3 if kind == "short" else 4,
                    )
    finally:
        assert spool.cleanup()


def test_all_absent_configuration_keeps_metadata_independent():
    assert configure(None, None, None, None, None, None) is None


def test_failed_file_creation_removes_owned_empty_directory(monkeypatch, tmp_path):
    import ai_support.cloud_workspaces.upload_spool as module

    directory = tmp_path / "owned-spool"
    directory.mkdir(mode=0o700)
    monkeypatch.setattr(module.tempfile, "mkdtemp", lambda **_kwargs: str(directory))

    def unavailable(*_args, **_kwargs):
        raise OSError("synthetic local file creation failure")

    monkeypatch.setattr(module.os, "open", unavailable)
    with pytest.raises(OSError):
        Spool(4)
    assert not directory.exists()


@pytest.mark.parametrize(
    "values",
    [
        ("private-text-v1", None, None, None),
        (None, {}, {}, 10),
        ("other", {}, {}, 10),
        ("private-text-v1", {}, {}, 0),
        ("private-text-v1", {}, {}, True),
        ("private-text-v1", {}, {}, 1.0),
    ],
)
def test_partial_or_invalid_configuration_is_rejected_before_adapter_construction(values):
    with pytest.raises(ValueError, match="Invalid private workspace"):
        configure(*values, None, None)


@pytest.mark.parametrize("failure", ["headers", "backpressure"])
@pytest.mark.parametrize("specification", ["2.3", "2.4"])
def test_response_owner_cleans_unstarted_or_stalled_download_spool(failure, specification):
    from starlette.requests import ClientDisconnect

    spool = Spool(4)
    spool.write(b"safe")
    spool.seal(hashlib.sha256(b"safe").hexdigest(), 4)
    observed = {"started": False, "closed": False, "cleanups": 0}

    async def content():
        observed["started"] = True
        try:
            yield spool.read(0)
        finally:
            observed["closed"] = True

    async def cleanup():
        observed["cleanups"] += 1
        assert spool.cleanup()

    async def send(message):
        if message["type"] == "http.response.start" and failure == "headers":
            raise OSError("Synthetic disconnected response header send")
        if message["type"] == "http.response.body":
            await asyncio.Event().wait()  # A client that never drains its socket.

    async def receive():
        await asyncio.Event().wait()

    async def exercise():
        response = DownloadResponse(
            content(), deadline=datetime.now(UTC) + timedelta(milliseconds=40), cleanup=cleanup
        )
        if failure == "headers":
            with pytest.raises((ClientDisconnect, OSError, ExceptionGroup)):
                await response(
                    {"type": "http", "asgi": {"spec_version": specification}}, receive, send
                )
        else:
            await response({"type": "http", "asgi": {"spec_version": specification}}, receive, send)

    started = time.monotonic()
    asyncio.run(exercise())
    assert time.monotonic() - started < 1
    assert observed["cleanups"] == 1 and not spool.path.exists()
    assert observed["started"] is (failure == "backpressure")
    assert observed["closed"] is (failure == "backpressure")
