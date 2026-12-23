"""Freshness after the receipt lock covers replay, conflict, expiry and new work."""

import hashlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from psycopg import errors

from ai_support.contracts import canonical_json
from ai_support.domain import Domain


def attempt(kind, *, stale=False, failure=None):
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
        if failure and failure[0] == events[-1]:
            raise failure[1]
        if events[-1] == "receipt-write":
            assert statement.endswith(" RETURNING response")
            return SimpleNamespace(fetchone=lambda: (parameters[7].obj,))
        return SimpleNamespace(fetchone=lambda: row)

    def validate():
        assert events == ["lock-returned"]
        events.append("freshness")
        if stale:
            raise HTTPException(403)

    def produce(_digest):
        events.append("produce")
        if failure and failure[0] == "produce":
            raise failure[1]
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
    stored = {"saved": True}
    connection = SimpleNamespace(
        execute=lambda sql, args: (
            statements.append((sql, args))
            or SimpleNamespace(
                fetchone=lambda: (stored,) if sql.endswith(" RETURNING response") else None
            )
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
    assert result[1] is stored
    expected = hashlib.sha256(
        canonical_json({"operation": "operation", "target": "/target", "body": body})
    ).hexdigest()
    assert captured == [expected] and statements[-1][1][5] == expected


def test_missing_insert_result_aborts_admission():
    connection = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: None))
    with pytest.raises(HTTPException) as exc:
        Domain.admitted(
            None,
            connection,
            {"tenant_id": "tenant", "principal_id": "person"},
            "key",
            "start",
            "/test",
            {},
            lambda _: (201, {"saved": True}, "/target"),
        )
    assert exc.value.status_code == 503


def test_receipt_permission_refusal_returns_unavailable_without_success():
    events, invoke = attempt("new", failure=("receipt-write", errors.InsufficientPrivilege()))
    with pytest.raises(HTTPException) as exc:
        invoke()
    assert exc.value.status_code == 503
    assert events == ["lock-returned", "freshness", "receipt-read", "produce", "receipt-write"]


@pytest.mark.parametrize(
    "stage,exception",
    [
        ("produce", errors.InsufficientPrivilege),
        ("receipt-write", errors.CheckViolation),
        ("receipt-write", errors.UniqueViolation),
        ("receipt-write", errors.RaiseException),
    ],
)
def test_unrelated_database_failures_keep_their_original_type(stage, exception):
    _, invoke = attempt("new", failure=(stage, exception()))
    with pytest.raises(exception):
        invoke()


def test_receipt_body_preserves_values_and_arrays_across_database_object_reordering():
    import json

    from ai_support.api import admitted_response

    deadline = datetime(2026, 12, 16, 12, tzinfo=UTC)
    first = {
        "title": "São Paulo",
        "rows": [{"revision": 2**60 + 1, "active": True}, {"reason": None}],
        "cost": 0,
    }
    replay = {
        "cost": 0,
        "rows": [{"active": True, "revision": 2**60 + 1}, {"reason": None}],
        "title": "São Paulo",
    }
    initial = admitted_response((202, first, "/test/status", deadline))
    repeated = admitted_response((202, replay, "/test/status", deadline))
    assert initial.status_code == repeated.status_code == 202
    assert initial.body == repeated.body
    assert json.loads(bytes(initial.body)) == first
    assert initial.headers == repeated.headers
    assert initial.headers["content-type"] == "application/json"
    assert initial.headers["idempotency-key-expires-at"] == deadline.isoformat()
    assert initial.headers["location"] == "/test/status"
    assert initial.headers["retry-after"] == "2"
    assert list(first) == ["title", "rows", "cost"]


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_receipt_rendering_refuses_non_finite_numbers(value):
    from ai_support.api import admitted_response

    with pytest.raises(ValueError):
        admitted_response((201, {"value": value}, "/test", datetime.now(UTC)))
