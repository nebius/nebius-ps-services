"""Unqualified SLICE-008 native-fixture supervisor proposal.

Only the future coordinator-owned driver may call this module. No import-time
effects, product imports, automatic retries, acceptance decisions or CLI exist.
Darwin process observation and sandbox inheritance require native qualification.
The probe is the session/group leader; ordinary children inherit its group.
No process may daemonize, change its group, or reap another owner's children.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import resource
import selectors
import signal
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

OUTPUT_LIMIT = 65_536
REPORT_LIMIT = 1_024
TICK = 0.05
PRODUCT_CANCEL_GRACE = 5.0
FIXTURE_RECOVERY_GRACE = 5.0
FIXTURE_TERM_GRACE = 1.0
_CASE = re.compile(r"[A-Z][A-Z0-9-]{0,63}\Z")
_OUTCOMES = frozenset(
    {
        "returned",
        "trust_key",
        "trust_identity",
        "byte_digest",
        "signature",
        "json_shape",
        "verifier_unavailable",
        "cancelled_reaped",
        "unexpected_exception",
        "missing_interface",
        "setup_error",
        "setup_inconclusive",
        "product_cleanup_timeout",
        "input_mutated",
        "cleanup_failed",
    }
)
# Unreconciled leases deliberately keep strong Popen references. No destructor
# or context manager silently reaps a leader or turns recovery into a pass.
_LIVE: dict[int, Lease] = {}
_ADMISSION = threading.Lock()


class ProtocolError(RuntimeError):
    """Fixed, non-sensitive error; never include child input or diagnostics."""

    def __init__(self) -> None:
        super().__init__("probe_protocol")


class _Stop(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class ProbeSpec:
    python: Path = field(repr=False)
    probe: Path = field(repr=False)
    probe_sha256: str
    runtime_root: Path = field(repr=False)
    case_id: str


@dataclass(frozen=True)
class Trial:
    """Frozen before fixture recovery; `reported` is never acceptance."""

    reason: str
    report: Mapping[str, object] | None
    output_bytes: int


@dataclass(frozen=True)
class Result:
    trial: Trial
    cleanup: str  # reconciled | unreconciled | no_process
    lease: Lease | None = field(default=None, repr=False, compare=False)


@dataclass
class Lease:
    """Outer-only native custody. Never serialize the process or its args."""

    leader: subprocess.Popen | None = field(repr=False)
    control: int = field(repr=False)
    selector: selectors.BaseSelector = field(repr=False)
    streams: dict[int, str] = field(default_factory=dict, repr=False)
    files: dict[int, object] = field(default_factory=dict, repr=False)
    query: subprocess.Popen | None = field(default=None, repr=False)
    query_data: bytearray = field(default_factory=bytearray, repr=False)
    query_stderr_bytes: int = 0
    query_eof: set[str] = field(default_factory=set, repr=False)
    report_data: bytearray = field(default_factory=bytearray, repr=False)
    report: Mapping[str, object] | None = None
    report_invalid: bool = False
    report_at: float | None = None
    hello_at: float | None = None
    cancel_at: float | None = None
    status_bytes: int = 0
    cancellation_status_seen: bool = False
    external_cancel: bool = False
    cancel_sent: bool = False
    released: bool = False
    started: bool = False
    leader_reaped: bool = False
    identity_uncertain: bool = False
    output_bytes: int = 0
    eof: set[str] = field(default_factory=set)
    fixture_recovery: bool = False
    fixture_signals_sent: bool = False
    frozen: Trial | None = None
    last_members: tuple[tuple[int, str], ...] = ()
    observation_at: float = 0.0
    observation_started: float = 0.0
    query_started: float = 0.0
    released_at: float | None = None

    @property
    def pgid(self) -> int:
        assert self.leader is not None
        return self.leader.pid


def _report(raw: bytes, case_id: str) -> Mapping[str, object]:
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ProtocolError()
            value[key] = item
        return value

    try:
        if not raw.endswith(b"\n") or len(raw) > REPORT_LIMIT:
            raise ProtocolError()
        value = json.loads(raw, object_pairs_hook=unique)
        if (
            type(value) is not dict
            or set(value)
            != {"case_id", "product_outcome", "native_spawn_count", "cleanup_completed"}
            or value["case_id"] != case_id
            or type(value["product_outcome"]) is not str
            or value["product_outcome"] not in _OUTCOMES
            or type(value["native_spawn_count"]) is not int
            or not 0 <= value["native_spawn_count"] <= OUTPUT_LIMIT
            or type(value["cleanup_completed"]) is not bool
        ):
            raise ProtocolError()
        return MappingProxyType(value)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ProtocolError() from None


def _sandbox(root: Path) -> str:
    # No shell; reject SBPL string escapes rather than invent quoting semantics.
    path = str(root)
    if any(ord(c) < 32 or c in '\\"' for c in path):
        raise ProtocolError()
    return (
        "(version 1)(allow default)(deny network*)(deny file-write*)"
        f'(allow file-write* (subpath "{path}") (literal "/dev/null"))'
    )


def _spec(spec: ProbeSpec) -> tuple[Path, Path, Path]:
    if sys.platform != "darwin" or signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise _Stop("platform_prerequisite")
    if not _CASE.fullmatch(spec.case_id) or not re.fullmatch(r"[0-9a-f]{64}", spec.probe_sha256):
        raise _Stop("probe_binding")
    root = spec.runtime_root.resolve(strict=True)
    if root != spec.runtime_root or stat.S_IMODE(root.stat().st_mode) != 0o700:
        raise _Stop("runtime_root_binding")
    if not root.is_dir() or root.stat().st_uid != os.getuid():
        raise _Stop("runtime_root_binding")
    for child in (root / "tmp", root / "cache", root / "corpus"):
        if child.is_symlink() or not child.is_dir() or child.stat().st_uid != os.getuid():
            raise _Stop("runtime_root_binding")
    python, probe = spec.python.resolve(strict=True), spec.probe.resolve(strict=True)
    if not python.is_file() or not probe.is_file():
        raise _Stop("probe_binding")
    if (
        probe.stat().st_size > 1_048_576
        or hashlib.sha256(probe.read_bytes()).hexdigest() != spec.probe_sha256
    ):
        raise _Stop("probe_binding")
    return python, probe, root


def _register(lease: Lease, fd: int, name: str, file_object=None) -> None:
    os.set_blocking(fd, False)
    lease.selector.register(fd, selectors.EVENT_READ, name)
    lease.streams[fd] = name
    if file_object is not None:
        lease.files[fd] = file_object


def _close_fd(lease: Lease, fd: int) -> None:
    lease.selector.unregister(fd)
    lease.streams.pop(fd)
    file_object = lease.files.pop(fd, None)
    if file_object is None:
        os.close(fd)
    else:
        file_object.close()


def _send(lease: Lease, command: bytes) -> None:
    # At most three one-byte control messages; no unbounded writer or payload.
    if len(command) != 1 or os.write(lease.control, command) != 1:
        raise _Stop("control_channel")


def _launch(spec: ProbeSpec) -> Lease:
    python, probe, root = _spec(spec)
    descriptors = set()
    leader = None
    lease = None
    try:
        control_r, control_w = os.pipe()
        descriptors.update((control_r, control_w))
        status_r, status_w = os.pipe()
        descriptors.update((status_r, status_w))
        report_r, report_w = os.pipe()
        descriptors.update((report_r, report_w))
        lease = Lease(None, control_w, selectors.DefaultSelector())
        argv = [
            "/usr/bin/sandbox-exec",
            "-p",
            _sandbox(root),
            str(python),
            "-I",
            "-B",
            "-u",
            str(probe),
            "--case-id",
            spec.case_id,
            "--runtime-root",
            str(root),
            "--control-fd",
            str(control_r),
            "--status-fd",
            str(status_w),
            "--report-fd",
            str(report_w),
        ]
        env = {
            "PATH": "/usr/bin:/bin",
            "LANG": "C",
            "LC_ALL": "C",
            "TZ": "UTC",
            "TMPDIR": str(root / "tmp"),
            "XDG_CACHE_HOME": str(root / "cache"),
            "OPENSSL_CONF": "/dev/null",
        }
        leader = subprocess.Popen(
            argv,
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            pass_fds=(control_r, status_w, report_w),
            close_fds=True,
            start_new_session=True,
        )
        # Strong custody is established before setup can throw or G can be sent.
        lease.leader = leader
        _LIVE[leader.pid] = lease
        os.set_blocking(control_w, False)
        for fd in (control_r, status_w, report_w):
            os.close(fd)
            descriptors.remove(fd)
        for fd, name, file_object in (
            (status_r, "status", None),
            (report_r, "report", None),
            (leader.stdout.fileno(), "stdout", leader.stdout),
            (leader.stderr.fileno(), "stderr", leader.stderr),
        ):
            _register(lease, fd, name, file_object)
            descriptors.discard(fd)
        descriptors.discard(control_w)
        return lease
    except BaseException:
        # run_probe retrieves the registered lease and owns recovery. Do not
        # drop a successfully spawned handle or reap it in a constructor.
        raise _Stop("probe_startup") from None
    finally:
        for fd in descriptors:
            if leader is not None and lease is not None and fd == lease.control:
                continue
            with suppress(OSError):
                os.close(fd)
        if leader is None and lease is not None:
            lease.selector.close()


def _tick(lease: Lease, case_id: str, cancel: threading.Event) -> None:
    if cancel.is_set() and not lease.external_cancel and not lease.fixture_recovery:
        lease.external_cancel = True
        if lease.cancel_at is None:
            lease.cancel_at = time.monotonic()
        _send(lease, b"C")
        lease.cancel_sent = True
    for key, _ in lease.selector.select(TICK):
        chunk = os.read(key.fd, OUTPUT_LIMIT)
        name = key.data
        if not chunk:
            _close_fd(lease, key.fd)
            if name.startswith("query_"):
                lease.query_eof.add(name)
            else:
                lease.eof.add(name)
                if name == "report" and not lease.fixture_recovery:
                    try:
                        lease.report = _report(bytes(lease.report_data), case_id)
                    except BaseException:
                        lease.report_invalid = True
                        lease.report_data.clear()
                        raise
                    lease.report_at = time.monotonic()
                    lease.report_data.clear()
            continue
        if name in {"stdout", "stderr"}:
            lease.output_bytes += len(chunk)
            # Contents are neither retained nor hashed, decoded or logged.
            if lease.output_bytes > OUTPUT_LIMIT and not lease.fixture_recovery:
                raise _Stop("probe_output_limit")
        elif name == "report":
            if not lease.fixture_recovery:
                if not lease.started:
                    lease.report_invalid = True
                    raise _Stop("effects_before_start")
                if len(lease.report_data) + len(chunk) > REPORT_LIMIT:
                    lease.report_invalid = True
                    lease.report_data.clear()
                    raise _Stop("probe_protocol")
                lease.report_data.extend(chunk)
        elif name == "status":
            if not lease.fixture_recovery:
                lease.status_bytes += len(chunk)
                if lease.status_bytes > 2:
                    raise _Stop("probe_protocol")
                for byte in chunk:
                    if byte == ord("H") and lease.hello_at is None:
                        lease.hello_at = time.monotonic()
                    elif (
                        byte == ord("C")
                        and lease.hello_at is not None
                        and not lease.cancellation_status_seen
                    ):
                        if lease.cancel_at is None:
                            lease.cancel_at = time.monotonic()
                        lease.cancellation_status_seen = True
                    else:
                        raise _Stop("probe_protocol")
        elif name == "query_stdout":
            if len(lease.query_data) + len(chunk) > OUTPUT_LIMIT:
                raise _Stop("membership_unavailable")
            lease.query_data.extend(chunk)
        elif name == "query_stderr":
            lease.query_stderr_bytes += len(chunk)
            if lease.query_stderr_bytes > OUTPUT_LIMIT:
                raise _Stop("membership_unavailable")
    if (
        not lease.fixture_recovery
        and lease.cancel_at is not None
        and (lease.report is None or lease.external_cancel)
        and time.monotonic() - lease.cancel_at > PRODUCT_CANCEL_GRACE
    ):
        raise _Stop("product_cleanup_timeout")


def _start_query(lease: Lease) -> None:
    if lease.query is not None or time.monotonic() - lease.query_started < 0.1:
        return
    lease.query_data.clear()
    lease.query_stderr_bytes = 0
    lease.query_eof.clear()
    # Reuse the existing Darwin driver primitive; requalify this exact parser.
    # It selects an exact PGID, never a name, command text or guessed PID family.
    lease.query_started = time.monotonic()
    process = subprocess.Popen(
        ["/bin/ps", "-o", "pid=,pgid=,stat=", "-g", str(lease.pgid)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"},
        close_fds=True,
    )
    lease.query = process  # A separate exact direct child, not a new session.
    _register(lease, process.stdout.fileno(), "query_stdout", process.stdout)
    _register(lease, process.stderr.fileno(), "query_stderr", process.stderr)


def _query_result(lease: Lease) -> tuple[tuple[int, str], ...] | None:
    process = lease.query
    if process is None or lease.query_eof != {"query_stdout", "query_stderr"}:
        return None
    code = process.poll()  # Only the independent ps child; never the leader.
    if code is None:
        return None
    lease.query = None
    if code not in (0, 1) or lease.query_stderr_bytes or (code == 1 and lease.query_data.strip()):
        raise _Stop("membership_unavailable")
    rows = []
    for line in lease.query_data.splitlines():
        fields = line.split()
        if (
            len(fields) != 3
            or not fields[0].isdigit()
            or not fields[1].isdigit()
            or int(fields[0]) <= 0
            or int(fields[1]) != lease.pgid
            or re.fullmatch(rb"(?:[A-Za-z+<>-]+|\?[<N]?X?E?V?L?s?\+?)", fields[2]) is None
        ):
            raise _Stop("membership_unavailable")
        rows.append((int(fields[0]), fields[2].decode("ascii")))
    if len({pid for pid, _ in rows}) != len(rows):
        raise _Stop("membership_unavailable")
    lease.last_members = tuple(sorted(rows))
    lease.observation_at = time.monotonic()
    lease.observation_started = lease.query_started
    lease.query_data.clear()
    return lease.last_members


def _sole_leader(lease: Lease, members: tuple[tuple[int, str], ...]) -> bool:
    return len(members) == 1 and members[0][0] == lease.pgid


def _retire(lease: Lease) -> bool:
    """Call only after a fresh snapshot proves the only member is the zombie leader."""
    if lease.leader_reaped:
        return True
    if not _sole_leader(lease, lease.last_members) or not lease.last_members[0][1].startswith("Z"):
        return False
    try:
        lease.leader.wait(timeout=0)
    finally:
        # A wait interruption must never permit another group signal after reap.
        lease.leader_reaped = lease.leader.returncode is not None
    return lease.leader_reaped


def _absent(lease: Lease) -> bool:
    if not lease.leader_reaped or lease.query is not None:
        return False
    try:
        os.killpg(lease.pgid, 0)  # Observation only; never signal after leader reap.
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False  # Includes possible reuse: fail closed without signalling it.


def _release_resources(lease: Lease) -> None:
    for fd in tuple(lease.streams):
        _close_fd(lease, fd)
    lease.selector.close()
    os.close(lease.control)
    # Also close any pipe created before a partial registration failure.
    for process in (lease.leader,):
        for name in ("stdout", "stderr"):
            pipe = getattr(process, name)
            if pipe is not None:
                pipe.close()
    _LIVE.pop(lease.pgid, None)


def _stop_query(lease: Lease, deadline: float) -> bool:
    process = lease.query
    if process is None:
        return True
    try:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=max(0.0, deadline - time.monotonic()))
        for fd, name in tuple(lease.streams.items()):
            if name.startswith("query_"):
                _close_fd(lease, fd)
        for pipe in (process.stdout, process.stderr):
            pipe.close()
        lease.query = None
        lease.query_data.clear()
        lease.query_eof.clear()
        return True
    except BaseException:
        return False  # Keep the exact helper handle in the same lease.


def _group_signal(lease: Lease, signum: int) -> None:
    if lease.identity_uncertain or lease.leader_reaped or lease.leader.returncode is not None:
        raise _Stop("leader_custody_lost")
    try:
        os.killpg(lease.pgid, signum)
        lease.fixture_signals_sent = True
    except ProcessLookupError:
        pass


def _recover(lease: Lease, case_id: str) -> bool:
    """Observe exact custody before signalling; preserve the frozen failure."""
    if lease.frozen is None:
        raise ProtocolError()
    # The first cancellation deadline still precedes fixture recovery, including
    # explicit later recover() calls. A signal refusal cannot shorten that grace.
    _await_pending_cancellation(lease, case_id)
    lease.fixture_recovery = True
    started = time.monotonic()
    deadline = started + FIXTURE_RECOVERY_GRACE
    term_at = None
    kill_attempted = False
    quiet = threading.Event()
    try:
        if not _stop_query(lease, deadline):
            raise _Stop("membership_unavailable")
        if lease.identity_uncertain:
            raise _Stop("leader_custody_lost")
        while time.monotonic() < deadline:
            _start_query(lease)
            _tick(lease, case_id, quiet)
            members = _query_result(lease)
            if time.monotonic() >= deadline:
                break  # Observation latency consumes the original recovery budget.
            if members is None:
                continue  # No observation is not permission to signal or reap.
            if not lease.leader_reaped:
                if lease.identity_uncertain or lease.leader.returncode is not None:
                    raise _Stop("leader_custody_lost")
                if not any(pid == lease.pgid for pid, _ in members):
                    lease.identity_uncertain = True
                    raise _Stop("leader_custody_lost")
                if _sole_leader(lease, members) and members[0][1].startswith("Z"):
                    # Darwin may refuse killpg for a group containing only a
                    # zombie. The fresh exact snapshot authorizes its owner reap.
                    if time.monotonic() >= deadline:
                        break
                    _retire(lease)
                else:
                    signum = None
                    if term_at is None:
                        term_at = time.monotonic()
                        signum = signal.SIGTERM
                    elif not kill_attempted and time.monotonic() - term_at >= FIXTURE_TERM_GRACE:
                        kill_attempted = True
                        signum = signal.SIGKILL
                    if signum is not None:
                        if time.monotonic() >= deadline:
                            break
                        try:
                            _group_signal(lease, signum)
                        except PermissionError:
                            # A live-to-zombie race may refuse signalling. Keep
                            # custody and reobserve under this SAME deadline.
                            # EPERM itself proves neither absence nor success.
                            continue
            if _absent(lease) and {"stdout", "stderr", "report", "status"} <= lease.eof:
                if time.monotonic() >= deadline:
                    break  # Keep the lease if even retirement/absence used the remainder.
                _release_resources(lease)
                return True
    except BaseException:
        # Observation/identity failures preserve the failed Trial and custody.
        pass
    # Resolve only the exact observer helper within the original recovery bound.
    # Never blindly signal after an unavailable/invalid membership observation.
    with suppress(BaseException):
        _stop_query(lease, deadline)
    return False


def _cooperative_discard(lease: Lease, case_id: str, remaining: float) -> None:
    """Drain after failure without re-triggering its output/protocol exception.

    Only a complete, still-valid terminal report may shorten cancellation grace.
    A damaged report never becomes valid by dropping its offending suffix. This
    observer neither signals nor waits/reaps native processes, starts queries,
    releases the leader, or changes the already frozen failing Trial.
    """
    for key, _ in lease.selector.select(min(TICK, max(0.0, remaining))):
        name = key.data
        try:
            chunk = os.read(key.fd, OUTPUT_LIMIT)
        except BlockingIOError:
            continue
        except OSError:
            if name == "report":
                lease.report_invalid = True
                lease.report_data.clear()
            _close_fd(lease, key.fd)
            continue  # I/O error is not report EOF or terminal evidence.
        if not chunk:
            _close_fd(lease, key.fd)
            if name.startswith("query_"):
                lease.query_eof.add(name)
            else:
                lease.eof.add(name)
            if name == "report" and not lease.report_invalid:
                try:
                    lease.report = _report(bytes(lease.report_data), case_id)
                    lease.report_at = time.monotonic()
                except BaseException:
                    lease.report_invalid = True
                finally:
                    lease.report_data.clear()
            continue
        if name in {"stdout", "stderr"}:
            lease.output_bytes += len(chunk)  # Discard raw bytes; failure stays frozen.
        elif name == "report" and not lease.report_invalid:
            if not lease.started or len(lease.report_data) + len(chunk) > REPORT_LIMIT:
                lease.report_invalid = True
                lease.report_data.clear()
            else:
                lease.report_data.extend(chunk)
        # Status/query bytes are discarded. Existing query custody remains with
        # its owner; _recover stops/reconciles it only after this allowance.


def _await_pending_cancellation(lease: Lease, case_id: str) -> None:
    """Preserve first cancel_at + five seconds, even after a simultaneous fault."""
    if lease.cancel_at is None:
        return
    if lease.frozen is None:
        raise ProtocolError()
    deadline = lease.cancel_at + PRODUCT_CANCEL_GRACE
    while time.monotonic() < deadline:
        if lease.report is not None and not lease.report_invalid:
            return  # Terminal report is only completion evidence, never a pass.
        try:
            if lease.external_cancel and not lease.cancel_sent:
                _send(lease, b"C")
                lease.cancel_sent = True
            _cooperative_discard(lease, case_id, deadline - time.monotonic())
        except BaseException:
            # A failed pipe/parser/selector cannot accelerate fixture signalling.
            # Retain original deadline; repeated errors cannot reset the clock.
            with suppress(BaseException):
                time.sleep(min(TICK, max(0.0, deadline - time.monotonic())))


def _complete_result(lease: Lease, cancel_event: threading.Event) -> Result:
    """Final supervisor linearization, after native and FD reconciliation.

    Keep the original product report intact. An Event observed here (or by an
    earlier tick) prevents a normal reported result. A set after this final read
    is after supervisor completion and cannot rewrite the committed outcome.
    """
    if lease.frozen is None:
        raise ProtocolError()
    cancelled_now = cancel_event.is_set()
    reason = (
        "caller_cancelled_before_completion"
        if lease.external_cancel or cancelled_now
        else lease.frozen.reason
    )
    lease.frozen = Trial(reason, lease.frozen.report, lease.frozen.output_bytes)
    return Result(lease.frozen, "reconciled")


def run_probe(spec: ProbeSpec, *, cancel_event: threading.Event) -> Result:
    """Run one qualified probe; caller owns signal-to-Event forwarding.

    No generic work timeout. A cancellation announcement starts only its frozen
    product cleanup bound. A failed operation is frozen before separate recovery.
    Caller must retain any returned lease and stop dependent trials if cleanup
    is unreconciled. This function never evaluates product acceptance.
    """
    if not _ADMISSION.acquire(blocking=False):
        return Result(Trial("supervisor_busy", None, 0), "no_process")
    lease = None
    try:
        if _LIVE:
            return Result(Trial("prior_custody_unresolved", None, 0), "no_process")
        if cancel_event.is_set():
            return Result(Trial("caller_cancelled", None, 0), "no_process")
        try:
            lease = _launch(spec)
            while True:
                _tick(lease, spec.case_id, cancel_event)
                _start_query(lease)
                members = _query_result(lease)
                if members is None:
                    continue
                if lease.leader_reaped:
                    if _absent(lease) and {"stdout", "stderr", "report", "status"} <= lease.eof:
                        if lease.leader.returncode != 0:
                            raise _Stop("probe_exit")
                        _release_resources(lease)
                        return _complete_result(lease, cancel_event)
                    continue
                if not any(pid == lease.pgid for pid, _ in members) and not lease.leader_reaped:
                    lease.identity_uncertain = True
                    raise _Stop("leader_custody_lost")
                zombie = any(pid == lease.pgid and state.startswith("Z") for pid, state in members)
                if zombie and not lease.released:
                    raise _Stop("probe_exit")
                if not lease.started and lease.hello_at is not None:
                    if lease.observation_started < lease.hello_at:
                        continue
                    if not _sole_leader(lease, members):
                        raise _Stop("effects_before_start")
                    if os.getpgid(lease.pgid) != lease.pgid or os.getsid(lease.pgid) != lease.pgid:
                        raise _Stop("leader_custody_lost")
                    _send(lease, b"G")
                    lease.started = True
                if lease.report is not None and not lease.released:
                    if lease.observation_started < lease.report_at:
                        continue
                    if not lease.started or not _sole_leader(lease, members):
                        raise _Stop("descendants_at_report")
                    reason = "caller_cancelled" if lease.external_cancel else "reported"
                    lease.frozen = Trial(reason, lease.report, lease.output_bytes)
                    if not lease.report["cleanup_completed"]:
                        raise _Stop("probe_cleanup_failed")
                    _send(lease, b"R")
                    lease.released = True
                    lease.released_at = time.monotonic()
                if lease.released and zombie and lease.observation_started >= lease.released_at:
                    _retire(lease)
                    if _absent(lease) and {"stdout", "stderr", "report", "status"} <= lease.eof:
                        if lease.leader.returncode != 0:
                            raise _Stop("probe_exit")
                        _release_resources(lease)
                        return _complete_result(lease, cancel_event)
        except BaseException as error:
            # _launch registers custody before the remaining setup. Lookup
            # never searches another task; this admission gate permits one.
            lease = lease or next(iter(_LIVE.values()), None)
            reason = (
                error.code
                if isinstance(error, _Stop)
                else (
                    "interrupted"
                    if isinstance(error, (KeyboardInterrupt, SystemExit))
                    else "probe_protocol"
                )
            )
            trial = Trial(
                reason, lease.report if lease else None, lease.output_bytes if lease else 0
            )
            if lease is None:
                return Result(trial, "no_process")
            if isinstance(error, (KeyboardInterrupt, SystemExit)) or cancel_event.is_set():
                lease.external_cancel = True
                if lease.cancel_at is None:
                    lease.cancel_at = time.monotonic()
            lease.frozen = trial  # Freeze before any TERM/KILL/fixture reaping.
            cleaned = _recover(lease, spec.case_id)
            return Result(
                trial, "reconciled" if cleaned else "unreconciled", None if cleaned else lease
            )
    finally:
        _ADMISSION.release()


def recover(lease: Lease, *, case_id: str) -> Result:
    """Explicit owner recovery; never changes or upgrades the frozen trial."""
    if not _ADMISSION.acquire(blocking=False):
        raise ProtocolError()
    try:
        if (
            _LIVE.get(lease.pgid) is not lease
            or lease.frozen is None
            or not _CASE.fullmatch(case_id)
        ):
            raise ProtocolError()
        cleaned = _recover(lease, case_id)
        return Result(
            lease.frozen, "reconciled" if cleaned else "unreconciled", None if cleaned else lease
        )
    finally:
        _ADMISSION.release()


class ProbeChannel:
    """Companion used by the sole TDD author's probe, before product effects.

    Probe main supervises its product worker thread and calls poll_control at
    <=50ms intervals. Only it sets the real Event. finish waits for outer release;
    it does not kill, wait for, or reap any native product child.
    """

    def __init__(self, *, control_fd: int, status_fd: int, report_fd: int, case_id: str):
        if (
            not _CASE.fullmatch(case_id)
            or os.getpid() != os.getpgrp()
            or os.getsid(0) != os.getpid()
        ):
            raise ProtocolError()
        if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
            raise ProtocolError()
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        self.control, self.status, self.report_fd = control_fd, status_fd, report_fd
        self.case_id = case_id
        self.cancel_event = threading.Event()
        self.released = False
        self.cancel_announced = False
        self.result_sent = False
        for fd in (control_fd, status_fd, report_fd):
            os.set_inheritable(fd, False)
        os.write(self.status, b"H")
        while True:
            command = os.read(self.control, 1)
            if command == b"C":
                self.cancel_event.set()
            elif command == b"G":
                break
            else:
                raise ProtocolError()
        os.set_blocking(self.control, False)

    def announce_cancellation(self) -> None:
        self.cancel_event.set()
        if not self.cancel_announced:
            os.write(self.status, b"C")
            self.cancel_announced = True

    def poll_control(self) -> None:
        try:
            command = os.read(self.control, 1)
        except BlockingIOError:
            return
        if command == b"C":
            self.announce_cancellation()
        elif command == b"R" and self.result_sent:
            self.released = True
        else:
            raise ProtocolError()

    def finish(
        self, *, product_outcome: str, native_spawn_count: int, cleanup_completed: bool
    ) -> None:
        if self.result_sent:
            raise ProtocolError()
        value = {
            "case_id": self.case_id,
            "product_outcome": product_outcome,
            "native_spawn_count": native_spawn_count,
            "cleanup_completed": cleanup_completed,
        }
        raw = (json.dumps(value, separators=(",", ":")) + "\n").encode()
        _report(raw, self.case_id)
        if os.write(self.report_fd, raw) != len(raw):
            raise ProtocolError()
        os.close(self.report_fd)
        self.result_sent = True
        while not self.released:
            self.poll_control()
            time.sleep(TICK)
        os.close(self.status)
        os.close(self.control)
