"""Session-bound advisory timer; no worker, model, or workflow execution."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import shlex
import stat
import sys
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

import implement_ready_queue as ready_queue
import objective_acceptance
from agent_runtime import agent_home, native_session_id
from global_context_state import resolve_root, state_file_for_payload

LIMIT = 16384
TOKEN = re.compile(r"[0-9a-f]{32}\Z")
STATE = "implement-heartbeat.json"
EPOCH = "implement-heartbeat-epoch.json"
STATE_LOCK = "implement-heartbeat-state.lock"
TIMER_LOCK = "implement-heartbeat-timer.lock"
GENERATION_LOCK = "implement-heartbeat-generation.lock"
START_LOCK = "implement-heartbeat-start.lock"
QUEUE = "implement-ready-queue.json"
QUEUE_LOCK = "implement-ready-queue.lock"
RELOCATION = "implement-paused-relocation.json"
STOPPED = "implement-heartbeat-relocated-stop.json"
ADVISORY = "implement-coordination-advisory.json"
STOP_COVERAGE = "implement-stop-coverage.json"
STOP_ATTEMPT = "implement-voluntary-stop.json"
REQUEST_NAME = re.compile(r"implement-queue-request-[0-9a-f]{32}\.json\Z")
POLL_SECONDS = 0.25
QUEUE_LOCK_WAIT_SECONDS = 1.0
DEFAULT_INTERVAL_MINUTES = 30
PROMPT = (
    "Implement progress and dispatch review due. Recheck active heartbeat status and "
    "this exact epoch/generation/token before acting; discard stale or consumed context. "
    "Review the accepted plan and checkpoint once for both obligations: reconcile "
    "live agents, owned jobs, prerequisites and host resources, and dispatch eligible "
    "independent work within existing authority and capacity, or identify why none fits. "
    "Use those observations for one eight-field progress report with a fresh laptop "
    "timestamp, accepted completion-unit counts, current stage and next unmet condition. "
    "Fields: Work this interval; Done; Number of active workers; "
    "Current issues; Parked issues; Current Task; Next Task; Any help from you needed. "
    "Lead with confirmed coding starts and accepted coding results since the last report, "
    "even if workers have finished. Separate retries, planning and review. Use unknown "
    "for missing evidence. Keep queue depth for explicit queue diagnostics only. "
    "Flag a preparation gap only when verified idle capacity is waiting for eligible "
    "work to be prepared. Name the actual constraint and next action. "
    "Reconcile any report or dispatch already performed for this token before retrying. "
    "Refresh the protected queue and scan remaining accepted work beyond the current slice. "
    "Refill toward ten genuine ready coding tasks, including serial work; distinguish the "
    "planned backlog, ready buffer and dispatchable-now batch. "
    "Label listed task IDs [parallel] or [serial]. For a shortfall, "
    "do or queue the specific planning or dependency-unblocking action and record its cause; "
    "never count waiting dependencies, proposed results or filler as ready. "
    "Reserve before native dispatch: at most four planning workers and sixteen "
    "implementation workers, with reviewers in implementation and one lead, twenty-one total. "
    "Show each pool's active and charged counts, lead one, total out of twenty-one, "
    "and the lower observed native ceiling and open-handle usage. Charged includes "
    "reservations and unresolved starts; stale counts are unknown. Fresh native capacity "
    "and existing host CPU/memory admission remain required. Reuse only an explicitly "
    "reserved quiescent handle; idle open handles still occupy native slots. "
    "Open an orchestration cycle for this token; process planner batches, accept or correct "
    "them promptly, and assign distinct backlog areas to up to four planners. "
    "When the coding buffer is short, fill available planning slots with useful independent "
    "areas before lengthy lead work, or record plan:<area-id> with that area's concrete "
    "blocker, evidence and next action. One active planner does not explain other idle "
    "slots; preserve actual native, resource, storage and serial limits without filler. "
    "Close the cycle with queue/native evidence, a report reference and every remaining "
    "shortfall's cause, owner, next action and revisit condition. Then acknowledge this "
    "generation/token with the completed cycle receipt ID; a bare outcome is insufficient. "
    "One shared interval controls both obligations; keep no separate reporting timer. "
    "This reminder grants no authority."
)


COORDINATION_PROMPT = (
    "Implement coordination review due. Recheck active epoch/generation and current queue/native "
    "observations before acting; discard stale context. Reconcile stale observations without "
    "assuming idle capacity. Prioritize settling newly returned work and deciding proposed results; "
    "publish usable "
    "contracts, dispatch compatible coding, and replenish useful independent planning up to four. "
    "Service every actionable obligation in bounded turns; old acceptance debt must not block "
    "independent dispatch or planning. "
    "Confirm a reused handle's actual role, mode and tools permit the assignment. Preserve native, "
    "resource, storage, serial and finite-backlog limits. Record concrete area blockers with owner "
    "and next action; a failed cycle does not resolve this debt. The lead owns all actions. "
    "Revisit-blocker actions review queued task holds, retired prerequisites or carried area blockers; "
    "they do not clear holds or assign planners. Task and plan prefixes identify the obligation being reviewed. "
    "Prepare-unblock-plan actions use spare planning capacity to assess a distinct preparation assignment "
    "for a lead-owned blocker: draft a publication decision, verify an input closure or prepare acceptance evidence. "
    "Dispatch useful preparation through the existing queue before lengthy lead work; do not duplicate a closed "
    "packet. If no independent preparation is possible, retain the exact missing input and next lead action. "
    "The lead still owns publication, acceptance and hold removal; blocked coding never counts as ready. "
    "Review-retirement actions assess genuine supersession of unassigned planning proposals; they are not "
    "retirement authority. Use the existing retire operation only with pinned disposition evidence. "
    "Assigned proposed planners must deliver their actual result and receive reject or correct through "
    "decide-plan first; never fabricate assignment, submission or acceptance history. "
    "This advisory grants no authority and does not change the periodic report deadline."
)


class HeartbeatError(ValueError):
    """Fixed boundary failure; no caller content enters diagnostics."""


class QueuePrepublicationError(HeartbeatError):
    """A fixed refusal established before this queue operation can publish."""


_QUEUE_REJECTIONS = {
    "unresolved design criterion": "design_review_required",
    "archive no reclaim": "archive_no_reclaim",
    "queue cleanup headroom reserved": "queue_storage_headroom",
    "queue storage exhausted": "queue_storage_exhausted",
    "request storage exhausted": "request_storage_exhausted",
    "stale queue revision": "stale_queue_revision",
    "roster reconciliation required": "roster_stale",
    "stale roster observation": "roster_stale",
    "cycle reconciliation missing": "cycle_reconciliation_missing",
    "stale native observation": "native_observation_stale",
    "capacity or observation unavailable": "admission_unavailable",
    "task is not ready": "task_not_ready",
    "worker target or pool unavailable": "worker_unavailable",
    "planning area already assigned": "planning_area_assigned",
    "invalid list": "invalid_queue_list",
    "action limit exceeded": "action_limit_exceeded",
    "dependency shortfall is not observed": "dependency_shortfall_unobserved",
}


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


def _limit(limit):
    if type(limit) is not int or limit not in {LIMIT, ready_queue.MAX_BYTES}:
        raise HeartbeatError("invalid storage limit")


def _regular(info, *, limit=LIMIT):
    _limit(limit)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or info.st_mode & 0o077 or info.st_size > limit):
        raise HeartbeatError("unsafe file")


def _directory(info, *, private):
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & (0o077 if private else 0o022)):
        raise HeartbeatError("unsafe directory")


class ArchiveIO:
    """Verified immutable objects under the shared workspace bucket, never a head."""

    def __init__(self, store, family):
        if not isinstance(family, str) or re.fullmatch(r"[0-9a-f]{64}", family) is None:
            raise HeartbeatError("invalid archive family")
        self.store, self.family = store, family
        self.cache = {}
        self.cache_bytes = 0
        self.read_count = self.read_bytes = 0

    @contextmanager
    def directory(self, segment_id, *, create=False):
        if not _token(segment_id):
            raise HeartbeatError("invalid archive segment")
        with self.store.directory(workspace=True) as workspace:
            if workspace is None:
                raise HeartbeatError("archive workspace unavailable")
            fd = os.dup(workspace)
            try:
                _directory(os.fstat(fd), private=True)
                for index, component in enumerate(("implement-queue-archives", self.family, "segments", segment_id)):
                    if create:
                        try:
                            os.mkdir(component, 0o700, dir_fd=fd)
                            os.fsync(fd)
                        except FileExistsError:
                            if index == 3:
                                raise HeartbeatError("archive segment already exists")
                    child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    os.close(fd)
                    fd = child
                    _directory(os.fstat(fd), private=True)
                yield fd
            finally:
                os.close(fd)

    @staticmethod
    def name(reference):
        ready_queue.archive_reference(reference)
        return reference["kind"] + "-" + reference["sha256"]

    def raw(self, reference):
        ready_queue.archive_reference(reference)
        key = (reference["segment_id"], reference["kind"], reference["sha256"], reference["bytes"])
        if key in self.cache:
            return self.cache[key]
        with self.directory(reference["segment_id"]) as directory:
            name = self.name(reference)
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            try:
                before = os.fstat(fd)
                _regular(before, limit=ready_queue.MAX_BYTES)
                if stat.S_IMODE(before.st_mode) != 0o600 or before.st_size != reference["bytes"]:
                    raise HeartbeatError("unsafe archive object")
                data = bytearray()
                while chunk := os.read(fd, reference["bytes"] + 1 - len(data)):
                    data.extend(chunk)
                    if len(data) > reference["bytes"]:
                        raise HeartbeatError("archive object changed")
                after = os.fstat(fd)
                bound = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if (_identity(before) != _identity(after) or _identity(after) != _identity(bound)
                        or len(data) != reference["bytes"] or hashlib.sha256(data).hexdigest() != reference["sha256"]):
                    raise HeartbeatError("archive object changed")
            finally:
                os.close(fd)
        self.read_count += 1
        self.read_bytes += len(data)
        raw = bytes(data)
        if reference["kind"] not in {"predecessor", "chunk"}:
            if self.cache_bytes + len(raw) > ready_queue.MAX_BYTES:
                self.cache.clear()
                self.cache_bytes = 0
            self.cache[key] = raw
            self.cache_bytes += len(raw)
        return raw

    def read(self, reference):
        raw = self.raw(reference)
        if reference["kind"] in {"predecessor", "chunk"}:
            return raw
        value = _decode(raw)
        if ready_queue.encoded(value) != raw:
            raise HeartbeatError("noncanonical archive object")
        if reference["kind"].startswith("chunked-"):
            ready_queue._fields(value, {"type", "kind", "sha256", "bytes", "parts"})
            if (value["type"] != "chunks" or "chunked-" + str(value["kind"]) != reference["kind"]
                    or not ready_queue._matches(value["sha256"], ready_queue._DIGEST)
                    or not ready_queue._integer(value["bytes"], ready_queue.MAX_BYTES + 1, ready_queue.MAX_LOGICAL_BYTES)
                    or not isinstance(value["parts"], list) or not 2 <= len(value["parts"]) <= 8):
                raise HeartbeatError("invalid archive chunks")
            parts = []
            for part in value["parts"]:
                ready_queue.archive_reference(part, {"chunk"})
                parts.append(self.raw(part))
            raw = b"".join(parts)
            if len(raw) != value["bytes"] or hashlib.sha256(raw).hexdigest() != value["sha256"]:
                raise HeartbeatError("archive chunks changed")
            value = _decode(raw)
            if ready_queue.encoded(value) != raw:
                raise HeartbeatError("noncanonical archive object")
        return value

    def lookup(self, state, namespace, key):
        reference = ready_queue.archive_lookup(state["history"]["roots"][namespace], self.family,
                                                namespace, key, self.read)
        if reference is None:
            return None
        value = self.read(reference)
        ready_queue.validate_archive_record(namespace, key, value)
        return {"reference": reference, "value": value}

    def verify(self, state, *, publication=False):
        ready_queue.validate(state, state["identity"])
        history = state["history"]
        checkpoint = self.read(history["checkpoint"])
        ready_queue._fields(checkpoint, {"version", "family", "predecessor", "predecessor_identity",
            "predecessor_revision", "predecessor_sha256", "receipt_first", "receipt_last", "roots",
            "previous_checkpoint", "projected_state_sha256"})
        ready_queue._fields(checkpoint["predecessor_identity"], {"root", "session_id"})
        ready_queue.archive_reference(checkpoint["predecessor"], {"predecessor"})
        if checkpoint["previous_checkpoint"] is not None:
            ready_queue.archive_reference(checkpoint["previous_checkpoint"], {"checkpoint"})
        if (type(checkpoint["version"]) is not int or checkpoint["version"] != 1
                or checkpoint["family"] != self.family or history["family"]["id"] != self.family
                or checkpoint["roots"] != history["roots"]
                or not ready_queue._integer(checkpoint["predecessor_revision"], 1, state["revision"] - 1)
                or not ready_queue._integer(checkpoint["receipt_last"], 1, checkpoint["predecessor_revision"])
                or checkpoint["receipt_last"] != history["receipt_high_water"]
                or checkpoint["predecessor_identity"]["root"] != history.get("checkpoint_root", state["identity"]["root"])
                or not ready_queue._matches(checkpoint["predecessor_identity"]["session_id"], ready_queue._SESSION)
                or checkpoint["predecessor_identity"]["session_id"] in {".", ".."}
                or not ready_queue._integer(checkpoint["receipt_first"], 1, checkpoint["receipt_last"])
                or checkpoint["receipt_last"] - checkpoint["receipt_first"] >= ready_queue.ARCHIVE_RECEIPTS
                or checkpoint["predecessor_sha256"] != checkpoint["predecessor"]["sha256"]
                or not ready_queue._matches(checkpoint["projected_state_sha256"], ready_queue._DIGEST)):
            raise HeartbeatError("invalid archive checkpoint")
        for namespace, reference in history["roots"].items():
            if reference is not None:
                ready_queue.archive_node(self.read(reference), self.family, namespace)
        for task_id, witness in state["dependencies"].items():
            found = self.lookup(state, "tasks", task_id)
            if found is None or ready_queue.dependency_witness(task_id, found) != witness:
                raise HeartbeatError("archive dependency changed")
            del found
            # The authenticated task binds the exact predecessor reference/hash.
            # Raw snapshots are retained and verified when publication or an
            # explicit audit consumes them, not eagerly for ordinary witnesses.
        if publication:
            candidate = {**state, "history": {**history, "checkpoint": None}}
            if ready_queue.digest(candidate) != checkpoint["projected_state_sha256"]:
                raise HeartbeatError("archive projection changed")
            self.raw(checkpoint["predecessor"])

    def stage(self, draft):
        if draft.family != self.family:
            raise HeartbeatError("archive family mismatch")
        with self.directory(draft.segment_id, create=True) as directory:
            for (kind, digest), raw in draft.objects.items():
                reference = {"segment_id": draft.segment_id, "kind": kind, "sha256": digest, "bytes": len(raw)}
                name = self.name(reference)
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
                try:
                    with os.fdopen(fd, "wb", closefd=False) as stream:
                        stream.write(raw)
                        stream.flush()
                        os.fsync(fd)
                finally:
                    os.close(fd)
            os.fsync(directory)
        # Independent reopened-file verification, before head publication.
        for (kind, digest), raw in draft.objects.items():
            reference = {"segment_id": draft.segment_id, "kind": kind, "sha256": digest, "bytes": len(raw)}
            if self.raw(reference) != raw:
                raise HeartbeatError("archive staging changed")


class Store:
    """Descriptor-relative private storage; stable lock inodes are never removed."""

    def __init__(self, home, root, session, *, clock=time.monotonic, sleep=time.sleep, native_dispatch=False):
        self.home = Path(home)
        self.identity = {"root": root, "session_id": session}
        self.path = state_file_for_payload(root, {"session_id": session}, self.home).parent
        self.clock, self.sleep = clock, sleep
        self.native_dispatch = native_dispatch

    @property
    def relocation_fence(self):
        return self.path / RELOCATION

    @contextmanager
    def directory(self, *, create=False, workspace=False, relocating=False):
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
            location = self.path.parent if workspace else self.path
            for component in location.relative_to(self.home).parts:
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
            if not workspace:
                # Lock the stable session directory across an entire native operation.
                # Archive reads use the enclosing workspace, including after a move.
                mode = fcntl.LOCK_EX if relocating else fcntl.LOCK_SH
                try:
                    fcntl.flock(fd, mode | fcntl.LOCK_NB)
                except BlockingIOError as exc:
                    raise HeartbeatError("paused checkout transfer busy") from exc
                if not relocating and self.read(fd, RELOCATION) is not None:
                    raise HeartbeatError("queue belongs to a paused checkout transfer")
            yield fd
        finally:
            os.close(fd)

    def read(self, directory, name, *, limit=LIMIT, with_digest=False, with_bytes=False, digest_only=False):
        _limit(limit)
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except FileNotFoundError:
            return None
        try:
            before = os.fstat(fd)
            _regular(before, limit=limit)
            data = bytearray()
            while chunk := os.read(fd, limit + 1 - len(data)):
                data.extend(chunk)
                if len(data) > limit:
                    raise HeartbeatError("oversized file")
            after = os.fstat(fd)
            bound = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if _identity(before) != _identity(after) or _identity(after) != _identity(bound):
                raise HeartbeatError("changed file")
            if digest_only:
                return hashlib.sha256(data).hexdigest()
            value = _decode(data)
            if name == QUEUE:
                value = ready_queue.storage_decoded(value)
            if with_bytes:
                return value, hashlib.sha256(data).hexdigest(), bytes(data)
            return (value, hashlib.sha256(data).hexdigest()) if with_digest else value
        finally:
            os.close(fd)

    def write(self, directory, name, value, *, exclusive=False, limit=LIMIT):
        _limit(limit)
        data = (ready_queue.storage_encoded(value) if name == QUEUE else
                json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())
        if len(data) > limit:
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
                self.read(directory, name, limit=limit)
                os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
            return hashlib.sha256(data).hexdigest()
        finally:
            os.close(fd)
            if not exclusive:
                try:
                    os.unlink(temporary, dir_fd=directory)
                except FileNotFoundError:
                    pass

    @contextmanager
    def lock(self, directory, name, *, create=False, deadline=None):
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        if create:
            flags |= os.O_CREAT
        fd = os.open(name, flags, 0o600, dir_fd=directory)
        try:
            _regular(os.fstat(fd))
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    remaining = 0.0 if deadline is None else deadline - time.monotonic()
                    if remaining <= 0:
                        yield False
                        return
                    time.sleep(min(0.01, remaining))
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
                or any(type(value[k]) not in {int, float}
                       or not 0 <= value[k] <= ready_queue.MAX_REVISION
                       or not math.isfinite(value[k]) for k in ("started", "next_due"))
                or value["next_due"] < value["started"]
                or any(value[k] is not None and not _token(value[k])
                       for k in ("pending_token", "last_ack_token"))
                or not (value["last_outcome"] in (None, "dispatched", "none") or _token(value["last_outcome"]))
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
            stopped = self._relocated_stop(directory) if value is None else None
            return {"status": "active" if active else "inactive", "epoch": epoch,
                    "generation": value["generation"] if value else "absent",
                    **({"recovery_generation": stopped["generation"]} if stopped else {}),
                    "pending_token": value["pending_token"] if active else None,
                    "interval_seconds": value["interval_seconds"] if value else None,
                    "ticks": value["ticks"] if value else 0, "reviews": value["reviews"] if value else 0}

    @staticmethod
    def queue_unavailable():
        return {"status": "unavailable", "revision": None, "counts": None,
                "state_counts": {}, "ready_ids": [], "shortfall": None,
                "blocked_reasons": {"queue_unavailable": 1}, "capacity_used": None,
                "admission_ready": False}

    def _queue_view(self, directory, epoch, generation, *, reporting=False):
        value = self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES)
        if value is None:
            return ready_queue.summary(None, identity=self.identity, epoch=epoch,
                                       generation=generation, now=self.clock())
        with self.lock(directory, QUEUE_LOCK) as acquired:
            if acquired:
                value = self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES)
            elif not (reporting and isinstance(value, dict) and value.get("delivery")):
                return self.queue_unavailable()
            # A busy writer cannot turn a published delivery into a refill prompt.
            # Only the timer may use the earlier atomic snapshot, validated below.
        history = self._queue_lookup(value)
        # Derive the advisory from the captured snapshot without holding the
        # writer lock. A later claim still validates the current revision and
        # all admission checks under its own generation and queue locks.
        basis = self._current_basis(directory, value, epoch, generation)
        view = ready_queue.summary(value, identity=self.identity, epoch=epoch,
                                   generation=generation, now=self.clock(), require_review=self.native_dispatch, history=history,
                                   gaps=frozenset(basis.get("unresolved", [])))
        if basis:
            opened = ready_queue._records(value, "open-cycle")[-1]
            closes = ready_queue._records(value, "close-cycle")
            last = closes[-1]["result"] if closes else {}
            rows = (last["payload"].get("criterion_coverage", []) if last.get("revision") == value["revision"]
                    and last["payload"]["cycle_id"] == opened["request_id"] else [])
            view["objective_coverage"] = objective_acceptance.remaining_work(basis, rows, limit=ready_queue.DETAIL_LIMIT)
        return view

    def _archive_io(self, family):
        store = self
        if "origin_root" in family:
            store = Store(self.home, family["origin_root"], family["origin_session"])
        return ArchiveIO(store, family["id"])

    def _queue_history(self, value):
        if value is None or value.get("version") != 2:
            return None
        ready_queue.validate(value, self.identity)
        archive = self._archive_io(value["history"]["family"])
        archive.verify(value)
        return archive

    def _queue_lookup(self, value):
        archive = self._queue_history(value)
        return (lambda namespace, key: archive.lookup(value, namespace, key)) if archive else None

    def queue_status(self):
        """Observe only. Missing or unsafe metadata never becomes launch authority."""
        try:
            with self.directory() as directory:
                if directory is None:
                    return ready_queue.summary(None, identity=self.identity, epoch="absent",
                                               generation="absent", now=self.clock())
                epoch, heartbeat, active = self.current(directory)
                generation = heartbeat["generation"] if active else "absent"
                return self._queue_view(directory, epoch, generation)
        except (OSError, ValueError):
            return self.queue_unavailable()

    def _milestone_read(self, directory):
        if directory is None:
            return None
        if self.current(directory)[2]:
            raise HeartbeatError("heartbeat still active")
        captured = self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES, with_digest=True)
        if captured:
            ready_queue.validate(captured[0], self.identity)
            self._queue_history(captured[0])
        return captured

    def check_delivery(self, drafts_sha256):
        """Match a managed preparation before the owner publishes the branch."""
        with self.directory() as directory:
            if directory is None:
                return
            state = self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES)
            if state is None:
                return
            ready_queue.validate(state, self.identity)
            epoch, heartbeat, active = self.current(directory)
            if "delivery" in state:
                boundary = state["delivery"]
                if boundary["phase"] == "PREPARING_DELIVERY":
                    if active or not heartbeat or not ready_queue._matches(drafts_sha256, ready_queue._DIGEST):
                        raise HeartbeatError("delivery review not frozen")
                    ready_queue.require_delivery_quiescence(state, epoch, heartbeat["generation"], self.clock())
                elif boundary["drafts_sha256"] != drafts_sha256:
                    raise HeartbeatError("delivery review changed")
            elif drafts_sha256 and active:
                raise HeartbeatError("active queue requires delivery review")

    def _relocated_stop(self, directory):
        value = self.read(directory, STOPPED)
        if value is None:
            return None
        if (set(value) != {"identity", "transfer", "projection", "revision", "epoch", "revoked_epoch", "generation"}
                or value["identity"] != self.identity
                or not all(ready_queue._matches(value[k], ready_queue._DIGEST) for k in ("transfer", "projection"))
                or not all(_token(value[k]) for k in ("epoch", "revoked_epoch", "generation"))
                or value["epoch"] == value["revoked_epoch"] or not ready_queue._integer(value["revision"], 1)):
            raise HeartbeatError("invalid relocated stop evidence")
        return value

    def _queue_current(self, directory):
        epoch, state, active = self.current(directory)
        if state is None:
            stopped = self._relocated_stop(directory)
            if stopped:
                return stopped["revoked_epoch"] if epoch == "absent" else epoch, stopped, False
        return epoch, state, active

    @contextmanager
    def relocate_paused(self, target, transfer, *, prepared, bound, prepare, recovery=False):
        """Preserve one inactive unsealed queue. Both stores stay fenced across Git."""
        if self.identity["session_id"] != target.identity["session_id"] or self.path == target.path:
            raise HeartbeatError("expected distinct checkouts of the same owner")
        with self.directory(create=not bound, relocating=True) as old, target.directory(create=not bound, relocating=True) as new:
            if old is None or new is None:
                raise HeartbeatError("missing paused transfer store")
            captured = self._milestone_read(old)
            original, checksum = captured or (None, None)
            marker = {"transfer": transfer, "queue": checksum}
            source_marker = self.read(old, RELOCATION)
            target_marker = target.read(new, RELOCATION)
            if recovery and (not bound or not prepared or source_marker != marker or target_marker is not None):
                raise HeartbeatError("completed paused transfer required")
            if ((source_marker or target_marker) and not prepared
                    or source_marker not in (None, marker) or target_marker not in (None, marker)):
                raise HeartbeatError("different paused transfer owns a queue")
            if (target.epoch(new) != "absent" and not recovery) or target.state(new) is not None:
                raise HeartbeatError("target heartbeat already initialized")
            copy = None
            stopped = None
            if original is not None:
                copy = ready_queue.relocate_paused(original, target.identity)
                target._queue_history(copy)
                epoch, state, active = self._queue_current(old)
                roster = original["roster"]
                if (active or state is None or not _token(epoch) or state["epoch"] == epoch
                        or original["generation"] != state["generation"]
                        or roster and roster["generation"] != state["generation"]):
                    raise HeartbeatError("missing matching revoked source generation")
                stopped = {"identity": target.identity, "transfer": transfer,
                           "projection": hashlib.sha256(ready_queue.storage_encoded(copy)).hexdigest(),
                           "revision": copy["revision"], "generation": state["generation"],
                           "epoch": state["epoch"], "revoked_epoch": epoch}
            existing_stop = target._relocated_stop(new)
            if existing_stop is not None and (not prepared or existing_stop != stopped):
                raise HeartbeatError("target stop evidence belongs to another transfer")
            prior = target._milestone_read(new)
            if prior is not None and (not prepared or prior[0] != copy or not source_marker):
                raise HeartbeatError("target queue is occupied")
            if bound:
                if (source_marker != marker or (prior[0] if prior else None) != copy
                        or stopped and prior[1] != stopped["projection"]):
                    raise HeartbeatError("bound queue handoff changed")
                prepare(checksum)
            else:
                prepare(checksum)
                if target_marker is None:
                    target.write(new, RELOCATION, marker)
                if source_marker is None:
                    self.write(old, RELOCATION, marker)
                if copy is not None:
                    # Read-only status uses the stable queue lock immediately after handoff.
                    with target.lock(new, QUEUE_LOCK, create=True) as acquired:
                        if not acquired:
                            raise HeartbeatError("target queue busy")
                        if prior is None:
                            target.write(new, QUEUE, copy, limit=ready_queue.MAX_BYTES)
                        if target._milestone_read(new)[0] != copy:
                            raise HeartbeatError("relocated queue did not verify")
            if stopped:
                with target.lock(new, GENERATION_LOCK, create=True) as acquired:
                    if not acquired:
                        raise HeartbeatError("target generation busy")
                    if existing_stop is None:
                        target.write(new, STOPPED, stopped)
            yield
            if target.read(new, RELOCATION) == marker:
                os.unlink(RELOCATION, dir_fd=new)
                os.fsync(new)

    def milestone_snapshot(self, key, *, require_complete=False, drafts_sha256=None, acceptance_sha256=None):
        """Bind the raw seal, including the archive family, after a verified stop."""
        with self.directory() as directory:
            captured = self._milestone_read(directory)
            if captured is None:
                return None
            state, digest = captured
            if not state["sealed"] or state["sealed"]["handoff_ref"] != "milestone/" + key:
                raise HeartbeatError("missing milestone seal")
            boundary = state.get("delivery")
            if boundary and (boundary["phase"] != "DELIVERING" or boundary["drafts_sha256"] != drafts_sha256):
                raise HeartbeatError("sealed review differs from delivery")
            if require_complete and not ready_queue.milestone_complete(state):
                raise HeartbeatError("unfinished queue work prevents final closure")
            if require_complete:
                last = ready_queue._records(state, "close-cycle")[-1]["result"]["payload"]
                if last["acceptance_sha256"] != acceptance_sha256:
                    raise HeartbeatError("delivery and queue acceptance evidence differ")
            return {"source_session": self.identity["session_id"], "source_revision": state["revision"],
                    "source_sha256": digest}

    def resume_milestone(self, snapshot, receiver, key, *, before_write=None, receiver_root=None):
        """Only the winning commit-owner claim calls this, before heartbeat start."""
        target = Store(self.home, receiver_root or self.identity["root"], receiver, clock=self.clock, sleep=self.sleep)
        with target.directory(create=True) as directory, target.lock(
                directory, GENERATION_LOCK, create=True) as generation:
            if not generation:
                raise HeartbeatError("busy")
            with target.lock(directory, QUEUE_LOCK, create=True) as acquired:
                if not acquired:
                    raise HeartbeatError("busy")
                prior = target._milestone_read(directory)
                if snapshot is None:
                    if prior is not None or (target.identity != self.identity and self.milestone_snapshot(key) is not None):
                        raise HeartbeatError("unexpected prior queue")
                    if before_write:
                        before_write()
                    return
                if not before_write and prior and prior[0]["lineage"] == {**snapshot, "ownership_ref": "milestone/" + key}:
                    if prior[0]["revision"] == snapshot["source_revision"] + 1:
                        return  # Exact replay after publication and before owner settlement.
                if target.identity == self.identity:
                    source = prior
                else:
                    if prior is not None:
                        raise HeartbeatError("destination queue exists")
                    with self.directory() as original:
                        source = self._milestone_read(original)
                if not source or source[1] != snapshot["source_sha256"]:
                    raise HeartbeatError("milestone source changed")
                restored = ready_queue.restore_milestone(source[0], target.identity, snapshot, key,
                                                         source_root=self.identity["root"])
                target._queue_history(restored)
                if prior != target._milestone_read(directory):
                    raise HeartbeatError("milestone destination changed")
                if before_write:
                    before_write()
                target.write(directory, QUEUE, restored, limit=ready_queue.MAX_BYTES)
                if target._milestone_read(directory)[0] != restored:
                    raise HeartbeatError("queue restoration uncertain")

    def _queue_source(self, request):
        """Read one explicitly named sealed predecessor, never discover sessions."""
        if (set(request) != {"request_id", "operation", "payload"}
                or not isinstance(request["payload"], dict)
                or set(request["payload"]) != {"source_session", "source_revision", "source_sha256", "ownership_ref"}):
            raise HeartbeatError("invalid handoff request")
        session = request["payload"]["source_session"]
        if (not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", session)
                or session in {".", "..", self.identity["session_id"]}):
            raise HeartbeatError("invalid source session")
        source = Store(self.home, self.identity["root"], session, clock=self.clock, sleep=self.sleep)
        with source.directory() as directory:
            if directory is None:
                raise HeartbeatError("missing handoff source")
            captured = source.read(directory, QUEUE, limit=ready_queue.MAX_BYTES, with_digest=True)
            if captured is None:
                raise HeartbeatError("missing handoff source")
            value, source_digest = captured
            ready_queue.validate(value, source.identity)
            source._queue_history(value)
            if value["sealed"] is None or value["sealed"]["handoff_ref"].startswith("milestone/"):
                raise HeartbeatError("unsealed or reserved handoff source")
            return {"state": value, "sha256": source_digest}

    def _current_basis(self, directory, state, epoch, generation):
        if self.native_dispatch and state and ready_queue.design_review_current(state, epoch, generation):
            opening = ready_queue._records(state, "open-cycle")[-1]["result"]["payload"]
            return self._check_review_basis(directory, state, opening)
        return {}

    def _check_review_basis(self, directory, state, payload):
        descriptor = payload.get("backlog_sha256")
        if not isinstance(descriptor, str) or not re.fullmatch(r"[0-9a-f]{64}", descriptor):
            raise HeartbeatError("invalid criterion basis")
        name = "implement-design-review-" + descriptor + ".json"
        if state is None or payload.get("backlog_ref") != name:
            raise HeartbeatError("criterion basis is not bound to this queue")
        captured = self.read(directory, name, limit=ready_queue.MAX_BYTES, with_digest=True)
        if captured and stat.S_IMODE(os.stat(name, dir_fd=directory, follow_symlinks=False).st_mode) != 0o600:
            raise HeartbeatError("reviewed design basis must be private mode 0600")
        if captured is None or captured[1] != descriptor:
            raise HeartbeatError("criterion basis is unavailable or changed")
        basis = captured[0]
        if (set(basis) - {"gap_actions", "source_inventory"} != {"schema", "objective_sha256", "snapshot_sha256", "review_sha256", "criteria",
                           "scope", "specification", "unresolved"}
                or basis["schema"] != "implement/design-review-v2"
                or basis["objective_sha256"] != state["objective_sha256"]
                or not all(isinstance(basis[key], str) and re.fullmatch(r"[0-9a-f]{64}", basis[key])
                           for key in ("snapshot_sha256", "review_sha256"))):
            raise HeartbeatError("invalid reviewed design basis")
        expected_scope = state.get("objective_contract_sha256",
                                   objective_acceptance.scope_digest(state["objective_sha256"], {"mode": "design"}))
        if objective_acceptance.scope_digest(basis["objective_sha256"], basis["scope"]) != expected_scope:
            raise HeartbeatError("review differs from the granted objective scope")
        ready_queue._orchestration_payload("open-cycle", payload)
        expected = sorted(({"id": row["id"], "definition_sha256": row["definition_sha256"]}
                           for row in payload["criterion_catalog"]), key=lambda row: row["id"])
        if basis["criteria"] != expected:
            raise HeartbeatError("cycle omitted or changed a reviewed criterion")
        gaps = basis["unresolved"]
        criterion_ids = {c["id"] for c in expected}
        if not isinstance(gaps, list) or any(not isinstance(gap, str) or gap not in criterion_ids for gap in gaps):
            raise HeartbeatError("invalid unresolved design criteria")
        if "gap_actions" in basis and (not isinstance(basis["gap_actions"], dict) or set(basis["gap_actions"]) != set(gaps)
                or any(a not in {"COMPLETE_DESIGN", "RECONCILE_REQUIREMENTS", "RECONCILE_SPECS"}
                       for a in basis["gap_actions"].values())):
            raise HeartbeatError("invalid design gap actions")
        return basis

    def _check_final_assessment(self, directory, prior, payload):
        ready_queue._orchestration_payload("close-cycle", payload)
        opens = ready_queue._records(prior, "open-cycle")
        if not opens or opens[-1]["request_id"] != payload.get("cycle_id"):
            raise HeartbeatError("reconcile the current design cycle")
        opening = opens[-1]["result"]["payload"]
        basis = self._check_review_basis(directory, prior, opening)
        rows = payload.get("criterion_coverage", [])
        verified = {r["id"] for r in rows if r["disposition"] == "verified"}
        if verified.intersection(basis["unresolved"]):
            raise HeartbeatError("unresolved design criteria cannot be accepted")
        exhausted = any(a.get("cause") == "backlog_exhausted" for a in payload.get("actions", []))
        key = payload.get("acceptance_sha256")
        complete = bool(rows) and len(verified) == len(rows) and exhausted
        if not complete and key is None:
            return
        if not complete or not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
            raise HeartbeatError("final assessment requires complete objective evidence")
        packet = self.read(directory, "implement-acceptance-" + key + ".json", with_digest=True,
                           limit=ready_queue.MAX_BYTES)
        if not packet or packet[1] != key:
            raise HeartbeatError("objective acceptance receipt missing or changed")
        candidate = (prior.get("roster") or {}).get("base_id")
        if not candidate or packet[0].get("scope") != basis["scope"].get("project_scope", "."):
            raise HeartbeatError("acceptance requires the current project and observed integration candidate")
        objective_acceptance.validate(packet[0], objective=prior["objective_sha256"], basis=opening["backlog_sha256"],
                                      plan=prior["plan_sha256"], candidate=candidate)
        objective_acceptance.check_candidate(self.identity["root"], packet[0], basis)
        if self.native_dispatch and basis["scope"].get("delivery") != "local":
            ref = packet[0].get("integration_ref")
            if not objective_acceptance.current_integration(self.identity["root"], ref, candidate):
                raise HeartbeatError("refresh the accepted integration ref before final verification")
            return {"ref": ref, "candidate": candidate}

    def queue_apply(self, generation, expected_revision, request_file):
        if (not _token(generation) or type(expected_revision) is not int
                or not 0 <= expected_revision <= ready_queue.MAX_REVISION
                or not isinstance(request_file, (str, Path))):
            raise HeartbeatError("invalid queue action")
        path = Path(request_file)
        if (not path.is_absolute() or str(path) != str(request_file) or path.parent != self.path
                or not REQUEST_NAME.fullmatch(path.name)):
            raise HeartbeatError("invalid queue request path")
        deadline = time.monotonic() + QUEUE_LOCK_WAIT_SECONDS
        with self.directory() as directory:
            if directory is None:
                raise HeartbeatError("missing heartbeat")
            with self.lock(directory, GENERATION_LOCK, deadline=deadline) as generation_acquired:
                if not generation_acquired:
                    raise QueuePrepublicationError("queue_busy")
                with self.lock(directory, QUEUE_LOCK, create=True, deadline=deadline) as acquired:
                    if not acquired:
                        raise QueuePrepublicationError("queue_busy")
                    epoch, heartbeat, active = self._queue_current(directory)
                    if heartbeat is None or heartbeat["generation"] != generation:
                        raise HeartbeatError("stale queue generation")
                    execution_active = active
                    request = self.read(directory, path.name, limit=ready_queue.MAX_BYTES)
                    if request is None:
                        raise HeartbeatError("missing queue request")
                    # Requests are exactly 0600, while historical state retains
                    # the shared owner-only regular-file discipline.
                    info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
                    if stat.S_IMODE(info.st_mode) != 0o600:
                        raise HeartbeatError("unsafe queue request")
                    captured = self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES, with_bytes=True)
                    prior = captured[0] if captured else None
                    relocated = "projection" in heartbeat
                    if relocated and (not prior or prior["revision"] < heartbeat["revision"]
                                      or prior["generation"] != generation
                                      or prior["revision"] == heartbeat["revision"] and captured[1] != heartbeat["projection"]):
                        raise HeartbeatError("relocated queue differs from stopped generation")
                    archive_io = self._queue_history(prior)
                    history = (lambda namespace, key: archive_io.lookup(prior, namespace, key)) if archive_io else None
                    recorded = prior and any(item["request_id"] == request.get("request_id") for item in ready_queue.receipts(prior))
                    if not recorded and archive_io is not None and _token(request.get("request_id")):
                        recorded = history("requests", request["request_id"]) is not None
                    if execution_active and not recorded and request.get("operation") == "open-cycle" and isinstance(request.get("payload"), dict):
                        cycle_token = request["payload"].get("heartbeat_token")
                        if cycle_token is not None and cycle_token != heartbeat["pending_token"]:
                            raise HeartbeatError("cycle token is not pending")
                    adopted = self._queue_source(request) if execution_active and prior is None and request.get("operation") == "adopt" else None
                    archival = None
                    if execution_active and not recorded and request.get("operation") == "archive" and prior is not None:
                        family = ready_queue.archive_family(prior, request["request_id"])
                        archive_io = archive_io or self._archive_io(family)
                        archival = {"draft": ready_queue.ArchiveDraft(family["id"], opaque(), archive_io.read),
                                    "source_bytes": captured[2],
                                    "last_ack_cycle": heartbeat["last_outcome"] if heartbeat["last_ack_token"] else None}
                    integration = None
                    if (not recorded and request.get("operation") == "open-cycle"
                            and isinstance(request.get("payload"), dict) and "criterion_catalog" in request["payload"]):
                        self._check_review_basis(directory, prior, request["payload"])
                    if (not recorded and self.native_dispatch and request.get("operation") == "close-cycle"
                            and prior and "criterion_coverage" in request.get("payload", {})):
                        integration = self._check_final_assessment(directory, prior, request["payload"])
                    basis = {}
                    if not recorded and request.get("operation") in {"claim", "accept", "decide-plan", "close-cycle"}:
                        basis = self._current_basis(directory, prior, epoch, generation)
                    try:
                        value, result = ready_queue.apply(prior, request, expected_revision=expected_revision,
                                                         identity=self.identity, epoch=epoch, generation=generation,
                                                         now=self.clock(), active=execution_active,
                                                         generation_started=heartbeat["started"] if execution_active else 0.0,
                                                         adopted=adopted, history=history, archive=archival,
                                                         relocated_boundary=relocated and prior["revision"] == heartbeat["revision"],
                                                         gaps=frozenset(basis.get("unresolved", [])))
                    except ready_queue.QueueError as exc:
                        # The pure transition cannot persist a snapshot. Only
                        # these fixed failures have a confirmed no-publication phase.
                        reason = _QUEUE_REJECTIONS.get(str(exc))
                        if reason is None:
                            raise
                        raise QueuePrepublicationError(reason) from exc
                    admission = (request["operation"] in {"claim", "assign-planner", "accept"}
                                 or request["operation"] == "decide-plan" and request["payload"]["decision"] == "accept")
                    if (self.native_dispatch and admission and not result.get("replayed") and not value.get("delivery")
                            and not ready_queue.design_review_current(prior, epoch, generation)):
                        raise QueuePrepublicationError("design_review_required")
                    if self.native_dispatch and admission and not result.get("replayed") and not value.get("delivery"):
                        task = value["tasks"].get(request["payload"].get("task_id"))
                        if task and ready_queue.unresolved_design(task["spec"], set(basis.get("unresolved", []))):
                            raise QueuePrepublicationError("design_review_required")
                    current_epoch, current_heartbeat, active = self._queue_current(directory)
                    if (active != execution_active or current_epoch != epoch or current_heartbeat is None
                            or current_heartbeat["generation"] != generation):
                        raise HeartbeatError("revoked queue operation")
                    if not result.get("replayed"):
                        if archival is not None:
                            archive_io.stage(archival["draft"])
                            archive_io.verify(value, publication=True)
                        elif value.get("version") == 2:
                            self._archive_io(value["history"]["family"]).verify(value)
                        current_epoch, current_heartbeat, active = self._queue_current(directory)
                        predecessor_matches = (
                            self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES, with_digest=True) == (prior, captured[1])
                            if captured else self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES) is None)
                        if (active != execution_active or current_epoch != epoch or current_heartbeat is None
                                or current_heartbeat["generation"] != generation or not predecessor_matches):
                            raise HeartbeatError("archive predecessor changed")
                        queue_digest = self.write(directory, QUEUE, value, limit=ready_queue.MAX_BYTES)
                        operation = request["operation"]
                        cycle_decision = operation in {"close-cycle", "seal", "prepare-delivery",
                                                       "freeze-delivery", "refresh-delivery"}
                        paired_observation = (operation == "observe-native-capacity" and execution_active
                                              and result["native_capacity"]["complete"]
                                              and value["sealed"] is None and "delivery" not in value)
                        if (cycle_decision or prior is None or value["tasks"] != prior["tasks"]
                                or paired_observation
                                or operation in {"assign-planner", "submit-plan", "decide-plan", "open-cycle"}):
                            self._record_stop_coverage(directory, value, queue_digest, epoch, generation,
                                                       cycle_decision=cycle_decision, history=history,
                                                       paired_observation=paired_observation, integration=integration)
                    current_epoch, current_heartbeat, active = self._queue_current(directory)
                    if (active != execution_active or current_epoch != epoch or current_heartbeat is None
                            or current_heartbeat["generation"] != generation):
                        # Publication may have happened. Keep the obligation for
                        # reconciliation; never report an unused reservation.
                        raise HeartbeatError("unconfirmed queue publication")
                    return result

    def _queue_notice(self, directory, epoch, generation) -> tuple[bool, str]:
        try:
            view = self._queue_view(directory, epoch, generation, reporting=True)
            if view.get("delivery"):
                return True, (f"Delivery status: {view['delivery']['phase']}. "
                              "Report status, outstanding review and safety checks only. No backlog refill.")
            if view["status"] == "current":
                counts = view["counts"]
                details = view["tasks"][:4]
                tasks = "; ".join(
                    f"{task['id']} [{task['execution_mode']}]: "
                    f"{task['readiness_reason'] or task['launch_reason'] or 'ready'}"
                    for task in details
                )
                tail = (f" Tasks: {tasks}." if tasks else " No queued tasks.")
                if len(view["tasks"]) > len(details) or view["tasks_truncated"]:
                    tail += " Task details truncated; inspect queue-status for the bounded list."
                pools = view["pools"]
                native = view["native_capacity"]
                cycle = view["orchestration"]
                refill = next((action for action in cycle["outstanding_actions"] if action["id"] == "refill"), None)
                tail += (f" Pending planner acceptance {cycle['pending_acceptance']}; "
                         f"cycle failure {cycle['orchestration_failed']}; "
                         f"refill {refill['cause'] + ':' + refill['next_action_ref'] if refill else 'requires current cycle action' }.")
                coverage = cycle.get("criterion_coverage")
                if coverage is not None:
                    tail += (f" Reviewed criteria {coverage['total']}, verified {coverage['verified']}, "
                             f"planned or local {coverage['task'] + coverage['plan'] + coverage['lead']}, "
                             f"externally held {coverage['external']}.")

                def shown(value):
                    return "unknown" if value is None else str(value)

                capacity = "; ".join(
                    f"{name} {shown(pools[name]['active'])} active/"
                    f"{shown(pools[name]['charged'])} charged/{pools[name]['limit']}"
                    for name in ("planning", "implementation")
                )
                return False, (
                        f" Internal scheduling only. Coding tasks planned {counts['planned_coding']}; "
                        f"prepared {counts['ready_coding']}; dispatchable now {counts['dispatchable_coding']}; "
                        f"shortfall {view['shortfall']}; "
                        f"{capacity}; lead {view['lead_count']}; "
                        f"total {shown(view['total_active'])} active/"
                        f"{shown(view['total_charged'])} charged/{view['total_limit']}; "
                        f"native ceiling {shown(native['limit_total'])}, "
                        f"open handles {shown(native['open_count'])}, "
                        f"charged slots {shown(native['charged'])}. "
                        "Refresh native roster, capacity and resources before any reservation." + tail)
            if view["status"] == "absent":
                return False, " Ready queue is uninitialized; reconcile predecessor obligations before creating it."
            if view["status"] == "sealed":
                return False, " Ready queue is sealed for explicit handoff; it grants no new dispatch."
            if view["status"] == "reconciliation_required":
                return False, (" Queue readiness unknown. Fresh native roster and base reconciliation are required; "
                               "do not report stale readiness as zero.")
        except (OSError, ValueError):
            pass
        return False, " Ready queue unavailable; retain reservations and report the limitation before new dispatch."

    def start(self, expected_epoch, expected_generation, minutes=DEFAULT_INTERVAL_MINUTES):
        if (not _token(expected_epoch, absent=True) or not _token(expected_generation, absent=True)
                or type(minutes) is not int or not 1 <= minutes <= 60):
            raise HeartbeatError("invalid start")
        with self.directory(create=True) as directory, self.lock(directory, GENERATION_LOCK, create=True) as generation_acquired:
            if not generation_acquired:
                raise HeartbeatError("busy")
            with (self.lock(directory, STATE_LOCK, create=True) as acquired,
                  self.lock(directory, START_LOCK, create=True) as start_acquired):
                if not acquired or not start_acquired:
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

    def _record_stop_coverage(self, directory, queue, queue_digest, epoch, generation, *, cycle_decision, history,
                              paired_observation=False, integration=None):
        # Derive the decision while publishing an already validated transition.
        # A crash between writes leaves a digest mismatch and requires a new cycle.
        now = self.clock()
        closes = ready_queue._records(queue, "close-cycle")
        reason = ready_queue.VOLUNTARY_REASONS["stale_cycle"]
        if cycle_decision:
            basis = self._current_basis(directory, queue, epoch, generation)
            reason = ready_queue.voluntary_stop(queue, identity=self.identity, epoch=epoch, generation=generation,
                                                now=now, history=history, gaps=frozenset(basis.get("unresolved", [])))
        elif paired_observation and ready_queue.design_review_current(queue, epoch, generation):
            # Capacity publication already validated the matching, fresh roster.
            opened = ready_queue._records(queue, "open-cycle")[-1]["request_id"]
            is_open = not closes or closes[-1]["result"]["payload"]["cycle_id"] != opened
            reason = ready_queue.VOLUNTARY_REASONS["review_scope" if is_open else "open_review"]
        elif paired_observation and self.native_dispatch:
            reason = ready_queue.VOLUNTARY_REASONS["legacy"]
        tasks = [(key, task["state"], len(task["attempts"]), len(task["replans"]))
                 for key, task in sorted(queue["tasks"].items())]
        rows = closes[-1]["result"]["payload"].get("criterion_coverage", []) if closes else []
        if (self.native_dispatch and reason is None and queue["sealed"] is None and "delivery" not in queue
                and rows and all(row["disposition"] == "verified" for row in rows)):
            opening = ready_queue._records(queue, "open-cycle")[-1]["result"]["payload"]
            if self._check_review_basis(directory, queue, opening)["scope"].get("delivery") == "local":
                reason = ready_queue.VOLUNTARY_REASONS["final_delivery"]
        coverage = sorted((row["id"], row["disposition"], row["owner"], row["next_action_ref"],
                           row["evidence_sha256"]) for row in rows)
        plans = [receipt["request_id"] for receipt in ready_queue._records(queue)
                 if receipt["result"]["operation"] in {"assign-planner", "submit-plan", "decide-plan"}]
        native = ready_queue._latest_native(queue)
        roster = queue.get("roster")
        observed = min(now, roster["observed_at"], native["observed_at"]) if roster and native else 0
        codes = {message: code for code, message in ready_queue.VOLUNTARY_REASONS.items()}
        action = codes[reason] if reason else None
        next_item = next(({"criterion": row["id"], "reference": row["next_action_ref"]}
                          for row in rows if row["disposition"] == action), None)
        waiting = None
        if action is None and queue["sealed"] is None and "delivery" not in queue:
            waiting = next(({"criterion": row["id"], "owner": row["owner"], "revisit": row["revisit_ref"]}
                            for row in rows if row["disposition"] == "external"), None)
        self.write(directory, STOP_COVERAGE, {
            "identity": self.identity, "epoch": epoch, "generation": generation, "queue_sha256": queue_digest,
            "observed_at": observed, "sealed": queue["sealed"] is not None, "action": action,
            "next_item": next_item, "waiting": waiting, "integration": integration, "progress": ready_queue.digest(
                [tasks, coverage, plans, ready_queue._criterion_definitions(queue),
                 closes[-1]["result"]["payload"].get("acceptance_sha256") if closes else None]),
        })

    def _voluntary_observation(self, directory, epoch, generation):
        # Bound Stop to one queue file digest and a compact receipt. It never
        # expands the hot queue or reads the archived history under the host deadline.
        current = self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES, digest_only=True)
        receipt = self.read(directory, STOP_COVERAGE)
        reason = ready_queue.VOLUNTARY_REASONS["stale_cycle"]
        progress = None
        waiting = None
        if current is None:
            reason = ready_queue.VOLUNTARY_REASONS["first_cycle"]
        elif (receipt and receipt.get("identity") == self.identity and receipt.get("epoch") == epoch
              and receipt.get("generation") == generation):
            if (not ready_queue._matches(receipt.get("progress"), ready_queue._DIGEST)
                    or not ready_queue._matches(receipt.get("queue_sha256"), ready_queue._DIGEST)
                    or type(receipt.get("sealed")) is not bool
                    or not ready_queue._number(receipt.get("observed_at"))
                    or "action" not in receipt
                    or not (receipt["action"] is None or isinstance(receipt["action"], str)
                            and receipt["action"] in ready_queue.VOLUNTARY_REASONS)):
                raise HeartbeatError("invalid Stop coverage")
            progress = receipt["progress"]
            if receipt.get("queue_sha256") != current:
                # An observation-only transaction cannot prove new progress.
                # A different file digest always requires fresh reconciliation.
                return reason, ready_queue.digest([generation, progress, reason]), current, None
            age = self.clock() - receipt["observed_at"]
            if receipt["action"] is None:
                reason = None
            else:
                reason = ready_queue.VOLUNTARY_REASONS.get(receipt["action"], reason)
                item = receipt.get("next_item")
                if item is not None:
                    if (not isinstance(item, dict) or not ready_queue._matches(item.get("criterion"), ready_queue._ID)
                            or not ready_queue._reference(item.get("reference"))):
                        raise HeartbeatError("invalid Stop action reference")
                    reason += f" Criterion {item['criterion']}. Next action reference {item['reference']}."
            if not reason and not receipt["sealed"] and not 0 <= age <= ready_queue.FRESH_SECONDS:
                reason = ready_queue.VOLUNTARY_REASONS["stale_roster"]
            if not reason and receipt.get("integration") is not None:
                proof = receipt["integration"]
                if not objective_acceptance.current_integration(self.identity["root"], proof["ref"], proof["candidate"]):
                    reason = ready_queue.VOLUNTARY_REASONS["stale_cycle"]
            if reason is None and receipt.get("waiting") is not None:
                row = receipt["waiting"]
                if (receipt["sealed"] or not isinstance(row, dict)
                        or not ready_queue._matches(row.get("criterion"), ready_queue._ID)
                        or not ready_queue._matches(row.get("owner"), ready_queue._WORKER)
                        or not row["owner"].startswith("external:") or not ready_queue._reference(row.get("revisit"))):
                    raise HeartbeatError("invalid Stop wait reference")
                waiting = (f"Implementation remains unfinished. Waiting on {row['owner']} for "
                           f"criterion {row['criterion']}. Revisit on {row['revisit']}.")
        return reason, ready_queue.digest([generation, progress, reason]), current, waiting

    def stop_review(self, *, continued=False):
        """Observe for the shared arbiter. Only the final decision has effects."""
        with self.directory() as directory:
            if directory is None:
                return None, {}
            epoch, state, active = self.current(directory)
            generation = state["generation"] if state else None
            if not active:
                return None, {}
            reason, fingerprint, queue_digest, _ = self._voluntary_observation(directory, epoch, generation)
            decision = {}
            diagnosis = False
            if reason:
                previous = self.read(directory, STOP_ATTEMPT)
                if (continued and previous and previous.get("identity") == self.identity
                        and previous.get("fingerprint") == fingerprint):
                    if previous.get("diagnosis"):
                        decision = {"continue": False, "stopReason": "Implement coordination made no progress. "
                                    "Work remains unfinished. " + reason}
                    else:
                        diagnosis = True
                        decision = {"decision": "block", "reason": "Diagnose the unchanged Implement action with "
                                    "troubleshoot within the remaining repair budget. Record its cause or a blocked "
                                    "checkpoint and continue independent work. " + reason}
                else:
                    decision = {"decision": "block", "reason": reason}
            return (epoch, generation, queue_digest, fingerprint, diagnosis), decision

    def finish_stop(self, observation, outcome, *, local_terminal=False):
        """Fence the arbiter decision without revoking a later generation."""
        prior_epoch, prior_generation, queue_digest, fingerprint, diagnosis = observation
        with self.directory() as directory:
            if directory is None:
                return {"continue": False, "stopReason": "Implement lifecycle changed during Stop. Reconcile on resume."}
            with self.lock(directory, GENERATION_LOCK, create=True, deadline=time.monotonic() + POLL_SECONDS) as acquired:
                terminal = outcome.get("continue") is False
                peer_terminal = terminal and not local_terminal
                # Queue writers and timers can hold the generation and state locks
                # concurrently. Only an independent peer end can fence a writer.
                # A local no-progress decision must compare under the queue writer's lock.
                guard = (self.lock(directory, START_LOCK, create=True, deadline=time.monotonic() + POLL_SECONDS)
                         if peer_terminal and not acquired else nullcontext(acquired))
                with guard as fenced:
                    epoch, state, active = self.current(directory)
                    if (epoch, state["generation"] if state else None) != (prior_epoch, prior_generation):
                        if outcome.get("continue") is False:
                            return outcome
                        return {"continue": False, "stopReason": "Implement lifecycle changed during Stop. Reconcile on resume."}
                    if not fenced:
                        if peer_terminal:
                            warning = "Implement generation fencing is unconfirmed while a concurrent lifecycle transition is still busy."
                            return {**outcome, "systemMessage": " ".join(filter(None, (outcome.get("systemMessage"), warning)))}
                        retry = "A queue update is in progress. Wait for it and reconcile its result."
                        self.write(directory, STOP_ATTEMPT, {"identity": self.identity, "fingerprint": fingerprint})
                        if outcome.get("decision") == "block":
                            retry = outcome["reason"] + "\n" + retry
                        return {"decision": "block", "reason": retry}
                    if active and (not terminal or local_terminal):
                        _, current_progress, current, waiting = self._voluntary_observation(
                            directory, epoch, prior_generation)
                        if current != queue_digest or current_progress != fingerprint:
                            retry = "The queue changed during Stop. Reconcile its current work."
                            if outcome.get("decision") == "block":
                                retry = outcome["reason"] + "\n" + retry
                            return {"decision": "block", "reason": retry}
                        if waiting and outcome.get("continue") is True and outcome.get("decision") != "block":
                            messages = (outcome.get("systemMessage"), waiting)
                            outcome = {**outcome, "systemMessage": " ".join(filter(None, messages))}
                    if outcome.get("decision") == "block" and outcome.get("continue") is not False:
                        if active and fingerprint is not None:
                            self.write(directory, STOP_ATTEMPT,
                                       {"identity": self.identity, "fingerprint": fingerprint, "diagnosis": diagnosis})
                        if self.epoch(directory) != epoch:
                            return {"continue": False, "stopReason": "Implement was interrupted."}
                    else:
                        self.write(directory, EPOCH, {"version": 1, "identity": self.identity, "epoch": opaque()})
                    return outcome

    def invalidate(self, generation=None, *, require_coverage=False, reason=None):
        # Explicit stops fence the generation through publication. Native lifecycle
        # revocation bypasses both locks so a stalled writer cannot prevent a stop.
        with self.directory(create=generation is None) as directory:
            if directory is None:
                if generation is not None:
                    raise HeartbeatError("missing generation")
                return {"status": "inactive"}
            guard = self.lock(directory, GENERATION_LOCK, create=True) if generation is not None else nullcontext(True)
            with guard as acquired:
                stopped = {"status": "inactive"}
                if not acquired:
                    raise HeartbeatError("busy")
                if generation is not None:
                    value = self.state(directory)
                    if not _token(generation) or not value or value["generation"] != generation:
                        raise HeartbeatError("stale stop")
                    if require_coverage:
                        epoch, _, active = self.current(directory)
                        if active:
                            continuation, _, _, waiting = self._voluntary_observation(directory, epoch, generation)
                            if continuation:
                                raise HeartbeatError("voluntary stop needs current whole-scope evidence")
                            if waiting:
                                stopped["systemMessage"] = waiting
                    if reason == "delivery":
                        queue = self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES)
                        if (not queue or queue["generation"] != generation
                                or queue.get("delivery", {}).get("phase") != "DELIVERING"):
                            raise HeartbeatError("delivery stop requires the current frozen queue")
                    if reason:
                        self.write(directory, "implement-explicit-stop.json",
                                   {"identity": self.identity, "generation": generation, "reason": reason})
                self.epoch(directory)
                self.write(directory, EPOCH, {"version": 1, "identity": self.identity, "epoch": opaque()})
                return stopped

    def acknowledge(self, generation, token, cycle_id):
        if not _token(generation) or not _token(token) or not _token(cycle_id):
            raise HeartbeatError("invalid acknowledgment")
        with self.directory() as directory:
            if directory is None:
                raise HeartbeatError("missing state")
            with self.lock(directory, QUEUE_LOCK) as queue_acquired, self.lock(directory, STATE_LOCK) as acquired:
                if not acquired or not queue_acquired:
                    raise HeartbeatError("busy")
                epoch, value, active = self.current(directory)
                if not active or value["generation"] != generation:
                    raise HeartbeatError("stale acknowledgment")
                queue = self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES)
                if queue is None:
                    raise HeartbeatError("completed orchestration cycle required")
                self._queue_history(queue)
                repeated = value["pending_token"] is None and value["last_ack_token"] == token
                ready_queue.cycle_for_ack(queue, self.identity, epoch, generation, token, cycle_id, replay=repeated)
                if value["pending_token"] is None and value["last_ack_token"] == token:
                    if value["last_outcome"] != cycle_id:
                        raise HeartbeatError("changed acknowledgment")
                    return {"status": "acknowledged", "unchanged": True}
                if value["pending_token"] != token:
                    raise HeartbeatError("stale token")
                value.update(pending_token=None, last_ack_token=token, last_outcome=cycle_id,
                             reviews=value["reviews"] + 1)
                self.write(directory, STATE, value)
                if self.epoch(directory) != epoch:
                    raise HeartbeatError("revoked acknowledgment")
                return {"status": "acknowledged", "unchanged": False}

    @contextmanager
    def _coordination_locks(self, directory):
        # A losing observer must not take the state lock away from the queue holder.
        with self.lock(directory, QUEUE_LOCK) as queued:
            if not queued:
                yield False
                return
            with self.lock(directory, STATE_LOCK) as acquired:
                yield acquired

    def _coordination_notice(self, directory, epoch, generation, emit):
        """Best-effort event observation; no timer, queue or report-token mutation."""
        try:
            with self._coordination_locks(directory) as acquired:
                if not acquired:
                    return False
                observed_epoch, value, active = self.current(directory)
                if (not active or observed_epoch != epoch or value["generation"] != generation
                        or value["pending_token"] is not None or self.clock() >= value["next_due"]):
                    return False
                queue = self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES)
                if queue is None or queue.get("delivery"):
                    return False
            # Derivation scans retained history and can outlast a writer's bounded
            # lock wait. Keep that work outside both coordination locks, then
            # discard the result if either execution or its queue snapshot moved.
            history = self._queue_lookup(queue)
            basis = self._current_basis(directory, queue, epoch, generation)
            debt = ready_queue.coordination_status(queue, identity=self.identity, epoch=epoch,
                                                   generation=generation, now=self.clock(), require_review=self.native_dispatch, history=history,
                                                   gaps=frozenset(basis.get("unresolved", [])))
            with self._coordination_locks(directory) as acquired:
                if not acquired:
                    return False
                observed_epoch, value, active = self.current(directory)
                if (not active or observed_epoch != epoch or value["generation"] != generation
                        or value["pending_token"] is not None or self.clock() >= value["next_due"]
                        or self.read(directory, QUEUE, limit=ready_queue.MAX_BYTES) != queue):
                    return False
                prior = self.read(directory, ADVISORY)
                if prior is not None and (
                        set(prior) != {"version", "identity", "epoch", "generation", "fingerprint"}
                        or type(prior["version"]) is not int or prior["version"] != 1
                        or prior["identity"] != self.identity
                        or not all(_token(prior[k]) for k in ("epoch", "generation"))
                        or not isinstance(prior["fingerprint"], str)
                        or not re.fullmatch(r"[0-9a-f]{64}", prior["fingerprint"])):
                    raise HeartbeatError("invalid advisory")
                record = {"version": 1, "identity": self.identity, "epoch": epoch,
                          "generation": generation, "fingerprint": debt["fingerprint"]}
                if prior == record:
                    return False
                self.write(directory, ADVISORY, record)
                final_epoch, final, active = self.current(directory)
                if (not active or final_epoch != epoch or final["generation"] != generation
                        or final["pending_token"] is not None or self.clock() >= final["next_due"]
                        or not any(debt["counts"].values())):
                    return False
                counts = "; ".join(f"{key}: {count}" for key, count in debt["counts"].items())
                actions = "; ".join(f"{item['operation']} {item['task_id']}" for item in debt["next_actions"])
                next_steps = f" Next actions (recheck before acting): {actions}." if actions else ""
                emit({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                      f"{COORDINATION_PROMPT} Observed debt: {counts}.{next_steps} Epoch: {epoch}; generation: {generation}."}})
                return True
        except (OSError, ValueError):
            # Advisory custody or observation failures never suppress reporting.
            return False

    def wait_once(self, emit, *, coordination=True):
        with self.directory() as directory:
            if directory is None:
                return
            epoch, initial, active = self.current(directory)
            if not active:
                return
            if coordination and self._coordination_notice(directory, epoch, initial["generation"], emit):
                # Async context is delivered only when this hook completes.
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
                    # Observe the queue before taking STATE to respect writer lock order.
                    delivery, notice = self._queue_notice(directory, epoch, value["generation"])
                    with self.lock(directory, STATE_LOCK) as acquired:
                        if not acquired:
                            return
                        observed_epoch, value, active = self.current(directory)
                        if (not active or observed_epoch != epoch or value["generation"] != initial["generation"]
                                or value["timer"] != owner or self.clock() < value["next_due"]):
                            return
                        if not delivery:
                            value["pending_token"] = value["pending_token"] or opaque()
                            value["ticks"] += 1
                        value["next_due"] = self.clock() + value["interval_seconds"]
                        self.write(directory, STATE, value)
                    if not delivery:
                        notice = (f"{PROMPT}{notice} Epoch: {epoch}; generation: {value['generation']}; "
                                  f"token: {value['pending_token']}.")
                    # Publication is not delivery. Stop can still invalidate queued context.
                    final_epoch, final, active = self.current(directory)
                    if (active and final_epoch == epoch and final["generation"] == value["generation"]
                            and final["pending_token"] == value["pending_token"]):
                        emit({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": notice}})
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
    return Store(home, root, session, native_dispatch=True)


def arbiter_store(entry, payload):
    if payload.get("hook_event_name") != "Stop" or _worker(payload):
        return None
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        raise HeartbeatError("invalid native Stop origin")
    return _binding(entry, payload.get("session_id"), resolve_root(cwd), hook=True)


def run_cli(argv, entry):
    parser = argparse.ArgumentParser(description="Private native Implement heartbeat owner.", allow_abbrev=False)
    parser.add_argument("action", choices=("status", "start", "review-ack", "stop", "queue-status", "queue-apply"))
    parser.add_argument("--origin-root", required=True)
    parser.add_argument("--session-id", required=True)
    parser.add_argument("--expected-epoch")
    parser.add_argument("--expected-generation")
    parser.add_argument("--interval-minutes", type=int)
    parser.add_argument("--generation")
    parser.add_argument("--token")
    parser.add_argument("--cycle-id")
    parser.add_argument("--expected-revision")
    parser.add_argument("--request-file")
    parser.add_argument("--reason", choices=("user-stop", "checkpoint", "delivery", "host-limit", "interval-change"))
    args = parser.parse_args(argv)
    try:
        flags = {key for key in ("expected_epoch", "expected_generation", "interval_minutes", "generation", "token", "cycle_id",
                                "expected_revision", "request_file", "reason")
                 if getattr(args, key) is not None}
        allowed = {"status": set(), "start": {"expected_epoch", "expected_generation", "interval_minutes"},
                   "review-ack": {"generation", "token", "cycle_id"}, "stop": {"generation", "reason"},
                   "queue-status": set(), "queue-apply": {"generation", "expected_revision", "request_file"}}[args.action]
        required = allowed - {"interval_minutes", "reason"}
        if flags - allowed or not required <= flags or resolve_root(os.getcwd()) != args.origin_root:
            raise HeartbeatError("invalid action")
        if any(sum(word == flag or word.startswith(flag + "=") for word in argv) > 1 for flag in ("--origin-root", "--session-id", "--expected-epoch",
               "--expected-generation", "--interval-minutes", "--generation", "--token", "--cycle-id",
               "--expected-revision", "--request-file", "--reason")):
            raise HeartbeatError("duplicate option")
        store = _binding(entry, args.session_id, args.origin_root)
        if args.action == "status":
            result = store.status()
        elif args.action == "start":
            result = store.start(args.expected_epoch, args.expected_generation,
                                 DEFAULT_INTERVAL_MINUTES if args.interval_minutes is None else args.interval_minutes)
        elif args.action == "review-ack":
            result = store.acknowledge(args.generation, args.token, args.cycle_id)
        elif args.action == "queue-status":
            result = store.queue_status()
        elif args.action == "queue-apply":
            if (not re.fullmatch(r"0|[1-9][0-9]{0,18}", args.expected_revision)
                    or int(args.expected_revision) > ready_queue.MAX_REVISION):
                raise HeartbeatError("invalid queue revision")
            result = store.queue_apply(args.generation, int(args.expected_revision), args.request_file)
            if result.get("status") == "orchestration_recorded":
                # Full orchestration evidence belongs in the canonical receipt.
                # Do not retransmit every action/unit on each acknowledgment.
                result = {"status": result["status"], "operation": result["operation"],
                          "revision": result["revision"], "replayed": bool(result.get("replayed")),
                          "dispatch_allowed": False}
        else:
            result = store.invalidate(args.generation, require_coverage=args.reason is None, reason=args.reason)
        print(json.dumps(result, sort_keys=True))
        return 0
    except QueuePrepublicationError as exc:
        # A matching error string outside the proven phase remains uncertain.
        # Never reflect unknown exception content, even for this internal type.
        reason = str(exc)
        if reason in {*_QUEUE_REJECTIONS.values(), "queue_busy", "design_review_required"}:
            print(json.dumps({"status": "rejected", "reason": reason,
                              "dispatch_allowed": False}, sort_keys=True))
        else:
            print("Implement heartbeat operation unconfirmed; reread status and reconcile identity or state.", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Implement heartbeat operation unconfirmed; reread status and reconcile identity or state.", file=sys.stderr)
        return 1


def _queue_command_event(payload, entry, identity):
    """Recognize coordination already in progress, never authorize a command.

    Skip only redundant advice. The periodic waiter, native lifecycle, next
    ordinary event and all admission/PreToolUse checks remain independent.
    """
    values = payload.get("tool_input")
    if payload.get("tool_name") != "Bash" or not isinstance(values, dict):
        return False
    command = values.get("cmd", values.get("command"))
    if (not isinstance(command, str) or len(command) > 8192
            or any(char in command for char in ";|&\n\r\0`$><")):
        return False
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    if len(words) > 1 and words[1] == "-B":
        words = [words[0], *words[2:]]
    return (len(words) == 13 and re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?", Path(words[0]).name) is not None
            and words[1:7] == [str(entry), "--origin-root", identity["root"],
                                "--session-id", identity["session_id"], "queue-apply"]
            and words[7::2] == ["--generation", "--expected-revision", "--request-file"])


def run_hook(entry):
    event = None
    try:
        raw = sys.stdin.buffer.read(65537)
        if len(raw) > 65536:
            return 0
        payload = _decode(raw)
        event = payload.get("hook_event_name")
        if not isinstance(event, str) or _worker(payload) or event not in {"PostToolUse", "Interrupt", "SessionEnd", "SessionStart"}:
            return 0
        if event == "SessionStart" and payload.get("source") not in ("startup", "resume"):
            return 0
        cwd = payload.get("cwd")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute():
            return 0
        store = _binding(entry, payload.get("session_id"), resolve_root(cwd), hook=True)
        if event == "PostToolUse":
            store.wait_once(lambda value: print(json.dumps(value), flush=True),
                            coordination=not _queue_command_event(payload, entry, store.identity))
        else:
            store.invalidate()
    except (OSError, ValueError):
        if event in {"Interrupt", "SessionEnd", "SessionStart"}:
            print(json.dumps({"systemMessage": "Implement heartbeat invalidation unconfirmed; reconcile before continuation."}))
    return 0
