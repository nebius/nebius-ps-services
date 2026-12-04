#!/usr/bin/env python3
"""Report current local workflow issues in native sessions; never launch work."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import sys


# fmt: off
# BEGIN shared runtime bootstrap
def _load_skill_support(group, anchor_file, declared_path, *, source_only=False):
    import hashlib as _hashlib
    import os as _os
    from pathlib import Path as _Path
    import stat as _stat
    import sys as _sys
    from types import ModuleType as _ModuleType

    def read_source(path):
        path = _Path(_os.path.abspath(path))
        for part in (*reversed(path.parents), path):
            metadata = part.lstat()
            if _stat.S_ISLNK(metadata.st_mode):
                if metadata.st_uid != 0 or part == path:
                    raise ImportError("shared runtime path contains an unsafe symlink")
                metadata = part.stat()
            if part != path:
                sticky = metadata.st_uid == 0 and metadata.st_mode & _stat.S_ISVTX
                if (not _stat.S_ISDIR(metadata.st_mode) or metadata.st_uid not in {0, _os.getuid()}
                        or metadata.st_mode & 0o022 and not sticky):
                    raise ImportError("unsafe shared runtime ancestry")
        path = path.resolve(strict=True)
        descriptor = _os.open(path.anchor, _os.O_RDONLY | _os.O_DIRECTORY)
        try:
            for part in path.parts[1:-1]:
                child = _os.open(part, _os.O_RDONLY | _os.O_DIRECTORY | _os.O_NOFOLLOW, dir_fd=descriptor)
                _os.close(descriptor)
                descriptor = child
                metadata = _os.fstat(descriptor)
                sticky = metadata.st_uid == 0 and metadata.st_mode & _stat.S_ISVTX
                if metadata.st_uid not in {0, _os.getuid()} or metadata.st_mode & 0o022 and not sticky:
                    raise ImportError("unsafe shared runtime ancestry")
            child = _os.open(path.name, _os.O_RDONLY | _os.O_NOFOLLOW | _os.O_NONBLOCK, dir_fd=descriptor)
            try:
                before = _os.fstat(child)
                if (not _stat.S_ISREG(before.st_mode) or before.st_uid != _os.getuid()
                        or before.st_mode & 0o022 or before.st_nlink != 1 or before.st_size > 1048576):
                    raise ImportError("unsafe shared runtime source")
                data = bytearray()
                while chunk := _os.read(child, min(65536, 1048577 - len(data))):
                    data.extend(chunk)
                    if len(data) > 1048576:
                        raise ImportError("shared runtime source exceeds size limit")
                after = _os.fstat(child)
                bound = _os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)
                def identity(value):
                    return (value.st_dev, value.st_ino, value.st_mode, value.st_uid,
                            value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
                if identity(before) != identity(after) or identity(after) != identity(bound):
                    raise ImportError("shared runtime source changed while reading")
                return bytes(data), identity(after)
            finally:
                _os.close(child)
        finally:
            _os.close(descriptor)

    anchor = _Path(_os.path.abspath(anchor_file))
    declared_paths = (declared_path,) if isinstance(declared_path, str) else declared_path
    candidates = []
    for declared in declared_paths:
        relative = _Path(declared)
        if tuple(anchor.parts[-len(relative.parts):]) == relative.parts:
            catalog = anchor.parents[len(relative.parts) - 1]
            candidates.append(("catalog", catalog, catalog / "global-context-management/scripts"))
    if not source_only:
        flat = anchor.parent.parent if anchor.parent.name == "lib" else anchor.parent
        candidates.append(("flat", flat, flat))
        agent = "codex" if _os.environ.get("CODEX_THREAD_ID") else _os.environ.get("SKILLS_AGENT", "codex")
        if agent not in {"codex", "claude"}:
            raise ImportError("SKILLS_AGENT must be codex or claude")
        key, default = ("CODEX_HOME", ".codex") if agent == "codex" else ("CLAUDE_CONFIG_DIR", ".claude")
        home = _Path(_os.environ.get(key, str(_Path.home() / default))).expanduser()
        if not home.is_absolute():
            raise ImportError("shared runtime home must be absolute")
        candidates.append(("flat", home / "hooks", home / "hooks"))
    for kind, root, support in candidates:
        loader_path = support / "trusted_runtime.py"
        if not loader_path.exists() and not loader_path.is_symlink():
            if ((kind == "catalog" and (support.exists() or support.is_symlink()))
                    or any((support / name).exists() or (support / name).is_symlink()
                           for name in ("agent_runtime.py", "hook_runtime.py", "task_state_permissions.py"))):
                raise ImportError("incomplete shared runtime bundle; reinstall current support")
            continue
        data, identity = read_source(loader_path)
        digest = _hashlib.sha256(data).hexdigest()
        cache_name = "_skills_trusted_runtime"
        loader = _sys.modules.get(cache_name)
        provenance = (str(loader_path), identity, digest)
        if cache_name in _sys.modules:
            if (type(loader) is not _ModuleType or getattr(loader, "_bootstrap_provenance", None) != provenance):
                raise ImportError("conflicting shared runtime loader")
        else:
            loader = _ModuleType(cache_name)
            loader.__file__ = str(loader_path)
            exec(compile(data, str(loader_path), "exec"), loader.__dict__)
            loader._bootstrap_provenance = provenance
            loader._read_source = read_source
            _sys.modules[cache_name] = loader
        return loader.load_support(group, anchor=(kind, root), source_only=source_only)
    raise ImportError("Shared skill runtime unavailable; install the complete current skill support")
# END shared runtime bootstrap
# fmt: on


_EVENTS = {"SessionStart", "UserPromptSubmit", "PreToolUse"}
_INTERVAL = 60
_MAX_AGE = 180
_ACTIONS = {
    "declared_hold": "Resolve the recorded hold through its authorized owner.",
    "budget_exhausted": "Review retained failures and the remaining scope; do not reset attempts.",
    "unknown_effects": "Reconcile the exact native invocation before any retry.",
    "check_failed": "Inspect the retained check result and fix its cause before recovery.",
    "review_failed": "Inspect the retained review before a scoped correction.",
    "runtime_restart_required": "Review the recorded runtime mismatch with the lead agent.",
    "recovery_pending": "Finish or reconcile the existing recovery publication.",
    "resource_wait": "Review the recorded resource or claim wait with the lead agent.",
    "coordinator_wait": "Review the recorded coordinator wait with the lead agent.",
    "observation_unavailable": "Restore current observation; missing evidence is not healthy state.",
    "coordinator_failed": "Inspect the retained failure before any restart.",
    "blocked": "Inspect the retained result and resolve the blocker through its owner.",
}
_UNAVAILABLE = "Local workflow issue report is unavailable or stale. Review current state with the lead agent; no work was launched."


def _strict_json(raw):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError("duplicate report field")
            value[key] = item
        return value

    def invalid(_value):
        raise ValueError("nonfinite report value")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)


def _private_path(path, root, *, directory=False):
    if not path.is_relative_to(root):
        raise ValueError("report path is outside private state")
    for part in (root, *reversed(path.relative_to(root).parents)):
        candidate = part if part == root else root / part
        info = candidate.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise ValueError("report directory is not private")
    info = path.lstat()
    if (
        info.st_uid != os.getuid()
        or info.st_mode & 0o077
        or directory
        and not stat.S_ISDIR(info.st_mode)
        or not directory
        and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1)
    ):
        raise ValueError("report path is unsafe")


def _read_json(path, root, reader):
    _private_path(path, root)
    if path.stat().st_size > 256 * 1024:
        raise ValueError("report exceeds size limit")
    raw, identity = reader(path)
    # Enforce privacy on the held source read, not just the earlier path sample.
    if len(raw) > 256 * 1024 or identity[2] & 0o077:
        raise ValueError("report exceeds its size or privacy bound")
    return _strict_json(raw)


def _project(cwd, reader):
    root = Path(
        os.environ.get(
            "LOCAL_WORKFLOW_STATE_HOME",
            str(Path.home() / ".local/state/agent-workflows"),
        )
    ).expanduser()
    if not root.is_absolute() or root != root.resolve():
        raise ValueError("invalid project registry")
    location = Path(cwd).resolve(strict=True)
    for index, candidate in enumerate((location, *location.parents)):
        if index >= 64:
            raise ValueError("project ancestry exceeds limit")
        key = hashlib.sha256(os.fsencode(str(candidate))).hexdigest()
        pointer = root / "projects" / key / "current.json"
        if not pointer.exists() and not pointer.is_symlink():
            continue
        value = _read_json(pointer, root, reader)
        identifier = value.get("objective_id") if type(value) is dict else None
        if not isinstance(identifier, str) or not re.fullmatch(
            r"[a-f0-9]{64}", identifier
        ):
            raise ValueError("invalid project registry identity")
        directory = pointer.parent / "objectives" / identifier
        config = _read_json(directory / "project.json", root, reader)
        if (
            type(config) is not dict
            or config.get("schema") != "local-workflow/project-v1"
            or config.get("host") not in {"codex", "claude"}
            or config.get("project_root") != str(candidate)
            or config.get("project_id") != identifier
        ):
            raise ValueError("project registry binding differs")
        # Retained SDLC registrations are historical, not current observations.
        # Stop at the nearest binding without reading its watcher or an ancestor.
        if config.get("profile") == "sdlc":
            return None
        # Reporting is host-neutral; this does not grant the reading host ownership.
        return root, directory, identifier
    return None


def _timestamp(value, now):
    return type(value) in {int, float} and 0 <= now - value <= _MAX_AGE


def _safe_id(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value
    ):
        raise ValueError("invalid issue identifier")
    # Arbitrary user-defined IDs can themselves contain secrets or private names.
    # Emit familiar numbered workflow IDs, otherwise only a stable opaque reference.
    if re.fullmatch(r"(?:SLICE|TASK|WAVE|REQ|FEAT|S|T)-?[0-9]{1,6}", value):
        return value
    return "ref-" + hashlib.sha256(value.encode()).hexdigest()[:12]


def _message(value, now):
    if (
        type(value) is not dict
        or value.get("schema") != "local-workflow/watcher-v1"
        or value.get("status") not in {"watching", "stopped"}
        or value.get("project_state")
        not in {
            "active",
            "blocked",
            "interrupted",
            "paused",
            "cancelled",
            "completed",
            "cancelling",
        }
        or not _timestamp(value.get("observed_at"), now)
    ):
        raise ValueError("watcher observation is unavailable or stale")
    report = value.get("report")
    if (
        type(report) is not dict
        or set(report)
        != {"issues", "issue_count", "dependencies", "coverage", "observed_at"}
        or not _timestamp(report.get("observed_at"), now)
    ):
        raise ValueError("invalid issue report")
    issues, coverage, dependencies = (
        report["issues"],
        report["coverage"],
        report["dependencies"],
    )
    if (
        type(issues) is not list
        or len(issues) > 256
        or type(report["issue_count"]) is not int
        or report["issue_count"] != len(issues)
        or type(coverage) is not dict
        or set(coverage) != {"atomic_across_runs", "runs", "complete"}
        or coverage["atomic_across_runs"] is not False
        or type(coverage["complete"]) is not bool
        or type(coverage["runs"]) is not list
        or len(coverage["runs"]) > 256
        or type(dependencies) is not list
        or len(dependencies) > 256
    ):
        raise ValueError("invalid report coverage")
    partial = not coverage["complete"]
    for row in coverage["runs"]:
        if type(row) is not dict or row.get("status") not in {
            "observed",
            "unavailable",
        }:
            raise ValueError("invalid coverage row")
        _safe_id(row.get("item_id"))
        if row["status"] == "observed":
            if set(row) != {"item_id", "status", "observed_at"} or not _timestamp(
                row["observed_at"], now
            ):
                raise ValueError("coverage is stale")
        elif set(row) != {"item_id", "status"}:
            raise ValueError("invalid unavailable coverage")
        partial |= row["status"] != "observed"
    for row in dependencies:
        if (
            type(row) is not dict
            or set(row) != {"item_id", "waiting_on"}
            or type(row["waiting_on"]) is not list
            or len(row["waiting_on"]) > 256
        ):
            raise ValueError("invalid dependency row")
        _safe_id(row["item_id"])
        for identifier in row["waiting_on"]:
            _safe_id(identifier)
    lines, seen = [], set()
    for issue in issues:
        allowed = {
            "id",
            "category",
            "next_action",
            "item_id",
            "task_id",
            "scope",
            "attempt",
            "max_attempts",
            "remaining_attempts",
        }
        if (
            type(issue) is not dict
            or not {"id", "category", "next_action"} <= issue.keys()
            or not issue.keys() <= allowed
        ):
            raise ValueError("invalid issue fields")
        category, identifier = issue["category"], issue["id"]
        if (
            not isinstance(category, str)
            or category not in _ACTIONS
            or not isinstance(identifier, str)
            or not re.fullmatch(r"[a-f0-9]{64}", identifier)
            or identifier in seen
            or not isinstance(issue["next_action"], str)
            or len(issue["next_action"]) > 512
        ):
            raise ValueError("invalid issue category or identity")
        seen.add(identifier)
        # Never render the stored action, even if a previous producer validated it.
        labels = [
            _safe_id(issue[key]) for key in ("item_id", "task_id") if key in issue
        ]
        if "scope" in issue and issue["scope"] not in {
            "project",
            "coordinator",
            "watcher",
        }:
            raise ValueError("invalid issue scope")
        attempts = {
            key
            for key in issue
            if key in {"attempt", "max_attempts", "remaining_attempts"}
        }
        if attempts and (
            len(attempts) != 3
            or any(
                type(issue[key]) is not int or not 0 <= issue[key] <= 10000
                for key in attempts
            )
            or issue["attempt"] > issue["max_attempts"]
            or issue["remaining_attempts"] != issue["max_attempts"] - issue["attempt"]
        ):
            raise ValueError("invalid remaining attempts")
        if len(lines) < 8:
            lines.append(
                f"- {' / '.join(labels) or 'Project'}: {category}. {_ACTIONS[category]}"
            )
    if not issues and not partial:
        return None
    header = f"Local workflow: {len(issues)} unresolved issue(s). Advisory observation; no work was launched."
    if partial:
        header += " Coverage is partial; unreadable state is not healthy state."
    if len(issues) > len(lines):
        lines.append(
            f"- {len(issues) - len(lines)} additional issues remain in current workflow status."
        )
    return "\n".join([header, *lines])


def _due(home, host, session, project, now, reader):
    if not home.is_absolute() or home != home.resolve(strict=True):
        raise ValueError("session report home is not canonical")
    for part in (home, *home.parents):
        info = part.lstat()
        sticky = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid not in {0, os.getuid()}
            or info.st_mode & 0o022
            and not sticky
        ):
            raise ValueError("session report home ancestry is unsafe")
    root = home / "hook-state"
    folder = root / "local-workflow-report"
    root.mkdir(mode=0o700, exist_ok=True)
    _private_path(root, root, directory=True)
    folder.mkdir(mode=0o700, exist_ok=True)
    _private_path(folder, root, directory=True)
    key = hashlib.sha256(json.dumps([host, session, project]).encode()).hexdigest()
    lock = folder / (key + ".lock")
    descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        _private_path(lock, root)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        path = folder / (key + ".json")
        if path.exists() or path.is_symlink():
            previous = _read_json(path, root, reader)
            last = previous.get("reported_at") if type(previous) is dict else None
            if type(last) not in {int, float} or not 0 <= last < 1e15:
                raise ValueError("invalid session report history")
            if 0 <= now - last < _INTERVAL:
                return False
        fd, temporary = tempfile.mkstemp(prefix=".report-", dir=folder)
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump({"reported_at": now}, stream)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return True
    finally:
        os.close(descriptor)


def report(payload):
    if (
        type(payload) is not dict
        or payload.get("hook_event_name") not in _EVENTS
        or os.environ.get("LOCAL_WORKFLOW_CHILD") == "1"
        or payload.get("agent_id")
        or payload.get("is_subagent")
    ):
        return {}
    cwd, session = payload.get("cwd"), payload.get("session_id")
    if (
        not isinstance(cwd, str)
        or len(cwd) > 4096
        or not Path(cwd).is_absolute()
        or not isinstance(session, str)
        or not 1 <= len(session) <= 256
    ):
        return {}
    support = _load_skill_support(
        "runtime", __file__, "worktree/assets/hooks/session_start_local_workflow.py"
    )
    runtime = support["agent_runtime"]
    host, now = runtime.agent_name(), time.time()
    reader = sys.modules["_skills_trusted_runtime"]._read_source
    selected = _project(cwd, reader)
    if selected is None:
        return {}
    root, directory, identifier = selected
    try:
        message = _message(_read_json(directory / "watcher.json", root, reader), now)
    except (OSError, ValueError, TypeError, KeyError, ImportError, RecursionError):
        message = _UNAVAILABLE
    if message is None or not _due(
        runtime.agent_home(host), host, session, identifier, now, reader
    ):
        return {}
    return {
        "systemMessage": message,
        "hookSpecificOutput": {
            "hookEventName": payload["hook_event_name"],
            "additionalContext": message,
        },
    }


def main():
    try:
        raw = sys.stdin.buffer.read(65537)
        if len(raw) > 65536:
            raise ValueError("hook input exceeds limit")
        result = report(_strict_json(raw))
    except (OSError, ValueError, TypeError, KeyError, ImportError, RecursionError):
        # No safe session/project history means no deduplicated reporting path.
        # Suppress output instead of warning on every tool event. Known-project
        # projection failures are reported through report() and _due() above.
        result = {}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
