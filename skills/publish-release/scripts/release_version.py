"""Optional project-owned metadata preparation; no publication authority."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
from pathlib import Path, PurePosixPath

from release_checkpoint import ReleaseError

CONFIG = ".release-version.json"
TIMEOUT = 60


def git(root: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, timeout=45, check=False
    )
    if result.returncode:
        raise ReleaseError("Version contract Git evidence is unavailable")
    return result.stdout


def relative_path(value: str) -> str:
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value:
        raise ReleaseError("Metadata paths must be project-relative files")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"..", ".git"} for part in path.parts):
        raise ReleaseError("Metadata path escapes the project")
    if str(path) != value or value in {".", CONFIG}:
        raise ReleaseError("Metadata paths must be canonical and exclude the contract")
    return value


def parse(raw: bytes) -> dict:
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ReleaseError("Malformed release version contract") from exc
    if (
        not isinstance(value, dict)
        or set(value) != {"schema_version", "command", "metadata_files"}
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or not isinstance(value["command"], list)
        or not 1 <= len(value["command"]) <= 128
        or any(
            not isinstance(arg, str) or not arg or "\0" in arg or len(arg) > 8192
            for arg in value["command"]
        )
        or not isinstance(value["metadata_files"], list)
        or not 1 <= len(value["metadata_files"]) <= 128
    ):
        raise ReleaseError(
            "Expected version contract schema 1, command argv and metadata_files"
        )
    files = [relative_path(path) for path in value["metadata_files"]]
    if len(set(files)) != len(files):
        raise ReleaseError("Duplicate version metadata paths")
    return {
        **value,
        "metadata_files": sorted(files),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def safe_file(project: Path, name: str) -> Path:
    path = project / name
    for part in (path, *path.parents):
        if part == project:
            break
        if part.is_symlink():
            raise ReleaseError("Version metadata must not traverse symlinks")
    if not path.is_file() or path.stat().st_nlink != 1:
        raise ReleaseError("Version metadata must be an existing regular file")
    return path


def read_contract(project: Path) -> dict | None:
    path = project / CONFIG
    if not path.exists() and not path.is_symlink():
        return None
    value = parse(safe_file(project, CONFIG).read_bytes())
    for name in value["metadata_files"]:
        safe_file(project, name)
    return value


def committed_contract(root: Path, project: str, revision: str) -> dict | None:
    path = str(PurePosixPath(project) / CONFIG)
    entry = git(root, "ls-tree", revision, "--", path).decode().strip()
    if not entry:
        return None
    if entry.split()[0] not in {"100644", "100755"}:
        raise ReleaseError("Committed version contract must be a regular file")
    return parse(git(root, "show", f"{revision}:{path}"))


def require_contract(value: dict, current: dict | None) -> None:
    # An older checkpoint has no opt-in evidence. Proven absence remains supported.
    if value.get("version_contract") != current:
        raise ReleaseError(
            "Version contract changed; use reviewed release reconciliation"
        )


def reviewed_contract(value: dict, root: Path, head: str) -> dict:
    """Only an already admitted owner reconciliation may adopt a changed contract."""
    current = committed_contract(root, value["scope"]["project"], head)
    if "version_contract" not in value and current is None:
        return {}
    result = {"version_contract": current}
    if value.get("version_contract") != current:
        result["version_contract_reconciliations"] = [
            *value.get("version_contract_reconciliations", []),
            {"previous": value.get("version_contract"), "next": current, "head": head},
        ]
    return result


def snapshot(root: Path) -> tuple[dict, tuple[int, str] | None, bytes]:
    names = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    files = {}
    for name in set(names.split(b"\0")) - {b""}:
        path = root / os.fsdecode(name)
        if path.is_symlink():
            files[name] = ("link", os.readlink(path))
        elif path.is_file():
            files[name] = file_identity(path)
        elif path.is_dir():
            # A gitlink has independent writers and cannot be metadata output.
            files[name] = ("directory",)
        else:
            files[name] = None
    index_path = Path(
        os.fsdecode(git(root, "rev-parse", "--git-path", "index")).strip()
    )
    if not index_path.is_absolute():
        index_path = root / index_path
    index = file_identity(index_path) if index_path.exists() else None
    refs = git(root, "show-ref", "--head")
    refs += git(root, "rev-parse", "--symbolic-full-name", "HEAD")
    return files, index, refs


def file_identity(path: Path) -> tuple[int, str]:
    with path.open("rb") as stream:
        return path.stat().st_mode, hashlib.file_digest(stream, "sha256").hexdigest()


def run_adapter(
    project: Path,
    contract: dict | None,
    action: str,
    tag: str,
    *,
    timeout: float = TIMEOUT,
) -> None:
    project = project.resolve(strict=True)
    if action not in {"prepare", "check"}:
        raise ReleaseError("Unknown version adapter operation")
    require_contract({"version_contract": contract}, read_contract(project))
    if contract is None:
        return
    root = Path(os.fsdecode(git(project, "rev-parse", "--show-toplevel")).strip())
    before = snapshot(root)
    # Declared metadata may be ignored, so include it independently of Git discovery.
    metadata_before = {
        name: file_identity(safe_file(project, name))
        for name in contract["metadata_files"]
    }
    command = [
        *contract["command"],
        action,
        "--version",
        tag.rsplit("-v", 1)[-1],
        "--tag",
        tag,
    ]
    failure = None
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    # Project commands are trusted reviewed code, not a sandbox. Suppress raw output
    # because project diagnostics can contain environment values or credentials.
    try:
        process = subprocess.Popen(
            command,
            cwd=project,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        raise ReleaseError("Version adapter could not start") from exc
    try:
        code = process.wait(timeout=timeout)
        if code:
            failure = f"Version adapter {action} failed (exit {code}); preparation is incomplete"
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        failure = "Version adapter timed out; preparation is incomplete"
    finally:
        # Finish synchronously, including descendants in this owned group.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    after = snapshot(root)
    allowed = (
        {
            os.fsencode(str((project / name).relative_to(root)))
            for name in contract["metadata_files"]
        }
        if action == "prepare"
        else set()
    )
    changed = {
        name
        for name in before[0].keys() | after[0].keys()
        if before[0].get(name) != after[0].get(name)
    }
    if before[1:] != after[1:] or changed - allowed:
        raise ReleaseError(
            "Version adapter changed undeclared content, index or refs; inspect changes"
        )
    require_contract({"version_contract": contract}, read_contract(project))
    metadata_after = {
        name: file_identity(safe_file(project, name)) for name in metadata_before
    }
    if any(
        metadata_before[name][0] != metadata_after[name][0] for name in metadata_before
    ):
        raise ReleaseError("Version adapter changed metadata file mode")
    if action == "check" and metadata_before != metadata_after:
        raise ReleaseError("Version check changed metadata; inspect changes")
    if failure:
        raise ReleaseError(failure)
