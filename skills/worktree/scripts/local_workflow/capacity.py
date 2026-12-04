"""Host-neutral managed-native occupancy, separate from task attempt history.

Callers reserve before handing control to a native process and retain an exact
invocation journal. They observe owned process/descendant closure before finish.
No lease expires or becomes free merely because its owner or app disappeared.
Every method closes its SQLite transaction before returning to the caller.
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


class CapacityError(ValueError):
    """Unsafe state, changed lease authority, or invalid capacity request."""


_APPLICATION = 0x4C574350
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
_SCHEMA = """
CREATE TABLE leases (
    lease_id TEXT PRIMARY KEY, owner_json TEXT NOT NULL,
    ceiling INTEGER NOT NULL CHECK(ceiling BETWEEN 1 AND 8),
    state TEXT NOT NULL CHECK(state IN ('reserved','unknown','released')),
    observation_json TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX leases_active ON leases(created_at,lease_id) WHERE state != 'released';
CREATE TABLE events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    lease_id TEXT NOT NULL REFERENCES leases(lease_id), state TEXT NOT NULL,
    observation_json TEXT, created_at REAL NOT NULL
);
CREATE INDEX events_lease ON events(lease_id,seq);
"""


def _object(value, name):
    def validate(item):
        if item is None or type(item) in (str, int, bool):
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
        raise CapacityError(f"{name} must contain finite JSON data")

    if type(value) is not dict:
        raise CapacityError(f"{name} must be an object")
    try:
        validate(value)
        encoded = json.dumps(
            value, sort_keys=True, ensure_ascii=True, separators=(",", ":")
        )
    except (ValueError, TypeError, RecursionError, OverflowError) as exc:
        raise CapacityError(f"invalid {name}") from exc
    if len(encoded.encode()) > 65536:
        raise CapacityError(f"{name} exceeds its bound; retain evidence by reference")
    return encoded


def _identifier(value):
    if type(value) is not str or not _IDENTIFIER.fullmatch(value):
        raise CapacityError("invalid native lease id")
    return value


def default_path():
    """The project registry's host-neutral location, with no project import."""
    root = Path(
        os.environ.get(
            "LOCAL_WORKFLOW_STATE_HOME",
            str(Path.home() / ".local/state/agent-workflows"),
        )
    )
    if not root.is_absolute():
        raise CapacityError("workflow state home must be absolute")
    return root / "capacity.sqlite"


class Capacity:
    """One private local pool for every managed Codex/Claude native role.

    create=False provides non-creating status access. Initialization never adopts
    an unrelated SQLite database or releases any prior uncertain occupancy.
    """

    def __init__(self, path=None, *, create=True):
        path = default_path() if path is None else Path(path)
        if not path.is_absolute() or ".." in path.parts:
            raise CapacityError("capacity path must be absolute and canonical")
        self.path = Path(os.path.abspath(path))
        self._parent_identity = self._database_identity = None
        for directory in (*reversed(self.path.parent.parents), self.path.parent):
            try:
                info = directory.lstat()
            except FileNotFoundError:
                if not create:
                    raise CapacityError("capacity directory does not exist") from None
                directory.mkdir(mode=0o700, exist_ok=True)
                info = directory.lstat()
            if not stat.S_ISDIR(info.st_mode):
                raise CapacityError(
                    "capacity path has a symlink or non-directory ancestor"
                )
        if create:
            # Validate the parent before creating any state within it.
            self._check_parent()
            try:
                descriptor = os.open(
                    self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600
                )
            except FileExistsError:
                pass
            else:
                os.close(descriptor)
        self._check_files()
        parent, database = self.path.parent.lstat(), self.path.lstat()
        self._parent_identity = parent.st_dev, parent.st_ino
        self._database_identity = database.st_dev, database.st_ino
        try:
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE" if create else "BEGIN")
                try:
                    version = connection.execute("PRAGMA user_version").fetchone()[0]
                    application = connection.execute(
                        "PRAGMA application_id"
                    ).fetchone()[0]
                    if version != 1 or application != _APPLICATION:
                        if (
                            not create
                            or version != 0
                            or application != 0
                            or connection.execute(
                                "SELECT 1 FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' LIMIT 1"
                            ).fetchone()
                        ):
                            raise CapacityError("unsupported capacity database schema")
                        for statement in _SCHEMA.split(";"):
                            if statement.strip():
                                connection.execute(statement)
                        connection.execute(f"PRAGMA application_id={_APPLICATION}")
                        connection.execute("PRAGMA user_version=1")
                    connection.commit()
                    if create:
                        connection.execute("PRAGMA journal_mode=WAL")
                except BaseException:
                    connection.rollback()
                    raise
        except sqlite3.DatabaseError as exc:
            raise CapacityError(
                "capacity database is unreadable or unavailable"
            ) from exc

    def _check_parent(self):
        for directory in (*reversed(self.path.parent.parents), self.path.parent):
            if not stat.S_ISDIR(directory.lstat().st_mode):
                raise CapacityError(
                    "capacity path has a symlink or non-directory ancestor"
                )
        info = self.path.parent.lstat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise CapacityError("capacity directory must be owned and private")
        if (
            self._parent_identity is not None
            and (info.st_dev, info.st_ino) != self._parent_identity
        ):
            raise CapacityError("capacity directory identity changed")

    def _check_files(self):
        self._check_parent()
        for path in (
            self.path,
            Path(str(self.path) + "-wal"),
            Path(str(self.path) + "-shm"),
        ):
            try:
                info = path.lstat()
            except FileNotFoundError:
                if path == self.path:
                    raise CapacityError("capacity database disappeared") from None
                continue
            # SQLite may unlink a sidecar after lstat when its last connection
            # closes. Recheck that optional name rather than trusting its inode.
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
                raise CapacityError(
                    "capacity files must be private owned single-link regular files"
                )
            if (
                path == self.path
                and self._database_identity is not None
                and (info.st_dev, info.st_ino) != self._database_identity
            ):
                raise CapacityError("capacity database identity changed")

    @contextmanager
    def _connection(self):
        self._check_files()
        connection = sqlite3.connect(
            self.path.as_uri() + "?mode=rw", uri=True, timeout=5, isolation_level=None
        )
        connection.row_factory = sqlite3.Row
        try:
            self._check_files()
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA synchronous=FULL")
            yield connection
        except sqlite3.DatabaseError as exc:
            raise CapacityError("capacity database operation failed") from exc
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
    def _record(row):
        value = dict(row)
        value["owner"] = json.loads(value.pop("owner_json"))
        observation = value.pop("observation_json")
        value["observation"] = json.loads(observation) if observation else None
        return value

    def reserve(self, lease_id, owner, limit=8):
        """Book before native launch; replay returns history, not launch permission."""
        _identifier(lease_id)
        encoded = _object(owner, "lease owner")
        if not owner:
            raise CapacityError("lease owner identity cannot be empty")
        if type(limit) is not int or not 1 <= limit <= 8:
            raise CapacityError("native ceiling must be an integer in 1..8")
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM leases WHERE lease_id=?", (lease_id,)
            ).fetchone()
            if row is not None:
                if row["owner_json"] != encoded or row["ceiling"] != limit:
                    raise CapacityError("native lease identity changed")
                return self._record(row)
            if (
                connection.execute(
                    "SELECT COUNT(*) FROM leases INDEXED BY leases_active WHERE state != 'released'"
                ).fetchone()[0]
                >= limit
            ):
                return None
            now = time.time()
            connection.execute(
                "INSERT INTO leases VALUES(?,?,?,'reserved',NULL,?,?)",
                (lease_id, encoded, limit, now, now),
            )
            connection.execute(
                "INSERT INTO events(lease_id,state,created_at) VALUES(?,'reserved',?)",
                (lease_id, now),
            )
            return self._record(
                connection.execute(
                    "SELECT * FROM leases WHERE lease_id=?", (lease_id,)
                ).fetchone()
            )

    def finish(self, lease_id, owner, observation):
        """Record exact caller-observed closure; unknown keeps its occupied slot.

        This store cannot observe processes. The caller must verify its exact
        invocation and descendants, or prove that no launch occurred, before
        supplying literal quiescent=True. No timeout or owner liveness inference
        grants release. Prior observations remain append-only evidence.
        """
        _identifier(lease_id)
        encoded = _object(owner, "lease owner")
        evidence = _object(observation, "quiescence observation")
        quiescent = observation.get("quiescent")
        if quiescent is not None and type(quiescent) is not bool:
            raise CapacityError("quiescence must be boolean or unknown")
        state = "released" if quiescent is True else "unknown"
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM leases WHERE lease_id=?", (lease_id,)
            ).fetchone()
            if row is None or row["owner_json"] != encoded:
                raise CapacityError("native lease owner does not match")
            if row["state"] == state and row["observation_json"] == evidence:
                return self._record(row)
            if row["state"] == "released":
                raise CapacityError("conflicting terminal native observation")
            now = time.time()
            connection.execute(
                "UPDATE leases SET state=?,observation_json=?,updated_at=? WHERE lease_id=?",
                (state, evidence, now, lease_id),
            )
            connection.execute(
                "INSERT INTO events(lease_id,state,observation_json,created_at) VALUES(?,?,?,?)",
                (lease_id, state, evidence, now),
            )
            return self._record(
                connection.execute(
                    "SELECT * FROM leases WHERE lease_id=?", (lease_id,)
                ).fetchone()
            )

    def active(self):
        """Indexed current occupancy, never a history scan or liveness claim."""
        with self._connection() as connection:
            return [
                self._record(row)
                for row in connection.execute(
                    "SELECT * FROM leases INDEXED BY leases_active WHERE state != 'released' "
                    "ORDER BY created_at,lease_id"
                )
            ]

    def lookup(self, lease_id):
        _identifier(lease_id)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM leases WHERE lease_id=?", (lease_id,)
            ).fetchone()
            return self._record(row) if row is not None else None
