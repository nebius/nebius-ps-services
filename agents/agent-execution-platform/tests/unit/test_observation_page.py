"""Owner-materialized synthetic views. The test counter is not a model tokenizer."""

import secrets
from dataclasses import replace
from datetime import timedelta

import pytest
from tests.unit.test_observation_cursor import END, NOW, SCOPE, scan

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.task_context.observation_cursor import ObservationReader
from ai_support.task_context.observation_page import ScannedObservation, render_page
from ai_support.task_context.records import WorkingStateError

EVIDENCE = {
    "issuer_id": "issuer",
    "domain": "knowledge",
    "tenant_id": "tenant",
    "object_id": "object",
    "revision_id": "current",
    "content_digest": "f" * 64,
    "authorization_dependency_id": "acl",
    "authorization_epoch": 1,
    "recorded_from_seq": 1,
    "recovery_generation": "recovery",
    "application_project_id": "project",
}


def row(position, **updates):
    value = {
        "observation_id": f"observed-{position}",
        "producer_receipt_id": f"receipt-{position}",
        "tool_name": "read_status",
        "observed_at": NOW.isoformat(),
        "outcome": "completed",
        "summary": "synthetic",
        "truncated": False,
        "evidence": [],
        "trust": "untrusted_observation",
    }
    raw = canonical_json({**value, **updates})
    return ScannedObservation(position, len(raw), raw)


@pytest.fixture
def owner():
    return ObservationReader(SCOPE, 6, "a" * 64, END), secrets.token_bytes(32)


def render(owner, rows, *, limit=20, head=None, stop=None, measure=len, clock=lambda: NOW):
    reader, key = owner
    if head is None:
        head = rows[-1].through if rows else 0
    window = scan(reader, key, {"limit": limit}, high=head)
    raw = render_page(
        window,
        tuple(rows),
        reader=reader,
        secret=key,
        stopped_by=stop,
        clock=clock,
        measure=measure,
    )
    page = strict_json(raw)
    ContractRegistry().validate("TaskObservationPage", page)
    assert page["output_bytes"] == len(raw) <= 16384
    assert page["output_tokens"] == measure(raw) <= 2000
    return page


def test_empty_snapshot_is_complete_but_a_filtered_short_page_continues(owner):
    page = render(owner, [])
    assert page["coverage"] == "complete" and page["reason"] == "end_of_snapshot"
    assert page["items"] == [] and page["next_cursor"] is None
    hidden = render(owner, [ScannedObservation(3, 100, None)], head=5, stop="scan_limit")
    assert hidden["items"] == []
    assert hidden["coverage"] == "partial" and hidden["reason"] == "scan_limit"
    assert scan(*owner, {"cursor": hidden["next_cursor"]}, high=9).after == 3
    assert set(hidden) == {
        "items",
        "coverage",
        "reason",
        "next_cursor",
        "output_bytes",
        "output_tokens",
    }


def test_hidden_rows_advance_without_reordering_or_losing_next_item(owner):
    rows = [row(1), ScannedObservation(2, 47, None), row(3, evidence=[EVIDENCE]), row(4)]
    page = render(owner, rows, limit=1)
    assert page["items"] == [strict_json(rows[0].view)]
    assert page["reason"] == "page_limit"
    reader, key = owner
    window = scan(reader, key, {"cursor": page["next_cursor"]}, high=11)
    assert (window.after, window.high_water) == (2, 4)
    raw = render_page(
        window,
        tuple(rows[2:]),
        reader=reader,
        secret=key,
        stopped_by=None,
        clock=lambda: NOW,
        measure=len,
    )
    end = strict_json(raw)
    assert end["items"] == [strict_json(item.view) for item in rows[2:]]
    assert end["next_cursor"] is None and end["coverage"] == "complete"


def test_token_limit_measures_full_envelope_and_preserves_hidden_boundary(owner):
    rows = [row(1), ScannedObservation(8, 900, None), row(9, summary="z" * 1800)]
    page = render(owner, rows)
    assert page["reason"] == "output_limit" and len(page["items"]) == 1
    assert scan(*owner, {"cursor": page["next_cursor"]}).after == 8


def test_exact_byte_cap_includes_rendered_cursor_and_multibyte_text(owner):
    rows = [row(i, summary="é" * 1900) for i in range(1, 6)]
    page = render(owner, rows, measure=lambda raw: 100)
    assert page["reason"] == "output_limit" and len(page["items"]) == 3
    assert scan(*owner, {"cursor": page["next_cursor"]}).after == 3


@pytest.mark.parametrize("tool", ["get_task_context", "list_task_observations", "get_case_history"])
def test_recursive_readers_never_contribute_metadata(owner, tool):
    page = render(owner, [row(1, tool_name=tool), row(2)])
    assert [i["observation_id"] for i in page["items"]] == ["observed-2"]


@pytest.mark.parametrize(
    "updates",
    [
        {"provider_continuation": "hidden"},
        {"reasoning": "hidden"},
        {"sequence": 4},
        {"trust": "trusted"},
        {"evidence": [{**EVIDENCE, "tenant_id": "other"}]},
        {"evidence": [{**EVIDENCE, "application_project_id": "other"}]},
        {"evidence": [{**EVIDENCE, "content_digest": "f" * 64 + "\n"}]},
    ],
)
def test_unexpected_or_foreign_fields_fail_closed(owner, updates):
    with pytest.raises(WorkingStateError):
        render(owner, [row(1, **updates)])


def test_consumption_and_no_progress_are_bounded(owner):
    assert render(owner, [ScannedObservation(1, 2**20, None)])["coverage"] == "complete"
    for rows in (
        [ScannedObservation(1, 2**20, None), row(2)],
        [replace(row(1), scanned_bytes=1)],
        [row(2), row(1)],
        [row(1), row(1)],
        [row(1), row(2, observation_id="observed-1")],
        [row(1), row(2, producer_receipt_id="receipt-1")],
    ):
        with pytest.raises(WorkingStateError):
            render(owner, rows, head=2)
    with pytest.raises(WorkingStateError):
        render(owner, [row(1, summary="y" * 2000)])
    with pytest.raises(WorkingStateError):
        render(owner, [], head=4, stop="scan_limit")


@pytest.mark.parametrize("reason", ["scan_limit", "time_limit", "unavailable"])
def test_stopped_owner_never_claims_completion(owner, reason):
    page = render(owner, [row(1)], head=3, stop=reason)
    assert (page["coverage"], page["reason"]) == ("partial", reason)
    assert scan(*owner, {"cursor": page["next_cursor"]}).after == 1


def test_missing_or_false_endpoint_refused(owner):
    with pytest.raises(WorkingStateError):
        render(owner, [row(1)], head=3)
    with pytest.raises(WorkingStateError):
        render(owner, [row(1)], stop="scan_limit")


@pytest.mark.parametrize("bad", [True, 2.0, 0, -1, 2001])
def test_unusable_measurement_refuses_without_spinning(owner, bad):
    with pytest.raises(WorkingStateError):
        render(owner, [row(1)], measure=lambda raw: bad)


def test_count_cycle_and_deadline_crossing_do_not_publish(owner):
    def cycle(raw):
        return 101 if strict_json(raw)["output_tokens"] == 100 else 100

    with pytest.raises(WorkingStateError):
        render(owner, [row(1)], measure=cycle)
    now = NOW

    def slow(raw):
        nonlocal now
        now = NOW + timedelta(seconds=3)
        return 50

    with pytest.raises(WorkingStateError):
        render(owner, [row(1)], measure=slow, clock=lambda: now)


def test_reader_swap_cannot_render_retained_window(owner):
    reader, key = owner
    page = scan(reader, key, high=1)
    with pytest.raises(WorkingStateError):
        render_page(
            page,
            (row(1),),
            reader=replace(reader, authorization_revision=7),
            secret=key,
            stopped_by=None,
            clock=lambda: NOW,
            measure=len,
        )


def test_empty_metadata_must_itself_fit(owner):
    with pytest.raises(WorkingStateError, match="bounded_profile_exceeded"):
        render(owner, [], measure=lambda raw: 2001)
    page = render(owner, [row(1)], measure=lambda raw: 2000)
    assert page["coverage"] == "complete" and page["output_tokens"] == 2000


def test_repeat_until_snapshot_end_preserves_exact_order(owner):
    reader, key = owner
    rows = [ScannedObservation(i, 2, None) if i % 3 == 0 else row(i) for i in range(1, 84)]
    request = {"limit": 5}
    seen = []
    for page_index in range(len(rows)):
        window = scan(reader, key, request, high=len(rows) + page_index)
        raw = render_page(
            window,
            tuple(rows[window.after :]),
            reader=reader,
            secret=key,
            stopped_by=None,
            clock=lambda: NOW,
            measure=len,
        )
        result = strict_json(raw)
        assert result["output_bytes"] == result["output_tokens"] == len(raw) <= 2000
        seen.extend(item["observation_id"] for item in result["items"])
        if result["coverage"] == "complete":
            assert result["next_cursor"] is None
            break
        request["cursor"] = result["next_cursor"]
    else:
        pytest.fail("continuation failed to reach snapshot end")
    assert seen == [f"observed-{i}" for i in range(1, 84) if i % 3]
