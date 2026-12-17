"""Explicit, bounded shutdown for local Codex installation from a terminal."""
from __future__ import annotations

import ctypes
from dataclasses import dataclass, replace
import errno
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from plugin_migration import is_native_host, process_column, require_quiescence
from plugin_native import InstallError


@dataclass(frozen=True)
class Process:
    pid: int
    ppid: int
    uid: int
    state: str
    executable: str
    birth: tuple = ()

    def same_process(self, other):
        # Parent changes are expected when the native daemon exits.
        return (self.pid, self.uid, self.executable, self.birth) == (
            other.pid, other.uid, other.executable, other.birth)


def process_birth(pid):
    """Kernel start identity, not ps's second-resolution display timestamp."""
    try:
        if sys.platform == "linux":
            data = Path(f"/proc/{pid}/stat").read_text()
            fields = data[data.rindex(")") + 2:].split()
            return (int(fields[19]),)
        if sys.platform == "darwin":
            class BsdInfo(ctypes.Structure):
                _fields_ = ([(name, ctypes.c_uint32) for name in (
                    "flags", "status", "xstatus", "pid", "ppid", "uid", "gid",
                    "ruid", "rgid", "svuid", "svgid", "reserved")]
                    + [("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32)]
                    + [(name, ctypes.c_uint32) for name in ("nfiles", "pgid", "jobc", "tdev", "tpgid")]
                    + [("nice", ctypes.c_int32), ("seconds", ctypes.c_uint64), ("microseconds", ctypes.c_uint64)])

            lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
            probe = lib.proc_pidinfo
            probe.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
            probe.restype = ctypes.c_int
            info = BsdInfo()
            count = probe(pid, 3, 1, ctypes.byref(info), ctypes.sizeof(info))
            if count <= 0 and ctypes.get_errno() == errno.ESRCH:
                return None
            if count != ctypes.sizeof(info) or info.pid != pid:
                raise ValueError("Incomplete process identity")
            return (info.seconds, info.microseconds)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, IndexError) as exc:
        raise InstallError("FORCE_IDENTITY_UNKNOWN", "Cannot establish process start identity; no signal sent") from exc
    raise InstallError("FORCE_UNSUPPORTED", "Forced shutdown supports macOS and Linux only")


class ProcessOps:
    def arguments(self):
        return process_column("args")

    def snapshot(self, pid=None):
        command = ["ps", "-ww", *( ["-ax"] if pid is None else ["-p", str(pid)]),
                   "-o", "pid=,ppid=,uid=,stat=,comm="]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=10,
                                    env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.SubprocessError) as exc:
            raise InstallError("FORCE_IDENTITY_UNKNOWN", "Cannot inspect shutdown process identities") from exc
        if pid is not None and result.returncode == 1 and not result.stdout.strip():
            return {}
        if result.returncode:
            raise InstallError("FORCE_IDENTITY_UNKNOWN", "Cannot inspect shutdown process identities")
        rows = {}
        for line in result.stdout.splitlines():
            if not line.strip():
                continue
            fields = line.lstrip().split(None, 4)
            if (len(fields) != 5 or any(not field.isascii() or not field.isdecimal() for field in fields[:3])
                    or int(fields[0]) <= 0 or int(fields[0]) in rows or not fields[4].strip()):
                raise InstallError("FORCE_IDENTITY_UNKNOWN", "Ambiguous shutdown process observation")
            row = Process(*map(int, fields[:3]), fields[3], fields[4])
            rows[row.pid] = row
        if pid is not None and rows and set(rows) != {pid}:
            raise InstallError("FORCE_IDENTITY_UNKNOWN", "Unexpected process returned for selected PID")
        if pid is None and not rows:
            raise InstallError("FORCE_IDENTITY_UNKNOWN", "Empty shutdown process observation")
        return rows

    def identify(self, row):
        before = process_birth(row.pid)
        current = self.snapshot(row.pid).get(row.pid)
        after = process_birth(row.pid)
        if before is None or current is None or after is None:
            return None
        if before != after or (row.uid, row.executable) != (current.uid, current.executable):
            raise InstallError("FORCE_PROCESS_CHANGED", "A selected process changed; rerun after reviewing active work")
        return replace(current, birth=after)

    def current(self, target):
        row = self.snapshot(target.pid).get(target.pid)
        if row is None or "Z" in row.state:
            return None
        current = self.identify(row)
        if current is None:
            return None
        if not target.same_process(current):
            raise InstallError("FORCE_PROCESS_CHANGED", "A selected process identity changed; no further signals sent")
        return current

    def send(self, target, sig):
        if self.current(target) is None:
            return False
        try:
            os.kill(target.pid, sig)
        except ProcessLookupError:
            return False
        except OSError as exc:
            raise InstallError("FORCE_SIGNAL_FAILED", "Cannot stop a selected process; installation did not continue") from exc
        return True

    def stop_daemon(self, native):
        try:
            result = subprocess.run(["codex", "app-server", "daemon", "stop"], env=native.env,
                                    capture_output=True, text=True, timeout=30)
            data = json.loads(result.stdout)
            if result.returncode or not isinstance(data, dict) or data.get("status") not in ("stopped", "notRunning"):
                raise ValueError("Unconfirmed daemon stop")
            return data["status"]
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise InstallError("FORCE_DAEMON_UNCONFIRMED", "Native daemon stop failed or is unconfirmed; inspect native state before retrying") from exc

    def sleep(self, seconds):
        time.sleep(seconds)

    def clock(self):
        return time.monotonic()


def shutdown_plan(ops, paths, *, pid=None, uid=None):
    if sys.platform not in {"darwin", "linux"}:
        raise InstallError("FORCE_UNSUPPORTED", "Forced shutdown supports macOS and Linux only")
    pid = os.getpid() if pid is None else pid
    uid = os.getuid() if uid is None else uid
    rows = ops.snapshot()
    ancestors = set()
    cursor = pid
    while cursor > 1:
        if cursor in ancestors or cursor not in rows:
            raise InstallError("FORCE_CONTEXT_UNKNOWN", "Cannot establish installer ancestry; use an external terminal")
        ancestors.add(cursor)
        cursor = rows[cursor].ppid
    hosts = {p for p, row in rows.items() if "Z" not in row.state and is_native_host(p, row.executable, "codex")}
    if hosts & ancestors:
        raise InstallError("FORCE_REQUIRES_TERMINAL", "Run --force from an external terminal after leaving this Codex session; it cannot terminate its own host")
    if any(rows[p].uid != uid for p in hosts):
        raise InstallError("FORCE_FOREIGN_PROCESS", "Another user's Codex process blocks migration; force cannot stop it")
    selected = set(hosts)
    while True:
        children = {p for p, row in rows.items() if row.ppid in selected and row.uid == uid and "Z" not in row.state}
        if children <= selected:
            break
        selected |= children
    if selected & ancestors:
        raise InstallError("FORCE_REQUIRES_TERMINAL", "The installer must run outside the selected Codex process tree")
    arguments = ops.arguments()
    if any(p not in selected and any(str(path) in args for path in paths) for p, args in arguments.items()):
        raise InstallError("FORCE_UNOWNED_PROCESS", "A copied-runtime command has no proven Codex ancestry; stop it through its owning session")
    def depth(p):
        seen = set()
        while p in selected:
            if p in seen:
                raise InstallError("FORCE_CONTEXT_UNKNOWN", "A selected process ancestry is cyclic")
            seen.add(p)
            p = rows[p].ppid
        return len(seen)

    plan = []
    for p in sorted(selected, key=lambda p: (depth(p), p)):
        identified = ops.identify(rows[p])
        if identified is not None:
            if identified.ppid != rows[p].ppid:
                raise InstallError("FORCE_PROCESS_CHANGED", "Process ancestry changed during shutdown planning; rerun")
            plan.append(identified)
    return plan


def force_shutdown(native, paths, report, *, ops=None):
    ops = ops or ProcessOps()
    targets = shutdown_plan(ops, paths)
    report.update(status="stopping", selected_processes=len(targets), term_sent=0, kill_sent=0)
    print(f"Force shutdown: stopping the managed daemon and {len(targets)} selected Codex processes/jobs. Active work will be interrupted.",
          file=sys.stderr, flush=True)
    report["daemon"] = ops.stop_daemon(native)
    for target in reversed(targets):
        report["term_sent"] += int(ops.send(target, signal.SIGTERM))
    deadline = ops.clock() + 5
    remaining = targets
    while remaining and ops.clock() < deadline:
        remaining = [target for target in remaining if ops.current(target) is not None]
        if remaining:
            ops.sleep(min(0.2, max(0, deadline - ops.clock())))
    for target in remaining:
        report["kill_sent"] += int(ops.send(target, signal.SIGKILL))
    deadline = ops.clock() + 5
    while remaining and ops.clock() < deadline:
        remaining = [target for target in remaining if ops.current(target) is not None]
        if remaining:
            ops.sleep(min(0.2, max(0, deadline - ops.clock())))
    if remaining:
        raise InstallError("FORCE_SHUTDOWN_INCOMPLETE", "Selected processes remain; installation did not continue")
    require_quiescence("codex", paths)
    report["status"] = "quiescent"
