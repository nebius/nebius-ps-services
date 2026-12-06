"""Read-only installer identity for ordinary, registered Git worktrees.

Git registration proves a repository alias, not authorization to install. The
installer retains destination ownership, selected scope and repair-state gates.
No workflow state or installed runtime is loaded here.
"""

from __future__ import annotations

import os
from pathlib import Path
import stat
import subprocess
import sys


def safe_path(path: Path, *, directory: bool = True) -> Path:
    if not path.is_absolute() or path != path.resolve(strict=True):
        raise ValueError("installer source must be an existing canonical path")
    if any(character in str(path) for character in "\n\r\0"):
        raise ValueError("unsupported installer source path")
    for part in (path, *path.parents):
        info = part.lstat()
        sticky = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
        if (
            stat.S_ISLNK(info.st_mode)
            or info.st_uid not in {0, os.getuid()}
            or (info.st_mode & 0o022 and not sticky)
        ):
            raise ValueError("unsafe installer source ownership or path")
    info = path.stat()
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("installer source directory is unavailable")
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("unsafe Git registration file")
    return path


def safe_identity_path(path: Path) -> Path:
    """A new skill may lack a primary directory; its existing ancestry must be safe."""
    if not path.is_absolute() or path != path.resolve(strict=False):
        raise ValueError("installer identity must be a canonical path")
    existing = path
    while not existing.exists() and not existing.is_symlink():
        existing = existing.parent
    safe_path(existing)
    return path


def git(path: Path, *args: str, optional: bool = False) -> bytes | None:
    # Ambient Git relocation/configuration must not select another repository.
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    env.update(
        GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull
    )
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(path), *args],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=10,
        check=False,
    )
    if result.returncode:
        if optional:
            return None
        raise ValueError("Git source identity is unavailable")
    if len(result.stdout) > 1024 * 1024:
        raise ValueError("Git source identity exceeds its bound")
    return result.stdout


def identity(path: Path) -> tuple[Path, Path, Path] | None:
    raw = git(
        path,
        "rev-parse",
        "--is-inside-work-tree",
        "--path-format=absolute",
        "--show-toplevel",
        "--git-dir",
        "--git-common-dir",
        optional=True,
    )
    if raw is None:
        if any(
            (part / ".git").exists() or (part / ".git").is_symlink()
            for part in (path, *path.parents)
        ):
            raise ValueError("unusable Git registration")
        return None  # Ordinary non-Git local catalogs remain supported.
    lines = os.fsdecode(raw).splitlines()
    if len(lines) != 4 or lines[0] != "true":
        raise ValueError("installer source is not a Git working tree")
    return tuple(safe_path(Path(value)) for value in lines[1:])


def registration(root: Path, gitdir: Path, common: Path, primary: Path) -> None:
    marker = root / ".git"
    if marker.is_dir():
        if root != primary or safe_path(marker) != common or gitdir != common:
            raise ValueError("Git root registration disagrees")
    else:
        text = safe_path(marker, directory=False).read_text().strip()
        if not text.startswith("gitdir: ") or (root / text[8:]).resolve() != gitdir:
            raise ValueError("Git worktree pointer disagrees")
        if root != primary:
            if gitdir.parent != common / "worktrees":
                raise ValueError("Git linked registration escaped its repository")
            backlink = safe_path(gitdir / "gitdir", directory=False).read_text().strip()
            if (gitdir / backlink).resolve() != marker:
                raise ValueError("Git linked registration has a different owner")
            shared = (
                safe_path(gitdir / "commondir", directory=False).read_text().strip()
            )
            if (gitdir / shared).resolve() != common:
                raise ValueError("Git common directory pointer disagrees")


def canonical_source(path: Path) -> Path:
    path = safe_path(path)
    before = identity(path)
    if before is None:
        return path
    root, gitdir, common = before
    records = git(root, "worktree", "list", "--porcelain", "-z")
    entries = [record.split(b"\0") for record in records.split(b"\0\0") if record]
    if not entries or any(not row[0].startswith(b"worktree ") for row in entries):
        raise ValueError("invalid Git worktree registry")
    roots = [Path(os.fsdecode(row[0][9:])) for row in entries]
    if len(roots) != len(set(roots)) or root not in roots or b"bare" in entries[0]:
        raise ValueError("source is not a registered working tree")
    primary = safe_path(roots[0])
    primary_identity = identity(primary)
    if primary_identity != (primary, common, common):
        raise ValueError("Git primary registration disagrees")
    registration(primary, common, common, primary)
    registration(root, gitdir, common, primary)
    canonical = safe_identity_path(primary / path.relative_to(root))
    if (
        identity(path) != before
        or git(root, "worktree", "list", "--porcelain", "-z") != records
    ):
        raise ValueError("Git source registration changed during inspection")
    return canonical


def main() -> int:
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "canonical-source":
            print(canonical_source(Path(sys.argv[2])))
            return 0
        if len(sys.argv) == 4 and sys.argv[1] == "owns-skill":
            recorded = safe_identity_path(Path(sys.argv[2]))
            selected = Path(sys.argv[3])
            canonical = canonical_source(selected)
            # Accept only primary catalog/single-skill identities. Non-primary
            # repair ownership retains its original historical authentication.
            return int(canonical not in {recorded, recorded / selected.name})
        raise ValueError("unsupported installer identity operation")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Installer source identity refused: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
