"""Serve Git-hosted Terraform modules to `terraform init` from a small local mirror.

Terraform clones the whole repository behind every Git module source, once per
module. For a large monorepo that is hundreds of megabytes and minutes per
module, and it fills the disk of a CI runner. cxcli instead fetches only the
folders that hold the modules, once per repository and ref, commits them to a
throwaway local repository, and points Git at it for the duration of the init.
The rendered module sources are not changed.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .runtime_introspection import _git_module_source_parts

_MODULE_SOURCE_RE = re.compile(r'^\s*source\s*=\s*"(git::[^"]+)"\s*$', re.MULTILINE)
_COMMIT_ID_RE = re.compile(r"[0-9a-fA-F]{7,64}")
_GIT_TIMEOUT_SECONDS = 180


def git_module_requests(infra_dir: Path) -> dict[str, dict[str, set[str]]]:
    """Return repository -> ref -> top-level folders used by rendered module sources.

    A repository is left out entirely when one of its modules is pinned to a
    commit ID: that must resolve to the original commit, which a mirror built
    from a partial checkout cannot provide, and the redirect covers the whole
    repository.
    """
    requests: dict[str, dict[str, set[str]]] = {}
    unmirrored: set[str] = set()
    for path in sorted(infra_dir.glob("*.tf")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for source in _MODULE_SOURCE_RE.findall(text):
            parts = _git_module_source_parts(source)
            if parts is None:
                continue
            repository, ref, subdir = parts
            if _COMMIT_ID_RE.fullmatch(ref):
                unmirrored.add(repository)
                continue
            requests.setdefault(repository, {}).setdefault(ref, set()).add(subdir.split("/", 1)[0])
    return {
        repository: refs for repository, refs in requests.items() if repository not in unmirrored
    }


def _git(git: str, arguments: list[str], *, cwd: Path, env: dict[str, str]) -> None:
    subprocess.run(
        [git, *arguments],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        timeout=_GIT_TIMEOUT_SECONDS,
        env=env,
    )


def _build_mirror(
    git: str, root: Path, repository: str, refs: dict[str, set[str]], env: dict[str, str]
) -> Path:
    """Create one local repository holding a branch per requested ref."""
    name = hashlib.sha256(repository.encode()).hexdigest()[:16]
    mirror = root / f"mirror-{name}"
    mirror.mkdir()
    _git(git, ["init", "--quiet"], cwd=mirror, env=env)
    for index, (ref, top_levels) in enumerate(sorted(refs.items())):
        checkout = root / f"checkout-{name}-{index}"
        checkout.mkdir()
        _git(git, ["init", "--quiet"], cwd=checkout, env=env)
        _git(git, ["remote", "add", "--", "origin", repository], cwd=checkout, env=env)
        _git(
            git,
            ["sparse-checkout", "set", "--cone", "--", *sorted(top_levels)],
            cwd=checkout,
            env=env,
        )
        _git(
            git,
            ["fetch", "--quiet", "--depth", "1", "--filter=blob:none", "--", "origin", ref],
            cwd=checkout,
            env=env,
        )
        _git(git, ["checkout", "--quiet", "--detach", "FETCH_HEAD"], cwd=checkout, env=env)
        # Start an empty branch named after the ref; Terraform checks it out by name.
        _git(git, ["symbolic-ref", "HEAD", f"refs/heads/{ref}"], cwd=mirror, env=env)
        _git(git, ["read-tree", "--empty"], cwd=mirror, env=env)
        for entry in mirror.iterdir():
            if entry.name != ".git":
                shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
        if (checkout / ".gitmodules").exists():
            raise OSError("repository uses submodules")
        # Copy the whole sparse checkout: besides the module folders it holds
        # the repository's root files, which a module may read.
        for entry in checkout.iterdir():
            if entry.name == ".git":
                continue
            if entry.is_dir() and not entry.is_symlink():
                shutil.copytree(entry, mirror / entry.name, symlinks=True)
            else:
                shutil.copy2(entry, mirror / entry.name, follow_symlinks=False)
        shutil.rmtree(checkout, ignore_errors=True)
        _git(git, ["add", "--all", "--force"], cwd=mirror, env=env)
        _git(
            git,
            [
                "-c",
                "user.name=nebius-cxcli",
                "-c",
                "user.email=nebius-cxcli@localhost",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "--quiet",
                "--no-verify",
                "--message",
                f"Module mirror of {ref}",
            ],
            cwd=mirror,
            env=env,
        )
    return mirror


@contextmanager
def git_module_mirror_env(
    infra_dir: Path, *, extra_env: dict[str, str] | None = None
) -> Iterator[dict[str, str]]:
    """Yield environment variables that redirect module clones to local mirrors.

    Yields an empty mapping when there is nothing to mirror or a mirror cannot
    be built; Terraform then downloads the modules itself, as before.
    """
    requests = git_module_requests(infra_dir)
    git = shutil.which("git")
    if not requests or git is None:
        yield {}
        return
    root = Path(tempfile.mkdtemp(prefix="nebius-cxcli-module-mirror-"))
    try:
        caller_env = {**os.environ, **(extra_env or {})}
        base_env = {**caller_env, "GIT_TERMINAL_PROMPT": "0"}
        rewrites: list[tuple[str, str]] = []
        for repository, refs in sorted(requests.items()):
            try:
                mirror = _build_mirror(git, root, repository, refs, base_env)
            except (OSError, subprocess.SubprocessError):
                continue
            rewrites.append((f"url.{mirror}.insteadOf", repository))
        try:
            offset = int(caller_env.get("GIT_CONFIG_COUNT", "0") or "0")
        except ValueError:
            rewrites, offset = [], 0
        env: dict[str, str] = {}
        if rewrites:
            env["GIT_CONFIG_COUNT"] = str(offset + len(rewrites))
            for index, (key, value) in enumerate(rewrites, start=offset):
                env[f"GIT_CONFIG_KEY_{index}"] = key
                env[f"GIT_CONFIG_VALUE_{index}"] = value
        yield env
    finally:
        shutil.rmtree(root, ignore_errors=True)
