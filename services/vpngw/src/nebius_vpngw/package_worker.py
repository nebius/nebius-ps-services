"""Transient transport for the existing HA package owner, never effect authority.

Only root can submit phases. The ordinary operation journal still admits and
records every mutation. These package-owner receipts make submission/readback
idempotent across SSH loss; they cannot authorize activation themselves.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import queue
import re
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path("/var/lib/nebius-vpngw/runtime-migration/workers")
RUN = Path("/run/nebius-vpngw")
BOOT = Path("/proc/sys/kernel/random/boot_id")
SCHEMA = "nebius-vpngw.package-worker.v1"
LIMIT = 128 * 1024 * 1024
ACTIVE = False
TRANSPORT = None
BACKEND = "handoff"

# Closed predicates only: worker stderr and arbitrary exception text may contain
# deployment data. These results are diagnostics, never authority to retry.
_FAILURES = {
    "HA package predecessor changed": "package-predecessor-changed",
    "HA resumed package authority changed": "package-resume-authority-changed",
    "HA package lacks exact apply lock": "package-apply-lock-missing",
    "HA package requires independent forwarding fence": "package-forwarding-fence-missing",
    "HA startup authority is ambiguous": "package-startup-authority-ambiguous",
    "HA product staging is unproven": "package-staging-unproven",
    "HA package writer is not stopped": "package-writer-not-stopped",
    "HA asset identity changed": "package-asset-identity-changed",
}


def observation_module():
    module = sys.modules.get("_vpngw_runtime_migration")
    if module is None:
        from . import runtime_migration as module
    return module


FAILURE_CODES = frozenset(
    (
        *_FAILURES.values(),
        "package-worker-failed",
        *("guest-" + code.replace("_", "-") for code in observation_module().OBSERVATION_CODES),
    )
)


def failure_code(error: BaseException) -> str:
    if isinstance(error, Exception):
        code = observation_module().observation_code(error)
        if code is not None:
            return "guest-" + code.replace("_", "-")
    return _FAILURES.get(str(error), "package-worker-failed")


# Redact the keyword-bearing token AND the token after it: secret values most
# often follow their label ("password hunter2", "token: v1.abc", "Bearer eyJ…").
_DETAIL_REDACTED = re.compile(
    r"(?i)\S*(key|secret|token|password|passwd|pwd|credential|bearer|authorization|psk)\S*(\s+\S+)?"
)
_DETAIL_URL_USERINFO = re.compile(r"//\S*?@")
_DETAIL_SEGMENT = re.compile(r"[A-Za-z0-9+=_-]+")


def _secret_shaped(token: str) -> bool:
    """Long digit-bearing base64/hex-like segments are values, not words."""
    for segment in re.split(r"[./]", token.strip(",;()[]{}'\"")):
        if (
            len(segment) >= 16
            and _DETAIL_SEGMENT.fullmatch(segment)
            and any(ch.isdigit() for ch in segment)
        ):
            return True
    return False


def sanitize_detail(text: str) -> str:
    """One bounded, sanitized line of failure context; never raw output."""
    first_line = text.splitlines()[0] if text else ""
    cleaned = _DETAIL_URL_USERINFO.sub("//[redacted]@", first_line)
    cleaned = _DETAIL_REDACTED.sub("[redacted]", cleaned)
    cleaned = " ".join(
        "[redacted]" if _secret_shaped(token) else token for token in cleaned.split()
    )
    return "".join(ch for ch in cleaned if ch.isprintable())[:240]


def failure_detail(error: BaseException) -> str:
    return sanitize_detail(str(error))


def settled_result(value: dict, entry: dict | None) -> dict:
    result = {"generation": value["generation"]}
    if entry and entry["state"] == "failed" and entry["result"] is not None:
        failure = entry["result"]
        if (
            not isinstance(failure, dict)
            or "failure" not in failure
            or set(failure) - {"failure", "error", "detail"}
            or failure["failure"] not in FAILURE_CODES
            or any(
                not isinstance(failure[key], str)
                or len(failure[key]) > bound
                or not failure[key].isprintable()
                for key, bound in (("error", 64), ("detail", 240))
                if key in failure
            )
        ):
            raise RuntimeError("package failure evidence is invalid")
        result.update(failure)
    return result


def package_progress(request: dict, migration: Any, *, deadline: float) -> str | None:
    """Hash admitted package progress, excluding transport/process retry counters.

    This is diagnostic evidence only. Read the canonical protected checkpoints
    and scoped installed bytes; never stage, restore or verify-with-repair here.
    """
    manifest = request["package"]["desired"]
    runtime = migration.state()
    if runtime is None or runtime["manifest"] != manifest:
        return None
    plan = runtime["plan"]
    native = migration.packages(deadline=deadline)
    migration.verify_package_progress(plan, native)
    progress: dict[str, Any] = {
        "phase": runtime["phase"],
        "step": runtime.get("package_step"),
        "native": {name: native.get(name)
                   for name in set(plan["before"]) | set(plan["desired"]) | set(plan["remove"])},
        "python": {},
    }
    if "ordinary_assets" in manifest:
        python: Any = sys.modules.get("_vpngw_python_package_recovery")
        if python is None:
            from . import python_package_recovery as python
        payload = migration.ROOT / migration.digest(plan) / "payload"
        root = python.checkpoint_root(manifest, payload)
        for name, wheel in {**manifest["dependency_wheels"],
                            manifest["wheel_name"]: manifest["wheel_sha256"]}.items():
            if time.monotonic() >= deadline:
                raise TimeoutError("package progress observation deadline expired")
            checkpoint = python.load(root / wheel, payload / name)
            inventory = {}
            for path in checkpoint["before"].keys() | checkpoint["target"].keys():
                if time.monotonic() >= deadline:
                    raise TimeoutError("package progress observation deadline expired")
                current = python.content(python.safe(Path(path), python.schemes()))
                if current not in (None, checkpoint["before"].get(path),
                                   checkpoint["target"].get(path)) and not (
                    python.matches_before(root / wheel, checkpoint, path, current)
                    or python.completed_cache(root / wheel, checkpoint, path, current)
                ):
                    raise RuntimeError("Python package progress contains foreign file contents")
                inventory[path] = current
            progress["python"][wheel] = {"state": checkpoint["state"], "inventory": inventory}
    if time.monotonic() >= deadline or migration.state() != runtime:
        raise RuntimeError("package progress changed during observation")
    return digest(progress)


def use_repair_backend() -> None:
    """Select the isolated full-repair owner in a fresh bootstrap process."""
    global ROOT, RUN, BACKEND
    if ACTIVE or TRANSPORT is not None:
        raise RuntimeError("Cannot change the owner of an active package worker")
    ROOT = Path("/var/lib/nebius-vpngw-repair/workers")
    RUN = Path("/run/nebius-vpngw-repair")
    BACKEND = "repair"


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def identity(request: dict) -> str:
    actions = {"repair-install"} if BACKEND == "repair" else {"prepare-guarded", "reserve"}
    if request.get("action") not in actions:
        raise ValueError("package worker action is invalid")
    # Transport payloads and fresh observations are not new transaction identity.
    # The original immutable package envelope and authority are always retained.
    return digest(
        {k: v for k, v in request.items() if k not in {"observed", "staged_package", "peer"}}
    )


def directory(path: Path) -> None:
    if any(parent.is_symlink() for parent in (path, *path.parents)):
        raise RuntimeError("package worker directory contains a symlink")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise RuntimeError("package worker directory is unsafe")


def read(path: Path) -> dict:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.geteuid()
            or info.st_mode & 0o077
        ):
            raise RuntimeError("package worker record is unsafe")
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise RuntimeError("package worker record exceeds limit")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise RuntimeError("package worker record is invalid")
    return value


def publish(path: Path, value: dict) -> None:
    raw = json.dumps(value, sort_keys=True).encode()
    if len(raw) > LIMIT:
        raise RuntimeError("package worker record exceeds limit")
    temporary = path.with_name(path.name + "." + os.urandom(12).hex())
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


def record(key: str) -> tuple[Path, dict]:
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("package worker identity is invalid")
    path = ROOT / key / "transport.json"
    value = read(path)
    if (
        set(value)
        != {
            "schema",
            "identity",
            "boot",
            "source",
            "generation",
            "unit",
            "requests",
            "terminal",
            "waiting",
        }
        or value["schema"] != SCHEMA
        or value["identity"] != key
        or not isinstance(value["generation"], int)
        or value["generation"] < 1
        or value["unit"] != unit(key, value["generation"])
        or not isinstance(value["requests"], dict)
        or not isinstance(value["waiting"], bool)
        or value["terminal"] not in {None, "complete", "failed"}
    ):
        raise RuntimeError("package worker record changed")
    for request_key, entry in value["requests"].items():
        if (
            set(entry) != {"request", "result", "state"}
            or request_key != digest(entry["request"])
            or entry["state"] not in {"accepted", "complete", "failed"}
            or (entry["result"] is not None and not isinstance(entry["result"], dict))
        ):
            raise RuntimeError("package phase receipt changed")
    return path, value


def unit(key: str, generation: int) -> str:
    prefix = "repair-package" if BACKEND == "repair" else "package"
    return f"nebius-vpngw-{prefix}-{key}-{generation}.service"


def address(key: str) -> str:
    return str(RUN / ("package-" + key[:32] + ".sock"))


def frame(stream: Any) -> dict:
    raw = stream.readline(LIMIT + 1)
    if len(raw) > LIMIT or not raw.endswith(b"\n"):
        raise RuntimeError("package worker frame is incomplete")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise RuntimeError("package worker frame is invalid")
    return value


def rpc(key: str, request: dict) -> dict:
    target = Path(address(key))
    info = target.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise RuntimeError("package worker socket is unsafe")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(10)
        client.connect(str(target))
        raw = json.dumps({"identity": key, **request}).encode() + b"\n"
        if len(raw) > LIMIT:
            raise ValueError("package request exceeds limit")
        client.sendall(raw)
        with client.makefile("rb") as stream:
            return frame(stream)


def unit_running(value: dict, *, deadline: float | None = None) -> bool:
    if value["boot"] != BOOT.read_text().strip():
        return False
    remaining = 10.0 if deadline is None else min(10.0, deadline - time.monotonic())
    if remaining <= 0:
        raise TimeoutError("package unit observation deadline expired")
    result = subprocess.run(
        [
            "systemctl",
            "show",
            "--all",
            value["unit"],
            "--property=LoadState,ActiveState,SubState,ControlGroup,MainPID,ControlPID,Job",
        ],
        capture_output=True,
        text=True,
        timeout=remaining,
        check=False,
    )
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("package unit observation deadline expired")
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    if set(fields) != {
        "LoadState",
        "ActiveState",
        "SubState",
        "ControlGroup",
        "MainPID",
        "ControlPID",
        "Job",
    }:
        raise RuntimeError("package unit observation is incomplete")
    if result.returncode and not (
        fields["LoadState"] == "not-found"
        and fields["ActiveState"] == "inactive"
        and fields["MainPID"] == fields["ControlPID"] == "0"
        and not fields["ControlGroup"]
        and not fields["Job"]
    ):
        raise RuntimeError("package unit observation failed")
    group = fields["ControlGroup"]
    if group:
        base = Path("/sys/fs/cgroup") / group.lstrip("/")
        if ".." in base.parts:
            raise RuntimeError("package cgroup is invalid")
        if base.exists() and any(p.read_text().strip() for p in base.rglob("cgroup.procs")):
            return True
    return bool(
        fields["Job"]
        or fields["MainPID"] != "0"
        or fields["ControlPID"] != "0"
        or fields["ActiveState"] in {"activating", "deactivating"}
    )


def status(key: str, request_key: str | None = None) -> dict:
    deadline = time.monotonic() + 20
    try:
        _path, value = record(key)
    except FileNotFoundError:
        return {"state": "NOT_SUBMITTED", "identity": key, "result": None}
    if request_key is None:
        request_key = initial(key)
    entry = value["requests"].get(request_key) if request_key else None
    if (
        value["boot"] == BOOT.read_text().strip()
        and entry
        and entry["state"] == "complete"
        and (entry["request"]["action"] != "reserve" or unit_running(value))
    ):
        if BACKEND == "repair" and unit_running(value):
            return {"state": "RUNNING_OWNED", "identity": key, "result": None}
        return {"state": "PREPARED", "identity": key, "result": entry["result"]}
    if unit_running(value):
        if entry is None and value["requests"]:
            return {"state": "NOT_SUBMITTED", "identity": key, "result": None}
        return {
            "state": "WAIT_EXTERNAL_LOCK" if value["waiting"] else "RUNNING_OWNED",
            "identity": key,
            "result": None,
        }
    request = read(ROOT / key / "request.json")
    if BACKEND == "repair":
        backend = sys.modules.get("_vpngw_repair_remote")
        if backend is None:
            from .deploy import repair_remote as backend
        assert backend is not None
        backend.recovery_admission(request)
        return {
            "state": "READY_TO_CONTINUE",
            "identity": key,
            "result": settled_result(value, entry),
        }
    if (
        entry
        and entry["request"]["action"] == "complete"
        and value["boot"] == BOOT.read_text().strip()
    ):
        handoff: Any = sys.modules.get("_vpngw_handoff_remote")
        if handoff is None:
            from .deploy import handoff_remote as handoff
        completed = handoff.completed_receipt(request, entry["request"])
        if completed is not None:
            return {"state": "PREPARED", "identity": key, "result": completed}
    operations: Any = sys.modules.get("_vpngw_ordinary_operations")
    migration: Any = sys.modules.get("_vpngw_runtime_migration")
    if operations is None or migration is None:
        from . import ordinary_operations as operations
        from . import runtime_migration as migration
    journal = operations.Journal().read()
    if journal is not None and journal["state"] != "complete":
        package = migration.state()
        if (
            package is None
            or package["operation"] != journal["id"]
            or package["manifest"] != request["package"]["desired"]
            or journal["purpose"] != "ha-handoff"
        ):
            return {"state": "BLOCKED", "identity": key, "result": None}
        manager = operations.Manager(deadline)
        if not operations.handoff_recoverable(journal, manager, inhibited_quiescence=True):
            return {"state": "RUNNING_OWNED", "identity": key, "result": None}
    result = settled_result(value, entry)
    result["progress"] = package_progress(
        request, migration, deadline=min(deadline, time.monotonic() + 15)
    )
    if record(key)[1] != value or unit_running(value, deadline=deadline):
        return {"state": "RUNNING_OWNED", "identity": key, "result": None}
    if time.monotonic() >= deadline:
        raise TimeoutError("package progress observation deadline expired")
    return {
        "state": "READY_TO_CONTINUE",
        "identity": key,
        "result": result,
    }


def lookup(request: dict) -> dict:
    key = identity(request)
    path = ROOT / key / "transport.json"
    if not path.exists() and not path.is_symlink():
        return {"state": "NOT_SUBMITTED", "identity": key, "result": None}
    return status(key, digest(read(ROOT / key / "request.json")))


def initial(key: str) -> str:
    return digest(read(ROOT / key / "request.json"))


def inspect_reservation(expected: dict) -> dict:
    key = expected["identity"]
    path = ROOT / key / "transport.json"
    if not path.exists() and not path.is_symlink():
        return {"state": "NOT_SUBMITTED", "identity": key, "result": None}
    _, value = record(key)
    request = read(ROOT / key / "request.json")
    if (
        identity(request) != key
        or value["source"] != expected["source"]
        or {k: v for k, v in request.items() if k != "staged_package"} != expected["request"]
    ):
        raise RuntimeError("package reservation readback differs")
    return status(key, initial(key))


def settled_reservation(expected: dict) -> dict:
    """Prove the original worker and every submitted request reached an outcome."""
    key = expected["identity"]
    # Reuse exact source/request admission, but PREPARED alone is insufficient:
    # it can describe an earlier phase while the worker is accepting more work.
    inspect_reservation(expected)
    _, value = record(key)
    if unit_running(value) or value["terminal"] != "complete" or any(
        item["state"] != "complete" for item in value["requests"].values()
    ):
        raise RuntimeError("Previous package worker has unsettled requests")
    return {"identity": key, "record": digest(value), "generation": value["generation"]}


def _retirement_owner(value: dict, *, require_solitary: bool = True) -> dict:
    """Bind a live, solitary worker to its exact systemd cgroup and process."""
    result = subprocess.run(
        ["systemctl", "show", "--all", value["unit"],
         "--property=ActiveState,SubState,ControlGroup,MainPID,ControlPID,Job"],
        capture_output=True, text=True, timeout=10, check=True,
    )
    fields = dict(row.split("=", 1) for row in result.stdout.splitlines() if "=" in row)
    group = "/system.slice/" + value["unit"]
    if (
        fields.get("ActiveState") != "active"
        or fields.get("SubState") != "running"
        or fields.get("ControlGroup") != group
        or fields.get("ControlPID") != "0"
        or fields.get("Job") != ""
        or not fields.get("MainPID", "").isdecimal()
        or int(fields["MainPID"]) <= 1
    ):
        raise RuntimeError("Prior handoff process authority is unavailable")
    pid = int(fields["MainPID"])
    proc = Path("/proc") / str(pid)
    expected = ["/usr/bin/python3", "-B", str(ROOT / value["identity"] / "bootstrap.py"),
                value["identity"], str(value["generation"]), value["source"]]
    if (proc / "cmdline").read_bytes().rstrip(b"\0").split(b"\0") != [
        item.encode() for item in expected
    ] or (proc / "cgroup").read_text().splitlines() != ["0::" + group]:
        raise RuntimeError("Prior handoff process identity changed")
    base = Path("/sys/fs/cgroup") / group.lstrip("/")
    members = {int(item) for path in base.rglob("cgroup.procs")
               for item in path.read_text().split()}
    if require_solitary and members != {pid}:
        raise RuntimeError("Prior handoff still has executing children")
    return {"pid": pid, "start": (proc / "stat").read_text().rsplit(") ", 1)[1].split()[19],
            "group": str(base)}


def _retirement_frozen(owner: dict) -> bool:
    events = dict(row.split() for row in (Path(owner["group"]) / "cgroup.events").read_text().splitlines())
    if events.get("frozen") not in {"0", "1"}:
        raise RuntimeError("Prior handoff freezer evidence is unavailable")
    return events["frozen"] == "1"


def _retirement_control(unit_name: str, action: str) -> None:
    if action not in {"freeze", "thaw"}:
        raise ValueError("Invalid handoff retirement control")
    subprocess.run(["systemctl", action, unit_name], capture_output=True, timeout=10, check=True)


@contextlib.contextmanager
def _retirement_instance(root: Path):
    lock = os.open(root / "instance.lock", os.O_RDWR | os.O_NOFOLLOW)
    try:
        info = os.fstat(lock)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise RuntimeError("Prior handoff instance exclusion is unsafe")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(lock)


def retire_idle_for_repair(expected: dict, operation: str) -> dict:
    """Retire only a proven idle handoff, after a separately confirmed full repair.

    No old activation step is submitted and no old deployment is marked complete.
    Freezing before the final receipt check excludes the worker's socket thread.
    A process descriptor selects the original process even if its PID is reused.
    Linux permits fatal signals while frozen; a systemd Stop job would thaw first.
    """
    key = expected.get("identity")
    if (BACKEND != "handoff" or not isinstance(key, str)
            or re.fullmatch(r"[a-f0-9]{64}", key) is None
            or re.fullmatch(r"[a-f0-9]{32}", operation) is None):
        raise RuntimeError("Prior handoff retirement identity is invalid")
    root = ROOT / key
    path = root / "transport.json"
    if not path.exists() and not path.is_symlink():
        return {"state": "ABSENT", "identity": key}
    if any(p.is_symlink() for p in (root, *root.parents)):
        raise RuntimeError("Prior handoff retirement storage is unsafe")
    for protected in (ROOT, root, root / "retirements", root / "history"):
        if protected.exists() or protected.is_symlink():
            info = protected.lstat()
            if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o022):
                raise RuntimeError("Prior handoff retirement storage is unsafe")
    guard = os.open(root / "submission.lock", os.O_RDWR | os.O_NOFOLLOW)
    descriptor = None
    frozen_by_us = False
    terminating = False
    owner = None
    saved = None
    marker = root / "retirements" / (operation + ".json")
    try:
        info = os.fstat(guard)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise RuntimeError("Prior handoff submission exclusion is unsafe")
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"state": "PENDING", "identity": key}
        _, value = record(key)
        request = read(root / "request.json")
        if (identity(request) != key or value["source"] != expected["source"]
                or {k: v for k, v in request.items() if k != "staged_package"} != expected["request"]):
            raise RuntimeError("Prior handoff reservation differs from original authority")
        bootstrap = root / "bootstrap.py"
        with os.fdopen(os.open(bootstrap, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source:
            info = os.fstat(source.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid != os.geteuid() or info.st_mode & 0o077
                    or info.st_size > 4 * 1024 * 1024
                    or hashlib.sha256(source.read()).hexdigest() != value["source"]):
                raise RuntimeError("Prior handoff bootstrap differs from original authority")
        saved = read(marker) if marker.exists() or marker.is_symlink() else None
        binding = {"operation": operation, "identity": key, "boot": value["boot"],
                   "generation": value["generation"], "source": value["source"]}
        if saved is not None and any(saved.get(k) != v for k, v in binding.items()):
            raise RuntimeError("Prior handoff retirement authority changed")
        if saved is not None and (
            set(saved) != {*binding, "record", "owner", "phase"}
            or saved["phase"] not in {"intent", "terminating", "stopped", "thawed"}
        ):
            raise RuntimeError("Prior handoff retirement record is invalid")
        if not unit_running(value):
            if saved is not None and saved["phase"] in {"intent", "terminating", "stopped"}:
                if saved["record"] != digest(value):
                    raise RuntimeError("Stopped handoff receipts changed during retirement")
                with _retirement_instance(root):
                    publish(marker, {**saved, "phase": "stopped"})
                return {"state": "RETIRED", "identity": key, "operation": operation,
                        "record": saved["record"]}
            return {"state": "STOPPED", "identity": key}
        if saved is not None and saved["phase"] == "stopped":
            raise RuntimeError("Retired handoff process became active again")
        if saved is not None and saved["phase"] == "intent":
            current_owner = _retirement_owner(value, require_solitary=False)
            if current_owner != saved["owner"]:
                raise RuntimeError("Prior handoff retirement process changed")
            if saved["record"] != digest(value) and _retirement_frozen(current_owner):
                # A lost reply may precede our frozen readback. Restore an owned
                # freeze before waiting for work admitted during that interval.
                _retirement_control(value["unit"], "thaw")
                publish(marker, {**saved, "phase": "thawed"})
                return {"state": "PENDING", "identity": key}
        if (value["boot"] != BOOT.read_text().strip() or value["terminal"] is not None
                or value["waiting"] or not value["requests"]
                or any(item["state"] != "complete" or not isinstance(item["result"], dict)
                       for item in value["requests"].values())):
            return {"state": "PENDING", "identity": key}
        owner = _retirement_owner(value)
        open_process = getattr(os, "pidfd_open", None)
        signal_process = getattr(signal, "pidfd_send_signal", None)
        if not callable(open_process) or not callable(signal_process):
            raise RuntimeError("Prior handoff process control is unavailable")
        descriptor = open_process(owner["pid"])
        if _retirement_owner(value) != owner:
            raise RuntimeError("Prior handoff process changed before retirement")
        resuming = saved is not None and saved["phase"] in {"intent", "terminating"}
        if saved is not None and resuming and (saved["record"] != digest(value) or saved["owner"] != owner):
            raise RuntimeError("Prior handoff retirement evidence changed")
        if _retirement_frozen(owner) and not resuming:
            raise RuntimeError("Prior handoff is frozen by another operation")
        directory(marker.parent)
        history = root / "history" / ("repair-" + operation + "-" + digest(value) + ".json")
        directory(history.parent)
        if history.exists():
            if read(history) != value:
                raise RuntimeError("Prior handoff archive changed")
        else:
            publish(history, value)
        saved = {**binding, "record": digest(value), "owner": owner, "phase": "intent"}
        publish(marker, saved)
        frozen_by_us = True
        _retirement_control(value["unit"], "freeze")
        deadline = time.monotonic() + 10
        while not _retirement_frozen(owner):
            if time.monotonic() >= deadline:
                raise RuntimeError("Prior handoff freezer did not settle")
            time.sleep(0.05)
        if record(key)[1] != value or _retirement_owner(value) != owner:
            return {"state": "PENDING", "identity": key}
        # No admitted request or child can begin while the exact cgroup is frozen.
        publish(marker, {**saved, "phase": "terminating"})
        signal_process(descriptor, signal.SIGKILL)
        terminating = True
        deadline = time.monotonic() + 10
        while unit_running(value):
            if time.monotonic() >= deadline:
                raise RuntimeError("Prior handoff process remains unsettled")
            time.sleep(0.05)
        with _retirement_instance(root):
            if record(key)[1] != value:
                raise RuntimeError("Prior handoff receipts changed while stopping")
            publish(marker, {**saved, "phase": "stopped"})
        return {"state": "RETIRED", "identity": key, "operation": operation,
                "record": digest(value)}
    finally:
        try:
            if frozen_by_us and not terminating and owner is not None and saved is not None:
                if _retirement_owner(value, require_solitary=False) != owner:
                    raise RuntimeError("Cannot thaw a changed handoff process")
                _retirement_control(value["unit"], "thaw")
                publish(marker, {**saved, "phase": "thawed"})
        finally:
            if descriptor is not None:
                os.close(descriptor)
            os.close(guard)


@contextlib.contextmanager
def archive_settled_reservation(expected: dict):
    """Retain a settled worker's exact record while excluding a new generation."""
    proof = settled_reservation(expected)
    root = ROOT / proof["identity"]
    fd = os.open(root / "instance.lock", os.O_RDWR | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if settled_reservation(expected) != proof:
            raise RuntimeError("Previous package worker changed before archival")
        _, value = record(proof["identity"])
        history = root / "history"
        directory(history)
        target = history / (proof["record"] + ".json")
        if target.exists() or target.is_symlink():
            if read(target) != value:
                raise RuntimeError("Package worker archive changed")
        else:
            publish(target, value)
        yield proof
    finally:
        os.close(fd)


def receipts(key: str) -> dict:
    _, value = record(key)
    if value["boot"] != BOOT.read_text().strip():
        raise RuntimeError("package receipts belong to a previous boot")
    return {
        entry["request"]["action"]: {"request": entry["request"], "result": entry["result"]}
        for entry in value["requests"].values()
        if entry["state"] == "complete"
        and entry["request"]["action"] in {"prepare-package", "publish-activation", "complete"}
    }


def set_waiting(waiting: bool) -> None:
    if TRANSPORT is not None:
        with TRANSPORT.lock:
            TRANSPORT.value["waiting"] = waiting
            publish(TRANSPORT.path, TRANSPORT.value)


@contextlib.contextmanager
def native_lock(path: str, *, deadline: float | None = None):
    """Wait for native exclusion without deleting locks or cancelling writers."""
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o640)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_nlink != 1
            or info.st_mode & 0o022
        ):
            raise RuntimeError("native package lock is unsafe")
        while True:
            try:
                fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                set_waiting(True)
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    raise TimeoutError("Native package lock remains held at the operation deadline")
                time.sleep(0.5 if remaining is None else min(0.5, remaining))
        set_waiting(False)
        yield
    finally:
        set_waiting(False)
        os.close(fd)


def children_running() -> bool:
    if TRANSPORT is None:
        raise RuntimeError("package process has no durable worker")
    groups = Path("/proc/self/cgroup").read_text().splitlines()
    group = next((line.split(":", 2)[2] for line in groups if line.startswith("0::")), None)
    if (
        group is None
        or not group.endswith("/" + TRANSPORT.value["unit"])
        or ".." in Path(group).parts
    ):
        raise RuntimeError("package process cgroup is unverified")
    base = Path("/sys/fs/cgroup") / group.lstrip("/")
    if not (base / "cgroup.procs").exists():
        raise RuntimeError("package process cgroup is unavailable")
    return any(
        int(pid) != os.getpid()
        for path in base.rglob("cgroup.procs")
        for pid in path.read_text().split()
    )


def start(request: dict, source: str, *, retry: bool = False) -> dict:
    key = identity(request)
    directory(ROOT)
    directory(ROOT / key)
    directory(RUN)
    guard = os.open(ROOT / key / "submission.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    instance_guard = os.open(
        ROOT / key / "instance.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    try:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = ROOT / key / "transport.json"
        generation = 1
        previous = None
        superseded = False
        source_hash = hashlib.sha256(source.encode()).hexdigest()
        if path.exists() or path.is_symlink():
            _, previous = record(key)
            superseded = previous["source"] != source_hash
            observed = status(key, initial(key))
            if observed["state"] != "READY_TO_CONTINUE" or not retry:
                if superseded:
                    if observed["state"] == "PREPARED":
                        # Reading a finished worker's receipt executes nothing
                        # from the stored bootstrap; the completed result stays
                        # readable to an owner whose bootstrap has moved on.
                        return dict(observed, phase=initial(key))
                    raise RuntimeError("package worker bootstrap differs from admitted source")
                return dict(observed, phase=initial(key))
            # Receipt inspection does not grant replay. The canonical owner will
            # independently prove journal settlement and inhibition on restart.
            # A settled generation may carry the owner's current bootstrap:
            # every generation starts a fresh transport, so no receipt crosses
            # bootstrap sources, and durable effects stay exactly-once in the
            # operation journal.
            generation = previous["generation"] + 1
            request = read(ROOT / key / "request.json")
        # A running worker holds this lock for its entire lifetime. A delayed
        # start must verify the immutable generation after taking the same lock.
        try:
            fcntl.flock(instance_guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return dict(status(key, initial(key)), phase=initial(key))
        if superseded and previous is not None:
            # Preserve the superseded generation's typed receipts for audit
            # before the fresh transport replaces them.
            directory(ROOT / key / "history")
            publish(ROOT / key / "history" / (digest(previous) + ".json"), previous)
        publish(ROOT / key / "request.json", request)
        bootstrap = ROOT / key / "bootstrap.py"
        if bootstrap.exists() or bootstrap.is_symlink():
            with os.fdopen(os.open(bootstrap, os.O_RDONLY | os.O_NOFOLLOW), "rb") as handle:
                stored = handle.read()
            if hashlib.sha256(stored).hexdigest() != source_hash:
                # An orphaned bootstrap without any admitted transport is dead
                # bytes from an interrupted first submission; a superseded
                # settled generation carries the owner's current bootstrap.
                if not superseded and previous is not None:
                    raise RuntimeError("package worker source changed")
                bootstrap.unlink()
        if not bootstrap.exists():
            fd = os.open(bootstrap, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(source.encode())
                stream.flush()
                os.fsync(stream.fileno())
        publish(
            path,
            dict(
                schema=SCHEMA,
                identity=key,
                boot=BOOT.read_text().strip(),
                source=source_hash,
                generation=generation,
                unit=unit(key, generation),
                requests={},
                terminal=None,
                waiting=False,
            ),
        )
        fcntl.flock(instance_guard, fcntl.LOCK_UN)
        try:
            subprocess.run(
                [
                    "systemd-run",
                    "--quiet",
                    "--collect",
                    "--no-ask-password",
                    "--unit=" + unit(key, generation),
                    "--property=Type=exec",
                    "--property=ExitType=cgroup",
                    "--property=Restart=no",
                    "--property=RuntimeMaxSec=infinity",
                    "--property=StandardOutput=journal",
                    "--property=StandardError=journal",
                    "/usr/bin/python3",
                    "-B",
                    str(bootstrap),
                    key,
                    str(generation),
                    source_hash,
                ],
                capture_output=True,
                timeout=15,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            # A failed submission observation does not establish cancellation.
            return dict(status(key, initial(key)), phase=initial(key))
        return {"state": "RUNNING_OWNED", "identity": key, "result": None, "phase": initial(key)}
    finally:
        os.close(instance_guard)
        os.close(guard)


class Transport:
    def __init__(self, key: str):
        self.key = key
        self.path, self.value = record(key)
        self.lock = threading.Lock()
        self.pending: queue.Queue[dict] = queue.Queue()
        self.current: str | None = None
        self.stopped = threading.Event()
        self.listener = socket.socket(socket.AF_UNIX)
        target = Path(address(key))
        if target.exists() or target.is_symlink():
            info = target.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid():
                raise RuntimeError("package socket predecessor is unsafe")
            target.unlink()  # Submission already proved the old cgroup settled.
        self.listener.bind(str(target))
        os.chmod(target, 0o600)
        self.listener.listen(8)
        self.listener.settimeout(0.2)
        initial = read(ROOT / key / "request.json")
        self.submit(initial)

    def submit(self, payload: dict) -> dict:
        key = digest(payload)
        with self.lock:
            entry = self.value["requests"].get(key)
            if entry is not None:
                return {
                    "state": "PREPARED" if entry["state"] == "complete" else "RUNNING_OWNED",
                    "identity": self.key,
                    "result": entry["result"],
                }
            if self.value["terminal"] or any(
                e["state"] == "accepted" for e in self.value["requests"].values()
            ):
                raise RuntimeError("package owner has another pending phase")
            # Fresh observations are nonce-bound and can be retired after delivery.
            for old_key, old in list(self.value["requests"].items()):
                if old["request"].get("action") == "verify-prepared" and old["state"] == "complete":
                    del self.value["requests"][old_key]
            if len(self.value["requests"]) >= 64:
                raise RuntimeError("package phase history exceeds limit")
            self.value["requests"][key] = {"request": payload, "result": None, "state": "accepted"}
            publish(self.path, self.value)
            self.pending.put(payload)
            return {"state": "RUNNING_OWNED", "identity": self.key, "result": None}

    def serve(self) -> None:
        while not self.stopped.is_set():
            try:
                client, _ = self.listener.accept()
            except TimeoutError:
                continue
            with client:
                client.settimeout(10)
                try:
                    if hasattr(socket, "SO_PEERCRED"):
                        _pid, uid, _gid = struct.unpack(
                            "3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                        )
                        if uid != os.geteuid():
                            raise RuntimeError("package socket peer is unauthorized")
                    with client.makefile("rb") as stream:
                        request = frame(stream)
                    if request.get("identity") != self.key:
                        raise RuntimeError("package socket identity differs")
                    if request.get("action") != "submit" or set(request) != {
                        "identity",
                        "action",
                        "payload",
                    }:
                        raise RuntimeError("package socket action is invalid")
                    result = self.submit(request["payload"])
                except Exception:
                    result = {"state": "BLOCKED", "identity": self.key, "result": None}
                with contextlib.suppress(OSError):
                    client.sendall(json.dumps(result).encode() + b"\n")

    def receive(self) -> dict:
        value = self.pending.get()
        self.current = digest(value)
        return json.loads(json.dumps(value))

    def reply(self, value: dict) -> None:
        with self.lock:
            if self.current is None:
                raise RuntimeError("package reply has no admitted phase")
            self.value["requests"][self.current].update(state="complete", result=value)
            publish(self.path, self.value)
            self.current = None

    def close(
        self,
        failed: bool,
        *,
        failure: str = "package-worker-failed",
        error: str | None = None,
        detail: str | None = None,
    ) -> None:
        if failure not in FAILURE_CODES:
            raise ValueError("invalid package failure predicate")
        evidence: dict[str, str] = {"failure": failure}
        if error:
            evidence["error"] = error[:64]
        if detail:
            evidence["detail"] = detail[:240]
        with self.lock:
            if self.current is not None:
                self.value["requests"][self.current].update(state="failed", result=evidence)
                self.current = None
            self.value["terminal"] = "failed" if failed else "complete"
            publish(self.path, self.value)
        self.stopped.set()


def control(request: dict) -> dict:
    """Return typed readback even when guest authority checks reject a request."""
    action = request.get("action")
    key = request.get("identity")
    try:
        if action in {"worker-start", "worker-find"}:
            key = identity(request["request"])
        elif action == "worker-reservation":
            key = request["reservation"]["identity"]
        if not isinstance(key, str):
            raise ValueError("package control identity is missing")
        if action == "worker-start":
            return start(request["request"], request["source"], retry=request["retry"])
        if action == "worker-status":
            return status(key, request.get("phase"))
        if action == "worker-find":
            return lookup(request["request"])
        if action == "worker-reservation":
            return inspect_reservation(request["reservation"])
        if action == "worker-receipts":
            return receipts(key)
        if action == "worker-submit":
            try:
                return rpc(key, {"action": "submit", "payload": request["payload"]})
            except (OSError, EOFError):
                # A missing socket or lost local ACK is resolved from the same
                # request receipt before any resubmission is considered.
                return status(key, digest(request["payload"]))
        raise ValueError("invalid worker control action")
    except subprocess.TimeoutExpired:
        return {"state": "RUNNING_OWNED", "identity": key, "result": None}
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return {"state": "BLOCKED", "identity": key, "result": None}


def record_failure(key: str, error: BaseException) -> tuple[str, str, str | None]:
    """Persist the root-only failure cause and return its sanitized wire fields.

    The full traceback never leaves the 0600 worker directory: journald and
    the transport receive only the closed failure code, the exception type
    name and the sanitized detail.
    """

    failure = failure_code(error)
    error_name = type(error).__name__
    detail = failure_detail(error)
    with contextlib.suppress(OSError):
        import traceback

        log = os.open(
            ROOT / key / "failure.log",
            os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW,
            0o600,
        )
        try:
            os.fchmod(log, 0o600)
            os.write(
                log,
                (
                    f"failure={failure} error={error_name}\n"
                    + "".join(traceback.format_exception(error))
                ).encode(),
            )
        finally:
            os.close(log)
    return failure, error_name, detail


def main(key: str, generation: int, source: str) -> None:
    global ACTIVE, TRANSPORT
    if BACKEND == "repair":
        handoff_remote: Any = sys.modules.get("_vpngw_repair_remote")
        if handoff_remote is None:
            from .deploy import repair_remote as handoff_remote
    else:
        handoff_remote = sys.modules.get("_vpngw_handoff_remote")
        if handoff_remote is None:
            from .deploy import handoff_remote

    instance_guard = os.open(ROOT / key / "instance.lock", os.O_RDWR | os.O_NOFOLLOW)
    try:
        fcntl.flock(instance_guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _, value = record(key)
        if (
            value["boot"] != BOOT.read_text().strip()
            or value["generation"] != generation
            or value["source"] != source
            or hashlib.sha256((ROOT / key / "bootstrap.py").read_bytes()).hexdigest() != source
        ):
            raise RuntimeError("package worker execution identity differs")
        # PID1 supplies the unit's cgroup. A shell or stale unit cannot acquire
        # package authority by invoking a copied bootstrap.
        groups = Path("/proc/self/cgroup").read_text().splitlines()
        if not any(line.endswith("/" + value["unit"]) for line in groups):
            raise RuntimeError("package worker is outside its admitted unit")
        ACTIVE = True
        transport = Transport(key)
        TRANSPORT = transport
        thread = threading.Thread(target=transport.serve, daemon=True)
        thread.start()
        handoff_remote.receive, handoff_remote.reply = transport.receive, transport.reply
        failed = True
        failure = "package-worker-failed"
        error_name: str | None = None
        detail: str | None = None
        try:
            handoff_remote.main(durable=True)
            failed = False
        except BaseException as error:
            failure, error_name, detail = record_failure(key, error)
            # journald keeps only this sanitized one-line cause; the full
            # traceback lives in the root-only failure log, and the nonzero
            # exit preserves the unit's failure signaling.
            raise SystemExit(f"failure={failure} error={error_name}") from None
        finally:
            transport.close(failed, failure=failure, error=error_name, detail=detail)
            thread.join(timeout=11)
            transport.listener.close()
            TRANSPORT = None
    finally:
        os.close(instance_guard)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), sys.argv[3])
