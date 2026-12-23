"""Fixed Linux self-capture with descriptor custody, never execution authority.

The monotonic deadline limits result admission, not uninterruptible kernel I/O.
No descriptors, mutable observations, or user-selected paths are exported.
"""

import asyncio
import ctypes
import os
import re
import select
import stat
import sys
import sysconfig
import threading
import time
from datetime import UTC, datetime
from hashlib import sha256

from .execution_capture_records import (
    NAMESPACES,
    ExecutionCaptureError,
    _decimal,
    _encode_capture,
    _fail,
    _memberships,
    _process,
    _python,
    _require,
    _timestamp,
    _uuid,
    check_execution_capture_correspondence,
    decode_execution_capture,
    decode_execution_challenge,
)

__all__ = [
    "ExecutionCaptureError",
    "open_execution_capture",
    "check_execution_capture_correspondence",
]
_PROC_MAGIC = 0x9FA0
_NS_MAGIC = 0x6E736673


class _StatFS(ctypes.Structure):
    # Linux x86-64 LP64 statfs ABI; no platform-generic structure guessing.
    _fields_ = [
        ("type", ctypes.c_long),
        ("bsize", ctypes.c_long),
        ("blocks", ctypes.c_ulong),
        ("bfree", ctypes.c_ulong),
        ("bavail", ctypes.c_ulong),
        ("files", ctypes.c_ulong),
        ("ffree", ctypes.c_ulong),
        ("fsid", ctypes.c_int * 2),
        ("namelen", ctypes.c_long),
        ("frsize", ctypes.c_long),
        ("flags", ctypes.c_long),
        ("spare", ctypes.c_long * 4),
    ]


def _require_filesystem(fd, expected):
    _require(
        ctypes.sizeof(ctypes.c_long) == 8
        and ctypes.sizeof(ctypes.c_void_p) == 8
        and ctypes.sizeof(_StatFS) == 120,
        "capture_platform",
    )
    try:
        library = ctypes.CDLL(None, use_errno=True)
        function = library.fstatfs
        function.argtypes = [ctypes.c_int, ctypes.POINTER(_StatFS)]
        function.restype = ctypes.c_int
        result = _StatFS()
        _require(function(fd, ctypes.byref(result)) == 0, "capture_unavailable")
    except (OSError, AttributeError):
        _fail("capture_unavailable")
    _require(result.type == expected, "capture_unavailable")


def _actual_python():
    try:
        version = sys.version_info
        _require(
            sys.platform == "linux"
            and os.uname().machine == "x86_64"
            and sys.byteorder == "little",
            "capture_platform",
        )
        _require(
            type(version.major) is int
            and type(version.minor) is int
            and type(version.micro) is int
            and (version.major, version.minor) == (3, 12)
            and version.micro >= 0
            and type(version.releaselevel) is str
            and version.releaselevel == "final"
            and type(version.serial) is int
            and version.serial == 0,
            "capture_platform",
        )
        flags = (sys.flags.isolated, sys.flags.no_site)
        _require(all(type(flag) is int and flag in (0, 1) for flag in flags), "capture_platform")
        value = {
            "implementation": sys.implementation.name,
            "version": f"{version.major}.{version.minor}.{version.micro}",
            "cache_tag": sys.implementation.cache_tag,
            "soabi": sysconfig.get_config_var("SOABI"),
            "isolated": bool(flags[0]),
            "no_site": bool(flags[1]),
        }
        _python(value)
        _require(hasattr(os, "pidfd_open") and hasattr(select, "poll"), "capture_platform")
        return value
    except (ValueError, TypeError, AttributeError, OverflowError, OSError):
        _fail("capture_platform")


def _loop():
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def _interruption(error):
    if isinstance(error, BaseException) and (
        not isinstance(error, Exception)
        or isinstance(error, ExecutionCaptureError)
        and error.code == "gateway_execution_capture_cancelled"
    ):
        return error
    return None


def _cleanup_note(interruption):
    code = "gateway_execution_capture_cleanup"
    if code not in getattr(interruption, "__notes__", ()):
        # Use the base implementation, not a caller-overridden add_note method.
        BaseException.add_note(interruption, code)


def _stat_start(raw, pid):
    _require(type(raw) is bytes and 0 < len(raw) <= 4096 and b"\0" not in raw)
    _require(raw.startswith(str(pid).encode("ascii") + b" (") and raw.endswith(b"\n"))
    end = raw.rfind(b") ")
    _require(end >= len(str(pid)) + 2)
    fields = raw[end + 2 :].split()
    _require(len(fields) >= 20 and len(fields[0]) == 1 and fields[0] in b"RSDZTWtXxKWPIN")
    _require(all(re.fullmatch(rb"-?(0|[1-9][0-9]*)", field) is not None for field in fields[1:]))
    try:
        return _decimal(fields[19].decode("ascii"), positive=True)
    except UnicodeError:
        _fail()


def _cgroups(raw):
    _require(type(raw) is bytes and len(raw) <= 16384, "record_bounds")
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeError:
        _fail()
    if not text:
        return []
    _require(text.endswith("\n"))
    rows = []
    for line in text[:-1].split("\n"):
        parts = line.split(":", 2)
        _require(len(parts) == 3 and re.fullmatch(r"0|[1-9][0-9]{0,9}", parts[0]) is not None)
        controllers = parts[1].split(",") if parts[1] else []
        rows.append(
            {"hierarchy_id": int(parts[0]), "controllers": sorted(controllers), "path": parts[2]}
        )
    rows.sort(key=lambda row: (row["hierarchy_id"], row["controllers"], row["path"]))
    _memberships(rows)
    return rows


class _ExecutionCaptureOwner:
    __slots__ = (
        "_identity",
        "_pid",
        "_thread",
        "_loop",
        "_cancel",
        "_start",
        "_deadline",
        "_challenge",
        "_python",
        "_fds",
        "_root",
        "_proc",
        "_pidfd",
        "_namespaces",
        "_initial",
        "_entered",
        "_closed",
    )

    def __init__(self, challenge_bytes, cancel_event, max_duration_ms):
        self._identity = self
        self._pid = os.getpid()
        self._thread = threading.current_thread()
        self._loop = _loop()
        self._start = time.monotonic_ns()
        self._deadline = self._start + max_duration_ms * 1_000_000
        self._cancel = cancel_event
        self._fds = []
        self._entered = self._closed = False
        self._challenge = decode_execution_challenge(challenge_bytes)
        self._python = None
        self._initial = None
        self._namespaces = []
        self._root = self._proc = self._pidfd = None

    def __repr__(self):
        return "_ExecutionCaptureOwner(<redacted>)"

    def __copy__(self):
        _fail("capture_owner")

    def __deepcopy__(self, memo):
        _fail("capture_owner")

    def __reduce_ex__(self, protocol):
        _fail("capture_owner")

    def _custody(self):
        # PID must be checked before a lock, thread/loop query, or FD operation.
        _require(os.getpid() == self._pid, "capture_owner")
        _require(
            self._identity is self
            and threading.current_thread() is self._thread
            and _loop() is self._loop,
            "capture_owner",
        )

    def _guard(self):
        self._custody()
        _require(not self._closed, "capture_closed")
        _require(not self._cancel.is_set(), "capture_cancelled")
        _require(time.monotonic_ns() < self._deadline, "capture_deadline")

    def _own(self, fd):
        self._fds.append(fd)
        return fd

    def _cleanup_custody(self, interruption):
        try:
            self._custody()
        except ExecutionCaptureError:
            if interruption is None:
                raise
        else:
            return
        _cleanup_note(interruption)
        # Re-raise outside the cleanup handler without replacing the original
        # exception's explicit cause. No foreign descriptor was used.
        raise interruption

    def _close(self, incoming=None):
        interruption = _interruption(incoming)
        self._cleanup_custody(interruption)
        self._closed = True
        failed = False
        while self._fds:
            fd = self._fds.pop()
            try:
                os.close(fd)
            except BaseException as exc:
                # On Linux a failed close must not be retried against a reused FD.
                # An interrupt cannot abandon the remaining owned descriptors.
                failed = True
                if interruption is None:
                    interruption = _interruption(exc)
        if interruption is not None:
            if failed:
                _cleanup_note(interruption)
            if interruption is not incoming:
                raise interruption
            return
        if failed:
            _fail("capture_cleanup")

    def _temporary_close(self, fd, incoming=None):
        interruption = _interruption(incoming)
        self._cleanup_custody(interruption)
        self._fds.remove(fd)
        try:
            os.close(fd)
        except BaseException as exc:
            if interruption is None:
                interruption = _interruption(exc)
        else:
            return
        if interruption is not None:
            _cleanup_note(interruption)
            if interruption is not incoming:
                raise interruption
            return
        _fail("capture_cleanup")

    def _read(self, parent, name, maximum):
        self._guard()
        fd = self._own(os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=parent))
        failure = None
        try:
            _require_filesystem(fd, _PROC_MAGIC)
            _require(stat.S_ISREG(os.fstat(fd).st_mode), "capture_unavailable")
            content = bytearray()
            while len(content) <= maximum:
                self._guard()
                chunk = os.read(fd, maximum + 1 - len(content))
                self._guard()
                if not chunk:
                    break
                content.extend(chunk)
            _require(len(content) <= maximum, "record_bounds")
            return bytes(content)
        except BaseException as exc:
            failure = exc
            raise
        finally:
            self._temporary_close(fd, failure)

    def _namespace(self, name, *, retain=False):
        self._guard()
        fd = self._own(os.open("ns/" + name, os.O_RDONLY | os.O_CLOEXEC, dir_fd=self._proc))
        failure = None
        try:
            _require_filesystem(fd, _NS_MAGIC)
            info = os.fstat(fd)
            row = {"name": name, "device": str(info.st_dev), "inode": str(info.st_ino)}
            self._guard()
            if retain:
                self._namespaces.append(fd)
            return row
        except BaseException as exc:
            failure = exc
            raise
        finally:
            if not retain or fd not in self._namespaces:
                self._temporary_close(fd, failure)

    def _observe(self, *, retain=False):
        self._guard()
        poller = select.poll()
        poller.register(self._pidfd, select.POLLIN | select.POLLHUP | select.POLLERR)
        _require(not poller.poll(0), "capture_changed")
        start = _stat_start(self._read(self._proc, "stat", 4096), self._pid)
        boot = self._read(self._root, "sys/kernel/random/boot_id", 128)
        try:
            _require(boot.endswith(b"\n") and boot.count(b"\n") == 1)
            boot_id = _uuid(boot[:-1].decode("ascii"))
        except UnicodeError:
            _fail()
        namespaces = [self._namespace(name, retain=retain) for name in NAMESPACES]
        groups = _cgroups(self._read(self._proc, "cgroup", 16384))
        value = {
            "pid": self._pid,
            "start_ticks": start,
            "host_boot_id": boot_id,
            "namespaces": namespaces,
            "cgroup_memberships": groups,
        }
        _process(value)
        self._guard()
        return value

    def __enter__(self):
        self._guard()
        _require(not self._entered, "capture_owner")
        self._entered = True
        try:
            self._python = _actual_python()
            self._guard()
            self._pidfd = self._own(os.pidfd_open(self._pid, 0))
            self._guard()
            self._root = self._own(
                os.open("/proc", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
            )
            _require_filesystem(self._root, _PROC_MAGIC)
            self._guard()
            # A proc mount from an ancestor PID namespace must not turn our
            # namespace-local PID into observations of a different process.
            _require(
                os.readlink("self", dir_fd=self._root) == str(self._pid),
                "capture_unavailable",
            )
            self._guard()
            self._proc = self._own(
                os.open(
                    str(self._pid),
                    os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW,
                    dir_fd=self._root,
                )
            )
            _require_filesystem(self._proc, _PROC_MAGIC)
            self._initial = self._observe(retain=True)
            self.recheck()
            return self
        except BaseException as exc:
            self._close(exc)
            if isinstance(exc, (OSError, AttributeError)):
                _fail("capture_unavailable")
            raise

    def recheck(self) -> None:
        self._guard()
        _require(self._entered, "capture_owner")
        try:
            _require(self._observe() == self._initial, "capture_changed")
            _require(_actual_python() == self._python, "capture_changed")
            self._guard()
        except OSError:
            _fail("capture_unavailable")

    def snapshot(self) -> bytes:
        self._guard()
        _require(self._entered, "capture_owner")
        try:
            return self._snapshot()
        except OSError:
            _fail("capture_unavailable")

    def _snapshot(self):
        started = datetime.now(UTC)
        tick = time.monotonic_ns()
        self.recheck()
        observed = self._observe()
        _require(observed == self._initial, "capture_changed")
        self.recheck()
        finished = datetime.now(UTC)
        elapsed = time.monotonic_ns() - tick
        _require(
            self._challenge.issued_at <= started <= finished < self._challenge.expires_at,
            "capture_correspondence",
        )
        value = {
            "schema_version": 1,
            "kind": "gateway_execution_process_capture",
            "challenge_sha256": self._challenge.challenge_sha256,
            "process_profile_sha256": self._challenge.process_profile_sha256,
            "process": observed,
            "python": dict(self._python),
            "started_at": _timestamp(started),
            "finished_at": _timestamp(finished),
            "elapsed_ns": str(elapsed),
            "authority_granted": False,
            "runtime_qualified": False,
        }
        value["capture_sha256"] = sha256(_encode_capture(value)).hexdigest()
        raw = _encode_capture(value)
        decode_execution_capture(raw)
        self._guard()
        return raw

    def __exit__(self, exc_type, exc, traceback):
        self._close(exc)
        return False


def open_execution_capture(
    challenge_bytes: bytes, *, cancel_event: threading.Event, max_duration_ms: int = 250
) -> _ExecutionCaptureOwner:
    _require(type(cancel_event) is threading.Event)
    _require(type(max_duration_ms) is int and 1 <= max_duration_ms <= 1000)
    return _ExecutionCaptureOwner(challenge_bytes, cancel_event, max_duration_ms)
