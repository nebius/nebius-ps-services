"""One fixed child with retained cleanup custody; no trusted resource authority."""

from __future__ import annotations

import os
import select
import signal
import subprocess
import sys
import time
from contextlib import suppress
from threading import Event, Lock

from ._resource_measurement_protocol import OUTPUT_LIMIT, parse_result, request, require
from .resource_measurements import MeasurementUnavailable


class MeasurementCleanupPending(RuntimeError):
    """The caller must retain this exact owner and retry cleanup, not measurement."""

    def __init__(self, owner):
        super().__init__("cgroup_measurement_cleanup_pending")
        self.owner = owner


class CgroupMeasurementProcess:
    """Caller-owned, one-shot process custody; deadline does not bound OS spawn."""

    def __init__(self, directory, *, expected_identity, max_duration_ms=250):
        self._input = request(directory, expected_identity, max_duration_ms)
        self._expected = expected_identity
        self._duration = max_duration_ms
        self._child = None
        self._used = False
        self._spawn_failed = False
        self._quiet = True
        self._lock = Lock()

    @property
    def quiescent(self):
        return self._quiet

    def _group_present(self):
        if self._child is None:
            return self._used and not self._spawn_failed
        self._child.poll()  # Reap the direct child before checking its session group.
        try:
            os.killpg(self._child.pid, 0)
        except ProcessLookupError:
            return False
        return True

    def _close_pipes(self):
        if self._child is not None:
            for stream in (self._child.stdin, self._child.stdout, self._child.stderr):
                if stream is not None:
                    stream.close()

    def stop(self, *, cleanup_timeout_ms=500):
        """Retry bounded cleanup only; retain all remaining custody when unknown."""
        if not self._lock.acquire(blocking=False):
            return False
        try:
            return self._stop(cleanup_timeout_ms=cleanup_timeout_ms)
        finally:
            self._lock.release()

    def _stop(self, *, cleanup_timeout_ms=500):
        require(type(cleanup_timeout_ms) is int and 1 <= cleanup_timeout_ms <= 1000)
        if self._quiet:
            return True
        deadline = time.monotonic() + cleanup_timeout_ms / 1000
        try:
            if self._child is None:
                self._quiet = self._spawn_failed
                return self._quiet
            for sig, until in (
                (signal.SIGTERM, min(deadline, time.monotonic() + cleanup_timeout_ms / 2000)),
                (signal.SIGKILL, deadline),
            ):
                if not self._group_present():
                    break
                with suppress(ProcessLookupError):
                    os.killpg(self._child.pid, sig)
                while self._group_present() and time.monotonic() < until:
                    time.sleep(min(0.005, max(0, until - time.monotonic())))
            self._quiet = not self._group_present() and self._child.poll() is not None
            if self._quiet:
                self._close_pipes()
        except OSError:
            self._quiet = False
        return self._quiet

    @staticmethod
    def _check(deadline, cancel_event):
        if cancel_event is not None and cancel_event.is_set():
            raise MeasurementUnavailable("cgroup_measurement_cancelled")
        if time.monotonic_ns() >= deadline:
            raise MeasurementUnavailable("cgroup_measurement_deadline")

    def _exchange(self, deadline, cancel_event):
        child = self._child
        streams = [child.stdout, child.stderr]
        for stream in (child.stdin, *streams):
            os.set_blocking(stream.fileno(), False)
        pending = memoryview(self._input)
        result, total = bytearray(), 0
        while True:
            self._check(deadline, cancel_event)
            readers, writers, _ = select.select(
                streams,
                [child.stdin] if pending else [],
                [],
                min(0.01, max(0, (deadline - time.monotonic_ns()) / 1e9)),
            )
            if writers:
                try:
                    sent = os.write(child.stdin.fileno(), pending[:4096])
                except BlockingIOError:
                    sent = 0
                pending = pending[sent:]
                if not pending:
                    child.stdin.close()
            for stream in readers:
                try:
                    chunk = os.read(stream.fileno(), 4096)
                except BlockingIOError:
                    continue
                if not chunk:
                    streams.remove(stream)
                    continue
                total += len(chunk)
                require(total <= OUTPUT_LIMIT)
                if stream is child.stdout:
                    result.extend(chunk)
            code = child.poll()
            if code is not None and not streams:
                require(code == 0 and not pending)
                return bytes(result)

    def capture(self, *, timeout_ms=1000, cancel_event=None):
        """Return only validated, unqualified measurements after confirmed cleanup.

        Spawn and uninterruptible kernel IO are not physically time-bounded.
        Timeout bounds result admission after spawn returns. Cleanup has its own
        finite budget; an unresolved child stays owned through the exception.
        """
        if not self._lock.acquire(blocking=False):
            raise MeasurementUnavailable("cgroup_measurement_busy")
        try:
            return self._capture(timeout_ms=timeout_ms, cancel_event=cancel_event)
        finally:
            self._lock.release()

    def _capture(self, *, timeout_ms, cancel_event):
        require(not self._used)
        require(type(timeout_ms) is int and 1 <= timeout_ms <= 5000)
        require(cancel_event is None or type(cancel_event) is Event)
        started = time.monotonic_ns()
        deadline = started + timeout_ms * 1_000_000
        self._check(deadline, cancel_event)
        self._used, self._quiet = True, False
        result = None
        failure = "cgroup_measurement_unavailable"
        try:
            try:
                self._child = subprocess.Popen(
                    (sys.executable, "-I", "-B", "-m", "ai_support._resource_measurement_child"),
                    cwd="/",
                    env={},
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    close_fds=True,
                    start_new_session=True,
                )
            except OSError:
                self._spawn_failed = True
                raise
            raw = self._exchange(deadline, cancel_event)
            self._check(deadline, cancel_event)
            result = parse_result(raw, self._expected, started, time.monotonic_ns(), self._duration)
            self._check(deadline, cancel_event)
        except MeasurementUnavailable as error:
            result = None
            failure = str(error)
        except (OSError, ValueError):
            result = None
        finally:
            if not self._stop():
                raise MeasurementCleanupPending(self) from None
        if result is None:
            raise MeasurementUnavailable(failure)
        self._check(deadline, cancel_event)
        return result
