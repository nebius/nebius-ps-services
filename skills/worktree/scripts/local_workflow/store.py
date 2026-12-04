"""Transactional current state for the foreground local workflow runner.

Every call owns its SQLite connection. Transactions contain only state queries
and publication; callers execute workers, checks, Git and filesystem effects
outside them. Opening a store never releases an interrupted writer's claims.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class StoreError(ValueError):
    """An invalid contract or unsupported state transition."""


class StaleResultError(StoreError):
    """An attempt, reservation or owner no longer has publication authority."""


TERMINAL = frozenset({"succeeded", "blocked", "cancelled"})
ACTIVE = frozenset({"reserved", "running", "cancellation_requested"})
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, profile TEXT NOT NULL, project_root TEXT NOT NULL,
    objective TEXT NOT NULL, plan_json TEXT NOT NULL, metadata_json TEXT NOT NULL,
    state TEXT NOT NULL, owner_id TEXT, owner_generation INTEGER NOT NULL,
    cancel_requested INTEGER NOT NULL DEFAULT 0, max_workers INTEGER NOT NULL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    run_id TEXT NOT NULL REFERENCES runs(run_id), task_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL, spec_json TEXT NOT NULL, status TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 0, reservation_nonce TEXT,
    owner_generation INTEGER, launch_json TEXT, result_json TEXT,
    heartbeat_at REAL, updated_at REAL NOT NULL,
    PRIMARY KEY(run_id,task_id)
);
CREATE INDEX IF NOT EXISTS tasks_status ON tasks(run_id,status,ordinal);
CREATE INDEX IF NOT EXISTS tasks_active ON tasks(status,run_id)
    WHERE status IN ('reserved','running','cancellation_requested');
CREATE TABLE IF NOT EXISTS dependencies (
    run_id TEXT NOT NULL, task_id TEXT NOT NULL, dependency_id TEXT NOT NULL,
    PRIMARY KEY(run_id,task_id,dependency_id),
    FOREIGN KEY(run_id,task_id) REFERENCES tasks(run_id,task_id),
    FOREIGN KEY(run_id,dependency_id) REFERENCES tasks(run_id,task_id)
);
CREATE TABLE IF NOT EXISTS attempts (
    run_id TEXT NOT NULL, task_id TEXT NOT NULL, attempt INTEGER NOT NULL,
    reservation_nonce TEXT NOT NULL UNIQUE, owner_generation INTEGER NOT NULL,
    status TEXT NOT NULL, launch_json TEXT, result_json TEXT,
    reserved_at REAL NOT NULL, completed_at REAL,
    PRIMARY KEY(run_id,task_id,attempt),
    FOREIGN KEY(run_id,task_id) REFERENCES tasks(run_id,task_id)
);
CREATE TABLE IF NOT EXISTS claims (
    run_id TEXT NOT NULL, task_id TEXT NOT NULL, attempt INTEGER NOT NULL,
    project_root TEXT NOT NULL, path TEXT NOT NULL,
    PRIMARY KEY(run_id,task_id,path),
    FOREIGN KEY(run_id,task_id,attempt) REFERENCES attempts(run_id,task_id,attempt)
);
CREATE INDEX IF NOT EXISTS claims_project ON claims(project_root);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES runs(run_id),
    task_id TEXT, attempt INTEGER, kind TEXT NOT NULL, payload_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS events_run ON events(run_id,seq);
CREATE TABLE IF NOT EXISTS operations (
    run_id TEXT NOT NULL REFERENCES runs(run_id), operation_id TEXT NOT NULL,
    kind TEXT NOT NULL, owner_generation INTEGER NOT NULL, state TEXT NOT NULL,
    payload_json TEXT NOT NULL, result_json TEXT, created_at REAL NOT NULL,
    updated_at REAL NOT NULL, PRIMARY KEY(run_id,operation_id)
);
CREATE INDEX IF NOT EXISTS operations_pending ON operations(run_id,state,created_at);
"""
_NATIVE_SCHEMA = """
CREATE TABLE IF NOT EXISTS native_slots (
    reservation_id TEXT PRIMARY KEY, project_id TEXT NOT NULL,
    owner_json TEXT NOT NULL, stage TEXT NOT NULL, state TEXT NOT NULL,
    observation_json TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS native_slots_active ON native_slots(state,project_id)
    WHERE state != 'released';
CREATE TABLE IF NOT EXISTS native_slot_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    reservation_id TEXT NOT NULL REFERENCES native_slots(reservation_id),
    state TEXT NOT NULL, observation_json TEXT, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS native_slot_events_reservation
    ON native_slot_events(reservation_id,seq);
"""
_AMENDMENT_SCHEMA = """
CREATE TABLE IF NOT EXISTS amendments (
    amendment_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(run_id),
    payload_json TEXT NOT NULL, state TEXT NOT NULL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS amendments_pending ON amendments(run_id,state);
"""


def _json(value: Any) -> str:
    def validate(item: Any) -> None:
        if item is None or type(item) in (str, bool, int):
            return
        if type(item) is float and math.isfinite(item):
            return
        if type(item) is list:
            for child in item:
                validate(child)
            return
        if type(item) is dict and all(type(key) is str for key in item):
            for child in item.values():
                validate(child)
            return
        raise StoreError("values must be finite JSON data")

    validate(value)
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _object(value: Any, name: str) -> str:
    if type(value) is not dict:
        raise StoreError(f"{name} must be an object")
    return _json(value)


def _identifier(value: Any, name: str) -> str:
    if type(value) is not str or not _IDENTIFIER.fullmatch(value):
        raise StoreError(f"invalid {name}")
    return value


def _positive_int(value: Any, name: str, maximum: int = 2**31 - 1) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise StoreError(f"{name} must be an integer in 1..{maximum}")
    return value


def _text(value: Any, name: str) -> str:
    if type(value) is not str or not value.strip() or "\0" in value:
        raise StoreError(f"invalid {name}")
    return value


def validate_write_path(value: Any) -> str:
    """Accept a canonical repository-relative exact path or trailing /** claim."""
    _text(value, "write path")
    base = value[:-3] if value.endswith("/**") else value
    parts = base.split("/")
    if (
        any(part in ("", ".", "..") for part in parts)
        or any(character in base for character in ("\\", ":", "*", "?", "[", "]"))
        or any(ord(character) < 32 for character in base)
        or parts[0] == ".git"
    ):
        raise StoreError("write paths must be canonical relative paths outside .git")
    return value


def paths_conflict(left: str, right: str) -> bool:
    """Compare already validated exact and subtree claims on component boundaries."""
    left_tree, right_tree = left.endswith("/**"), right.endswith("/**")
    a, b = left[:-3] if left_tree else left, right[:-3] if right_tree else right
    return (
        a == b
        or (left_tree and b.startswith(a + "/"))
        or (right_tree and a.startswith(b + "/"))
    )


def _checks(value: Any) -> list[list[str]]:
    if type(value) is not list:
        raise StoreError("checks must be arrays of argument arrays")
    for argv in value:
        if type(argv) is not list or not argv:
            raise StoreError("check argv must be a nonempty array")
        for arg in argv:
            if type(arg) is not str or "\0" in arg:
                raise StoreError("check arguments must be strings without NUL")
        _text(argv[0], "check executable")
    return value


def validate_plan(plan: dict) -> dict:
    """Return an independent normalized plan after validating its complete DAG."""
    normalized = json.loads(_object(plan, "plan"))

    def validate_resources(value):
        if "exclusive_resources" not in value:
            return
        resources = value["exclusive_resources"]
        if (
            type(resources) is not list
            or any(
                type(name) is not str or not name.strip() or "\0" in name
                for name in resources
            )
            or len(set(resources)) != len(resources)
        ):
            raise StoreError("exclusive_resources must be unique nonempty strings")

    validate_resources(normalized)
    tasks = normalized.get("tasks")
    if type(tasks) is not list or not tasks:
        raise StoreError("plan requires a nonempty tasks array")
    normalized["checks"] = _checks(normalized.get("checks", []))
    by_id = {}
    for task in tasks:
        if type(task) is not dict:
            raise StoreError("task must be an object")
        validate_resources(task)
        task_id = _identifier(task.get("id"), "task id")
        if task_id in by_id:
            raise StoreError("duplicate task id")
        _text(task.get("goal"), "task goal")
        for key in ("depends_on", "write_paths"):
            task.setdefault(key, [])
            if type(task[key]) is not list or any(
                type(x) is not str for x in task[key]
            ):
                raise StoreError(f"{key} must be a string array")
            if len(set(task[key])) != len(task[key]):
                raise StoreError(f"duplicate {key}")
        for path in task["write_paths"]:
            validate_write_path(path)
        task["checks"] = _checks(task.get("checks", []))
        task["max_attempts"] = _positive_int(
            task.get("max_attempts", 3), "max_attempts"
        )
        timeout = task.setdefault("timeout_seconds", 900)
        try:
            valid_timeout = (
                type(timeout) in (int, float) and math.isfinite(timeout) and timeout > 0
            )
        except OverflowError:
            valid_timeout = False
        if not valid_timeout:
            raise StoreError("timeout_seconds must be positive and finite")
        by_id[task_id] = task
    indegree = {task_id: len(task["depends_on"]) for task_id, task in by_id.items()}
    children: dict[str, list[str]] = {task_id: [] for task_id in by_id}
    for task_id, task in by_id.items():
        for dependency in task["depends_on"]:
            if dependency not in by_id:
                raise StoreError("unknown task dependency")
            children[dependency].append(task_id)
    ready = [task_id for task_id, count in indegree.items() if count == 0]
    visited = 0
    while ready:
        visited += 1
        for child in children[ready.pop()]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if visited != len(tasks):
        raise StoreError("task dependencies contain a cycle")
    return normalized


class Store:
    """A private local database, with no persistent connections or background jobs."""

    def __init__(self, path: str | Path, *, create: bool = True):
        self.path = Path(path).absolute()
        if create:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent = self.path.parent.stat()
        if parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) & 0o077:
            raise StoreError("database directory must be owned and private (0700)")
        if create:
            try:
                fd = os.open(
                    self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600
                )
            except FileExistsError:
                pass
            else:
                os.close(fd)
        self._check_files()
        with self._connection() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2) or not create and version not in (1, 2):
                raise StoreError("unsupported local workflow database version")
            if version in (1, 2):
                # Additive initialization, never an implicit write on read-only
                # reopening. Old pinned engines still need an admission pause:
                # their task-only capacity predicate cannot see these slots.
                if create and version == 2:
                    connection.executescript(
                        "BEGIN IMMEDIATE;" + _NATIVE_SCHEMA + "COMMIT;"
                    )
                return
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                "BEGIN IMMEDIATE;"
                + _SCHEMA
                + _NATIVE_SCHEMA
                + _AMENDMENT_SCHEMA
                + "PRAGMA user_version=2;COMMIT;"
            )

    def upgrade_schema(self) -> None:
        """Explicit stopped v1-to-v2 migration; existing records stay untouched."""
        with self._transaction() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == 2:
                return
            if version != 1:
                raise StoreError("unsupported recovery schema predecessor")
            if (
                connection.execute(
                    "SELECT 1 FROM tasks WHERE status IN "
                    "('reserved','running','cancellation_requested') LIMIT 1"
                ).fetchone()
                or connection.execute(
                    "SELECT 1 FROM operations WHERE state='pending' LIMIT 1"
                ).fetchone()
            ):
                raise StoreError("schema upgrade requires stopped reconciled work")
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name='native_slots'"
            ).fetchone()
            if (
                exists
                and connection.execute(
                    "SELECT 1 FROM native_slots WHERE state!='released' LIMIT 1"
                ).fetchone()
            ):
                raise StoreError("schema upgrade has unresolved native work")
            for statement in (_NATIVE_SCHEMA + _AMENDMENT_SCHEMA).split(";"):
                if statement.strip():
                    connection.execute(statement)
            connection.execute("PRAGMA user_version=2")

    @staticmethod
    def _ready(connection, run_id):
        if connection.execute("PRAGMA user_version").fetchone()[0] != 2:
            raise StoreError("explicit stopped schema upgrade required")
        if connection.execute(
            "SELECT 1 FROM amendments WHERE run_id=? AND state NOT IN ('completed','aborted') LIMIT 1",
            (run_id,),
        ).fetchone():
            raise StoreError("recovery amendment is not fully published")

    def require_ready(self, run_id: str) -> None:
        with self._connection() as connection:
            self._run(connection, run_id)
            self._ready(connection, run_id)

    @staticmethod
    def _amendment_dict(row):
        value = dict(row)
        value["payload"] = json.loads(value.pop("payload_json"))
        return value

    def amendment(self, amendment_id: str) -> dict | None:
        with self._connection() as connection:
            if connection.execute("PRAGMA user_version").fetchone()[0] == 1:
                return None
            row = connection.execute(
                "SELECT * FROM amendments WHERE amendment_id=?", (amendment_id,)
            ).fetchone()
            return self._amendment_dict(row) if row else None

    @staticmethod
    def _recovery_quiescent(connection, run_id):
        if (
            connection.execute(
                "SELECT 1 FROM tasks WHERE run_id=? AND status IN "
                "('reserved','running','cancellation_requested') LIMIT 1",
                (run_id,),
            ).fetchone()
            or connection.execute(
                "SELECT 1 FROM claims WHERE run_id=? LIMIT 1", (run_id,)
            ).fetchone()
            or connection.execute(
                "SELECT 1 FROM operations WHERE run_id=? AND state='pending' LIMIT 1",
                (run_id,),
            ).fetchone()
        ):
            raise StoreError("recovery requires reconciled stopped work")

    @staticmethod
    def _run_preimage(value):
        return {
            key: item
            for key, item in value.items()
            if key not in {"updated_at", "state"}
        }

    @staticmethod
    def _task_preimage(value):
        return {
            key: item
            for key, item in value.items()
            if key not in {"updated_at", "heartbeat_at", "recovery", "capacity_lease"}
        }

    def abort_amendment(self, amendment_id: str) -> dict:
        """Abort only before any projection; an applied journal must finish forward."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM amendments WHERE amendment_id=?", (amendment_id,)
            ).fetchone()
            if row is None or row["state"] not in {"prepared", "aborted"}:
                raise StoreError("only an unprojected amendment may abort")
            if row["state"] == "prepared":
                connection.execute(
                    "UPDATE amendments SET state='aborted',updated_at=? WHERE amendment_id=?",
                    (time.time(), amendment_id),
                )
                self._event(
                    connection,
                    row["run_id"],
                    "amendment_aborted",
                    {"amendment_id": amendment_id},
                )
            return self._amendment_dict(
                connection.execute(
                    "SELECT * FROM amendments WHERE amendment_id=?", (amendment_id,)
                ).fetchone()
            )

    def begin_amendment(
        self,
        amendment_id: str,
        *,
        expected_run: dict,
        expected_task: dict,
        replacement_plan: dict,
        replacement_metadata: dict,
        recovery: dict,
        reason: str,
    ) -> dict:
        """Fence an exact stopped task; retain both authority revisions atomically."""
        _identifier(amendment_id, "amendment id")
        _text(reason, "amendment reason")
        run_id, task_id = expected_run["run_id"], expected_task["id"]
        plan = validate_plan(replacement_plan)
        metadata = json.loads(_object(replacement_metadata, "recovery metadata"))
        payload = {
            "expected_run": expected_run,
            "expected_task": expected_task,
            "replacement_plan": plan,
            "replacement_metadata": metadata,
            "recovery": recovery,
            "reason": reason,
        }
        encoded = _object(payload, "amendment")
        with self._transaction() as connection:
            if connection.execute("PRAGMA user_version").fetchone()[0] != 2:
                raise StoreError("explicit stopped schema upgrade required")
            existing = connection.execute(
                "SELECT * FROM amendments WHERE amendment_id=?", (amendment_id,)
            ).fetchone()
            if existing:
                if existing["run_id"] != run_id or existing["payload_json"] != encoded:
                    raise StoreError("amendment id already binds another revision")
                return self._amendment_dict(existing)
            self._ready(connection, run_id)
            run = self._run_dict(self._run(connection, run_id))
            task = self._task_dict(self._task(connection, run_id, task_id))
            if (
                run["state"] not in {"active", "blocked", "paused"}
                or run["cancel_requested"]
            ):
                raise StoreError("terminal or cancelling run cannot be amended")
            self._recovery_quiescent(connection, run_id)
            if self._run_preimage(run) != self._run_preimage(
                expected_run
            ) or self._task_preimage(task) != self._task_preimage(expected_task):
                raise StaleResultError("recovery predecessor changed")
            runtime_only = recovery.get("mode") == "runtime_only"
            if task["status"] != "blocked" or (
                not runtime_only and task["attempt"] >= task["max_attempts"]
            ):
                raise StoreError("recovery needs a blocked task with remaining budget")
            old_plan = run["plan"]
            if {key: value for key, value in plan.items() if key != "tasks"} != {
                key: value for key, value in old_plan.items() if key != "tasks"
            } or len(plan["tasks"]) != len(old_plan["tasks"]):
                raise StoreError("recovery cannot change task identities or checks")
            for old, new in zip(old_plan["tasks"], plan["tasks"]):
                if old["id"] != task_id:
                    if old != new:
                        raise StoreError("recovery changed an unrelated task")
                elif {
                    key: value for key, value in old.items() if key != "write_paths"
                } != {
                    key: value for key, value in new.items() if key != "write_paths"
                } or not set(old["write_paths"]) <= set(new["write_paths"]):
                    raise StoreError("recovery changes frozen criteria or budget")
            allowed = {"release", "task_recovery"}
            if {
                key: value for key, value in metadata.items() if key not in allowed
            } != {
                key: value
                for key, value in run["metadata"].items()
                if key not in allowed
            }:
                raise StoreError("recovery changes unrelated run metadata")
            old_recovery = run["metadata"].get("task_recovery", {})
            expected_recovery = (
                old_recovery if runtime_only else {**old_recovery, task_id: recovery}
            )
            if metadata.get("task_recovery", {}) != expected_recovery:
                raise StoreError("recovery task metadata differs")
            if runtime_only and (plan != old_plan or metadata == run["metadata"]):
                raise StoreError(
                    "Runtime-only update must change only its runtime binding"
                )
            new_spec = next(item for item in plan["tasks"] if item["id"] == task_id)
            added_paths = [
                path
                for path in new_spec["write_paths"]
                if path not in task["write_paths"]
            ]
            authorization = recovery.get("authorization")
            if (
                recovery.get("added_paths") != added_paths
                or type(authorization) is not dict
                or set(authorization) != {"reason", "evidence"}
                or any(
                    type(authorization[key]) is not str
                    or not authorization[key].strip()
                    for key in authorization
                )
            ):
                raise StoreError(
                    "recovery scope exception lacks exact root authorization"
                )
            if (
                recovery.get("amendment_id") != amendment_id
                or recovery.get("mode")
                not in {"coding", "validation_only", "runtime_only"}
                or recovery.get("from_attempt") != task["attempt"]
                or recovery.get("checks_digest")
                != hashlib.sha256(_json(task["checks"]).encode()).hexdigest()
                or type(recovery.get("seed")) is not dict
            ):
                raise StoreError("recovery stage or candidate binding is invalid")
            now = time.time()
            connection.execute(
                "INSERT INTO amendments VALUES(?,?,?,'prepared',?,?)",
                (amendment_id, run_id, encoded, now, now),
            )
            self._event(
                connection,
                run_id,
                "amendment_prepared",
                {"amendment_id": amendment_id},
                task_id,
                task["attempt"],
            )
            return self._amendment_dict(
                connection.execute(
                    "SELECT * FROM amendments WHERE amendment_id=?", (amendment_id,)
                ).fetchone()
            )

    def apply_amendment(self, amendment_id: str) -> dict:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM amendments WHERE amendment_id=?", (amendment_id,)
            ).fetchone()
            if row is None:
                raise StoreError("unknown amendment")
            if row["state"] == "aborted":
                raise StoreError("amendment was aborted")
            if row["state"] != "prepared":
                return self._amendment_dict(row)
            value = json.loads(row["payload_json"])
            run_id, task_id = row["run_id"], value["expected_task"]["id"]
            run = self._run_dict(self._run(connection, run_id))
            task = self._task_dict(self._task(connection, run_id, task_id))
            original = value["expected_run"]
            comparable_run = dict(run)
            if run["cancel_requested"] and not original["cancel_requested"]:
                comparable_run["cancel_requested"] = False
                comparable_run["owner_generation"] -= 1
            if (
                run["state"] == "completed"
                or self._run_preimage(comparable_run) != self._run_preimage(original)
                or self._task_preimage(task)
                != self._task_preimage(value["expected_task"])
            ):
                raise StaleResultError(
                    "recovery predecessor changed before publication"
                )
            self._recovery_quiescent(connection, run_id)
            spec = next(
                item
                for item in value["replacement_plan"]["tasks"]
                if item["id"] == task_id
            )
            now = time.time()
            connection.execute(
                "UPDATE runs SET plan_json=?,metadata_json=?,updated_at=? WHERE run_id=?",
                (
                    _json(value["replacement_plan"]),
                    _json(value["replacement_metadata"]),
                    now,
                    run_id,
                ),
            )
            if value["recovery"]["mode"] != "runtime_only":
                connection.execute(
                    "UPDATE tasks SET spec_json=?,status=?,updated_at=? WHERE run_id=? AND task_id=?",
                    (
                        _json(spec),
                        "cancelled" if run["cancel_requested"] else "pending",
                        now,
                        run_id,
                        task_id,
                    ),
                )
            connection.execute(
                "UPDATE amendments SET state='applied',updated_at=? WHERE amendment_id=?",
                (now, amendment_id),
            )
            self._event(
                connection,
                run_id,
                "amendment_applied",
                {"amendment_id": amendment_id},
                task_id,
                task["attempt"],
            )
            return self._amendment_dict(
                connection.execute(
                    "SELECT * FROM amendments WHERE amendment_id=?", (amendment_id,)
                ).fetchone()
            )

    def finish_amendment(self, amendment_id: str) -> dict:
        """Release the run fence only after the owner reconciles project/configs."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM amendments WHERE amendment_id=?", (amendment_id,)
            ).fetchone()
            if row is None or row["state"] not in {"applied", "completed"}:
                raise StoreError("amendment projection has not been applied")
            if row["state"] == "completed":
                return self._amendment_dict(row)
            run = self._run(connection, row["run_id"])
            now = time.time()
            value = json.loads(row["payload_json"])
            if (
                not run["cancel_requested"]
                and run["state"] == "blocked"
                and value["recovery"]["mode"] != "runtime_only"
            ):
                connection.execute(
                    "UPDATE runs SET state='active',updated_at=? WHERE run_id=?",
                    (now, row["run_id"]),
                )
            connection.execute(
                "UPDATE amendments SET state='completed',updated_at=? WHERE amendment_id=?",
                (now, amendment_id),
            )
            self._event(
                connection,
                row["run_id"],
                "amendment_completed",
                {"amendment_id": amendment_id},
            )
            return self._amendment_dict(
                connection.execute(
                    "SELECT * FROM amendments WHERE amendment_id=?", (amendment_id,)
                ).fetchone()
            )

    def _check_files(self) -> None:
        parent = self.path.parent.stat()
        if parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) & 0o077:
            raise StoreError("database directory must remain private")
        for name in (str(self.path), str(self.path) + "-wal", str(self.path) + "-shm"):
            try:
                item = os.lstat(name)
            except FileNotFoundError:
                if name == str(self.path):
                    raise StoreError("database file disappeared") from None
                continue
            # SQLite unlinks optional WAL/SHM files when its last connection
            # closes. lstat can retain that inode while unlink sets nlink=0.
            # It is no longer a pathname authority. Validate any replacement;
            # never relax the database or a live hard-linked sidecar.
            if name != str(self.path) and item.st_nlink == 0:
                try:
                    item = os.lstat(name)
                except FileNotFoundError:
                    continue
                if (
                    item.st_nlink == 0
                    and stat.S_ISREG(item.st_mode)
                    and item.st_uid == os.getuid()
                    and not stat.S_IMODE(item.st_mode) & 0o077
                ):
                    continue
            if (
                not stat.S_ISREG(item.st_mode)
                or item.st_uid != os.getuid()
                or item.st_nlink != 1
                or stat.S_IMODE(item.st_mode) & 0o077
            ):
                raise StoreError(
                    "database and sidecars must be private owned regular files: "
                    f"{Path(name).name} mode={stat.S_IMODE(item.st_mode):04o} "
                    f"links={item.st_nlink} owned={item.st_uid == os.getuid()} "
                    f"regular={stat.S_ISREG(item.st_mode)}"
                )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        self._check_files()
        connection = sqlite3.connect(str(self.path), timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA synchronous=FULL")
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.execute("COMMIT")
            except BaseException:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise

    @staticmethod
    def _run(connection: sqlite3.Connection, run_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM runs WHERE run_id=?", (run_id,)
        ).fetchone()
        if row is None:
            raise StoreError("unknown run")
        return row

    @staticmethod
    def _task(connection: sqlite3.Connection, run_id: str, task_id: str) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM tasks WHERE run_id=? AND task_id=?", (run_id, task_id)
        ).fetchone()
        if row is None:
            raise StoreError("unknown task")
        return row

    @staticmethod
    def _run_dict(row: sqlite3.Row) -> dict:
        value = dict(row)
        value["plan"] = json.loads(value.pop("plan_json"))
        value["metadata"] = json.loads(value.pop("metadata_json"))
        value["cancel_requested"] = bool(value["cancel_requested"])
        return value

    @staticmethod
    def _task_dict(row: sqlite3.Row) -> dict:
        value = dict(row)
        spec = json.loads(value.pop("spec_json"))
        value = {**spec, **value, "id": row["task_id"]}
        for key in ("launch", "result"):
            raw = value.pop(key + "_json")
            value[key] = json.loads(raw) if raw is not None else None
        return value

    @staticmethod
    def _event(
        connection: sqlite3.Connection,
        run_id: str,
        kind: str,
        payload: dict,
        task_id: str | None = None,
        attempt: int | None = None,
    ) -> None:
        connection.execute(
            "INSERT INTO events(run_id,task_id,attempt,kind,payload_json,created_at) VALUES(?,?,?,?,?,?)",
            (run_id, task_id, attempt, kind, _json(payload), time.time()),
        )

    @staticmethod
    def _authority(
        run: sqlite3.Row,
        task: sqlite3.Row,
        attempt: int,
        reservation_nonce: str | None,
        owner_generation: int | None,
        *,
        settling_cancel: bool = False,
    ) -> None:
        _positive_int(attempt, "attempt")
        if owner_generation is not None:
            _positive_int(owner_generation, "owner_generation")
        if task["attempt"] != attempt:
            raise StaleResultError("attempt is no longer current")
        if (
            reservation_nonce is not None
            and reservation_nonce != task["reservation_nonce"]
        ):
            raise StaleResultError("reservation does not match")
        if (
            owner_generation is not None
            and owner_generation != task["owner_generation"]
        ):
            raise StaleResultError("attempt owner generation does not match")
        if task["owner_generation"] != run["owner_generation"] and not settling_cancel:
            raise StaleResultError("owner changed; explicit reconciliation required")
        if run["cancel_requested"] and not settling_cancel:
            raise StaleResultError("run cancellation requested")

    @staticmethod
    def _controller(run: sqlite3.Row, expected_generation: int | None) -> None:
        if expected_generation is not None:
            _positive_int(expected_generation, "expected_generation")
            if expected_generation != run["owner_generation"]:
                raise StaleResultError("controller generation changed")

    def create_run(
        self,
        run_id: str,
        profile: str,
        project_root: str,
        objective: str,
        plan: dict,
        metadata: dict,
    ) -> dict:
        _identifier(run_id, "run id")
        if profile not in ("implement", "sdlc"):
            raise StoreError("profile must be implement or sdlc")
        _text(project_root, "project_root")
        if not Path(project_root).is_absolute():
            raise StoreError("project_root must be absolute")
        project_root = str(Path(project_root).resolve())
        _text(objective, "objective")
        normalized = validate_plan(plan)
        plan_json, metadata_json = _json(normalized), _object(metadata, "metadata")
        max_workers = _positive_int(metadata.get("max_workers", 8), "max_workers", 8)
        imported = metadata.get("import_attempts", {})
        evidence = metadata.get("import_budget_evidence", {})
        if type(imported) is not dict or type(evidence) is not dict:
            raise StoreError("import attempts and budget evidence must be task maps")
        task_specs = {task["id"]: task for task in normalized["tasks"]}
        if not set(imported).issubset(task_specs) or not set(evidence).issubset(
            imported
        ):
            raise StoreError("import budget references an unknown task")
        for task_id, consumed in imported.items():
            if (
                type(consumed) is not int
                or not 0 <= consumed <= task_specs[task_id]["max_attempts"]
            ):
                raise StoreError("imported attempt count exceeds the task budget")
            if consumed and (
                type(evidence.get(task_id)) not in (str, dict) or not evidence[task_id]
            ):
                raise StoreError("consumed attempts require original budget evidence")
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM runs WHERE run_id=?", (run_id,)
            ).fetchone()
            if existing is not None:
                expected = (profile, project_root, objective, plan_json, metadata_json)
                if (
                    tuple(
                        existing[key]
                        for key in (
                            "profile",
                            "project_root",
                            "objective",
                            "plan_json",
                            "metadata_json",
                        )
                    )
                    != expected
                ):
                    raise StoreError("run id already belongs to a different contract")
                return self._run_dict(existing)
            now = time.time()
            connection.execute(
                "INSERT INTO runs VALUES(?,?,?,?,?,?,?,NULL,1,0,?,?,?)",
                (
                    run_id,
                    profile,
                    project_root,
                    objective,
                    plan_json,
                    metadata_json,
                    "active",
                    max_workers,
                    now,
                    now,
                ),
            )
            for ordinal, task in enumerate(normalized["tasks"]):
                consumed = imported.get(task["id"], 0)
                status = "blocked" if consumed == task["max_attempts"] else "pending"
                connection.execute(
                    "INSERT INTO tasks(run_id,task_id,ordinal,spec_json,status,attempt,updated_at) VALUES(?,?,?,?,?,?,?)",
                    (run_id, task["id"], ordinal, _json(task), status, consumed, now),
                )
            for task in normalized["tasks"]:
                connection.executemany(
                    "INSERT INTO dependencies VALUES(?,?,?)",
                    [
                        (run_id, task["id"], dependency)
                        for dependency in task["depends_on"]
                    ],
                )
            self._event(connection, run_id, "run_created", {"profile": profile})
            return self._run_dict(self._run(connection, run_id))

    def revise_migration_checks(
        self, run_id: str, plan: dict, *, capture_identity: dict
    ) -> dict:
        """Correct only goals/check argv before any new-run execution effect.

        Imported counters are prior spending, not new attempts. Keep every counter,
        evidence pointer and capture/release binding; retain both complete plans in
        the same transaction as their current projection. The caller holds the
        ordinary execution lock and supplies the observed existing capture identity.
        """
        normalized = validate_plan(plan)
        encoded = _json(normalized)
        identity = json.loads(_object(capture_identity, "capture identity"))
        if not re.fullmatch(r"[a-f0-9]{64}", str(identity.get("sha256", ""))):
            raise StoreError("capture identity requires its exact SHA256")
        with self._transaction() as connection:
            run = self._run(connection, run_id)
            metadata = json.loads(run["metadata_json"])
            migration = metadata.get("migration")
            imported = metadata.get("import_attempts")
            evidence = metadata.get("import_budget_evidence")
            if (
                type(migration) is not dict
                or not migration.get("receipt")
                or not migration.get("old_run")
                or not re.fullmatch(
                    r"[a-f0-9]{64}", str(migration.get("receipt_sha256", ""))
                )
                or type(imported) is not dict
                or not imported
                or type(evidence) is not dict
                or identity.get("path") != metadata.get("capture_path")
            ):
                raise StoreError(
                    "check correction requires an imported migration and its capture"
                )
            if (
                run["state"] != "active"
                or run["owner_id"] is not None
                or run["owner_generation"] != 1
                or run["cancel_requested"]
            ):
                raise StoreError("migration check correction requires an unstarted run")
            for table in ("attempts", "claims", "operations"):
                if connection.execute(
                    f"SELECT 1 FROM {table} WHERE run_id=? LIMIT 1", (run_id,)
                ).fetchone():
                    raise StoreError("migration already has execution effects")
            original = json.loads(run["plan_json"])
            old_tasks = original["tasks"]
            new_tasks = normalized["tasks"]
            ids = {task["id"] for task in old_tasks}
            if (
                set(imported) != ids
                or set(evidence) != ids
                or any(not evidence[key] for key in ids)
            ):
                raise StoreError("migration budget bindings are incomplete")
            rows = connection.execute(
                "SELECT * FROM tasks WHERE run_id=? ORDER BY ordinal", (run_id,)
            ).fetchall()
            if len(rows) != len(old_tasks):
                raise StoreError("migration task projection differs from its plan")
            for ordinal, (row, old) in enumerate(zip(rows, old_tasks)):
                if (
                    row["task_id"] != old["id"]
                    or row["ordinal"] != ordinal
                    or row["spec_json"] != _json(old)
                    or row["status"] != "pending"
                    or type(imported[old["id"]]) is not int
                    or row["attempt"] != imported[old["id"]]
                    or any(
                        row[key] is not None
                        for key in (
                            "reservation_nonce",
                            "owner_generation",
                            "launch_json",
                            "result_json",
                            "heartbeat_at",
                        )
                    )
                ):
                    raise StoreError(
                        "migration task has started or its imported accounting changed"
                    )
            if (
                _json(
                    {
                        key: value
                        for key, value in original.items()
                        if key not in ("tasks", "checks")
                    }
                )
                != _json(
                    {
                        key: value
                        for key, value in normalized.items()
                        if key not in ("tasks", "checks")
                    }
                )
                or len(old_tasks) != len(new_tasks)
                or not normalized["checks"]
                or any(
                    _json(
                        {
                            key: value
                            for key, value in old.items()
                            if key not in ("goal", "checks")
                        }
                    )
                    != _json(
                        {
                            key: value
                            for key, value in new.items()
                            if key not in ("goal", "checks")
                        }
                    )
                    or (old["checks"] and not new["checks"])
                    for old, new in zip(old_tasks, new_tasks)
                )
            ):
                raise StoreError("only task goals and verification argv may change")
            result = {
                "status": "unchanged" if encoded == run["plan_json"] else "revised",
                "run_id": run_id,
                "plan_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
            }
            if result["status"] == "unchanged":
                return result
            now = time.time()
            connection.execute(
                "UPDATE runs SET plan_json=?,updated_at=? WHERE run_id=?",
                (encoded, now, run_id),
            )
            for task in new_tasks:
                connection.execute(
                    "UPDATE tasks SET spec_json=?,updated_at=? WHERE run_id=? AND task_id=?",
                    (_json(task), now, run_id, task["id"]),
                )
            self._event(
                connection,
                run_id,
                "migration_checks_revised",
                {
                    "old_plan": original,
                    "new_plan": normalized,
                    "capture_identity": identity,
                    "release": metadata.get("release"),
                    "migration": migration,
                    "import_attempts": imported,
                    "import_budget_evidence": evidence,
                    "original_intake_admission_retained": True,
                },
            )
            return result

    def get_run(self, run_id: str) -> dict:
        with self._connection() as connection:
            return self._run_dict(self._run(connection, run_id))

    def get_task(self, run_id: str, task_id: str) -> dict:
        with self._connection() as connection:
            value = self._task_dict(self._task(connection, run_id, task_id))
            metadata = json.loads(self._run(connection, run_id)["metadata_json"])
            if task_id in metadata.get("task_recovery", {}):
                value["recovery"] = metadata["task_recovery"][task_id]
            if value["reservation_nonce"] in metadata.get("attempt_capacity", {}):
                value["capacity_lease"] = metadata["attempt_capacity"][
                    value["reservation_nonce"]
                ]
            return value

    def list_tasks(self, run_id: str) -> list[dict]:
        with self._connection() as connection:
            self._run(connection, run_id)
            recoveries = json.loads(self._run(connection, run_id)["metadata_json"]).get(
                "task_recovery", {}
            )
            return [
                {
                    **self._task_dict(row),
                    **(
                        {"recovery": recoveries[row["task_id"]]}
                        if row["task_id"] in recoveries
                        else {}
                    ),
                }
                for row in connection.execute(
                    "SELECT * FROM tasks WHERE run_id=? ORDER BY ordinal", (run_id,)
                )
            ]

    def independent_admission(self, run_id: str, plan: dict) -> list[dict]:
        """Check retained scope and stopped projections; caller proves invocation closure.

        The predecessor's execution lock must remain held through intake. Released
        active claims do not release its unfinished aggregate's declared scope.
        """
        normalized = validate_plan(plan)
        with self._connection() as connection:
            connection.execute("BEGIN")
            run = self._run(connection, run_id)
            self._ready(connection, run_id)
            if run["state"] != "blocked" or run["cancel_requested"]:
                raise StoreError("independent admission requires a blocked predecessor")
            if (
                connection.execute(
                    "SELECT 1 FROM tasks WHERE run_id=? AND status IN "
                    "('reserved','running','cancellation_requested') LIMIT 1",
                    (run_id,),
                ).fetchone()
                or connection.execute(
                    "SELECT 1 FROM claims WHERE run_id=? LIMIT 1", (run_id,)
                ).fetchone()
                or connection.execute(
                    "SELECT 1 FROM operations WHERE run_id=? AND state='pending' LIMIT 1",
                    (run_id,),
                ).fetchone()
            ):
                raise StoreError("independent predecessor has unresolved effects")
            prior_paths = [
                path
                for task in json.loads(run["plan_json"])["tasks"]
                for path in task["write_paths"]
            ]
            if any(
                paths_conflict(path, prior)
                for task in normalized["tasks"]
                for path in task["write_paths"]
                for prior in prior_paths
            ):
                raise StoreError("independent scope overlaps the retained predecessor")
            return [
                dict(row)
                for row in connection.execute(
                    "SELECT task_id,attempt FROM attempts WHERE run_id=? ORDER BY task_id,attempt",
                    (run_id,),
                )
            ]

    def sibling_admission(
        self, project_id: str, project_root: str, plan: dict
    ) -> list[dict]:
        """Permit disjoint accepted batches only within the same project owner.

        The caller holds that project's dispatcher lock and the intake lock.
        Whole unfinished batch scopes remain reserved, even after task claims
        release. This does not relax independent admission for other projects.
        """
        _identifier(project_id, "project id")
        normalized = validate_plan(plan)
        root = str(Path(project_root).resolve())
        requested = [
            str(Path(root) / path)
            for task in normalized["tasks"]
            for path in task["write_paths"]
        ]
        resources = set(normalized.get("exclusive_resources", [])) | {
            value
            for task in normalized["tasks"]
            for value in task.get("exclusive_resources", [])
        }
        with self._connection() as connection:
            connection.execute("BEGIN")
            siblings = []
            for row in connection.execute(
                "SELECT * FROM runs ORDER BY created_at,run_id"
            ):
                run = self._run_dict(row)
                if run["state"] in {"completed", "cancelled"}:
                    self._recovery_quiescent(connection, run["run_id"])
                    continue
                other_root = Path(run["project_root"])
                if not (
                    Path(root).is_relative_to(other_root)
                    or other_root.is_relative_to(root)
                ):
                    continue
                if (
                    run["metadata"].get("project_id") != project_id
                    or run["project_root"] != root
                ):
                    raise StoreError("unfinished batch belongs to another project")
                self._ready(connection, run["run_id"])
                retained = [
                    str(other_root / path)
                    for task in run["plan"]["tasks"]
                    for path in task["write_paths"]
                ]
                if any(
                    paths_conflict(path, other)
                    for path in requested
                    for other in retained
                ):
                    raise StoreError("sibling scope overlaps an unfinished batch")
                retained_resources = set(run["plan"].get("exclusive_resources", [])) | {
                    value
                    for task in run["plan"]["tasks"]
                    for value in task.get("exclusive_resources", [])
                }
                if resources & retained_resources:
                    raise StoreError("sibling has an exclusive resource conflict")
                siblings.append(
                    {
                        "run_id": run["run_id"],
                        "state": run["state"],
                        "plan_digest": hashlib.sha256(
                            _json(run["plan"]).encode()
                        ).hexdigest(),
                    }
                )
            return siblings

    def ready_task(self, run_id: str) -> dict | None:
        """Assess one eligible task without spending an attempt or taking a slot."""
        with self._connection() as connection:
            connection.execute("BEGIN")
            run = self._run(connection, run_id)
            self._ready(connection, run_id)
            if run["state"] != "active" or run["cancel_requested"]:
                return None
            active = connection.execute(
                "SELECT COUNT(*) FROM tasks WHERE run_id=? AND status IN ('reserved','running','cancellation_requested')",
                (run_id,),
            ).fetchone()[0]
            if active >= run["max_workers"]:
                return None
            held = [
                str(Path(row["project_root"]) / row["path"])
                for row in connection.execute("SELECT project_root,path FROM claims")
            ]
            held_resources = self._active_resources(connection)
            for row in connection.execute(
                "SELECT t.* FROM tasks t WHERE t.run_id=? AND t.status='pending' AND NOT EXISTS("
                "SELECT 1 FROM dependencies d JOIN tasks p ON p.run_id=d.run_id AND p.task_id=d.dependency_id "
                "WHERE d.run_id=t.run_id AND d.task_id=t.task_id AND p.status!='succeeded') ORDER BY t.ordinal",
                (run_id,),
            ):
                spec = json.loads(row["spec_json"])
                if held_resources & set(spec.get("exclusive_resources", [])):
                    continue
                if row["attempt"] >= spec["max_attempts"] or any(
                    paths_conflict(str(Path(run["project_root"]) / path), other)
                    for path in spec["write_paths"]
                    for other in held
                ):
                    continue
                value = self._task_dict(row)
                recovery = (
                    json.loads(run["metadata_json"])
                    .get("task_recovery", {})
                    .get(row["task_id"])
                )
                if recovery:
                    value["recovery"] = recovery
                return value
            return None

    @staticmethod
    def _active_resources(connection):
        return {
            value
            for row in connection.execute(
                "SELECT spec_json FROM tasks WHERE status IN ('reserved','running','cancellation_requested')"
            )
            for value in json.loads(row["spec_json"]).get("exclusive_resources", [])
        }

    def scheduling_assessment(self, run_id: str) -> dict:
        """Bounded current-state read distinguishing temporary admission from blockers."""
        with self._connection() as connection:
            connection.execute("BEGIN")
            run = self._run(connection, run_id)
            if run["state"] != "active" or run["cancel_requested"]:
                return {"status": "inactive", "reason": run["state"]}
            rows = connection.execute(
                "SELECT * FROM tasks WHERE run_id=? ORDER BY ordinal", (run_id,)
            ).fetchall()
            if all(row["status"] == "succeeded" for row in rows):
                return {"status": "complete", "reason": "all_tasks_succeeded"}
            if any(row["status"] in ACTIVE for row in rows):
                return {"status": "blocked", "reason": "unresolved_attempts"}
            states = {row["task_id"]: row["status"] for row in rows}
            candidates = []
            exhausted = False
            for row in rows:
                spec = json.loads(row["spec_json"])
                exhausted |= (
                    row["status"] != "succeeded"
                    and row["attempt"] >= spec["max_attempts"]
                )
                if (
                    row["status"] == "pending"
                    and row["attempt"] < spec["max_attempts"]
                    and all(
                        states[dependency] == "succeeded"
                        for dependency in spec["depends_on"]
                    )
                ):
                    candidates.append(spec)
            if not candidates:
                return {
                    "status": "blocked",
                    "reason": "attempts_exhausted"
                    if exhausted
                    else "dependency_or_task_blocked",
                }
            active = self._native_occupancy(connection)
            if active >= 8:
                return {"status": "wait", "reason": "shared_capacity"}
            held = [
                str(Path(row["project_root"]) / row["path"])
                for row in connection.execute("SELECT project_root,path FROM claims")
            ]
            if all(
                any(
                    paths_conflict(str(Path(run["project_root"]) / path), other)
                    for path in spec["write_paths"]
                    for other in held
                )
                for spec in candidates
            ):
                return {"status": "wait", "reason": "write_claims"}
            return {"status": "ready", "reason": "ready"}

    def record_wait(
        self,
        run_id: str,
        reason: str | None,
        next_check: float | None,
        *,
        expected_generation: int | None = None,
    ) -> None:
        """Replace one bounded current wait projection, without growing loop history."""
        if reason is not None:
            _identifier(reason, "wait reason")
        if next_check is not None and (
            type(next_check) not in (int, float) or not math.isfinite(next_check)
        ):
            raise StoreError("next check must be a finite timestamp")
        with self._transaction() as connection:
            run = self._run(connection, run_id)
            self._controller(run, expected_generation)
            metadata = json.loads(run["metadata_json"])
            value = (
                {"reason": reason, "next_check": next_check}
                if reason is not None
                else None
            )
            if metadata.get("scheduler_wait") == value:
                return
            if value is None:
                metadata.pop("scheduler_wait", None)
            else:
                metadata["scheduler_wait"] = value
            connection.execute(
                "UPDATE runs SET metadata_json=?,updated_at=? WHERE run_id=?",
                (_json(metadata), time.time(), run_id),
            )

    def reserve_ready(
        self,
        run_id: str,
        limit: int,
        *,
        expected_generation: int | None = None,
        task_id: str | None = None,
        capacity_lease: dict | None = None,
    ) -> list[dict]:
        _positive_int(limit, "limit", 8)
        with self._transaction() as connection:
            run = self._run(connection, run_id)
            self._ready(connection, run_id)
            self._controller(run, expected_generation)
            if run["state"] != "active" or run["cancel_requested"]:
                return []
            counts = connection.execute(
                "SELECT run_id,COUNT(*) AS n FROM tasks WHERE status IN "
                "('reserved','running','cancellation_requested') GROUP BY run_id"
            ).fetchall()
            capacity = min(
                limit,
                8 - self._native_occupancy(connection),
                run["max_workers"]
                - sum(row["n"] for row in counts if row["run_id"] == run_id),
            )
            held = [
                str(Path(row["project_root"]) / row["path"])
                for row in connection.execute("SELECT project_root,path FROM claims")
            ]
            candidates = connection.execute(
                "SELECT t.* FROM tasks t WHERE t.run_id=? AND t.status='pending' AND NOT EXISTS("
                "SELECT 1 FROM dependencies d JOIN tasks p ON p.run_id=d.run_id "
                "AND p.task_id=d.dependency_id WHERE d.run_id=t.run_id AND d.task_id=t.task_id "
                "AND p.status!='succeeded') ORDER BY t.ordinal",
                (run_id,),
            ).fetchall()
            selected = []
            held_resources = self._active_resources(connection)
            for row in candidates:
                if task_id is not None and row["task_id"] != task_id:
                    continue
                if len(selected) >= capacity:
                    break
                spec = json.loads(row["spec_json"])
                if held_resources & set(spec.get("exclusive_resources", [])):
                    continue
                if capacity_lease is not None:
                    owner = capacity_lease.get("owner", {})
                    if (
                        limit != 1
                        or task_id is None
                        or not capacity_lease.get("lease_id")
                        or owner.get("run_id") != run_id
                        or owner.get("task_id") != task_id
                        or owner.get("attempt") != row["attempt"] + 1
                    ):
                        raise StaleResultError(
                            "capacity lease differs from the exact next attempt"
                        )
                if row["attempt"] >= spec["max_attempts"]:
                    raise StoreError("pending task has exhausted its attempt budget")
                if any(
                    paths_conflict(str(Path(run["project_root"]) / path), other)
                    for path in spec["write_paths"]
                    for other in held
                ):
                    continue
                attempt, nonce, now = row["attempt"] + 1, uuid.uuid4().hex, time.time()
                prior = connection.execute(
                    "SELECT attempt,result_json FROM attempts WHERE run_id=? AND task_id=? ORDER BY attempt DESC LIMIT 1",
                    (run_id, row["task_id"]),
                ).fetchone()
                connection.execute(
                    "UPDATE tasks SET status='reserved',attempt=?,reservation_nonce=?,owner_generation=?,"
                    "launch_json=NULL,result_json=NULL,heartbeat_at=NULL,updated_at=? WHERE run_id=? AND task_id=?",
                    (
                        attempt,
                        nonce,
                        run["owner_generation"],
                        now,
                        run_id,
                        row["task_id"],
                    ),
                )
                connection.execute(
                    "INSERT INTO attempts VALUES(?,?,?,?,?,'reserved',NULL,NULL,?,NULL)",
                    (
                        run_id,
                        row["task_id"],
                        attempt,
                        nonce,
                        run["owner_generation"],
                        now,
                    ),
                )
                connection.executemany(
                    "INSERT INTO claims VALUES(?,?,?,?,?)",
                    [
                        (run_id, row["task_id"], attempt, run["project_root"], path)
                        for path in spec["write_paths"]
                    ],
                )
                held.extend(
                    str(Path(run["project_root"]) / path)
                    for path in spec["write_paths"]
                )
                held_resources.update(spec.get("exclusive_resources", []))
                self._event(
                    connection,
                    run_id,
                    "task_reserved",
                    {
                        "reservation_nonce": nonce,
                        "owner_generation": run["owner_generation"],
                    },
                    row["task_id"],
                    attempt,
                )
                value = self._task_dict(self._task(connection, run_id, row["task_id"]))
                recoveries = json.loads(run["metadata_json"]).get("task_recovery", {})
                if row["task_id"] in recoveries:
                    value["recovery"] = recoveries[row["task_id"]]
                if capacity_lease is not None:
                    metadata = json.loads(run["metadata_json"])
                    metadata.setdefault("attempt_capacity", {})[nonce] = capacity_lease
                    connection.execute(
                        "UPDATE runs SET metadata_json=? WHERE run_id=?",
                        (_json(metadata), run_id),
                    )
                    value["capacity_lease"] = capacity_lease
                value["prior_attempt"] = prior["attempt"] if prior else None
                value["prior_result"] = (
                    json.loads(prior["result_json"])
                    if prior and prior["result_json"] is not None
                    else None
                )
                selected.append(value)
            return selected

    @staticmethod
    def _native_occupancy(connection: sqlite3.Connection) -> int:
        if (
            connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='native_slots'"
            ).fetchone()
            is None
        ):
            raise StoreError("shared native capacity tables require initialization")
        return connection.execute(
            "SELECT (SELECT COUNT(*) FROM tasks WHERE status IN "
            "('reserved','running','cancellation_requested')) + "
            "(SELECT COUNT(*) FROM native_slots WHERE state != 'released')"
        ).fetchone()[0]

    @staticmethod
    def _native_slot_dict(row: sqlite3.Row) -> dict:
        value = dict(row)
        value["owner"] = json.loads(value.pop("owner_json"))
        observation = value.pop("observation_json")
        value["observation"] = json.loads(observation) if observation else None
        return value

    def reserve_native_slot(
        self, reservation_id: str, *, project_id: str, owner: dict, stage: str
    ) -> dict | None:
        """Reserve one planning pipeline or individual planning-stage slot.

        The caller binds a unique invocation to its exact owner identity. Replay
        returns that original reservation; it never grants a second launch or
        reopens a released slot. A pipeline may run only one native at a time.
        None means shared capacity is currently exhausted.
        """
        _identifier(reservation_id, "native reservation")
        _identifier(project_id, "project id")
        owner_json = _object(owner, "native owner")
        if not owner or stage not in {"planning", "planner", "reviewer"}:
            raise StoreError("native reservation requires an owner and planning stage")
        with self._transaction() as connection:
            occupied = self._native_occupancy(connection)
            row = connection.execute(
                "SELECT * FROM native_slots WHERE reservation_id=?", (reservation_id,)
            ).fetchone()
            if row is not None:
                if (row["project_id"], row["owner_json"], row["stage"]) != (
                    project_id,
                    owner_json,
                    stage,
                ):
                    raise StaleResultError("native reservation identity does not match")
                return self._native_slot_dict(row)
            if occupied >= 8:
                return None
            now = time.time()
            connection.execute(
                "INSERT INTO native_slots VALUES(?,?,?,?,'reserved',NULL,?,?)",
                (reservation_id, project_id, owner_json, stage, now, now),
            )
            connection.execute(
                "INSERT INTO native_slot_events(reservation_id,state,created_at) "
                "VALUES(?,'reserved',?)",
                (reservation_id, now),
            )
            return self._native_slot_dict(
                connection.execute(
                    "SELECT * FROM native_slots WHERE reservation_id=?",
                    (reservation_id,),
                ).fetchone()
            )

    def finish_native_slot(
        self, reservation_id: str, *, owner: dict, stage: str, observation: dict
    ) -> dict:
        """Retain caller-observed closure; only literal true quiescence releases.

        The caller must inspect the exact owned invocation and its descendants.
        This transaction cannot establish process quiescence. Unknown, missing,
        or false observations retain occupancy across reopen and owner death.
        """
        _identifier(reservation_id, "native reservation")
        owner_json = _object(owner, "native owner")
        observation_json = _object(observation, "native observation")
        if not owner or stage not in {"planning", "planner", "reviewer"}:
            raise StoreError("native completion requires its original owner and stage")
        quiescent = observation.get("quiescent")
        if quiescent is not None and type(quiescent) is not bool:
            raise StoreError("native quiescence must be a boolean or unknown")
        state = "released" if quiescent is True else "unknown"
        with self._transaction() as connection:
            self._native_occupancy(connection)
            row = connection.execute(
                "SELECT * FROM native_slots WHERE reservation_id=?", (reservation_id,)
            ).fetchone()
            if row is None:
                raise StaleResultError("unknown native reservation")
            if (row["owner_json"], row["stage"]) != (owner_json, stage):
                raise StaleResultError("native reservation identity does not match")
            if row["state"] == state and row["observation_json"] == observation_json:
                return self._native_slot_dict(row)
            if row["state"] == "released":
                raise StaleResultError("conflicting duplicate native completion")
            now = time.time()
            connection.execute(
                "UPDATE native_slots SET state=?,observation_json=?,updated_at=? "
                "WHERE reservation_id=?",
                (state, observation_json, now, reservation_id),
            )
            connection.execute(
                "INSERT INTO native_slot_events(reservation_id,state,observation_json,created_at) "
                "VALUES(?,?,?,?)",
                (reservation_id, state, observation_json, now),
            )
            return self._native_slot_dict(
                connection.execute(
                    "SELECT * FROM native_slots WHERE reservation_id=?",
                    (reservation_id,),
                ).fetchone()
            )

    def native_slots(
        self, *, active_only: bool = False, project_id: str | None = None
    ) -> list[dict]:
        """Current reservations for exact caller reconciliation, not native liveness."""
        clauses, parameters = [], []
        if active_only:
            clauses.append("state != 'released'")
        if project_id is not None:
            parameters.append(_identifier(project_id, "project id"))
            clauses.append("project_id=?")
        query = "SELECT * FROM native_slots"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        with self._connection() as connection:
            self._native_occupancy(connection)
            return [
                self._native_slot_dict(row)
                for row in connection.execute(
                    query + " ORDER BY created_at,reservation_id", parameters
                )
            ]

    def record_launch(
        self,
        run_id: str,
        task_id: str,
        attempt: int,
        launch: dict,
        *,
        reservation_nonce: str | None = None,
        owner_generation: int | None = None,
    ) -> dict:
        launch_json = _object(launch, "launch")
        if not launch:
            raise StoreError("launch identity must not be empty")
        with self._transaction() as connection:
            run, task = (
                self._run(connection, run_id),
                self._task(connection, run_id, task_id),
            )
            self._authority(run, task, attempt, reservation_nonce, owner_generation)
            if task["launch_json"] is not None:
                if task["launch_json"] == launch_json:
                    return self._task_dict(task)
                raise StoreError("attempt already has a different launch identity")
            if task["status"] != "reserved":
                raise StoreError("only a reserved task can launch")
            now = time.time()
            connection.execute(
                "UPDATE tasks SET status='running',launch_json=?,heartbeat_at=?,updated_at=? "
                "WHERE run_id=? AND task_id=?",
                (launch_json, now, now, run_id, task_id),
            )
            connection.execute(
                "UPDATE attempts SET status='running',launch_json=? WHERE run_id=? AND task_id=? AND attempt=?",
                (launch_json, run_id, task_id, attempt),
            )
            self._event(connection, run_id, "task_launched", launch, task_id, attempt)
            return self._task_dict(self._task(connection, run_id, task_id))

    def heartbeat(
        self,
        run_id: str,
        task_id: str,
        attempt: int,
        details: dict | None = None,
        *,
        reservation_nonce: str | None = None,
        owner_generation: int | None = None,
    ) -> dict:
        payload = {} if details is None else details
        _object(payload, "heartbeat details")
        with self._transaction() as connection:
            run, task = (
                self._run(connection, run_id),
                self._task(connection, run_id, task_id),
            )
            self._authority(run, task, attempt, reservation_nonce, owner_generation)
            if task["status"] != "running":
                raise StoreError("only running tasks can heartbeat")
            now = time.time()
            connection.execute(
                "UPDATE tasks SET heartbeat_at=?,updated_at=? WHERE run_id=? AND task_id=?",
                (now, now, run_id, task_id),
            )
            self._event(connection, run_id, "heartbeat", payload, task_id, attempt)
            return {
                "run_id": run_id,
                "task_id": task_id,
                "attempt": attempt,
                "heartbeat_at": now,
            }

    def complete_task(
        self,
        run_id: str,
        task_id: str,
        attempt: int,
        status: str,
        result: dict,
        *,
        reservation_nonce: str | None = None,
        owner_generation: int | None = None,
    ) -> dict:
        """Publish an observed terminal attempt; succeeded requires caller integration first."""
        return self._complete(
            run_id,
            task_id,
            attempt,
            status,
            result,
            reservation_nonce,
            owner_generation,
            reconciliation_generation=None,
        )

    def reconcile_task(
        self,
        run_id: str,
        task_id: str,
        attempt: int,
        status: str,
        result: dict,
        *,
        expected_generation: int,
    ) -> dict:
        """Settle an interrupted attempt after external effect/descendant reconciliation.

        This does not itself prove quiescence; the controller supplies the actual
        reconciliation evidence in result. It never resets the consumed attempt.
        """
        _positive_int(expected_generation, "expected_generation")
        _object(result, "result")
        if not result.get("reconciliation"):
            raise StoreError("explicit reconciliation evidence is required")
        return self._complete(
            run_id,
            task_id,
            attempt,
            status,
            result,
            None,
            None,
            reconciliation_generation=expected_generation,
        )

    def _complete(
        self,
        run_id: str,
        task_id: str,
        attempt: int,
        status: str,
        result: dict,
        nonce: str | None,
        generation: int | None,
        reconciliation_generation: int | None,
    ) -> dict:
        if status not in TERMINAL:
            raise StoreError("invalid terminal task status")
        _positive_int(attempt, "attempt")
        if generation is not None:
            _positive_int(generation, "owner_generation")
        result_json = _object(result, "result")
        with self._transaction() as connection:
            run, task = (
                self._run(connection, run_id),
                self._task(connection, run_id, task_id),
            )
            prior = connection.execute(
                "SELECT * FROM attempts WHERE run_id=? AND task_id=? AND attempt=?",
                (run_id, task_id, attempt),
            ).fetchone()
            if prior is None or task["attempt"] != attempt:
                raise StaleResultError("attempt is no longer current")
            if nonce is not None and nonce != prior["reservation_nonce"]:
                raise StaleResultError("reservation does not match")
            if generation is not None and generation != prior["owner_generation"]:
                raise StaleResultError("attempt owner generation does not match")
            if prior["status"] in TERMINAL:
                if prior["status"] == status and prior["result_json"] == result_json:
                    return self._task_dict(task)
                raise StaleResultError("conflicting duplicate completion")
            if reconciliation_generation is not None:
                if reconciliation_generation != run["owner_generation"]:
                    raise StaleResultError("reconciliation owner changed")
                if run["cancel_requested"] and status != "cancelled":
                    raise StaleResultError(
                        "cancelled run cannot accept another outcome"
                    )
            else:
                self._authority(
                    run,
                    task,
                    attempt,
                    nonce,
                    generation,
                    settling_cancel=bool(
                        run["cancel_requested"] and status == "cancelled"
                    ),
                )
            if task["status"] not in ACTIVE:
                raise StoreError("task is not an unresolved attempt")
            if status == "succeeded" and task["launch_json"] is None:
                raise StoreError("unlaunched task cannot succeed")
            now = time.time()
            connection.execute(
                "UPDATE tasks SET status=?,result_json=?,updated_at=? WHERE run_id=? AND task_id=?",
                (status, result_json, now, run_id, task_id),
            )
            connection.execute(
                "UPDATE attempts SET status=?,result_json=?,completed_at=? WHERE run_id=? AND task_id=? AND attempt=?",
                (status, result_json, now, run_id, task_id, attempt),
            )
            connection.execute(
                "DELETE FROM claims WHERE run_id=? AND task_id=? AND attempt=?",
                (run_id, task_id, attempt),
            )
            self._event(
                connection,
                run_id,
                "task_reconciled"
                if reconciliation_generation is not None
                else "task_completed",
                {"status": status, "result": result},
                task_id,
                attempt,
            )
            if (
                run["cancel_requested"]
                and not connection.execute(
                    "SELECT 1 FROM tasks WHERE run_id=? AND status IN ('reserved','running','cancellation_requested') LIMIT 1",
                    (run_id,),
                ).fetchone()
                and not connection.execute(
                    "SELECT 1 FROM operations WHERE run_id=? AND state='pending' LIMIT 1",
                    (run_id,),
                ).fetchone()
            ):
                connection.execute(
                    "UPDATE runs SET state='cancelled',updated_at=? WHERE run_id=?",
                    (now, run_id),
                )
            return self._task_dict(self._task(connection, run_id, task_id))

    def retry_task(
        self, run_id: str, task_id: str, *, expected_generation: int | None = None
    ) -> dict:
        """Queue a known stopped blocked attempt; consumed budgets remain cumulative."""
        with self._transaction() as connection:
            run, task = (
                self._run(connection, run_id),
                self._task(connection, run_id, task_id),
            )
            self._controller(run, expected_generation)
            self._ready(connection, run_id)
            if (
                run["state"] != "active"
                or run["cancel_requested"]
                or task["status"] != "blocked"
            ):
                raise StoreError("retry requires an active run and blocked task")
            if task["attempt"] >= json.loads(task["spec_json"])["max_attempts"]:
                raise StoreError("task attempt budget exhausted")
            connection.execute(
                "UPDATE tasks SET status='pending',updated_at=? WHERE run_id=? AND task_id=?",
                (time.time(), run_id, task_id),
            )
            self._event(
                connection, run_id, "task_retry_queued", {}, task_id, task["attempt"]
            )
            return self._task_dict(self._task(connection, run_id, task_id))

    def claim_owner(
        self, run_id: str, owner_id: str, *, expected_generation: int | None = None
    ) -> dict:
        """Compare-and-swap controller authority without releasing unresolved writers."""
        _identifier(owner_id, "owner id")
        with self._transaction() as connection:
            run = self._run(connection, run_id)
            self._ready(connection, run_id)
            if run["owner_id"] == owner_id:
                return self._run_dict(run)
            self._controller(run, expected_generation)
            if run["owner_id"] is not None and expected_generation is None:
                raise StoreError("replacing an owner requires expected_generation")
            generation = run["owner_generation"] + (run["owner_id"] is not None)
            connection.execute(
                "UPDATE runs SET owner_id=?,owner_generation=?,updated_at=? WHERE run_id=?",
                (owner_id, generation, time.time(), run_id),
            )
            self._event(
                connection,
                run_id,
                "owner_claimed",
                {"owner_id": owner_id, "owner_generation": generation},
            )
            return self._run_dict(self._run(connection, run_id))

    def cancel_run(
        self, run_id: str, *, expected_generation: int | None = None
    ) -> dict:
        """Fence publication immediately but retain active claims until observed closure."""
        with self._transaction() as connection:
            run = self._run(connection, run_id)
            if run["cancel_requested"]:
                return self._run_dict(run)
            self._controller(run, expected_generation)
            if run["state"] == "completed":
                raise StoreError("completed run cannot be cancelled")
            now = time.time()
            connection.execute(
                "UPDATE tasks SET status='cancelled',updated_at=? WHERE run_id=? AND status='pending'",
                (now, run_id),
            )
            connection.execute(
                "UPDATE tasks SET status='cancellation_requested',updated_at=? WHERE run_id=? AND status IN ('reserved','running')",
                (now, run_id),
            )
            active = connection.execute(
                "SELECT 1 FROM tasks WHERE run_id=? AND status='cancellation_requested' LIMIT 1",
                (run_id,),
            ).fetchone()
            unresolved = connection.execute(
                "SELECT 1 FROM operations WHERE run_id=? AND state='pending' LIMIT 1",
                (run_id,),
            ).fetchone()
            connection.execute(
                "UPDATE runs SET state=?,cancel_requested=1,owner_generation=owner_generation+1,updated_at=? WHERE run_id=?",
                ("cancelling" if active or unresolved else "cancelled", now, run_id),
            )
            self._event(connection, run_id, "cancellation_requested", {})
            return self._run_dict(self._run(connection, run_id))

    def set_run_state(
        self, run_id: str, state: str, *, expected_generation: int | None = None
    ) -> dict:
        if state in ("cancelling", "cancelled"):
            return self.cancel_run(run_id, expected_generation=expected_generation)
        if state not in ("active", "paused", "blocked", "completed"):
            raise StoreError("invalid run state")
        with self._transaction() as connection:
            run = self._run(connection, run_id)
            if state not in {"paused", "blocked"}:
                self._ready(connection, run_id)
            self._controller(run, expected_generation)
            if run["state"] == state:
                return self._run_dict(run)
            if run["cancel_requested"] or run["state"] == "completed":
                raise StoreError("terminal run cannot be reopened")
            if (
                state == "completed"
                and connection.execute(
                    "SELECT 1 FROM tasks WHERE run_id=? AND status!='succeeded' LIMIT 1",
                    (run_id,),
                ).fetchone()
            ):
                raise StoreError("all tasks must succeed before run completion")
            if (
                state == "completed"
                and connection.execute(
                    "SELECT 1 FROM operations WHERE run_id=? AND state='pending' LIMIT 1",
                    (run_id,),
                ).fetchone()
            ):
                raise StoreError(
                    "unresolved external operations prevent run completion"
                )
            connection.execute(
                "UPDATE runs SET state=?,updated_at=? WHERE run_id=?",
                (state, time.time(), run_id),
            )
            self._event(connection, run_id, "run_state_changed", {"state": state})
            return self._run_dict(self._run(connection, run_id))

    def begin_operation(
        self,
        run_id: str,
        operation_id: str,
        kind: str,
        payload: dict,
        *,
        expected_generation: int | None = None,
    ) -> dict:
        """Durably identify an external effect before it starts; never replay pending effects blindly."""
        _identifier(operation_id, "operation id")
        _identifier(kind, "operation kind")
        encoded = _object(payload, "operation payload")
        with self._transaction() as connection:
            run = self._run(connection, run_id)
            self._ready(connection, run_id)
            self._controller(run, expected_generation)
            row = connection.execute(
                "SELECT * FROM operations WHERE run_id=? AND operation_id=?",
                (run_id, operation_id),
            ).fetchone()
            if row is not None:
                if row["kind"] != kind or row["payload_json"] != encoded:
                    raise StoreError("operation id belongs to a different effect")
                return self._operation_dict(row)
            draining = False
            if (
                run["state"] == "paused"
                and kind in {"integration", "native_stage"}
                and payload.get("task_id") is not None
            ):
                task = self._task(connection, run_id, payload.get("task_id"))
                draining = (
                    task["status"] in ACTIVE
                    and task["attempt"] == payload.get("attempt")
                    and task["owner_generation"] == run["owner_generation"]
                )
            if run["cancel_requested"] or (run["state"] != "active" and not draining):
                raise StoreError("new operations require an active run")
            now = time.time()
            connection.execute(
                "INSERT INTO operations VALUES(?,?,?,?,'pending',?,NULL,?,?)",
                (
                    run_id,
                    operation_id,
                    kind,
                    run["owner_generation"],
                    encoded,
                    now,
                    now,
                ),
            )
            self._event(
                connection,
                run_id,
                "operation_started",
                {"operation_id": operation_id, "kind": kind},
            )
            return self._operation_dict(
                connection.execute(
                    "SELECT * FROM operations WHERE run_id=? AND operation_id=?",
                    (run_id, operation_id),
                ).fetchone()
            )

    @staticmethod
    def _operation_dict(row: sqlite3.Row) -> dict:
        value = dict(row)
        value["payload"] = json.loads(value.pop("payload_json"))
        result = value.pop("result_json")
        value["result"] = json.loads(result) if result is not None else None
        return value

    def finish_operation(
        self,
        run_id: str,
        operation_id: str,
        result: dict,
        *,
        expected_generation: int | None = None,
    ) -> dict:
        encoded = _object(result, "operation result")
        if expected_generation is not None:
            _positive_int(expected_generation, "expected_generation")
        with self._transaction() as connection:
            run = self._run(connection, run_id)
            row = connection.execute(
                "SELECT * FROM operations WHERE run_id=? AND operation_id=?",
                (run_id, operation_id),
            ).fetchone()
            if row is None:
                raise StoreError("unknown operation")
            if row["state"] == "completed":
                if row["result_json"] == encoded:
                    return self._operation_dict(row)
                raise StaleResultError("conflicting duplicate operation result")
            generation = (
                row["owner_generation"]
                if expected_generation is None
                else expected_generation
            )
            if generation != run["owner_generation"]:
                raise StaleResultError(
                    "operation owner changed; reconciliation required"
                )
            if generation != row["owner_generation"] and not result.get(
                "reconciliation"
            ):
                raise StoreError("operation reconciliation evidence required")
            connection.execute(
                "UPDATE operations SET state='completed',result_json=?,updated_at=? WHERE run_id=? AND operation_id=?",
                (encoded, time.time(), run_id, operation_id),
            )
            self._event(
                connection,
                run_id,
                "operation_completed",
                {"operation_id": operation_id},
            )
            if (
                run["cancel_requested"]
                and not connection.execute(
                    "SELECT 1 FROM tasks WHERE run_id=? AND status IN ('reserved','running','cancellation_requested') LIMIT 1",
                    (run_id,),
                ).fetchone()
                and not connection.execute(
                    "SELECT 1 FROM operations WHERE run_id=? AND state='pending' LIMIT 1",
                    (run_id,),
                ).fetchone()
            ):
                connection.execute(
                    "UPDATE runs SET state='cancelled',updated_at=? WHERE run_id=?",
                    (time.time(), run_id),
                )
            return self._operation_dict(
                connection.execute(
                    "SELECT * FROM operations WHERE run_id=? AND operation_id=?",
                    (run_id, operation_id),
                ).fetchone()
            )

    def operations(self, run_id: str, *, pending_only: bool = False) -> list[dict]:
        with self._connection() as connection:
            self._run(connection, run_id)
            sql = "SELECT * FROM operations WHERE run_id=?"
            if pending_only:
                sql += " AND state='pending'"
            return [
                self._operation_dict(row)
                for row in connection.execute(sql + " ORDER BY created_at", (run_id,))
            ]

    def events(self, run_id: str, after: int = 0, *, limit: int = 1000) -> list[dict]:
        if type(after) is not int or after < 0:
            raise StoreError("event cursor must be a nonnegative integer")
        _positive_int(limit, "event limit", 10000)
        with self._connection() as connection:
            self._run(connection, run_id)
            result = []
            for row in connection.execute(
                "SELECT * FROM events WHERE run_id=? AND seq>? ORDER BY seq LIMIT ?",
                (run_id, after, limit),
            ):
                value = dict(row)
                value["payload"] = json.loads(value.pop("payload_json"))
                result.append(value)
            return result

    def watcher_snapshot(self, run_id: str, project_id: str) -> dict:
        """One read transaction over current issues, never history or effects."""
        with self._connection() as connection:
            connection.execute("BEGIN")
            run = self._run(connection, run_id)
            metadata = json.loads(run["metadata_json"])
            if metadata.get("project_id") != project_id:
                raise StoreError("Reporting run is not bound to this project")
            tasks = [
                dict(row)
                for row in connection.execute(
                    "SELECT task_id,status,attempt,json_extract(spec_json,'$.max_attempts') AS max_attempts,"
                    "json_extract(result_json,'$.reason') AS reason FROM tasks WHERE run_id=? ORDER BY ordinal",
                    (run_id,),
                )
            ]
            pending = connection.execute(
                "SELECT COUNT(*) FROM amendments WHERE run_id=? AND state NOT IN ('completed','aborted')",
                (run_id,),
            ).fetchone()[0]
            return {
                "tasks": tasks,
                "wait": bool(metadata.get("scheduler_wait")),
                "pending_amendments": pending,
                "observed_at": time.time(),
            }

    def status(self, run_id: str) -> dict:
        """Current projection only: independent of event/attempt/artifact history."""
        with self._connection() as connection:
            connection.execute("BEGIN")
            run = self._run(connection, run_id)
            tasks = [
                dict(row)
                for row in connection.execute(
                    "SELECT task_id,status,attempt,reservation_nonce,owner_generation,heartbeat_at "
                    "FROM tasks WHERE run_id=? ORDER BY ordinal",
                    (run_id,),
                )
            ]
            counts: dict[str, int] = {}
            for task in tasks:
                counts[task["status"]] = counts.get(task["status"], 0) + 1
            connection.execute("COMMIT")
            return {
                "run_id": run_id,
                "profile": run["profile"],
                "state": run["state"],
                "owner_generation": run["owner_generation"],
                "cancel_requested": bool(run["cancel_requested"]),
                "max_workers": run["max_workers"],
                "tasks": tasks,
                "counts": counts,
                "active_tasks": sum(counts.get(state, 0) for state in ACTIVE),
                "all_tasks_succeeded": counts.get("succeeded", 0) == len(tasks),
                "wait": json.loads(run["metadata_json"]).get("scheduler_wait"),
            }
