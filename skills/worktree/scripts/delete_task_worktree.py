#!/usr/bin/env python3
"""Inspect the invoking task checkout, then delete it from a surviving primary."""

import argparse
import csv
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

from task_local_files import blockers
from task_merge_proof import merged_pull_request, origin_repo
from worktree_manager import (
    WorktreeError,
    _branch_head,
    _git,
    _git_bytes,
    _operation_in_progress,
    _remove_local_branch,
    _run,
    _run_bytes,
    discover_repository,
    interop_lock,
    list_worktrees,
    publication_guard,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "create-branch/scripts"))
from create_branch import task_worktree_path


@dataclass(frozen=True)
class Target:
    primary: str
    common: str
    root: str
    invocation: str
    survivor: str
    branch: str
    head: str
    gitdir: str
    root_identity: list
    gitdir_identity: list
    reflog_identity: list
    branch_config_sha256: str
    repo: str

    def token(self):
        return hashlib.sha256(
            json.dumps(asdict(self), sort_keys=True).encode()
        ).hexdigest()


class LocalFiles(WorktreeError):
    def __init__(self, paths, git_files, git_refs):
        message = "Save or move the listed local files, then run --delete again."
        if git_files or git_refs:
            message = "Preserve the listed local work and review the worktree-specific Git state before retrying."
        super().__init__(message)
        self.paths = paths
        self.git_files = git_files
        self.git_refs = git_refs


def identity(path):
    s = path.stat()
    return [
        s.st_dev,
        s.st_ino,
        getattr(s, "st_birthtime_ns", getattr(s, "st_birthtime", None)),
    ]


def reflog_identity(primary, branch):
    path = Path(
        _git(
            primary,
            "rev-parse",
            "--path-format=absolute",
            "--git-path",
            f"logs/refs/heads/{branch}",
        )
    )
    if not path.exists():
        return []
    if path.resolve() != path or not path.is_file():
        raise WorktreeError("The branch reflog identity is ambiguous.")
    info = path.stat()
    return [*identity(path), info.st_size, info.st_mtime_ns]


def common_dir(primary):
    return Path(
        _git(primary, "rev-parse", "--path-format=absolute", "--git-common-dir")
    ).resolve(strict=True)


def branch_config(primary, branch):
    result = _run_bytes(["git", "config", "--local", "--no-includes", "--null",
                         "--get-regexp", r"^branch\." + re.escape(branch) + r"\.[^.]+$"],
                        cwd=primary, allowed=(0, 1))
    return hashlib.sha256(result.stdout).hexdigest() if result.stdout else ""


def surviving_directory(primary, root, cwd):
    directory = primary / cwd.relative_to(root)
    if directory.is_dir() and directory.resolve() == directory:
        return directory
    return primary


def capture(cwd):
    primary, root = discover_repository(cwd)
    rows = list_worktrees(primary)
    row = next((r for r in rows if Path(r.path) == root), None)
    if (
        root == primary
        or not row
        or not row.branch
        or row.detached
        or row.locked is not None
        or row.prunable is not None
        or sum(r.branch == row.branch for r in rows) != 1
    ):
        raise WorktreeError(
            "--delete requires one healthy independent task worktree on its local branch."
        )
    parent = primary.with_name(primary.name + "-tasks")
    if parent.resolve() != parent or root != task_worktree_path(parent, row.branch):
        raise WorktreeError(
            "This checkout is outside the independent create-branch task location."
        )
    if (
        not (root / ".git").is_file()
        or (root / ".git").is_symlink()
        or _git(root, "symbolic-ref", "HEAD") != f"refs/heads/{row.branch}"
        or _run(
            ["git", "symbolic-ref", "-q", f"refs/heads/{row.branch}"],
            cwd=root,
            allowed=(0, 1),
        ).returncode
        == 0
        or _branch_head(primary, row.branch) != row.head
    ):
        raise WorktreeError("The linked checkout, branch or ref identity is ambiguous.")
    common = common_dir(primary)
    gitdir = Path(_git(root, "rev-parse", "--absolute-git-dir"))
    if (
        gitdir.parent != common / "worktrees"
        or gitdir.resolve(strict=True) != gitdir
        or common_dir(root) != common
        or origin_repo(root) != origin_repo(primary)
    ):
        raise WorktreeError("The task and primary repository identities disagree.")
    if _operation_in_progress(root) or any(
        os.path.lexists(gitdir / name)
        for name in (
            "index.lock",
            "HEAD.lock",
            "sequencer",
            "BISECT_START",
            "AUTO_MERGE",
        )
    ):
        raise WorktreeError("Finish the active Git operation in the task checkout.")
    if publication_guard(cwd=root, action="delete-task")["mode"] != "unmanaged":
        raise WorktreeError("Another workflow owns this task.")
    survivor = surviving_directory(primary, root, cwd)
    return Target(
        str(primary),
        str(common),
        str(root),
        str(cwd),
        str(survivor),
        row.branch,
        row.head,
        str(gitdir),
        identity(root),
        identity(gitdir),
        reflog_identity(primary, row.branch),
        branch_config(primary, row.branch),
        origin_repo(primary),
    )


def prove(target):
    return merged_pull_request(
        Path(target.primary), target.repo, target.branch, target.head
    )


def private_git_state(target):
    """Git removes this registration directory along with the checkout."""
    root, gitdir = Path(target.root), Path(target.gitdir)
    # Ask Git for the logical refs regardless of how their storage is laid out.
    raw = _git_bytes(
        root,
        "for-each-ref",
        "--format=%(refname)",
        "refs/worktree",
        "refs/bisect",
        "refs/rewritten",
    )
    refs = [os.fsdecode(ref) for ref in raw.split(b"\n") if ref]
    expected = {
        "HEAD",
        "ORIG_HEAD",
        "FETCH_HEAD",
        "COMMIT_EDITMSG",
        "index",
        "gitdir",
        "commondir",
        "logs/HEAD",
        *refs,
    }
    # The reftable backend uses a sentinel and a manifest of table files.
    # Unlisted files in its directory still belong in the operator's report.
    tables = gitdir / "reftable" / "tables.list"
    if (
        tables.resolve() == tables
        and tables.is_file()
        and _git(root, "rev-parse", "--show-ref-format") == "reftable"
    ):
        root_refs = _git_bytes(
            root, "for-each-ref", "--include-root-refs", "--format=%(refname)", "*"
        )
        refs.extend(
            os.fsdecode(ref)
            for ref in root_refs.split(b"\n")
            if ref and ref not in {b"HEAD", b"ORIG_HEAD", b"FETCH_HEAD"}
        )
        expected.update(("refs/heads", "reftable/tables.list"))
        for name in tables.read_bytes().split(b"\n"):
            if re.fullmatch(rb"0x[0-9a-f]+-0x[0-9a-f]+-[0-9a-f]+\.(?:ref|log)", name):
                expected.add("reftable/" + os.fsdecode(name))

    files = []

    def unreadable(error):
        raise WorktreeError(f"Could not inspect Git path: {error.filename}") from error

    for base, directories, entries in os.walk(
        gitdir, onerror=unreadable, followlinks=False
    ):
        for name in list(directories):
            path = Path(base) / name
            # Preserve an unfamiliar subtree as a whole (for example, a
            # nested repository). Only walk Git's normal storage trees.
            unknown = Path(base) == gitdir and name not in {"refs", "logs", "reftable"}
            if unknown or path.is_symlink() or path.is_mount():
                directories.remove(name)
                files.append(str(path))
        for name in entries:
            path = Path(base) / name
            if (
                str(path.relative_to(gitdir)) not in expected
                or path.is_symlink()
                or not path.is_file()
            ):
                files.append(str(path))
    return sorted(files), sorted(refs)


def check_files(target):
    paths = blockers(Path(target.root))
    git_files, git_refs = private_git_state(target)
    if paths or git_files or git_refs:
        raise LocalFiles(paths, git_files, git_refs)


def inspect(cwd):
    target = capture(cwd)
    check_files(target)
    proof = prove(target)
    return {**asdict(target), **proof, "token": target.token(), "status": "ready"}


def journal_path(primary, token):
    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise WorktreeError("Invalid cleanup operation token.")
    directory = common_dir(primary) / "task-worktree-deletions"
    if directory.exists():
        info = directory.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise WorktreeError(
                "Cleanup journal directory has unsafe ownership or permissions."
            )
    return directory / (token + ".json")


def save_receipt(path, target, proof, complete=False):
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump({"target": asdict(target), "proof": proof, "complete": complete}, f)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(f.name, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        Path(f.name).unlink(missing_ok=True)


def check_absence(primary, target):
    if (
        os.path.lexists(target.root)
        or os.path.lexists(target.gitdir)
        or any(
            r.path == target.root or r.branch == target.branch
            for r in list_worktrees(primary)
        )
    ):
        raise WorktreeError(
            "The target directory, registration or a checkout of its branch still exists."
        )


def deletion_handoff(primary, proof):
    checkouts = []
    for row in list_worktrees(primary):
        if row.branch != proof["default"] or row.prunable is not None or not Path(row.path).is_dir():
            continue
        contains = None
        if row.head:
            ancestry = _run(
                ["git", "--no-replace-objects", "merge-base", "--is-ancestor", proof["merge"], row.head],
                cwd=primary, allowed=(0, 1, 128),
            )
            if ancestry.returncode != 128:
                contains = ancestry.returncode == 0
        checkouts.append({"path": row.path, "contains_merge": contains})
    command = f"/cd {primary}" if str(primary).isprintable() else None
    return {"primary_checkout": str(primary), "codex_cd": command, "default_checkouts": checkouts}


def apply(primary, cwd, token):
    if not cwd.is_absolute() or discover_repository(primary) != (primary, primary):
        raise WorktreeError(
            "Run cleanup from the surviving primary checkout with the original invocation identity."
        )
    with interop_lock(primary):
        journal = journal_path(primary, token)
        saved = None
        if os.path.lexists(journal):
            meta = journal.lstat()
            if (
                not stat.S_ISREG(meta.st_mode)
                or meta.st_nlink != 1
                or meta.st_uid != os.getuid()
                or meta.st_mode & 0o077
            ):
                raise WorktreeError("Unsafe cleanup receipt.")
            saved = json.loads(journal.read_bytes())
            target = Target(**saved["target"])
        else:
            target = capture(cwd)
        if (
            target.token() != token
            or target.primary != str(primary)
            or target.invocation != str(cwd)
            or target.common != str(common_dir(primary))
            or target.repo != origin_repo(primary)
        ):
            raise WorktreeError(
                "The captured task identity changed. Inspect the original checkout again."
            )
        result = {
            "worktree": target.root,
            "branch": target.branch,
            "head": target.head,
            "surviving_directory": str(
                surviving_directory(primary, Path(target.root), cwd)
            ),
        }
        if saved and saved["complete"]:
            check_absence(primary, target)
            if _branch_head(primary, target.branch) is not None:
                raise WorktreeError(
                    "The completed operation's branch name has since been reused."
                )
            return {**result, **saved["proof"], **deletion_handoff(primary, saved["proof"]),
                    "status": "already deleted"}
        proof = prove(target)
        if saved and saved["proof"] != proof:
            raise WorktreeError("The original merge proof changed during cleanup.")
        remove_checkout = os.path.lexists(target.root)
        if not remove_checkout and not saved:
            raise WorktreeError(
                "The original worktree disappeared before cleanup began."
            )
        if remove_checkout:
            if capture(cwd) != target:
                raise WorktreeError("The original worktree was replaced or changed.")
            check_files(target)
            if capture(cwd) != target:
                raise WorktreeError(
                    "Task identity changed during the local-file check."
                )
            if not saved:
                save_receipt(journal, target, proof)
        try:
            if remove_checkout:
                _git(primary, "worktree", "remove", "--", target.root)
            finish_branch(primary, target, resuming=bool(saved))
            save_receipt(journal, target, proof, complete=True)
        except (RuntimeError, OSError) as error:
            failure = WorktreeError(str(error))
            failure.remaining = {
                **result,
                "worktree_present": os.path.lexists(target.root),
                "registration_present": os.path.lexists(target.gitdir),
                "local_branch_head": _branch_head(primary, target.branch),
                "retry_from": str(primary),
                "token": token,
                "invocation": str(cwd),
            }
            raise failure from error
        return {**result, **proof, **deletion_handoff(primary, proof), "status": "deleted"}


def finish_branch(primary, target, *, resuming):
    check_absence(primary, target)
    head = _branch_head(primary, target.branch)
    config = branch_config(primary, target.branch)
    if config != target.branch_config_sha256 and (head is not None or config):
        raise WorktreeError("The local task branch configuration changed during cleanup.")
    if head is not None:
        if (
            head != target.head
            or reflog_identity(primary, target.branch) != target.reflog_identity
            or (resuming and not target.reflog_identity)
        ):
            raise WorktreeError(
                "The local branch changed or its original identity cannot be verified."
            )
        _remove_local_branch(primary, target.branch, expected_head=target.head)
    if _branch_head(primary, target.branch) is not None:
        raise WorktreeError("The local task branch still exists.")
    check_absence(primary, target)
    config = branch_config(primary, target.branch)
    if config:
        if config != target.branch_config_sha256:
            raise WorktreeError("The local task branch configuration was replaced.")
        _run(["git", "config", "--local", "--remove-section", f"branch.{target.branch}"], cwd=primary)
        if branch_config(primary, target.branch):
            raise WorktreeError("The local task branch configuration still exists.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("inspect")
    delete = sub.add_parser("apply")
    delete.add_argument("--invocation", type=Path, required=True)
    delete.add_argument("--token", required=True)
    args = parser.parse_args()
    try:
        cwd = Path.cwd()
        result = (
            inspect(cwd)
            if args.action == "inspect"
            else apply(cwd, args.invocation, args.token)
        )
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        result = {"status": "blocked", "error": str(error)}
        if hasattr(error, "remaining"):
            result["remaining"] = error.remaining
        if isinstance(error, LocalFiles):
            result["paths"] = error.paths
            if error.git_files:
                result["git_files"] = error.git_files
            if error.git_refs:
                result["git_refs"] = error.git_refs
        print(json.dumps(result, sort_keys=True))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
