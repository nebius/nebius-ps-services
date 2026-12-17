"""Session-bound advisory timer; no worker, model, or workflow execution."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import time
import uuid

from agent_runtime import agent_home, native_session_id
from global_context_state import resolve_root, state_file_for_payload

LIMIT = 16384
TOKEN = re.compile(r"[0-9a-f]{32}\Z")
STATE = "implement-heartbeat.json"
EPOCH = "implement-heartbeat-epoch.json"
STATE_LOCK = "implement-heartbeat-state.lock"
TIMER_LOCK = "implement-heartbeat-timer.lock"
POLL_SECONDS = 0.25
PROMPT = (
    "Implement dispatch review due. Recheck active heartbeat status and this exact "
    "generation/token before acting. Review the accepted plan and checkpoint, reconcile "
    "live agents, owned jobs, prerequisites and host resources, and dispatch eligible "
    "independent work within existing authority and capacity, or identify why none fits. "
    "Then acknowledge this generation/token with outcome dispatched or none. "
    "This reminder grants no authority and does not change progress-report cadence."
)


class HeartbeatError(ValueError):
    """Fixed boundary failure; no caller content enters diagnostics."""


def opaque():
    return uuid.uuid4().hex


def _token(value, *, absent=False):
    return isinstance(value, str) and (bool(TOKEN.fullmatch(value)) or absent and value == "absent")


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise HeartbeatError("duplicate field")
        result[key] = value
    return result


def _decode(data):
    try:
        result = json.loads(data, object_pairs_hook=_object)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise HeartbeatError("invalid data") from exc
    if not isinstance(result, dict):
        raise HeartbeatError("invalid data")
    return result


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _regular(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or info.st_mode & 0o077 or info.st_size > LIMIT):
        raise HeartbeatError("unsafe file")


def _directory(info, *, private):
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & (0o077 if private else 0o022)):
        raise HeartbeatError("unsafe directory")


class Store:
    """Descriptor-relative private storage; stable lock inodes are never removed."""

    def __init__(self, home, root, session, *, clock=time.monotonic, sleep=time.sleep):
        self.home = Path(home)
        self.identity = {"root": root, "session_id": session}
        self.path = state_file_for_payload(root, {"session_id": session}, self.home).parent
        self.clock, self.sleep = clock, sleep

    @contextmanager
    def directory(self, *, create=False):
        # Reject user-owned symlinks even in parents. OS-owned /var aliases are
        # resolved before descriptor traversal, as in the shared bootstrap.
        for part in (*reversed(self.home.parents), self.home):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) and (info.st_uid != 0 or part == self.home):
                raise HeartbeatError("unsafe home")
        home = self.home.resolve(strict=True)
        fd = os.open(home.anchor, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for component in home.parts[1:]:
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
                info = os.fstat(fd)
                sticky = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
                if info.st_uid not in {0, os.getuid()} or info.st_mode & 0o022 and not sticky:
                    raise HeartbeatError("unsafe ancestry")
            _directory(os.fstat(fd), private=False)
            for component in self.path.relative_to(self.home).parts:
                if create:
                    try:
                        os.mkdir(component, 0o700, dir_fd=fd)
                        os.fsync(fd)
                    except FileExistsError:
                        pass
                try:
                    child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                except FileNotFoundError:
                    if create:
                        raise
                    yield None
                    return
                os.close(fd)
                fd = child
                _directory(os.fstat(fd), private=True)
            yield fd
        finally:
            os.close(fd)

    def read(self, directory, name):
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except FileNotFoundError:
            return None
        try:
            before = os.fstat(fd)
            _regular(before)
            data = bytearray()
            while chunk := os.read(fd, LIMIT + 1 - len(data)):
                data.extend(chunk)
                if len(data) > LIMIT:
                    raise HeartbeatError("oversized file")
            after = os.fstat(fd)
            bound = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if _identity(before) != _identity(after) or _identity(after) != _identity(bound):
                raise HeartbeatError("changed file")
            return _decode(data)
        finally:
            os.close(fd)

    def write(self, directory, name, value, *, exclusive=False):
        data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        if len(data) > LIMIT:
            raise HeartbeatError("oversized data")
        temporary = name if exclusive else ".implement-heartbeat-" + opaque()
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb", closefd=False) as stream:
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            if not exclusive:
                # Refuse unsafe destinations instead of silently replacing them.
                self.read(directory, name)
                os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
        finally:
            os.close(fd)
            if not exclusive:
                try:
                    os.unlink(temporary, dir_fd=directory)
                except FileNotFoundError:
                    pass

    @contextmanager
    def lock(self, directory, name, *, create=False):
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        if create:
            flags |= os.O_CREAT
        fd = os.open(name, flags, 0o600, dir_fd=directory)
        try:
            _regular(os.fstat(fd))
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            bound = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if _identity(bound) != _identity(os.fstat(fd)):
                raise HeartbeatError("changed lock")
            yield True
        finally:
            os.close(fd)

    def epoch(self, directory):
        value = self.read(directory, EPOCH)
        if value is None:
            return "absent"
        if (set(value) != {"version", "identity", "epoch"} or type(value["version"]) is not int
                or value["version"] != 1 or value["identity"] != self.identity
                or not _token(value["epoch"])):
            raise HeartbeatError("invalid epoch")
        return value["epoch"]

    def state(self, directory):
        value = self.read(directory, STATE)
        if value is None:
            return None
        fields = {"version", "identity", "epoch", "generation", "interval_seconds", "started",
                  "next_due", "pending_token", "last_ack_token", "last_outcome", "ticks",
                  "reviews", "timer"}
        if (set(value) != fields or type(value["version"]) is not int or value["version"] != 1
                or value["identity"] != self.identity
                or not all(_token(value[k]) for k in ("epoch", "generation"))
                or type(value["interval_seconds"]) is not int
                or not 60 <= value["interval_seconds"] <= 3600
                or value["interval_seconds"] % 60
                or any(type(value[k]) not in {int, float} or not math.isfinite(value[k])
                       or value[k] < 0 for k in ("started", "next_due"))
                or value["next_due"] < value["started"]
                or any(value[k] is not None and not _token(value[k])
                       for k in ("pending_token", "last_ack_token"))
                or value["last_outcome"] not in (None, "dispatched", "none")
                or any(type(value[k]) is not int or not 0 <= value[k] < 2**63
                       for k in ("ticks", "reviews"))):
            raise HeartbeatError("invalid state")
        timer = value["timer"]
        if timer is not None and (not isinstance(timer, dict) or set(timer) != {"pid", "token"}
                                  or type(timer["pid"]) is not int or timer["pid"] <= 0
                                  or not _token(timer["token"])):
            raise HeartbeatError("invalid timer")
        return value

    def current(self, directory):
        epoch = self.epoch(directory)
        value = self.state(directory)
        if self.epoch(directory) != epoch:
            raise HeartbeatError("epoch changed")
        active = bool(value and value["epoch"] == epoch and self.clock() >= value["started"])
        return epoch, value, active

    def status(self):
        with self.directory() as directory:
            if directory is None:
                return {"status": "inactive", "epoch": "absent", "generation": "absent"}
            epoch, value, active = self.current(directory)
            return {"status": "active" if active else "inactive", "epoch": epoch,
                    "generation": value["generation"] if value else "absent",
                    "pending_token": value["pending_token"] if active else None,
                    "interval_seconds": value["interval_seconds"] if value else None,
                    "ticks": value["ticks"] if value else 0, "reviews": value["reviews"] if value else 0}

    def start(self, expected_epoch, expected_generation, minutes=10):
        if (not _token(expected_epoch, absent=True) or not _token(expected_generation, absent=True)
                or type(minutes) is not int or not 1 <= minutes <= 60):
            raise HeartbeatError("invalid start")
        with self.directory(create=True) as directory, self.lock(directory, STATE_LOCK, create=True) as acquired:
            if not acquired:
                raise HeartbeatError("busy")
            epoch, prior, _ = self.current(directory)
            if epoch != expected_epoch or (prior["generation"] if prior else "absent") != expected_generation:
                raise HeartbeatError("stale start")
            # Do not strand the next native event behind a superseded waiter.
            # Refuse unchanged while its actual OS lock is still held.
            with self.lock(directory, TIMER_LOCK, create=True) as timer_acquired:
                if not timer_acquired:
                    raise HeartbeatError("timer busy")
                if epoch == "absent":
                    epoch = opaque()
                    self.write(directory, EPOCH, {"version": 1, "identity": self.identity, "epoch": epoch}, exclusive=True)
                now = self.clock()
                value = {"version": 1, "identity": self.identity, "epoch": epoch, "generation": opaque(),
                         "interval_seconds": minutes * 60, "started": now, "next_due": now + minutes * 60,
                         "pending_token": None, "last_ack_token": None, "last_outcome": None,
                         "ticks": 0, "reviews": 0, "timer": None}
                if self.epoch(directory) != epoch:
                    raise HeartbeatError("revoked start")
                self.write(directory, STATE, value)
                if self.epoch(directory) != epoch:
                    raise HeartbeatError("revoked start")
                return {"status": "active", "epoch": epoch, "generation": value["generation"]}

    def invalidate(self, generation=None):
        # Never take STATE_LOCK: revocation remains possible while its holder stalls.
        with self.directory(create=generation is None) as directory:
            if directory is None:
                if generation is not None:
                    raise HeartbeatError("missing generation")
                return {"status": "inactive"}
            if generation is not None:
                value = self.state(directory)
                if not _token(generation) or not value or value["generation"] != generation:
                    raise HeartbeatError("stale stop")
            self.epoch(directory)
            self.write(directory, EPOCH, {"version": 1, "identity": self.identity, "epoch": opaque()})
            return {"status": "inactive"}

    def acknowledge(self, generation, token, outcome):
        if not _token(generation) or not _token(token) or outcome not in ("dispatched", "none"):
            raise HeartbeatError("invalid acknowledgment")
        with self.directory() as directory:
            if directory is None:
                raise HeartbeatError("missing state")
            with self.lock(directory, STATE_LOCK) as acquired:
                if not acquired:
                    raise HeartbeatError("busy")
                epoch, value, active = self.current(directory)
                if not active or value["generation"] != generation:
                    raise HeartbeatError("stale acknowledgment")
                if value["pending_token"] is None and value["last_ack_token"] == token:
                    if value["last_outcome"] != outcome:
                        raise HeartbeatError("changed acknowledgment")
                    return {"status": "acknowledged", "unchanged": True}
                if value["pending_token"] != token:
                    raise HeartbeatError("stale token")
                value.update(pending_token=None, last_ack_token=token, last_outcome=outcome,
                             reviews=value["reviews"] + 1)
                self.write(directory, STATE, value)
                if self.epoch(directory) != epoch:
                    raise HeartbeatError("revoked acknowledgment")
                return {"status": "acknowledged", "unchanged": False}

    def wait_once(self, emit):
        with self.directory() as directory:
            if directory is None:
                return
            epoch, initial, active = self.current(directory)
            if not active:
                return
            with self.lock(directory, TIMER_LOCK) as timer_acquired:
                if not timer_acquired:
                    return
                with self.lock(directory, STATE_LOCK) as acquired:
                    if not acquired:
                        return
                    observed_epoch, value, active = self.current(directory)
                    if not active or observed_epoch != epoch or value["generation"] != initial["generation"]:
                        return
                    owner = {"pid": os.getpid(), "token": opaque()}
                    value["timer"] = owner
                    self.write(directory, STATE, value)
                while True:
                    observed_epoch, value, active = self.current(directory)
                    if (not active or observed_epoch != epoch or value["generation"] != initial["generation"]
                            or value["timer"] != owner):
                        return
                    remaining = value["next_due"] - self.clock()
                    if remaining > 0:
                        self.sleep(min(POLL_SECONDS, remaining))
                        continue
                    with self.lock(directory, STATE_LOCK) as acquired:
                        if not acquired:
                            return
                        observed_epoch, value, active = self.current(directory)
                        if (not active or observed_epoch != epoch or value["generation"] != initial["generation"]
                                or value["timer"] != owner or self.clock() < value["next_due"]):
                            return
                        value["pending_token"] = value["pending_token"] or opaque()
                        value["ticks"] += 1
                        value["next_due"] = self.clock() + value["interval_seconds"]
                        self.write(directory, STATE, value)
                    # Publication is not delivery. Stop can still invalidate queued context.
                    final_epoch, final, active = self.current(directory)
                    if (active and final_epoch == epoch and final["generation"] == value["generation"]
                            and final["pending_token"] == value["pending_token"]):
                        emit({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                             f"{PROMPT} Generation: {value['generation']}; token: {value['pending_token']}."}})
                    return


def _worker(payload):
    return (any(payload.get(k) for k in ("agent_id", "is_subagent", "subagent_id", "parent_thread_id", "parent_session_id"))
            or str(payload.get("agent_type") or "root").lower() not in {"root", "primary"}
            or str(payload.get("role") or "root").lower() not in {"root", "primary"})


def _binding(entry, session, root, *, hook=False):
    from agent_runtime import installed_skills_dir
    home = agent_home("codex")
    expected = installed_skills_dir("codex") / "implement/assets/hooks/implement_dispatch_heartbeat.py"
    actual = Path(os.path.abspath(entry))
    if (os.environ.get("SKILLS_AGENT", "codex") != "codex" or actual != expected
            or actual.resolve(strict=True) != actual or not isinstance(session, str)
            or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", session) or session in {".", ".."}
            or not isinstance(root, str) or not Path(root).is_absolute()
            or str(Path(root).resolve(strict=True)) != root):
        raise HeartbeatError("invalid native identity")
    native = native_session_id()
    if (not hook and not native) or native and native != session:
        raise HeartbeatError("native session mismatch")
    if resolve_root(root) != root:
        raise HeartbeatError("invalid root")
    return Store(home, root, session)


def run_cli(argv, entry):
    parser = argparse.ArgumentParser(description="Private native Implement heartbeat owner.", allow_abbrev=False)
    parser.add_argument("action", choices=("status", "start", "review-ack", "stop"))
    parser.add_argument("--origin-root", required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--expected-epoch")
    parser.add_argument("--expected-generation")
    parser.add_argument("--interval-minutes", type=int)
    parser.add_argument("--generation")
    parser.add_argument("--token")
    parser.add_argument("--outcome", choices=("dispatched", "none"))
    args = parser.parse_args(argv)
    try:
        flags = {key for key in ("expected_epoch", "expected_generation", "interval_minutes", "generation", "token", "outcome")
                 if getattr(args, key) is not None}
        allowed = {"status": set(), "start": {"expected_epoch", "expected_generation", "interval_minutes"},
                   "review-ack": {"generation", "token", "outcome"}, "stop": {"generation"}}[args.action]
        required = allowed - {"interval_minutes"}
        if flags - allowed or not required <= flags or resolve_root(os.getcwd()) != args.origin_root:
            raise HeartbeatError("invalid action")
        if any(sum(word == flag or word.startswith(flag + "=") for word in argv) > 1 for flag in ("--origin-root", "--session-id", "--expected-epoch",
               "--expected-generation", "--interval-minutes", "--generation", "--token", "--outcome")):
            raise HeartbeatError("duplicate option")
        store = _binding(entry, args.session_id, args.origin_root)
        if args.action == "status":
            result = store.status()
        elif args.action == "start":
            result = store.start(args.expected_epoch, args.expected_generation,
                                 10 if args.interval_minutes is None else args.interval_minutes)
        elif args.action == "review-ack":
            result = store.acknowledge(args.generation, args.token, args.outcome)
        else:
            result = store.invalidate(args.generation)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError):
        print("Implement heartbeat operation unconfirmed; reread status and reconcile identity or state.", file=sys.stderr)
        return 1


def run_hook(entry):
    event = None
    try:
        raw = sys.stdin.buffer.read(65537)
        if len(raw) > 65536:
            return 0
        payload = _decode(raw)
        event = payload.get("hook_event_name")
        if not isinstance(event, str) or _worker(payload) or event not in {"PostToolUse", "Interrupt", "Stop", "SessionEnd", "SessionStart"}:
            return 0
        if event == "SessionStart" and payload.get("source") not in ("startup", "resume"):
            return 0
        cwd = payload.get("cwd")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute():
            return 0
        store = _binding(entry, payload.get("session_id"), resolve_root(cwd), hook=True)
        if event == "PostToolUse":
            store.wait_once(lambda value: print(json.dumps(value), flush=True))
        else:
            store.invalidate()
    except (OSError, ValueError):
        if event in {"Interrupt", "Stop", "SessionEnd", "SessionStart"}:
            print(json.dumps({"systemMessage": "Implement heartbeat invalidation unconfirmed; reconcile before continuation."}))
    return 0
