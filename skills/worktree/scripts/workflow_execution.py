#!/usr/bin/env python3
"""Private Agentic SDLC dependency-wave and Git worktree execution engine."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import heapq
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Iterator

import sys

from workflow_interop import (
    ExecutionInteropError,
    acquire as acquire_outer_lease,
    inspect_anchor as inspect_outer_anchor,
    reconcile_promotion as reconcile_outer_promotion,
    record_promotion as record_outer_promotion,
    record_resource as record_outer_resource,
    record_integration_intent as record_outer_integration_intent,
)
from workflow_security import contains_sensitive as _contains_sensitive


WORKTREE_SCRIPTS = Path(__file__).resolve().parents[2] / "worktree" / "scripts"
if str(WORKTREE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(WORKTREE_SCRIPTS))
from git_promotion import (  # noqa: E402
    GitPromotionError,
    ensure_promotion_branch,
    observe_implementation_source,
    promote_ff_only,
    verify_remote_default,
)

SDLC_START_SCRIPTS = Path(__file__).resolve().parents[2] / "worktree" / "scripts"
if str(SDLC_START_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SDLC_START_SCRIPTS))
from workflow_impact import (  # noqa: E402
    ObjectiveImpactError,
    settle_execution as settle_objective_impact_execution,
    verify_current as verify_current_objective_impact,
    verify_execution as verify_objective_impact_execution,
)

PROJECT_SPEC_SCRIPTS = (
    Path(__file__).resolve().parents[2] / "maintain-project-specs" / "scripts"
)
if str(PROJECT_SPEC_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(PROJECT_SPEC_SCRIPTS))
from project_specs_lib.contracts import (  # noqa: E402
    ProjectSpecError,
    digest as project_spec_digest,
    canonical_digest,
    inspect_pair_bytes as inspect_project_spec_pair,
)
from workflow_objectives import validate_run, check_dispatch  # noqa: E402 — verified runtime support precedes imports
from workflow_state import git_environment, WorkflowError  # noqa: E402 — verified runtime support precedes imports
from workflow_liveness import health_policy, RETIRED_FIELDS  # noqa: E402 — sibling runtime follows verified support


COORDINATOR_SCHEMA = "workflow/execution-coordinator-v3"
WAVE_SCHEMA = "workflow/execution-wave-v3"
TASK_SCHEMA = "workflow/execution-task-v4"
ASSIGNMENT_SCHEMA = "workflow/worker-assignment-v4"
RESULT_SCHEMA = "workflow/worker-result-v4"
INCOMING_HANDOFF_SCHEMA = "agentic-sdlc/incoming-handoff-v3"
TASK_FINISH_INTENT_SCHEMA = "workflow/task-finish-intent-v3"
WORKER_PHASES = (
    "preflight",
    "implementing",
    "validating",
    "reviewing",
    "reporting",
)
FEATURE_ID_RE = re.compile(r"FEAT-[0-9]{3,}")
EXECUTION_ID_RE = re.compile(r"(?:FEAT|SLICE)-[0-9]{3,}")
REQUIREMENT_ID_RE = re.compile(r"REQ-[0-9]{3,}")
WAVE_ID_RE = re.compile(r"WAVE-[0-9]{3,}")
TASK_ID_RE = re.compile(r"TASK-[0-9]{3,}")
SAFE_ID_RE = re.compile(r"[^a-z0-9._-]+")
SHA_RE = re.compile(r"[0-9a-f]{40,64}")
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
SINGLETON_DOMAIN_CLASSES = {
    "database",
    "external",
    "kubernetes",
    "migration",
    "publication",
    "terraform",
}
SENSITIVE_FILENAMES = (
    re.compile(r"(?:^|/)\.env(?:\..+)?$", re.IGNORECASE),
    re.compile(r"(?:^|/)(?:id_rsa|id_ed25519)(?:\.pub)?$", re.IGNORECASE),
    re.compile(r"(?:^|/)(?:credentials|service-account)(?:\.[^/]+)?$", re.IGNORECASE),
    re.compile(r"(?:^|/)kubeconfig(?:\.[^/]+)?$", re.IGNORECASE),
)


class ExecutionError(RuntimeError):
    """Stable private execution error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _valid_spec_gaps(value: object) -> bool:
    from workflow_worker_contract import _spec_gap_rejection
    return _spec_gap_rejection(value) is None


def _impact(action: str, callback, *args, **kwargs):
    try:
        return callback(*args, **kwargs)
    except (ObjectiveImpactError, WorkflowError) as exc:
        raise ExecutionError(exc.code, f"{action}: {exc.message}") from exc


def _verify_execution_objective_impact(
    run_dir: Path, execution_id: str, coordinator: dict[str, Any], *, strict_head: bool = True
) -> dict[str, Any]:
    return _impact(
        "objective impact execution basis is stale",
        verify_objective_impact_execution,
        run_dir,
        execution_id,
        str(coordinator.get("plan_digest") or ""),
        Path(str(coordinator["selected_project_root"])),
        strict_head=strict_head,
    )


def _assert_current_assignment(run_dir, execution_id, coordinator, assignment):
    from workflow_unresolved_recovery import frozen, require_execution_open
    if coordinator.get("status") == "deferred" or frozen(run_dir, execution_id):
        raise ExecutionError("EXECUTION_DEFERRED", "deferred worker candidates are frozen for unresolved review")
    require_execution_open(run_dir, execution_id)
    basis = _impact("assignment execution basis is stale", verify_objective_impact_execution,
                    run_dir, execution_id, coordinator["plan_digest"],
                    Path(coordinator["selected_project_root"]))
    _assert_assignment_basis(basis, assignment)


def _factory_admission(run_dir, coordinator):
    if coordinator.get("factory_epoch") is not None:
        from workflow_factory import candidate_admission
        selected = _impact("candidate canonical admission is unavailable", candidate_admission,
                           run_dir, coordinator["execution_id"])
        if selected != coordinator["factory_epoch"] or coordinator.get("factory_replan_from"):
            raise ExecutionError("REPLAN_REQUIRED", "candidate requires a fresh locked plan after shared input changes")


def _prerequisite_work(operation, *args, **kwargs):
    """Use the repair owner's one admission contract at execution boundaries."""
    scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from repair_control import RepairControlError
    import repair_prerequisite_work
    try:
        return getattr(repair_prerequisite_work, operation)(*args, **kwargs)
    except RepairControlError as error:
        raise ExecutionError(error.code, str(error)) from error


def _assert_assignment_basis(basis, assignment):
    if canonical_digest(basis) != assignment["basis_sha256"]:
        raise ExecutionError("REPLAN_REQUIRED", "assignment belongs to a superseded execution basis")


def _interop(action: str, callback, *args, **kwargs):
    try:
        return callback(*args, **kwargs)
    except ExecutionInteropError as exc:
        raise ExecutionError("WORKTREE_CONFLICT", f"{action} failed") from exc


@dataclass(frozen=True)
class WriteClaim:
    kind: str
    path: str


@dataclass(frozen=True)
class TaskPlan:
    task_id: str
    position: int
    requirements: tuple[str, ...]
    goal: str
    dependencies: tuple[str, ...]
    write_claims: tuple[WriteClaim, ...]
    conflict_domains: tuple[str, ...]
    validation: str
    done_criteria: str
    rollback: str
    diagnosis_id: str | None
    regression_oracle: str | None
    ownership_complete: bool
    feature_ids: tuple[str, ...] = ()
    name: str | None = None
    primary_component: str | None = None
    touched_components: tuple[str, ...] = ()


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _clock_utc(clock: Callable[[], datetime]) -> str:
    value = clock()
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return (
        value.astimezone(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _time_value(value: object, label: str) -> datetime:
    if not isinstance(value, str):
        raise ExecutionError("EXECUTION_STATE_INVALID", f"{label} is invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ExecutionError("EXECUTION_STATE_INVALID", f"{label} is invalid") from exc
    if parsed.tzinfo is None:
        raise ExecutionError("EXECUTION_STATE_INVALID", f"{label} is invalid")
    return parsed.astimezone(timezone.utc)


def _system_clock() -> datetime:
    return datetime.now(timezone.utc)


def worker_liveness_profile(dependencies: Iterable[str]) -> dict[str, object]:
    profile = "integration" if tuple(dependencies) else "standard"
    return {"worker_profile": profile, "health_policy": health_policy(profile)}


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_json(value: dict[str, Any]) -> str:
    return sha256_bytes(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )


def _session_hash(value: str) -> str:
    if not value.strip() or len(value) > 1024:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker session identity is invalid"
        )
    return sha256_bytes(value.encode("utf-8"))


def _validated_session_history(task_record: dict[str, Any]) -> list[str]:
    if task_record.get("schema") in {
        "agentic-sdlc/execution-task-v1",
        "agentic-sdlc/execution-task-v2",
        "agentic-sdlc/execution-task-v3",
        "workflow/execution-task-v3",
    }:
        raise ExecutionError(
            "WORKFLOW_UPGRADE_REQUIRED", "legacy execution task schema is unsupported"
        )
    history = task_record.get("worker_session_hash_history")
    current = task_record.get("worker_session_hash")
    if (
        task_record.get("schema") != TASK_SCHEMA
        or not isinstance(history, list)
        or len(history) != len(set(history))
        or any(
            not isinstance(item, str) or re.fullmatch(r"[0-9a-f]{64}", item) is None
            for item in history
        )
        or (
            current is not None
            and (not isinstance(current, str) or not history or history[-1] != current)
        )
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker session history is invalid"
        )
    return history


def _reject_sensitive_evidence(*values: str) -> None:
    if any(_contains_sensitive(value) for value in values):
        raise ExecutionError(
            "SECURITY_BLOCKER", "worker evidence or commit metadata is sensitive"
        )


def read_json(path: Path) -> dict[str, Any]:
    from workflow_state import read, WorkflowError
    try:
        return read(path)
    except (WorkflowError, OSError) as error:
        raise ExecutionError("EXECUTION_STATE_INVALID", str(error)) from error


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    from workflow_state import write, WorkflowError
    try:
        write(path, value)
    except (WorkflowError, OSError) as error:
        raise ExecutionError("EXECUTION_STATE_INVALID", str(error)) from error


@contextmanager
def _execution_transition_lock(run_dir: Path, execution_id: str) -> Iterator[None]:
    from workflow_state import lock, try_lock, WorkflowError
    try:
        with lock(run_dir.parent), try_lock(execution_dir(run_dir, execution_id)):
            from workflow_unresolved_recovery import frozen, require_execution_open
            if frozen(run_dir, execution_id):
                raise ExecutionError("EXECUTION_DEFERRED", "deferred candidate is frozen for unresolved review")
            require_execution_open(run_dir, execution_id)
            yield
    except WorkflowError as error:
        raise ExecutionError(error.code, str(error)) from error


def _claim_worker_session(
    run_dir: Path,
    execution_id: str,
    wave_id: str,
    task_id: str,
    session_hash: str,
) -> None:
    directory = execution_dir(run_dir, execution_id) / "sessions"
    from workflow_factory import active as factory_active
    if factory_active(run_dir):
        directory = run_dir / "factory/sessions"
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)
    path = directory / f"{session_hash}.json"
    claim = {
        "execution_id": execution_id,
        "wave_id": wave_id,
        "task_id": task_id,
        "worker_session_hash": session_hash,
    }
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".claim", dir=directory
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(claim, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    except FileExistsError:
        try:
            temporary.unlink()
            _fsync_directory(directory)
        except OSError as exc:
            raise ExecutionError(
                "EXECUTION_STATE_INVALID",
                "worker session claim cleanup could not be persisted",
            ) from exc
        if (
            path.is_symlink()
            or not path.is_file()
            or (path.stat().st_mode & 0o777) != 0o600
            or read_json(path) != claim
        ):
            raise ExecutionError(
                "FRESH_SESSION_REQUIRED", "worker session already owns another task"
            )
        return
    except OSError as exc:
        try:
            temporary.unlink(missing_ok=True)
            _fsync_directory(directory)
        except OSError:
            pass
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker session claim could not be published"
        ) from exc
    try:
        _fsync_directory(directory)
        temporary.unlink()
        _fsync_directory(directory)
    except OSError as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise ExecutionError(
            "EXECUTION_STATE_INVALID",
            "worker session claim publication could not be persisted",
        ) from exc


def _fsync_directory(path: Path) -> None:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    try:
        if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise OSError(f"directory sync target is not a directory: {path}")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def append_journal(path: Path, event: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(event)
    payload.setdefault("created_at", utc_now())
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, sort_keys=True) + "\n")
    path.chmod(0o600)


def _journal_has_intent(path: Path, event: str, base: str, message: str) -> bool:
    if not path.exists():
        return False
    try:
        entries = [json.loads(line) for line in path.read_text().splitlines() if line]
    except json.JSONDecodeError as exc:
        raise ExecutionError("EXECUTION_STATE_INVALID", f"corrupt {path}") from exc
    return any(
        isinstance(entry, dict)
        and entry.get("event") == event
        and entry.get("base") == base
        and entry.get("message") == message
        for entry in entries
    )


def _git_process(argv, cwd, *, data=None, on_stdout=None):
    """One byte-exact owner for Git, including hooks and message plumbing."""
    from workflow_process import Capture, ProcessCleanupError, run_owned
    from workflow_timing import observed

    def checkpoint(sample):
        if sample["elapsed_seconds"] >= 30:
            print("Owned Git operation continues; observation checkpoint.", file=sys.stderr, flush=True)

    with observed("tools") as sample:
        try:
            from workflow_process import _author_custody, _is_git_inspection, _inspection_launch
            selected, location, inspection = argv, cwd, None
            if _author_custody.get() is not None and _is_git_inspection(argv) and data is None:
                selected, location, inspection = _inspection_launch(argv, cwd)
            result = run_owned(selected, cwd=location, env=git_environment(cwd), stdin=data,
                               _inspection=inspection,
                               policy={"observation_interval_seconds": 30, "deadline": None},
                               stdout_capture=Capture() if on_stdout else Capture(4 * 1024 * 1024),
                               stderr_capture=Capture(4 * 1024 * 1024),
                               on_stdout=on_stdout,
                               on_observation=checkpoint)
        except BaseException as error:
            observation = getattr(error, "observation", None)
            if (not isinstance(error, ProcessCleanupError)
                    and isinstance(observation, dict)
                    and observation.get("local_group_quiescent") is False):
                failure = ProcessCleanupError("Git writer termination is unproven; retain ownership")
                failure.observation = observation
                failure.original_error = error
                raise failure from error
            raise
        sample["failed"] = result["exit_code"] != 0
        if not result["local_group_quiescent"]:
            error = ProcessCleanupError("Git writer termination is unproven; retain ownership")
            error.observation = result
            raise error
        if (result["stop_reason"] != "exited"
                or any(not result[name]["complete"] for name in ("stdout", "stderr"))
                or result["stderr"]["data"] is None
                or (on_stdout is None and result["stdout"]["data"] is None)):
            raise ExecutionError("GIT_OPERATION_FAILED", "Git result is incomplete; preserve this attempt")
        return subprocess.CompletedProcess(argv, result["exit_code"],
                                           b"" if on_stdout else result["stdout"]["data"],
                                           result["stderr"]["data"])


def _git_contains_sensitive(cwd: Path, args: list[str]) -> bool:
    """Require complete successful Git output before accepting its screening."""
    from workflow_security import GitSensitiveTextStream

    def load_blob(oid):
        size = _git_process(["git", "cat-file", "-s", oid], cwd)
        if size.returncode != 0 or not size.stdout.strip().isdigit():
            raise ValueError("Git screening postimage is unavailable")
        if int(size.stdout) > 1024 * 1024:
            return None
        result = _git_process(["git", "cat-file", "blob", oid], cwd)
        if result.returncode != 0 or len(result.stdout) != int(size.stdout):
            raise ValueError("Git screening postimage is incomplete")
        return result.stdout

    screen = GitSensitiveTextStream(load_blob)
    try:
        result = _git_process(["git", args[0], "--full-index", "--no-textconv", *args[1:]],
                              cwd, on_stdout=screen.feed)
        if result.returncode != 0:
            raise ExecutionError("GIT_OPERATION_FAILED", "Git content screening failed")
        return screen.finish()
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise ExecutionError("GIT_OPERATION_FAILED", "Git content screening is incomplete") from error


def _run(
    argv: list[str], cwd: Path, action: str, *, check: bool = True
) -> subprocess.CompletedProcess[str]:
    try:
        raw = _git_process(argv, cwd)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ExecutionError("GIT_OPERATION_FAILED", f"{action} failed") from exc
    result = subprocess.CompletedProcess(raw.args, raw.returncode, raw.stdout.decode(), raw.stderr.decode())
    if check and result.returncode != 0:
        error = ExecutionError("GIT_OPERATION_FAILED", f"{action} failed (Git exit {result.returncode})")
        error.diagnostics = {"exit_code": result.returncode,
                             "stdout_sha256": hashlib.sha256(raw.stdout).hexdigest(),
                             "stderr_sha256": hashlib.sha256(raw.stderr).hexdigest()}
        raise error
    return result


def git(cwd: Path, args: list[str], action: str, *, check: bool = True) -> str:
    return _run(["git", *args], cwd, action, check=check).stdout.strip()


def _seal_message_git(cwd: Path, args: list[str], data: bytes | None = None) -> bytes:
    """Preserve message bytes; diagnostics must never reflect Git/message output."""
    try:
        result = _git_process(["git", *args], cwd, data=data)
    except (OSError, subprocess.SubprocessError) as error:
        raise ExecutionError("GIT_OPERATION_FAILED", "Git seal message operation failed") from error
    if result.returncode != 0:
        raise ExecutionError("GIT_OPERATION_FAILED", "Git seal message operation failed")
    return result.stdout


def canonical_seal_message(cwd: Path, message: str) -> bytes:
    """Use Git's nonedited whitespace cleanup, retaining indentation and comments."""
    try:
        data = message.encode("utf-8")
    except (AttributeError, UnicodeError) as error:
        raise ExecutionError("EXECUTION_STATE_INVALID", "seal message is invalid") from error
    return _seal_message_git(cwd, ["stripspace"], data)


def sealed_commit_message(cwd: Path, commit: str) -> bytes:
    """Read the raw message without pretty-format separators or encoding changes."""
    if re.fullmatch(r"[0-9a-f]{40,64}", commit) is None:
        raise ExecutionError("EXECUTION_STATE_INVALID", "seal commit identity is invalid")
    raw = _seal_message_git(cwd, ["cat-file", "commit", commit])
    _headers, separator, message = raw.partition(b"\n\n")
    if not separator:
        raise ExecutionError("EXECUTION_STATE_INVALID", "seal commit message is unavailable")
    return message


def _require_seal_message(cwd: Path, commit: str, message: str) -> None:
    if sealed_commit_message(cwd, commit) != canonical_seal_message(cwd, message):
        raise ExecutionError("WORKTREE_CONFLICT", "committed seal message differs from recorded intent")


def git_root(cwd: Path) -> Path:
    value = git(cwd, ["rev-parse", "--show-toplevel"], "resolve Git root")
    return Path(value).resolve()


def git_common_dir(cwd: Path) -> Path:
    value = git(cwd, ["rev-parse", "--git-common-dir"], "resolve Git common dir")
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = cwd / candidate
    return candidate.resolve()


def branch(cwd: Path) -> str:
    return git(cwd, ["branch", "--show-current"], "read branch")


def head(cwd: Path) -> str:
    value = git(cwd, ["rev-parse", "HEAD"], "read HEAD")
    if SHA_RE.fullmatch(value) is None:
        raise ExecutionError("EXECUTION_STATE_INVALID", "Git HEAD is invalid")
    return value


def clean(cwd: Path) -> bool:
    return not git(cwd, ["status", "--porcelain=v1"], "read Git status")


def worktrees(cwd: Path) -> dict[Path, dict[str, str]]:
    output = git(cwd, ["worktree", "list", "--porcelain"], "list worktrees")
    result: dict[Path, dict[str, str]] = {}
    current: dict[str, str] = {}
    for line in [*output.splitlines(), ""]:
        if not line:
            if "worktree" in current:
                result[Path(current["worktree"]).resolve()] = dict(current)
            current = {}
            continue
        key, _, value = line.partition(" ")
        current[key] = value
    return result


def _require_id(value: str, pattern: re.Pattern[str], label: str) -> str:
    if pattern.fullmatch(value) is None:
        raise ExecutionError("EXECUTION_STATE_INVALID", f"invalid {label}: {value}")
    return value


def _reject_symlink_components(path: Path, label: str) -> None:
    candidate = path.expanduser().absolute()
    for part in reversed((candidate, *candidate.parents)):
        if part.parent == Path("/"):
            continue
        if os.path.lexists(part) and part.is_symlink():
            raise ExecutionError(
                "WORKTREE_CONFLICT", f"{label} contains a symlink: {part}"
            )


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _path_in_project_scope(path: str, project_scope: str) -> bool:
    if project_scope == ".":
        return True
    try:
        PurePosixPath(path).relative_to(PurePosixPath(project_scope))
        return True
    except ValueError:
        return False


def _is_project_spec_path(path: str, project_scope: str) -> bool:
    # Shared claims never delegate paired canonical publication to a worker.
    candidate = PurePosixPath(path)
    return len(candidate.parts) >= 2 and candidate.parts[-2:] in {
        ("docs", "requirements.md"), ("docs", "design.md"),
    }


def _owned_path(path: str, project_scope: str, run_dir: Path | None = None) -> bool:
    if _path_in_project_scope(path, project_scope):
        return True
    if run_dir is None or not validate_run(run_dir)[0].get("shared_admission"):
        return False
    from workflow_projects import get
    row = get(run_dir)
    return bool(row and row["state"] == "allocated" and any(
        _path_in_project_scope(path, claim) for claim in row["claims"]))


def _require_shared_slot(
    run_dir: Path, execution_id: str, wave_id: str, task_id: str
) -> set[tuple[str, str, str]]:
    if validate_run(run_dir)[0].get("shared_admission"):
        from workflow_projects import require_resource
        require_resource(run_dir, "workers", f"{execution_id}/{wave_id}/{task_id}")
    from workflow_task_claims import require_writer
    return require_writer(run_dir, execution_id, wave_id, task_id)


def _verify_claim_paths(
    project_root: Path, project_scope: str, tasks: Iterable[TaskPlan], run_dir: Path | None = None
) -> None:
    tasks = tuple(tasks)
    _reject_special_claims(project_root, tasks)
    if any(_is_project_spec_path(item.path, project_scope)
           for task in tasks for item in task.write_claims):
        raise ExecutionError("REPLAN_REQUIRED", "canonical project pairs require coordinator-owned publication")
    if run_dir is not None and validate_run(run_dir)[0].get("shared_admission"):
        from workflow_inputs import check_expansion
        try:
            check_expansion(run_dir, [{"kind": item.kind, "path": item.path}
                                      for task in tasks for item in task.write_claims])
        except WorkflowError as error:
            raise ExecutionError(error.code, str(error)) from error
        from workflow_projects import claim
        claim(run_dir, [item.path for task in tasks for item in task.write_claims
                        if not _path_in_project_scope(item.path, project_scope)])
    for task in tasks:
        for claim in task.write_claims:
            if not _owned_path(claim.path, project_scope, run_dir):
                raise ExecutionError(
                    "REPLAN_REQUIRED",
                    f"{task.task_id} write claim escapes initialized project scope",
                )
            try:
                _reject_symlink_components(
                    project_root / claim.path, f"{task.task_id} write claim"
                )
            except ExecutionError as exc:
                raise ExecutionError("PLAN_INVALID", str(exc)) from exc


def _reject_special_claims(project_root: Path, tasks: Iterable[TaskPlan]) -> None:
    output = git(
        project_root,
        ["ls-files", "--stage", "-z"],
        "inspect special Git entries",
    )
    gitlinks: list[PurePosixPath] = []
    symlinks: list[PurePosixPath] = []
    for entry in output.split("\x00"):
        if "\t" not in entry:
            continue
        mode = entry.split(" ", 1)[0]
        path = PurePosixPath(entry.split("\t", 1)[1])
        if mode == "160000":
            gitlinks.append(path)
        elif mode == "120000":
            symlinks.append(path)
    for task in tasks:
        for claim in task.write_claims:
            claim_path = PurePosixPath(claim.path)
            for special, code, label in (
                (gitlinks, "UNSUPPORTED_SUBMODULE_SCOPE", "gitlink"),
                (symlinks, "UNSUPPORTED_SYMLINK_SCOPE", "tracked symlink"),
            ):
                for entry in special:
                    crosses = claim_path == entry or entry in claim_path.parents
                    if claim.kind == "prefix":
                        crosses = crosses or claim_path in entry.parents
                    if crosses:
                        raise ExecutionError(
                            code,
                            f"{task.task_id} write scope crosses a {label}",
                        )


def local_branch_exists(cwd: Path, branch_name: str) -> bool:
    result = _run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch_name}"],
        cwd,
        "check local branch",
        check=False,
    )
    return result.returncode == 0


def normalized_repo_path(value: str) -> str:
    candidate = value.strip().replace("\\", "/")
    pure = PurePosixPath(candidate)
    if (
        not candidate
        or pure.is_absolute()
        or candidate == "."
        or ".." in pure.parts
        or ".git" in pure.parts
    ):
        raise ExecutionError("PLAN_INVALID", f"unsafe write claim path: {value}")
    return str(pure)


def _plan_fields(section: str, task_id: str) -> dict[str, str]:
    """Keep complete field bodies without borrowing the next field or section."""
    heading = re.search(r"(?m)^#{1,6}[ \t]+", section)
    if heading is not None:
        section = section[:heading.start()]
    matches = list(re.finditer(r"(?m)^- ([^:\r\n]+):[ \t]*", section))
    fields: dict[str, str] = {}
    for position, match in enumerate(matches):
        label = match.group(1)
        if label in fields:
            raise ExecutionError("PLAN_INVALID", f"{task_id} has duplicate {label}")
        end = matches[position + 1].start() if position + 1 < len(matches) else len(section)
        value = section[match.end():end].strip()
        if not value:
            raise ExecutionError("PLAN_INVALID", f"{task_id} has empty {label}")
        fields[label] = value
    return fields


def _field(fields: dict[str, str], label: str, task_id: str) -> str:
    value = fields.get(label)
    if value is None:
        raise ExecutionError("PLAN_INVALID", f"{task_id} is missing {label}")
    return value


def _optional_field(fields: dict[str, str], label: str) -> str | None:
    value = fields.get(label)
    if value is None or value.lower() in {"none", "n/a", "na"}:
        return None
    return value


def _split_values(value: str) -> tuple[str, ...]:
    if value.lower() in {"none", "n/a", "na"}:
        return ()
    return tuple(
        item.strip() for item in re.split(r"\s*[;,]\s*", value) if item.strip()
    )


def parse_locked_plan(text: str) -> list[TaskPlan]:
    text = text.replace("\r\n", "\n")
    task_heading = r"### (TASK-[0-9]{3,})[ \t]*"
    for heading in re.finditer(r"(?m)^#{1,6}[ \t]+TASK-[^\r\n]*", text):
        if re.fullmatch(task_heading, heading.group()) is None:
            raise ExecutionError("PLAN_INVALID", "task headings must use ### TASK-NNN")
    matches = list(re.finditer(rf"(?m)^{task_heading}$", text))
    if not matches:
        raise ExecutionError("PLAN_INVALID", "locked plan has no TASK-* records")
    tasks: list[TaskPlan] = []
    seen: set[str] = set()
    previous_number = (0, "")
    for position, match in enumerate(matches):
        task_id = match.group(1)
        number = task_id.removeprefix("TASK-")
        if re.fullmatch(r"(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2,})", number) is None:
            raise ExecutionError("PLAN_INVALID", "task IDs must use positive canonical TASK-NNN numbers")
        if task_id in seen:
            raise ExecutionError("PLAN_INVALID", f"duplicate task ID: {task_id}")
        # IDs identify history, not positions. Replanning may remove only
        # resource-free future tasks; its owner enforces that independently.
        numeric_order = (len(number), number)
        if numeric_order <= previous_number:
            raise ExecutionError(
                "PLAN_INVALID", "task IDs must be in increasing numeric order",
            )
        previous_number = numeric_order
        seen.add(task_id)
        end = (
            matches[position + 1].start() if position + 1 < len(matches) else len(text)
        )
        fields = _plan_fields(text[match.end() : end], task_id)
        dependencies = _split_values(_field(fields, "Depends on", task_id))
        requirements = _split_values(_field(fields, "Requirements", task_id))
        feature_ids = _split_values(_optional_field(fields, "Features") or "none")
        name = _optional_field(fields, "Name")
        component = _optional_field(fields, "Primary component")
        touched = _split_values(_optional_field(fields, "Touched components") or "none")
        if component == "unknown":
            component = None
        if ((name is not None and len(name) > 500)
                or any(re.fullmatch(r"COMP-[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}", ref) is None
                       for ref in ((component,) if component else ()) + touched)
                or len(touched) != len(set(touched))):
            raise ExecutionError("PLAN_INVALID", f"{task_id} has invalid reporting metadata")
        if any(FEATURE_ID_RE.fullmatch(item) is None for item in feature_ids):
            raise ExecutionError("PLAN_INVALID", f"{task_id} has malformed feature IDs")
        if any(
            REQUIREMENT_ID_RE.fullmatch(item) is None for item in requirements
        ):
            raise ExecutionError(
                "PLAN_INVALID", f"{task_id} has malformed requirement IDs"
            )
        claim_values = _split_values(_field(fields, "Write claims", task_id))
        claims: list[WriteClaim] = []
        ownership_complete = True
        for item in claim_values:
            if item.lower() == "unknown":
                ownership_complete = False
                continue
            claim_match = re.fullmatch(r"(exact|prefix):\s*(.+)", item)
            if claim_match is None:
                raise ExecutionError(
                    "PLAN_INVALID", f"{task_id} has malformed write claim"
                )
            claims.append(
                WriteClaim(
                    claim_match.group(1), normalized_repo_path(claim_match.group(2))
                )
            )
        domains = _split_values(_field(fields, "Conflict domains", task_id))
        for domain in domains:
            if domain.lower() == "unknown":
                ownership_complete = False
            elif domain.startswith("resource:"):
                from workflow_resource_scopes import validate_domains
                try:
                    validate_domains(domains)
                except WorkflowError as error:
                    raise ExecutionError("PLAN_INVALID", str(error)) from error
            elif domain.startswith("runtime:") and re.fullmatch(r"runtime:[a-z0-9][a-z0-9._:-]{0,127}", domain):
                pass
            elif re.fullmatch(r"[a-z][a-z0-9-]*:[A-Za-z0-9._/-]+", domain) is None:
                raise ExecutionError(
                    "PLAN_INVALID", f"{task_id} has malformed conflict domain"
                )
        if not claims:
            ownership_complete = False
        diagnosis_id = _optional_field(fields, "Diagnosis")
        regression_oracle = _optional_field(fields, "Regression oracle")
        if (diagnosis_id is None) != (regression_oracle is None):
            raise ExecutionError(
                "PLAN_INVALID",
                f"{task_id} must bind both Diagnosis and Regression oracle",
            )
        if (
            diagnosis_id is not None
            and re.fullmatch(r"[0-9a-f]{64}", diagnosis_id) is None
        ):
            raise ExecutionError(
                "PLAN_INVALID", f"{task_id} has malformed diagnosis ID"
            )
        tasks.append(
            TaskPlan(
                task_id=task_id,
                position=position,
                requirements=requirements,
                goal=_field(fields, "Goal", task_id),
                dependencies=dependencies,
                write_claims=tuple(claims),
                conflict_domains=domains,
                validation=_field(fields, "Validation", task_id),
                done_criteria=_field(fields, "Done criteria", task_id),
                rollback=_field(fields, "Rollback or stop conditions", task_id),
                diagnosis_id=diagnosis_id,
                regression_oracle=regression_oracle,
                ownership_complete=ownership_complete,
                feature_ids=feature_ids,
                name=name,
                primary_component=component,
                touched_components=touched,
            )
        )
    known = {task.task_id for task in tasks}
    for task in tasks:
        if task.task_id in task.dependencies:
            raise ExecutionError(
                "DEPENDENCY_CYCLE", f"{task.task_id} depends on itself"
            )
        unknown = sorted(set(task.dependencies) - known)
        if unknown:
            raise ExecutionError(
                "PLAN_INVALID",
                f"{task.task_id} has unknown dependencies: {', '.join(unknown)}",
            )
    _verify_acyclic(tasks)
    return tasks


def _topological_tasks(tasks: list[TaskPlan]) -> list[TaskPlan]:
    """Stable iterative ordering: valid deep graphs never depend on recursion."""
    by_id = {task.task_id: task for task in tasks}
    remaining = {task.task_id: len(set(task.dependencies)) for task in tasks}
    children: dict[str, list[str]] = {task_id: [] for task_id in by_id}
    for task in tasks:
        for dependency in set(task.dependencies):
            if dependency not in by_id:
                raise ExecutionError("PLAN_INVALID", "unknown task dependency")
            children[dependency].append(task.task_id)
    ready = [(task.position, task.task_id) for task in tasks if not remaining[task.task_id]]
    heapq.heapify(ready)
    ordered = []
    while ready:
        _position, task_id = heapq.heappop(ready)
        ordered.append(by_id[task_id])
        for child in children[task_id]:
            remaining[child] -= 1
            if not remaining[child]:
                heapq.heappush(ready, (by_id[child].position, child))
    if len(ordered) != len(tasks):
        raise ExecutionError("DEPENDENCY_CYCLE", "task dependency graph contains a cycle")
    return ordered


def _verify_acyclic(tasks: list[TaskPlan]) -> None:
    _topological_tasks(tasks)


def claim_overlap(left: WriteClaim, right: WriteClaim) -> bool:
    left_path = PurePosixPath(left.path)
    right_path = PurePosixPath(right.path)
    if left.kind == "exact" and right.kind == "exact":
        return left_path == right_path
    if left.kind == "prefix":
        try:
            right_path.relative_to(left_path)
            return True
        except ValueError:
            pass
    if right.kind == "prefix":
        try:
            left_path.relative_to(right_path)
            return True
        except ValueError:
            pass
    return False


def tasks_conflict(left: TaskPlan, right: TaskPlan) -> bool:
    if not left.ownership_complete or not right.ownership_complete:
        return True
    if any(claim_overlap(a, b) for a in left.write_claims for b in right.write_claims):
        return True
    left_domains = set(left.conflict_domains)
    right_domains = set(right.conflict_domains)
    if left_domains & right_domains:
        return True
    for domain in left_domains | right_domains:
        domain_class = domain.partition(":")[0]
        if domain_class in SINGLETON_DOMAIN_CLASSES:
            return True
    return False


def build_dependency_waves(tasks: list[TaskPlan], *, prefix=(), wave_limit: int = 8) -> list[list[TaskPlan]]:
    """Freeze bounded batches independently of current native worker slots."""
    if type(wave_limit) is not int or wave_limit < 1:
        raise ExecutionError("PLAN_INVALID", "wave task limit must be positive")
    waves: list[list[TaskPlan]] = [list(wave) for wave in prefix]
    wave_index = {task.task_id: index for index, wave in enumerate(waves) for task in wave}
    first_available = len(waves)
    for task in _topological_tasks(tasks):
        if task.task_id in wave_index:
            continue
        target = max(first_available, max((wave_index[item] for item in task.dependencies), default=-1) + 1)
        while target < len(waves) and (
            len(waves[target]) >= wave_limit or any(tasks_conflict(task, peer) for peer in waves[target])
        ):
            target += 1
        if target == len(waves):
            waves.append([])
        waves[target].append(task)
        wave_index[task.task_id] = target
        while first_available < len(waves) and len(waves[first_available]) >= wave_limit:
            first_available += 1
    return waves


def effective_capacity(run_dir: Path, requested: int) -> int:
    from workflow_capacity import effective, resource_capacity
    native = _impact("native capacity is unavailable", effective, run_dir, requested)
    return _impact("host resource admission is unavailable", resource_capacity, run_dir, native)


def _wave_index(waves: list[list[TaskPlan]]) -> dict[str, str]:
    return {task.task_id: f"WAVE-{index:03d}" for index, tasks in enumerate(waves, 1) for task in tasks}


def _safe_id(value: str) -> str:
    normalized = SAFE_ID_RE.sub("-", value.lower()).strip("-._")
    if not normalized:
        raise ExecutionError("EXECUTION_STATE_INVALID", "resource ID is empty")
    return normalized[:48]


def execution_dir(run_dir: Path, execution_id: str) -> Path:
    return run_dir / "execution" / _require_id(execution_id, EXECUTION_ID_RE, "execution ID")


def coordinator_path(run_dir: Path, execution_id: str) -> Path:
    return execution_dir(run_dir, execution_id) / "coordinator.json"


def wave_path(run_dir: Path, execution_id: str, wave_id: str) -> Path:
    return (
        execution_dir(run_dir, execution_id)
        / "waves"
        / f"{_require_id(wave_id, WAVE_ID_RE, 'wave ID')}.json"
    )


def task_path(run_dir: Path, execution_id: str, wave_id: str, task_id: str) -> Path:
    return (
        execution_dir(run_dir, execution_id)
        / "tasks"
        / _require_id(wave_id, WAVE_ID_RE, "wave ID")
        / f"{_require_id(task_id, TASK_ID_RE, 'task ID')}.json"
    )


def assignment_path(run_dir: Path, execution_id: str, wave_id: str, task_id: str) -> Path:
    original = (
        execution_dir(run_dir, execution_id)
        / "assignments"
        / _require_id(wave_id, WAVE_ID_RE, "wave ID")
        / f"{_require_id(task_id, TASK_ID_RE, 'task ID')}.json"
    )
    from workflow_support_revision import current_assignment_path
    return current_assignment_path(run_dir, execution_id, wave_id, task_id, original)


def result_path(run_dir: Path, execution_id: str, wave_id: str, task_id: str) -> Path:
    return (
        execution_dir(run_dir, execution_id)
        / "results"
        / _require_id(wave_id, WAVE_ID_RE, "wave ID")
        / f"{_require_id(task_id, TASK_ID_RE, 'task ID')}.json"
    )


def incoming_handoff_path(
    run_dir: Path, execution_id: str, wave_id: str, task_id: str
) -> Path:
    return (
        execution_dir(run_dir, execution_id)
        / "incoming-handoffs"
        / _require_id(wave_id, WAVE_ID_RE, "wave ID")
        / f"{_require_id(task_id, TASK_ID_RE, 'task ID')}.json"
    )


def journal_path(run_dir: Path, execution_id: str, name: str) -> Path:
    return execution_dir(run_dir, execution_id) / "journals" / f"{name}.jsonl"


def _task_json(task: TaskPlan) -> dict[str, Any]:
    value = asdict(task)
    for field in ("requirements", "dependencies", "conflict_domains", "feature_ids", "touched_components"):
        value[field] = list(value[field])
    value["write_claims"] = [asdict(item) for item in task.write_claims]
    return value


def _task_definition_digest(task: TaskPlan) -> str:
    return sha256_json(_task_json(task))


def _load_coordinator(run_dir: Path, execution_id: str) -> dict[str, Any]:
    value = read_json(coordinator_path(run_dir, execution_id))
    if value.get("schema") in {
        "agentic-sdlc/execution-coordinator-v1",
        "agentic-sdlc/execution-coordinator-v2",
        "agentic-sdlc/execution-coordinator-v3",
        "agentic-sdlc/execution-coordinator-v4",
        "agentic-sdlc/execution-coordinator-v5",
        "agentic-sdlc/execution-coordinator-v6",
        "agentic-sdlc/execution-coordinator-v7",
        "workflow/execution-coordinator-v1",
        "workflow/execution-coordinator-v2",
    }:
        raise ExecutionError(
            "WORKFLOW_UPGRADE_REQUIRED",
            "legacy execution coordinator schema is unsupported",
        )
    if value.get("schema") != COORDINATOR_SCHEMA:
        raise ExecutionError("EXECUTION_STATE_INVALID", "coordinator schema is invalid")
    run, _objective = validate_run(run_dir)
    if value.get("owner") != run["owner"]:
        raise ExecutionError("OWNERSHIP_INVALID", "execution owner differs from the accepted run")
    managed_local = value.get("promotion_source") == "managed-local"
    remote_identity_valid = (
        value.get("default_remote") == "origin"
        and isinstance(value.get("default_branch"), str)
        and bool(value["default_branch"])
        and value.get("default_ref") == f"origin/{value['default_branch']}"
        and SHA_RE.fullmatch(str(value.get("default_head") or "")) is not None
        and value.get("promotion_source") in {"existing", "auto-created"}
        and value.get("base_branch") != value.get("default_branch")
    )
    local_identity_valid = managed_local and all(
        value.get(field) is None
        for field in (
            "default_remote",
            "default_branch",
            "default_ref",
            "default_head",
        )
    )
    implementation_identity_valid = (
        value.get("owner") == "implement"
        and value.get("promotion_source") == "implementation-local"
        and value.get("delivery_mode") in {"source", "feature"}
        and bool(value.get("base_branch"))
    )
    if value.get("state_version") != 1 or not (
        remote_identity_valid or local_identity_valid or implementation_identity_valid
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "coordinator promotion identity is invalid"
        )
    return value


def _save_coordinator(run_dir: Path, execution_id: str, value: dict[str, Any]) -> None:
    value["updated_at"] = utc_now()
    write_json_atomic(coordinator_path(run_dir, execution_id), value)


def _require_steering(run_dir: Path, execution_id: str, plan: Path | None = None) -> None:
    from workflow_readiness import require
    _impact("steering readiness is pending", require, run_dir, execution_id, plan)


def prepare_specifications(run_dir: Path, project_root: Path, execution_id: str) -> dict[str, Any]:
    """Allocate the sole Implement integration checkout before spec publication."""
    from workflow_state import lock
    with lock(run_dir.parent):
        try:
            from workflow_statistics import safe_clock
            started = safe_clock()
        except Exception:
            started = None
        result = _prepare_execution(run_dir, project_root, execution_id, None, None)
        try:
            from workflow_statistics import safe_record
            safe_record(run_dir, "prepare_specifications", started=started)
        except Exception:
            pass  # Observations preserve bootstrap results and error types.
        return result


def prepare_execution(
    run_dir: Path, project_root: Path, execution_id: str, plan_path: Path, capacity: int | None,
) -> dict[str, Any]:
    from workflow_state import lock
    with lock(run_dir.parent):
        return _prepare_execution(run_dir, project_root, execution_id, plan_path, capacity)


def _prepare_execution(
    run_dir: Path,
    project_root: Path,
    execution_id: str,
    plan_path: Path | None,
    capacity: int | None,
) -> dict[str, Any]:
    from workflow_hq import require_execution_ready
    require_execution_ready(run_dir)
    from workflow_author_operations import guard_mutation
    guard_mutation(run_dir, "admission", execution_id)
    bootstrap = plan_path is None
    from workflow_capacity import policy, reserve_integration
    from workflow_preparation import require_complete as require_preparation_retired
    validation_plan_sha256 = None
    execution_id = _require_id(execution_id, EXECUTION_ID_RE, "execution ID")
    require_preparation_retired(run_dir, execution_id)
    from workflow_unresolved_recovery import frozen, require_execution_open
    if frozen(run_dir, execution_id):
        raise ExecutionError("EXECUTION_DEFERRED", "deferred execution cannot allocate another candidate")
    require_execution_open(run_dir, execution_id)
    accepted_run, objective = check_dispatch(run_dir)
    if bootstrap and accepted_run["owner"] != "implement":
        raise ExecutionError("OWNERSHIP_INVALID", "specification bootstrap belongs to Implement")
    requested_run_dir = run_dir.expanduser().absolute()
    requested_plan_path = plan_path.expanduser().absolute() if plan_path is not None else None
    _reject_symlink_components(requested_run_dir, "private run directory")
    if requested_plan_path is not None:
        _reject_symlink_components(requested_plan_path, "locked plan path")
    run_dir = requested_run_dir.resolve()
    selected_project_root = project_root.resolve()
    project_root = git_root(selected_project_root)
    try:
        project_scope = (
            selected_project_root.relative_to(project_root).as_posix() or "."
        )
    except ValueError as exc:
        raise ExecutionError(
            "WORKTREE_CONFLICT", "initialized project folder is outside its Git root"
        ) from exc
    plan_path = requested_plan_path.resolve() if requested_plan_path is not None else None
    common_dir = git_common_dir(project_root)
    if (
        _inside(run_dir, project_root)
        or _inside(project_root, run_dir)
        or _inside(run_dir, common_dir)
        or _inside(common_dir, run_dir)
    ):
        raise ExecutionError(
            "WORKTREE_CONFLICT",
            "private run directory must be outside Git worktrees and metadata",
        )
    tasks: list[TaskPlan] = []
    waves: list[list[TaskPlan]] = []
    plan_digest = None
    if not bootstrap:
        if not _inside(plan_path, run_dir / "plans"):
            raise ExecutionError(
                "PLAN_INVALID",
                "locked plan must live under the private run plans directory",
            )
        lock_path = plan_path.with_suffix(plan_path.suffix + ".lock")
        try:
            _reject_symlink_components(lock_path, "locked-plan marker")
        except ExecutionError as exc:
            raise ExecutionError("PLAN_INVALID", str(exc)) from exc
        if not lock_path.is_file():
            raise ExecutionError(
                "PLAN_INVALID", f"locked-plan marker is missing: {lock_path}"
            )
        plan_bytes = plan_path.read_bytes()
        plan_digest = sha256_bytes(plan_bytes)
        plan_text = plan_bytes.decode("utf-8")
        if (
            re.search(rf"(?m)^# {re.escape(execution_id)} Plan v[0-9]+\s*$", plan_text)
            is None
        ):
            raise ExecutionError(
                "PLAN_INVALID", "locked plan heading does not match the feature ID"
            )
        tasks = parse_locked_plan(plan_text)
        from workflow_resource_scopes import verify as verify_resource_scopes
        verify_resource_scopes(run_dir, execution_id, plan_path, tasks)
        from workflow_program import slice_basis
        program_basis = slice_basis(run_dir, selected_project_root, execution_id, tasks)
        from workflow_validation import validate_plan, plan_path as validation_path
        validation_plan = validate_plan(read_json(validation_path(plan_path)), [task.task_id for task in tasks])
        if program_basis is not None:
            from workflow_delivery_admission import validate_source_coverage
            validate_source_coverage(validation_plan, program_basis["slice"])
        validation_plan_sha256 = canonical_digest(validation_plan)
        limits = policy(run_dir, worker_limit=capacity, initialize=True)
        capacity = limits["worker_limit"]
        _verify_claim_paths(project_root, project_scope, tasks, run_dir)
        from workflow_task_acceptance import load_policy
        load_policy(run_dir, plan_path, [task.task_id for task in tasks])
        waves = build_dependency_waves(tasks, wave_limit=limits["wave_task_limit"])
        _impact(
            "objective impact verification failed",
            verify_current_objective_impact,
            run_dir,
            selected_project_root,
        )
    else:
        limits = policy(run_dir, worker_limit=capacity, initialize=True)
        capacity = limits["worker_limit"]
    _require_steering(run_dir, execution_id, plan_path)
    if accepted_run["owner"] == "implement":
        from workflow_spec_bootstrap import verify_source_specs
        verify_source_specs(project_root, project_scope, accepted_run["source_head"])
        if (not bootstrap and not coordinator_path(run_dir, execution_id).exists()):
            raise ExecutionError("SPEC_BOOTSTRAP_REQUIRED", "prepare-specs must precede Implement planning")
    if accepted_run["owner"] == "implement" and (
        head(project_root) != accepted_run["source_head"]
        or branch(project_root) != accepted_run["source_branch"]
    ):
        raise ExecutionError("SOURCE_DRIFT", "source identity changed after objective acceptance")
    anchor = _interop(
        "outer worktree inspection", inspect_outer_anchor, selected_project_root
    )
    if accepted_run["owner"] == "agentic-sdlc" and not coordinator_path(run_dir, execution_id).exists():
        if anchor.get("status") == "unmanaged":
            from workflow_delivery import prepare_source
            prepare_source(run_dir, selected_project_root, execution_id)
        from workflow_spec_bootstrap import seal_sdlc_contract
        seal_sdlc_contract(run_dir, selected_project_root, execution_id, plan_digest, anchor)
        anchor = _interop("outer worktree inspection", inspect_outer_anchor, selected_project_root)
    if anchor.get("status") == "managed":
        promotion: dict[str, object] = {
            "promotion_branch": str(anchor["branch"]),
            "promotion_initial_head": str(anchor["head"]),
            "promotion_source": "managed-local",
            "remote": None,
            "default_branch": None,
            "default_ref": None,
            "default_head": None,
        }
    elif anchor.get("status") == "unmanaged" and accepted_run["owner"] == "implement":
        promotion = observe_implementation_source(project_root)
        if (head(project_root) != accepted_run["source_head"]
                or branch(project_root) != accepted_run["source_branch"]):
            raise ExecutionError("SOURCE_DRIFT", "source identity changed after objective acceptance")
        from workflow_inputs import check_source
        dependencies_path = run_dir / "input-dependencies.json"
        try:
            check_source(project_root, project_scope,
                         read_json(dependencies_path) if dependencies_path.exists() else None,
                         base=accepted_run["source_head"], protect_project=False,
                         writes=[{"kind": claim.kind, "path": claim.path}
                                 for task in tasks for claim in task.write_claims])
        except WorkflowError as error:
            raise ExecutionError(error.code, str(error)) from error
    elif anchor.get("status") == "unmanaged":
        try:
            promotion = ensure_promotion_branch(
                project_root,
                lifecycle_id=run_dir.name,
                task_slug="sdlc",
            )
        except GitPromotionError as exc:
            code = (
                "WORKTREE_CONFLICT" if "must be clean" in str(exc) else "POLICY_BLOCK"
            )
            raise ExecutionError(code, str(exc)) from exc
    else:
        raise ExecutionError(
            "WORKTREE_CONFLICT",
            "workflow cannot use obsolete persistent-lane resources; "
            "start from the source checkout or an ordinary Worktree child",
        )
    current_branch = str(promotion["promotion_branch"])
    base_head = str(promotion["promotion_initial_head"])
    base_path = run_dir / "prepared-bases" / (execution_id + ".json")
    base_identity = {"schema": "workflow/prepared-base-v1", "base_head": base_head,
                     "source_branch": current_branch, "git_common_dir": str(common_dir)}
    if base_path.exists():
        if read_json(base_path) != base_identity:
            raise ExecutionError("SOURCE_DRIFT", "prepared source identity changed")
    state_path = coordinator_path(run_dir, execution_id)
    recovering = state_path.exists()
    if state_path.exists():
        coordinator = _load_coordinator(run_dir, execution_id)
        expected = {
            "project_root": str(project_root),
            "selected_project_root": str(selected_project_root),
            "project_scope": project_scope,
            "base_branch": current_branch,
            "base_head": base_head,
            "default_remote": promotion["remote"],
            "default_branch": promotion["default_branch"],
            "default_ref": promotion["default_ref"],
            "git_common_dir": str(common_dir),
        }
        if any(coordinator.get(key) != value for key, value in expected.items()):
            raise ExecutionError(
                "REPLAN_REQUIRED", "prepared execution identity changed"
            )
        preplan = coordinator.get("plan_digest") is None
        if bootstrap:
            if not preplan:
                raise ExecutionError("EXECUTION_STATE_INVALID", "specification bootstrap is already finalized")
            if coordinator.get("bootstrap_objective_sha256") != objective["revisions"][-1]["sha256"]:
                raise ExecutionError("REPLAN_REQUIRED", "bootstrap objective changed; retain the prior checkout")
        elif preplan:
            if coordinator.get("status") != "specs_prepared":
                raise ExecutionError("RECOVERY_REQUIRED", "finish prepare-specs before locking execution")
            if coordinator.get("bootstrap_objective_sha256") != objective["revisions"][-1]["sha256"]:
                raise ExecutionError("REPLAN_REQUIRED", "bootstrap objective changed; retain the prior checkout")
            coordinator.update(plan_path=str(plan_path), plan_digest=plan_digest,
                               capacity=capacity, wave_ids=[f"WAVE-{i:03d}" for i in range(1, len(waves) + 1)],
                               task_waves=_wave_index(waves), validation_plan_sha256=validation_plan_sha256,
                               status="specs_sealing")
            _save_coordinator(run_dir, execution_id, coordinator)
        elif coordinator.get("plan_digest") != plan_digest:
            raise ExecutionError("REPLAN_REQUIRED", "prepared execution plan changed")
        if not bootstrap and coordinator.get("status") == "specs_sealing":
            from workflow_spec_bootstrap import seal_specifications
            coordinator = seal_specifications(run_dir, execution_id, coordinator)
        if not bootstrap:
            _impact("objective impact settlement failed", settle_objective_impact_execution,
                    run_dir, execution_id, plan_digest, selected_project_root,
                    coordinator.get("bootstrap_objective_sha256") is not None)
        integration = Path(str(coordinator["integration_worktree"])).resolve()
        integration_branch = str(coordinator["integration_branch"])
        integration_worktree = integration
        if coordinator.get("status") not in {"preparing", "blocked", "prepared"}:
            registration = worktrees(project_root).get(integration)
            if (
                registration is None
                or branch(integration) != integration_branch
                or head(integration) != coordinator["integration_head"]
            ):
                raise ExecutionError(
                    "WORKTREE_CONFLICT", "integration worktree drifted"
                )
            return coordinator
    else:
        run_id = _safe_id(run_dir.name)
        feature_name = _safe_id(execution_id)
        integration_branch = (f"feature/implement-{run_id}" if promotion.get("delivery_mode") == "feature"
                              else f"codex/{accepted_run['owner']}/{run_id}/{feature_name}/integration")
        integration_worktree = (
            run_dir / "worktrees" / execution_id / "integration"
        ).resolve()
        _impact("integration budget is exhausted", reserve_integration, run_dir, project_root, execution_id, tasks)
        # Capacity denial is not admission and must not freeze a candidate base.
        if not base_path.exists():
            from workflow_state import write
            write(base_path, base_identity, exclusive=True)
        from workflow_factory import active as factory_active, bind as bind_epoch
        epoch_binding = bind_epoch(run_dir, execution_id) if factory_active(run_dir) else None
        if integration_worktree.exists():
            raise ExecutionError(
                "WORKTREE_COLLISION", "integration path already exists"
            )
        if local_branch_exists(project_root, integration_branch):
            raise ExecutionError(
                "WORKTREE_COLLISION", "integration branch already exists"
            )
        coordinator = {
            "schema": COORDINATOR_SCHEMA,
            "state_version": 1,
            "owner": accepted_run["owner"],
            "coordinator_session_sha256": accepted_run["coordinator_session_sha256"],
            "delivery_mode": promotion.get("delivery_mode", "source"),
            "execution_id": execution_id,
            "run_id": run_dir.name,
            "project_root": str(project_root),
            "git_root": str(project_root),
            "selected_project_root": str(selected_project_root),
            "project_scope": project_scope,
            "git_common_dir": str(common_dir),
            "base_branch": current_branch,
            "base_head": base_head,
            "default_remote": promotion["remote"],
            "default_branch": promotion["default_branch"],
            "default_ref": promotion["default_ref"],
            "default_head": promotion["default_head"],
            "promotion_source": promotion["promotion_source"],
            "plan_path": str(plan_path) if plan_path is not None else None,
            "plan_digest": plan_digest,
            "capacity": capacity,
            "status": "preparing",
            "integration_branch": integration_branch,
            "integration_worktree": str(integration_worktree),
            "integration_head": base_head,
            "wave_ids": [f"WAVE-{index:03d}" for index in range(1, len(waves) + 1)],
            "task_waves": _wave_index(waves),
            "policy_sha256": canonical_digest(limits),
            "validation_plan_sha256": validation_plan_sha256,
            "active_wave": None,
            "promoted_head": None,
            "cleanup_retained": [],
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        if epoch_binding is not None:
            coordinator["factory_epoch"] = epoch_binding
        if bootstrap:
            coordinator["bootstrap_objective_sha256"] = objective["revisions"][-1]["sha256"]
        else:
            _impact(
                "objective impact settlement failed",
                settle_objective_impact_execution,
                run_dir,
                execution_id,
                plan_digest,
                selected_project_root,
                True,
            )
        _save_coordinator(run_dir, execution_id, coordinator)
        append_journal(
            journal_path(run_dir, execution_id, "coordinator"),
            {
                "event": "prepare_intent",
                "branch": integration_branch,
                "base": base_head,
            },
        )
    from workflow_publication import register as register_spec_owner
    register_spec_owner(run_dir, execution_id, selected_project_root)
    _interop(
        "outer lease acquisition",
        acquire_outer_lease,
        run_dir,
        selected_project_root,
        project_scope,
        base_head,
    )
    resource_state = _interop(
        "integration resource registration",
        record_outer_integration_intent,
        run_dir,
        selected_project_root,
        path=integration_worktree,
        branch=integration_branch,
    )
    registration = worktrees(project_root).get(integration_worktree)
    branch_exists = local_branch_exists(project_root, integration_branch)
    if resource_state == "present" and (
        registration is None or not branch_exists or not integration_worktree.is_dir()
    ):
        raise ExecutionError("WORKTREE_CONFLICT", "recorded integration resource is missing; do not recreate it")
    try:
        if not branch_exists:
            if registration is not None or integration_worktree.exists():
                raise ExecutionError(
                    "WORKTREE_COLLISION", "integration path exists without its branch"
                )
            git(
                project_root,
                ["branch", integration_branch, base_head],
                "create integration branch",
            )
            branch_exists = True
        branch_head = git(
            project_root,
            ["rev-parse", f"refs/heads/{integration_branch}"],
            "read integration branch",
        )
        if branch_head != base_head and registration is None:
            raise ExecutionError(
                "WORKTREE_COLLISION", "integration branch is not at the recorded base"
            )
        if registration is None:
            if integration_worktree.exists():
                raise ExecutionError(
                    "WORKTREE_COLLISION",
                    "integration path is not a registered worktree",
                )
            integration_worktree.parent.mkdir(parents=True, exist_ok=True)
            git(
                project_root,
                [
                    "worktree",
                    "add",
                    "--lock",
                    "--reason",
                    "Agentic SDLC feature integration",
                    str(integration_worktree),
                    integration_branch,
                ],
                "create integration worktree",
            )
    except ExecutionError:
        coordinator["status"] = "blocked"
        coordinator["cleanup_retained"] = [
            {
                "kind": "integration",
                "branch": integration_branch,
                "path": str(integration_worktree),
            }
        ]
        _save_coordinator(run_dir, execution_id, coordinator)
        raise
    if (
        branch(integration_worktree) != integration_branch
        or head(integration_worktree) != coordinator["integration_head"]
        or not clean(integration_worktree)
        or git_common_dir(integration_worktree) != common_dir
    ):
        coordinator["status"] = "blocked"
        _save_coordinator(run_dir, execution_id, coordinator)
        raise ExecutionError(
            "WORKTREE_CONFLICT", "created integration identity is invalid"
        )
    _interop(
        "integration resource registration",
        record_outer_resource,
        run_dir,
        selected_project_root,
        kind="integration",
        path=integration_worktree,
        branch=integration_branch,
        state="present",
    )
    if bootstrap:
        coordinator["status"] = "specs_prepared"
        coordinator["cleanup_retained"] = []
        _save_coordinator(run_dir, execution_id, coordinator)
        append_journal(journal_path(run_dir, execution_id, "coordinator"),
                       {"event": "specs_prepared", "head": coordinator["integration_head"]})
        return coordinator
    if recovering and coordinator.get("wave_ids") != [
        f"WAVE-{index:03d}" for index in range(1, len(waves) + 1)
    ]:
        raise ExecutionError("EXECUTION_STATE_INVALID", "recorded wave IDs changed")
    for index, wave_tasks in enumerate(waves, start=1):
        wave_id = f"WAVE-{index:03d}"
        expected_wave = {
            "schema": WAVE_SCHEMA,
            "wave_id": wave_id,
            "execution_id": execution_id,
            "status": "planned",
            "task_ids": [item.task_id for item in wave_tasks],
            "ready_task_ids": [item.task_id for item in wave_tasks],
            "active_task_ids": [],
            "admitted_task_ids": [],
            "capacity": capacity,
            "base_head": None,
            "integrated_task_ids": [],
            "integration_head": None,
            "cleanup_retained": [],
        }
        wave_file = wave_path(run_dir, execution_id, wave_id)
        if wave_file.exists():
            existing_wave = read_json(wave_file)
            for key in ("schema", "wave_id", "execution_id", "task_ids", "capacity"):
                if existing_wave.get(key) != expected_wave[key]:
                    raise ExecutionError(
                        "EXECUTION_STATE_INVALID", f"recorded {wave_id} changed"
                    )
            if existing_wave.get("status") != "planned":
                raise ExecutionError(
                    "EXECUTION_STATE_INVALID",
                    f"recorded {wave_id} advanced before preparation completed",
                )
        else:
            write_json_atomic(wave_file, expected_wave)
        for task in wave_tasks:
            expected_task = {
                "schema": TASK_SCHEMA,
                "wave_id": wave_id,
                "status": "planned",
                "task": _task_json(task),
                "task_definition_digest": _task_definition_digest(task),
                "assignment_digest": None,
                "result_digest": None,
                "commit": None,
                "attempt": 0,
                "worker_session_hash": None,
                "worker_session_hash_history": [],
                "dispatched_at": None,
                "worker_started_at": None,
                "last_heartbeat_at": None,
                "dispatched_clock": None,
                "worker_started_clock": None,
                "last_heartbeat_clock": None,
                "heartbeat_sequence": 0,
                "heartbeat_phase": None,
                "finish_intent": None,
            }
            task_file = task_path(run_dir, execution_id, wave_id, task.task_id)
            if task_file.exists():
                existing_task = read_json(task_file)
                _validate_task_liveness(existing_task)
                if (
                    existing_task.get("wave_id") != wave_id
                    or existing_task.get("task") != expected_task["task"]
                    or existing_task.get("task_definition_digest")
                    != expected_task["task_definition_digest"]
                ):
                    raise ExecutionError(
                        "EXECUTION_STATE_INVALID",
                        f"recorded {task.task_id} changed",
                    )
            else:
                write_json_atomic(task_file, expected_task)
    coordinator["status"] = "prepared" if accepted_run["owner"] == "agentic-sdlc" else "tdd_sealed"
    coordinator["cleanup_retained"] = []
    _save_coordinator(run_dir, execution_id, coordinator)
    append_journal(
        journal_path(run_dir, execution_id, "coordinator"),
        {"event": "prepared", "head": base_head, "waves": coordinator["wave_ids"]},
    )
    return coordinator


def replan_future(
    run_dir: Path,
    execution_id: str,
    plan_path: Path,
    capacity: int,
) -> dict[str, Any]:
    with _execution_transition_lock(run_dir, execution_id):
        from workflow_hq import require_execution_ready
        require_execution_ready(run_dir)
        return _replan_future_locked(
            run_dir,
            execution_id,
            plan_path,
            capacity,
        )


def _replan_future_locked(
    run_dir: Path,
    execution_id: str,
    plan_path: Path,
    capacity: int,
) -> dict[str, Any]:
    from workflow_validation import require_quiescent
    require_quiescent(run_dir, execution_id)
    _require_steering(run_dir, execution_id, plan_path)
    coordinator = _load_coordinator(run_dir, execution_id)
    if coordinator.get("factory_epoch") is not None:
        from workflow_composition import require_candidate_mutable
        require_candidate_mutable(run_dir, execution_id)
    from workflow_capacity import policy
    limits = policy(run_dir, worker_limit=capacity, execution_id=execution_id)
    capacity = limits["worker_limit"]
    selected_project_root = Path(str(coordinator["selected_project_root"]))
    _impact(
        "objective impact verification failed",
        verify_current_objective_impact,
        run_dir,
        selected_project_root,
        execution_id=execution_id,
    )
    if coordinator.get("status") in {"sealed", "promoted", "done", "deferred", "design_revision_pending", "test_revision_pending", "validation_revision_pending", "source_revision_pending"}:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "sealed execution cannot replan"
        )
    requested = plan_path.expanduser().absolute()
    _reject_symlink_components(requested, "replacement locked plan")
    plan_path = requested.resolve()
    if not _inside(plan_path, run_dir.resolve() / "plans"):
        raise ExecutionError(
            "PLAN_INVALID", "replacement plan must live under run plans"
        )
    lock_path = plan_path.with_suffix(plan_path.suffix + ".lock")
    if not lock_path.is_file() or lock_path.is_symlink():
        raise ExecutionError(
            "PLAN_INVALID", "replacement locked-plan marker is missing"
        )
    if capacity < 1:
        raise ExecutionError("PLAN_INVALID", "capacity must be positive")
    raw = plan_path.read_bytes()
    digest = sha256_bytes(raw)
    text = raw.decode("utf-8")
    tasks = parse_locked_plan(text)
    from workflow_resource_scopes import verify as verify_resource_scopes
    verify_resource_scopes(
        run_dir, execution_id, plan_path, tasks,
        previous_plan=Path(coordinator["plan_path"]) if digest != coordinator.get("plan_digest") else None,
    )
    # Dropping started work is the primary refusal; a derived validation-plan
    # task-set mismatch must not mask it.
    replacement_ids = {task.task_id for task in tasks}
    for _wave_id in coordinator["wave_ids"]:
        _wave = read_json(wave_path(run_dir, execution_id, _wave_id))
        if _wave.get("status") == "planned":
            break
        if any(task_id not in replacement_ids for task_id in _wave["task_ids"]):
            raise ExecutionError("REPLAN_REQUIRED", "replacement plan removes active history")
    from workflow_validation import validate_plan, plan_path as validation_path, review_plan_revision
    replacement_validation = validate_plan(read_json(validation_path(plan_path)), [task.task_id for task in tasks])
    from workflow_completed_test_revision import review_replan as review_completed_test_replan
    review_completed_test_replan(run_dir, execution_id, coordinator, plan_path, replacement_validation)
    from workflow_program import slice_basis
    program_basis = slice_basis(run_dir, selected_project_root, execution_id, tasks)
    if program_basis is not None:
        from workflow_delivery_admission import validate_source_coverage
        validate_source_coverage(replacement_validation, program_basis["slice"])
    if digest == coordinator.get("plan_digest"):
        _impact(
            "objective impact settlement failed",
            settle_objective_impact_execution,
            run_dir,
            execution_id,
            digest,
            selected_project_root,
            False,
        )
        return coordinator
    if re.search(rf"(?m)^# {re.escape(execution_id)} Plan v[0-9]+\s*$", text) is None:
        raise ExecutionError("PLAN_INVALID", "replacement plan heading is invalid")
    from workflow_task_acceptance import load_policy, validate_replan
    replacement_policy = load_policy(run_dir, plan_path, [task.task_id for task in tasks])
    validate_replan(run_dir, execution_id, replacement_policy)
    from workflow_candidate_preservation import verify_plan as verify_candidate_preservation
    verify_candidate_preservation(run_dir, execution_id, plan_path, tasks)
    _verify_claim_paths(
        Path(str(coordinator["project_root"])), str(coordinator["project_scope"]), tasks, run_dir
    )
    retired_ids = {task for path in (execution_dir(run_dir, execution_id) / "waves").glob("*.json")
                   for row in [read_json(path)] if row.get("status") == "superseded" for task in row["task_ids"]}
    if any(set(task.dependencies) & retired_ids for task in tasks if task.task_id not in retired_ids):
        raise ExecutionError("REPLAN_REQUIRED", "new tasks cannot depend on superseded work")
    old_wave_ids = list(coordinator["wave_ids"])
    preserved = 0
    prefix = []
    by_id = {task.task_id: task for task in tasks}
    for wave_id in old_wave_ids:
        wave = read_json(wave_path(run_dir, execution_id, wave_id))
        if wave.get("status") == "planned":
            break
        if any(task_id not in by_id for task_id in wave["task_ids"]):
            raise ExecutionError("REPLAN_REQUIRED", "replacement plan removes active history")
        prefix.append([by_id[task_id] for task_id in wave["task_ids"]])
        preserved += 1
    unresolved = [read_json(wave_path(run_dir, execution_id, name)) for name in old_wave_ids[:preserved]
                  if read_json(wave_path(run_dir, execution_id, name)).get("status") == "failed"
                  and not _wave_satisfied(run_dir, execution_id, coordinator, name)]
    scheduling_prefix = prefix
    if unresolved:
        authority = _validated_wave_failure(run_dir, execution_id, unresolved[-1], active=True)
        historical_ids = {task.task_id for wave in prefix for task in wave}
        corrections = [task for task in tasks if task.task_id not in coordinator["task_waves"]
                       and task.diagnosis_id == authority["diagnosis_id"]
                       and task.regression_oracle == authority["oracle"]]
        correction_ids = {task.task_id for task in corrections}
        if any(set(task.dependencies) - historical_ids - correction_ids for task in corrections):
            raise ExecutionError("REPLAN_REQUIRED", "corrective tasks cannot depend on untouched future work")
        if corrections:
            scheduling_prefix = build_dependency_waves(
                [task for task in tasks if task.task_id in historical_ids | correction_ids],
                prefix=prefix, wave_limit=limits["wave_task_limit"],
            )
    new_waves = build_dependency_waves(tasks, wave_limit=limits["wave_task_limit"], prefix=scheduling_prefix)
    from workflow_current_revalidation import review_plan as review_current_contract_plan
    current_contract_plan = review_current_contract_plan(
        run_dir, execution_id, coordinator, plan_path, replacement_validation, replacement_policy)
    revision = _impact("validation plan revision is not admitted", review_plan_revision,
                       run_dir, execution_id, coordinator, plan_path, replacement_validation, unresolved)
    if len(new_waves) < preserved:
        raise ExecutionError(
            "REPLAN_REQUIRED", "replacement plan removes active history"
        )
    for index in range(preserved):
        old = read_json(wave_path(run_dir, execution_id, old_wave_ids[index]))
        new_ids = [task.task_id for task in new_waves[index]]
        if old.get("task_ids") != new_ids:
            raise ExecutionError(
                "REPLAN_REQUIRED", "replacement plan changes completed or active waves"
            )
        for task in new_waves[index]:
            recorded = read_json(
                task_path(
                    run_dir,
                    execution_id,
                    old_wave_ids[index],
                    task.task_id,
                )
            )
            expected_definition = _task_json(task)
            expected_digest = _task_definition_digest(task)
            if (
                recorded.get("task") != expected_definition
                or recorded.get("task_definition_digest") != expected_digest
                or sha256_json(expected_definition) != expected_digest
            ):
                raise ExecutionError(
                    "REPLAN_REQUIRED",
                    "replacement plan changes a completed or active task definition",
                )
    feature_execution = execution_dir(run_dir, execution_id)
    integration = Path(str(coordinator["integration_worktree"]))
    registered_worktrees = worktrees(integration)
    old_future_wave_ids = old_wave_ids[preserved:]
    for wave_id in old_future_wave_ids:
        wave = read_json(wave_path(run_dir, execution_id, wave_id))
        if wave.get("status") != "planned":
            raise ExecutionError(
                "REPLAN_REQUIRED", "future wave already owns resources"
            )
        assignments = feature_execution / "assignments" / wave_id
        results = feature_execution / "results" / wave_id
        worker_root = (run_dir / "worktrees" / execution_id / "waves" / wave_id).resolve()
        journal = journal_path(run_dir, execution_id, wave_id)
        task_ids = [str(item) for item in wave.get("task_ids", [])]
        branch_names = [
            f"codex/{coordinator['owner']}/{_safe_id(run_dir.name)}/{_safe_id(execution_id)}/"
            f"{_safe_id(wave_id)}/{_safe_id(task_id)}"
            for task_id in task_ids
        ]
        registered = any(
            path == worker_root or _inside(path, worker_root)
            for path in registered_worktrees
        )
        if (
            (assignments.exists() and any(assignments.iterdir()))
            or (results.exists() and any(results.iterdir()))
            or worker_root.exists()
            or worker_root.is_symlink()
            or registered
            or journal.exists()
            or any(local_branch_exists(integration, name) for name in branch_names)
        ):
            raise ExecutionError(
                "REPLAN_REQUIRED", "future wave already owns resources"
            )
    new_wave_ids = [f"WAVE-{index:03d}" for index in range(1, len(new_waves) + 1)]
    for wave_id in new_wave_ids[preserved:]:
        if wave_id in old_future_wave_ids:
            continue
        if (
            wave_path(run_dir, execution_id, wave_id).exists()
            or (feature_execution / "tasks" / wave_id).exists()
        ):
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "replacement wave collides with stale state"
            )
    old_digest = str(coordinator["plan_digest"])
    append_journal(
        journal_path(run_dir, execution_id, "coordinator"),
        {
            "event": "future_replan_intent",
            "old_digest": old_digest,
            "new_digest": digest,
        },
    )
    stage_root = Path(
        tempfile.mkdtemp(prefix=".future-replan-stage.", dir=str(feature_execution))
    )
    backup_root = Path(
        tempfile.mkdtemp(prefix=".future-replan-backup.", dir=str(feature_execution))
    )
    for index, wave_tasks in enumerate(new_waves[preserved:], start=preserved + 1):
        wave_id = f"WAVE-{index:03d}"
        write_json_atomic(
            stage_root / "waves" / f"{wave_id}.json",
            {
                "schema": WAVE_SCHEMA,
                "wave_id": wave_id,
                "execution_id": execution_id,
                "status": "planned",
                "task_ids": [task.task_id for task in wave_tasks],
                "ready_task_ids": [task.task_id for task in wave_tasks],
                "active_task_ids": [],
                "admitted_task_ids": [],
                "capacity": capacity,
                "base_head": None,
                "integrated_task_ids": [],
                "integration_head": None,
                "cleanup_retained": [],
            },
        )
        for task in wave_tasks:
            write_json_atomic(
                stage_root / "tasks" / wave_id / f"{task.task_id}.json",
                {
                    "schema": TASK_SCHEMA,
                    "wave_id": wave_id,
                    "status": "planned",
                    "task": _task_json(task),
                    "task_definition_digest": _task_definition_digest(task),
                    "assignment_digest": None,
                    "result_digest": None,
                    "commit": None,
                    "attempt": 0,
                    "worker_session_hash": None,
                    "worker_session_hash_history": [],
                    "dispatched_at": None,
                    "worker_started_at": None,
                    "last_heartbeat_at": None,
                    "dispatched_clock": None,
                    "worker_started_clock": None,
                    "last_heartbeat_clock": None,
                    "heartbeat_sequence": 0,
                    "heartbeat_phase": None,
                    "finish_intent": None,
                },
            )
    replaced: list[tuple[Path, Path]] = []
    installed: list[Path] = []
    affected_wave_ids = sorted(set(old_future_wave_ids) | set(new_wave_ids[preserved:]))
    try:
        for wave_id in affected_wave_ids:
            for live in (
                feature_execution / "waves" / f"{wave_id}.json",
                feature_execution / "tasks" / wave_id,
            ):
                if live.exists() or live.is_symlink():
                    relative = live.relative_to(feature_execution)
                    backup = backup_root / relative
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(live, backup)
                    replaced.append((live, backup))
        for wave_id in new_wave_ids[preserved:]:
            for staged, live in (
                (
                    stage_root / "waves" / f"{wave_id}.json",
                    feature_execution / "waves" / f"{wave_id}.json",
                ),
                (
                    stage_root / "tasks" / wave_id,
                    feature_execution / "tasks" / wave_id,
                ),
            ):
                live.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staged, live)
                installed.append(live)
        updated = dict(coordinator)
        updated["plan_path"] = str(plan_path)
        updated["plan_digest"] = digest
        updated["validation_plan_sha256"] = canonical_digest(replacement_validation)
        if current_contract_plan is not None:
            updated["current_contract_plan"] = current_contract_plan
        if revision is not None:
            updated["validation_revisions"] = [*coordinator.get("validation_revisions", []), revision]
        if updated.get("factory_replan_from"):
            if digest == updated["factory_replan_from"]:
                raise ExecutionError("REPLAN_REQUIRED", "canonical input changes require a new locked plan")
            updated.pop("factory_replan_from")
        updated["capacity"] = capacity
        updated["wave_ids"] = new_wave_ids
        updated["task_waves"] = _wave_index(new_waves)
        _impact(
            "objective impact settlement failed",
            settle_objective_impact_execution,
            run_dir,
            execution_id,
            digest,
            selected_project_root,
            True,
        )
        _save_coordinator(run_dir, execution_id, updated)
        coordinator = updated
    except Exception:
        for live in reversed(installed):
            if live.is_dir() and not live.is_symlink():
                shutil.rmtree(live)
            elif live.exists() or live.is_symlink():
                live.unlink()
        for live, backup in reversed(replaced):
            live.parent.mkdir(parents=True, exist_ok=True)
            os.replace(backup, live)
        raise
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)
        shutil.rmtree(backup_root, ignore_errors=True)
    append_journal(
        journal_path(run_dir, execution_id, "coordinator"),
        {"event": "future_replanned", "old_digest": old_digest, "new_digest": digest},
    )
    return coordinator


def seal_tdd_base(run_dir: Path, execution_id: str, message: str) -> dict[str, Any]:
    _reject_sensitive_evidence(message)
    coordinator = _load_coordinator(run_dir, execution_id)
    if coordinator["status"] not in {"prepared", "tdd_sealed"}:
        raise ExecutionError("EXECUTION_STATE_INVALID", "TDD base cannot be sealed now")
    integration = Path(coordinator["integration_worktree"])
    if coordinator["status"] == "tdd_sealed":
        if head(integration) != coordinator["integration_head"] or not clean(
            integration
        ):
            raise ExecutionError("WORKTREE_CONFLICT", "sealed TDD base drifted")
        return coordinator
    recorded_head = coordinator["integration_head"]
    current_head = head(integration)
    coordinator_journal = journal_path(run_dir, execution_id, "coordinator")
    if current_head != recorded_head:
        parents = git(
            integration,
            ["rev-list", "--parents", "-n", "1", current_head],
            "inspect interrupted TDD seal",
        ).split()
        if (
            not clean(integration)
            or len(parents) != 2
            or parents[1] != recorded_head
            or not _journal_has_intent(
                coordinator_journal, "tdd_seal_intent", recorded_head, message
            )
        ):
            raise ExecutionError(
                "WORKTREE_CONFLICT", "integration HEAD drifted before TDD seal"
            )
        _require_seal_message(integration, current_head, message)
        _verify_integration_commit(
            integration,
            recorded_head,
            current_head,
            str(coordinator["project_scope"]), run_dir,
        )
    elif not clean(integration):
        append_journal(
            coordinator_journal,
            {"event": "tdd_seal_intent", "base": recorded_head, "message": message},
        )
        git(integration, ["add", "-A"], "stage TDD base")
        try:
            _verify_staged_integration(integration, str(coordinator["project_scope"]), run_dir)
            git(integration, ["commit", "--cleanup=whitespace", "-m", message], "commit TDD base")
        except ExecutionError:
            git(integration, ["restore", "--staged", ":/"], "unstage TDD base")
            raise
        _require_seal_message(integration, head(integration), message)
    coordinator["integration_head"] = head(integration)
    coordinator["status"] = "tdd_sealed"
    _save_coordinator(run_dir, execution_id, coordinator)
    append_journal(
        journal_path(run_dir, execution_id, "coordinator"),
        {"event": "tdd_sealed", "head": coordinator["integration_head"]},
    )
    return coordinator


def _task_plan_from_state(value: dict[str, Any]) -> TaskPlan:
    _validate_task_liveness(value)
    raw = value.get("task")
    if not isinstance(raw, dict):
        raise ExecutionError("EXECUTION_STATE_INVALID", "task record is invalid")
    return TaskPlan(
        task_id=str(raw["task_id"]),
        position=int(raw["position"]),
        requirements=tuple(raw.get("requirements", [])),
        goal=str(raw["goal"]),
        dependencies=tuple(raw.get("dependencies", [])),
        write_claims=tuple(WriteClaim(**item) for item in raw.get("write_claims", [])),
        conflict_domains=tuple(raw.get("conflict_domains", [])),
        validation=str(raw["validation"]),
        done_criteria=str(raw["done_criteria"]),
        rollback=str(raw["rollback"]),
        diagnosis_id=(
            str(raw["diagnosis_id"]) if raw.get("diagnosis_id") is not None else None
        ),
        regression_oracle=(
            str(raw["regression_oracle"])
            if raw.get("regression_oracle") is not None
            else None
        ),
        ownership_complete=bool(raw["ownership_complete"]),
        feature_ids=tuple(raw.get("feature_ids", [])),
        name=raw.get("name"),
        primary_component=raw.get("primary_component"),
        touched_components=tuple(raw.get("touched_components", [])),
    )


def _read_incoming_handoff(path: Path) -> dict[str, Any]:
    if (
        path.is_symlink()
        or not path.is_file()
        or (path.stat().st_mode & 0o777) != 0o600
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "incoming handoff path or mode is invalid"
        )
    value = read_json(path)
    required = {
        "schema",
        "execution_id",
        "wave_id",
        "task_id",
        "assignment_base_head",
        "dependencies",
        "predecessors",
        "dependency_index",
        "created_at",
        "handoff_digest",
    }
    unsigned = dict(value)
    recorded = unsigned.pop("handoff_digest", None)
    if (
        set(value) != required
        or value.get("schema") != INCOMING_HANDOFF_SCHEMA
        or not isinstance(value.get("dependencies"), list)
        or not isinstance(value.get("predecessors"), list)
        or not isinstance(recorded, str)
        or recorded != sha256_json(unsigned)
    ):
        raise ExecutionError("EXECUTION_STATE_INVALID", "incoming handoff is invalid")
    return value


def _validate_assignment_record(assignment: dict[str, Any]) -> None:
    if assignment.get("schema") in {
        "agentic-sdlc/worker-assignment-v1",
        "agentic-sdlc/worker-assignment-v2",
        "agentic-sdlc/worker-assignment-v3",
        "agentic-sdlc/worker-assignment-v4",
    }:
        raise ExecutionError(
            "WORKFLOW_UPGRADE_REQUIRED",
            "legacy worker assignment schema is unsupported",
        )
    unsigned = dict(assignment)
    recorded = unsigned.pop("assignment_digest", None)
    if (
        bool(RETIRED_FIELDS.intersection(assignment))
        or assignment.get("schema") != ASSIGNMENT_SCHEMA
        or not isinstance(recorded, str)
        or recorded != sha256_json(unsigned)
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker assignment digest is invalid"
        )
    fingerprint = str(assignment.get("basis_sha256", ""))
    if re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None:
        raise ExecutionError("BASIS_INVALID", "assignment basis identity is invalid")
    basis = read_json(Path(assignment["run_dir"]) / "bases" / assignment["execution_id"] / (fingerprint + ".json"))
    if (canonical_digest(basis) != fingerprint or assignment.get("owner") != basis["owner"]
            or basis["plan_digest"] != assignment["plan_digest"]):
        raise ExecutionError("BASIS_INVALID", "immutable assignment provenance changed")
    from workflow_uat import normalize as normalize_uat
    if (normalize_uat(basis.get("uat_policy")) != basis.get("uat_policy")
            or canonical_digest(basis["uat_policy"]) != basis.get("uat_policy_sha256")
            or assignment.get("uat_policy") != basis["uat_policy"]
            or assignment.get("uat_policy_sha256") != basis["uat_policy_sha256"]):
        raise ExecutionError("BASIS_INVALID", "assignment UAT policy differs from its frozen basis")
    from workflow_task_acceptance import assignment_policy
    assignment_policy(assignment)
    from workflow_candidate_preservation import assignment_binding
    assignment_binding(assignment)
    from workflow_runtime import assignment_helper
    helper = assignment_helper(assignment)
    bound_run_dir = Path(str(assignment.get("run_dir") or ""))
    dependencies = assignment.get("dependencies")
    features = assignment.get("feature_ids")
    if (not isinstance(features, list) or not features
            or any(not isinstance(value, str) or FEATURE_ID_RE.fullmatch(value) is None for value in features)):
        raise ExecutionError("BASIS_INVALID", "assignment feature mappings are missing")
    frozen = read_json(task_path(bound_run_dir, assignment["execution_id"], assignment["wave_id"], assignment["task_id"]))
    expected_features = frozen.get("task", {}).get("feature_ids")
    if not expected_features and FEATURE_ID_RE.fullmatch(assignment["execution_id"]):
        expected_features = [assignment["execution_id"]]
    if features != expected_features:
        raise ExecutionError("BASIS_INVALID", "assignment feature mappings differ from its frozen task")
    if not isinstance(dependencies, list) or any(
        not isinstance(item, str) for item in dependencies
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker assignment dependencies are invalid"
        )
    expected_profile = worker_liveness_profile(dependencies)
    expected_liveness = {**expected_profile, "worker_phases": list(WORKER_PHASES)}
    project_spec_receipt = assignment.get("project_spec_receipt")
    if (
        not helper.is_absolute()
        or helper.is_symlink()
        or not helper.is_file()
        or not bound_run_dir.is_absolute()
        or bound_run_dir.is_symlink()
        or SHA256_RE.fullmatch(str(assignment.get("root_intent_sha256") or ""))
        is None
        or not isinstance(project_spec_receipt, dict)
        or set(project_spec_receipt)
        != {"schema", "requirements_sha256", "design_sha256"}
        or project_spec_receipt.get("schema")
        != "maintain-project-specs.worker-receipt.v1"
        or any(
            project_spec_receipt.get(field) != "absent"
            and SHA256_RE.fullmatch(str(project_spec_receipt.get(field) or "")) is None
            for field in ("requirements_sha256", "design_sha256")
        )
        or any(assignment.get(key) != value for key, value in expected_liveness.items())
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker assignment liveness is invalid"
        )


def _validate_result_record(result: dict[str, Any], assignment: dict[str, Any]) -> None:
    unsigned = dict(result)
    recorded = unsigned.pop("result_digest", None)
    if (
        result.get("schema") != RESULT_SCHEMA
        or not isinstance(recorded, str)
        or recorded != sha256_json(unsigned)
        or result.get("spec_gaps") != []
        or result.get("basis_sha256") != assignment.get("basis_sha256")
        or result.get("owner") != assignment.get("owner")
        or not _valid_spec_gaps(result.get("spec_gaps"))
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker result digest is invalid"
        )
    from workflow_worker_results import read_receipt
    _, received = _impact("worker result receipt is invalid", read_receipt, assignment, {
        "attempt": result.get("attempt"), "worker_session_hash": result.get("worker_session_hash"),
    })
    payload = received["worker_result"]
    if (received["receipt_sha256"] != result.get("worker_result_receipt_sha256")
            or payload["status"] not in {"implemented", "verified_no_change"}
            or result.get("status") != payload["status"]
            or any(result.get(key) != payload[key] for key in (
                "task_id", "assignment_digest", "summary", "decisions", "open_risks",
                "spec_gaps", "validation", "review",
            ))):
        raise ExecutionError("RESULT_INVALID", "committed result differs from its native receipt")
    if (SHA_RE.fullmatch(str(result.get("head"))) is None or SHA_RE.fullmatch(str(result.get("tree"))) is None
            or (result["status"] == "implemented" and (result.get("commit") != result["head"] or not result.get("changed_paths")))
            or (result["status"] == "verified_no_change" and (result.get("commit") is not None or result.get("changed_paths") != [] or result["head"] != assignment["base_head"]))):
        raise ExecutionError("RESULT_INVALID", "tagged result Git proof is invalid")
    from workflow_task_acceptance import repository as acceptance_repository
    repository = acceptance_repository(Path(assignment["run_dir"]))
    if git_common_dir(repository) != Path(assignment["git_common_dir"]):
        raise ExecutionError("RESULT_INVALID", "verified result repository identity changed")
    if git(repository, ["rev-parse", result["head"] + "^{tree}"], "verify result tree") != result["tree"]:
        raise ExecutionError("RESULT_INVALID", "verified result tree differs from Git")
    from workflow_task_acceptance import verify_task
    if result.get("task_acceptance_receipt_sha256") != verify_task(assignment, result["attempt"], result["tree"]):
        raise ExecutionError("RESULT_INVALID", "SDLC task acceptance proof changed")
    if result["status"] == "verified_no_change":
        from workflow_validation import verify_recorded_task
        _impact("no-change acceptance proof is invalid", verify_recorded_task, assignment, result)
    expected_oracle = assignment.get("regression_oracle")
    evidence = result.get("regression_oracle_evidence")
    if expected_oracle:
        if not isinstance(evidence, dict):
            raise ExecutionError(
                "INTEGRATION_VALIDATION_FAILED",
                "corrective result is missing regression-oracle evidence",
            )
        evidence_unsigned = dict(evidence)
        evidence_digest = evidence_unsigned.pop("evidence_digest", None)
        if (
            evidence.get("schema") != "agentic-sdlc/regression-oracle-evidence-v1"
            or evidence.get("diagnosis_id") != assignment.get("diagnosis_id")
            or evidence.get("oracle") != expected_oracle
            or evidence.get("outcome") != "passed"
            or evidence.get("commit") != result.get("head")
            or not isinstance(evidence.get("evidence_reference"), str)
            or not evidence["evidence_reference"].strip()
            or evidence_digest != sha256_json(evidence_unsigned)
        ):
            raise ExecutionError(
                "INTEGRATION_VALIDATION_FAILED",
                "corrective regression-oracle evidence is invalid",
            )
    elif evidence is not None:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID",
            "non-corrective result must not carry regression-oracle evidence",
        )


def _validate_regression_oracle_claim(
    assignment: dict[str, Any],
    supplied: dict[str, Any] | None,
) -> tuple[str, str, str] | None:
    expected_oracle = assignment.get("regression_oracle")
    if not expected_oracle:
        if supplied is not None:
            raise ExecutionError(
                "EXECUTION_STATE_INVALID",
                "non-corrective task supplied regression-oracle evidence",
            )
        return None
    if not isinstance(supplied, dict):
        raise ExecutionError(
            "INTEGRATION_VALIDATION_FAILED",
            "corrective task requires structured regression-oracle evidence",
        )
    oracle = supplied.get("oracle")
    outcome = supplied.get("outcome")
    evidence_reference = supplied.get("evidence_reference")
    if (
        oracle != expected_oracle
        or outcome != "passed"
        or not isinstance(evidence_reference, str)
        or not evidence_reference.strip()
    ):
        raise ExecutionError(
            "INTEGRATION_VALIDATION_FAILED",
            "corrective task did not prove the exact original regression oracle passed",
        )
    _reject_sensitive_evidence(oracle, outcome, evidence_reference)
    return oracle, outcome, evidence_reference.strip()


def _build_regression_oracle_evidence(
    assignment: dict[str, Any],
    supplied: dict[str, Any] | None,
    commit: str,
) -> dict[str, Any] | None:
    claim = _validate_regression_oracle_claim(assignment, supplied)
    if claim is None:
        return None
    oracle, outcome, evidence_reference = claim
    evidence = {
        "schema": "agentic-sdlc/regression-oracle-evidence-v1",
        "diagnosis_id": assignment["diagnosis_id"],
        "oracle": oracle,
        "outcome": outcome,
        "evidence_reference": evidence_reference,
        "commit": commit,
    }
    evidence["evidence_digest"] = sha256_json(evidence)
    return evidence


def _find_task_wave(
    run_dir: Path, execution_id: str, coordinator: dict[str, Any], task_id: str
) -> str | None:
    return _task_wave_index(run_dir, execution_id, coordinator).get(task_id)


def _task_wave_index(run_dir: Path, execution_id: str, coordinator: dict[str, Any]) -> dict[str, str]:
    index = coordinator.get("task_waves")
    allowed_waves = set(coordinator["wave_ids"])
    if not isinstance(index, dict) or any(
        not isinstance(key, str) or TASK_ID_RE.fullmatch(key) is None or value not in allowed_waves
        for key, value in index.items()
    ):
        raise ExecutionError("EXECUTION_STATE_INVALID", "task-to-wave index is invalid")
    return index


def _build_incoming_handoff(
    run_dir: Path,
    execution_id: str,
    coordinator: dict[str, Any],
    wave_id: str,
    task: TaskPlan,
    base_head: str,
    created_at: str,
    *, persist_index: bool = False,
) -> dict[str, Any]:
    from workflow_task_acceptance import require_dependencies
    require_dependencies(run_dir, execution_id, coordinator, task, base_head)
    predecessors: list[dict[str, Any]] = []
    predecessor_ids = list(dict.fromkeys(task.dependencies))
    task_waves = _task_wave_index(run_dir, execution_id, coordinator) if predecessor_ids else {}
    for dependency in predecessor_ids:
        dependency_wave = task_waves.get(dependency)
        if dependency_wave is None:
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "dependency task state is missing"
            )
        dependency_task = read_json(
            task_path(run_dir, execution_id, dependency_wave, dependency)
        )
        dependency_assignment = read_json(
            assignment_path(run_dir, execution_id, dependency_wave, dependency)
        )
        dependency_result = read_json(
            result_path(run_dir, execution_id, dependency_wave, dependency)
        )
        _validate_assignment_record(dependency_assignment)
        _validate_result_record(dependency_result, dependency_assignment)
        unsigned_assignment = dict(dependency_assignment)
        assignment_digest = unsigned_assignment.pop("assignment_digest", None)
        unsigned_result = dict(dependency_result)
        result_digest = unsigned_result.pop("result_digest", None)
        if (
            dependency_task.get("status") not in {"finished", "merged"}
            or dependency_assignment.get("schema") != ASSIGNMENT_SCHEMA
            or assignment_digest != sha256_json(unsigned_assignment)
            or dependency_result.get("schema") != RESULT_SCHEMA
            or result_digest != sha256_json(unsigned_result)
            or dependency_task.get("result_digest") != result_digest
            or dependency_result.get("assignment_digest") != assignment_digest
        ):
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "dependency result is not accepted"
            )
        predecessors.append(
            {
                "task_id": dependency,
                "wave_id": dependency_wave,
                "assignment_digest": dependency_assignment.get("assignment_digest"),
                "result_digest": dependency_result.get("result_digest"),
                "status": dependency_result["status"],
                "head": dependency_result["head"], "tree": dependency_result["tree"],
                "commit": dependency_result.get("commit"),
                "acceptance_receipt_sha256": dependency_result.get("acceptance_receipt_sha256"),
                "result_path": str(result_path(run_dir, execution_id, dependency_wave, dependency).relative_to(run_dir)),
                "summary": str(dependency_result.get("summary", ""))[:512],
            }
        )
        dependency_wave_record = read_json(wave_path(run_dir, execution_id, dependency_wave))
        if dependency_wave_record.get("combined_failure") is not None:
            predecessors[-1]["combined_failure"] = dependency_wave_record["combined_failure"]
    index = {"schema": "workflow/dependency-index-v1", "execution_id": execution_id,
             "wave_id": wave_id, "task_id": task.task_id, "predecessors": predecessors}
    index_path = execution_dir(run_dir, execution_id) / "dependency-indexes" / wave_id / (task.task_id + ".json")
    if persist_index and not index_path.exists():
        from workflow_state import write
        write(index_path, index, exclusive=True)
    if not index_path.exists() or read_json(index_path) != index:
        raise ExecutionError("EXECUTION_STATE_INVALID", "dependency evidence index changed or is missing")
    value: dict[str, Any] = {
        "schema": INCOMING_HANDOFF_SCHEMA,
        "execution_id": execution_id,
        "wave_id": wave_id,
        "task_id": task.task_id,
        "assignment_base_head": base_head,
        "dependencies": list(task.dependencies),
        "predecessors": predecessors[:16],
        "dependency_index": {"path": str(index_path.relative_to(run_dir)), "sha256": sha256_json(index), "count": len(predecessors)},
        "created_at": created_at,
    }
    value["handoff_digest"] = sha256_json(value)
    if len(json.dumps(value).encode()) > 64 * 1024:
        raise ExecutionError("PLAN_INVALID", "task dependency handoff exceeds 64 KiB; split its fan-in")
    return value


def _validate_assignment_handoff(
    run_dir: Path,
    execution_id: str,
    coordinator: dict[str, Any],
    assignment: dict[str, Any],
    task: TaskPlan,
) -> dict[str, Any]:
    path = Path(str(assignment.get("incoming_handoff_path") or ""))
    _validate_assignment_record(assignment)
    expected_path = incoming_handoff_path(
        run_dir, execution_id, str(assignment["wave_id"]), task.task_id
    ).resolve()
    if path.parent.parent == execution_dir(run_dir, execution_id) / "baseline-revisions":
        from workflow_baseline_revision import handoff_path
        expected_path = handoff_path(run_dir, assignment).resolve()
    if not path.is_absolute() or path.resolve() != expected_path:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "incoming handoff path is invalid"
        )
    handoff = _read_incoming_handoff(path)
    expected = _build_incoming_handoff(
        run_dir,
        execution_id,
        coordinator,
        str(assignment["wave_id"]),
        task,
        str(assignment["base_head"]),
        str(handoff.get("created_at")),
    )
    if handoff != expected or handoff.get("handoff_digest") != assignment.get(
        "incoming_handoff_digest"
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "incoming handoff context is invalid"
        )
    return handoff


class _ResourceDeferral(list):
    """Internal empty result: no authoritative state was changed or admitted."""


def _defer_fresh_allocation(run_dir, execution_id, wave_id, coordinator, *, refill=False):
    """Reject resource-only waits cheaply; never grant or replay an allocation.

    The CLI has authenticated its coordinator and the outer transition lock is
    held. Any uncertain local allocation or interrupted shared reservation falls
    through to the existing full owner path. A denial does not verify the basis.
    """
    allowed = {"tdd_sealed", "waves_running", "integrated", "repair_required"}
    if (coordinator.get("execution_id") != execution_id
            or coordinator.get("status") not in allowed
            or coordinator.get("active_wave") not in {None, wave_id}
            or wave_id not in coordinator.get("wave_ids", [])):
        return False
    wave = read_json(wave_path(run_dir, execution_id, wave_id))
    if (wave.get("schema") != WAVE_SCHEMA or wave.get("execution_id") != execution_id
            or wave.get("wave_id") != wave_id
            or wave.get("status") not in ({"running"} if refill else {"planned"})
            or wave.get("active_task_ids") != [] or not wave.get("ready_task_ids")):
        return False
    groups = []
    for field in ("task_ids", "ready_task_ids", "active_task_ids", "admitted_task_ids"):
        values = wave.get(field)
        if (not isinstance(values, list)
                or any(not isinstance(value, str) or not TASK_ID_RE.fullmatch(value) for value in values)
                or len(values) != len(set(values))):
            return False
        groups.append(set(values))
    if (set.union(*groups[1:]) != groups[0]
            or any(left & right for index, left in enumerate(groups[1:]) for right in groups[index + 2:])):
        return False
    for task_id in wave["ready_task_ids"]:
        task = read_json(task_path(run_dir, execution_id, wave_id, task_id))
        worker = run_dir / "worktrees" / execution_id / "waves" / wave_id / task_id
        assignment = assignment_path(run_dir, execution_id, wave_id, task_id)
        if (task.get("schema") != TASK_SCHEMA or task.get("status") != "planned"
                or task.get("assignment_digest") is not None or task.get("attempt") != 0
                or task.get("worker_session_hash") is not None
                or task.get("worker_session_hash_history") != []
                or assignment.exists() or assignment.is_symlink()
                or worker.exists() or worker.is_symlink()):
            return False
    run, _ = _impact("execution dispatch is fenced", check_dispatch, run_dir, allow_complete=True)
    # These small wave records only establish that no reservation needs replay;
    # they do not validate a peer's claims or certify dispatch readiness.
    active = set()
    for path in (run_dir / "execution").glob("*/waves/*.json"):
        peer = read_json(path)
        ids = peer.get("active_task_ids")
        if (peer.get("schema") != WAVE_SCHEMA or peer.get("execution_id") != path.parents[1].name
                or peer.get("wave_id") != path.stem or peer.get("status") == "preparing"
                or not isinstance(ids, list)
                or any(not isinstance(task, str) or not TASK_ID_RE.fullmatch(task) for task in ids)
                or len(ids) != len(set(ids))):
            return False
        active.update(f"{path.parents[1].name}/{path.stem}/{task}" for task in ids)
    if run.get("shared_admission"):
        from workflow_projects import _capacity
        row = _capacity(run_dir.parent.parent.parent)[1]["runs"].get(str(run_dir))
        if row is None or not row["admitted"]:
            return False
        reserved = {key for key in row["workers"] if not key.startswith("diagnostic/")}
        if reserved != active:
            return False  # Includes admitted-but-not-released and orphan reservations.
    from workflow_capacity import policy
    limits = policy(run_dir, execution_id=execution_id)
    if coordinator.get("policy_sha256") != canonical_digest(limits):
        raise ExecutionError("RESOURCE_LIMIT", "frozen execution policy changed")
    return effective_capacity(run_dir, limits["worker_limit"]) == 0


def prepare_wave(run_dir: Path, execution_id: str, wave_id: str) -> list[dict[str, Any]]:
    from workflow_hq import require_execution_ready
    require_execution_ready(run_dir)
    coordinator = _load_coordinator(run_dir, execution_id)
    if _defer_fresh_allocation(run_dir, execution_id, wave_id, coordinator):
        return _ResourceDeferral()
    _verify_execution_objective_impact(run_dir, execution_id, coordinator)
    return _prepare_wave(run_dir, execution_id, wave_id, coordinator)


def _prepare_wave(run_dir, execution_id, wave_id, coordinator):
    """Private continuation; caller holds the owner lock and just verified basis."""
    _factory_admission(run_dir, coordinator)
    _prerequisite_work("require_action", run_dir, execution_id, "allocate", wave_id=wave_id)
    from workflow_worker_results import require_dispatchable
    _impact("worker dispatch is fenced", require_dispatchable, run_dir, execution_id)
    impact_receipt, _impact_receipt_sha256 = _impact(
        "objective impact receipt is stale",
        verify_current_objective_impact,
        run_dir,
        Path(str(coordinator["selected_project_root"])),
        execution_id=execution_id,
    )
    _require_steering(run_dir, execution_id)
    if coordinator["status"] not in {"tdd_sealed", "waves_running", "integrated", "repair_required"}:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "wave preparation is not allowed"
        )
    if coordinator.get("active_wave") not in {None, wave_id}:
        raise ExecutionError("EXECUTION_STATE_INVALID", "another wave is active")
    if wave_id not in coordinator["wave_ids"]:
        raise ExecutionError("EXECUTION_STATE_INVALID", "unknown wave")
    wave = read_json(wave_path(run_dir, execution_id, wave_id))
    from workflow_capacity import policy, reserve_wave
    limits = policy(run_dir, execution_id=execution_id)
    if coordinator.get("policy_sha256") != canonical_digest(limits):
        raise ExecutionError("RESOURCE_LIMIT", "frozen execution policy changed")
    if coordinator["status"] == "integrated" and wave["status"] != "planned":
        raise ExecutionError(
            "EXECUTION_STATE_INVALID",
            "integrated execution can prepare only an appended planned wave",
        )
    if wave["status"] in {"running", "integrating", "integrated", "done"}:
        assignments = [read_json(assignment_path(run_dir, execution_id, wave_id, task_id))
                       for task_id in wave["active_task_ids"]]
        for assignment in assignments:
            _validate_assignment_record(assignment)
            _require_shared_slot(run_dir, execution_id, wave_id, assignment["task_id"])
            _prerequisite_work("bind_assignment", run_dir, assignment)
        return assignments
    if wave["status"] not in {"planned", "preparing", "blocked"}:
        raise ExecutionError("EXECUTION_STATE_INVALID", "wave is not preparable")
    wave_position = coordinator["wave_ids"].index(wave_id)
    unresolved = []
    for prior in coordinator["wave_ids"][:wave_position]:
        prior_record = read_json(wave_path(run_dir, execution_id, prior))
        prior_failed = prior_record.get("status") == "failed"
        prior_satisfied = _wave_satisfied(run_dir, execution_id, coordinator, prior)
        if prior_failed and not prior_satisfied:
            unresolved.append(prior_record)
        elif not prior_satisfied:
            raise ExecutionError("EXECUTION_STATE_INVALID", "prior wave is incomplete")
    if unresolved:
        latest = unresolved[-1]
        authority = _validated_wave_failure(run_dir, execution_id, latest, active=True)
        if authority["classification"] == "PLAN_DEFECT":
            from workflow_validation import verify_plan_revision
            _, review = _impact("plan repair review is invalid", verify_plan_revision,
                                run_dir, execution_id, coordinator, latest)
            if (review["replacement_validation_plan_sha256"] != coordinator["validation_plan_sha256"]
                    or review["replacement_plan_sha256"] != coordinator["plan_digest"]
                    or any(review[key] != impact_receipt[key] for key in ("requirements_sha256", "design_sha256"))
                    or review["objective_sha256"] != validate_run(run_dir)[1]["revisions"][-1]["sha256"]):
                raise ExecutionError("REPLAN_REQUIRED", "corrective dispatch does not use the reviewed plan")
        for item in unresolved:
            item_authority = _validated_wave_failure(run_dir, execution_id, item)
            if any(item_authority[key] != authority[key] for key in ("blocker_key", "oracle")):
                raise ExecutionError("REPLAN_REQUIRED", "failed waves require separate repair ownership")
        for task_id in wave["task_ids"]:
            task = _task_plan_from_state(read_json(task_path(run_dir, execution_id, wave_id, task_id)))
            if task.diagnosis_id != authority["diagnosis_id"] or task.regression_oracle != authority["oracle"]:
                raise ExecutionError("REPLAN_REQUIRED", "unresolved wave requires its authorized corrective task")
        wave["corrects"] = [item["wave_id"] for item in unresolved]
        wave["repair_authority"] = authority
    integration = Path(coordinator["integration_worktree"])
    if not clean(integration) or head(integration) != coordinator["integration_head"]:
        raise ExecutionError(
            "WORKTREE_CONFLICT", "integration worktree is not at its recorded tip"
        )
    base_head = head(integration)
    project_scope = str(coordinator["project_scope"])
    integration_project = (
        integration if project_scope == "." else integration / project_scope
    )
    if impact_receipt["requirements_sha256"] == "absent" and impact_receipt["design_sha256"] == "absent":
        project_spec_receipt = {"schema": "maintain-project-specs.worker-receipt.v1",
                                "requirements_sha256": "absent", "design_sha256": "absent"}
    else:
        try:
            requirements_bytes = (integration_project / "docs/requirements.md").read_bytes()
            design_bytes = (integration_project / "docs/design.md").read_bytes()
            spec_pair = inspect_project_spec_pair(requirements_bytes, design_bytes)
        except (OSError, ProjectSpecError) as error:
            message = error.message if isinstance(error, ProjectSpecError) else str(error)
            raise ExecutionError(
                "REPLAN_REQUIRED", f"canonical project specs are invalid: {message}"
            ) from error
        requirements_sha256 = project_spec_digest(requirements_bytes)
        design_sha256 = project_spec_digest(design_bytes)
        if (
            spec_pair.get("status") != "current"
            or requirements_sha256 != impact_receipt.get("requirements_sha256")
            or design_sha256 != impact_receipt.get("design_sha256")
        ):
            raise ExecutionError(
                "REPLAN_REQUIRED",
                "canonical project specs do not match the accepted root intent",
            )
        project_spec_receipt = {
            "schema": "maintain-project-specs.worker-receipt.v1",
            "requirements_sha256": requirements_sha256,
            "design_sha256": design_sha256,
        }
    from workflow_task_acceptance import require_dependencies
    evidence_ready = []
    for candidate_id in wave["ready_task_ids"]:
        candidate_task = _task_plan_from_state(read_json(task_path(run_dir, execution_id, wave_id, candidate_id)))
        try:
            require_dependencies(run_dir, execution_id, coordinator, candidate_task, base_head)
        except WorkflowError as error:
            if error.code != "EVIDENCE_PENDING":
                raise
        else:
            evidence_ready.append(candidate_id)
    if wave["ready_task_ids"] and not evidence_ready and not wave["active_task_ids"]:
        raise ExecutionError("EVIDENCE_PENDING", "resolve deferred prerequisites before dispatching their consumers")
    from workflow_task_claims import select as select_claims
    replay, eligible, occupied = select_claims(run_dir, execution_id, wave_id, evidence_ready)
    free = max(0, effective_capacity(run_dir, limits["worker_limit"]) - occupied)
    newly_selected = replay or eligible[:free]
    if not newly_selected and not wave["active_task_ids"]:
        if wave["status"] == "preparing" and wave["base_head"] is not None:
            wave["status"] = "running"
            write_json_atomic(wave_path(run_dir, execution_id, wave_id), wave)
        return []
    for task_id in newly_selected:
        _prerequisite_work("require_action", run_dir, execution_id, "allocate",
                           wave_id=wave_id, task_id=task_id)
    from workflow_revision_retirement import retire_sealed_revision_workers
    retire_sealed_revision_workers(run_dir, execution_id)
    reserve_wave(run_dir, Path(coordinator["git_root"]), execution_id, wave_id, wave["task_ids"])
    wave["status"] = "preparing"
    if wave["base_head"] is not None and wave["base_head"] != base_head:
        raise ExecutionError("REPLAN_REQUIRED", "wave base changed while refilling slots")
    wave["base_head"] = base_head
    checked_replay, checked_eligible, _occupied = select_claims(run_dir, execution_id, wave_id, evidence_ready)
    if replay != checked_replay or any(task not in checked_eligible for task in newly_selected if task not in replay):
        raise ExecutionError("RECOVERY_REQUIRED", "task writer claims changed before reservation")
    if validate_run(run_dir)[0].get("shared_admission"):
        from workflow_projects import reserve_resources
        prefix = f"{execution_id}/{wave_id}/"
        from workflow_capacity import effective, WORKER_GUARDRAIL
        reserved = reserve_resources(run_dir, "workers", [prefix + task for task in newly_selected],
                                     ceiling=effective(run_dir, WORKER_GUARDRAIL))
        newly_selected = [item.removeprefix(prefix) for item in reserved]
    wave["active_task_ids"].extend(newly_selected)
    wave["ready_task_ids"] = [task for task in wave["ready_task_ids"] if task not in newly_selected]
    selected = [task_id for task_id in wave["active_task_ids"]
                if (lambda record: record["status"] == "planned" or record["status"] == "assigned" and record.get("dispatched_at") is None)(read_json(task_path(run_dir, execution_id, wave_id, task_id)))]
    write_json_atomic(wave_path(run_dir, execution_id, wave_id), wave)
    coordinator["active_wave"] = wave_id
    coordinator["status"] = "waves_running"
    _save_coordinator(run_dir, execution_id, coordinator)
    assignments: list[dict[str, Any]] = []
    for task_id in selected:
        _require_shared_slot(run_dir, execution_id, wave_id, task_id)
        task_record_path = task_path(run_dir, execution_id, wave_id, task_id)
        task_record = read_json(task_record_path)
        task = _task_plan_from_state(task_record)
        branch_name = (
            f"codex/{coordinator['owner']}/{_safe_id(run_dir.name)}/{_safe_id(execution_id)}/"
            f"{_safe_id(wave_id)}/{_safe_id(task_id)}"
        )
        worktree_path = (
            run_dir / "worktrees" / execution_id / "waves" / wave_id / task_id
        ).resolve()
        assignment_file = assignment_path(run_dir, execution_id, wave_id, task_id)
        if assignment_file.exists():
            existing = read_json(assignment_file)
            _validate_assignment_record(existing)
            worker = Path(str(existing.get("worktree") or ""))
            if (
                existing.get("plan_digest") != coordinator["plan_digest"]
                or existing.get("base_head") != base_head
                or existing.get("root_intent_sha256")
                != impact_receipt.get("intent_sha256")
                or existing.get("project_spec_receipt") != project_spec_receipt
                or not worker.is_absolute()
                or not worker.exists()
                or branch(worker) != existing.get("branch")
                or head(worker) != base_head
                or not clean(worker)
                or git_common_dir(worker) != Path(coordinator["git_common_dir"])
            ):
                raise ExecutionError(
                    "WORKTREE_CONFLICT", f"recorded worker drifted for {task_id}"
                )
            _validate_assignment_handoff(
                run_dir, execution_id, coordinator, existing, task
            )
            _prerequisite_work("bind_assignment", run_dir, existing)
            if task_record["status"] == "planned":
                task_record["status"] = "assigned"
                task_record["assignment_digest"] = existing["assignment_digest"]
                write_json_atomic(task_record_path, task_record)
            assignments.append(existing)
            continue
        handoff_file = incoming_handoff_path(run_dir, execution_id, wave_id, task_id)
        existing_handoff = (
            _read_incoming_handoff(handoff_file) if handoff_file.exists() else None
        )
        created_at = (
            str(existing_handoff["created_at"])
            if existing_handoff is not None
            else utc_now()
        )
        incoming_handoff = _build_incoming_handoff(
            run_dir,
            execution_id,
            coordinator,
            wave_id,
            task,
            base_head,
            created_at,
            persist_index=True,
        )
        handoff_file.parent.mkdir(parents=True, exist_ok=True)
        handoff_file.parent.chmod(0o700)
        if existing_handoff is not None and existing_handoff != incoming_handoff:
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "immutable incoming handoff differs"
            )
        if existing_handoff is None:
            write_json_atomic(handoff_file, incoming_handoff)
        assignment: dict[str, Any] = {
            "schema": ASSIGNMENT_SCHEMA,
            "owner": coordinator["owner"],
            "selected_project_root": coordinator["selected_project_root"],
            "basis_sha256": canonical_digest(verify_objective_impact_execution(
                run_dir, execution_id, coordinator["plan_digest"], Path(coordinator["selected_project_root"]))),
            "execution_id": execution_id,
            "wave_id": wave_id,
            "task_id": task_id,
            "plan_digest": coordinator["plan_digest"],
            "base_head": base_head,
            "branch": branch_name,
            "worktree": str(worktree_path),
            "project_root": coordinator["project_root"],
            "git_root": coordinator["git_root"],
            "project_scope": coordinator["project_scope"],
            "scope_cwd": str(
                worktree_path
                if coordinator["project_scope"] == "."
                else worktree_path / coordinator["project_scope"]
            ),
            "git_common_dir": coordinator["git_common_dir"],
            "write_claims": [asdict(item) for item in task.write_claims],
            "conflict_domains": list(task.conflict_domains),
            "requirements": list(task.requirements),
            "feature_ids": list(task.feature_ids) or ([execution_id] if FEATURE_ID_RE.fullmatch(execution_id) else []),
            "root_intent_sha256": impact_receipt["intent_sha256"],
            "project_spec_receipt": project_spec_receipt,
            "goal": task.goal,
            "dependencies": list(task.dependencies),
            "validation": task.validation,
            "done_criteria": task.done_criteria,
            "rollback": task.rollback,
            "diagnosis_id": task.diagnosis_id,
            "regression_oracle": task.regression_oracle,
            "incoming_handoff_path": str(handoff_file),
            "incoming_handoff_digest": incoming_handoff["handoff_digest"],
            "execution_helper": str(
                Path(__file__).with_name("workflow_transition.py").resolve()
            ),
            "run_dir": str(run_dir.resolve()),
            "worker_phases": list(WORKER_PHASES),
            "created_at": created_at,
        }
        frozen_basis = read_json(run_dir / "bases" / execution_id / (assignment["basis_sha256"] + ".json"))
        assignment.update(uat_policy=frozen_basis["uat_policy"], uat_policy_sha256=frozen_basis["uat_policy_sha256"])
        if assignment["owner"] == "agentic-sdlc":
            from workflow_task_acceptance import load_policy
            assignment["task_acceptance"] = load_policy(run_dir, Path(coordinator["plan_path"]), list(coordinator["task_waves"]))["tasks"][task_id]
        from workflow_candidate_preservation import verify_plan as verify_candidate_preservation
        preserved = verify_candidate_preservation(run_dir, execution_id, Path(coordinator["plan_path"]),
                                                   parse_locked_plan(Path(coordinator["plan_path"]).read_text()))
        if task_id in preserved:
            assignment["candidate_preservation"] = preserved[task_id]
        assignment.update(worker_liveness_profile(task.dependencies))
        assignment["assignment_digest"] = sha256_json(assignment)
        selected_project_root = Path(str(coordinator["selected_project_root"]))
        _interop(
            "worker resource registration",
            record_outer_resource,
            run_dir,
            selected_project_root,
            kind="worker",
            path=worktree_path,
            branch=branch_name,
            state="planned",
        )
        registered = worktrees(integration).get(worktree_path)
        branch_exists = local_branch_exists(integration, branch_name)
        if worktree_path.exists() or registered is not None:
            if not (
                worktree_path.exists()
                and registered is not None
                and branch_exists
                and branch(worktree_path) == branch_name
                and head(worktree_path) == base_head
                and clean(worktree_path)
                and git_common_dir(worktree_path) == Path(coordinator["git_common_dir"])
            ):
                raise ExecutionError(
                    "WORKTREE_COLLISION", f"worker resource collision for {task_id}"
                )
        else:
            append_journal(
                journal_path(run_dir, execution_id, wave_id),
                {
                    "event": "worker_create_intent",
                    "task_id": task_id,
                    "branch": branch_name,
                },
            )
            try:
                if branch_exists:
                    branch_head = git(
                        integration,
                        ["rev-parse", f"refs/heads/{branch_name}"],
                        "read interrupted worker branch",
                    )
                    if branch_head != base_head:
                        raise ExecutionError(
                            "WORKTREE_COLLISION",
                            f"worker branch is not at the wave base for {task_id}",
                        )
                else:
                    git(
                        integration,
                        ["branch", branch_name, base_head],
                        "create worker branch",
                    )
                worktree_path.parent.mkdir(parents=True, exist_ok=True)
                git(
                    integration,
                    [
                        "worktree",
                        "add",
                        "--lock",
                        "--reason",
                        f"Agentic SDLC {execution_id} {task_id}",
                        str(worktree_path),
                        branch_name,
                    ],
                    "create worker worktree",
                )
            except ExecutionError:
                wave["status"] = "blocked"
                wave["blocker"] = "WORKTREE_CONFLICT"
                wave["cleanup_retained"].append(
                    {
                        "task_id": task_id,
                        "branch": branch_name,
                        "path": str(worktree_path),
                    }
                )
                write_json_atomic(wave_path(run_dir, execution_id, wave_id), wave)
                raise
        if (
            branch(worktree_path) != branch_name
            or head(worktree_path) != base_head
            or not clean(worktree_path)
            or git_common_dir(worktree_path) != Path(coordinator["git_common_dir"])
        ):
            raise ExecutionError(
                "WORKTREE_CONFLICT", f"worker identity invalid for {task_id}"
            )
        scope_cwd = Path(str(assignment["scope_cwd"]))
        if scope_cwd.is_symlink() or not scope_cwd.is_dir():
            raise ExecutionError(
                "WORKTREE_CONFLICT", f"worker project scope is invalid for {task_id}"
            )
        _interop(
            "worker resource registration",
            record_outer_resource,
            run_dir,
            selected_project_root,
            kind="worker",
            path=worktree_path,
            branch=branch_name,
            state="present",
        )
        write_json_atomic(assignment_file, assignment)
        _prerequisite_work("bind_assignment", run_dir, assignment)
        task_record["status"] = "assigned"
        task_record["assignment_digest"] = assignment["assignment_digest"]
        write_json_atomic(task_record_path, task_record)
        assignments.append(assignment)
    wave["status"] = "running"
    wave["blocker"] = None
    wave["cleanup_retained"] = []
    write_json_atomic(wave_path(run_dir, execution_id, wave_id), wave)
    return assignments


def refill_wave(run_dir: Path, execution_id: str, wave_id: str) -> list[dict[str, Any]]:
    with _execution_transition_lock(run_dir, execution_id):
        from workflow_hq import require_execution_ready
        require_execution_ready(run_dir)
        coordinator = _load_coordinator(run_dir, execution_id)
        prerequisite = _prerequisite_work("require_action", run_dir, execution_id, "allocate", wave_id=wave_id)
        if _defer_fresh_allocation(run_dir, execution_id, wave_id, coordinator, refill=True):
            return _ResourceDeferral()
        # Active prerequisite admission just verified the basis and steering.
        # Until the wave write below, only protected reads and resource samples
        # intervene: no authority input, lease or evaluator is changed. Ordinary
        # allocation still verifies after the negative resource fast path.
        if prerequisite is None:
            _verify_execution_objective_impact(run_dir, execution_id, coordinator)
        from workflow_worker_results import require_dispatchable
        _impact("worker dispatch is fenced", require_dispatchable, run_dir, execution_id)
        path = wave_path(run_dir, execution_id, wave_id)
        wave = read_json(path)
        if wave["status"] != "running":
            raise ExecutionError("EXECUTION_STATE_INVALID", "only a running wave can refill slots")
        if not wave["ready_task_ids"] or len(wave["active_task_ids"]) >= effective_capacity(run_dir, coordinator["capacity"]):
            return []
        if prerequisite is None:
            _require_steering(run_dir, execution_id)
        wave["status"] = "preparing"
        write_json_atomic(path, wave)
        # The write ends this no-effect segment. Never pass its admission into
        # preparation, which performs fresh prerequisite/basis/steering checks.
        return _prepare_wave(run_dir, execution_id, wave_id, coordinator)


def admit_task(run_dir: Path, execution_id: str, wave_id: str, task_id: str,
               termination_path: Path, *, recovery=None) -> dict[str, Any]:
    """Validate result and independently observed native exit before freeing a slot."""
    with _execution_transition_lock(run_dir, execution_id):
        if recovery is not None:
            from workflow_recovery_drain import check
            check(recovery, run_dir, execution_id, wave_id, task_id)
        coordinator = _load_coordinator(run_dir, execution_id)
        current_basis = _verify_execution_objective_impact(run_dir, execution_id, coordinator)
        wave_file = wave_path(run_dir, execution_id, wave_id)
        wave = read_json(wave_file)
        assignment = read_json(assignment_path(run_dir, execution_id, wave_id, task_id))
        _validate_assignment_record(assignment)
        _prerequisite_work("require_action", run_dir, execution_id, "drain",
                           wave_id=wave_id, task_id=task_id, assignment=assignment)
        if canonical_digest(current_basis) != assignment["basis_sha256"]:
            raise ExecutionError("REPLAN_REQUIRED", "result belongs to a superseded execution basis")
        task = read_json(task_path(run_dir, execution_id, wave_id, task_id))
        result = read_json(result_path(run_dir, execution_id, wave_id, task_id))
        _validate_result_record(result, assignment)
        termination_path = termination_path.absolute()
        if termination_path.parent != execution_dir(run_dir, execution_id) / "terminations":
            raise ExecutionError("OWNERSHIP_INVALID", "native termination evidence must be owned by this execution")
        termination = read_json(termination_path)
        if (termination.get("schema") != "workflow/worker-termination-v1"
                or termination.get("assignment_digest") != assignment["assignment_digest"]
                or termination.get("worker_session_hash") != task["worker_session_hash"]
                or termination.get("status") != "terminated"
                or not termination.get("native_handle")
                or not termination.get("observation")
                or not (termination.get("observer_session_hash") == validate_run(run_dir)[0]["coordinator_session_sha256"]
                        or recovery is not None and recovery.observer(run_dir, execution_id, wave_id, task_id,
                                                                       termination.get("observer_session_hash")))):
            raise ExecutionError("WRITER_NOT_QUIESCENT", "a coordinator-observed native termination is required")
        worker = Path(assignment["worktree"])
        parents = git(worker, ["rev-list", "--parents", "-n", "1", result["head"]], "validate worker ancestry").split()
        changed = git(worker, ["diff", "--name-only", "--no-renames", assignment["base_head"], result["head"]], "validate worker paths").splitlines()
        claims = [WriteClaim(**item) for item in assignment["write_claims"]]
        if (task["status"] != "finished" or result["assignment_digest"] != assignment["assignment_digest"]
                or result.get("worker_session_hash") != task["worker_session_hash"]
                or head(worker) != result["head"] or not clean(worker)
                or branch(worker) != assignment["branch"]
                or git_common_dir(worker) != Path(assignment["git_common_dir"])
                or (result["status"] == "implemented" and (parents != [result["head"], assignment["base_head"]] or not changed))
                or (result["status"] == "verified_no_change" and (result["head"] != assignment["base_head"] or changed))
                or any(not _path_allowed(path, claims) for path in changed)):
            raise ExecutionError("RESULT_INVALID", "worker identity, ancestry, paths or result evidence changed")
        from workflow_resources import require_released
        require_released(run_dir, assignment)
        receipt = {"schema": "workflow/result-admission-v1", "task_id": task_id,
                   "assignment_digest": assignment["assignment_digest"], "result_digest": result["result_digest"],
                   "termination_sha256": sha256_json(termination), "termination_path": str(termination_path),
                   "basis_sha256": assignment["basis_sha256"]}
        receipt_path = execution_dir(run_dir, execution_id) / "admissions" / f"{task_id}.json"
        if receipt_path.exists() and read_json(receipt_path) != receipt:
            raise ExecutionError("RESULT_INVALID", "immutable admission already differs")
        if not receipt_path.exists():
            from workflow_state import write
            write(receipt_path, receipt, exclusive=True)
        if task_id not in wave["admitted_task_ids"]:
            if task_id not in wave["active_task_ids"]:
                raise ExecutionError("RESULT_INVALID", "task does not own an active slot")
            wave["active_task_ids"].remove(task_id)
            wave["admitted_task_ids"].append(task_id)
            write_json_atomic(wave_file, wave)
        if validate_run(run_dir)[0].get("shared_admission"):
            from workflow_projects import release_resources
            release_resources(run_dir, "workers", [f"{execution_id}/{wave_id}/{task_id}"])
        return receipt


def arm_task(
    run_dir: Path,
    execution_id: str,
    wave_id: str,
    task_id: str,
    assignment_digest: str,
    *,
    next_session_sha256: str | None = None,
    clock: Callable[[], datetime] = _system_clock,
) -> dict[str, Any]:
    with _execution_transition_lock(run_dir, execution_id):
        from workflow_hq import require_execution_ready
        require_execution_ready(run_dir)
        coordinator = _load_coordinator(run_dir, execution_id)
        _factory_admission(run_dir, coordinator)
        basis = _verify_execution_objective_impact(run_dir, execution_id, coordinator)
        _require_steering(run_dir, execution_id)
        assignment = read_json(
            assignment_path(run_dir, execution_id, wave_id, task_id)
        )
        _validate_assignment_record(assignment)
        _assert_assignment_basis(basis, assignment)
        active = _require_shared_slot(run_dir, execution_id, wave_id, task_id)
        if assignment.get("assignment_digest") != assignment_digest:
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "assignment digest mismatch"
            )
        from workflow_worker_results import require_dispatchable
        _impact("worker dispatch is fenced", require_dispatchable, run_dir, execution_id)
        task_record_path = task_path(run_dir, execution_id, wave_id, task_id)
        task_record = read_json(task_record_path)
        _validate_task_liveness(task_record)
        _validate_assignment_handoff(
            run_dir,
            execution_id,
            coordinator,
            assignment,
            _task_plan_from_state(task_record),
        )
        _prerequisite_work("require_action", run_dir, execution_id, "arm",
                           wave_id=wave_id, task_id=task_id, assignment=assignment)
        wave = read_json(wave_path(run_dir, execution_id, wave_id))
        if task_id not in wave["active_task_ids"]:
            raise ExecutionError("EXECUTION_STATE_INVALID", "task does not own an active worker slot")
        occupied = sum(
            1 for peer in active
            if peer != (execution_id, wave_id, task_id)
            and read_json(task_path(run_dir, *peer)).get("dispatched_at") is not None
        )
        if occupied >= effective_capacity(run_dir, coordinator["capacity"]):
            raise ExecutionError("CAPACITY_WAIT", "worker capacity is unavailable under native or host-resource limits; wait for peers or a fresh observation")
        if task_record.get("status") != "assigned":
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "only an assigned task can be armed"
            )
        worker = Path(str(assignment["worktree"]))
        if (
            branch(worker) != assignment["branch"]
            or head(worker) != assignment["base_head"]
            or not clean(worker)
            or git_common_dir(worker) != Path(assignment["git_common_dir"])
        ):
            raise ExecutionError(
                "WORKTREE_CONFLICT", "worker arm identity mismatch"
            )
        if task_record.get("dispatched_at") is None:
            from workflow_factory import active as factory_active
            if factory_active(run_dir):
                from workflow_native_launch import reserve
                reserve(run_dir, assignment, next_session_sha256)
                task_record["reserved_native_session_sha256"] = next_session_sha256
            task_record["dispatched_at"] = _clock_utc(clock)
            task_record["dispatched_clock"] = _liveness_clock()
            write_json_atomic(task_record_path, task_record)
            append_journal(
                journal_path(run_dir, execution_id, wave_id),
                {"event": "worker_armed", "task_id": task_id},
            )
        elif task_record.get("reserved_native_session_sha256") != next_session_sha256:
            raise ExecutionError("NATIVE_LAUNCH_INVALID", "armed native identity cannot be replaced")
        from workflow_worker_contract import launch_contract
        return {**task_record, "launch": launch_contract(
            assignment_path(run_dir, execution_id, wave_id, task_id), assignment,
            native_session_sha256=task_record.get("reserved_native_session_sha256"),
        )}


def requeue_task(
    run_dir: Path,
    execution_id: str,
    wave_id: str,
    task_id: str,
    assignment_digest: str,
    expected_dispatched_at: str,
    *,
    confirmed_stopped: bool,
    termination: Path | None = None,
) -> dict[str, Any]:
    if not confirmed_stopped:
        raise ExecutionError(
            "WORKSPACE_BUSY", "previous prestart worker must be confirmed stopped"
        )
    with _execution_transition_lock(run_dir, execution_id):
        coordinator = _load_coordinator(run_dir, execution_id)
        _verify_execution_objective_impact(run_dir, execution_id, coordinator)
        assignment = read_json(
            assignment_path(run_dir, execution_id, wave_id, task_id)
        )
        _validate_assignment_record(assignment)
        if assignment.get("assignment_digest") != assignment_digest:
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "assignment digest mismatch"
            )
        task_record_path = task_path(run_dir, execution_id, wave_id, task_id)
        task_record = read_json(task_record_path)
        _validate_task_liveness(task_record)
        _validate_assignment_handoff(
            run_dir,
            execution_id,
            coordinator,
            assignment,
            _task_plan_from_state(task_record),
        )
        if task_record.get("status") != "assigned":
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "only an assigned task can be requeued"
            )
        if (
            task_record.get("dispatched_at") != expected_dispatched_at
            or not expected_dispatched_at
        ):
            raise ExecutionError(
                "WORKSPACE_BUSY", "worker dispatch changed before requeue"
            )
        if (
            task_record.get("worker_session_hash") is not None
            or task_record.get("worker_session_hash_history")
            or int(task_record.get("attempt") or 0) != 0
        ):
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "prestart task already has worker ownership"
            )
        worker = Path(str(assignment["worktree"]))
        if branch(worker) != assignment["branch"] or git_common_dir(worker) != Path(
            str(assignment["git_common_dir"])
        ):
            raise ExecutionError(
                "WORKTREE_CONFLICT", "prestart worker identity changed before requeue"
            )
        from workflow_candidate_preservation import abort_prestart
        abort_prestart(assignment, task_record, termination)
        observation = _worker_scope_observation(assignment)
        if observation["scope_violation"]:
            raise ExecutionError(
                "WORKER_SCOPE_VIOLATION", "prestart worker exceeded its write scope"
            )
        if observation["progress_observed"]:
            raise ExecutionError(
                "WORKER_PRESTART_MUTATION", "prestart worker changed its worktree"
            )
        from workflow_factory import active as factory_active
        if factory_active(run_dir):
            from workflow_native_launch import retire
            retire(run_dir, assignment, task_record, termination)
            task_record.pop("reserved_native_session_sha256", None)
        task_record["dispatched_at"] = None
        task_record["dispatched_clock"] = None
        write_json_atomic(task_record_path, task_record)
        append_journal(
            journal_path(run_dir, execution_id, wave_id),
            {"event": "worker_requeued", "task_id": task_id},
        )
        return task_record


def start_task(
    run_dir: Path,
    execution_id: str,
    wave_id: str,
    task_id: str,
    assignment_digest: str,
    session_identity: str,
    scope_cwd: Path,
    *,
    clock: Callable[[], datetime] = _system_clock,
) -> dict[str, Any]:
    with _execution_transition_lock(run_dir, execution_id):
        return _start_task_locked(
            run_dir,
            execution_id,
            wave_id,
            task_id,
            assignment_digest,
            session_identity,
            scope_cwd,
            clock=clock,
        )


def _start_task_locked(
    run_dir: Path,
    execution_id: str,
    wave_id: str,
    task_id: str,
    assignment_digest: str,
    session_identity: str,
    scope_cwd: Path,
    *,
    clock: Callable[[], datetime],
) -> dict[str, Any]:
    coordinator = _load_coordinator(run_dir, execution_id)
    _factory_admission(run_dir, coordinator)
    basis = _verify_execution_objective_impact(run_dir, execution_id, coordinator)
    assignment = read_json(assignment_path(run_dir, execution_id, wave_id, task_id))
    _validate_assignment_record(assignment)
    _assert_assignment_basis(basis, assignment)
    _require_shared_slot(run_dir, execution_id, wave_id, task_id)
    if assignment.get("assignment_digest") != assignment_digest:
        raise ExecutionError("EXECUTION_STATE_INVALID", "assignment digest mismatch")
    worktree_path = Path(assignment["worktree"])
    expected_scope = Path(str(assignment["scope_cwd"])).resolve()
    requested_scope = scope_cwd.expanduser().resolve()
    if requested_scope != expected_scope:
        raise ExecutionError("WORKTREE_CONFLICT", "worker scope cwd mismatch")
    if branch(worktree_path) != assignment["branch"] or git_common_dir(
        worktree_path
    ) != Path(assignment["git_common_dir"]):
        raise ExecutionError("WORKTREE_CONFLICT", "worker start identity mismatch")
    task_record_path = task_path(run_dir, execution_id, wave_id, task_id)
    task_record = read_json(task_record_path)
    _validate_task_liveness(task_record)
    task = _task_plan_from_state(task_record)
    _validate_assignment_handoff(run_dir, execution_id, coordinator, assignment, task)
    wave = read_json(wave_path(run_dir, execution_id, wave_id))
    if task_id not in wave["active_task_ids"]:
        raise ExecutionError("EXECUTION_STATE_INVALID", "task does not own an active worker slot")
    if task_record["status"] not in {"assigned", "running"}:
        raise ExecutionError("EXECUTION_STATE_INVALID", "task cannot start")
    _prerequisite_work("require_action", run_dir, execution_id,
                       "drain" if task_record["status"] == "running" else "claim",
                       wave_id=wave_id, task_id=task_id, assignment=assignment)
    session_hash = _session_hash(session_identity)
    from workflow_factory import active as factory_active
    if factory_active(run_dir):
        from workflow_native_launch import claim
        claim(run_dir, assignment, task_record, session_hash)
    existing_hash = task_record.get("worker_session_hash")
    if task_record["status"] == "running":
        if existing_hash != session_hash:
            raise ExecutionError(
                "WORKSPACE_BUSY", "task belongs to another worker session"
            )
        from workflow_candidate_preservation import verify_started
        verify_started(assignment, task_record)
        _claim_worker_session(run_dir, execution_id, wave_id, task_id, session_hash)
        return assignment
    from workflow_recovery_drain import issued_readiness
    if issued_readiness(run_dir, execution_id, wave_id, task_id) is None:
        _require_steering(run_dir, execution_id)
    from workflow_worker_results import require_dispatchable
    _impact("worker dispatch is fenced", require_dispatchable, run_dir, execution_id)
    dispatched_at = task_record.get("dispatched_at")
    if dispatched_at is None:
        raise ExecutionError(
            "TASK_NOT_ARMED", "coordinator must arm a worker slot before task-start"
        )
    now_text = _clock_utc(clock)
    from workflow_candidate_preservation import require_fresh_start
    require_fresh_start(assignment, task_record, session_hash)
    observation = _worker_scope_observation(assignment)
    if observation["scope_violation"]:
        raise ExecutionError(
            "WORKER_SCOPE_VIOLATION", "prestart worker exceeded its write scope"
        )
    if observation["progress_observed"]:
        raise ExecutionError(
            "WORKER_PRESTART_MUTATION", "worker changed its worktree before task-start"
        )
    for other in execution_dir(run_dir, execution_id).glob("tasks/*/*.json"):
        if other == task_record_path:
            continue
        value = read_json(other)
        history = _validated_session_history(value)
        if value.get("worker_session_hash") == session_hash or (
            isinstance(history, list) and session_hash in history
        ):
            raise ExecutionError(
                "FRESH_SESSION_REQUIRED", "worker session already owns another task"
            )
    from workflow_candidate_preservation import materialize
    materialize(assignment, task_record, session_hash)
    _claim_worker_session(run_dir, execution_id, wave_id, task_id, session_hash)
    task_record["status"] = "running"
    task_record["worker_started_at"] = now_text
    task_record["last_heartbeat_at"] = now_text
    task_record["worker_started_clock"] = _liveness_clock()
    task_record["last_heartbeat_clock"] = task_record["worker_started_clock"]
    task_record["heartbeat_sequence"] = 1
    task_record["heartbeat_phase"] = "preflight"
    task_record["worker_session_hash"] = session_hash
    task_record["worker_session_hash_history"].append(session_hash)
    task_record["attempt"] = max(1, int(task_record.get("attempt") or 0) + 1)
    write_json_atomic(task_record_path, task_record)
    append_journal(
        journal_path(run_dir, execution_id, wave_id),
        {"event": "worker_started", "task_id": task_id, "attempt": task_record["attempt"]},
    )
    return assignment


def _working_paths(worktree_path: Path) -> list[str]:
    values: set[str] = set()
    for args, action, numeric in (
        (["diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--numstat", "-z"], "read worker changes", True),
        (
            ["diff", "--no-ext-diff", "--no-textconv", "--cached", "--no-renames", "--name-only", "-z"],
            "read staged worker changes", False,
        ),
        (
            ["ls-files", "--others", "--exclude-standard", "-z"],
            "read untracked worker changes", False,
        ),
    ):
        # Numstat compares content without the name-only stat-cache shortcut.
        # Observation must not refresh the real index during abort/requeue replay.
        entries = _split_nul(git(worktree_path,
            ["--no-optional-locks", "-c", "diff.autoRefreshIndex=false", *args], action))
        for entry in entries:
            if numeric:
                parts = entry.split("\t", 2)
                if len(parts) != 3 or not parts[2] or any(v != "-" and not v.isdigit() for v in parts[:2]):
                    raise ExecutionError("GIT_OPERATION_FAILED", "worker diff inventory is malformed")
                entry = parts[2]
            values.add(entry)
    return sorted(values)


def _liveness_clock():
    from workflow_statistics import safe_clock
    return safe_clock()


def _age_seconds(start, end):
    from workflow_statistics_report import elapsed
    duration = elapsed(start, end)
    return duration // 1_000_000_000 if duration is not None else None


def _observation_identity(assignment, task_record, observed):
    return {
        "clock": observed,
        "age_basis": "compatible monotonic clocks; unavailable intervals are null",
        "assignment_digest": assignment["assignment_digest"],
        "worker_session_hash": task_record.get("worker_session_hash"),
        "operation": {key: assignment[key] for key in ("execution_id", "wave_id", "task_id")},
        "attempt": task_record.get("attempt", 0),
    }


def _validate_task_liveness(task_record: dict[str, Any]) -> None:
    _validated_session_history(task_record)
    if "finish_intent" not in task_record:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "task finish intent state is missing"
        )
    for field in ("dispatched_clock", "worker_started_clock", "last_heartbeat_clock"):
        stamp = task_record.get(field)
        if field not in task_record or (stamp is not None and (
                not isinstance(stamp, dict)
                or set(stamp) != {"utc", "monotonic_ns", "clock_id", "scope"}
                or type(stamp["monotonic_ns"]) is not int or stamp["monotonic_ns"] < 0
                or re.fullmatch(r"[0-9a-f]{32}|[0-9a-f]{64}", str(stamp["clock_id"])) is None
                or not isinstance(stamp["scope"], str)
                or stamp["scope"] not in {"machine-boot", "process-only"})):
            raise ExecutionError("EXECUTION_STATE_INVALID", "worker clock provenance is invalid")
        if stamp is not None:
            _time_value(stamp["utc"], "worker observation clock")
            timestamp = {"dispatched_clock": "dispatched_at", "worker_started_clock": "worker_started_at",
                         "last_heartbeat_clock": "last_heartbeat_at"}[field]
            if task_record.get(timestamp) is None:
                raise ExecutionError("EXECUTION_STATE_INVALID", "worker clock lacks its observation")
    finish_intent = task_record.get("finish_intent")
    if finish_intent is not None:
        _validate_finish_intent(finish_intent)
    dispatched_at = task_record.get("dispatched_at")
    started_at = task_record.get("worker_started_at")
    heartbeat_at = task_record.get("last_heartbeat_at")
    sequence = task_record.get("heartbeat_sequence")
    phase = task_record.get("heartbeat_phase")
    for value, label in (
        (dispatched_at, "worker dispatch time"),
        (started_at, "worker start time"),
        (heartbeat_at, "worker heartbeat time"),
    ):
        if value is not None:
            _time_value(value, label)
    if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 0:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker heartbeat sequence is invalid"
        )
    if phase is not None and phase not in WORKER_PHASES:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker heartbeat phase is invalid"
        )
    if task_record.get("status") in {"planned", "assigned"}:
        if any(value is not None for value in (started_at, heartbeat_at, phase)) or sequence:
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "inactive worker liveness state is invalid"
            )
    elif task_record.get("status") in {"running", "finished"}:
        if (
            dispatched_at is None
            or started_at is None
            or heartbeat_at is None
            or sequence < 1
            or phase is None
        ):
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "active worker liveness state is invalid"
            )
    if task_record.get("status") == "finished" and task_record.get("commit") is not None and finish_intent is None:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "committed task finish intent is missing"
        )


def _validate_finish_intent(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "task finish intent is invalid"
        )
    required = {
        "schema",
        "assignment_digest",
        "base_head",
        "tree",
        "message",
        "evidence_digest",
        "worker_result_receipt_sha256",
        "intent_digest",
    }
    unsigned = dict(value)
    recorded = unsigned.pop("intent_digest", None)
    if (
        set(value) != required
        or value.get("schema") != TASK_FINISH_INTENT_SCHEMA
        or SHA_RE.fullmatch(str(value.get("base_head") or "")) is None
        or SHA_RE.fullmatch(str(value.get("tree") or "")) is None
        or re.fullmatch(r"[0-9a-f]{64}", str(value.get("assignment_digest") or ""))
        is None
        or re.fullmatch(r"[0-9a-f]{64}", str(value.get("evidence_digest") or ""))
        is None
        or SHA256_RE.fullmatch(str(value.get("worker_result_receipt_sha256") or "")) is None
        or not isinstance(value.get("message"), str)
        or not value["message"]
        or not isinstance(recorded, str)
        or recorded != sha256_json(unsigned)
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "task finish intent is invalid"
        )
    return value


def _worker_scope_observation(assignment: dict[str, Any]) -> dict[str, object]:
    worker = Path(str(assignment["worktree"]))
    paths = _working_paths(worker)
    claims = tuple(WriteClaim(**item) for item in assignment["write_claims"])
    project_scope = str(assignment["project_scope"])
    scope_violation = head(worker) != assignment["base_head"] or any(
        not _owned_path(path, project_scope, Path(assignment["run_dir"]))
        or not _path_allowed(path, claims)
        or _is_project_spec_path(path, project_scope)
        for path in paths
    )
    if not scope_violation:
        for path in paths:
            mode = git(
                worker,
                ["ls-files", "--stage", "--", path],
                "inspect worker path mode",
            ).partition(" ")[0]
            if mode in {"120000", "160000"}:
                scope_violation = True
                break
    return {
        "paths": paths,
        "progress_observed": bool(paths) and not scope_violation,
        "scope_violation": scope_violation,
    }


def _worker_guard_status(
    assignment: dict[str, Any],
    task_record: dict[str, Any],
    *,
    clock: Callable[[], datetime],
) -> dict[str, object]:
    now_text = _clock_utc(clock)
    observed_clock = _liveness_clock()
    elapsed = _age_seconds(task_record["worker_started_clock"], observed_clock)
    heartbeat_age = _age_seconds(task_record["last_heartbeat_clock"], observed_clock)
    observation = _worker_scope_observation(assignment)
    progress_observed = bool(observation["progress_observed"])
    scope_violation = bool(observation["scope_violation"])
    policy = assignment["health_policy"]
    status = "WORKER_SCOPE_VIOLATION" if scope_violation else "ACTIVE"
    reasons = []
    if heartbeat_age is None or heartbeat_age >= policy["heartbeat_stale_observation_seconds"]:
        reasons.append("HEALTH_UNKNOWN")
    if elapsed is None:
        reasons.append("CLOCK_INTERVAL_UNKNOWN")
    elif elapsed >= policy["periodic_observation_seconds"]:
        reasons.append("PROGRESS_REVIEW")
    if not progress_observed and elapsed is not None and elapsed >= policy["read_only_observation_seconds"]:
        reasons.append("READ_ONLY_REVIEW")
    warning = reasons[0] if reasons else None
    return {
        **_observation_identity(assignment, task_record, observed_clock),
        "status": status,
        "warning": warning,
        "observation_reasons": reasons,
        "health": "unknown" if "HEALTH_UNKNOWN" in reasons else "responsive",
        "useful_progress": "unverified",
        "elapsed_seconds": elapsed,
        "heartbeat_age_seconds": heartbeat_age,
        "progress_observed": progress_observed,
        "scope_violation": scope_violation,
        "heartbeat_sequence": task_record["heartbeat_sequence"],
        "heartbeat_phase": task_record["heartbeat_phase"],
        "observed_at": now_text,
    }


def heartbeat_task(
    run_dir: Path,
    execution_id: str,
    wave_id: str,
    task_id: str,
    assignment_digest: str,
    phase: str,
    session_identity: str,
    scope_cwd: Path,
    *,
    clock: Callable[[], datetime] = _system_clock,
) -> dict[str, object]:
    if phase not in WORKER_PHASES:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "worker heartbeat phase is invalid"
        )
    with _execution_transition_lock(run_dir, execution_id):
        assignment = read_json(
            assignment_path(run_dir, execution_id, wave_id, task_id)
        )
        _validate_assignment_record(assignment)
        if assignment.get("assignment_digest") != assignment_digest:
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "assignment digest mismatch"
            )
        expected_scope = Path(str(assignment["scope_cwd"])).resolve()
        if scope_cwd.expanduser().resolve() != expected_scope:
            raise ExecutionError(
                "WORKTREE_CONFLICT", "worker heartbeat scope cwd mismatch"
            )
        task_record_path = task_path(run_dir, execution_id, wave_id, task_id)
        task_record = read_json(task_record_path)
        _validate_task_liveness(task_record)
        if (
            task_record.get("status") != "running"
            or task_record.get("worker_session_hash")
            != _session_hash(session_identity)
        ):
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "worker heartbeat ownership is invalid"
            )
        status = _worker_guard_status(assignment, task_record, clock=clock)
        if status["status"] != "ACTIVE":
            raise ExecutionError(
                str(status["status"]), "worker exceeded its authorized scope"
            )
        task_record["last_heartbeat_at"] = status["observed_at"]
        task_record["last_heartbeat_clock"] = status["clock"]
        task_record["heartbeat_sequence"] = int(
            task_record["heartbeat_sequence"]
        ) + 1
        task_record["heartbeat_phase"] = phase
        write_json_atomic(task_record_path, task_record)
        status["heartbeat_sequence"] = task_record["heartbeat_sequence"]
        status["heartbeat_phase"] = phase
        return status


def watch_task(
    run_dir: Path,
    execution_id: str,
    wave_id: str,
    task_id: str,
    assignment_digest: str,
    *,
    clock: Callable[[], datetime] = _system_clock,
) -> dict[str, object]:
    with _execution_transition_lock(run_dir, execution_id):
        assignment = read_json(
            assignment_path(run_dir, execution_id, wave_id, task_id)
        )
        _validate_assignment_record(assignment)
        if assignment.get("assignment_digest") != assignment_digest:
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", "assignment digest mismatch"
            )
        task_record = read_json(task_path(run_dir, execution_id, wave_id, task_id))
        _validate_task_liveness(task_record)
        if task_record.get("status") == "assigned":
            now_text = _clock_utc(clock)
            observed_clock = _liveness_clock()
            observation = _worker_scope_observation(assignment)
            dispatched_at = task_record.get("dispatched_at")
            if observation["scope_violation"]:
                status = "WORKER_SCOPE_VIOLATION"
                elapsed = 0
            elif observation["progress_observed"]:
                status = "WORKER_PRESTART_MUTATION"
                elapsed = 0
            elif dispatched_at is None:
                status = "QUEUED"
                elapsed = 0
            else:
                elapsed = _age_seconds(task_record["dispatched_clock"], observed_clock)
                status = "PENDING_START"
            return {
                **_observation_identity(assignment, task_record, observed_clock),
                "status": status,
                "warning": "CLOCK_INTERVAL_UNKNOWN" if elapsed is None else "STARTUP_REVIEW" if elapsed >= assignment["health_policy"]["startup_observation_seconds"] else None,
                "health": "unknown", "useful_progress": "unverified",
                "elapsed_seconds": elapsed,
                "heartbeat_age_seconds": None,
                "progress_observed": observation["progress_observed"],
                "scope_violation": observation["scope_violation"],
                "heartbeat_sequence": 0,
                "heartbeat_phase": None,
                "observed_at": now_text,
            }
        if task_record.get("status") != "running":
            raise ExecutionError(
                "EXECUTION_STATE_INVALID",
                "only an assigned or running task can be watched",
            )
        return _worker_guard_status(assignment, task_record, clock=clock)


def _verify_integration_paths(
    integration: Path,
    paths: Iterable[str],
    project_scope: str,
    run_dir: Path | None = None,
) -> None:
    values = list(paths)
    outside = [
        path for path in values if not _owned_path(path, project_scope, run_dir)
    ]
    if outside:
        raise ExecutionError(
            "REPLAN_REQUIRED",
            "integration changed paths outside initialized project scope: "
            + ", ".join(outside),
        )
    if any(pattern.search(path) for path in values for pattern in SENSITIVE_FILENAMES):
        raise ExecutionError(
            "SECURITY_BLOCKER", "integration staged a sensitive credential path"
        )
    for path in values:
        index_entry = git(
            integration,
            ["ls-files", "--stage", "--", path],
            "inspect integration path mode",
        )
        mode = index_entry.partition(" ")[0]
        if mode in {"120000", "160000"}:
            raise ExecutionError(
                "REPLAN_REQUIRED",
                f"integration path must not be a symlink or submodule: {path}",
            )


def _verify_staged_integration(integration: Path, project_scope: str, run_dir: Path | None = None) -> None:
    staged = _split_nul(
        git(
            integration,
            ["diff", "--no-ext-diff", "--no-textconv", "--cached", "--no-renames", "--name-only", "-z"],
            "read staged integration paths",
        )
    )
    _verify_integration_paths(integration, staged, project_scope, run_dir)
    if _git_contains_sensitive(
        integration,
        ["diff", "--cached", "--no-ext-diff", "--unified=0"],
    ):
        raise ExecutionError("SECURITY_BLOCKER", "integration staged sensitive content")


def _verify_integration_commit(
    integration: Path,
    base_head: str,
    current_head: str,
    project_scope: str,
    run_dir: Path | None = None,
) -> None:
    paths = _split_nul(
        git(
            integration,
            [
                "diff",
                "--no-renames",
                "--name-only",
                "-z",
                f"{base_head}..{current_head}",
            ],
            "read integration commit paths",
        )
    )
    _verify_integration_paths(integration, paths, project_scope, run_dir)
    if _git_contains_sensitive(
        integration,
        ["diff", "--no-ext-diff", "--unified=0", f"{base_head}..{current_head}"],
    ):
        raise ExecutionError(
            "SECURITY_BLOCKER", "integration commit contains sensitive content"
        )


def _finish_evidence_digest(
    assignment: dict[str, Any],
    *,
    worker_result_receipt_sha256: str,
    validation: str,
    review: str,
    message: str,
    summary: str,
    decisions: list[str],
    open_risks: list[str],
    regression_oracle_evidence: dict[str, Any] | None,
) -> str:
    return sha256_json(
        {
            "assignment_digest": assignment["assignment_digest"],
            "worker_result_receipt_sha256": worker_result_receipt_sha256,
            "validation": validation,
            "review": review,
            "message": message,
            "summary": summary,
            "decisions": decisions,
            "open_risks": open_risks,
            "regression_oracle_evidence": regression_oracle_evidence,
        }
    )


def _finish_intent_record(
    assignment: dict[str, Any],
    *,
    tree: str,
    message: str,
    evidence_digest: str,
    worker_result_receipt_sha256: str,
) -> dict[str, Any]:
    value: dict[str, Any] = {
        "schema": TASK_FINISH_INTENT_SCHEMA,
        "assignment_digest": assignment["assignment_digest"],
        "base_head": assignment["base_head"],
        "tree": tree,
        "message": message,
        "evidence_digest": evidence_digest,
        "worker_result_receipt_sha256": worker_result_receipt_sha256,
    }
    value["intent_digest"] = sha256_json(value)
    return value


def _adopt_finish_commit(
    worktree_path: Path,
    assignment: dict[str, Any],
    task_record: dict[str, Any],
    *,
    message: str,
    evidence_digest: str,
    worker_result_receipt_sha256: str,
) -> str:
    intent_value = task_record.get("finish_intent")
    if intent_value is None:
        raise ExecutionError(
            "WORKER_SCOPE_VIOLATION",
            "worker HEAD moved without a coordinator task-finish intent",
        )
    intent = _validate_finish_intent(intent_value)
    current = head(worktree_path)
    base = str(assignment["base_head"])
    parents = git(
        worktree_path,
        ["rev-list", "--parents", "-n", "1", current],
        "inspect recoverable task commit parent",
    ).split()
    tree = git(
        worktree_path,
        ["show", "-s", "--format=%T", current],
        "inspect recoverable task commit tree",
    )
    commit_message = git(
        worktree_path,
        ["show", "-s", "--format=%B", current],
        "inspect recoverable task commit message",
    )
    expected = _finish_intent_record(
        assignment,
        tree=tree,
        message=message,
        evidence_digest=evidence_digest,
        worker_result_receipt_sha256=worker_result_receipt_sha256,
    )
    if (
        intent != expected
        or len(parents) != 2
        or parents[1] != base
        or commit_message != message
        or branch(worktree_path) != assignment["branch"]
        or git_common_dir(worktree_path) != Path(assignment["git_common_dir"])
        or not clean(worktree_path)
    ):
        raise ExecutionError(
            "WORKER_SCOPE_VIOLATION",
            "moved worker HEAD does not match the coordinator task-finish intent",
        )
    return current


def recover_task(
    run_dir: Path,
    execution_id: str,
    wave_id: str,
    task_id: str,
    session_identity: str,
    scope_cwd: Path,
    *,
    expected_attempt: int,
    confirmed_stopped: bool,
    clock: Callable[[], datetime] = _system_clock,
) -> dict[str, Any]:
    with _execution_transition_lock(run_dir, execution_id):
        from workflow_hq import require_execution_ready
        require_execution_ready(run_dir)
        return _recover_task_locked(
            run_dir,
            execution_id,
            wave_id,
            task_id,
            session_identity,
            scope_cwd,
            expected_attempt=expected_attempt,
            confirmed_stopped=confirmed_stopped,
            clock=clock,
        )


def _recover_task_locked(
    run_dir: Path,
    execution_id: str,
    wave_id: str,
    task_id: str,
    session_identity: str,
    scope_cwd: Path,
    *,
    expected_attempt: int,
    confirmed_stopped: bool,
    clock: Callable[[], datetime],
) -> dict[str, Any]:
    if not confirmed_stopped:
        raise ExecutionError(
            "WORKSPACE_BUSY", "previous worker must be explicitly confirmed stopped"
        )
    coordinator = _load_coordinator(run_dir, execution_id)
    _factory_admission(run_dir, coordinator)
    assignment = read_json(assignment_path(run_dir, execution_id, wave_id, task_id))
    _validate_assignment_record(assignment)
    _assert_current_assignment(run_dir, execution_id, coordinator, assignment)
    _require_shared_slot(run_dir, execution_id, wave_id, task_id)
    task_record_path = task_path(run_dir, execution_id, wave_id, task_id)
    task_record = read_json(task_record_path)
    _validate_task_liveness(task_record)
    history = _validated_session_history(task_record)
    task = _task_plan_from_state(task_record)
    _validate_assignment_handoff(run_dir, execution_id, coordinator, assignment, task)
    from workflow_support_revision import PENDING, require_recovery_candidate
    if task_record.get("status") not in {"running", PENDING, "baseline_revision_pending"}:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "only a running task can recover"
        )
    require_recovery_candidate(run_dir, assignment, task_record, _session_hash(session_identity))
    if expected_attempt < 1 or int(task_record.get("attempt") or 0) != expected_attempt:
        raise ExecutionError(
            "WORKSPACE_BUSY", "worker recovery attempt changed before transfer"
        )
    from workflow_reconcile import recovery_path, recovery_failure_binding
    from workflow_state import digest as state_digest
    current_coordinator = validate_run(run_dir)[0]['coordinator_session_sha256']
    approval = read_json(recovery_path(run_dir, execution_id, task_id, expected_attempt, current_coordinator))
    observed = read_json(Path(str(approval.get('termination_path', ''))))
    if (set(approval) != {
            'schema', 'assignment_digest', 'attempt', 'prior_worker_session_hash',
            'next_worker_session_hash', 'coordinator_session_hash',
            'termination_path', 'termination_sha256',
            'worker_result_receipt_sha256', 'repair_authority',
        } or approval.get('schema') != 'workflow/recovery-authorization-v2'
            or approval.get('assignment_digest') != assignment['assignment_digest']
            or approval.get('attempt') != expected_attempt
            or approval.get('prior_worker_session_hash') != task_record['worker_session_hash']
            or approval.get('next_worker_session_hash') != _session_hash(session_identity)
            or approval.get('coordinator_session_hash') != current_coordinator
            or approval.get('termination_sha256') != state_digest(observed)):
        raise ExecutionError('OWNERSHIP_INVALID', 'recovery requires exact coordinator authorization and native exit evidence')
    failure_binding = _impact(
        'worker recovery failure authority is invalid', recovery_failure_binding,
        run_dir, execution_id, coordinator, assignment, task_record,
    )
    if any(approval[key] != value for key, value in failure_binding.items()):
        raise ExecutionError('REPAIR_NOT_AUTHORIZED', 'worker recovery failure authority changed after authorization')
    from workflow_candidate_tests import require_candidate_test_recovery
    _impact('candidate test recovery eligibility changed', require_candidate_test_recovery,
            run_dir, execution_id, assignment, failure_binding)
    from workflow_resources import require_released
    require_released(run_dir, assignment)
    new_hash = _session_hash(session_identity)
    from workflow_factory import active as factory_active
    if factory_active(run_dir):
        from workflow_native_launch import claim
        claim(run_dir, assignment, task_record, new_hash, recovery_attempt=expected_attempt)
    if new_hash in history:
        raise ExecutionError(
            "FRESH_SESSION_REQUIRED", "recovery requires a fresh session"
        )
    for other in execution_dir(run_dir, execution_id).glob("tasks/*/*.json"):
        if other == task_record_path:
            continue
        value = read_json(other)
        other_history = _validated_session_history(value)
        if value.get("worker_session_hash") == new_hash or new_hash in other_history:
            raise ExecutionError(
                "FRESH_SESSION_REQUIRED", "worker session already owns another task"
            )
    worker = Path(str(assignment["worktree"]))
    expected_scope = Path(str(assignment["scope_cwd"])).resolve()
    if scope_cwd.expanduser().resolve() != expected_scope:
        raise ExecutionError("WORKTREE_CONFLICT", "worker scope cwd mismatch")
    if branch(worker) != assignment["branch"] or git_common_dir(worker) != Path(
        assignment["git_common_dir"]
    ):
        raise ExecutionError("WORKTREE_CONFLICT", "worker recovery identity drifted")
    base = str(assignment["base_head"])
    current = head(worker)
    claims = tuple(WriteClaim(**item) for item in assignment["write_claims"])
    if current != base:
        raise ExecutionError(
            "WORKER_SCOPE_VIOLATION",
            "worker recovery cannot adopt a worker-created commit",
        )
    _verify_worker_paths(
        worker,
        _working_paths(worker),
        claims,
        str(assignment["project_scope"]), run_dir,
    )
    _claim_worker_session(run_dir, execution_id, wave_id, task_id, new_hash)
    recovered_at = _clock_utc(clock)
    task_record["status"] = "running"
    task_record["worker_session_hash"] = new_hash
    task_record["worker_session_hash_history"].append(new_hash)
    task_record["attempt"] = int(task_record.get("attempt") or 1) + 1
    task_record["dispatched_at"] = recovered_at
    task_record["worker_started_at"] = recovered_at
    task_record["last_heartbeat_at"] = recovered_at
    recovered_clock = _liveness_clock()
    for field in ("dispatched_clock", "worker_started_clock", "last_heartbeat_clock"):
        task_record[field] = recovered_clock
    task_record["heartbeat_sequence"] = 1
    task_record["heartbeat_phase"] = "preflight"
    task_record["recovered_at"] = recovered_at
    write_json_atomic(task_record_path, task_record)
    append_journal(
        journal_path(run_dir, execution_id, wave_id),
        {"event": "worker_recovered", "task_id": task_id, "attempt": task_record["attempt"]},
    )
    return assignment


def _path_allowed(path: str, claims: Iterable[WriteClaim]) -> bool:
    candidate = PurePosixPath(path)
    for claim in claims:
        owner = PurePosixPath(claim.path)
        if claim.kind == "exact" and candidate == owner:
            return True
        if claim.kind == "prefix":
            try:
                candidate.relative_to(owner)
                return True
            except ValueError:
                pass
    return False


def _verify_worker_paths(
    worktree_path: Path,
    paths: Iterable[str],
    claims: tuple[WriteClaim, ...],
    project_scope: str = ".",
    run_dir: Path | None = None,
) -> None:
    paths = tuple(paths)
    protected = [
        path for path in paths if _is_project_spec_path(path, project_scope)
    ]
    if protected:
        raise ExecutionError(
            "REPLAN_REQUIRED",
            "task changed coordinator-owned project specs: "
            + ", ".join(protected),
        )
    outside = [
        path
        for path in paths
        if not _owned_path(path, project_scope, run_dir)
        or not _path_allowed(path, claims)
    ]
    if outside:
        raise ExecutionError(
            "REPLAN_REQUIRED",
            "task changed undeclared paths: " + ", ".join(outside),
        )
    for path in paths:
        index_entry = git(
            worktree_path,
            ["ls-files", "--stage", "--", path],
            "inspect worker path mode",
        )
        mode = index_entry.partition(" ")[0]
        if mode in {"120000", "160000"}:
            raise ExecutionError(
                "REPLAN_REQUIRED",
                f"task path must not be a symlink or submodule: {path}",
            )


def finish_task(
    run_dir: Path, execution_id: str, wave_id: str, task_id: str,
    receipt: Path, message: str, *, termination: Path, session_identity: str,
    regression_oracle_evidence: dict[str, Any] | None = None,
    clock: Callable[[], datetime] = _system_clock,
    recovery=None,
) -> dict[str, Any]:
    with _execution_transition_lock(run_dir, execution_id):
        return _finish_task_locked(
            run_dir, execution_id, wave_id, task_id, receipt, message,
            termination=termination, session_identity=session_identity,
            regression_oracle_evidence=regression_oracle_evidence, clock=clock, recovery=recovery,
        )


def _finish_no_change(run_dir, execution_id, wave_id, task_id, assignment, state, received, oracle):
    from workflow_validation import verify
    path, acceptance = _impact("no-change requires independent acceptance", verify, run_dir, execution_id, wave_id, task_id)
    if state["status"] not in {"running", "finished"} or state.get("finish_intent") is not None:
        raise ExecutionError("RESULT_INVALID", "no-change result cannot replace a commit intent")
    payload = received["worker_result"]
    from workflow_task_acceptance import verify_task
    task_acceptance_sha256 = verify_task(assignment, state["attempt"], acceptance["target"]["tree"])
    expected = {"schema": RESULT_SCHEMA, "owner": assignment["owner"], "basis_sha256": assignment["basis_sha256"],
        "worker_session_hash": state["worker_session_hash"], "execution_id": execution_id, "wave_id": wave_id,
        "task_id": task_id, "assignment_digest": assignment["assignment_digest"],
        "worker_result_receipt_sha256": received["receipt_sha256"], "status": "verified_no_change",
        "head": acceptance["target"]["head"], "tree": acceptance["target"]["tree"], "commit": None,
        "changed_paths": [], "acceptance_receipt_sha256": canonical_digest(acceptance),
        "task_acceptance_receipt_sha256": task_acceptance_sha256,
        "regression_oracle_evidence": _build_regression_oracle_evidence(assignment, oracle, acceptance["target"]["head"]),
        "attempt": state["attempt"], **{key: payload[key] for key in ("summary", "decisions", "open_risks", "spec_gaps", "validation", "review")}}
    result_file = result_path(run_dir, execution_id, wave_id, task_id)
    if result_file.exists():
        result = read_json(result_file)
        _validate_result_record(result, assignment)
        if any(result.get(key) != value for key, value in expected.items()):
            raise ExecutionError("RESULT_INVALID", "immutable no-change result differs")
    else:
        result = {**expected, "completed_at": utc_now()}
        result["result_digest"] = sha256_json(result)
        write_json_atomic(result_file, result)
    state.update(status="finished", commit=None, result_digest=result["result_digest"])
    write_json_atomic(task_path(run_dir, execution_id, wave_id, task_id), state)
    return result


def _finish_task_locked(
    run_dir: Path, execution_id: str, wave_id: str, task_id: str,
    receipt: Path, message: str, *, termination: Path, session_identity: str,
    regression_oracle_evidence: dict[str, Any] | None,
    clock: Callable[[], datetime],
    recovery=None,
) -> dict[str, Any]:
    from workflow_reconcile import termination as observe_termination
    _impact("worker termination is required", observe_termination,
            run_dir, execution_id, wave_id, task_id, termination, session_identity, recovery=recovery)
    coordinator = _load_coordinator(run_dir, execution_id)
    assignment = read_json(assignment_path(run_dir, execution_id, wave_id, task_id))
    _validate_assignment_record(assignment)
    _assert_current_assignment(run_dir, execution_id, coordinator, assignment)
    _prerequisite_work("require_action", run_dir, execution_id, "drain",
                       wave_id=wave_id, task_id=task_id, assignment=assignment)
    from workflow_resources import require_released
    require_released(run_dir, assignment)
    worktree_path = Path(assignment["worktree"])
    task_record_path = task_path(run_dir, execution_id, wave_id, task_id)
    task_record = read_json(task_record_path)
    _validate_task_liveness(task_record)
    from workflow_worker_results import successful_result
    received = _impact("worker completion requires a validated result", successful_result,
                       assignment, task_record, receipt)
    payload = received["worker_result"]
    _validate_assignment_handoff(run_dir, execution_id, coordinator, assignment, _task_plan_from_state(task_record))
    if payload["status"] == "verified_no_change":
        return _finish_no_change(run_dir, execution_id, wave_id, task_id, assignment, task_record, received, regression_oracle_evidence)
    if not isinstance(message, str) or not message.strip() or message != message.strip():
        raise ExecutionError("INTEGRATION_VALIDATION_FAILED", "canonical commit message is required")
    _reject_sensitive_evidence(message)
    validation, review = payload["validation"], payload["review"]
    summary_value = payload["summary"]
    decision_values, risk_values = payload["decisions"], payload["open_risks"]
    worker_result_receipt_sha256 = received["receipt_sha256"]
    _validate_assignment_handoff(
        run_dir,
        execution_id,
        coordinator,
        assignment,
        _task_plan_from_state(task_record),
    )
    if assignment.get("regression_oracle") and regression_oracle_evidence is None:
        raise ExecutionError(
            "INTEGRATION_VALIDATION_FAILED",
            "corrective task requires structured regression-oracle evidence",
        )
    if (
        not assignment.get("regression_oracle")
        and regression_oracle_evidence is not None
    ):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID",
            "non-corrective task supplied regression-oracle evidence",
        )
    _validate_regression_oracle_claim(assignment, regression_oracle_evidence)
    evidence_digest = _finish_evidence_digest(
        assignment,
        worker_result_receipt_sha256=worker_result_receipt_sha256,
        validation=validation,
        review=review,
        message=message,
        summary=summary_value,
        decisions=decision_values,
        open_risks=risk_values,
        regression_oracle_evidence=regression_oracle_evidence,
    )
    if task_record["status"] == "finished":
        result = read_json(result_path(run_dir, execution_id, wave_id, task_id))
        _validate_result_record(result, assignment)
        adopted = _adopt_finish_commit(
            worktree_path,
            assignment,
            task_record,
            message=message,
            evidence_digest=evidence_digest,
            worker_result_receipt_sha256=worker_result_receipt_sha256,
        )
        expected_oracle = _build_regression_oracle_evidence(
            assignment, regression_oracle_evidence, adopted
        )
        if (
            adopted != result["head"]
            or result.get("summary") != summary_value
            or result.get("decisions") != decision_values
            or result.get("open_risks") != risk_values
            or result.get("validation") != validation
            or result.get("review") != review
            or result.get("regression_oracle_evidence") != expected_oracle
        ):
            raise ExecutionError("WORKTREE_CONFLICT", "accepted worker result drifted")
        return result
    if task_record["status"] != "running":
        raise ExecutionError("EXECUTION_STATE_INVALID", "task is not running")
    if (
        branch(worktree_path) != assignment["branch"]
        or git_common_dir(worktree_path) != Path(assignment["git_common_dir"])
    ):
        raise ExecutionError("WORKTREE_CONFLICT", "worker branch changed")
    base_head = assignment["base_head"]
    task_head = head(worktree_path)
    if task_head != base_head:
        task_head = _adopt_finish_commit(
            worktree_path,
            assignment,
            task_record,
            message=message,
            evidence_digest=evidence_digest,
            worker_result_receipt_sha256=worker_result_receipt_sha256,
        )
    else:
        guard = _worker_guard_status(assignment, task_record, clock=clock)
        if guard["status"] != "ACTIVE":
            raise ExecutionError(
                str(guard["status"]), "worker exceeded its authorized scope"
            )
        if not clean(worktree_path):
            git(worktree_path, ["add", "-A"], "stage worker task")
            staged = _split_nul(
                git(
                    worktree_path,
                    [
                        "diff",
                        "--cached",
                        "--no-renames",
                        "--name-only",
                        "-z",
                    ],
                    "read staged paths",
                )
            )
            claims = tuple(WriteClaim(**item) for item in assignment["write_claims"])
            try:
                _verify_worker_paths(
                    worktree_path, staged, claims, str(assignment["project_scope"]), run_dir
                )
                if any(
                    pattern.search(path)
                    for path in staged
                    for pattern in SENSITIVE_FILENAMES
                ):
                    raise ExecutionError(
                        "SECURITY_BLOCKER",
                        "worker staged a sensitive credential path",
                    )
                if _git_contains_sensitive(
                    worktree_path,
                    ["diff", "--cached", "--no-ext-diff", "--unified=0"],
                ):
                    raise ExecutionError(
                        "SECURITY_BLOCKER", "worker staged sensitive content"
                    )
            except ExecutionError:
                git(
                    worktree_path,
                    ["restore", "--staged", ":/"],
                    "unstage out-of-claim task changes",
                )
                raise
            tree = git(worktree_path, ["write-tree"], "record worker task tree")
            from workflow_task_acceptance import verify_task
            verify_task(assignment, task_record["attempt"], tree)
            intent = _finish_intent_record(
                assignment,
                tree=tree,
                message=message,
                evidence_digest=evidence_digest,
                worker_result_receipt_sha256=worker_result_receipt_sha256,
            )
            existing_intent = task_record.get("finish_intent")
            if existing_intent is None:
                task_record["finish_intent"] = intent
                write_json_atomic(task_record_path, task_record)
                append_journal(
                    journal_path(run_dir, execution_id, wave_id),
                    {
                        "event": "task_finish_intent",
                        "task_id": task_id,
                        "tree": tree,
                    },
                )
            elif _validate_finish_intent(existing_intent) != intent:
                raise ExecutionError(
                    "WORKER_SCOPE_VIOLATION",
                    "worker tree changed after coordinator task-finish intent",
                )
            git(worktree_path, ["commit", "-m", message], "commit worker task")
        task_head = head(worktree_path)
    count = git(
        worktree_path,
        ["rev-list", "--count", f"{base_head}..{task_head}"],
        "count worker commits",
    )
    parents = git(
        worktree_path,
        ["rev-list", "--parents", "-n", "1", task_head],
        "read worker commit parent",
    ).split()
    commit_tree = git(
        worktree_path,
        ["show", "-s", "--format=%T", task_head],
        "read worker commit tree",
    )
    commit_message = git(
        worktree_path,
        ["show", "-s", "--format=%B", task_head],
        "read worker commit message",
    )
    finish_intent = _validate_finish_intent(task_record.get("finish_intent"))
    if (
        count != "1"
        or len(parents) != 2
        or parents[1] != base_head
        or commit_tree != finish_intent["tree"]
        or commit_message != finish_intent["message"]
        or not clean(worktree_path)
    ):
        raise ExecutionError(
            "WORKTREE_CONFLICT", "worker must contain one clean direct-child commit"
        )
    changed_paths = _split_nul(
        git(
            worktree_path,
            [
                "diff",
                "--no-renames",
                "--name-only",
                "-z",
                f"{base_head}..{task_head}",
            ],
            "read worker changed paths",
        )
    )
    claims = tuple(WriteClaim(**item) for item in assignment["write_claims"])
    _verify_worker_paths(
        worktree_path, changed_paths, claims, str(assignment["project_scope"]), run_dir
    )
    if any(
        pattern.search(path)
        for path in changed_paths
        for pattern in SENSITIVE_FILENAMES
    ):
        raise ExecutionError(
            "SECURITY_BLOCKER", "worker commit contains a sensitive path"
        )
    if _git_contains_sensitive(
        worktree_path,
        ["show", "--format=", "--no-ext-diff", "--unified=0", task_head],
    ):
        raise ExecutionError(
            "SECURITY_BLOCKER", "worker commit contains sensitive content"
        )
    oracle_evidence = _build_regression_oracle_evidence(
        assignment, regression_oracle_evidence, task_head
    )
    from workflow_task_acceptance import verify_task
    task_acceptance_sha256 = verify_task(assignment, task_record["attempt"], commit_tree)
    expected_result: dict[str, Any] = {
        "schema": RESULT_SCHEMA,
        "owner": assignment["owner"],
        "basis_sha256": assignment["basis_sha256"],
        "worker_session_hash": task_record["worker_session_hash"],
        "execution_id": execution_id,
        "wave_id": wave_id,
        "task_id": task_id,
        "assignment_digest": assignment["assignment_digest"],
        "worker_result_receipt_sha256": worker_result_receipt_sha256,
        "status": "implemented",
        "head": task_head,
        "tree": commit_tree,
        "acceptance_receipt_sha256": None,
        "task_acceptance_receipt_sha256": task_acceptance_sha256,
        "commit": task_head,
        "changed_paths": changed_paths,
        "summary": summary_value,
        "decisions": decision_values,
        "open_risks": risk_values,
        "spec_gaps": [],
        "validation": validation,
        "review": review,
        "regression_oracle_evidence": oracle_evidence,
        "attempt": int(task_record.get("attempt") or 1),
    }
    result_file = result_path(run_dir, execution_id, wave_id, task_id)
    if result_file.exists():
        result = read_json(result_file)
        _validate_result_record(result, assignment)
        if any(result.get(key) != value for key, value in expected_result.items()):
            raise ExecutionError(
                "EXECUTION_STATE_INVALID",
                "persisted task result does not match task-finish intent",
            )
    else:
        result = {**expected_result, "completed_at": utc_now()}
        result["result_digest"] = sha256_json(result)
        write_json_atomic(result_file, result)
    task_record["status"] = "finished"
    task_record["commit"] = task_head
    task_record["result_digest"] = result["result_digest"]
    write_json_atomic(task_record_path, task_record)
    return result


def _split_nul(value: str) -> list[str]:
    return [item for item in value.split("\x00") if item]


def integrate_wave(run_dir: Path, execution_id: str, wave_id: str) -> dict[str, Any]:
    from workflow_hq import require_execution_ready
    require_execution_ready(run_dir)
    coordinator = _load_coordinator(run_dir, execution_id)
    # Merge recovery adopts a journaled merge completed before the state
    # write; wave integration below owns the exact HEAD reconciliation.
    basis = _impact(
        "objective impact execution basis is stale",
        verify_objective_impact_execution,
        run_dir,
        execution_id,
        str(coordinator.get("plan_digest") or ""),
        Path(str(coordinator["selected_project_root"])),
        strict_head=False,
    )
    wave_file = wave_path(run_dir, execution_id, wave_id)
    wave = read_json(wave_file)
    # Historical permits retain normal intake even after a new repair fences
    # allocation. Check the whole wave before its first integration write.
    for task_id in wave["task_ids"]:
        assignment = read_json(assignment_path(run_dir, execution_id, wave_id, task_id))
        _prerequisite_work("require_action", run_dir, execution_id, "drain",
                           wave_id=wave_id, task_id=task_id, assignment=assignment)
    if wave["status"] == "integrated":
        if head(Path(coordinator["integration_worktree"])) != wave["integration_head"]:
            raise ExecutionError("WORKTREE_CONFLICT", "integrated wave tip drifted")
        coordinator["integration_head"] = wave["integration_head"]
        _save_coordinator(run_dir, execution_id, coordinator)
        return wave
    if wave["status"] not in {"running", "integrating"}:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", "wave is not ready to integrate"
        )
    if (wave["active_task_ids"] or wave["ready_task_ids"]
            or set(wave["admitted_task_ids"]) != set(wave["task_ids"])):
        raise ExecutionError("WRITER_NOT_QUIESCENT", "all wave results must be admitted after worker termination")
    integration = Path(coordinator["integration_worktree"])
    if not clean(integration):
        raise ExecutionError("INTEGRATION_CONFLICT", "integration worktree is dirty")
    wave["status"] = "integrating"
    write_json_atomic(wave_file, wave)
    for task_id in wave["task_ids"]:
        task_record = read_json(task_path(run_dir, execution_id, wave_id, task_id))
        if task_record["status"] != "finished":
            raise ExecutionError(
                "EXECUTION_STATE_INVALID", f"{task_id} is not committed"
            )
        result = read_json(result_path(run_dir, execution_id, wave_id, task_id))
        assignment = read_json(assignment_path(run_dir, execution_id, wave_id, task_id))
        _validate_assignment_handoff(
            run_dir,
            execution_id,
            coordinator,
            assignment,
            _task_plan_from_state(task_record),
        )
        _validate_assignment_record(assignment)
        # The transition lock pins this verified basis. Earlier ordered merges
        # in this same transaction legitimately advance the integration HEAD.
        if canonical_digest(basis) == assignment["basis_sha256"]:
            _assert_assignment_basis(basis, assignment)
        else:
            from workflow_support_revision import verify_admitted_peer_basis
            _impact("admitted peer helper basis is invalid", verify_admitted_peer_basis,
                    run_dir, execution_id, wave_id, assignment, basis)
        _validate_result_record(result, assignment)
        admission = read_json(execution_dir(run_dir, execution_id) / "admissions" / f"{task_id}.json")
        termination_file = Path(str(admission.get("termination_path", "")))
        if termination_file.parent != execution_dir(run_dir, execution_id) / "terminations":
            raise ExecutionError("RESULT_INVALID", "admitted termination is outside this execution")
        observation = read_json(termination_file)
        if (admission.get("schema") != "workflow/result-admission-v1"
                or admission.get("task_id") != task_id
                or admission.get("assignment_digest") != assignment["assignment_digest"]
                or admission.get("basis_sha256") != assignment["basis_sha256"]
                or admission.get("result_digest") != result["result_digest"]
                or admission.get("termination_sha256") != sha256_json(observation)):
            raise ExecutionError("RESULT_INVALID", "immutable admission evidence changed")
        from workflow_resources import require_released
        require_released(run_dir, assignment)
        worker = Path(assignment["worktree"])
        if (
            result["assignment_digest"] != assignment["assignment_digest"]
            or head(worker) != result["head"]
            or not clean(worker)
        ):
            raise ExecutionError(
                "WORKTREE_CONFLICT", f"{task_id} result identity drifted"
            )
        if task_id in wave["integrated_task_ids"]:
            ancestor = _run(
                ["git", "merge-base", "--is-ancestor", result["head"], "HEAD"],
                integration,
                "verify prior ordered merge",
                check=False,
            )
            if ancestor.returncode != 0:
                raise ExecutionError(
                    "INTEGRATION_CONFLICT", "recorded merge is not reachable"
                )
            continue
        if result["status"] == "verified_no_change":
            if _run(["git", "merge-base", "--is-ancestor", result["head"], "HEAD"], integration, "verify no-change base", check=False).returncode != 0:
                raise ExecutionError("INTEGRATION_CONFLICT", "no-change base is not reachable")
            wave["integrated_task_ids"].append(task_id)
            write_json_atomic(wave_file, wave)
            continue
        current_tip = head(integration)
        tip_parents = git(
            integration,
            ["rev-list", "--parents", "-n", "1", current_tip],
            "inspect interrupted ordered merge",
        ).split()
        if len(tip_parents) >= 3 and tip_parents[2] == result["head"]:
            wave["integrated_task_ids"].append(task_id)
            write_json_atomic(wave_file, wave)
            continue
        append_journal(
            journal_path(run_dir, execution_id, wave_id),
            {"event": "merge_intent", "task_id": task_id, "commit": result["head"]},
        )
        try:
            git(
                integration,
                ["merge", "--no-ff", "--no-edit", assignment["branch"]],
                f"merge {task_id}",
            )
        except ExecutionError as exc:
            git(
                integration,
                ["merge", "--abort"],
                "abort failed integration",
                check=False,
            )
            wave["status"] = "blocked"
            wave["blocker"] = "INTEGRATION_CONFLICT"
            write_json_atomic(wave_file, wave)
            raise ExecutionError("INTEGRATION_CONFLICT", str(exc)) from exc
        wave["integrated_task_ids"].append(task_id)
        write_json_atomic(wave_file, wave)
    wave["status"] = "integrated"
    wave["integration_head"] = head(integration)
    write_json_atomic(wave_file, wave)
    coordinator["integration_head"] = wave["integration_head"]
    _save_coordinator(run_dir, execution_id, coordinator)
    return wave


def _retained_worker_inventory(run_dir: Path, execution_id: str) -> list[dict[str, Any]]:
    from workflow_reconcile import worker_inventory
    return worker_inventory(run_dir, execution_id=execution_id)


@dataclass
class _CompletionCheckpoint:
    wave: dict[str, Any]
    coordinator: dict[str, Any]


def complete_wave(
    run_dir: Path, execution_id: str, wave_id: str, evidence: str,
    *, session: str | None = None,
) -> dict[str, Any]:
    """Keep selected exclusion while fresh retained proof releases the project.

    The wave's existing done/active-coordinator cut is the recovery boundary.
    No authority or content verdict survives this call, contention or an effect.
    """
    from workflow_hq import require_execution_ready
    require_execution_ready(run_dir)
    from contextlib import ExitStack
    from agent_runtime import native_session_id
    from workflow_state import lock, try_lock, WorkflowError, _held_locks
    from workflow_objectives import authorize_coordinator
    from workflow_unresolved_recovery import frozen, require_execution_open
    from workflow_reconcile import _WorkerInventoryProof
    from workflow_revision_retirement import _inventory_record
    session = native_session_id() if session is None else session
    # An unknown outer owner cannot be released here. CLI and direct calls use
    # this one orchestration; fail_wave deliberately retains the locked body.
    if str(run_dir.parent.absolute() / "transition.lock") in getattr(_held_locks, "paths", set()):
        raise ExecutionError("EXECUTION_STATE_INVALID", "wave completion must own its project acquisition")
    try:
        with ExitStack() as project, ExitStack() as selected:
            project.enter_context(lock(run_dir.parent))
            selected.enter_context(try_lock(execution_dir(run_dir, execution_id)))
            from workflow_author_operations import guard_mutation
            guard_mutation(run_dir, "composition", execution_id)
            authorize_coordinator(run_dir, session)
            if frozen(run_dir, execution_id):
                raise ExecutionError("EXECUTION_DEFERRED", "deferred candidate is frozen for unresolved review")
            require_execution_open(run_dir, execution_id)
            checkpoint = _complete_wave_locked(run_dir, execution_id, wave_id, evidence,
                                               _defer_inventory=True)
            if not isinstance(checkpoint, _CompletionCheckpoint):
                return checkpoint
            coordinator_file, wave_file = coordinator_path(run_dir, execution_id), wave_path(run_dir, execution_id, wave_id)
            before = (_inventory_record(coordinator_file), _inventory_record(wave_file))
            project.close()
            proof = _WorkerInventoryProof(run_dir, execution_id)
            # Never add E -> waiting-for-P. Contention discards this local proof
            # and leaves the existing done-wave replay cut, without body retry.
            with try_lock(run_dir.parent):
                guard_mutation(run_dir, "composition", execution_id)
                authorize_coordinator(run_dir, session)
                if frozen(run_dir, execution_id):
                    raise ExecutionError("EXECUTION_DEFERRED", "deferred candidate is frozen for unresolved review")
                require_execution_open(run_dir, execution_id)
                if before != (_inventory_record(coordinator_file), _inventory_record(wave_file)):
                    raise ExecutionError("CONCURRENT_MODIFICATION", "wave completion target changed during retained proof")
                coordinator = _load_coordinator(run_dir, execution_id)
                _verify_execution_objective_impact(run_dir, execution_id, coordinator)
                from workflow_validation import require_quiescent, verify_recorded_wave
                from workflow_resources import require_released
                require_quiescent(run_dir, execution_id, wave_id=wave_id)
                recorded, _ = _impact("historical wave proof is invalid", verify_recorded_wave,
                    run_dir, execution_id, checkpoint.wave, coordinator)
                if Path(evidence).absolute() != recorded.absolute():
                    raise ExecutionError("RESULT_INVALID", "wave completion requires its recorded receipt")
                integration = Path(coordinator["integration_worktree"])
                if head(integration) != checkpoint.wave["integration_head"] or not clean(integration):
                    raise ExecutionError("INTEGRATION_VALIDATION_FAILED", "integration evidence tip drifted")
                for task_id in checkpoint.wave["task_ids"]:
                    require_released(run_dir, read_json(assignment_path(run_dir, execution_id, wave_id, task_id)))
                checkpoint.coordinator["cleanup_retained"] = proof.consume()
                _save_coordinator(run_dir, execution_id, checkpoint.coordinator)
                return checkpoint.wave
    except WorkflowError as error:
        raise ExecutionError(error.code, str(error)) from error


def _complete_wave_locked(
    run_dir: Path, execution_id: str, wave_id: str, evidence: str,
    *, failure: dict[str, Any] | None = None, _defer_inventory: bool = False,
) -> dict[str, Any]:
    if _defer_inventory and failure is not None:
        raise ExecutionError("EXECUTION_STATE_INVALID", "failed-wave completion cannot release its owner lock")
    from workflow_validation import require_quiescent
    require_quiescent(run_dir, execution_id, wave_id=wave_id)
    if not str(evidence).strip():
        raise ExecutionError(
            "INTEGRATION_VALIDATION_FAILED", "combined evidence is empty"
        )
    coordinator = _load_coordinator(run_dir, execution_id)
    _verify_execution_objective_impact(run_dir, execution_id, coordinator)
    wave_file = wave_path(run_dir, execution_id, wave_id)
    wave = read_json(wave_file)
    if failure is None and wave.get("combined_failure") is not None:
        raise ExecutionError("INTEGRATION_VALIDATION_FAILED", "failed wave cannot be completed as passing")
    if wave["status"] == "done":
        from workflow_validation import verify_recorded_wave
        recorded_path, _ = _impact("historical wave proof is invalid", verify_recorded_wave, run_dir, execution_id, wave, coordinator)
        if Path(evidence).absolute() != recorded_path.absolute():
            raise ExecutionError("RESULT_INVALID", "wave completion requires its recorded receipt")
        # A historical replay must never rewind a later wave or its active owner.
        if coordinator.get("active_wave") == wave_id:
            _resolve_corrected_waves(run_dir, execution_id, coordinator, wave)
            coordinator["active_wave"] = None
            coordinator["status"] = "integrated" if all(
                _wave_satisfied(run_dir, execution_id, coordinator, item)
                for item in coordinator["wave_ids"]
            ) else "waves_running"
            if _defer_inventory:
                return _CompletionCheckpoint(wave, coordinator)
            coordinator["cleanup_retained"] = _retained_worker_inventory(run_dir, execution_id)
            _save_coordinator(run_dir, execution_id, coordinator)
        return wave
    cleanup_retry = (
        wave["status"] == "blocked" and wave.get("blocker") == "CLEANUP_BLOCKED"
    )
    if wave["status"] != "integrated" and not cleanup_retry:
        raise ExecutionError("EXECUTION_STATE_INVALID", "wave is not integrated")
    integration = Path(coordinator["integration_worktree"])
    if head(integration) != wave["integration_head"] or not clean(integration):
        raise ExecutionError(
            "INTEGRATION_VALIDATION_FAILED", "integration evidence tip drifted"
        )
    if failure is not None:
        if wave.get("combined_failure") not in (None, failure):
            raise ExecutionError("EXECUTION_STATE_INVALID", "failed wave evidence changed")
        wave["combined_failure"] = failure
        write_json_atomic(wave_file, wave)
    elif wave.get("corrects"):
        _repair_authority(run_dir, execution_id, wave["repair_authority"], active=True)
    if failure is None:
        from workflow_validation import verify
        admitted_path, admitted = _impact("combined wave validation failed", verify, run_dir, execution_id, wave_id, None, Path(evidence))
        wave["validation_receipt_sha256"] = canonical_digest(admitted)
        wave["validation_basis_sha256"] = admitted["target"]["basis_sha256"]
    retained: list[dict[str, str]] = []
    for task_id in reversed(wave["task_ids"]):
        assignment = read_json(assignment_path(run_dir, execution_id, wave_id, task_id))
        worker = Path(assignment["worktree"])
        result = read_json(result_path(run_dir, execution_id, wave_id, task_id))
        _validate_assignment_record(assignment)
        _validate_result_record(result, assignment)
        task_commit = result["head"]
        if not _cleanup_internal_resource(
            run_dir=run_dir,
            coordinator=coordinator,
            repo=integration,
            kind="worker",
            worktree=worker,
            branch_name=str(assignment["branch"]),
            expected_tip=str(task_commit),
            reachable_tip=str(wave["integration_head"]),
        ):
            retained.append(
                {
                    "task_id": task_id,
                    "branch": assignment["branch"],
                    "path": str(worker),
                }
            )
    wave["combined_evidence"] = str(evidence).strip()
    wave["cleanup_retained"] = retained
    if retained:
        wave["status"] = "blocked"
        wave["blocker"] = "CLEANUP_BLOCKED"
        write_json_atomic(wave_file, wave)
        raise ExecutionError("CLEANUP_BLOCKED", "worker resources remain")
    if validate_run(run_dir)[0].get("shared_admission"):
        from workflow_projects import release_resources, complete_wave as rotate_capacity
        release_resources(run_dir, "worktrees", [f"{execution_id}/{wave_id}/{task}" for task in wave["task_ids"]])
        rotate_capacity(run_dir, execution_id, wave_id)
    wave["status"] = "failed" if failure is not None else "done"
    wave.pop("blocker", None)
    write_json_atomic(wave_file, wave)
    if failure is None:
        _resolve_corrected_waves(run_dir, execution_id, coordinator, wave)
    coordinator["active_wave"] = None
    if all(
        _wave_satisfied(run_dir, execution_id, coordinator, item)
        for item in coordinator["wave_ids"]
    ):
        coordinator["status"] = "integrated"
    else:
        coordinator["status"] = "repair_required" if failure is not None else "waves_running"
    coordinator["integration_head"] = wave["integration_head"]
    if _defer_inventory:
        return _CompletionCheckpoint(wave, coordinator)
    coordinator["cleanup_retained"] = _retained_worker_inventory(run_dir, execution_id)
    _save_coordinator(run_dir, execution_id, coordinator)
    return wave


def _repair_authority(run_dir, execution_id, binding, *, active=False):
    scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from repair_control import RepairControlError, integrated_wave_authority
    try:
        authority = integrated_wave_authority(
            run_dir, execution_id, binding["classification_id"], binding["dispatch_id"],
            require_active=active,
        )
    except (RepairControlError, KeyError) as error:
        raise ExecutionError("REPLAN_REQUIRED", "canonical wave repair authority is invalid") from error
    if authority != binding:
        raise ExecutionError("REPLAN_REQUIRED", "wave repair identity drifted")
    return authority


def _validated_wave_failure(run_dir, execution_id, wave, *, active=False):
    failure = wave.get("combined_failure")
    if not isinstance(failure, dict):
        raise ExecutionError("EXECUTION_STATE_INVALID", "failed wave has no failure receipt")
    unsigned = dict(failure)
    digest = unsigned.pop("digest", None)
    if (
        digest != sha256_json(unsigned) or failure.get("schema") != "agentic-sdlc/wave-failure-v1"
        or failure.get("wave_id") != wave["wave_id"]
        or failure.get("integration_head") != wave["integration_head"]
    ):
        raise ExecutionError("EXECUTION_STATE_INVALID", "wave failure receipt is invalid")
    authority = _repair_authority(run_dir, execution_id, failure["authority"], active=active)
    if authority["integration_commit"] != wave["integration_head"]:
        raise ExecutionError("EXECUTION_STATE_INVALID", "failed wave commit drifted")
    if authority["classification"] in {"PLAN_DEFECT", "CURRENT_CONTRACT_REVALIDATION"}:
        from workflow_validation import verify_failed_wave_receipt
        receipt = _impact("failed validation identity changed", verify_failed_wave_receipt,
                          run_dir, execution_id, failure.get("validation_failure"))
        if (receipt["target"]["head"] != wave["integration_head"]
                or receipt["target"]["wave_id"] != wave["wave_id"]
                or receipt["target"]["task_id"] is not None):
            raise ExecutionError("EXECUTION_STATE_INVALID", "plan failure targets a different wave")
    return authority


def fail_wave(run_dir, execution_id, wave_id, classification_id, dispatch_id, evidence):
    """Retire an integrated failed wave without certifying successful validation."""
    with _execution_transition_lock(run_dir, execution_id):
        coordinator = _load_coordinator(run_dir, execution_id)
        wave = read_json(wave_path(run_dir, execution_id, wave_id))
        if wave.get("status") == "failed":
            authority = _validated_wave_failure(run_dir, execution_id, wave)
            if (authority["classification_id"], authority["dispatch_id"], wave["combined_evidence"]) != (
                classification_id, dispatch_id, evidence.strip()
            ):
                raise ExecutionError("EXECUTION_STATE_INVALID", "failed wave retry changed identity")
            if coordinator.get("active_wave") == wave_id:
                coordinator["active_wave"] = None
                coordinator["status"] = "repair_required"
                _save_coordinator(run_dir, execution_id, coordinator)
            return wave
        scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure" / "scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        from repair_control import RepairControlError, integrated_wave_authority
        try:
            authority = integrated_wave_authority(run_dir, execution_id, classification_id, dispatch_id)
        except RepairControlError as error:
            raise ExecutionError("REPLAN_REQUIRED", "failed wave lacks canonical repair authority") from error
        if (
            coordinator.get("active_wave") != wave_id
            or authority["integration_commit"] != wave.get("integration_head")
            or coordinator["integration_head"] != wave.get("integration_head")
        ):
            raise ExecutionError("WORKTREE_CONFLICT", "failed wave is not the active integration tip")
        _reject_sensitive_evidence(evidence)
        failure = {
            "schema": "agentic-sdlc/wave-failure-v1", "wave_id": wave_id,
            "integration_head": wave["integration_head"], "authority": authority,
            "evidence": evidence.strip(),
        }
        if authority["classification"] == "PLAN_DEFECT":
            from workflow_validation import failed_wave_receipt
            failure["validation_failure"] = _impact("plan repair needs exact failed producer evidence",
                failed_wave_receipt, run_dir, execution_id, wave_id)
        failure["digest"] = sha256_json(failure)
        return _complete_wave_locked(run_dir, execution_id, wave_id, evidence, failure=failure)


def _wave_satisfied(run_dir, execution_id, coordinator, wave_id):
    wave = read_json(wave_path(run_dir, execution_id, wave_id))
    if wave.get("status") == "done":
        from workflow_validation import verify_recorded_wave
        _impact("historical wave proof is invalid", verify_recorded_wave, run_dir, execution_id, wave, coordinator)
        return True
    if wave.get("status") == "superseded":
        from workflow_reconcile import validate_retained_wave
        validate_retained_wave(run_dir, execution_id, wave)
        return not wave.get("active_task_ids") and not wave.get("integrated_task_ids")
    if wave.get("status") != "failed":
        return False
    _validated_wave_failure(run_dir, execution_id, wave)
    resolution = wave.get("failure_resolution")
    if resolution is None:
        return False
    unsigned = dict(resolution)
    digest = unsigned.pop("digest", None)
    correcting_id = resolution.get("corrective_wave")
    if (
        digest != sha256_json(unsigned)
        or resolution.get("schema") != "agentic-sdlc/wave-resolution-v1"
        or resolution.get("failed_digest") != wave["combined_failure"]["digest"]
        or correcting_id not in coordinator["wave_ids"]
        or coordinator["wave_ids"].index(correcting_id) <= coordinator["wave_ids"].index(wave_id)
    ):
        raise ExecutionError("EXECUTION_STATE_INVALID", "wave resolution identity is invalid")
    correcting = read_json(wave_path(run_dir, execution_id, correcting_id))
    expected = _resolution_record(run_dir, execution_id, wave, correcting)
    if resolution != expected:
        raise ExecutionError("EXECUTION_STATE_INVALID", "wave resolution proof drifted")
    return True


def _resolution_record(run_dir, execution_id, failed, correcting):
    if correcting.get("status") != "done" or failed["wave_id"] not in correcting.get("corrects", []):
        raise ExecutionError("INTEGRATION_VALIDATION_FAILED", "corrective wave is not validated")
    authority = _repair_authority(run_dir, execution_id, correcting["repair_authority"])
    failed_authority = _validated_wave_failure(run_dir, execution_id, failed)
    if any(authority[key] != failed_authority[key] for key in ("blocker_key", "oracle")):
        raise ExecutionError("INTEGRATION_VALIDATION_FAILED", "correction does not cover failed oracle")
    proofs = {}
    coordinator = _load_coordinator(run_dir, execution_id)
    repository = Path(coordinator["integration_worktree"])
    if not repository.exists():
        repository = Path(coordinator["project_root"])
    if (
        not _is_ancestor(repository, failed["integration_head"], correcting["integration_head"])
        or not _is_ancestor(repository, correcting["integration_head"], coordinator["integration_head"])
    ):
        raise ExecutionError("INTEGRATION_VALIDATION_FAILED", "corrective integration ancestry drifted")
    for task_id in correcting["task_ids"]:
        assignment = read_json(assignment_path(run_dir, execution_id, correcting["wave_id"], task_id))
        result = read_json(result_path(run_dir, execution_id, correcting["wave_id"], task_id))
        _validate_assignment_record(assignment)
        _validate_result_record(result, assignment)
        if not _is_ancestor(repository, result["head"], correcting["integration_head"]):
            raise ExecutionError("INTEGRATION_VALIDATION_FAILED", "corrective task is not integrated")
        if assignment.get("diagnosis_id") != authority["diagnosis_id"] or assignment.get("regression_oracle") != authority["oracle"]:
            raise ExecutionError("INTEGRATION_VALIDATION_FAILED", "corrective result has a foreign oracle")
        proofs[task_id] = result["result_digest"]
    value = {
        "schema": "agentic-sdlc/wave-resolution-v1", "failed_digest": failed["combined_failure"]["digest"],
        "corrective_wave": correcting["wave_id"], "integration_head": correcting["integration_head"],
        "authority": authority, "result_digests": proofs, "combined_evidence": correcting["combined_evidence"],
    }
    if failed_authority["classification"] == "PLAN_DEFECT":
        from workflow_validation import verify_plan_revision_chain
        value["validation_review_sha256s"] = _impact("plan repair review chain is invalid",
            verify_plan_revision_chain, run_dir, execution_id, coordinator, failed, correcting)
    value["digest"] = sha256_json(value)
    return value


def _resolve_corrected_waves(run_dir, execution_id, coordinator, wave):
    for failed_id in wave.get("corrects", []):
        failed_path = wave_path(run_dir, execution_id, failed_id)
        failed = read_json(failed_path)
        value = _resolution_record(run_dir, execution_id, failed, wave)
        if failed.get("failure_resolution") not in (None, value):
            raise ExecutionError("EXECUTION_STATE_INVALID", "failed wave already has another resolution")
        failed["failure_resolution"] = value
        write_json_atomic(failed_path, failed)


def _require_resolved_failures(run_dir, execution_id, coordinator):
    for item in coordinator["wave_ids"]:
        wave = read_json(wave_path(run_dir, execution_id, item))
        if wave.get("combined_failure") and not _wave_satisfied(run_dir, execution_id, coordinator, item):
            raise ExecutionError("PROMOTION_BLOCKED", "feature has an unresolved failed wave")


def _is_ancestor(cwd: Path, ancestor: str, descendant: str) -> bool:
    result = _run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        cwd,
        "verify ancestry",
        check=False,
    )
    return result.returncode == 0


def _cleanup_internal_resource(
    *,
    run_dir: Path,
    coordinator: dict[str, Any],
    repo: Path,
    kind: str,
    worktree: Path,
    branch_name: str,
    expected_tip: str,
    reachable_tip: str,
) -> bool:
    from workflow_validation import require_quiescent
    require_quiescent(run_dir, coordinator["execution_id"])
    registration = worktrees(repo).get(worktree.resolve())
    path_present = os.path.lexists(worktree)
    ref = f"refs/heads/{branch_name}"
    branch_result = _run(
        ["git", "rev-parse", "--verify", ref],
        repo,
        "read cleanup branch",
        check=False,
    )
    if branch_result.returncode != 0:
        if registration is not None or path_present:
            return False
        _interop(
            f"{kind} resource release",
            record_outer_resource,
            run_dir,
            Path(str(coordinator["selected_project_root"])),
            kind=kind,
            path=worktree,
            branch=branch_name,
            state="absent",
        )
        return True
    branch_tip = branch_result.stdout.strip()
    if branch_tip != expected_tip or not _is_ancestor(
        repo, expected_tip, reachable_tip
    ):
        return False
    if path_present and registration is None:
        return False
    if registration is not None:
        if (
            not worktree.is_dir()
            or worktree.is_symlink()
            or registration.get("branch") != ref
            or git_common_dir(worktree) != git_common_dir(repo)
            or head(worktree) != expected_tip
            or not clean(worktree)
        ):
            return False
        git(
            repo,
            ["worktree", "unlock", str(worktree)],
            f"unlock {kind}",
            check=False,
        )
        removal = _run(
            ["git", "worktree", "remove", str(worktree)],
            repo,
            f"remove {kind} worktree",
            check=False,
        )
        if removal.returncode != 0:
            return False
    deletion = _run(
        ["git", "update-ref", "-d", ref, expected_tip],
        repo,
        f"delete exact {kind} branch tip",
        check=False,
    )
    if deletion.returncode != 0:
        return False
    if (
        os.path.lexists(worktree)
        or worktree.resolve() in worktrees(repo)
        or local_branch_exists(repo, branch_name)
    ):
        return False
    _interop(
        f"{kind} resource release",
        record_outer_resource,
        run_dir,
        Path(str(coordinator["selected_project_root"])),
        kind=kind,
        path=worktree,
        branch=branch_name,
        state="absent",
    )
    return True


def seal_feature(
    run_dir: Path, execution_id: str, evidence: str, message: str,
    issue_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Seal final integration-only changes before project-branch promotion."""

    with _execution_transition_lock(run_dir, execution_id):
        return _seal_feature_locked(run_dir, execution_id, evidence, message, issue_evidence)


def finalize_candidate(run_dir: Path, execution_id: str, evidence: str, message: str,
                       issue_evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    """Freeze a factory candidate for composition without sealing repair authority."""
    with _execution_transition_lock(run_dir, execution_id):
        return _seal_feature_locked(run_dir, execution_id, evidence, message, issue_evidence, finalize_only=True)


def _seal_feature_locked(
    run_dir: Path, execution_id: str, evidence: str, message: str,
    issue_evidence: dict[str, Any] | None = None,
    *, finalize_only: bool = False,
) -> dict[str, Any]:
    """Seal final integration-only changes before project-branch promotion."""

    if not evidence.strip():
        raise ExecutionError("PROMOTION_BLOCKED", "final evidence is empty")
    _reject_sensitive_evidence(evidence, message)
    coordinator = _load_coordinator(run_dir, execution_id)
    _prerequisite_work("require_gates_available", run_dir, execution_id)
    # Seal recovery adopts a journaled commit completed before the state
    # write; this function's own reconciliation below owns the HEAD binding.
    _verify_execution_objective_impact(run_dir, execution_id, coordinator, strict_head=False)
    _require_resolved_failures(run_dir, execution_id, coordinator)
    from workflow_completed_test_revision import require_final_validation as require_completed_test_validation
    require_completed_test_validation(run_dir, execution_id, coordinator)
    if coordinator.get("authoring_checkpoints"):
        from workflow_validation import verify
        verify(run_dir, execution_id, None)
    from workflow_issue_resolution import seal_evidence, objective_context
    normalized_issues = seal_evidence(run_dir, issue_evidence)
    if finalize_only:
        if coordinator.get("factory_epoch") is None:
            raise ExecutionError("PROMOTION_BLOCKED", "candidate finalization requires factory execution")
        from workflow_composition import require_candidate_mutable
        require_candidate_mutable(run_dir, execution_id)
    if coordinator["status"] == "sealed":
        if coordinator.get("issue_evidence") != normalized_issues:
            raise ExecutionError("PROMOTION_BLOCKED", "sealed issue evidence changed")
        integration = Path(coordinator["integration_worktree"])
        if head(integration) != coordinator["integration_head"] or not clean(
            integration
        ):
            raise ExecutionError("WORKTREE_CONFLICT", "sealed feature tip drifted")
        return coordinator
    if coordinator["status"] != "integrated":
        raise ExecutionError("PROMOTION_BLOCKED", "feature is not fully integrated")
    if coordinator.get("factory_epoch") is not None and not finalize_only:
        from workflow_composition import finalized_candidate, proof
        finalized_candidate(run_dir, execution_id, coordinator)
        composed = proof(run_dir, execution_id)
        if composed["intent"]["candidate_head"] != coordinator["integration_head"]:
            raise ExecutionError("PROMOTION_BLOCKED", "composition belongs to another candidate")
        if coordinator.get("issue_evidence") != normalized_issues:
            raise ExecutionError("PROMOTION_BLOCKED", "finalized issue evidence changed")
        coordinator["status"] = "sealed"
        coordinator["final_evidence"] = evidence.strip()
        _save_coordinator(run_dir, execution_id, coordinator)
        append_journal(journal_path(run_dir, execution_id, "coordinator"),
                       {"event": "feature_sealed", "head": coordinator["integration_head"]})
        return coordinator
    integration = Path(coordinator["integration_worktree"])
    recorded_head = coordinator["integration_head"]
    current_head = head(integration)
    coordinator_journal = journal_path(run_dir, execution_id, "coordinator")
    if current_head != recorded_head:
        parents = git(
            integration,
            ["rev-list", "--parents", "-n", "1", current_head],
            "inspect interrupted final seal",
        ).split()
        if (
            not clean(integration)
            or len(parents) != 2
            or parents[1] != recorded_head
            or not _journal_has_intent(
                coordinator_journal, "feature_seal_intent", recorded_head, message
            )
        ):
            raise ExecutionError(
                "WORKTREE_CONFLICT", "integration HEAD drifted before final seal"
            )
        _require_seal_message(integration, current_head, message)
        _verify_integration_commit(
            integration,
            recorded_head,
            current_head,
            str(coordinator["project_scope"]), run_dir,
        )
    elif not clean(integration):
        append_journal(
            coordinator_journal,
            {
                "event": "feature_seal_intent",
                "base": recorded_head,
                "message": message,
            },
        )
        git(integration, ["add", "-A"], "stage final feature changes")
        try:
            _verify_staged_integration(integration, str(coordinator["project_scope"]), run_dir)
            git(integration, ["commit", "--cleanup=whitespace", "-m", message], "commit final feature changes")
        except ExecutionError:
            git(
                integration,
                ["restore", "--staged", ":/"],
                "unstage final feature changes",
            )
            raise
        _require_seal_message(integration, head(integration), message)
    coordinator["integration_head"] = head(integration)
    coordinator["final_evidence"] = evidence.strip()
    if normalized_issues is not None:
        coordinator["issue_evidence"] = normalized_issues
        coordinator["issue_evidence_head"] = coordinator["integration_head"]
        coordinator["issue_objective_sha256"] = objective_context(run_dir)[2]["sha256"]
    if finalize_only:
        from workflow_factory import immutable
        from workflow_state import digest
        finalization = {"schema": "workflow/factory-finalization-v1", "execution_id": execution_id,
                        "head": coordinator["integration_head"], "plan_sha256": coordinator["plan_digest"],
                        "evidence": evidence.strip(), "issue_evidence": normalized_issues}
        reference = digest(finalization)
        immutable(run_dir / "factory/finalizations" / (reference + ".json"), finalization)
        coordinator["factory_finalization"] = reference
    else:
        coordinator["status"] = "sealed"
    _save_coordinator(run_dir, execution_id, coordinator)
    append_journal(
        journal_path(run_dir, execution_id, "coordinator"),
        {"event": "factory_candidate_finalized" if finalize_only else "feature_sealed",
         "head": coordinator["integration_head"]},
    )
    return coordinator


def promote_feature(run_dir: Path, execution_id: str, evidence: str) -> dict[str, Any]:
    from workflow_hq import require_execution_ready
    require_execution_ready(run_dir)
    if not evidence.strip():
        raise ExecutionError("PROMOTION_BLOCKED", "final evidence is empty")
    coordinator = _load_coordinator(run_dir, execution_id)
    _prerequisite_work("require_gates_available", run_dir, execution_id)
    _require_resolved_failures(run_dir, execution_id, coordinator)
    from workflow_revision_retirement import retire_sealed_revision_workers
    retire_sealed_revision_workers(run_dir, execution_id, verify_only=True)
    _impact(
        "objective impact execution basis is stale",
        verify_objective_impact_execution,
        run_dir,
        execution_id,
        str(coordinator.get("plan_digest") or ""),
        Path(str(coordinator["selected_project_root"])),
    )
    if coordinator.get("delivery_mode") == "feature":
        integration = Path(coordinator["integration_worktree"])
        if coordinator["status"] not in {"sealed", "done"}:
            raise ExecutionError("PROMOTION_BLOCKED", "feature checkout is not sealed")
        if (not clean(integration) or head(integration) != coordinator["integration_head"]
                or branch(integration) != coordinator["integration_branch"]):
            raise ExecutionError("PROMOTION_BLOCKED", "verified feature checkout drifted")
        if any(not _wave_satisfied(run_dir, execution_id, coordinator, wave_id)
               for wave_id in coordinator["wave_ids"]):
            raise ExecutionError("CLEANUP_BLOCKED", "worker resources are not reconciled")
        retained = _retained_worker_inventory(run_dir, execution_id)
        coordinator.update(status="done", promoted_head=coordinator["integration_head"],
                           delivered_checkout=str(integration), promotion_evidence=evidence.strip(),
                           delivery_result="feature-checkout", cleanup_retained=retained)
        _save_coordinator(run_dir, execution_id, coordinator)
        return coordinator
    if coordinator["status"] in {"promoted", "cleanup", "done"}:
        promoted_head = coordinator.get("promoted_head")
        if not isinstance(promoted_head, str):
            raise ExecutionError(
                "PROMOTION_BLOCKED", "promoted coordinator is missing its exact head"
            )
        _interop(
            "outer promotion reconciliation",
            reconcile_outer_promotion,
            run_dir,
            Path(str(coordinator["selected_project_root"])),
            promoted_head,
        )
    if coordinator["status"] == "done":
        return coordinator
    if coordinator["status"] not in {"sealed", "promoted", "cleanup"}:
        raise ExecutionError("PROMOTION_BLOCKED", "feature is not fully integrated")
    project = Path(coordinator["project_root"])
    integration = Path(coordinator["integration_worktree"])
    if coordinator["status"] == "sealed":
        if (
            not clean(integration)
            or head(integration) != coordinator["integration_head"]
        ):
            raise ExecutionError(
                "PROMOTION_BLOCKED", "integration worktree is not sealed"
            )
        project_branch = branch(project)
        project_head = head(project)
        if project_branch != coordinator["base_branch"] or not clean(project):
            raise ExecutionError(
                "PROMOTION_BLOCKED", "project branch moved or is dirty"
            )
        promotion_base, promotion_head = coordinator["base_head"], coordinator["integration_head"]
        composition = None
        if coordinator.get("factory_epoch") is not None:
            from workflow_composition import promotion_target
            composition = promotion_target(run_dir, execution_id, coordinator)
            promotion_base = composition["intent"]["outer_head"]
            promotion_head = composition["receipt"]["head"]
        if project_head not in {promotion_base, promotion_head}:
            raise ExecutionError(
                "PROMOTION_BLOCKED", "project HEAD is neither the base nor promoted tip"
            )
        if coordinator.get("promotion_source") not in {"managed-local", "implementation-local"}:
            try:
                verify_remote_default(
                    project,
                    expected_remote=str(coordinator["default_remote"]),
                    expected_branch=str(coordinator["default_branch"]),
                    expected_ref=str(coordinator["default_ref"]),
                    expected_head=str(coordinator["default_head"]),
                )
            except GitPromotionError as exc:
                raise ExecutionError("PROMOTION_BLOCKED", str(exc)) from exc
        append_journal(
            journal_path(run_dir, execution_id, "coordinator"),
            {
                "event": "promotion_intent",
                "base": promotion_base,
                "target": promotion_head,
            },
        )
        try:
            promote_ff_only(
                project,
                expected_branch=str(coordinator["base_branch"]),
                expected_base=str(promotion_base),
                target=str(promotion_head),
            )
        except GitPromotionError as exc:
            code = (
                "PROMOTION_FAILED"
                if head(project) == promotion_head
                else "PROMOTION_BLOCKED"
            )
            raise ExecutionError(code, str(exc)) from exc
        _interop(
            "outer promotion registration",
            record_outer_promotion,
            run_dir,
            Path(str(coordinator["selected_project_root"])),
            str(promotion_head),
        )
        coordinator["promoted_head"] = promotion_head
        if composition is not None:
            coordinator["composition"] = composition["reference"]
        coordinator["promotion_evidence"] = evidence.strip()
        coordinator["status"] = "promoted"
        _save_coordinator(run_dir, execution_id, coordinator)
    if (
        branch(project) != coordinator["base_branch"]
        or head(project) != coordinator["promoted_head"]
        or not clean(project)
    ):
        raise ExecutionError("PROMOTION_BLOCKED", "promoted project checkout drifted")
    coordinator["status"] = "cleanup"
    _save_coordinator(run_dir, execution_id, coordinator)
    append_journal(
        journal_path(run_dir, execution_id, "coordinator"),
        {
            "event": "integration_cleanup_intent",
            "branch": coordinator["integration_branch"],
            "head": coordinator["promoted_head"],
        },
    )
    retained: list[dict[str, str]] = []
    if not _cleanup_internal_resource(
        run_dir=run_dir,
        coordinator=coordinator,
        repo=project,
        kind="integration",
        worktree=integration,
        branch_name=str(coordinator["integration_branch"]),
        expected_tip=str(coordinator["integration_head"]),
        reachable_tip=str(coordinator["promoted_head"]),
    ):
        retained.append(
            {
                "kind": "integration",
                "branch": coordinator["integration_branch"],
                "path": str(integration),
            }
        )
    coordinator["cleanup_retained"] = retained + _retained_worker_inventory(run_dir, execution_id)
    if retained:
        _save_coordinator(run_dir, execution_id, coordinator)
        raise ExecutionError("CLEANUP_BLOCKED", "integration resources remain")
    coordinator["status"] = "done"
    _save_coordinator(run_dir, execution_id, coordinator)
    if read_json(run_dir / "run.json").get("shared_admission"):
        from workflow_projects import release_resources
        release_resources(run_dir, "worktrees", [f"{execution_id}/candidate/integration"])
    return coordinator


def describe_status(run_dir: Path, execution_id: str) -> dict[str, Any]:
    from workflow_timing import summary as timing_summary
    coordinator = _load_coordinator(run_dir, execution_id)
    worker_liveness: list[dict[str, object]] = []
    active_wave = coordinator.get("active_wave")
    if isinstance(active_wave, str):
        active_wave_path = wave_path(run_dir, execution_id, active_wave)
        if active_wave_path.exists():
            active_wave_record = read_json(active_wave_path)
            for task_id in active_wave_record.get("task_ids", []):
                record_path = task_path(run_dir, execution_id, active_wave, task_id)
                if not record_path.exists():
                    continue
                task_record = read_json(record_path)
                worker_liveness.append(
                    {
                        "task_id": task_id,
                        "status": task_record.get("status"),
                        "attempt": task_record.get("attempt"),
                        "dispatched_at": task_record.get("dispatched_at"),
                        "worker_started_at": task_record.get("worker_started_at"),
                        "last_heartbeat_at": task_record.get("last_heartbeat_at"),
                        "heartbeat_sequence": task_record.get(
                            "heartbeat_sequence"
                        ),
                        "heartbeat_phase": task_record.get("heartbeat_phase"),
                    }
                )
    return {
        "execution_id": execution_id,
        "status": coordinator["status"],
        "base_branch": coordinator["base_branch"],
        "base_head": coordinator["base_head"],
        "integration_branch": coordinator["integration_branch"],
        "integration_worktree": coordinator["integration_worktree"],
        "integration_head": coordinator["integration_head"],
        "active_wave": coordinator["active_wave"],
        "wave_ids": coordinator["wave_ids"],
        "promoted_head": coordinator["promoted_head"],
        "cleanup_retained": coordinator["cleanup_retained"],
        "worker_liveness": worker_liveness,
        "timing": timing_summary(run_dir, coordinator, worker_liveness),
        "failed_waves": [
            {"wave_id": item, "failure": wave.get("combined_failure"),
             "resolution": wave.get("failure_resolution")}
            for item in coordinator["wave_ids"]
            if (wave := read_json(wave_path(run_dir, execution_id, item))).get("combined_failure")
        ],
    }


@contextmanager
def _worker_liveness_lock(run_dir, execution_id=None):
    """Wait for acquisition only; body errors and cancellation never retry."""
    from contextlib import ExitStack
    import time
    from workflow_state import lock, WorkflowError
    with ExitStack() as acquired:
        while True:
            try:
                acquired.enter_context(lock(Path(run_dir).parent) if execution_id is None
                                       else _execution_transition_lock(Path(run_dir), execution_id))
                break
            except (WorkflowError, ExecutionError) as error:
                if error.code != "WORKFLOW_BUSY":
                    raise
                time.sleep(.05)
        yield


def _serialized_transition(function):
    """Share objective fences and Git transitions under the same owner lock."""
    from functools import wraps
    @wraps(function)
    def serialized(run_dir, *args, **kwargs):
        from workflow_state import lock, WorkflowError
        from workflow_timing import measure, scope, flush
        try:
            # Worker ownership, fences and scope are checked after acquisition.
            # A valid peer admission can exceed one lock-attempt window without
            # making a worker's start, recovery claim or heartbeat an execution failure.
            from contextlib import nullcontext
            execution = args[0] if args else kwargs.get("execution_id")
            owner_lock = (nullcontext() if function.__name__ == "complete_wave" else
                          _worker_liveness_lock(run_dir, execution)
                          if function.__name__ in {"start_task", "heartbeat_task", "recover_task"}
                          else lock(Path(run_dir).parent))
            with scope(Path(run_dir)), owner_lock:
                if function.__name__ != "complete_wave":
                    from workflow_author_operations import guard_mutation
                    name = function.__name__
                    selected = args[1] if name == "prepare_execution" and len(args) > 1 else execution
                    action = ("heartbeat" if name == "heartbeat_task" else
                              "authoring" if name == "seal_tdd_base" else
                              "plan" if name == "replan_future" else
                              "composition" if name in {"integrate_wave", "fail_wave", "seal_feature", "promote_feature"}
                              else "admission")
                    target = ((selected, args[1], args[2]) if name in
                              {"arm_task", "start_task", "heartbeat_task", "recover_task", "requeue_task", "finish_task", "admit_task"}
                              and len(args) >= 3 else selected)
                    guard_mutation(Path(run_dir), action, target)
                try:
                    from workflow_statistics import safe_clock, safe_record
                    started = safe_clock()
                except Exception:
                    safe_record, started = None, None
                stages = {"prepare_execution": "preparation", "prepare_wave": "preparation",
                          "refill_wave": "admission", "admit_task": "admission", "arm_task": "launch",
                          "start_task": "launch", "integrate_wave": "integration", "complete_wave": "cleanup",
                          "promote_feature": "cleanup", "recover_task": "repair", "replan_future": "repair"}
                stage = stages.get(function.__name__)
                if stage is None:
                    result = function(run_dir, *args, **kwargs)
                else:
                    with measure(Path(run_dir), stage):
                        result = function(run_dir, *args, **kwargs)
                flush()
                deferred = isinstance(result, _ResourceDeferral)
                if function.__name__ != "heartbeat_task" and not deferred and safe_record is not None:
                    try:
                        safe_record(Path(run_dir), function.__name__, started=started)
                    except Exception:
                        pass  # Observations cannot reverse a successful transition.
                return [] if deferred else result
        except WorkflowError as error:
            raise ExecutionError(error.code, str(error)) from error
    return serialized


# The preparation signature has project_root before execution_id; forwarding the
# second positional argument unchanged preserves the public helper contract.
for _transition_name in (
    "prepare_execution", "prepare_wave", "refill_wave", "admit_task", "arm_task",
    "start_task", "heartbeat_task", "recover_task", "requeue_task", "finish_task",
    "integrate_wave", "complete_wave", "fail_wave", "seal_tdd_base", "seal_feature",
    "promote_feature", "replan_future",
):
    globals()[_transition_name] = _serialized_transition(globals()[_transition_name])
