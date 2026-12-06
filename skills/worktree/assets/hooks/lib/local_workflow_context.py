"""Bounded read-only lookup of current foreground-run authority for hooks.

The cwd, current native stage and database reservation establish task scope. Environment
variables select the native home only; they cannot grant local-run authority.
This module never imports the runner, scans history, or invokes a workflow owner.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import quote

from agent_runtime import installed_skills_dir


class LocalContextError(ValueError):
    """A candidate local context exists but cannot grant current authority."""


@dataclass(frozen=True)
class LocalContext:
    role: str
    state_root: Path
    project_root: Path
    run_dir: Path
    run_id: str
    state: str
    task_root: Path | None = None
    task_id: str | None = None
    attempt: int | None = None
    write_paths: tuple[str, ...] = ()
    procedures: tuple[str, ...] = ()
    protected_roots: tuple[Path, ...] = ()
    quiescent: bool = False


def _path(value: str | Path) -> Path:
    path = Path(value).expanduser()
    if ".." in path.parts:
        raise LocalContextError("local context has noncanonical ancestry")
    return Path(os.path.abspath(path))


def _directories(path: Path, *, private_from: Path | None = None) -> None:
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        sticky = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid not in {0, os.getuid()}
            or info.st_mode & 0o022
            and not sticky
        ):
            raise LocalContextError("unsafe local context directory")
        if private_from is not None and part.is_relative_to(private_from):
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise LocalContextError("local state directories must be private")


def _regular(path: Path, *, maximum: int | None = None) -> tuple[int, int, int, int]:
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_nlink != 1
        or info.st_mode & 0o077
        or maximum is not None
        and info.st_size > maximum
    ):
        raise LocalContextError("unsafe local context file")
    return info.st_dev, info.st_ino, info.st_mode, info.st_uid


def _optional_sidecar(path: Path) -> None:
    """Validate a current WAL/SHM pathname without rejecting SQLite's unlink race."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if info.st_nlink == 0:
        # The last SQLite connection may unlink this optional inode during
        # lstat. Recheck once, validating a replacement rather than granting
        # authority from the disappearing inode. The database stays strict.
        try:
            info = path.lstat()
        except FileNotFoundError:
            return
        if (
            info.st_nlink == 0
            and stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and not info.st_mode & 0o077
        ):
            return
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_nlink != 1
        or info.st_mode & 0o077
    ):
        raise LocalContextError("unsafe local SQLite sidecar")


def _json_bytes(path: Path, *, maximum: int = 16384) -> tuple[bytes, dict]:
    _regular(path, maximum=maximum)

    def identity(info):
        return (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            info.st_uid,
            info.st_nlink,
            info.st_size,
            info.st_mtime_ns,
            info.st_ctime_ns,
        )

    before = identity(path.lstat())
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if identity(os.fstat(stream.fileno())) != before:
            raise LocalContextError("local registration changed before reading")
        data = stream.read(maximum + 1)
        value = json.loads(data)
        after = identity(os.fstat(stream.fileno()))
    if (
        len(data) > maximum
        or after != before
        or identity(path.lstat()) != before
        or type(value) is not dict
    ):
        raise LocalContextError("local registration changed or is invalid")
    return data, value


def _json_file(path: Path) -> dict:
    return _json_bytes(path)[1]


def _migrated_root(location: Path, state_root: Path) -> LocalContext | None:
    """Route a completed old-run fence, without importing any old engine authority."""
    home = state_root.parent
    found = []
    for owner, name in (("implement", "implement"), ("agentic-sdlc", "sdlc-runs")):
        index_root = home / name
        if not index_root.exists() and not index_root.is_symlink():
            continue
        _directories(index_root)
        indexes = []
        with os.scandir(index_root) as entries:
            for entry in entries:
                if len(indexes) >= 4096:
                    raise LocalContextError(
                        "legacy project index exceeds bounded lookup"
                    )
                indexes.append(Path(entry.path))
        for index in indexes:
            if index.name == "bindings" or not stat.S_ISDIR(index.lstat().st_mode):
                continue
            project_path = index / "project.json"
            if not project_path.exists() and not project_path.is_symlink():
                continue
            project_data, project = _json_bytes(project_path)
            roots = (project.get("project_root"), project.get("logical_project_root"))
            if str(location) not in roots:
                if str(location.resolve()) in roots:
                    raise LocalContextError("migrated root aliases cannot grant scope")
                continue
            if (
                project.get("schema") != "workflow/project-v2"
                or project.get("owner") != owner
            ):
                raise LocalContextError("legacy project identity differs")
            pointer_path = index / "active-run.json"
            if not pointer_path.exists() and not pointer_path.is_symlink():
                continue
            pointer_data, pointer = _json_bytes(pointer_path)
            run_id = pointer.get("run_id")
            if (
                pointer.get("schema") != "workflow/active-run-v1"
                or not isinstance(run_id, str)
                or not re.fullmatch(r"run-[a-z0-9][a-z0-9-]{0,79}", run_id)
            ):
                raise LocalContextError("legacy active-run identity differs")
            run_dir = index / run_id
            _directories(run_dir)
            data, record = _json_bytes(run_dir / "run.json", maximum=131072)
            if (
                record.get("schema") != "workflow/run-v4"
                or record.get("run_id") != run_id
                or record.get("owner") != owner
            ):
                raise LocalContextError("legacy run identity differs")
            if not any(
                (
                    record.get("status") == "migrated",
                    record.get("fence") == "migrated",
                    "migration" in record,
                )
            ):
                continue
            migration = record.get("migration")
            if (
                record.get("status") != "migrated"
                or record.get("fence") != "migrated"
                or type(migration) is not dict
                or str(location)
                not in (record.get("project_root"), record.get("logical_project_root"))
                or not isinstance(migration.get("prepared_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", migration["prepared_sha256"])
                or not isinstance(migration.get("receipt"), str)
            ):
                raise LocalContextError("legacy migration fence is incomplete or stale")
            receipt_path = _path(migration["receipt"])
            if (
                receipt_path.name != "complete.json"
                or str(receipt_path) != migration["receipt"]
            ):
                raise LocalContextError("migration completion path differs")
            _directories(receipt_path.parent, private_from=receipt_path.parent)
            receipt_data, receipt = _json_bytes(receipt_path, maximum=131072)
            if (
                receipt.get("schema") != "local-workflow/migration-complete-v1"
                or receipt.get("status") != "migrated"
                or receipt.get("old_run") != str(run_dir)
                or receipt.get("prepared_sha256") != migration["prepared_sha256"]
                or receipt.get("run_sha256") != hashlib.sha256(data).hexdigest()
                or not isinstance(receipt.get("journal_sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", receipt["journal_sha256"])
                or any(
                    receipt.get(key) is not False
                    for key in (
                        "acceptance_credit",
                        "budget_reset",
                        "legacy_claims_released",
                    )
                )
            ):
                raise LocalContextError(
                    "migration completion differs from current fence"
                )
            _directories(location)
            for path, expected in (
                (project_path, project_data),
                (pointer_path, pointer_data),
                (run_dir / "run.json", data),
                (receipt_path, receipt_data),
            ):
                if _json_bytes(path, maximum=131072)[0] != expected:
                    raise LocalContextError(
                        "migration routing inputs changed during lookup"
                    )
            # Identity routing only: no old coordinator/native ownership, task
            # reservation, procedure grant, acceptance or budget reset is inferred.
            found.append(
                LocalContext(
                    "root",
                    state_root,
                    location,
                    run_dir,
                    run_id,
                    "migrated",
                    protected_roots=(
                        home / "implement",
                        home / "sdlc-runs",
                        receipt_path.parent,
                    ),
                    quiescent=True,
                )
            )
    if len(found) > 1:
        raise LocalContextError("multiple completed migrations require explicit intake")
    return found[0] if found else None


def _mapping(raw: str, name: str) -> dict:
    if not isinstance(raw, str) or len(raw) > 131072:
        raise LocalContextError(f"invalid local {name}")
    value = json.loads(raw)
    if type(value) is not dict:
        raise LocalContextError(f"invalid local {name}")
    return value


def _state_home() -> tuple[str, Path]:
    host = (
        "codex"
        if os.environ.get("CODEX_THREAD_ID")
        else os.environ.get("SKILLS_AGENT", "codex")
    )
    if host not in {"codex", "claude"}:
        raise LocalContextError("unknown native host")
    key, default = (
        ("CODEX_HOME", ".codex")
        if host == "codex"
        else ("CLAUDE_CONFIG_DIR", ".claude")
    )
    home = Path(os.environ.get(key, str(Path.home() / default))).expanduser()
    if not home.is_absolute():
        raise LocalContextError("native home must be absolute")
    return host, _path(home) / "local-workflows"


def _valid_claim(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    base = value[:-3] if value.endswith("/**") else value
    return (
        not any(
            part in {"", ".", ".."} or part.casefold() == ".git"
            for part in base.split("/")
        )
        and not any(char in base for char in "\\:*?[]\0")
        and not any(ord(char) < 32 for char in base)
    )


def _claims(value: object) -> tuple[str, ...]:
    if type(value) is not list or not all(_valid_claim(item) for item in value):
        raise LocalContextError("invalid local path scope")
    return tuple(value)


def _within(claim: str, allowed: tuple[str, ...]) -> bool:
    return any(
        claim == item
        or item.endswith("/**")
        and (claim == item[:-3] or claim.startswith(item[:-3] + "/"))
        for item in allowed
    )


def _reservation(connection, run, task_id, attempt, nonce):
    if (
        not isinstance(task_id, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", task_id)
        or type(attempt) is not int
        or attempt < 1
        or not isinstance(nonce, str)
        or not re.fullmatch(r"[0-9a-f]{32}", nonce)
    ):
        raise LocalContextError("invalid local stage task identity")
    row = connection.execute(
        "SELECT status,attempt,reservation_nonce,owner_generation,spec_json FROM tasks "
        "WHERE run_id=? AND task_id=? AND length(spec_json)<=131072",
        (run["run_id"], task_id),
    ).fetchone()
    if (
        row is None
        or row["attempt"] != attempt
        or row["status"] not in {"reserved", "running"}
        or row["owner_generation"] != run["owner_generation"]
        or row["reservation_nonce"] != nonce
    ):
        raise LocalContextError("local task reservation is stale or not active")
    spec = _mapping(row["spec_json"], "task specification")
    procedures = spec.get("procedures", [])
    if (
        spec.get("id") != task_id
        or type(procedures) is not list
        or not all(
            isinstance(item, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", item)
            for item in procedures
        )
    ):
        raise LocalContextError("invalid local task scope")
    return _claims(spec.get("write_paths", [])), tuple(procedures)


def _native_stage(connection, run, candidate_root, run_dir):
    if run["state"] not in {"active", "paused"} or run["cancel_requested"]:
        raise LocalContextError("local native stage is not active")
    # Indexed pending-state query has a hard row/VM bound and never visits event
    # or attempt history. An unfinished stage remains unresolved on interruption.
    rows = connection.execute(
        "SELECT operation_id,owner_generation,payload_json FROM operations "
        "WHERE run_id=? AND state='pending' AND kind='native_stage' LIMIT 65",
        (run["run_id"],),
    ).fetchall()
    if len(rows) > 64:
        raise LocalContextError("too many pending native stages")
    matches = []
    for row in rows:
        stage = _mapping(row["payload_json"], "native stage")
        if stage.get("cwd") == str(candidate_root):
            matches.append((row, stage))
    if len(matches) != 1:
        raise LocalContextError("local candidate needs one current native stage")
    row, stage = matches[0]
    if row["owner_generation"] != run["owner_generation"]:
        raise LocalContextError("local native stage generation is stale")
    if stage.get("role") not in {"worker", "reviewer", "resolver"}:
        raise LocalContextError("invalid local native role")
    artifacts = stage.get("artifacts")
    if not isinstance(artifacts, str) or _path(artifacts) == run_dir:
        raise LocalContextError("invalid native stage artifacts")
    if not _path(artifacts).is_relative_to(run_dir):
        raise LocalContextError("native stage artifacts are outside run")
    _directories(_path(artifacts), private_from=run_dir)
    claims = _claims(stage.get("write_paths"))
    procedures = stage.get("procedures")
    if type(procedures) is not list or not all(
        isinstance(item, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", item)
        for item in procedures
    ):
        raise LocalContextError("invalid native stage procedures")
    if stage["role"] == "reviewer" and (claims or procedures):
        raise LocalContextError("review stage cannot grant mutations or procedures")
    return stage, claims, tuple(procedures)


def _parent_operation(connection, run, stage):
    identifier = stage.get("parent_operation_id")
    if not isinstance(identifier, str) or not identifier or len(identifier) > 256:
        raise LocalContextError("native candidate needs exact parent operation")
    # Extract only current authority fields, never full prepared manifests.
    row = connection.execute(
        "SELECT kind,owner_generation,"
        "json_extract(payload_json,'$.candidate') AS candidate,"
        "json_extract(payload_json,'$.task_id') AS task_id,"
        "json_extract(payload_json,'$.attempt') AS attempt,"
        "json_extract(payload_json,'$.prepared.id') AS prepared_id,"
        "json_extract(payload_json,'$.prepared.directory') AS directory,"
        "json_extract(payload_json,'$.prepared.candidate_path') AS candidate_path,"
        "json_extract(payload_json,'$.prepared.task_paths') AS task_paths,"
        "json_extract(payload_json,'$.prepared.conflict_paths') AS conflict_paths "
        "FROM operations WHERE run_id=? AND operation_id=? AND state='pending'",
        (run["run_id"], identifier),
    ).fetchone()
    if row is None or row["owner_generation"] != run["owner_generation"]:
        raise LocalContextError("native stage parent is absent or stale")
    return row


def _integration_intent(stage, run_dir):
    binding = stage.get("integration_intent")
    path = run_dir / "workspace/integration-intent.json"
    if type(binding) is not dict or binding.get("path") != str(path):
        raise LocalContextError("integration intent is not bound to this workspace")
    expected = binding.get("identity")
    if (
        type(expected) is not dict
        or set(expected) != {"device", "inode", "size", "mtime_ns", "ctime_ns"}
        or not all(type(value) is int and value >= 0 for value in expected.values())
    ):
        raise LocalContextError("invalid integration intent identity")
    _regular(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        actual = {
            "device": info.st_dev,
            "inode": info.st_ino,
            "size": info.st_size,
            "mtime_ns": info.st_mtime_ns,
            "ctime_ns": info.st_ctime_ns,
        }
        if actual != expected or path.lstat() != info:
            raise LocalContextError("integration intent changed since native launch")
    finally:
        os.close(descriptor)


def _stage_scope(connection, run, stage, root, run_dir, claims, procedures):
    task_id, attempt = stage.get("task_id"), stage.get("attempt")
    workspace = run_dir / "workspace"
    if root.parent == workspace / "tasks" or root == workspace / "integration":
        allowed, task_procedures = _reservation(
            connection, run, task_id, attempt, stage.get("reservation_nonce")
        )
        if not all(_within(claim, allowed) for claim in claims) or not set(
            procedures
        ).issubset(task_procedures):
            raise LocalContextError("native stage exceeds its task scope")
        if root.parent == workspace / "tasks":
            if (
                root.name != f"{task_id}-{attempt}"
                or stage.get("parent_operation_id") is not None
                or stage["role"] not in {"worker", "reviewer"}
            ):
                raise LocalContextError("native stage differs from task checkout")
        else:
            parent = _parent_operation(connection, run, stage)
            candidate = _mapping(parent["candidate"], "integration candidate")
            if (
                parent["kind"] != "integration"
                or parent["task_id"] != task_id
                or parent["attempt"] != attempt
                or candidate.get("task_id") != task_id
                or candidate.get("attempt") != attempt
                or candidate.get("status") not in {"committed", "nochange"}
                or _claims(candidate.get("claims")) != allowed
                or stage["role"] not in {"resolver", "reviewer"}
                or procedures
            ):
                raise LocalContextError("integration stage parent does not match")
            _integration_intent(stage, run_dir)
    else:
        if any(
            stage.get(key) is not None
            for key in ("task_id", "attempt", "reservation_nonce")
        ):
            raise LocalContextError("delivery stage cannot borrow a task reservation")
        parent = _parent_operation(connection, run, stage)
        expected_role = {
            "delivery_resolution": "resolver",
            "delivery_checks": "reviewer",
        }.get(parent["kind"])
        directory = workspace / "deliveries" / root.parent.name
        if (
            expected_role != stage["role"]
            or procedures
            or parent["prepared_id"] != directory.name
            or parent["directory"] != str(directory)
            or parent["candidate_path"] != str(root)
        ):
            raise LocalContextError("delivery stage parent does not match")
        allowed = _claims(json.loads(parent["task_paths"]))
        conflicts = _claims(json.loads(parent["conflict_paths"]))
        if not all(_within(claim, allowed) and claim in conflicts for claim in claims):
            raise LocalContextError("delivery resolver exceeds exact conflict paths")
        if (
            connection.execute(
                "SELECT 1 FROM tasks WHERE run_id=? AND status!='succeeded' LIMIT 1",
                (run["run_id"],),
            ).fetchone()
            is not None
            or connection.execute(
                "SELECT 1 FROM tasks WHERE run_id=? LIMIT 1", (run["run_id"],)
            ).fetchone()
            is None
        ):
            raise LocalContextError("delivery requires admitted tasks")
    return task_id, attempt


def lookup(cwd: str | Path) -> LocalContext | None:
    """Return exact current local identity, None for unrelated cwd, or fail closed.

    A registered root remains a local identity after pause/completion. A stopped
    root with no unresolved operations may use ordinary lead procedures, without
    granting a candidate role or reviving the retained run. Every
    candidate requires schema 2, no unfinished amendment, and one pending native
    stage in an active or draining-paused run. SQLite mode=ro observes committed
    WAL state; query_only and a bounded progress handler prohibit mutations and
    long scans.
    """
    host, state_root = _state_home()
    location = _path(cwd)
    resolved = location.resolve()
    if resolved != location and resolved.is_relative_to(state_root):
        raise LocalContextError("local task aliases cannot grant scope")
    worker = location.is_relative_to(state_root)
    registration = None
    if worker:
        pieces = location.relative_to(state_root).parts
        if len(pieces) < 4 or pieces[0] != "runs" or pieces[2] != "workspace":
            raise LocalContextError("local state is not an owned candidate")
        run_id = pieces[1]
        if pieces[3] == "tasks" and len(pieces) >= 5:
            count = 5
        elif pieces[3] == "integration":
            count = 4
        elif (
            pieces[3] == "deliveries"
            and len(pieces) >= 6
            and re.fullmatch(r"[0-9a-f]{32}", pieces[4])
            and pieces[5] == "candidate"
        ):
            count = 6
        else:
            raise LocalContextError("local state is not an owned candidate")
        candidate_root = state_root.joinpath(*pieces[:count])
    else:
        key = hashlib.sha256(
            json.dumps(str(location), sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        pointer = state_root / "projects" / (key + ".json")
        if not pointer.exists() and not pointer.is_symlink():
            return _migrated_root(location, state_root)
        _directories(pointer.parent, private_from=state_root)
        registration = _json_file(pointer)
        run_id = registration.get("run_id")
    if not isinstance(run_id, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", run_id
    ):
        raise LocalContextError("invalid local run identity")
    run_dir = state_root / "runs" / run_id
    _directories(run_dir, private_from=state_root)
    _directories(location)
    database = state_root / "state.sqlite"
    before = _regular(database)
    for suffix in ("-wal", "-shm"):
        _optional_sidecar(Path(str(database) + suffix))
    # New lead work has no database dependency. A retained registration still
    # requires the real read-only database; an unavailable driver is not absence.
    try:
        import sqlite3
    except (ImportError, OSError):
        raise LocalContextError("retained local registry requires SQLite") from None
    connection = None
    try:
        connection = sqlite3.connect(
            "file:" + quote(str(database), safe="/") + "?mode=ro",
            uri=True,
            timeout=0.05,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.set_progress_handler(lambda: 1, 20000)
        connection.execute("BEGIN")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version not in (1, 2):
            raise LocalContextError("unsupported local state version")
        # Recovery evidence can be large. Only bounded, unambiguous identity
        # strings leave SQLite; no recovery carrier is decoded by this hook.
        run = connection.execute(
            "SELECT run_id,profile,project_root,state,owner_generation,cancel_requested,"
            "CASE WHEN json_valid(metadata_json) THEN "
            "CASE WHEN json_type(metadata_json)='object' THEN "
            "(SELECT CASE WHEN count(*)=1 AND min(type)='text' "
            "AND length(CAST(min(value) AS BLOB)) BETWEEN 1 AND 4096 "
            "THEN min(value) END FROM json_each(metadata_json) WHERE key='run_dir') "
            "END END AS metadata_run_dir,"
            "CASE WHEN json_valid(metadata_json) THEN "
            "CASE WHEN json_type(metadata_json)='object' THEN "
            "(SELECT CASE WHEN count(*)=1 AND min(type)='text' "
            "AND length(CAST(min(value) AS BLOB)) BETWEEN 1 AND 6 "
            "THEN min(value) END FROM json_each(metadata_json) WHERE key='host') "
            "END END AS metadata_host FROM runs WHERE run_id=?",
            (run_id,),
        ).fetchone()
        if run is None or run["profile"] not in {"implement", "sdlc"}:
            raise LocalContextError("current local run is missing")
        if run["metadata_run_dir"] != str(run_dir) or run["metadata_host"] != host:
            raise LocalContextError("local run location or native host differs")
        project_root = _path(run["project_root"])
        if not worker:
            if (
                project_root != location
                or registration.get("run_dir") != str(run_dir)
                or registration.get("profile") != run["profile"]
            ):
                raise LocalContextError("local project registration differs")
            result = LocalContext(
                "root", state_root, project_root, run_dir, run_id, run["state"],
                quiescent=run["state"] in {"paused", "completed"}
                and connection.execute(
                    "SELECT 1 FROM operations WHERE run_id=? "
                    "AND state IS NOT 'completed' LIMIT 1", (run_id,),
                ).fetchone() is None,
            )
        else:
            if version != 2:
                raise LocalContextError("explicit stopped schema upgrade required")
            if connection.execute(
                "SELECT 1 FROM amendments WHERE run_id=? "
                "AND state NOT IN ('completed','aborted') LIMIT 1",
                (run_id,),
            ).fetchone():
                raise LocalContextError(
                    "unfinished local amendment requires reconciliation"
                )
            _directories(candidate_root.parent, private_from=state_root)
            stage, claims, procedures = _native_stage(
                connection, run, candidate_root, run_dir
            )
            task_id, attempt = _stage_scope(
                connection, run, stage, candidate_root, run_dir, claims, procedures
            )
            result = LocalContext(
                stage["role"],
                state_root,
                project_root,
                run_dir,
                run_id,
                run["state"],
                candidate_root,
                task_id,
                attempt,
                tuple(claims),
                tuple(procedures),
            )
        if _regular(database) != before:
            raise LocalContextError("local database identity changed")
        return result
    except (sqlite3.Error, OSError, ValueError, TypeError) as error:
        if isinstance(error, LocalContextError):
            raise
        raise LocalContextError(
            "local workflow context could not be authenticated"
        ) from None
    finally:
        if connection is not None:
            connection.close()


def review_read_path(
    context: LocalContext, target: str, cwd: Path, *, directory: bool = False
) -> Path:
    """Allow candidate inspection or exact installed engineering instructions only."""
    if context.role != "reviewer" or not isinstance(target, str) or not target:
        raise LocalContextError("invalid review inspection target")
    path = Path(target).expanduser()
    path = _path(path if path.is_absolute() else cwd / path)
    resolved = path.resolve()
    if path.is_relative_to(context.task_root) and resolved.is_relative_to(
        context.task_root
    ):
        if directory and resolved.is_dir():
            return resolved
        if resolved.is_file():
            return resolved
        raise LocalContextError("review inspection requires a regular file")
    host, state_root = _state_home()
    catalog = installed_skills_dir(host)
    global_file = state_root.parent / ("AGENTS.md" if host == "codex" else "CLAUDE.md")
    permitted = path == global_file
    if path.is_relative_to(catalog):
        pieces = path.relative_to(catalog).parts
        skills = {
            "global-context-management",
            "code-review",
            "align",
            "apply-security",
            "linter",
        }
        permitted = (
            bool(pieces)
            and pieces[0] in skills
            and (
                pieces[1:] == ("SKILL.md",)
                or len(pieces) == 3
                and pieces[1] == "references"
                and Path(pieces[2]).suffix == ".md"
            )
        )
    if not permitted or path != resolved:
        raise LocalContextError(
            "review inspection is outside its candidate or selected instructions"
        )
    _directories(path.parent)
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_nlink != 1
        or info.st_mode & 0o022
        or info.st_size > 1024 * 1024
    ):
        raise LocalContextError("review instruction is not a safe owned regular file")
    return path


def write_target_reason(context: LocalContext, paths: list[Path]) -> str | None:
    """Check explicit mutation targets; interpreter behavior remains a sandbox duty."""
    if not paths:
        return "Local workflow writes require explicit file targets."
    if context.role == "reviewer":
        return "Local review stages are read-only."
    for candidate in paths:
        lexical = _path(candidate)
        # Resolve the eventual target as well so a checkout symlink cannot grant
        # scope in another checkout or the private database.
        resolved = lexical.resolve()
        if context.role == "root":
            if any(
                lexical.is_relative_to(root) or resolved.is_relative_to(root)
                for root in (context.state_root, context.state_root.parent / "commit-transactions", *context.protected_roots)
            ):
                return "Local workflow state is writable only by the runner."
            continue
        if not lexical.is_relative_to(context.task_root) or not resolved.is_relative_to(
            context.task_root
        ):
            return "Local worker writes must stay in its assigned checkout."
        relative = resolved.relative_to(context.task_root).as_posix()
        if any(part.casefold() == ".git" for part in Path(relative).parts):
            return "Local workers cannot mutate Git metadata."
        if not any(
            relative == claim
            or claim.endswith("/**")
            and (relative == claim[:-3] or relative.startswith(claim[:-3] + "/"))
            for claim in context.write_paths
        ):
            return "Local worker write is outside its declared paths."
    return None
