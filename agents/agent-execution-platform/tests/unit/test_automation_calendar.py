"""Pure schedule invariants with timezone bytes supplied by the test owner."""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone
from io import BytesIO
from zoneinfo import ZoneInfo

import pytest

from ai_support.automations import calendar as owner
from ai_support.automations.calendar import (
    AutomationScope,
    CalendarTrigger,
    CompiledTrigger,
    IntervalTrigger,
    OnceTrigger,
    SlotWindow,
    ZoneSnapshot,
    _compile_trigger,
    _match_slot,
    _nominal_slot_key,
    _preview_slots,
)
from ai_support.contracts import canonical_json

pytestmark = pytest.mark.unit


def instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def window(start: str, end: str) -> SlotWindow:
    end_at = instant(end)
    return SlotWindow(instant(start), end_at, end_at, end_at)


def supplied_zone(*, dst: bool = False, offset: int = 0) -> ZoneSnapshot:
    """Build a small TZif v1 fixture without consulting installed timezone files."""
    if dst:
        epoch = datetime(1970, 1, 1, tzinfo=UTC)
        transitions = tuple(
            (instant(value) - epoch) // timedelta(seconds=1)
            for value in ("2024-03-10T10:00:00Z", "2024-11-03T09:00:00Z")
        )
        raw = (
            b"TZif\0"
            + b"\0" * 15
            + struct.pack(">6l", 0, 0, 0, 2, 2, 8)
            + struct.pack(">2l", *transitions)
            + bytes((1, 0))
            + struct.pack(">lbb", -28_800, 0, 0)
            + struct.pack(">lbb", -25_200, 1, 4)
            + b"PST\0PDT\0"
        )
        name = "Test/Pacific"
    else:
        raw = (
            b"TZif\0"
            + b"\0" * 15
            + struct.pack(">6l", 0, 0, 0, 0, 1, 4)
            + struct.pack(">lbb", offset, 0, 0)
            + b"FIX\0"
        )
        name = "Test/Fixed"
    return ZoneSnapshot(
        name,
        "fixture-v1",
        hashlib.sha256(raw).hexdigest(),
        ZoneInfo.from_file(BytesIO(raw), key=name),
    )


def calendar_trigger(expression: str, zone: ZoneSnapshot) -> CalendarTrigger:
    return CalendarTrigger(expression, zone.name, zone.version)


def compiled(trigger, zone=None) -> CompiledTrigger:
    result = _compile_trigger(trigger, zone=zone)
    assert result.code == "ok"
    assert result.compiled is not None
    assert result.qualified_for_runtime is False
    return result.compiled


def test_normalization_hashes_exact_public_trigger_without_private_envelope():
    zone = supplied_zone()
    result = compiled(calendar_trigger("0 9 * * 1-5", zone), zone)
    expected = {
        "kind": "calendar",
        "expression": "0 9 * * 1,2,3,4,5",
        "timezone": zone.name,
        "tzdata_version": zone.version,
        "dst_policy": "skip-gap-first-fold",
    }
    assert result.canonical_trigger == canonical_json(expected)
    assert result.trigger_digest == hashlib.sha256(canonical_json(expected)).hexdigest()
    assert result.trigger.expression == "0 9 * * 1,2,3,4,5"


@pytest.mark.parametrize(
    ("expression", "normalized"),
    [
        ("*/15 0-23/6 * * 0,6", "0,15,30,45 0,6,12,18 * * 0,6"),
        ("5,3,5 2-2 1-31 1-12 0-6", "3,5 2 * * *"),
        ("0-59 0-23 * * *", "* * * * *"),
        ("2-8/3 9 * * 1", "2,5,8 9 * * 1"),
    ],
)
def test_expansion_is_sorted_unique_and_wildcard_only_for_full_field(expression, normalized):
    zone = supplied_zone()
    assert compiled(calendar_trigger(expression, zone), zone).trigger.expression == normalized


@pytest.mark.parametrize(
    "expression",
    [
        "@daily",
        "0 9 * * MON",
        "0 9 * * 7",
        "00 9 * * 1",
        "0 09 * * 1",
        "0 9 0 * *",
        "60 9 * * *",
        "0 24 * * *",
        "0 9 * 13 *",
        "0 9 * * 5-1",
        "5/2 9 * * *",
        "*/0 9 * * *",
        "*/61 9 * * *",
        "0 9 * */13 *",
        "0 9 * * 1,",
        "0,,1 9 * * *",
        "0  9 * * *",
        " 0 9 * * *",
        "0 9 * * * ",
        "0\t9 * * *",
        "0 9 * * *\n",
        "0 9 * * * 0",
        "0 9 * * 1/1",
        "0 9 * * 1-2-3",
        "0 9 * * */01",
        "０ 9 * * *",
        "0 9 * * +1",
        "0 9 * * */2/2",
        "",
        "*" * 513,
    ],
)
def test_unsupported_grammar_rejects_even_when_timezone_unavailable(expression):
    with pytest.raises(ValueError, match="^automation_calendar_input$"):
        _compile_trigger(CalendarTrigger(expression, "Test/Fixed", "fixture-v1"), zone=None)


def test_calendar_timezone_availability_and_pin_correspondence_are_explicit():
    zone = supplied_zone()
    trigger = calendar_trigger("0 9 * * *", zone)
    assert _compile_trigger(trigger, zone=None).code == "timezone_unavailable"
    for mismatch in (replace(zone, name="Other"), replace(zone, version="other")):
        assert _compile_trigger(trigger, zone=mismatch).code == "timezone_mismatch"
    # A key describes identity only; the trusted loader still authenticates bytes.
    renamed = replace(zone, name="Other")
    assert _compile_trigger(calendar_trigger("0 9 * * *", renamed), zone=renamed).code == (
        "timezone_mismatch"
    )
    with pytest.raises(ValueError, match="^automation_calendar_input$"):
        _compile_trigger(trigger, zone=replace(zone, content_sha256="G" * 64))


def test_all_supplied_fields_are_validated_before_ordinary_denial():
    zone = supplied_zone()
    with pytest.raises(ValueError, match="^automation_calendar_input$"):
        _compile_trigger(
            replace(calendar_trigger("0 9 * * *", zone), dst_policy="other"), zone=None
        )
    item = compiled(OnceTrigger(instant("2024-01-01T00:00:00Z")))
    invalid = window("2024-01-02T00:00:00Z", "2024-01-01T00:00:00Z")
    with pytest.raises(ValueError, match="^automation_calendar_input$"):
        _preview_slots(item, invalid, limit=True)
    with pytest.raises(ValueError, match="^automation_calendar_input$"):
        _match_slot(item, invalid, nominal_at=datetime(2024, 1, 1))


def test_day_of_month_and_weekday_are_both_required():
    zone = supplied_zone()
    item = compiled(calendar_trigger("0 9 1 * 1", zone), zone)
    result = _preview_slots(item, window("2024-01-01T00:00:00Z", "2024-05-01T00:00:00Z"))
    assert result.slots == (instant("2024-01-01T09:00:00Z"), instant("2024-04-01T09:00:00Z"))
    assert result.window_exhausted is True
    assert (
        _match_slot(
            item,
            window("2024-01-01T00:00:00Z", "2024-05-01T00:00:00Z"),
            nominal_at=instant("2024-02-01T09:00:00Z"),
        ).code
        == "noncanonical_slot"
    )


def test_leap_day_and_impossible_calendar_date_distinguish_true_empty_window():
    zone = supplied_zone()
    bounds = window("2023-01-01T00:00:00Z", "2025-01-01T00:00:00Z")
    leap = _preview_slots(compiled(calendar_trigger("0 0 29 2 *", zone), zone), bounds)
    assert leap.slots == (instant("2024-02-29T00:00:00Z"),)
    empty = _preview_slots(compiled(calendar_trigger("0 0 31 2 *", zone), zone), bounds)
    assert empty.code == "no_eligible_slot"
    assert empty.slots == () and empty.window_exhausted is True


def test_spring_gap_is_skipped_without_normalizing_to_a_different_wall_time():
    zone = supplied_zone(dst=True)
    item = compiled(calendar_trigger("30 2 * * *", zone), zone)
    bounds = window("2024-03-09T00:00:00Z", "2024-03-12T00:00:00Z")
    result = _preview_slots(item, bounds)
    assert result.slots == (instant("2024-03-09T10:30:00Z"), instant("2024-03-11T09:30:00Z"))
    first = _preview_slots(item, bounds, limit=1)
    assert first.slots == result.slots[:1] and first.window_exhausted is False
    before_next = window("2024-03-09T00:00:00Z", "2024-03-11T09:30:00Z")
    complete = _preview_slots(item, before_next, limit=1)
    assert complete.slots == first.slots and complete.window_exhausted is True
    assert _match_slot(item, bounds, nominal_at=instant("2024-03-10T10:30:00Z")).code == (
        "noncanonical_slot"
    )


def test_fall_fold_keeps_only_first_occurrence_in_both_preview_and_match():
    zone = supplied_zone(dst=True)
    item = compiled(calendar_trigger("30 1 * * *", zone), zone)
    bounds = window("2024-11-03T00:00:00Z", "2024-11-04T00:00:00Z")
    assert _preview_slots(item, bounds).slots == (instant("2024-11-03T08:30:00Z"),)
    assert _preview_slots(item, bounds, limit=1).window_exhausted is True
    assert _match_slot(item, bounds, nominal_at=instant("2024-11-03T08:30:00Z")).code == "ok"
    assert _match_slot(item, bounds, nominal_at=instant("2024-11-03T09:30:00Z")).code == (
        "noncanonical_slot"
    )
    late_window = window("2024-11-03T09:00:00Z", "2024-11-03T10:00:00Z")
    late = _preview_slots(item, late_window)
    assert late.code == "no_eligible_slot" and late.window_exhausted is True


def test_second_aligned_historical_offset_does_not_assume_utc_minute_boundary():
    zone = supplied_zone(offset=20_476)  # A possible historical +05:41:16 offset.
    item = compiled(calendar_trigger("0 9 * * *", zone), zone)
    bounds = window("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z")
    expected = instant("2024-01-01T03:18:44Z")
    assert _preview_slots(item, bounds).slots == (expected,)
    assert _match_slot(item, bounds, nominal_at=expected).code == "ok"
    assert _match_slot(item, bounds, nominal_at=expected.replace(second=0)).code == (
        "noncanonical_slot"
    )


@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        (-43_200, "2024-01-01T11:00:00Z"),
        (50_400, "2024-01-01T09:00:00Z"),
    ],
)
def test_local_date_padding_preserves_cross_date_utc_slots(offset, expected):
    zone = supplied_zone(offset=offset)
    item = compiled(calendar_trigger("0 23 * * *", zone), zone)
    result = _preview_slots(item, window("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"))
    assert result.slots == (instant(expected),)


def test_calendar_window_starts_and_ends_are_half_open_at_microsecond_precision():
    zone = supplied_zone()
    item = compiled(calendar_trigger("* * * * *", zone), zone)
    bounds = window("2024-01-01T00:00:00.000001Z", "2024-01-01T00:02:00Z")
    assert _preview_slots(item, bounds).slots == (instant("2024-01-01T00:01:00Z"),)
    for value in ("2024-01-01T00:00:00Z", "2024-01-01T00:02:00Z", "2024-01-01T00:01:00.000001Z"):
        assert _match_slot(item, bounds, nominal_at=instant(value)).code == "noncanonical_slot"


@pytest.mark.parametrize("offset", [0, 3600, 19_800])
def test_exact_calendar_limit_ignores_local_time_padding(offset):
    zone = supplied_zone(offset=offset)
    item = compiled(calendar_trigger("* * * * *", zone), zone)
    start = "2024-01-01T00:00:00Z"
    complete = _preview_slots(item, window(start, "2024-01-01T00:02:00Z"), limit=2)
    prefix = _preview_slots(item, window(start, "2024-01-01T00:02:00.000001Z"), limit=2)
    assert complete.slots == prefix.slots == (instant(start), instant("2024-01-01T00:01:00Z"))
    assert complete.window_exhausted is True
    assert prefix.window_exhausted is False


def test_preview_limit_is_not_empty_window_or_exhaustion():
    zone = supplied_zone()
    item = compiled(calendar_trigger("* * * * *", zone), zone)
    bounds = window("2024-01-01T00:00:00Z", "2024-02-01T00:00:00Z")
    result = _preview_slots(item, bounds, limit=2)
    assert result.code == "ok"
    assert result.slots == (instant("2024-01-01T00:00:00Z"), instant("2024-01-01T00:01:00Z"))
    assert result.window_exhausted is False
    assert 2 <= result.examined <= 100_000


def test_search_budget_returns_no_partial_success(monkeypatch):
    zone = supplied_zone()
    item = compiled(calendar_trigger("* * * * *", zone), zone)
    # Tighten only the test's bound to exercise the same exhaustion branch.
    monkeypatch.setattr(owner, "_MAX_CANDIDATE_MINUTES", 1_442)
    result = _preview_slots(item, window("2024-01-01T00:00:00Z", "2024-02-01T00:00:00Z"))
    assert result.code == "search_budget_exceeded"
    assert result.examined == 1_442
    assert result.slots == () and result.window_exhausted is False
    assert result.qualified_for_runtime is False


def test_interval_anchor_is_phase_origin_including_negative_n():
    item = compiled(IntervalTrigger(600, instant("2024-01-02T00:05:00.000007Z")))
    bounds = window("2024-01-01T00:00:00Z", "2024-01-01T00:30:00Z")
    result = _preview_slots(item, bounds)
    assert result.slots == tuple(
        instant(value)
        for value in (
            "2024-01-01T00:05:00.000007Z",
            "2024-01-01T00:15:00.000007Z",
            "2024-01-01T00:25:00.000007Z",
        )
    )
    shifted = replace(bounds, starts_at=instant("2024-01-01T00:06:00Z"))
    assert _preview_slots(item, shifted).slots == result.slots[1:]
    for value in result.slots:
        assert _match_slot(item, bounds, nominal_at=value).code == "ok"
    assert _match_slot(
        item, bounds, nominal_at=result.slots[0] + timedelta(microseconds=1)
    ).code == ("noncanonical_slot")


def test_interval_exact_empty_and_limit_boundaries():
    item = compiled(IntervalTrigger(60, instant("2024-01-01T00:00:00Z")))
    exact = _preview_slots(item, window("2024-01-01T00:00:00Z", "2024-01-01T00:02:00Z"), limit=2)
    assert len(exact.slots) == 2 and exact.window_exhausted is True
    limited = _preview_slots(item, window("2024-01-01T00:00:00Z", "2024-01-01T00:03:00Z"), limit=2)
    assert len(limited.slots) == 2 and limited.window_exhausted is False
    empty = _preview_slots(item, window("2024-01-01T00:00:01Z", "2024-01-01T00:01:00Z"))
    assert empty.code == "no_eligible_slot" and empty.window_exhausted is True


def test_once_requires_its_exact_in_window_instant():
    at = instant("2024-01-01T00:00:00.000007Z")
    item = compiled(OnceTrigger(at))
    bounds = window("2024-01-01T00:00:00Z", "2024-01-01T00:01:00Z")
    assert _preview_slots(item, bounds).slots == (at,)
    assert _match_slot(item, bounds, nominal_at=at).code == "ok"
    assert _match_slot(item, bounds, nominal_at=at + timedelta(microseconds=1)).code == (
        "noncanonical_slot"
    )
    assert _preview_slots(item, replace(bounds, ends_at=at)).code == "invalid_window"


@pytest.mark.parametrize("which", ["equal", "reversed", "expiry", "authority"])
def test_invalid_window_relationships_return_fixed_denial(which):
    item = compiled(IntervalTrigger(60, instant("2024-01-01T00:00:00Z")))
    bounds = window("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z")
    changes = {
        "equal": {"starts_at": bounds.ends_at},
        "reversed": {"starts_at": bounds.ends_at + timedelta(days=1)},
        "expiry": {"expires_at": bounds.ends_at - timedelta(microseconds=1)},
        "authority": {"work_authorization_expires_at": bounds.ends_at - timedelta(microseconds=1)},
    }
    changed = replace(bounds, **changes[which])
    assert _preview_slots(item, changed).code == "invalid_window"
    assert _match_slot(item, changed, nominal_at=bounds.starts_at).code == "invalid_window"


@pytest.mark.parametrize("value", [True, 59, 31_536_001, 60.0, "60"])
def test_interval_bounds_and_types_are_exact(value):
    with pytest.raises(ValueError, match="^automation_calendar_input$"):
        compiled(IntervalTrigger(value, instant("2024-01-01T00:00:00Z")))


@pytest.mark.parametrize(
    "value",
    [
        datetime(2024, 1, 1),
        datetime(2024, 1, 1, tzinfo=timezone(timedelta(hours=1))),
        datetime(2024, 1, 1, tzinfo=UTC, fold=1),
        "2024-01-01T00:00:00Z",
    ],
)
def test_wire_adapter_must_supply_exact_plain_utc_datetime(value):
    with pytest.raises(ValueError, match="^automation_calendar_input$"):
        compiled(OnceTrigger(value))


@pytest.mark.parametrize("limit", [True, 0, 101, 1.0, "2"])
def test_preview_limits_are_bounded_exact_integers(limit):
    item = compiled(OnceTrigger(instant("2024-01-01T00:00:00Z")))
    with pytest.raises(ValueError, match="^automation_calendar_input$"):
        _preview_slots(item, window("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"), limit=limit)


def test_forged_compiled_fields_cannot_change_normalized_trigger_or_binding():
    zone = supplied_zone()
    item = compiled(calendar_trigger("0 9 * * *", zone), zone)
    bounds = window("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z")
    for changed in (
        replace(item, trigger_digest="a" * 64),
        replace(item, canonical_trigger=b"{}"),
        replace(item, canonical_trigger=bytearray(item.canonical_trigger)),
        replace(item, trigger=replace(item.trigger, expression="0 10 * * *")),
        replace(item, zone=replace(zone, version="other")),
    ):
        with pytest.raises(ValueError, match="^automation_calendar_input$"):
            _preview_slots(changed, bounds)


def test_nominal_identity_binds_exact_public_scope_and_excludes_revision_generation():
    scope = AutomationScope("tenant", "project")
    at = instant("2024-01-01T00:00:00.000007Z")
    expected = {
        "version": 1,
        "kind": "automation-nominal-slot-v1",
        "value": {
            "tenant_id": "tenant",
            "application_project_id": "project",
            "automation_id": "automation",
            "nominal_at": "2024-01-01T00:00:00.000007Z",
        },
    }
    key = _nominal_slot_key(scope, "automation", at)
    assert key == hashlib.sha256(canonical_json(expected)).hexdigest()
    assert key == _nominal_slot_key(AutomationScope("tenant", "project"), "automation", at)
    assert key != _nominal_slot_key(
        replace(scope, application_project_id="other"), "automation", at
    )
    assert key != _nominal_slot_key(scope, "other", at)
    assert key != _nominal_slot_key(scope, "automation", at + timedelta(microseconds=1))
    assert "revision" not in expected["value"] and "generation" not in expected["value"]
    assert _nominal_slot_key(scope, "é", at) != _nominal_slot_key(scope, "e\u0301", at)


def test_equivalent_calendar_expression_preserves_trigger_digest():
    zone = supplied_zone()
    first = compiled(calendar_trigger("0 9 * * 1-5", zone), zone)
    second = compiled(calendar_trigger("0,0 9 * * 5,4,3,2,1", zone), zone)
    assert first.canonical_trigger == second.canonical_trigger
    assert first.trigger_digest == second.trigger_digest


def test_inputs_outputs_are_immutable_and_repr_hides_source_values():
    trigger = OnceTrigger(instant("2024-01-01T00:00:00Z"))
    item = compiled(trigger)
    bounds = window("2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z")
    result = _preview_slots(item, bounds)
    assert item.trigger is trigger
    assert json.loads(item.canonical_trigger) == {
        "kind": "once",
        "at": "2024-01-01T00:00:00.000000Z",
    }
    assert result.qualified_for_runtime is False
    assert "2024" not in repr(result) and "2024" not in repr(item)
    with pytest.raises(FrozenInstanceError):
        result.qualified_for_runtime = True
    with pytest.raises(FrozenInstanceError):
        trigger.at = bounds.ends_at


def test_interval_extreme_datetime_values_do_not_round_or_overflow():
    item = compiled(IntervalTrigger(60, datetime.min.replace(tzinfo=UTC)))
    end = datetime.max.replace(tzinfo=UTC)
    bounds = SlotWindow(end - timedelta(seconds=30), end, end, end)
    result = _preview_slots(item, bounds)
    assert result.code == "no_eligible_slot" and result.window_exhausted is True
    beginning = SlotWindow(
        datetime.min.replace(tzinfo=UTC), instant("0001-01-01T00:01:00Z"), end, end
    )
    assert _preview_slots(item, beginning).slots == (datetime.min.replace(tzinfo=UTC),)
