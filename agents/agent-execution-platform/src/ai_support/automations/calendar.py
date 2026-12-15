"""Pure canonical schedule slots; supplied timezone custody remains owner-verified.

This module neither loads timezone data nor admits an automation occurrence.
Its immutable results are structural candidates, never execution authority.
"""

from __future__ import annotations

import calendar
import hashlib
import re
from bisect import insort
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from ai_support.contracts import canonical_json

_MAX_CANDIDATE_MINUTES = 100_000
_DAY = timedelta(days=1)
_MIN = datetime.min.replace(tzinfo=UTC)
_MIN_NAIVE = datetime.min
_MAX_NAIVE = datetime.max
_FIELD_BOUNDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 6))
_NUMBER = re.compile(r"(?:0|[1-9][0-9]*)", re.ASCII)
_DIGEST = re.compile(r"[0-9a-f]{64}", re.ASCII)

Code = Literal[
    "ok",
    "invalid_window",
    "timezone_unavailable",
    "timezone_mismatch",
    "noncanonical_slot",
    "no_eligible_slot",
    "search_budget_exceeded",
]


@dataclass(frozen=True, slots=True, repr=False)
class AutomationScope:
    tenant_id: str
    application_project_id: str


@dataclass(frozen=True, slots=True, repr=False)
class CalendarTrigger:
    expression: str
    timezone: str
    tzdata_version: str
    dst_policy: str = "skip-gap-first-fold"


@dataclass(frozen=True, slots=True, repr=False)
class IntervalTrigger:
    every_seconds: int
    anchor_at: datetime


@dataclass(frozen=True, slots=True, repr=False)
class OnceTrigger:
    at: datetime


Trigger = CalendarTrigger | IntervalTrigger | OnceTrigger


@dataclass(frozen=True, slots=True, repr=False)
class ZoneSnapshot:
    name: str
    version: str
    content_sha256: str
    zone: ZoneInfo


@dataclass(frozen=True, slots=True, repr=False)
class CompiledTrigger:
    trigger: Trigger
    canonical_trigger: bytes
    trigger_digest: str
    zone: ZoneSnapshot | None


@dataclass(frozen=True, slots=True, repr=False)
class SlotWindow:
    starts_at: datetime
    ends_at: datetime
    expires_at: datetime
    work_authorization_expires_at: datetime


@dataclass(frozen=True, slots=True, repr=False)
class CalendarResult:
    code: Code
    compiled: CompiledTrigger | None = None
    slots: tuple[datetime, ...] = ()
    examined: int = 0
    window_exhausted: bool = False
    qualified_for_runtime: bool = field(default=False, init=False)


def _invalid() -> ValueError:
    return ValueError("automation_calendar_input")


def _text(value: object) -> None:
    if type(value) is not str or not 1 <= len(value) <= 512:
        raise _invalid()
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise _invalid() from None


def _utc(value: object) -> None:
    # The wire adapter must produce a plain UTC datetime without rounding.
    # Reject custom tzinfo callbacks and datetime subclasses in this pure kernel.
    if type(value) is not datetime or value.tzinfo is not UTC or value.fold != 0:
        raise _invalid()


def _timestamp(value: datetime) -> str:
    return value.isoformat(timespec="microseconds").removesuffix("+00:00") + "Z"


def _ticks(value: datetime) -> int:
    delta = value - _MIN
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def _number(value: str, low: int, high: int) -> int:
    if not _NUMBER.fullmatch(value):
        raise _invalid()
    number = int(value)
    if not low <= number <= high:
        raise _invalid()
    return number


def _parse_field(value: str, low: int, high: int) -> tuple[int, ...]:
    selected: set[int] = set()
    for item in value.split(","):
        pieces = item.split("/")
        if len(pieces) not in (1, 2):
            raise _invalid()
        base = pieces[0]
        step = 1 if len(pieces) == 1 else _number(pieces[1], 1, high - low + 1)
        if base == "*":
            first, last = low, high
        elif "-" in base:
            endpoints = base.split("-")
            if len(endpoints) != 2:
                raise _invalid()
            first, last = (_number(part, low, high) for part in endpoints)
            if first > last:
                raise _invalid()
        else:
            if len(pieces) != 1:
                raise _invalid()
            first = last = _number(base, low, high)
        selected.update(range(first, last + 1, step))
    return tuple(sorted(selected))


def _calendar_fields(expression: str) -> tuple[tuple[int, ...], ...]:
    _text(expression)
    fields = expression.split(" ")
    if len(fields) != 5:
        raise _invalid()
    return tuple(
        _parse_field(value, low, high)
        for value, (low, high) in zip(fields, _FIELD_BOUNDS, strict=True)
    )


def _zone(snapshot: object) -> None:
    if type(snapshot) is not ZoneSnapshot:
        raise _invalid()
    _text(snapshot.name)
    _text(snapshot.version)
    if type(snapshot.content_sha256) is not str or not _DIGEST.fullmatch(snapshot.content_sha256):
        raise _invalid()
    if type(snapshot.zone) is not ZoneInfo:
        raise _invalid()
    # from_file may omit its optional descriptive key. The loader still owns
    # authentication of the bytes and correspondence to name/version/digest.
    if snapshot.zone.key is not None:
        _text(snapshot.zone.key)


def _compile_trigger(trigger: Trigger, *, zone: ZoneSnapshot | None) -> CalendarResult:
    """Normalize one public trigger without acquiring timezone data."""
    if zone is not None:
        _zone(zone)
    if type(trigger) is CalendarTrigger:
        fields = _calendar_fields(trigger.expression)
        _text(trigger.timezone)
        _text(trigger.tzdata_version)
        if type(trigger.dst_policy) is not str or trigger.dst_policy != "skip-gap-first-fold":
            raise _invalid()
        expression = " ".join(
            "*" if values == tuple(range(low, high + 1)) else ",".join(map(str, values))
            for values, (low, high) in zip(fields, _FIELD_BOUNDS, strict=True)
        )
        normalized: Trigger = CalendarTrigger(
            expression, trigger.timezone, trigger.tzdata_version, trigger.dst_policy
        )
        payload: dict[str, str | int] = {
            "kind": "calendar",
            "expression": expression,
            "timezone": trigger.timezone,
            "tzdata_version": trigger.tzdata_version,
            "dst_policy": trigger.dst_policy,
        }
        if zone is None:
            return CalendarResult("timezone_unavailable")
        if (
            zone.name != trigger.timezone
            or zone.version != trigger.tzdata_version
            or zone.zone.key not in (None, zone.name)
        ):
            return CalendarResult("timezone_mismatch")
    elif type(trigger) is IntervalTrigger:
        if type(trigger.every_seconds) is not int or not 60 <= trigger.every_seconds <= 31_536_000:
            raise _invalid()
        _utc(trigger.anchor_at)
        if zone is not None:
            raise _invalid()
        normalized = trigger
        payload = {
            "kind": "interval",
            "every_seconds": trigger.every_seconds,
            "anchor_at": _timestamp(trigger.anchor_at),
        }
    elif type(trigger) is OnceTrigger:
        _utc(trigger.at)
        if zone is not None:
            raise _invalid()
        normalized = trigger
        payload = {"kind": "once", "at": _timestamp(trigger.at)}
    else:
        raise _invalid()
    raw = canonical_json(payload)
    compiled = CompiledTrigger(normalized, raw, hashlib.sha256(raw).hexdigest(), zone)
    return CalendarResult("ok", compiled)


def _validated_compiled(compiled: CompiledTrigger) -> None:
    if type(compiled) is not CompiledTrigger:
        raise _invalid()
    if type(compiled.canonical_trigger) is not bytes or type(compiled.trigger_digest) is not str:
        raise _invalid()
    if not _DIGEST.fullmatch(compiled.trigger_digest):
        raise _invalid()
    expected = _compile_trigger(compiled.trigger, zone=compiled.zone)
    if expected.code != "ok" or expected.compiled != compiled:
        raise _invalid()


def _valid_window(window: SlotWindow) -> bool:
    if type(window) is not SlotWindow:
        raise _invalid()
    for value in (
        window.starts_at,
        window.ends_at,
        window.expires_at,
        window.work_authorization_expires_at,
    ):
        _utc(value)
    return (
        window.starts_at
        < window.ends_at
        <= window.expires_at
        <= window.work_authorization_expires_at
    )


def _local_bounds(window: SlotWindow) -> tuple[datetime, datetime]:
    # Every legal datetime UTC offset is strictly less than one day. Padding
    # bounds local candidates even across date-line changes and second offsets.
    start = window.starts_at.replace(tzinfo=None)
    end = window.ends_at.replace(tzinfo=None)
    lower = _MIN_NAIVE if start - _MIN_NAIVE < _DAY else start - _DAY
    upper = _MAX_NAIVE if _MAX_NAIVE - end < _DAY else end + _DAY
    return lower, upper


def _local_candidates(
    fields: tuple[tuple[int, ...], ...], lower: datetime, upper: datetime
) -> Iterator[datetime]:
    minutes, hours, days, months, weekdays = fields
    for year in range(lower.year, upper.year + 1):
        for month in months:
            if (year, month) < (lower.year, lower.month) or (year, month) > (
                upper.year,
                upper.month,
            ):
                continue
            last_day = calendar.monthrange(year, month)[1]
            for day in days:
                if day > last_day:
                    break
                date = datetime(year, month, day)
                if (date.weekday() + 1) % 7 not in weekdays:
                    continue
                for hour in hours:
                    for minute in minutes:
                        candidate = datetime(year, month, day, hour, minute)
                        if lower <= candidate <= upper:
                            yield candidate


def _first_fold_utc(local: datetime, zone: ZoneInfo) -> datetime | None:
    try:
        candidate = local.replace(tzinfo=zone, fold=0).astimezone(UTC)
        returned = candidate.astimezone(zone)
    except (OverflowError, ValueError):
        return None
    if returned.fold != 0 or returned.replace(tzinfo=None) != local:
        return None
    return candidate


def _preview_calendar(compiled: CompiledTrigger, window: SlotWindow, limit: int) -> CalendarResult:
    trigger = compiled.trigger
    assert type(trigger) is CalendarTrigger and compiled.zone is not None
    fields = _calendar_fields(trigger.expression)
    lower, upper = _local_bounds(window)
    slots: list[datetime] = []
    examined = 0
    more = False
    for local in _local_candidates(fields, lower, upper):
        # Sort by UTC, not wall-clock order. A full day's lookahead proves that
        # no later local candidate can precede the selected UTC prefix, without
        # assuming hour-sized DST transitions or minute-aligned historical offsets.
        # The padded range can extend past the last eligible slot. Only a
        # distinct in-window overflow proves the selected prefix is partial.
        if more and local - _MIN_NAIVE >= _DAY:
            future_floor = (local - _DAY).replace(tzinfo=UTC)
            if future_floor > slots[-1]:
                return CalendarResult("ok", compiled, tuple(slots), examined, False)
        if examined >= _MAX_CANDIDATE_MINUTES:
            return CalendarResult("search_budget_exceeded", compiled, examined=examined)
        examined += 1
        candidate = _first_fold_utc(local, compiled.zone.zone)
        if candidate is None or not window.starts_at <= candidate < window.ends_at:
            continue
        if candidate in slots:
            continue
        insort(slots, candidate)
        if len(slots) > limit:
            slots.pop()
            more = True
    code: Code = "ok" if slots else "no_eligible_slot"
    return CalendarResult(code, compiled, tuple(slots), examined, not more)


def _preview_slots(
    compiled: CompiledTrigger, window: SlotWindow, *, limit: int = 32
) -> CalendarResult:
    """Return a bounded earliest UTC prefix; no result grants later admission."""
    _validated_compiled(compiled)
    valid = _valid_window(window)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise _invalid()
    if not valid:
        return CalendarResult("invalid_window", compiled)
    trigger = compiled.trigger
    if type(trigger) is CalendarTrigger:
        return _preview_calendar(compiled, window, limit)
    if type(trigger) is OnceTrigger:
        if not window.starts_at <= trigger.at < window.ends_at:
            return CalendarResult("invalid_window", compiled)
        return CalendarResult("ok", compiled, (trigger.at,), 1, True)
    assert type(trigger) is IntervalTrigger
    start, end = _ticks(window.starts_at), _ticks(window.ends_at)
    anchor, period = _ticks(trigger.anchor_at), trigger.every_seconds * 1_000_000
    # Anchor is a phase origin: n may be negative. The window alone admits time.
    n = -((anchor - start) // period)
    tick = anchor + n * period
    slots: list[datetime] = []
    while tick < end and len(slots) < limit:
        slots.append(_MIN + timedelta(microseconds=tick))
        tick += period
    code: Code = "ok" if slots else "no_eligible_slot"
    return CalendarResult(code, compiled, tuple(slots), len(slots), tick >= end)


def _match_slot(
    compiled: CompiledTrigger, window: SlotWindow, *, nominal_at: datetime
) -> CalendarResult:
    """Check an exact supplied nominal slot, independently of preview limits."""
    _validated_compiled(compiled)
    valid = _valid_window(window)
    _utc(nominal_at)
    if not valid:
        return CalendarResult("invalid_window", compiled)
    trigger = compiled.trigger
    if type(trigger) is OnceTrigger and not window.starts_at <= trigger.at < window.ends_at:
        return CalendarResult("invalid_window", compiled)
    if not window.starts_at <= nominal_at < window.ends_at:
        return CalendarResult("noncanonical_slot", compiled)
    if type(trigger) is OnceTrigger:
        matched = nominal_at == trigger.at
    elif type(trigger) is IntervalTrigger:
        matched = (_ticks(nominal_at) - _ticks(trigger.anchor_at)) % (
            trigger.every_seconds * 1_000_000
        ) == 0
    else:
        assert type(trigger) is CalendarTrigger and compiled.zone is not None
        try:
            local = nominal_at.astimezone(compiled.zone.zone)
        except (OverflowError, ValueError):
            return CalendarResult("noncanonical_slot", compiled)
        fields = _calendar_fields(trigger.expression)
        values = (local.minute, local.hour, local.day, local.month, (local.weekday() + 1) % 7)
        matched = (
            local.second == local.microsecond == local.fold == 0
            and all(value in allowed for value, allowed in zip(values, fields, strict=True))
            and _first_fold_utc(local.replace(tzinfo=None), compiled.zone.zone) == nominal_at
        )
    if not matched:
        return CalendarResult("noncanonical_slot", compiled, examined=1)
    return CalendarResult("ok", compiled, (nominal_at,), 1)


def _nominal_slot_key(scope: AutomationScope, automation_id: str, nominal_at: datetime) -> str:
    """Bind scope/automation/time only; revisions and generations cannot rebuy it."""
    if type(scope) is not AutomationScope:
        raise _invalid()
    _text(scope.tenant_id)
    _text(scope.application_project_id)
    _text(automation_id)
    _utc(nominal_at)
    payload = {
        "version": 1,
        "kind": "automation-nominal-slot-v1",
        "value": {
            "tenant_id": scope.tenant_id,
            "application_project_id": scope.application_project_id,
            "automation_id": automation_id,
            "nominal_at": _timestamp(nominal_at),
        },
    }
    return hashlib.sha256(canonical_json(payload)).hexdigest()
