#!/usr/bin/env python3
"""Atomic private handoff storage/discovery. Never stop jobs or resume execution."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

LIMIT = 2 * 1024 * 1024
PREFIX = "<!-- implement-checkpoint:v1 "
TASK = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}\Z")


def draft_support():
    spec = importlib.util.spec_from_file_location("delivery_drafts", Path(__file__).resolve().with_name("delivery_drafts.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PublicationUncertain(OSError):
    """Replacement happened but its durable publication could not be established."""


def sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def git_identity(project: Path) -> dict[str, str]:
    project = project.resolve(strict=True)

    def git(*args: str) -> str:
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-C", str(project), *args],
            stderr=subprocess.DEVNULL,
            timeout=10,
            text=True,
        ).strip()

    root = Path(git("rev-parse", "--show-toplevel")).resolve(strict=True)
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
    return {
        "common_dir": str(common.resolve(strict=True)),
        "scope": project.relative_to(root).as_posix(),
    }


def safe_read(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o022
            or info.st_size > LIMIT
        ):
            raise ValueError("unsafe or oversized handoff input")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("oversized handoff input")
        return data
    finally:
        os.close(fd)


def bucket(home: Path, identity: dict[str, str], create: bool) -> Path:
    home = home.expanduser().resolve(strict=True)
    inside = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(home), "rev-parse", "--show-toplevel"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=10,
    )
    if inside.returncode == 0:
        raise ValueError("checkpoint home must be outside repositories")
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    parent = home
    for name in ("implement-checkpoints", key):
        parent = parent / name
        if create:
            try:
                parent.mkdir(mode=0o700)
            except FileExistsError:
                pass
        if not parent.exists() and not parent.is_symlink():
            return parent
        info = parent.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise ValueError("unsafe checkpoint directory")
        if create:
            sync_directory(parent.parent)
    return parent


def decode(data: bytes, identity: dict[str, str]) -> dict:
    header, body = data.decode("utf-8").split("\n", 1)
    if not header.startswith(PREFIX) or not header.endswith(" -->"):
        raise ValueError("invalid checkpoint header")
    value = json.loads(header[len(PREFIX) : -4])
    if not isinstance(value, dict):
        raise ValueError("invalid checkpoint metadata")
    if (
        value.get("identity") != identity
        or not isinstance(value.get("task_id"), str)
        or not TASK.fullmatch(value["task_id"])
        or value.get("quiescence") not in {"verified", "running", "unknown"}
        or value.get("host") not in {"codex", "claude"}
        or ("milestone_sha256" in value and (
            not isinstance(value["milestone_sha256"], str)
            or not re.fullmatch(r"[a-f0-9]{64}", value["milestone_sha256"])
            or value["quiescence"] != "verified" or not value.get("source_session_id")
        ))
        or ("drafts_sha256" in value and (
            "milestone_sha256" not in value or not isinstance(value["drafts_sha256"], str)
            or not re.fullmatch(r"[a-f0-9]{64}", value["drafts_sha256"])
        ))
        or not body.strip()
    ):
        raise ValueError("checkpoint identity or metadata mismatch")
    return value


@contextmanager
def locked(directory: Path):
    fd = os.open(directory / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o077
        ):
            raise ValueError("unsafe checkpoint lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def save(
    home: Path,
    project: Path,
    task_id: str,
    summary: Path,
    expected: str,
    quiescence: str,
    host: str,
    session_id: str | None,
    milestone_sha256: str | None = None,
    drafts_sha256: str | None = None,
) -> dict:
    if not TASK.fullmatch(task_id):
        raise ValueError("invalid task identifier")
    if quiescence not in {"verified", "running", "unknown"} or host not in {
        "codex",
        "claude",
    }:
        raise ValueError("invalid host or quiescence")
    if session_id is not None and (
        not isinstance(session_id, str) or len(session_id) > 256
    ):
        raise ValueError("invalid native session identity")
    identity = git_identity(project)
    body = safe_read(summary).decode("utf-8")
    if not body.strip():
        raise ValueError("empty handoff")
    directory = bucket(home, identity, True)
    path = directory / (task_id + ".md")
    metadata = {
        "identity": identity,
        "task_id": task_id,
        "host": host,
        "source_session_id": session_id,
        "quiescence": quiescence,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    if milestone_sha256 is not None:
        if not re.fullmatch(r"[a-f0-9]{64}", milestone_sha256) or quiescence != "verified" or not session_id:
            raise ValueError("milestone requires a verified session handoff")
        metadata["milestone_sha256"] = milestone_sha256
    if drafts_sha256 is not None:
        if milestone_sha256 is None:
            raise ValueError("drafts require a milestone")
        draft_support().verify(directory, drafts_sha256, identity)
        metadata["drafts_sha256"] = drafts_sha256
    with locked(directory):
        previous = safe_read(path) if path.exists() or path.is_symlink() else None
        actual = (
            hashlib.sha256(previous).hexdigest() if previous is not None else "absent"
        )
        if actual != expected:
            raise ValueError("checkpoint changed; reread before replacing")
        if previous is not None:
            prior = decode(previous, identity)
            same = set(prior) == set(metadata) and all(
                prior.get(k) == v for k, v in metadata.items() if k != "recorded_at"
            )
            if same and previous.decode().split("\n", 1)[1] == body:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                    sync_directory(directory)
                except OSError:
                    raise PublicationUncertain(
                        "publication uncertain; reread and reconcile"
                    ) from None
                finally:
                    os.close(fd)
                return {"path": str(path), "sha256": actual, "unchanged": True}
        data = (
            PREFIX + json.dumps(metadata, sort_keys=True) + " -->\n" + body
        ).encode()
        if len(data) > LIMIT:
            raise ValueError("oversized handoff")
        fd, temporary = tempfile.mkstemp(prefix=".checkpoint-", dir=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            try:
                sync_directory(directory)
            except OSError:
                raise PublicationUncertain(
                    "publication uncertain; reread and reconcile"
                ) from None
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return {
        "path": str(path),
        "sha256": hashlib.sha256(data).hexdigest(),
        "unchanged": False,
    }


def discover(home: Path, project: Path) -> list[dict]:
    identity = git_identity(project)
    directory = bucket(home, identity, False)
    if not directory.exists():
        return []
    paths = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.name.endswith(".md"):
                paths.append(Path(entry.path))
            if len(paths) > 128:
                raise ValueError(
                    "too many checkpoints; select a known handoff explicitly"
                )
    results = []
    for path in sorted(paths):
        data = safe_read(path)
        metadata = decode(data, identity)
        if path.stem != metadata["task_id"]:
            raise ValueError("checkpoint filename mismatch")
        results.append(
            {**metadata, "path": str(path), "sha256": hashlib.sha256(data).hexdigest()}
        )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("save", "list"))
    parser.add_argument("--agent-home", required=True, type=Path)
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--task-id")
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--quiescence", choices=("verified", "running", "unknown"))
    parser.add_argument("--host", choices=("codex", "claude"))
    parser.add_argument("--session-id")
    parser.add_argument("--milestone-sha256")
    parser.add_argument("--drafts-sha256")
    args = parser.parse_args()
    try:
        if args.action == "list":
            if any(
                (
                    args.task_id,
                    args.summary,
                    args.expected_sha256,
                    args.quiescence,
                    args.host,
                    args.session_id,
                    args.milestone_sha256,
                    args.drafts_sha256,
                )
            ):
                parser.error("save options are not valid for read-only discovery")
            result = discover(args.agent_home, args.project_root)
        else:
            if not all(
                (
                    args.task_id,
                    args.summary,
                    args.expected_sha256,
                    args.quiescence,
                    args.host,
                )
            ):
                parser.error(
                    "save requires task, summary, predecessor digest, quiescence and host"
                )
            result = save(
                args.agent_home,
                args.project_root,
                args.task_id,
                args.summary,
                args.expected_sha256,
                args.quiescence,
                args.host,
                args.session_id,
                args.milestone_sha256,
                args.drafts_sha256,
            )
        print(json.dumps(result, sort_keys=True))
        return 0
    except PublicationUncertain:
        parser.exit(
            2,
            "Checkpoint publication uncertain; reread actual bytes and retry their digest. Do not claim safe exit.\n",
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        parser.exit(
            1,
            "Checkpoint operation failed; reconcile private paths, identity or prior state.\n",
        )


if __name__ == "__main__":
    raise SystemExit(main())
