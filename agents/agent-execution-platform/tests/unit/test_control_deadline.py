"""Fixed UTC and monotonic observations. No actual Lease or execution authority."""

import pickle
from datetime import UTC, datetime, timedelta

import pytest
from tests.unit.test_control_attempt_authority import matching_launch

from ai_support.contracts import canonical_json
from ai_support.deployment_control import control_deadline as limits

START = datetime(2026, 1, 1, tzinfo=UTC)


def point(seconds, elapsed=None):
    return limits.ClockReading(
        START + timedelta(seconds=seconds), 100.0 + (seconds if elapsed is None else elapsed)
    )


def window(**changes):
    intent, child = matching_launch()
    values = dict(
        intent=intent,
        authority=canonical_json(child),
        original_end=point(60),
        job_end=point(60),
        context_start=point(0),
        lease_start=point(5),
    )
    return limits.ControlDeadline(**dict(values, **changes))


@pytest.mark.parametrize(
    "changes,cutoff",
    [
        ({}, 35),
        ({"original_end": point(13)}, 13),
        ({"job_end": point(23)}, 23),
        ({"original_end": point(60, 13)}, 13),
        ({"job_end": point(23, 60)}, 23),
        ({"context_start": point(-36)}, 24),
        ({"lease_start": point(42), "original_end": point(90), "job_end": point(90)}, 60),
    ],
)
def test_earliest_original_limit(changes, cutoff):
    deadline = window(**changes)
    assert deadline.remaining(point(cutoff - 1)) == 1
    with pytest.raises(limits.ControlDeadlineError):
        deadline.remaining(point(cutoff))
    with pytest.raises(limits.ControlDeadlineError):
        deadline.remaining(point(cutoff - 2))


@pytest.mark.parametrize("reading", [point(35, 34), point(33, 35), point(6, 9), point(10, 6)])
def test_neither_clock_can_extend_or_reopen(reading):
    deadline = window()
    assert deadline.remaining(point(7)) == 28
    with pytest.raises(limits.ControlDeadlineError):
        deadline.remaining(reading)
    with pytest.raises(limits.ControlDeadlineError):
        deadline.remaining(point(8))


def test_control_window_is_local_and_nonrenewable():
    deadline = window()
    assert deadline.remaining(point(5)) == 30
    assert deadline.remaining(point(5)) == 30
    assert deadline.remaining(point(32, 31)) == 3
    with pytest.raises(TypeError):
        pickle.dumps(deadline)
    with pytest.raises(limits.ControlDeadlineError):
        window().remaining(point(4))
    with pytest.raises(limits.ControlDeadlineError):
        window(lease_start=point(-2), context_start=point(-3)).remaining(point(-1))
    with pytest.raises(limits.ControlDeadlineError):
        window(context_start=point(6))
    with pytest.raises(limits.ControlDeadlineError):
        window(job_end=point(5))
    with pytest.raises(limits.ControlDeadlineError):
        window(authority=b"{}")


@pytest.mark.parametrize("bad", [None, False, float("inf"), float("nan"), -1.0])
def test_bad_monotonic(bad):
    with pytest.raises(limits.ControlDeadlineError):
        limits.ClockReading(START, bad)


def test_naive_and_untyped_readings():
    with pytest.raises(limits.ControlDeadlineError):
        limits.ClockReading(START.replace(tzinfo=None), 1.0)
    with pytest.raises(limits.ControlDeadlineError):
        window(original_end=None)
    with pytest.raises(limits.ControlDeadlineError):
        window().remaining(None)


def test_deadline_cannot_move_between_owners(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    deadline = window()
    with ThreadPoolExecutor(max_workers=1) as other, pytest.raises(limits.ControlDeadlineError):
        other.submit(deadline.remaining, point(8)).result()
    assert deadline.remaining(point(7)) == 28
    monkeypatch.setattr(limits, "getpid", lambda: -1)
    with pytest.raises(limits.ControlDeadlineError):
        deadline.remaining(point(8))
