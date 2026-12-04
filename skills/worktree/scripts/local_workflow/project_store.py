"""Private current project backlog; native work never runs in SQL transactions.

Admission freezes config and ordered item specifications. Each item has one plan
and one batch-run binding; reopening never resets planning, running or unknown
work. The supervisor reconciles owned invocations before explicitly returning an
unbound planning item to pending. Its three planning claims remain cumulative.
Product verification, native ownership and cross-host project locking belong to
the caller. Current status reads projections, never frozen plans or event history.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from .store import StoreError, _json, validate_plan, validate_write_path


class ProjectStoreError(ValueError):
    """Invalid backlog, immutable identity change, or unsupported transition."""


PROJECT_STATES = frozenset(
    {
        "active",
        "paused",
        "cancelling",
        "cancelled",
        "interrupted",
        "completed",
        "blocked",
    }
)
ITEM_STATES = frozenset(
    {
        "pending",
        "planning",
        "ready",
        "running",
        "delivered",
        "blocked",
        "unknown",
        "cancelled",
    }
)
_APPLICATION = 0x4C575042
_SCHEMA = """
CREATE TABLE project (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), config_json TEXT NOT NULL,
 backlog_json TEXT NOT NULL, state TEXT NOT NULL, wait_reason TEXT, next_check REAL,
 created_at REAL NOT NULL, updated_at REAL NOT NULL, last_progress_at REAL NOT NULL
);
CREATE TABLE items (
 id TEXT PRIMARY KEY, ordinal INTEGER NOT NULL UNIQUE, spec_json TEXT NOT NULL,
 state TEXT NOT NULL, plan_json TEXT, run_dir TEXT UNIQUE, reason TEXT,
 planning_attempts INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL
);
CREATE INDEX items_current ON items(state,ordinal);
CREATE TABLE dependencies (
 item_id TEXT NOT NULL REFERENCES items(id), dependency_id TEXT NOT NULL REFERENCES items(id),
 PRIMARY KEY(item_id,dependency_id)
);
CREATE TABLE budgets (
 budget_id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id), task_id TEXT NOT NULL,
 UNIQUE(item_id,task_id)
);
CREATE TABLE events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload_json TEXT NOT NULL,
 created_at REAL NOT NULL
);
"""
_RECOVERY_SCHEMA = """
CREATE TABLE IF NOT EXISTS amendments (
 id TEXT PRIMARY KEY, state TEXT NOT NULL, payload_json TEXT NOT NULL,
 created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS amendments_pending ON amendments(state);
CREATE TABLE IF NOT EXISTS scheduler (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1), cursor TEXT
);
"""


def _encode(value, name, *, maximum=16 * 1024 * 1024):
    try:
        encoded = _json(value)
    except (ValueError, TypeError, RecursionError, OverflowError) as error:
        raise ProjectStoreError(f"{name} must be finite JSON") from error
    if len(encoded) > maximum:
        raise ProjectStoreError(f"{name} exceeds its byte bound")
    return encoded


def _text(value, name):
    if (
        type(value) is not str
        or not value.strip()
        or "\0" in value
        or len(value) > 65536
    ):
        raise ProjectStoreError(f"invalid {name}")
    return value


def _identifier(value, name):
    if type(value) is not str or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value
    ):
        raise ProjectStoreError(f"invalid {name}")
    return value


def _absolute(value, name):
    value = _text(value, name)
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts or str(path) != value:
        raise ProjectStoreError(f"{name} must be a canonical absolute path")
    return value


def _strings(value, name):
    if (
        type(value) is not list
        or any(type(item) is not str for item in value)
        or len(value) != len(set(value))
    ):
        raise ProjectStoreError(f"{name} must be a distinct string array")
    for item in value:
        _text(item, name)
    return value


def _plan(value, spec):
    try:
        plan = validate_plan(value)
    except (StoreError, RecursionError, OverflowError) as error:
        raise ProjectStoreError("invalid item plan") from error
    ids = {task["id"] for task in plan["tasks"]}
    if not set(spec.get("task_budgets", {})) <= ids:
        raise ProjectStoreError("plan omits an imported task budget identity")
    return _encode(plan, "item plan")


def _admission(config, items):
    if (
        type(config) is not dict
        or type(items) is not list
        or not 1 <= len(items) <= 4096
    ):
        raise ProjectStoreError(
            "project requires config and a bounded nonempty backlog"
        )
    frozen_config = _encode(config, "project config", maximum=1024 * 1024)
    config = json.loads(frozen_config)
    _identifier(config.get("project_id"), "project id")
    _absolute(config.get("project_root"), "project root")
    _text(config.get("objective"), "objective")
    if (
        type(config.get("host")) is not str
        or type(config.get("profile")) is not str
        or config["host"] not in {"codex", "claude"}
        or config["profile"] not in {"implement", "sdlc"}
    ):
        raise ProjectStoreError("invalid project host or profile")
    maximum = config.get("max_workers", 8)
    if type(maximum) is not int or not 1 <= maximum <= 8:
        raise ProjectStoreError("max_workers must be an integer in 1..8")
    frozen_items = _encode(items, "accepted backlog")
    items = json.loads(frozen_items)
    known, budgets, plans = {}, set(), {}
    for item in items:
        if type(item) is not dict:
            raise ProjectStoreError("backlog item must be an object")
        identifier = _identifier(item.get("id"), "item id")
        if identifier in known:
            raise ProjectStoreError("duplicate backlog item id")
        _text(item.get("goal"), "item goal")
        dependencies = _strings(item.get("dependencies", []), "dependencies")
        for dependency in dependencies:
            _identifier(dependency, "dependency id")
        for path in _strings(item.get("write_paths", []), "write paths"):
            try:
                validate_write_path(path)
            except StoreError as error:
                raise ProjectStoreError("invalid item write path") from error
        mapping = item.get("task_budgets", {})
        if type(mapping) is not dict:
            raise ProjectStoreError(
                "task_budgets must map task ids to original budget ids"
            )
        for task_id, budget in mapping.items():
            _identifier(task_id, "budget task id")
            _text(budget, "original budget id")
            if budget in budgets:
                raise ProjectStoreError("original budget is assigned more than once")
            budgets.add(budget)
        plans[identifier] = (
            _plan(item["plan"], item) if item.get("plan") is not None else None
        )
        known[identifier] = dependencies
    pending = {key: len(value) for key, value in known.items()}
    children = {key: [] for key in known}
    for key, dependencies in known.items():
        for dependency in dependencies:
            if dependency not in known:
                raise ProjectStoreError("unknown backlog dependency")
            children[dependency].append(key)
    ready = [key for key, count in pending.items() if count == 0]
    visited = 0
    while ready:
        visited += 1
        for child in children[ready.pop()]:
            pending[child] -= 1
            if pending[child] == 0:
                ready.append(child)
    if visited != len(items):
        raise ProjectStoreError("backlog dependencies contain a cycle")
    return frozen_config, frozen_items, items, plans


class ProjectStore:
    """One accepted project per database, with independent connections per call."""

    def __init__(self, path, create=True):
        self.path = Path(os.path.abspath(path))
        if any(parent.is_symlink() for parent in self.path.parents):
            raise ProjectStoreError("project state has a symlink ancestor")
        if create:
            missing = []
            parent = self.path.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for directory in reversed(missing):
                directory.mkdir(mode=0o700, exist_ok=True)
            try:
                descriptor = os.open(
                    self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600
                )
            except FileExistsError:
                pass
            else:
                os.close(descriptor)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE" if create else "BEGIN")
            try:
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                application = connection.execute("PRAGMA application_id").fetchone()[0]
                if version != 1 or application != _APPLICATION:
                    if (
                        not create
                        or version != 0
                        or application != 0
                        or connection.execute(
                            "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
                        ).fetchone()
                    ):
                        raise ProjectStoreError("unsupported project database schema")
                    for statement in _SCHEMA.split(";"):
                        if statement.strip():
                            connection.execute(statement)
                    connection.execute(f"PRAGMA application_id={_APPLICATION}")
                    connection.execute("PRAGMA user_version=1")
                    for statement in _RECOVERY_SCHEMA.split(";"):
                        if statement.strip():
                            connection.execute(statement)
                connection.commit()
                if create:
                    connection.execute("PRAGMA journal_mode=WAL")
            except BaseException:
                connection.rollback()
                raise

    def _check_files(self):
        parent = self.path.parent.lstat()
        if (
            not stat.S_ISDIR(parent.st_mode)
            or parent.st_uid != os.getuid()
            or parent.st_mode & 0o077
        ):
            raise ProjectStoreError(
                "project database directory must be owned and private"
            )
        for path in (
            self.path,
            Path(str(self.path) + "-wal"),
            Path(str(self.path) + "-shm"),
        ):
            try:
                info = path.lstat()
            except FileNotFoundError:
                if path == self.path:
                    raise ProjectStoreError("project database is missing") from None
                continue
            if path != self.path and info.st_nlink == 0:
                try:
                    info = path.lstat()
                except FileNotFoundError:
                    continue
                if (
                    info.st_nlink == 0
                    and stat.S_ISREG(info.st_mode)
                    and info.st_uid == os.getuid()
                    and not info.st_mode & 0o077
                ):
                    continue
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_nlink != 1
            ):
                raise ProjectStoreError(
                    "project database files must be private owned single-link regular files"
                )

    @contextmanager
    def _connection(self):
        self._check_files()
        connection = sqlite3.connect(
            self.path.as_uri() + "?mode=rw", uri=True, timeout=5, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _transaction(self):
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    @staticmethod
    def _project(connection):
        row = connection.execute(
            "SELECT config_json,state,wait_reason,next_check,created_at,updated_at,last_progress_at FROM project WHERE singleton=1"
        ).fetchone()
        if row is None:
            raise ProjectStoreError("project has not been admitted")
        result = dict(row)
        config = json.loads(result.pop("config_json"))
        return {**config, **result, "config": config}

    @staticmethod
    def _item_dict(row):
        result = dict(row)
        result["spec"] = json.loads(result.pop("spec_json"))
        plan = result.pop("plan_json")
        result["plan"] = json.loads(plan) if plan is not None else None
        return result

    @classmethod
    def _item(cls, connection, identifier):
        row = connection.execute(
            "SELECT * FROM items WHERE id=?", (identifier,)
        ).fetchone()
        if row is None:
            raise ProjectStoreError("unknown backlog item")
        return cls._item_dict(row)

    @staticmethod
    def _event(connection, kind, payload):
        cursor = connection.execute(
            "INSERT INTO events(kind,payload_json,created_at) VALUES(?,?,?)",
            (kind, _encode(payload, "event payload"), time.time()),
        )
        return cursor.lastrowid

    @staticmethod
    def _progress(connection):
        now = time.time()
        connection.execute(
            "UPDATE project SET last_progress_at=?,updated_at=?,wait_reason=NULL,next_check=NULL WHERE singleton=1",
            (now, now),
        )

    @staticmethod
    def _dependencies_ready(connection, identifier):
        return (
            connection.execute(
                "SELECT 1 FROM dependencies d JOIN items i ON i.id=d.dependency_id WHERE d.item_id=? AND i.state!='delivered' LIMIT 1",
                (identifier,),
            ).fetchone()
            is None
        )

    def admit(self, config, items):
        config_json, backlog_json, items, plans = _admission(config, items)
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT config_json,backlog_json FROM project WHERE singleton=1"
            ).fetchone()
            if existing is not None:
                if (
                    existing["config_json"] != config_json
                    or existing["backlog_json"] != backlog_json
                ):
                    raise ProjectStoreError(
                        "accepted project objective or backlog differs"
                    )
                return self._project(connection)
            now = time.time()
            connection.execute(
                "INSERT INTO project VALUES(1,?,?,'active',NULL,NULL,?,?,?)",
                (config_json, backlog_json, now, now, now),
            )
            for ordinal, spec in enumerate(items):
                plan = plans[spec["id"]]
                connection.execute(
                    "INSERT INTO items VALUES(?,?,?,?,?,NULL,NULL,0,?)",
                    (
                        spec["id"],
                        ordinal,
                        _encode(spec, "item specification"),
                        "ready" if plan is not None else "pending",
                        plan,
                        now,
                    ),
                )
            for spec in items:
                connection.executemany(
                    "INSERT INTO dependencies VALUES(?,?)",
                    (
                        (spec["id"], dependency)
                        for dependency in spec.get("dependencies", [])
                    ),
                )
                connection.executemany(
                    "INSERT INTO budgets VALUES(?,?,?)",
                    (
                        (budget, spec["id"], task)
                        for task, budget in spec.get("task_budgets", {}).items()
                    ),
                )
            self._event(
                connection,
                "project_admitted",
                {"project_id": config["project_id"], "item_count": len(items)},
            )
            return self._project(connection)

    def project(self):
        with self._connection() as connection:
            return self._project(connection)

    def items(self):
        with self._connection() as connection:
            connection.execute("BEGIN")
            return [
                self._item_dict(row)
                for row in connection.execute("SELECT * FROM items ORDER BY ordinal")
            ]

    def upgrade_schema(self):
        """Explicit stopped-owner extension; inspection never migrates a database."""
        with self._transaction() as connection:
            self._project(connection)
            for statement in _RECOVERY_SCHEMA.split(";"):
                if statement.strip():
                    connection.execute(statement)

    @staticmethod
    def _has_amendments(connection):
        return (
            connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='amendments'"
            ).fetchone()
            is not None
        )

    @classmethod
    def _require_ready(cls, connection):
        if (
            cls._has_amendments(connection)
            and connection.execute(
                "SELECT 1 FROM amendments WHERE state NOT IN ('complete','aborted') LIMIT 1"
            ).fetchone()
        ):
            raise ProjectStoreError("project amendment requires reconciliation")

    def require_ready(self):
        with self._connection() as connection:
            self._require_ready(connection)

    @staticmethod
    def _amendment(row):
        if row is None:
            return None
        value = dict(row)
        value["payload"] = json.loads(value.pop("payload_json"))
        return value

    def amendment(self, identifier):
        with self._connection() as connection:
            if not self._has_amendments(connection):
                return None
            return self._amendment(
                connection.execute(
                    "SELECT * FROM amendments WHERE id=?", (identifier,)
                ).fetchone()
            )

    def pending_amendments(self):
        with self._connection() as connection:
            if not self._has_amendments(connection):
                return []
            return [
                self._amendment(row)
                for row in connection.execute(
                    "SELECT * FROM amendments WHERE state NOT IN ('complete','aborted') ORDER BY created_at,id"
                )
            ]

    @staticmethod
    def _item_binding(item):
        return {key: value for key, value in item.items() if key != "updated_at"}

    @classmethod
    def _amendment_item_matches(cls, item, expected, project_state):
        actual = cls._item_binding(item)
        if actual == expected:
            return True
        if (
            project_state in {"cancelling", "cancelled"}
            and actual["state"] == "cancelled"
        ):
            # Cancellation can close an item while its paired journal still
            # needs reconciliation; scope, plan, run and spend stay exact.
            return {
                k: v for k, v in actual.items() if k not in {"state", "reason"}
            } == {k: v for k, v in expected.items() if k not in {"state", "reason"}}
        return False

    def begin_amendment(
        self,
        identifier,
        *,
        expected_config,
        expected_item,
        replacement_config,
        replacement_spec,
        replacement_plan,
        reason,
        preserve_work=False,
    ):
        """Fence dispatch before changing either project's selected projections."""
        _identifier(identifier, "amendment id")
        _text(reason, "amendment reason")
        item_id = _identifier(expected_item.get("id"), "item id")
        expected_item = self._item_binding(expected_item)
        if {
            k: v
            for k, v in replacement_config.items()
            if k not in {"release", "backlog_digest"}
        } != {
            k: v
            for k, v in expected_config.items()
            if k not in {"release", "backlog_digest"}
        }:
            raise ProjectStoreError("amendment changes immutable project identity")
        before_spec = expected_item["spec"]
        if type(preserve_work) is not bool:
            raise ProjectStoreError("Invalid runtime-only projection")
        if preserve_work and (
            replacement_spec != before_spec
            or replacement_plan != expected_item["plan"]
            or replacement_config["backlog_digest"] != expected_config["backlog_digest"]
        ):
            raise ProjectStoreError("Runtime-only update cannot change accepted work")
        mutable = {"write_paths", "plan", "hold_reason"}
        if {k: v for k, v in replacement_spec.items() if k not in mutable} != {
            k: v for k, v in before_spec.items() if k not in mutable
        }:
            raise ProjectStoreError("amendment changes frozen backlog obligations")
        if not set(before_spec["write_paths"]) <= set(replacement_spec["write_paths"]):
            raise ProjectStoreError("amendment removes accepted scope")
        if replacement_spec.get("hold_reason") not in (
            None,
            before_spec.get("hold_reason"),
        ):
            raise ProjectStoreError("amendment invents a different hold")
        plan_json = _plan(replacement_plan, replacement_spec)
        prior_plan = expected_item["plan"]
        if prior_plan is None or {
            k: v for k, v in replacement_plan.items() if k != "tasks"
        } != {k: v for k, v in prior_plan.items() if k != "tasks"}:
            raise ProjectStoreError("amendment changes frozen plan checks or identity")
        old_tasks = {task["id"]: task for task in prior_plan["tasks"]}
        if set(old_tasks) != {task["id"] for task in replacement_plan["tasks"]}:
            raise ProjectStoreError("amendment changes task identities")
        for task in replacement_plan["tasks"]:
            previous = old_tasks[task["id"]]
            if {k: v for k, v in task.items() if k != "write_paths"} != {
                k: v for k, v in previous.items() if k != "write_paths"
            } or not set(previous["write_paths"]) <= set(task["write_paths"]):
                raise ProjectStoreError("amendment changes frozen task obligations")
        if replacement_spec.get("plan") != json.loads(plan_json):
            raise ProjectStoreError("amended item and plan differ")
        payload = {
            "item_id": item_id,
            "expected_config": expected_config,
            "expected_item": expected_item,
            "replacement_config": replacement_config,
            "replacement_spec": replacement_spec,
            "replacement_plan": json.loads(plan_json),
            "reason": reason,
        }
        if preserve_work:
            payload["preserve_work"] = True
        encoded = _encode(payload, "amendment")
        with self._transaction() as connection:
            if not self._has_amendments(connection):
                raise ProjectStoreError("explicit project schema upgrade required")
            old = connection.execute(
                "SELECT * FROM amendments WHERE id=?", (identifier,)
            ).fetchone()
            if old is not None:
                if old["payload_json"] != encoded:
                    raise ProjectStoreError(
                        "amendment id already binds different input"
                    )
                return self._amendment(old)
            self._require_ready(connection)
            current = self._project(connection)
            item = self._item(connection, item_id)
            if current["state"] in {"cancelled", "cancelling", "completed"}:
                raise ProjectStoreError("terminal or cancelling project cannot amend")
            if (
                current["config"] != expected_config
                or self._item_binding(item) != expected_item
            ):
                raise ProjectStoreError("stale amendment predecessor")
            # A bound item becomes running after one task is recovered, even
            # before dispatch. The recovery owner holds its execution lock and
            # proves all effects stopped before amending another task.
            if item["state"] not in {"blocked", "ready", "pending", "running"}:
                raise ProjectStoreError("amendment needs a stopped item")
            now = time.time()
            connection.execute(
                "INSERT INTO amendments VALUES(?,'prepared',?,?,?)",
                (identifier, encoded, now, now),
            )
            self._event(
                connection, "amendment_prepared", {"id": identifier, "item_id": item_id}
            )
            return self._amendment(
                connection.execute(
                    "SELECT * FROM amendments WHERE id=?", (identifier,)
                ).fetchone()
            )

    def apply_amendment(self, identifier):
        with self._transaction() as connection:
            value = self._amendment(
                connection.execute(
                    "SELECT * FROM amendments WHERE id=?", (identifier,)
                ).fetchone()
            )
            if value is None:
                raise ProjectStoreError("unknown amendment")
            if value["state"] in {"applied", "complete"}:
                return value
            if value["state"] == "aborted":
                raise ProjectStoreError("amendment was aborted")
            payload = value["payload"]
            current = self._project(connection)
            item = self._item(connection, payload["item_id"])
            if current["state"] == "completed":
                raise ProjectStoreError("project control prevents amendment")
            if current["config"] != payload[
                "expected_config"
            ] or not self._amendment_item_matches(
                item, payload["expected_item"], current["state"]
            ):
                raise ProjectStoreError(
                    "amendment predecessor changed before publication"
                )
            old_backlog = json.loads(
                connection.execute(
                    "SELECT backlog_json FROM project WHERE singleton=1"
                ).fetchone()[0]
            )
            backlog = [
                payload["replacement_spec"]
                if spec["id"] == payload["item_id"]
                else spec
                for spec in old_backlog
            ]
            config_json, backlog_json, _, _ = _admission(
                payload["replacement_config"], backlog
            )
            now = time.time()
            connection.execute(
                "UPDATE project SET config_json=?,backlog_json=?,updated_at=? WHERE singleton=1",
                (config_json, backlog_json, now),
            )
            next_state = (
                "cancelled"
                if current["state"] in {"cancelled", "cancelling"}
                else ("running" if item["run_dir"] else "ready")
            )
            if not payload.get("preserve_work"):
                connection.execute(
                    "UPDATE items SET spec_json=?,plan_json=?,state=?,reason=NULL,updated_at=? WHERE id=?",
                    (
                        _encode(payload["replacement_spec"], "item spec"),
                        _encode(payload["replacement_plan"], "plan"),
                        next_state,
                        now,
                        item["id"],
                    ),
                )
            connection.execute(
                "UPDATE amendments SET state='applied',updated_at=? WHERE id=?",
                (now, identifier),
            )
            self._event(connection, "amendment_applied", {"id": identifier})
            return self._amendment(
                connection.execute(
                    "SELECT * FROM amendments WHERE id=?", (identifier,)
                ).fetchone()
            )

    def finish_amendment(self, identifier):
        with self._transaction() as connection:
            value = self._amendment(
                connection.execute(
                    "SELECT * FROM amendments WHERE id=?", (identifier,)
                ).fetchone()
            )
            if value is None or value["state"] in {"prepared", "aborted"}:
                raise ProjectStoreError("amendment projections are not applied")
            if value["state"] == "complete":
                return value
            now = time.time()
            connection.execute(
                "UPDATE amendments SET state='complete',updated_at=? WHERE id=?",
                (now, identifier),
            )
            # A concurrent user pause/cancel is preserved; only a blocked project
            # becomes eligible again after its paired state publication.
            if not value["payload"].get("preserve_work"):
                connection.execute(
                    "UPDATE project SET state=CASE WHEN state='blocked' THEN 'active' ELSE state END,updated_at=? WHERE singleton=1",
                    (now,),
                )
            self._event(connection, "amendment_completed", {"id": identifier})
            return self._amendment(
                connection.execute(
                    "SELECT * FROM amendments WHERE id=?", (identifier,)
                ).fetchone()
            )

    def abort_amendment(self, identifier):
        """Only the owner proving both preimages intact can abort preparation."""
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM amendments WHERE id=?", (identifier,)
            ).fetchone()
            value = self._amendment(row)
            if value is None or value["state"] not in {"prepared", "aborted"}:
                raise ProjectStoreError("published amendment must reconcile forward")
            if value["state"] == "aborted":
                return value
            payload = value["payload"]
            current = self._project(connection)
            if current["config"] != payload[
                "expected_config"
            ] or not self._amendment_item_matches(
                self._item(connection, payload["item_id"]),
                payload["expected_item"],
                current["state"],
            ):
                raise ProjectStoreError("amendment preimages changed before abort")
            connection.execute(
                "UPDATE amendments SET state='aborted',updated_at=? WHERE id=?",
                (time.time(), identifier),
            )
            self._event(connection, "amendment_aborted", {"id": identifier})
            return self._amendment(
                connection.execute(
                    "SELECT * FROM amendments WHERE id=?", (identifier,)
                ).fetchone()
            )

    def scheduling_cursor(self):
        with self._connection() as connection:
            if not self._has_amendments(connection):
                return None
            row = connection.execute(
                "SELECT cursor FROM scheduler WHERE singleton=1"
            ).fetchone()
            return row[0] if row else None

    def advance_cursor(self, item_id):
        with self._transaction() as connection:
            self._require_ready(connection)
            self._item(connection, item_id)
            connection.execute(
                "INSERT INTO scheduler VALUES(1,?) ON CONFLICT(singleton) DO UPDATE SET cursor=excluded.cursor",
                (item_id,),
            )

    def set_state(self, state):
        if type(state) is not str or state not in PROJECT_STATES:
            raise ProjectStoreError("invalid project state")
        with self._transaction() as connection:
            if state not in {"paused", "cancelling", "cancelled", "blocked"}:
                self._require_ready(connection)
            current = self._project(connection)
            if current["state"] == state:
                return current
            if current["state"] in {"completed", "cancelled"}:
                raise ProjectStoreError("terminal project cannot resume")
            if (
                state == "completed"
                and connection.execute(
                    "SELECT 1 FROM items WHERE state!='delivered' LIMIT 1"
                ).fetchone()
            ):
                raise ProjectStoreError(
                    "project completion requires every backlog delivery"
                )
            connection.execute(
                "UPDATE project SET state=?,updated_at=?,wait_reason=NULL,next_check=NULL WHERE singleton=1",
                (state, time.time()),
            )
            self._event(connection, "project_state", {"state": state})
            return self._project(connection)

    def claim_item(self, identifier):
        with self._transaction() as connection:
            self._require_ready(connection)
            item = self._item(connection, identifier)
            if (
                self._project(connection)["state"] != "active"
                or item["state"] != "pending"
                or item["plan"] is not None
                or not self._dependencies_ready(connection, identifier)
            ):
                return None
            if item["planning_attempts"] >= 3:
                connection.execute(
                    "UPDATE items SET state='blocked',reason='planning_budget_exhausted',updated_at=? WHERE id=?",
                    (time.time(), identifier),
                )
                self._event(connection, "planning_budget_exhausted", {"id": identifier})
                self._progress(connection)
                return None
            connection.execute(
                "UPDATE items SET state='planning',planning_attempts=planning_attempts+1,reason=NULL,updated_at=? WHERE id=?",
                (time.time(), identifier),
            )
            self._event(
                connection,
                "planning_claimed",
                {"id": identifier, "attempt": item["planning_attempts"] + 1},
            )
            self._progress(connection)
            return self._item(connection, identifier)

    def set_plan(self, identifier, plan):
        # Validate outside the write transaction; compare immutable spec inside.
        with self._connection() as connection:
            spec = self._item(connection, identifier)["spec"]
        encoded = _plan(plan, spec)
        with self._transaction() as connection:
            self._require_ready(connection)
            item = self._item(connection, identifier)
            if item["plan"] is not None:
                if _encode(item["plan"], "item plan") != encoded:
                    raise ProjectStoreError("accepted item plan is immutable")
                return item
            if (
                item["state"] != "planning"
                or item["run_dir"] is not None
                or self._project(connection)["state"] not in {"active", "paused"}
            ):
                raise ProjectStoreError(
                    "item is not awaiting a current planning result"
                )
            connection.execute(
                "UPDATE items SET plan_json=?,state='ready',reason=NULL,updated_at=? WHERE id=?",
                (encoded, time.time(), identifier),
            )
            self._event(connection, "plan_frozen", {"id": identifier})
            self._progress(connection)
            return self._item(connection, identifier)

    def bind_run(self, identifier, run_dir):
        run_dir = _absolute(str(run_dir), "batch run directory")
        with self._transaction() as connection:
            self._require_ready(connection)
            item = self._item(connection, identifier)
            if item["run_dir"] is not None:
                if item["run_dir"] != run_dir:
                    raise ProjectStoreError("item already has its immutable batch run")
                return item
            if (
                item["state"] != "ready"
                or item["plan"] is None
                or self._project(connection)["state"] != "active"
                or not self._dependencies_ready(connection, identifier)
            ):
                raise ProjectStoreError("batch binding requires an eligible ready item")
            if connection.execute(
                "SELECT 1 FROM items WHERE run_dir=?", (run_dir,)
            ).fetchone():
                raise ProjectStoreError("batch run already belongs to another item")
            connection.execute(
                "UPDATE items SET run_dir=?,state='running',reason=NULL,updated_at=? WHERE id=?",
                (run_dir, time.time(), identifier),
            )
            self._event(connection, "run_bound", {"id": identifier, "run_dir": run_dir})
            self._progress(connection)
            return self._item(connection, identifier)

    def finish_item(self, identifier, state, reason=None):
        if (
            type(state) is not str
            or state not in ITEM_STATES
            or reason is not None
            and type(reason) is not str
        ):
            raise ProjectStoreError("invalid item outcome")
        if reason is not None:
            _text(reason, "item reason")
        with self._transaction() as connection:
            item = self._item(connection, identifier)
            if item["state"] == state and item["reason"] == reason:
                return item
            if item["state"] in {"delivered", "cancelled"}:
                raise ProjectStoreError("terminal backlog item is immutable")
            if (
                state in {"pending", "planning", "ready"}
                and item["run_dir"] is not None
            ):
                raise ProjectStoreError("bound item cannot return to pre-run state")
            if state == "planning":
                raise ProjectStoreError("planning must use claim_item")
            if state == "pending" and item["plan"] is not None:
                raise ProjectStoreError("frozen item plan cannot be replanned")
            if state == "ready" and item["plan"] is None:
                raise ProjectStoreError("ready item needs its frozen plan")
            if state in {"running", "delivered"} and item["run_dir"] is None:
                raise ProjectStoreError("item outcome requires its immutable run")
            connection.execute(
                "UPDATE items SET state=?,reason=?,updated_at=? WHERE id=?",
                (state, reason, time.time(), identifier),
            )
            self._event(
                connection,
                "item_state",
                {"id": identifier, "state": state, "reason": reason},
            )
            self._progress(connection)
            return self._item(connection, identifier)

    def record_wait(self, reason, next_check):
        _text(reason, "wait reason")
        try:
            valid_timestamp = next_check is None or (
                type(next_check) in (int, float)
                and math.isfinite(next_check)
                and next_check >= 0
            )
        except OverflowError:
            valid_timestamp = False
        if not valid_timestamp:
            raise ProjectStoreError("next_check must be a finite nonnegative timestamp")
        with self._transaction() as connection:
            project = self._project(connection)
            if project["state"] != "active" and not (
                next_check is None and project["state"] in {"blocked", "cancelling"}
            ):
                raise ProjectStoreError(
                    "only active projects can wait for automatic continuation"
                )
            if project["wait_reason"] == reason and project["next_check"] == next_check:
                return project
            connection.execute(
                "UPDATE project SET wait_reason=?,next_check=?,updated_at=? WHERE singleton=1",
                (reason, next_check, time.time()),
            )
            self._event(
                connection, "project_wait", {"reason": reason, "next_check": next_check}
            )
            return self._project(connection)

    def clear_wait(self):
        with self._transaction() as connection:
            project = self._project(connection)
            if project["wait_reason"] is not None or project["next_check"] is not None:
                connection.execute(
                    "UPDATE project SET wait_reason=NULL,next_check=NULL,updated_at=? WHERE singleton=1",
                    (time.time(),),
                )
                self._event(connection, "wait_cleared", {})
            return self._project(connection)

    def event(self, kind, payload):
        _identifier(kind, "event kind")
        encoded = _encode(payload, "event payload")
        with self._transaction() as connection:
            self._project(connection)
            return self._event(connection, kind, json.loads(encoded))

    def status(self):
        with self._connection() as connection:
            connection.execute("BEGIN")
            project = self._project(connection)
            rows = [
                dict(row)
                for row in connection.execute(
                    "SELECT id,state,run_dir,reason,planning_attempts FROM items ORDER BY ordinal"
                )
            ]
            counts = dict.fromkeys(sorted(ITEM_STATES), 0)
            for item in rows:
                counts[item["state"]] += 1
            return {**project, "counts": counts, "items": rows}

    def continuation_snapshot(self):
        """One bounded current-state read; no eligibility changes or history walk."""
        with self._connection() as connection:
            connection.execute("BEGIN")
            current = self._project(connection)
            items = [
                dict(row)
                for row in connection.execute(
                    "SELECT id,state,reason,run_dir,"
                    "json_extract(spec_json,'$.hold_reason') IS NOT NULL AS held FROM items ORDER BY ordinal"
                )
            ]
            dependencies = {}
            for row in connection.execute(
                "SELECT item_id,dependency_id FROM dependencies ORDER BY item_id,dependency_id"
            ):
                dependencies.setdefault(row["item_id"], []).append(row["dependency_id"])
            for item in items:
                item["depends_on"] = dependencies.get(item["id"], [])
            amendments = []
            if self._has_amendments(connection):
                amendments = [
                    dict(row)
                    for row in connection.execute(
                        "SELECT id,state FROM amendments WHERE state NOT IN ('complete','aborted')"
                    )
                ]
            return {
                "state": current["state"],
                "config": current["config"],
                "items": items,
                "pending_amendments": amendments,
                "last_progress_at": current["last_progress_at"],
                "wait_reason": current["wait_reason"],
            }
