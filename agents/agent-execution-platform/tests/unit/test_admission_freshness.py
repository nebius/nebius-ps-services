"""Freshness after the receipt lock covers replay, conflict, expiry and new work."""

import hashlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ai_support.contracts import canonical_json
from ai_support.domain import Domain


def attempt(kind, *, stale=False):
    body = {"expected_revision": 1}
    request_digest = hashlib.sha256(
        canonical_json({"operation": "start", "target": "/test", "body": body})
    ).hexdigest()
    expires = datetime.now(UTC) + timedelta(hours=-1 if kind == "expired" else 1)
    row = (
        None
        if kind == "new"
        else (
            "changed" if kind == "conflict" else request_digest,
            200,
            {"test_id": "original"},
            "/test",
            expires,
        )
    )
    events = []

    def execute(statement, parameters):
        if "pg_advisory" in statement:
            events.append("lock-returned")
            return None
        events.append("receipt-read" if statement.startswith("SELECT") else "receipt-write")
        return SimpleNamespace(fetchone=lambda: row)

    def validate():
        assert events == ["lock-returned"]
        events.append("freshness")
        if stale:
            raise HTTPException(403)

    def produce(_digest):
        events.append("produce")
        return 200, {"test_id": "new"}, "/test"

    return events, lambda: Domain.admitted(
        None,
        SimpleNamespace(execute=execute),
        {"tenant_id": "tenant", "principal_id": "person"},
        "original-key",
        "start",
        "/test",
        body,
        produce,
        validate_after_lock=validate,
    )


@pytest.mark.parametrize("kind", ["new", "replay", "conflict", "expired"])
def test_expired_after_lock_rejects_before_every_receipt_outcome(kind):
    events, invoke = attempt(kind, stale=True)
    with pytest.raises(HTTPException) as error:
        invoke()
    assert error.value.status_code == 403
    assert events == ["lock-returned", "freshness"]


@pytest.mark.parametrize(
    "kind,status", [("new", 200), ("replay", 200), ("conflict", 409), ("expired", 410)]
)
def test_fresh_lock_callback_preserves_original_receipt_semantics(kind, status):
    events, invoke = attempt(kind)
    if status == 200:
        assert invoke()[0] == status
    else:
        with pytest.raises(HTTPException) as error:
            invoke()
        assert error.value.status_code == status
        if status == 410:
            assert error.value.headers == {"Location": "/test"}
    assert events[:3] == ["lock-returned", "freshness", "receipt-read"]
    assert ("produce" in events) == (kind == "new")
    assert ("receipt-write" in events) == (kind == "new")


def test_existing_callers_need_no_callback_and_keep_exact_request_digest():
    statements = []
    connection = SimpleNamespace(
        execute=lambda sql, args: (
            statements.append((sql, args)) or SimpleNamespace(fetchone=lambda: None)
        )
    )
    body = {"literal": [1, False, None]}
    captured = []
    result = Domain.admitted(
        None,
        connection,
        {"tenant_id": "tenant", "principal_id": "person"},
        "original-key",
        "operation",
        "/target",
        body,
        lambda value: captured.append(value) or (201, {"saved": True}, "/target"),
    )
    assert result[:3] == (201, {"saved": True}, "/target")
    expected = hashlib.sha256(
        canonical_json({"operation": "operation", "target": "/target", "body": body})
    ).hexdigest()
    assert captured == [expected] and statements[-1][1][5] == expected
