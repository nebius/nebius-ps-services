"""Exclude the exact client secret before enrollment and local publication."""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path


def _git(directory: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    # Ambient index/worktree overrides must not retarget the safety check.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        return subprocess.run(
            ["git", "-C", str(directory), *args],
            capture_output=True,
            check=False,
            timeout=10,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Cannot verify Git protection for the WireGuard client output") from exc


def _ignore_file(path: Path, *, append: bytes | None = None) -> bytes:
    flags = os.O_RDONLY if append is None else os.O_WRONLY | os.O_APPEND | os.O_CREAT
    try:
        fd = os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except FileNotFoundError:
        if append is None:
            return b""
        raise
    except OSError as exc:
        raise RuntimeError("WireGuard output .gitignore must be a safe regular file") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RuntimeError("WireGuard output .gitignore must be a single-link regular file")
        with os.fdopen(fd, "rb" if append is None else "ab", closefd=False) as stream:
            if append is None:
                return stream.read()
            stream.write(append)
            stream.flush()
            os.fsync(fd)
        return b""
    finally:
        os.close(fd)


def protect_client_output(path: Path, *, repair: bool) -> None:
    """Refuse tracked secrets; add a narrow exclusion only before allocation."""
    if not re.fullmatch(r"[a-z0-9-]+\.conf", path.name):
        raise ValueError("Invalid WireGuard client output filename")
    directory = path.parent.resolve(strict=True)
    in_repository = any(
        os.path.lexists(parent / ".git") for parent in (directory, *directory.parents)
    )
    temporary_pattern = f".{path.name}.*.tmp.conf"
    rule = f"/{path.name}\n/{temporary_pattern}\n".encode()
    ignore = directory / ".gitignore"

    def excluded() -> bool:
        if not in_repository:
            lines = _ignore_file(ignore).splitlines()
            return lines[-2:] == rule.splitlines()
        tracked = _git(directory, "ls-files", "--cached", "-z", "--", path.name, temporary_pattern)
        if tracked.returncode:
            raise RuntimeError("Cannot determine whether WireGuard client output is Git tracked")
        if tracked.stdout:
            raise RuntimeError("Refusing to write WireGuard credentials to a Git-tracked file")
        results = [
            _git(directory, "check-ignore", "--quiet", "--", name)
            for name in (path.name, f".{path.name}.cxcli-probe.tmp.conf")
        ]
        if any(result.returncode not in {0, 1} for result in results):
            raise RuntimeError("Cannot verify Git exclusion of WireGuard client output")
        return all(result.returncode == 0 for result in results)

    if excluded():
        return
    if not repair:
        raise RuntimeError("WireGuard client output lost its Git exclusion before publication")
    # Append instead of replacing user rules; the exact filename wins over prior negations.
    _ignore_file(ignore, append=b"\n# Managed by `nebius-cxcli wireguard`: client output.\n" + rule)
    if not excluded():
        raise RuntimeError("WireGuard client output is not protected by its Git ignore rule")


def protect_client_temporary(output: Path, temporary: Path) -> None:
    """Verify the actual empty staging file before any credential bytes are written."""
    if (
        temporary.parent != output.parent
        or not temporary.name.startswith(f".{output.name}.")
        or not temporary.name.endswith(".tmp.conf")
    ):
        raise RuntimeError("WireGuard temporary output escaped its protected path")
    protect_client_output(output, repair=False)
    directory = output.parent.resolve(strict=True)
    if any(os.path.lexists(parent / ".git") for parent in (directory, *directory.parents)):
        tracked = _git(directory, "ls-files", "--cached", "-z", "--", temporary.name)
        ignored = _git(directory, "check-ignore", "--quiet", "--", temporary.name)
        if tracked.returncode or tracked.stdout or ignored.returncode != 0:
            raise RuntimeError("WireGuard temporary credentials are not Git protected")
