"""Private bounded cgroup file measurements; no trusted observation or authority."""

from __future__ import annotations

import os
import re
import stat
import time
from dataclasses import dataclass, field
from threading import Event

_MAX_FILE_BYTES = 16 * 1024
_MAX_INTEGER = 2**64 - 1
_KEY = re.compile(r"[a-z][a-z0-9_.]{0,63}")
_INTEGER = re.compile(r"0|[1-9][0-9]{0,19}")
_SETTINGS = ("cgroup.type", "memory.max", "cpu.max", "cpuset.cpus.effective", "pids.max")
_TABLES = {
    "memory.events": {"low", "high", "max", "oom", "oom_kill"},
    "memory.stat": {"anon", "file", "kernel", "shmem"},
    "cpu.stat": {
        "usage_usec",
        "user_usec",
        "system_usec",
        "nr_periods",
        "nr_throttled",
        "throttled_usec",
    },
    "pids.events": {"max"},
    "cgroup.events": {"populated", "frozen"},
}
_COUNTERS = {
    "memory.events": _TABLES["memory.events"] | {"oom_group_kill"},
    "cpu.stat": _TABLES["cpu.stat"] | {"nr_bursts", "burst_usec"},
    "pids.events": {"max"},
}


class MeasurementUnavailable(ValueError):
    """A content-free capture failure; it supplies no healthy fallback."""


@dataclass(frozen=True, slots=True, repr=False)
class CgroupMeasurements:
    directory_identity: tuple[int, int]
    started_ns: int
    completed_ns: int
    memory_bytes: int
    memory_limit_bytes: int | None
    pids: int
    pid_limit: int | None
    cpu_quota_usec: int | None
    cpu_period_usec: int
    cpu_ranges: tuple[tuple[int, int], ...]
    settings: tuple[tuple[str, str], ...]
    tables: tuple[tuple[str, tuple[tuple[str, int], ...]], ...]
    completeness: str = field(default="partial", init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class CgroupCounterDeltas:
    elapsed_ns: int
    counters: tuple[tuple[str, tuple[tuple[str, int], ...]], ...]
    completeness: str = field(default="partial", init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


def _require(condition):
    if not condition:
        raise MeasurementUnavailable("cgroup_measurement_unavailable")


def _integer(value):
    _require(_INTEGER.fullmatch(value) is not None)
    result = int(value)
    _require(result <= _MAX_INTEGER)
    return result


def _limit(value):
    return None if value == "max" else _integer(value)


def _table(value, required):
    rows = value.splitlines()
    _require(0 < len(rows) <= 256)
    result = {}
    for row in rows:
        parts = row.split(" ")
        _require(len(parts) == 2 and _KEY.fullmatch(parts[0]) is not None)
        key, number = parts
        _require(key not in result)
        result[key] = _integer(number)
    _require(required <= result.keys())
    return tuple(sorted(result.items()))


def _cpu_ranges(value):
    _require(bool(value) and len(value) <= 4096)
    result = []
    previous = -1
    for piece in value.split(","):
        pair = piece.split("-")
        _require(1 <= len(pair) <= 2)
        start = _integer(pair[0])
        end = _integer(pair[-1])
        _require(previous < start <= end <= 65535 and len(result) < 1024)
        result.append((start, end))
        previous = end
    return tuple(result)


def _identity(descriptor):
    info = os.fstat(descriptor)
    return info.st_dev, info.st_ino


class _Capture:
    def __init__(self, duration_ms, cancel_event):
        self.started = time.monotonic_ns()
        self.deadline = self.started + duration_ms * 1_000_000
        self.cancel_event = cancel_event

    def check(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise MeasurementUnavailable("cgroup_measurement_cancelled")
        if time.monotonic_ns() >= self.deadline:
            raise MeasurementUnavailable("cgroup_measurement_deadline")

    def open_directory(self, path):
        self.check()
        _require(type(path) is str and 0 < len(path) <= 4096 and path.startswith("/"))
        parts = path.split("/")[1:]
        _require(0 < len(parts) <= 64)
        _require(all(part not in ("", ".", "..") and "\0" not in part for part in parts))
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        descriptor = os.open("/", flags)
        try:
            for part in parts:
                self.check()
                child = os.open(part, flags, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            self.check()
            return descriptor
        except BaseException:
            os.close(descriptor)
            raise

    def read(self, directory, name):
        self.check()
        descriptor = os.open(
            name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory
        )
        try:
            before = os.fstat(descriptor)
            _require(stat.S_ISREG(before.st_mode))
            chunks = []
            remaining = _MAX_FILE_BYTES + 1
            while remaining:
                self.check()
                chunk = os.read(descriptor, remaining)
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            _require(0 < len(raw) <= _MAX_FILE_BYTES)
            current = os.stat(name, dir_fd=directory, follow_symlinks=False)
            _require((current.st_dev, current.st_ino) == (before.st_dev, before.st_ino))
            _require(stat.S_ISREG(current.st_mode))
            self.check()
            value = raw.decode("ascii")
            _require(value.endswith("\n") and "\r" not in value and "\0" not in value)
            return value[:-1]
        finally:
            os.close(descriptor)


def read_cgroup_measurements(
    directory: str,
    *,
    expected_identity: tuple[int, int],
    max_duration_ms: int = 250,
    cancel_event: Event | None = None,
) -> CgroupMeasurements:
    """Read selected files, not filesystem provenance or sandbox/ancestor coverage.

    The caller must be a future protected observer owner before these values can
    support trusted observations. A matching device/inode tuple is only an IO pin.
    Even kernel files are sequential measurements, never an atomic snapshot.
    Deadline/cancellation checks are cooperative between operations; blocking
    filesystem IO requires an independent owner's stronger custody/timeout path.
    """
    _require(type(max_duration_ms) is int and 1 <= max_duration_ms <= 1000)
    _require(
        type(expected_identity) is tuple
        and len(expected_identity) == 2
        and all(type(n) is int and n >= 0 for n in expected_identity)
    )
    capture = _Capture(max_duration_ms, cancel_event)
    try:
        return _read(directory, expected_identity, capture)
    except MeasurementUnavailable:
        raise
    except (OSError, UnicodeError, ValueError):
        pass
    # Do not retain a pathname-bearing exception as the raised error's context.
    raise MeasurementUnavailable("cgroup_measurement_unavailable")


def _read(path, expected, capture):
    directory = capture.open_directory(path)
    try:
        _require(_identity(directory) == expected)
        settings = tuple((name, capture.read(directory, name)) for name in _SETTINGS)
        values = dict(settings)
        _require(values["cgroup.type"] == "domain")
        memory_limit = _limit(values["memory.max"])
        pid_limit = _limit(values["pids.max"])
        cpu = values["cpu.max"].split(" ")
        _require(len(cpu) == 2)
        quota, period = _limit(cpu[0]), _integer(cpu[1])
        _require(period > 0 and (quota is None or quota > 0))
        ranges = _cpu_ranges(values["cpuset.cpus.effective"])
        memory = _integer(capture.read(directory, "memory.current"))
        pids = _integer(capture.read(directory, "pids.current"))
        tables = tuple(
            (name, _table(capture.read(directory, name), keys)) for name, keys in _TABLES.items()
        )
        events = dict(dict(tables)["cgroup.events"])
        _require(events["populated"] in (0, 1) and events["frozen"] in (0, 1))
        # Enforcement settings are stable across capture, not just at entry.
        _require(settings == tuple((name, capture.read(directory, name)) for name in _SETTINGS))
        reopened = capture.open_directory(path)
        try:
            _require(_identity(reopened) == _identity(directory) == expected)
        finally:
            os.close(reopened)
        capture.check()
        return CgroupMeasurements(
            expected,
            capture.started,
            time.monotonic_ns(),
            memory,
            memory_limit,
            pids,
            pid_limit,
            quota,
            period,
            ranges,
            settings,
            tables,
        )
    finally:
        os.close(directory)


def compare_cgroup_counters(previous: CgroupMeasurements, current: CgroupMeasurements):
    """Compare documented counters only; gauges, memory.stat and state stay raw."""
    _require(type(previous) is CgroupMeasurements and type(current) is CgroupMeasurements)
    _require(previous.directory_identity == current.directory_identity)
    _require(previous.settings == current.settings)
    _require(
        previous.started_ns < previous.completed_ns <= current.started_ns < current.completed_ns
    )
    before, after = dict(previous.tables), dict(current.tables)
    deltas = []
    for name, known_counters in _COUNTERS.items():
        old, new = dict(before[name]), dict(after[name])
        _require(old.keys() == new.keys())
        selected = sorted(known_counters & old.keys())
        _require(all(new[key] >= old[key] for key in selected))
        deltas.append((name, tuple((key, new[key] - old[key]) for key in selected)))
    return CgroupCounterDeltas(current.started_ns - previous.started_ns, tuple(deltas))
