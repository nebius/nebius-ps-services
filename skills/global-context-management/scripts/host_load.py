#!/usr/bin/env python3
"""Measure host CPU headroom and defer new heavy admission during short spikes."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import selectors
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import host_memory

METHOD = "host_cpu_utilization_v1"
CPU_LIMIT_PERCENT = 80.0
MAX_AGE_SECONDS = 60
RECOVERY_SECONDS = 60.0
SAMPLE_SECONDS = 1.0
PROBE_TIMEOUT_SECONDS = 3.0
MAX_PROBE_BYTES = 65536
HOST_METHODS = {"darwin": "darwin_reclaimable_estimate", "linux": "linux_memavailable"}
CPU_METHODS = {"darwin": "darwin_top_interval", "linux": "linux_proc_stat_delta"}
TOP_COMMAND = ("/usr/bin/top", "-c", "n", "-F", "-R", "-l", "2", "-s", "1", "-n", "0")
PROBE_ENV = {"LC_ALL": "C", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}


class MeasurementError(ValueError):
    """Native details never escape the fixed unknown-result boundary."""


class DeadlineReached(MeasurementError):
    """The same recovery deadline cannot be extended by another sample."""


def _fresh(value: object) -> bool:
    if type(value) is not str or len(value) > 64:
        return False
    try:
        age = (datetime.now(UTC) - datetime.fromisoformat(value)).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return False
    return 0 <= age <= MAX_AGE_SECONDS


def _number(value: object, maximum: float) -> bool:
    try:
        return type(value) in {int, float} and math.isfinite(value) and 0 <= value <= maximum
    except OverflowError:
        return False


def _host_visible(memory: object, method: str) -> bool:
    return (type(memory) is dict
            and memory.get("status") in ("normal", "warning")
            and memory.get("method") == method
            and type(memory.get("available_bytes")) is int
            and host_memory.STOP_BYTES < memory["available_bytes"] <= 2**60
            and _fresh(memory.get("observed_at")))


def admits(observation: object) -> bool:
    """Pure, nonblocking validation; labels alone cannot authorize admission."""
    if type(observation) is not dict:
        return False
    method = observation.get("measurement_method")
    platform = next((key for key, value in CPU_METHODS.items() if method == value), None)
    if platform is None:
        return False
    memory = {"status": observation.get("host_status"), "method": observation.get("host_method"),
              "available_bytes": observation.get("host_available_bytes"),
              "observed_at": observation.get("host_observed_at")}
    recovery = observation.get("recovery_required")
    healthy = observation.get("healthy_windows")
    cpus = observation.get("logical_cpus")
    utilization = observation.get("cpu_utilization_percent")
    window = observation.get("window_seconds")
    return (observation.get("status") == "normal" and observation.get("method") == METHOD
            and _fresh(observation.get("observed_at")) and _host_visible(memory, HOST_METHODS[platform])
            and type(cpus) is int and 0 < cpus <= 2**20
            and _number(utilization, 100) and utilization <= CPU_LIMIT_PERCENT
            and type(observation.get("cpu_limit_percent")) is float
            and observation["cpu_limit_percent"] == CPU_LIMIT_PERCENT
            and _number(window, PROBE_TIMEOUT_SECONDS) and window >= SAMPLE_SECONDS
            and type(recovery) is bool and type(healthy) is int
            and healthy == (2 if recovery else 1))


def _ascii(raw: object) -> str:
    if (type(raw) is not str or len(raw) > MAX_PROBE_BYTES or not raw.isascii()
            or any(ord(char) == 127 or ord(char) < 32 and char not in "\n\r\t" for char in raw)):
        raise MeasurementError("invalid native text")
    return raw


def parse_darwin(raw: str) -> float:
    """Use the second complete interval, never top's since-boot first row."""
    rows = [line for line in _ascii(raw).splitlines() if line.lstrip().startswith("CPU usage")]
    if len(rows) != 2:
        raise MeasurementError("invalid native CPU rows")
    number = r"([0-9]{1,3})\.([0-9]{1,2})"
    values = []
    for row in rows:
        match = re.fullmatch(r"CPU usage: " + number + r"% user, " + number
                             + r"% sys, " + number + r"% idle\s*", row)
        if match is None:
            raise MeasurementError("invalid native CPU row")
        # Apple's globalstats.c prints an integer hundredths part without
        # zero-padding: native "16.8" denotes 16.08%, not decimal 16.80%.
        fields = match.groups()
        percentages = tuple(int(whole) * 100 + int(part)
                            for whole, part in zip(fields[::2], fields[1::2]))
        if not all(0 <= value <= 10000 for value in percentages):
            raise MeasurementError("invalid native CPU percentage")
        values.append(percentages)
    # The initial row is outside the selected interval. Only the second row
    # supplies the authoritative utilization and total for this observation.
    # Selected hundredths truncate independently; retain the small tolerance.
    if abs(sum(values[1]) - 10000) > 5:
        raise MeasurementError("invalid native CPU total")
    return (10000 - values[1][2]) / 100


def parse_linux(raw: str) -> tuple[int, ...]:
    rows = [line for line in _ascii(raw).splitlines() if re.match(r"\s*cpu(?:\s|$)", line)]
    if len(rows) != 1 or not rows[0].startswith("cpu "):
        raise MeasurementError("invalid aggregate CPU row")
    fields = rows[0].split()[1:]
    if not 8 <= len(fields) <= 10 or any(not re.fullmatch(r"[0-9]{1,20}", value) for value in fields):
        raise MeasurementError("invalid CPU counters")
    counters = tuple(int(value) for value in fields)
    if any(value > 2**64 - 1 for value in counters):
        raise MeasurementError("invalid CPU counter bound")
    return counters


def linux_utilization(before: tuple[int, ...], after: tuple[int, ...]) -> float:
    if (type(before) is not tuple or type(after) is not tuple or len(before) != len(after)
            or not 8 <= len(before) <= 10
            or any(type(value) is not int or not 0 <= value <= 2**64 - 1 for value in (*before, *after))
            or any(new < old for old, new in zip(before, after))):
        # Linux iowait can regress. Clamping it would manufacture headroom.
        raise MeasurementError("invalid CPU counter change")
    delta = tuple(new - old for old, new in zip(before[:8], after[:8]))
    total = sum(delta)
    if not total:
        raise MeasurementError("empty CPU interval")
    # user/nice include guest/guest_nice. Steal is unavailable capacity.
    return 100 * (total - delta[3] - delta[4]) / total


def _clock():
    previous = None

    def tick():
        nonlocal previous
        value = time.monotonic()
        if not _number(value, 2**53) or previous is not None and value < previous:
            raise MeasurementError("invalid monotonic clock")
        previous = value
        return value

    return tick


def _top(clock, deadline: float | None) -> str:
    started = clock()
    if deadline is not None and deadline - started < SAMPLE_SECONDS:
        raise DeadlineReached("insufficient complete CPU window")
    end = started + PROBE_TIMEOUT_SECONDS
    if deadline is not None:
        end = min(end, deadline)
    output = bytearray()
    child = None
    deferred_signals = {signal.SIGINT, signal.SIGTERM}
    try:
        # Preserve the caller's handlers and mask. Pending cancellation is
        # delivered only once the returned child is inside this ownership guard.
        previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, deferred_signals)
        try:
            child = subprocess.Popen(TOP_COMMAND, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=PROBE_ENV, close_fds=True)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            selector.register(child.stderr, selectors.EVENT_READ)
            while selector.get_map():
                remaining = end - clock()
                if remaining <= 0:
                    if deadline is not None and clock() >= deadline:
                        raise DeadlineReached("CPU recovery expired")
                    raise MeasurementError("native CPU probe expired")
                for key, _ in selector.select(remaining):
                    data = os.read(key.fileobj.fileno(), min(4096, MAX_PROBE_BYTES + 1 - len(output)))
                    if not data:
                        selector.unregister(key.fileobj)
                    elif key.fileobj is child.stderr:
                        raise MeasurementError("native CPU diagnostic")
                    else:
                        output.extend(data)
                        if len(output) > MAX_PROBE_BYTES:
                            raise MeasurementError("oversized native CPU probe")
            remaining = end - clock()
            if remaining <= 0:
                if deadline is not None and clock() >= deadline:
                    raise DeadlineReached("CPU recovery expired")
                raise MeasurementError("native CPU probe expired")
            if child.wait(timeout=remaining):
                raise MeasurementError("native CPU probe failed")
        return output.decode("ascii", errors="strict")
    finally:
        # Only this direct owned probe is stopped/reaped, never a workload.
        if child is not None:
            previous_mask = signal.pthread_sigmask(signal.SIG_BLOCK, deferred_signals)
            try:
                try:
                    if child.poll() is None:
                        child.kill()
                    child.wait(timeout=2)
                finally:
                    try:
                        child.stdout.close()
                    finally:
                        child.stderr.close()
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, previous_mask)


def _proc_stat() -> str:
    with Path("/proc/stat").open("rb") as stream:
        # The aggregate is the first line; per-CPU/interrupt tails may be large.
        raw = stream.readline(MAX_PROBE_BYTES + 1)
    if len(raw) > MAX_PROBE_BYTES or not raw.endswith(b"\n"):
        raise MeasurementError("incomplete or oversized CPU counters")
    return raw.decode("ascii", errors="strict")


def _measure(clock, deadline: float | None) -> tuple[float, float]:
    started = clock()
    if deadline is not None and deadline - started < SAMPLE_SECONDS:
        raise DeadlineReached("insufficient complete CPU window")
    if sys.platform == "darwin":
        utilization = parse_darwin(_top(clock, deadline))
    else:
        before = parse_linux(_proc_stat())
        time.sleep(SAMPLE_SECONDS)
        utilization = linux_utilization(before, parse_linux(_proc_stat()))
    completed = clock()
    if deadline is not None and completed >= deadline:
        raise DeadlineReached("CPU recovery expired")
    elapsed = completed - started
    if not SAMPLE_SECONDS <= elapsed <= PROBE_TIMEOUT_SECONDS:
        raise MeasurementError("invalid CPU interval duration")
    return utilization, elapsed


def _cpu_count() -> int:
    if "PYTHON_CPU_COUNT" in os.environ or "cpu_count" in sys._xoptions:
        raise MeasurementError("overridden CPU count")
    count = os.cpu_count()
    if type(count) is not int or not 0 < count <= 2**20:
        raise MeasurementError("invalid CPU count")
    return count


def sample(memory: dict) -> dict:
    """Wait locally after a spike; never admit at/after the fixed 60s deadline.

    In-flight bounded native/memory probes and cleanup may finish after expiry.
    A sampled interval never proves continuous pressure between observations.
    """
    def unknown():
        return {"status": "unknown", "observed_at": datetime.now(UTC).isoformat(),
                "reason": "host_cpu_measurement_unavailable"}

    if sys.platform not in HOST_METHODS:
        return unknown()
    clock = _clock()
    deadline = None
    latest = None
    healthy = 0
    try:
        cpus = _cpu_count()
        while True:
            if not _host_visible(memory, HOST_METHODS[sys.platform]) or _cpu_count() != cpus:
                return unknown()
            if deadline is not None and clock() >= deadline:
                return {**latest, "status": "busy", "reason": "cpu_recovery_deadline"}
            utilization, elapsed = _measure(clock, deadline)
            measured_at = datetime.now(UTC).isoformat()
            completed = clock()
            if not _number(utilization, 100) or not _number(elapsed, PROBE_TIMEOUT_SECONDS) or elapsed < SAMPLE_SECONDS:
                return unknown()
            if utilization > CPU_LIMIT_PERCENT and deadline is None:
                deadline = completed + RECOVERY_SECONDS
            # Refresh even after the first healthy window: the final memory
            # observation must not inherit the pre-window timestamp.
            memory = host_memory.sample()
            if not _host_visible(memory, HOST_METHODS[sys.platform]) or _cpu_count() != cpus:
                return unknown()
            finished = clock()
            latest = {"status": "busy", "method": METHOD, "observed_at": measured_at,
                      "host_observed_at": memory["observed_at"], "host_method": memory["method"],
                      "host_status": memory["status"], "host_available_bytes": memory["available_bytes"],
                      "logical_cpus": cpus, "cpu_utilization_percent": utilization,
                      "cpu_limit_percent": CPU_LIMIT_PERCENT, "measurement_method": CPU_METHODS[sys.platform],
                      "window_seconds": elapsed, "recovery_required": deadline is not None,
                      "healthy_windows": healthy}
            if deadline is not None and finished >= deadline:
                return {**latest, "reason": "cpu_recovery_deadline"}
            healthy = healthy + 1 if utilization <= CPU_LIMIT_PERCENT else 0
            latest["healthy_windows"] = healthy
            if healthy == (2 if deadline is not None else 1):
                latest["status"] = "normal"
                return latest if admits(latest) else unknown()
    except DeadlineReached:
        return {**latest, "status": "busy", "reason": "cpu_recovery_deadline"} if latest is not None else unknown()
    except Exception:  # noqa: BLE001 - fail closed at the native diagnostic boundary.
        return unknown()


def _cancel(*_args):
    raise KeyboardInterrupt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("command", choices=["snapshot"])
    parser.parse_args(argv)
    previous = signal.signal(signal.SIGTERM, _cancel)
    try:
        observation = sample(host_memory.sample())
        print(json.dumps(observation, sort_keys=True))
        return 0 if admits(observation) else 75
    except KeyboardInterrupt:
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    raise SystemExit(main())
