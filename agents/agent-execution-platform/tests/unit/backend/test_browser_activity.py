"""Idle deadlines cannot renew identity or treat authority observations as activity."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from starlette.requests import Request

from ai_support.session_activity import (
    IdleSessionError,
    browser_activity,
    issue_activity,
    read_activity,
    record_activity,
)

NOW = datetime(2026, 12, 6, tzinfo=UTC)


def database(deadline, *, now=NOW):
    db = Mock()
    db.execute.side_effect = lambda query, _params=(): SimpleNamespace(
        fetchone=lambda: (
            (now,)
            if query == "SELECT clock_timestamp()"
            else None
            if deadline is None
            else (deadline,)
        )
    )
    return db


@pytest.mark.parametrize("remaining", [60, 1800, 3600])
def test_original_issue_caps_idle_by_identity_lease(remaining):
    db = Mock()
    expiry = NOW + timedelta(seconds=remaining)
    issue_activity(db, "tenant", "session", NOW, expiry)
    assert db.execute.call_args.args[1] == (
        "tenant",
        "session",
        NOW + timedelta(seconds=min(1800, remaining)),
    )


@pytest.mark.parametrize("remaining", [60, 3600])
def test_renewal_never_extends_absolute_expiry(remaining):
    db = database(NOW + timedelta(seconds=30))
    current = SimpleNamespace(
        tenant_id="tenant", session_id="session", expires_at=NOW + timedelta(seconds=remaining)
    )
    record_activity(db, current)
    assert "FOR UPDATE" in db.execute.call_args_list[0].args[0]
    assert db.execute.call_args.args[1] == (
        NOW + timedelta(seconds=min(1800, remaining)),
        "tenant",
        "session",
    )


@pytest.mark.parametrize(
    "deadline,outcome",
    [
        (None, "unavailable"),
        ("invalid", "unavailable"),
        (NOW, "expired"),
        (NOW - timedelta(microseconds=1), "expired"),
        (NOW + timedelta(hours=2), "unavailable"),
    ],
)
def test_missing_expired_or_out_of_bounds_activity_is_not_refreshed(deadline, outcome):
    db = database(deadline)
    with pytest.raises(IdleSessionError) as rejected:
        record_activity(
            db,
            SimpleNamespace(
                tenant_id="tenant", session_id="session", expires_at=NOW + timedelta(hours=1)
            ),
        )
    assert rejected.value.outcome == outcome
    assert all(not call.args[0].startswith("UPDATE") for call in db.execute.call_args_list)


def test_authority_observation_has_no_write_or_exclusive_lock():
    db = database(NOW + timedelta(minutes=1))
    read_activity(db, "tenant", "session", NOW + timedelta(hours=1))
    queries = [call.args[0] for call in db.execute.call_args_list]
    assert all(query.startswith("SELECT") and "FOR UPDATE" not in query for query in queries)


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
def test_one_request_is_at_most_one_browser_activity(method):
    request = Request({"type": "http", "method": method, "headers": []})
    assert browser_activity(request)
    request.scope["aep.activity_recorded"] = True
    assert not browser_activity(request)


@pytest.mark.parametrize(
    "method,accept",
    [
        ("OPTIONS", ""),
        ("HEAD", ""),
        ("GET", "text/event-stream"),
        ("GET", "application/json, Text/Event-Stream;q=0.5"),
    ],
)
def test_passive_or_streaming_requests_are_not_activity(method, accept):
    request = Request({"type": "http", "method": method, "headers": [(b"accept", accept.encode())]})
    assert not browser_activity(request)
