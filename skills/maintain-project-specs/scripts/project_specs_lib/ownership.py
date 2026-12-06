"""Neutral publication leases and explicit immutable retirement dispositions.

This reader never loads a workflow engine or discovers private run history.
Only the original workflow owner may prove and retire its binding once.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .contracts import ProjectSpecError, _read_file, _run_git, digest

BINDING_SCHEMA = "workflow/spec-publication-owner-v1"
RETIREMENT_SCHEMA = "maintain-project-specs/retired-binding-v1"


def paths(project: Path) -> tuple[Path, Path]:
    root = Path(_run_git(project, "rev-parse", "--show-toplevel"))
    common = Path(_run_git(project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    key = digest(project.relative_to(root).as_posix().encode())
    directory = common / "workflow-spec-publication"
    return directory / (key + ".json"), directory / (key + ".retired.json")


def _read(path: Path):
    if path != path.resolve():
        raise ProjectSpecError("UNSAFE_SPEC", "publication binding path is aliased")
    if not path.exists() and not path.is_symlink():
        return None
    for parent in path.parents:
        info = parent.stat()
        if info.st_uid not in {0, os.getuid()} or info.st_mode & 0o022 and not (
            info.st_uid == 0 and info.st_mode & stat.S_ISVTX
        ):
            raise ProjectSpecError("UNSAFE_SPEC", "publication binding ancestry is unsafe")
    raw = _read_file(path, "publication binding", max_bytes=1024 * 1024)[0]
    if stat.S_IMODE(path.stat().st_mode) != 0o600:
        raise ProjectSpecError("UNSAFE_SPEC", "publication binding must remain private")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result
    try:
        value = json.loads(raw, object_pairs_hook=unique,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite")))
    except (ValueError, UnicodeError, RecursionError) as error:
        raise ProjectSpecError("SPEC_CONFLICT", "publication binding JSON is invalid") from error
    if type(value) is not dict:
        raise ProjectSpecError("SPEC_CONFLICT", "publication binding must be an object")
    return raw, value


@dataclass(frozen=True)
class Ownership:
    kind: str
    binding: bytes | None
    retirement: bytes | None
    native: str | None = None


def _same_retired_scope(project: Path, recorded: object, common: Path) -> bool:
    """Authenticate a checkout relocation without rewriting retirement history."""
    if not isinstance(recorded, str) or not Path(recorded).is_absolute():
        return False
    if recorded == str(project):
        return True
    try:
        registry = _run_git(project, "worktree", "list", "--porcelain", "-z")
        entries = [row.split("\0") for row in registry.split("\0\0") if row]
        if not entries or any(not row[0].startswith("worktree ") for row in entries):
            return False
        roots = [Path(row[0][9:]) for row in entries]
        if len(roots) != len(set(roots)) or "bare" in entries[0]:
            return False
        scopes = []
        identities = []
        for selected in (project, Path(recorded)):
            if selected != selected.resolve(strict=True):
                return False
            identity = _run_git(selected, "rev-parse", "--path-format=absolute",
                                "--show-toplevel", "--git-dir", "--git-common-dir")
            root, gitdir, shared = map(Path, identity.splitlines())
            if (root not in roots or shared != common or root != root.resolve()
                    or gitdir != gitdir.resolve()):
                return False
            marker = root / ".git"
            if marker.is_symlink():
                return False
            if gitdir == common:
                if root != roots[0]:
                    return False
            else:
                if gitdir.parent != common / "worktrees":
                    return False
                backlink = _read_file(gitdir / "gitdir", "worktree registration", max_bytes=8192)[0]
                if (gitdir / os.fsdecode(backlink).strip()).resolve() != marker:
                    return False
            scopes.append(selected.relative_to(root))
            identities.append((selected, identity))
        return (scopes[0] == scopes[1]
                and registry == _run_git(project, "worktree", "list", "--porcelain", "-z")
                and all(identity == _run_git(selected, "rev-parse", "--path-format=absolute",
                                            "--show-toplevel", "--git-dir", "--git-common-dir")
                        for selected, identity in identities))
    except (OSError, ValueError, ProjectSpecError):
        return False


def snapshot(project: Path) -> Ownership:
    binding_path, retirement_path = paths(project)
    binding, retirement = _read(binding_path), _read(retirement_path)
    if binding is None:
        if retirement is not None:
            raise ProjectSpecError("SPEC_CONFLICT", "retired publication binding is missing")
        return Ownership("ordinary", None, None)
    raw, owner = binding
    if (set(owner) != {"schema", "run_dir", "execution_id", "selected_project", "owner"}
            or owner["schema"] != BINDING_SCHEMA
            or owner["owner"] not in {"implement", "agentic-sdlc"}
            or re.fullmatch(r"(?:FEAT|SLICE)-[0-9]{3,}", str(owner["execution_id"])) is None
            or any(not isinstance(owner[k], str) or not Path(owner[k]).is_absolute()
                   for k in ("run_dir", "selected_project"))):
        raise ProjectSpecError("SPEC_CONFLICT", "publication owner identity is invalid")
    if retirement is None:
        return Ownership("active", raw, None)
    retired_raw, record = retirement
    fields = {"schema", "status", "project_root", "git_common_dir", "binding_sha256",
              "binding", "migration_receipt_sha256", "migration_journal_sha256", "excluded_worker_sessions"}
    workers = record.get("excluded_worker_sessions")
    if (set(record) != fields or record["schema"] != RETIREMENT_SCHEMA
            or record["status"] != "retired"
            or not _same_retired_scope(project, record["project_root"], binding_path.parent.parent)
            or record["git_common_dir"] != str(binding_path.parent.parent)
            or record["binding"] != owner or record["binding_sha256"] != digest(raw)
            or any(re.fullmatch(r"[a-f0-9]{64}", str(record[k])) is None
                   for k in ("migration_receipt_sha256", "migration_journal_sha256"))
            or type(workers) is not list or len(workers) > 4096
            or any(not isinstance(v, str) or re.fullmatch(r"[a-f0-9]{64}", v) is None for v in workers)
            or workers != sorted(set(workers))):
        raise ProjectSpecError("SPEC_CONFLICT", "publication retirement differs from its original binding")
    # The neutral runtime is already loaded by the paired publisher's lifecycle
    # module. A native identity does not by itself prove a fresh root role.
    from . import lifecycle  # noqa: F401
    from agent_runtime import native_session_id
    native = native_session_id()
    if not native or hashlib.sha256(native.encode()).hexdigest() in workers:
        raise ProjectSpecError("SPEC_CONFLICT", "retained workers cannot inherit ordinary publication")
    return Ownership("retired", raw, retired_raw, native)


def check(project: Path, expected: Ownership) -> None:
    if snapshot(project) != expected:
        raise ProjectSpecError("CONCURRENT_MODIFICATION", "publication ownership changed during publication")
