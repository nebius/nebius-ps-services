"""Snapshot and continuation checks with real local envelope encryption."""

import base64
import secrets
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from ai_support.contracts import canonical_json
from ai_support.security import seal
from ai_support.task_context.observation_cursor import ObservationReader
from ai_support.task_context.records import WorkingStateError, WorkingStateScope

NOW = datetime(2026, 1, 1, 12, 0, 0, 123456, tzinfo=UTC)
END = NOW + timedelta(minutes=2)
SCOPE = WorkingStateScope("tenant", "project", "run", "task", "principal", 4, "recovery")


@pytest.fixture
def key():
    return secrets.token_bytes(32)


@pytest.fixture
def reader():
    return ObservationReader(SCOPE, 7, "a" * 64, END)


def scan(reader, key, request=None, *, high=10, now=NOW):
    raw = canonical_json(request) if type(request) is dict else request
    return reader.open_page(
        b"{}" if raw is None else raw, secret=key, now=now, committed_high_water=high
    )


def test_empty_snapshot_does_not_create_a_cursor(reader, key):
    page = scan(reader, key, high=0)
    assert (page.limit, page.after, page.high_water) == (20, 0, 0)
    assert page.next_cursor(0, secret=key, now=NOW) is None


def test_fixed_snapshot_and_expiry_survive_publication_and_different_limits(reader, key):
    page = scan(reader, key, {"limit": 1})
    assert page.limit == 1
    token = page.next_cursor(1, secret=key, now=NOW)
    assert token and len(token) <= 2048 and "=" not in token
    assert token != page.next_cursor(1, secret=key, now=NOW)
    assert b"principal" not in base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    assert "principal" not in repr(page)
    later = replace(reader, expires_at=END + timedelta(minutes=5))
    continued = scan(
        later, key, {"cursor": token, "limit": 50}, high=16, now=END - timedelta(seconds=1)
    )
    assert (continued.limit, continued.after, continued.high_water) == (50, 1, 10)
    assert continued.expires_at == END
    assert continued.next_cursor(10, secret=key, now=END - timedelta(microseconds=1)) is None
    with pytest.raises(WorkingStateError):
        continued.next_cursor(2, secret=key, now=END)
    with pytest.raises(WorkingStateError):
        scan(later, key, {"cursor": token}, now=END)
    assert scan(reader, key, high=16).high_water == 16


def test_earlier_authority_ceiling_narrows_every_successor(reader, key):
    token = scan(reader, key).next_cursor(3, secret=key, now=NOW)
    end = NOW + timedelta(seconds=12)
    page = scan(replace(reader, expires_at=end), key, {"cursor": token})
    assert page.expires_at == end
    next_token = page.next_cursor(8, secret=key, now=NOW)
    with pytest.raises(WorkingStateError):
        scan(reader, key, {"cursor": next_token}, now=end)


@pytest.mark.parametrize(
    "field,value",
    [
        ("tenant_id", "other"),
        ("application_project_id", "other"),
        ("run_id", "other"),
        ("task_id", "other"),
        ("principal_id", "other"),
        ("execution_epoch", 5),
        ("recovery_generation", "later"),
    ],
)
def test_cross_scope_cursor_rejected(reader, key, field, value):
    cursor = scan(reader, key).next_cursor(2, secret=key, now=NOW)
    other = replace(reader, scope=replace(SCOPE, **{field: value}))
    with pytest.raises(WorkingStateError):
        scan(other, key, {"cursor": cursor})


@pytest.mark.parametrize("updates", [{"authorization_revision": 8}, {"filter_digest": "b" * 64}])
def test_change_of_reader_authority_or_filters_never_restarts(reader, key, updates):
    token = scan(reader, key).next_cursor(2, secret=key, now=NOW)
    with pytest.raises(WorkingStateError):
        scan(replace(reader, **updates), key, {"cursor": token})


@pytest.mark.parametrize(
    "raw",
    [
        b'{"limit":1.0}',
        b'{"limit":2,"limit":2}',
        b"[]",
        b"{",
        {"cursor": ""},
        {"cursor": None},
        {"cursor": "a" * 2049},
        {"cursor": "invalid"},
        {"limit": 0},
        {"limit": 51},
        {"limit": True},
        {"limit": "20"},
        {"after": 1},
        {"authorization_revision": 1},
        {"tenant_id": "tenant"},
        {"high_water": 1},
    ],
)
def test_model_controls_only_cursor_and_exact_limit(reader, key, raw):
    with pytest.raises(WorkingStateError):
        scan(reader, key, raw)


def test_original_time_and_watermark_cannot_move_backwards(reader, key):
    token = scan(reader, key).next_cursor(2, secret=key, now=NOW)
    with pytest.raises(WorkingStateError):
        scan(reader, key, {"cursor": token}, high=9)
    with pytest.raises(WorkingStateError):
        scan(reader, key, {"cursor": token}, now=NOW - timedelta(microseconds=1))
    with pytest.raises(WorkingStateError):
        scan(reader, key, now=END)


@pytest.mark.parametrize("value", [0, 1, 2, 11, True, 3.0])
def test_last_scanned_position_must_advance_inside_snapshot(reader, key, value):
    token = scan(reader, key).next_cursor(2, secret=key, now=NOW)
    page = scan(reader, key, {"cursor": token})
    with pytest.raises(WorkingStateError):
        page.next_cursor(value, secret=key, now=NOW)


def test_cursor_length_does_not_disclose_sequence_digits(reader, key):
    small = scan(reader, key, high=2)
    large = scan(reader, key, high=2**53 - 1)
    assert len(small.next_cursor(1, secret=key, now=NOW)) == len(
        large.next_cursor(2**53 - 2, secret=key, now=NOW)
    )


def test_bad_key_purpose_encoding_or_ciphertext_is_not_a_first_page(reader, key):
    token = scan(reader, key).next_cursor(3, secret=key, now=NOW)
    wrong = seal(key, "case-conversation-v1", {}).rstrip("=")
    for invalid in [
        wrong,
        token + "=",
        token[:-1],
        token[:10] + ("a" if token[10] != "a" else "b") + token[11:],
    ]:
        with pytest.raises(WorkingStateError) as exc:
            scan(reader, key, {"cursor": invalid})
        assert invalid not in str(exc.value)
    with pytest.raises(WorkingStateError):
        scan(reader, secrets.token_bytes(32), {"cursor": token})
    with pytest.raises(WorkingStateError):
        scan(reader, b"short")


@pytest.mark.parametrize("bad", [True, 1.0, -1, 2**53])
def test_no_lossy_native_high_water_or_revision(reader, key, bad):
    with pytest.raises(WorkingStateError):
        scan(reader, key, high=bad)
    with pytest.raises(WorkingStateError):
        scan(replace(reader, authorization_revision=bad), key)
