"""Bounded internal document reads keep the established transfer cleanup owner."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.cloud_workspaces.upload_runtime import WorkspaceUploads


def reader(*, size=4, media="text/markdown", content=b"text", failure=None):
    events = []
    row = {"expected_bytes": size, "record": {"admitted_request": {"media_type": media}}}
    attempt = {"deadline": datetime.now(UTC) + timedelta(seconds=30)}

    def check(*_):
        events.append("authority")
        if failure == "revoked" and events.count("authority") == 2:
            raise HTTPException(403)
        return row

    def read(offset, length):
        assert (offset, length) == (0, size)
        events.append("spool-read")
        if failure == "read":
            raise OSError("owned spool unreadable")
        return content

    async def recover(*_, **kwargs):
        assert kwargs == {"download": True}
        events.append("verified-transfer")
        if failure == "unverified":
            return None
        if failure == "deadline":
            attempt["deadline"] = datetime.now(UTC) - timedelta(seconds=1)
        return SimpleNamespace(read=read), object(), row, attempt, "worker", True

    async def release(scope, current, claim, worker, spool, quiescent):
        assert scope == ("t", "p", "w") and current is row and claim is attempt
        assert worker == "worker" and quiescent is True
        events.append("released")

    owner = SimpleNamespace(check_download=check, recover=recover, release=release)
    return events, lambda: asyncio.run(
        WorkspaceUploads.read_specification_document(owner, object(), ("t", "p", "w"), "file")
    )


def test_internal_read_uses_verified_owner_rechecks_authority_and_releases():
    events, invoke = reader()
    assert invoke() == b"text"
    assert events == ["authority", "verified-transfer", "spool-read", "authority", "released"]


@pytest.mark.parametrize(
    "kwargs,status", [({"size": 1048577}, 413), ({"media": "text/plain"}, 422)]
)
def test_profile_refusal_performs_no_transfer(kwargs, status):
    events, invoke = reader(**kwargs)
    with pytest.raises(HTTPException) as error:
        invoke()
    assert error.value.status_code == status and events == ["authority"]


@pytest.mark.parametrize(
    "kind,status", [("revoked", 403), ("deadline", 410), ("unverified", 503), ("short", 503)]
)
def test_failure_preserves_denial_and_exact_owned_cleanup(kind, status):
    events, invoke = reader(failure=kind, content=b"a" if kind == "short" else b"text")
    with pytest.raises(HTTPException) as error:
        invoke()
    assert error.value.status_code == status
    assert events.count("released") == (0 if kind == "unverified" else 1)


def test_spool_read_exception_still_releases():
    events, invoke = reader(failure="read")
    with pytest.raises(OSError):
        invoke()
    assert events[-1] == "released" and events.count("released") == 1
