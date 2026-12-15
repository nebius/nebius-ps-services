"""Compare protected-control time bounds. Clock data never authorizes an effect."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import isfinite
from os import getpid
from threading import current_thread

from .control_attempt_authority import _joined_control_attempt
from .control_launch_intent import ControlLaunchIntent
from .inputs import timestamp


class ControlDeadlineError(ValueError):
    """The original time bounds are invalid, expired or no longer reliable."""


def _check(valid):
    if not valid:
        raise ControlDeadlineError("control_deadline_invalid")


@dataclass(frozen=True, slots=True)
class ClockReading:
    """Paired UTC and monotonic observations in the original process."""

    utc: datetime
    monotonic: float

    def __post_init__(self):
        _check(type(self.utc) is datetime and self.utc.tzinfo is UTC)
        _check(type(self.monotonic) is float and isfinite(self.monotonic) and self.monotonic >= 0)


class ControlDeadline:
    """One owner's time calculation, without acquisition, renewal or holder checks."""

    __slots__ = ("_end", "_last", "_pid", "_thread")

    def __init__(
        self,
        *,
        intent: ControlLaunchIntent,
        authority: bytes,
        original_end: ClockReading,
        job_end: ClockReading,
        context_start: ClockReading,
        lease_start: ClockReading,
    ):
        _check(
            all(
                type(point) is ClockReading
                for point in (original_end, job_end, context_start, lease_start)
            )
        )
        _check(
            context_start.utc <= lease_start.utc
            and context_start.monotonic <= lease_start.monotonic
        )
        try:
            attempt = _joined_control_attempt(intent, authority)["attempt"]
            _check(timestamp(attempt["created_at"]) <= lease_start.utc)
            utc_end = min(
                timestamp(attempt["expires_at"]),
                original_end.utc,
                job_end.utc,
                context_start.utc + timedelta(seconds=60),
                lease_start.utc + timedelta(seconds=30),
            )
        except (ValueError, OverflowError):
            raise ControlDeadlineError("control_deadline_invalid") from None
        # Anchor even an earlier wall-clock expiry to elapsed time. Never recompute
        # the original budget from a subsequent observation or a renewed Lease.
        elapsed_end = min(
            original_end.monotonic,
            job_end.monotonic,
            context_start.monotonic + (utc_end - context_start.utc).total_seconds(),
            lease_start.monotonic + (utc_end - lease_start.utc).total_seconds(),
        )
        _check(utc_end > lease_start.utc and elapsed_end > lease_start.monotonic)
        self._end = ClockReading(utc_end, elapsed_end)
        self._last: ClockReading | None = lease_start
        self._pid = getpid()
        self._thread = current_thread()

    def __reduce_ex__(self, protocol):
        raise TypeError("control_deadline_is_local")

    def remaining(self, now: ClockReading) -> float:
        """Reject rollback or expiry on either clock permanently for this window."""
        _check(self._pid == getpid() and self._thread is current_thread())
        last, self._last = self._last, None
        if last is None or type(now) is not ClockReading:
            raise ControlDeadlineError("control_deadline_invalid")
        _check(now.utc >= last.utc and now.monotonic >= last.monotonic)
        seconds = min(
            (self._end.utc - now.utc).total_seconds(), self._end.monotonic - now.monotonic
        )
        _check(seconds > 0)
        self._last = now
        return seconds
