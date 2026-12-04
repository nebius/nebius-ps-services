"""One-off, caller-observed migration; never execute the retained proof engine.

Only cutover writes legacy state, and only run.json. Native/job evidence is
authenticated to the current HQ caller and retained, not independently produced
by this module. Candidate inventories and budget mappings are explicit inputs.
"""

from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time
from typing import Any, Iterator
import uuid


MAX_ENTRIES = 4096
MAX_BYTES = 16 * 1024 * 1024
MAX_RECORD_BYTES = 128 * 1024 * 1024
MAX_CANDIDATE_BYTES = 512 * 1024 * 1024
FRESH_SECONDS = 300
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_RUN = re.compile(r"run-[a-z0-9][a-z0-9-]{0,79}\Z")
_NONCE = re.compile(r"[0-9a-f]{32}\Z")
_MANIFEST = "local-workflow/migration-manifest-v1"
_PREPARED = "local-workflow/migration-prepared-v1"
_JOURNAL = "local-workflow/migration-cutover-v1"


class MigrationError(ValueError):
    """An unsupported, changed or insufficiently observed migration boundary."""


def _require(condition: Any, message: str) -> None:
    if not condition:
        raise MigrationError(message)


def _encode(value: Any) -> bytes:
    try:
        return (
            json.dumps(
                value, sort_keys=True, ensure_ascii=True, allow_nan=False, indent=2
            )
            + "\n"
        ).encode()
    except (TypeError, ValueError) as error:
        raise MigrationError("migration data must be finite JSON") from error


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _path(value: Any) -> Path:
    _require(isinstance(value, (str, Path)), "expected an absolute path")
    path = Path(value)
    _require(
        path.is_absolute() and path == path.resolve(),
        "paths must be absolute, resolved and free of symlinks",
    )
    return path


def _read(path: Path, limit: int = MAX_BYTES) -> tuple[bytes, int]:
    _path(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            _require(
                stat.S_ISREG(before.st_mode) and before.st_nlink == 1,
                "evidence must be a regular, single-link file",
            )
            _require(before.st_size <= limit, "evidence exceeds its byte bound")
            data = stream.read(limit + 1)
            after = os.fstat(stream.fileno())
        current = path.lstat()
    except OSError as error:
        raise MigrationError(f"cannot read required evidence: {path}") from error
    _require(
        len(data) <= limit
        and (
            before.st_dev,
            before.st_ino,
            before.st_size,
            before.st_mtime_ns,
            before.st_ctime_ns,
            before.st_mode,
        )
        == (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
            after.st_mode,
        )
        == (
            current.st_dev,
            current.st_ino,
            current.st_size,
            current.st_mtime_ns,
            current.st_ctime_ns,
            current.st_mode,
        ),
        "evidence changed during observation",
    )
    return data, stat.S_IMODE(before.st_mode)


def _object(data: bytes) -> dict:
    def unique(pairs: list[tuple[str, Any]]) -> dict:
        result = {}
        for key, value in pairs:
            _require(key not in result, "duplicate JSON field")
            result[key] = value
        return result

    def nonfinite(_: str) -> None:
        raise MigrationError("nonfinite JSON")

    try:
        value = json.loads(
            data,
            object_pairs_hook=unique,
            parse_constant=nonfinite,
        )
    except (UnicodeError, ValueError) as error:
        raise MigrationError("invalid JSON evidence") from error
    _require(type(value) is dict, "evidence must be a JSON object")
    return value


def _rows(value: Any, name: str, *, nonempty: bool = False) -> list:
    _require(
        type(value) is list and len(value) <= MAX_ENTRIES and (value or not nonempty),
        f"invalid bounded {name}",
    )
    return value


def _sha(value: Any) -> str:
    _require(type(value) is str and _SHA.fullmatch(value), "invalid SHA-256")
    return value


def _mode(value: Any) -> int:
    _require(
        type(value) is int and 0 <= value <= 0o777,
        "mode must be ordinary POSIX permission bits",
    )
    return value


def _snapshot(path: Path, expected: dict) -> dict:
    data, mode = _read(path)
    _require(
        _digest(data) == _sha(expected.get("sha256"))
        and mode == _mode(expected.get("mode")),
        "expected evidence changed",
    )
    _object(data)
    return {
        "path": str(path),
        "sha256": _digest(data),
        "mode": mode,
        "bytes_b64": base64.b64encode(data).decode("ascii"),
    }


def _unpack(row: dict) -> bytes:
    try:
        data = base64.b64decode(row["bytes_b64"], validate=True)
    except (KeyError, ValueError) as error:
        raise MigrationError("invalid retained preimage") from error
    _require(_digest(data) == row["sha256"], "retained preimage changed")
    return data


def _absent(path: Path) -> None:
    _path(path)
    _require(not path.exists() and not path.is_symlink(), "expected absence changed")


def _children(root: Path) -> list[Path]:
    if not root.exists():
        return []
    _path(root)
    _require(root.is_dir(), "legacy index root is not a directory")
    result = []
    with os.scandir(root) as entries:
        for entry in entries:
            _require(len(result) < MAX_ENTRIES, "legacy project index exceeds bound")
            result.append(Path(entry.path))
    return sorted(result)


def detect(project: str | Path, agenthome: str | Path) -> dict:
    """Read immediate legacy project indexes and their one active pointer only.

    No Git/archive traversal, helper import, repair, or legacy status operation.
    Migrated indexes remain evidence; the new runner owns its own current index.
    """
    project_path = Path(project).resolve()
    home = Path(agenthome).resolve()
    active, migrated = [], []
    for owner, dirname in (("implement", "implement"), ("agentic-sdlc", "sdlc-runs")):
        for index in _children(home / dirname):
            if index.name == "bindings":
                continue
            if not index.is_dir():
                continue
            _path(index)
            if (
                not (index / "project.json").exists()
                and not (index / "project.json").is_symlink()
            ):
                continue
            context = _object(_read(index / "project.json")[0])
            if str(project_path) not in (
                context.get("project_root"),
                context.get("logical_project_root"),
            ):
                continue
            _require(
                context.get("schema") == "workflow/project-v2"
                and context.get("owner") == owner,
                "legacy project identity changed",
            )
            pointer_path = index / "active-run.json"
            if not pointer_path.exists() and not pointer_path.is_symlink():
                continue
            pointer = _object(_read(pointer_path)[0])
            run_id = pointer.get("run_id")
            _require(
                pointer.get("schema") == "workflow/active-run-v1"
                and isinstance(run_id, str)
                and _RUN.fullmatch(run_id),
                "legacy active-run identity changed",
            )
            run_dir = index / run_id
            data, _ = _read(run_dir / "run.json")
            record = _object(data)
            _require(
                record.get("schema") == "workflow/run-v4"
                and record.get("run_id") == run_id
                and record.get("owner") == owner,
                "legacy run identity changed",
            )
            row = {
                "run_dir": str(run_dir),
                "owner": owner,
                "run_sha256": _digest(data),
                "state": record.get("status"),
            }
            if record.get("status") == "migrated":
                _require(
                    record.get("fence") == "migrated"
                    and type(record.get("migration")) is dict,
                    "incomplete legacy migration fence",
                )
                receipt_path = _path(record["migration"].get("receipt"))
                if not receipt_path.exists() and not receipt_path.is_symlink():
                    active.append({**row, "state": "migration-incomplete"})
                    continue
                receipt = _object(_read(receipt_path)[0])
                _require(
                    receipt.get("schema") == "local-workflow/migration-complete-v1"
                    and receipt.get("status") == "migrated"
                    and receipt.get("old_run") == str(run_dir)
                    and receipt.get("prepared_sha256")
                    == record["migration"].get("prepared_sha256")
                    and receipt.get("run_sha256") == _digest(data),
                    "migration receipt differs from the current fence",
                )
                migrated.append(row)
            elif record.get("status") not in {"done", "cancelled"}:
                active.append(row)
    return {
        "status": "migration-required" if active else "clear",
        "runs": active,
        "migrated": migrated,
    }


def _evidence_links(value: Any, records: set[str]) -> None:
    for link in _rows(value, "evidence links", nonempty=True):
        _require(link in records, "evidence link is not a frozen current record")


def _budget_value(source: Any, values: dict[str, dict]) -> int:
    _require(
        type(source) is dict and source.get("path") in values,
        "budget source must reference a frozen current record",
    )
    pointer = source.get("pointer")
    _require(
        type(pointer) is str and pointer.startswith("/"),
        "budget source needs an explicit JSON pointer",
    )
    value: Any = values[source["path"]]
    try:
        for segment in pointer[1:].split("/"):
            _require(
                not re.search(r"~(?![01])", segment), "invalid JSON pointer escape"
            )
            key = segment.replace("~1", "/").replace("~0", "~")
            if type(value) is list:
                _require(
                    re.fullmatch(r"0|[1-9][0-9]*", key), "invalid JSON array index"
                )
                value = value[int(key)]
            else:
                _require(type(value) is dict, "budget pointer does not name a value")
                value = value[key]
    except (KeyError, IndexError) as error:
        raise MigrationError("budget source pointer is absent") from error
    if source.get("measure") == "length":
        _require(type(value) is list, "length budget source must be an array")
        return len(value)
    _require(
        source.get("measure") == "integer" and type(value) is int and value >= 0,
        "budget source must be a nonnegative integer",
    )
    return value


def _candidates(manifest: dict) -> None:
    total = 0
    count = 0
    seen = set()
    for candidate in _rows(manifest.get("incomplete_candidates"), "candidates"):
        _require(
            type(candidate) is dict
            and type(candidate.get("id")) is str
            and candidate["id"] not in seen,
            "invalid candidate identity",
        )
        seen.add(candidate["id"])
        root = _path(candidate.get("root"))
        _require(root.is_dir(), "candidate root is missing")
        paths = set()
        for item in _rows(candidate.get("files"), "candidate files", nonempty=True):
            count += 1
            _require(
                count <= MAX_ENTRIES,
                "candidate file inventory exceeds total entry bound",
            )
            name = item.get("path")
            _require(
                type(name) is str
                and name
                and all(part not in {"", ".", "..", ".git"} for part in name.split("/"))
                and not name.startswith("/")
                and "\\" not in name
                and name not in paths,
                "invalid candidate file path",
            )
            paths.add(name)
            data, mode = _read(root / name, 64 * 1024 * 1024)
            total += len(data)
            _require(
                total <= MAX_CANDIDATE_BYTES
                and type(item.get("size")) is int
                and len(data) == item["size"]
                and _digest(data) == _sha(item.get("sha256"))
                and mode == _mode(item.get("mode")),
                "candidate bytes or modes changed",
            )


def _delivered(manifest: dict, records: set[str]) -> None:
    for item in _rows(manifest.get("delivered_commits"), "delivered commits"):
        _evidence_links(item.get("evidence"), records)
        repository = _path(item.get("repository"))
        commit = item.get("commit")
        _require(
            type(commit) is str and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit),
            "delivered commit must be a full Git object ID",
        )
        try:
            result = subprocess.run(
                [
                    "git",
                    "--no-lazy-fetch",
                    "--no-replace-objects",
                    "-C",
                    str(repository),
                    "cat-file",
                    "-t",
                    commit,
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=10,
                check=False,
                env={
                    **{
                        key: value
                        for key, value in os.environ.items()
                        if not key.startswith("GIT_")
                    },
                    "GIT_OPTIONAL_LOCKS": "0",
                    "GIT_NO_REPLACE_OBJECTS": "1",
                },
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise MigrationError("cannot observe delivered Git commit") from error
        _require(
            result.returncode == 0 and result.stdout == b"commit\n",
            "delivered Git commit is missing",
        )


def _authority(run: Path, values: dict[str, dict], manifest: dict) -> tuple[dict, dict]:
    record = values[str(run / "run.json")]
    continuation = values[str(run / "continuation/current.json")]
    _require(
        record.get("schema") == "workflow/run-v4"
        and record.get("run_id") == run.name
        and record.get("status") not in {"done", "cancelled", "migrated"},
        "legacy run is not an incomplete migration source",
    )
    _require(
        str(_path(manifest.get("project_root")))
        in (record.get("project_root"), record.get("logical_project_root")),
        "manifest project does not match legacy run",
    )
    _require(
        continuation.get("schema") == "workflow/hq-continuation-v1"
        and continuation.get("run_id") == run.name
        and type(continuation.get("hq_generation")) is int
        and continuation["hq_generation"] > 0,
        "invalid legacy HQ binding",
    )
    _sha(continuation.get("hq_session_sha256"))
    _require(
        continuation.get("control")
        == {"action": "cancel", "hq_generation": continuation["hq_generation"]}
        and continuation.get("continue_requested") is False,
        "original HQ owner must first record its cancel intent",
    )
    launch = continuation.get("launch")
    _require(
        type(launch) is dict
        and continuation.get("mode") == "launching"
        and launch.get("state") == "reserved"
        and launch.get("target_session_sha256") is None
        and launch.get("target_native") is None
        and "claim" not in launch
        and isinstance(launch.get("nonce"), str)
        and _NONCE.fullmatch(launch["nonce"]),
        "migration needs the exact unbound, unclaimed launch reservation",
    )
    for folder in ("claims", "completed", "retired-launches"):
        path = run / "continuation" / folder / (launch["nonce"] + ".json")
        _require(
            str(path) in manifest["expected_absences"],
            "launch evidence absence must be explicitly frozen",
        )
    sessions = _rows(manifest.get("native_sessions"), "native sessions", nonempty=True)
    _require(len(set(sessions)) == len(sessions), "duplicate native session")
    for identity in sessions:
        _sha(identity)
    coordinator = continuation.get("coordinator_session_sha256")
    if coordinator and coordinator != continuation["hq_session_sha256"]:
        _require(
            coordinator in sessions,
            "current coordinator omitted from native observations",
        )
    return record, continuation


def _budgets(manifest: dict, values: dict[str, dict]) -> dict[str, dict]:
    result = {}
    origins = set()
    for budget in _rows(manifest.get("budgets"), "original budgets", nonempty=True):
        _require(
            type(budget.get("id")) is str
            and budget["id"]
            and budget["id"] not in result,
            "invalid budget identity",
        )
        _require(
            all(
                type(budget.get(key)) is int
                for key in ("consumed", "limit", "remaining")
            )
            and 0 <= budget["consumed"] <= budget["limit"]
            and budget["remaining"] == budget["limit"] - budget["consumed"]
            and type(budget.get("eligible")) is bool
            and (not budget["eligible"] or budget["remaining"] > 0),
            "original budget consumption or eligibility is inconsistent",
        )
        _evidence_links(budget.get("evidence"), set(values))
        _require(
            budget["consumed"] == _budget_value(budget.get("consumed_from"), values)
            and budget["limit"] == _budget_value(budget.get("limit_from"), values),
            "budget mapping differs from original consumption or limit",
        )
        origin = tuple(
            budget["consumed_from"][key] for key in ("path", "pointer", "measure")
        )
        _require(
            origin not in origins,
            "one original consumption source cannot become multiple budgets",
        )
        origins.add(origin)
        result[budget["id"]] = budget
    return result


def _validate_manifest(manifest: dict) -> tuple[Path, list[dict]]:
    _require(manifest.get("schema") == _MANIFEST, "invalid migration manifest schema")
    run = _path(manifest.get("old_run"))
    _require(_RUN.fullmatch(run.name), "invalid legacy run directory")
    snapshots = []
    paths = set()
    total = 0
    for row in _rows(
        manifest.get("expected_records"), "current records", nonempty=True
    ):
        path = _path(row.get("path"))
        _require(str(path) not in paths, "duplicate expected current record")
        paths.add(str(path))
        snapshot = _snapshot(path, row)
        total += len(_unpack(snapshot))
        _require(total <= MAX_RECORD_BYTES, "current records exceed total byte bound")
        snapshots.append(snapshot)
    mandatory = {
        str(run / "run.json"),
        str(run / "continuation/current.json"),
        str(run.parent / "project.json"),
        str(run.parent / "active-run.json"),
    }
    _require(mandatory <= paths, "manifest omits required current identity records")
    absent = _rows(
        manifest.get("expected_absences"), "expected absences", nonempty=True
    )
    _require(len(set(absent)) == len(absent), "duplicate expected absence")
    for name in absent:
        path = _path(name)
        _require(
            path.is_relative_to(run) and name not in paths,
            "expected absence must be a legacy run descendant",
        )
        _absent(path)
    values = {row["path"]: _object(_unpack(row)) for row in snapshots}
    _authority(run, values, manifest)
    pointer = values[str(run.parent / "active-run.json")]
    project = values[str(run.parent / "project.json")]
    _require(
        pointer == {"schema": "workflow/active-run-v1", "run_id": run.name}
        and project.get("schema") == "workflow/project-v2"
        and project.get("owner") == values[str(run / "run.json")].get("owner")
        and manifest["project_root"]
        in (project.get("project_root"), project.get("logical_project_root")),
        "legacy project index differs from the selected run",
    )
    _budgets(manifest, values)
    for obligation in _rows(
        manifest.get("obligations"), "outstanding obligations", nonempty=True
    ):
        _require(
            type(obligation.get("id")) is str
            and type(obligation.get("description")) is str
            and obligation["description"].strip(),
            "outstanding obligations need identity and description",
        )
        _evidence_links(obligation.get("evidence"), paths)
    _candidates(manifest)
    _delivered(manifest, paths)
    return run, snapshots


def _private(path: Path) -> None:
    _path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    status = path.stat()
    _require(
        path.is_dir()
        and status.st_uid == os.getuid()
        and stat.S_IMODE(status.st_mode) == 0o700,
        "migration state must be owned mode 0700",
    )


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _publish(
    path: Path, data: bytes, mode: int = 0o600, *, replace: bool = False
) -> None:
    temporary = path.parent / (".migration-" + uuid.uuid4().hex)
    try:
        fd = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
        )
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
        if not replace:
            _absent(path)
        # Callers hold the preparation or legacy transition lock. Rename avoids
        # an interrupted link/unlink pair leaving a hard-linked journal behind.
        os.replace(temporary, path)
        _sync_directory(path.parent)
    finally:
        if temporary.exists():
            temporary.unlink()


def prepare(manifest: dict, path: str | Path) -> dict:
    """Freeze explicit evidence privately after the existing HQ cancel owner.

    Does not infer complete candidate coverage or certify budget semantics. Those
    mappings remain caller-reviewed, hash-bound input and never grant acceptance.
    """
    manifest = _object(_encode(manifest))
    run, snapshots = _validate_manifest(manifest)
    directory = _path(path)
    _require(
        not directory.is_relative_to(run.parent) and not run.is_relative_to(directory),
        "new migration state overlaps legacy evidence",
    )
    _require(
        not directory.is_relative_to(_path(manifest["project_root"])),
        "migration state must remain outside the product folder",
    )
    for candidate in manifest["incomplete_candidates"]:
        _require(
            not directory.is_relative_to(_path(candidate["root"])),
            "migration state overlaps a retained candidate",
        )
    _private(directory)
    payload = {
        "schema": _PREPARED,
        "manifest": manifest,
        "records": snapshots,
        "prepared_at": datetime.now(timezone.utc).isoformat(),
        "acceptance_credit": False,
        "budget_reset": False,
    }
    target = directory / "prepared.json"
    data = _encode(payload)
    with _file_lock(directory / "prepare.lock"):
        _publish(target, data)
    return {
        "prepared": str(target),
        "sha256": _digest(data),
        "status": "prepared",
        "acceptance_credit": False,
    }


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    path = _path(path)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        status = os.fstat(fd)
        _require(
            stat.S_ISREG(status.st_mode) and status.st_nlink == 1,
            "unsafe legacy transition lock",
        )
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise MigrationError("legacy transition is active") from error
        yield
    finally:
        os.close(fd)


def _transition_lock(run: Path):
    return _file_lock(run.parent / "transition.lock")


def _observation_evidence(value: Any) -> dict:
    _require(type(value) is dict, "observation needs an exact external evidence file")
    path = _path(value.get("path"))
    data, mode = _read(path)
    _require(
        data and _digest(data) == _sha(value.get("sha256")),
        "observation evidence changed",
    )
    return {
        "path": str(path),
        "sha256": _digest(data),
        "mode": mode,
        "bytes_b64": base64.b64encode(data).decode("ascii"),
    }


def _quiescence(
    value: dict, prepared_sha: str, manifest: dict, continuation: dict
) -> list[dict]:
    _require(
        value.get("schema") == "local-workflow/migration-quiescence-v1"
        and value.get("prepared_sha256") == prepared_sha,
        "quiescence must bind the exact prepared evidence",
    )
    native = os.environ.get("CODEX_THREAD_ID") or os.environ.get("SKILLS_SESSION_ID")
    _require(
        native
        and _digest(native.encode()) == continuation["hq_session_sha256"]
        and value.get("observer_session_sha256") == continuation["hq_session_sha256"],
        "current host session is not the authenticated migration HQ",
    )
    try:
        observed = datetime.fromisoformat(value["observed_at"])
        _require(observed.tzinfo is not None, "observation timestamp needs a timezone")
        age = time.time() - observed.timestamp()
    except (KeyError, TypeError, ValueError) as error:
        raise MigrationError("invalid quiescence observation timestamp") from error
    _require(-5 <= age <= FRESH_SECONDS, "quiescence observation is stale")
    _require(
        value.get("scope") == "all-legacy-owned-native-sessions-jobs-and-descendants",
        "quiescence must cover all owned work, not just a CLI process",
    )
    evidence, identities = [], set()
    total = 0
    for row in _rows(
        value.get("native_observations"), "native observations", nonempty=True
    ):
        identity = _sha(row.get("session_sha256"))
        _require(
            identity not in identities
            and row.get("state") in {"completed", "terminated", "idle"},
            "native writer is not quiescent",
        )
        identities.add(identity)
        item = _observation_evidence(row.get("evidence"))
        total += len(_unpack(item))
        _require(
            total <= MAX_RECORD_BYTES, "quiescence evidence exceeds total byte bound"
        )
        evidence.append(item)
    _require(
        identities == set(manifest["native_sessions"]),
        "native observations do not match the frozen writer inventory",
    )
    jobs = value.get("job_observation")
    _require(
        type(jobs) is dict and jobs.get("state") == "quiescent",
        "owned jobs and descendants are not quiescent",
    )
    evidence.append(_observation_evidence(jobs.get("evidence")))
    _require(
        sum(len(_unpack(row)) for row in evidence) <= MAX_RECORD_BYTES,
        "quiescence evidence exceeds total byte bound",
    )
    return evidence


def _receipt(journal: dict, expected_sha: str, run: Path, manifest: dict) -> dict:
    return {
        "schema": "local-workflow/migration-complete-v1",
        "status": "migrated",
        "old_run": str(run),
        "prepared_sha256": expected_sha,
        "journal_sha256": _digest(_encode(journal)),
        "run_sha256": journal["after"]["sha256"],
        "acceptance_credit": False,
        "budget_reset": False,
        "legacy_claims_released": False,
        "retained_budget_ids": [row["id"] for row in manifest["budgets"]],
        "outstanding_obligation_ids": [row["id"] for row in manifest["obligations"]],
    }


def cutover(prepared: str | Path | dict, quiescence: dict) -> dict:
    """Fence one exact old run, retaining its reservation and all other evidence.

    The caller observes native/job quiescence with host tools immediately before
    this operation. This function checks identity, freshness and evidence bytes;
    it does not turn supplied JSON claims into independent native observations.
    """
    if isinstance(prepared, dict):
        expected_sha = _sha(prepared.get("sha256"))
        path = _path(prepared.get("prepared"))
    else:
        expected_sha = _sha(quiescence.get("prepared_sha256"))
        path = _path(prepared)
    _require(path.name == "prepared.json", "expected the prepared migration artifact")
    _private(path.parent)
    data, mode = _read(path, MAX_RECORD_BYTES * 2)
    _require(
        mode == 0o600 and _digest(data) == expected_sha, "prepared artifact changed"
    )
    payload = _object(data)
    _require(payload.get("schema") == _PREPARED, "invalid prepared artifact")
    manifest = payload["manifest"]
    run = _path(manifest["old_run"])
    rows = payload["records"]
    records = {row["path"]: row for row in rows}
    values = {name: _object(_unpack(row)) for name, row in records.items()}
    original, continuation = _authority(run, values, manifest)
    run_path = run / "run.json"
    original_row = records[str(run_path)]
    journal_path = path.parent / "cutover.json"
    receipt_path = path.parent / "complete.json"
    with _transition_lock(run):
        observations = _quiescence(quiescence, expected_sha, manifest, continuation)
        journal = None
        if journal_path.exists():
            journal_bytes, journal_mode = _read(journal_path, MAX_RECORD_BYTES * 2)
            journal = _object(journal_bytes)
            _require(
                journal.get("schema") == _JOURNAL
                and journal.get("prepared_sha256") == expected_sha
                and journal.get("before") == original_row
                and journal_mode == 0o600
                and _encode(journal) == journal_bytes
                and journal.get("acceptance_credit") is False
                and journal.get("budget_reset") is False
                and journal.get("legacy_claims_released") is False,
                "interrupted migration journal does not match the prepared source",
            )
        else:
            _absent(receipt_path)
        for row in rows:
            current, current_mode = _read(_path(row["path"]))
            allowed = [_unpack(row)]
            if row["path"] == str(run_path) and journal is not None:
                after = journal["after"]
                _require(
                    after["path"] == str(run_path) and after["mode"] == row["mode"],
                    "journal target differs from the original run",
                )
                allowed.append(_unpack(after))
            _require(
                current in allowed and current_mode == row["mode"],
                "current record drifted across migration",
            )
        for name in manifest["expected_absences"]:
            _absent(_path(name))
        _candidates(manifest)
        _delivered(manifest, set(records))
        # The bounded file checks must not silently age an observation past its
        # validity window before publishing the migration intent/fence.
        observations = _quiescence(quiescence, expected_sha, manifest, continuation)
        if journal is None:
            migrated = {
                **original,
                "status": "migrated",
                "fence": "migrated",
                "migration": {
                    "prepared_sha256": expected_sha,
                    "receipt": str(receipt_path),
                },
            }
            after_bytes = _encode(migrated)
            after = {
                "path": str(run_path),
                "sha256": _digest(after_bytes),
                "mode": original_row["mode"],
                "bytes_b64": base64.b64encode(after_bytes).decode("ascii"),
            }
            journal = {
                "schema": _JOURNAL,
                "prepared_sha256": expected_sha,
                "before": original_row,
                "after": after,
                "quiescence": quiescence,
                "observation_evidence": observations,
                "native_evidence_authority": "caller-observed",
                "acceptance_credit": False,
                "budget_reset": False,
                "legacy_claims_released": False,
            }
            _publish(journal_path, _encode(journal))
        else:
            expected_after = {
                **original,
                "status": "migrated",
                "fence": "migrated",
                "migration": {
                    "prepared_sha256": expected_sha,
                    "receipt": str(receipt_path),
                },
            }
            _require(
                _unpack(journal["after"]) == _encode(expected_after),
                "journal postimage changes more than the migration fence",
            )
        receipt = _receipt(journal, expected_sha, run, manifest)
        receipt_bytes = _encode(receipt)
        if receipt_path.exists():
            _require(
                _read(receipt_path) == (receipt_bytes, 0o600),
                "completed migration receipt changed",
            )
        # Preserve each fresh caller observation separately. Replay never edits
        # the original intent or substitutes newer evidence into its history.
        observation_bytes = _encode(
            {
                "quiescence": quiescence,
                "observation_evidence": observations,
                "native_evidence_authority": "caller-observed",
            }
        )
        observation_path = path.parent / (
            "observation-" + _digest(observation_bytes) + ".json"
        )
        if observation_path.exists():
            _require(
                _read(observation_path, MAX_RECORD_BYTES * 2)
                == (observation_bytes, 0o600),
                "saved caller observation changed",
            )
        else:
            _publish(observation_path, observation_bytes)
        after_bytes = _unpack(journal["after"])
        current, current_mode = _read(run_path)
        if current != after_bytes:
            _require(
                current == _unpack(original_row)
                and current_mode == original_row["mode"],
                "run changed before fence publication",
            )
            _publish(run_path, after_bytes, original_row["mode"], replace=True)
        _require(
            _read(run_path) == (after_bytes, original_row["mode"]),
            "migration fence postcondition differs",
        )
        if receipt_path.exists():
            _require(
                _read(receipt_path) == (receipt_bytes, 0o600),
                "completed migration receipt changed",
            )
        else:
            _publish(receipt_path, receipt_bytes)
        return {**receipt, "receipt": str(receipt_path)}


def import_metadata(receipt_path: str | Path, task_budget_map: dict[str, str]) -> dict:
    """Read frozen migration budgets without executing or accepting old work.

    The new runner must atomically bind the receipt to one successor run. This
    read-only function cannot prevent a caller from trying to import it twice.
    """
    path = _path(receipt_path)
    _require(path.name == "complete.json", "expected a completed migration receipt")
    directory = path.parent
    directory_stat = directory.stat()
    _require(
        directory_stat.st_uid == os.getuid()
        and stat.S_IMODE(directory_stat.st_mode) == 0o700,
        "migration state must be owned mode 0700",
    )
    receipt_bytes, mode = _read(path)
    receipt = _object(receipt_bytes)
    _require(
        mode == 0o600
        and receipt.get("schema") == "local-workflow/migration-complete-v1"
        and receipt.get("status") == "migrated",
        "migration is not complete",
    )
    prepared_bytes, prepared_mode = _read(
        directory / "prepared.json", MAX_RECORD_BYTES * 2
    )
    _require(
        prepared_mode == 0o600
        and _digest(prepared_bytes) == _sha(receipt.get("prepared_sha256")),
        "prepared migration evidence changed",
    )
    prepared = _object(prepared_bytes)
    _require(prepared.get("schema") == _PREPARED, "invalid prepared migration schema")
    manifest = prepared["manifest"]
    _require(manifest.get("schema") == _MANIFEST, "invalid migration manifest schema")
    run = _path(manifest["old_run"])
    _require(receipt.get("old_run") == str(run), "migration source run differs")
    rows = _rows(prepared.get("records"), "frozen records", nonempty=True)
    records = {row["path"]: row for row in rows}
    expected = {row["path"]: row for row in manifest["expected_records"]}
    _require(
        len(rows) == len(records) and set(records) == set(expected),
        "prepared current-record inventory differs",
    )
    for name, row in records.items():
        _require(
            row["sha256"] == expected[name]["sha256"]
            and row["mode"] == expected[name]["mode"],
            "prepared current-record identity differs",
        )
    needed = {str(run / "run.json"), str(run / "continuation/current.json")}
    for budget in _rows(manifest.get("budgets"), "original budgets", nonempty=True):
        needed.update(budget["evidence"])
        needed.update((budget["consumed_from"]["path"], budget["limit_from"]["path"]))
    _require(needed <= set(records), "budget sources are missing from frozen records")
    values = {name: _object(_unpack(records[name])) for name in needed}
    original, _ = _authority(run, values, manifest)
    budgets = _budgets(manifest, values)
    journal_bytes, journal_mode = _read(
        directory / "cutover.json", MAX_RECORD_BYTES * 2
    )
    journal = _object(journal_bytes)
    _require(
        journal_mode == 0o600
        and journal_bytes == _encode(journal)
        and journal.get("schema") == _JOURNAL
        and journal.get("prepared_sha256") == receipt["prepared_sha256"]
        and journal.get("before") == records[str(run / "run.json")],
        "migration journal differs from the frozen source",
    )
    expected_run = {
        **original,
        "status": "migrated",
        "fence": "migrated",
        "migration": {
            "prepared_sha256": receipt["prepared_sha256"],
            "receipt": str(path),
        },
    }
    _require(
        journal["after"]["path"] == str(run / "run.json")
        and journal["after"]["mode"] == records[str(run / "run.json")]["mode"]
        and _unpack(journal["after"]) == _encode(expected_run),
        "migration journal has a broader postimage",
    )
    _require(
        receipt_bytes
        == _encode(_receipt(journal, receipt["prepared_sha256"], run, manifest)),
        "migration receipt differs from the completed cutover",
    )
    _require(
        _read(run / "run.json")
        == (_encode(expected_run), records[str(run / "run.json")]["mode"]),
        "current migrated run fence changed",
    )
    continuation_row = records[str(run / "continuation/current.json")]
    _require(
        _read(run / "continuation/current.json")
        == (_unpack(continuation_row), continuation_row["mode"]),
        "retained launch authority changed after migration",
    )
    _require(
        type(task_budget_map) is dict and 0 < len(task_budget_map) <= MAX_ENTRIES,
        "import needs an explicit task-to-budget mapping",
    )
    assigned = set()
    attempts, evidence, limits = {}, {}, {}
    for task_id, budget_id in task_budget_map.items():
        _require(
            type(task_id) is str
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", task_id),
            "invalid imported task ID",
        )
        _require(
            type(budget_id) is str
            and budget_id in budgets
            and budget_id not in assigned,
            "unknown or duplicated original budget mapping",
        )
        budget = budgets[budget_id]
        _require(
            budget["eligible"] is True and budget["remaining"] > 0,
            "original budget is exhausted or ineligible",
        )
        assigned.add(budget_id)
        attempts[task_id] = budget["consumed"]
        limits[task_id] = budget["limit"]
        evidence[task_id] = {
            "receipt": str(path),
            "receipt_sha256": _digest(receipt_bytes),
            "prepared_sha256": receipt["prepared_sha256"],
            "budget": budget,
            "source_records": [
                {key: records[name][key] for key in ("path", "sha256", "mode")}
                for name in sorted(
                    set(budget["evidence"])
                    | {budget["consumed_from"]["path"], budget["limit_from"]["path"]}
                )
            ],
            "acceptance_credit": False,
        }
    retained = set(receipt["retained_budget_ids"]) - assigned
    _require(
        set(budgets) == assigned | retained,
        "unmapped original budgets are not explicitly retained",
    )
    return {
        "project_root": manifest["project_root"],
        "old_run": str(run),
        "receipt": str(path),
        "receipt_sha256": _digest(receipt_bytes),
        "import_attempts": attempts,
        "import_budget_evidence": evidence,
        "max_attempts": limits,
        "retained_budget_ids": sorted(retained),
        "outstanding_obligations": manifest["obligations"],
        "delivered_commits": manifest["delivered_commits"],
        "incomplete_candidates": manifest["incomplete_candidates"],
        "acceptance_credit": False,
        "budget_reset": False,
    }
